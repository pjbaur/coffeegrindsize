"""Session orchestration with an off-thread analysis worker.

``SessionController`` owns the active-session row and drives a *serial* shot
queue. Detection runs on a background thread (``AnalysisWorker``); every
database write happens back on the main thread, in the signal slots.

Threading contract (the load-bearing part of this module):

* ``AnalysisWorker.run`` executes on a ``QThreadPool`` thread. It touches only
  a *fresh* ``AnalysisController`` — never the DB, the ``session_factory``, or
  any widget. After it emits, it never reads the state again.
* ``AnalysisWorker`` (and therefore its ``_WorkerSignals``) is constructed on
  the main thread, inside :meth:`SessionController._start_next`. The signals
  object thus has main-thread affinity, so the default (auto) connection
  delivers ``finished`` / ``failed`` as *queued* cross-thread calls whose slots
  run on the main thread. All ``save_current_run`` calls live in those slots.
* The pool is single-threaded (``setMaxThreadCount(1)``): exactly one shot is in
  flight at a time, which keeps ordering deterministic and lets us track a
  single in-flight worker.

Queue-draining invariant: every terminal path (``_on_shot_finished`` /
``_on_shot_failed``) sets ``_busy = False`` and starts the next queued shot. A
failed shot never blocks the queue.

Capture-at-dispatch invariant: ``_start_next`` captures *everything* the save
needs — path, grind setting, session id, burr set id — into the slot closure at
dispatch time. The active session can be swapped (``start_session`` /
``resume_session``) or ended while a shot is in flight, so reading
``self._active`` at save time would silently attribute the shot to the wrong
session and burr set. The queued sibling of that hazard is handled by discarding
``_queue`` whenever the session changes or ends — a queued shot belongs to the
session it was submitted under, and is never re-attributed to a new one.

Signal-accounting invariant: every path that emits ``shot_queued`` eventually
emits exactly one terminal signal (``shot_finished`` or ``shot_failed``).
Discarded shots go out as ``shot_failed`` via :meth:`_discard_queued`, so a UI
tracking queue depth can decrement on the terminal signals alone.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal
from sqlalchemy.orm import Session as OrmSession
from sqlalchemy.orm import sessionmaker

from groundscope.core.controller import AnalysisController
from groundscope.core.state import AnalysisParams
from groundscope.data import repository
from groundscope.data.db import session_scope
from groundscope.data.models import Session as SessionModel
from groundscope.qt.run_lifecycle import (
    SavedRun,
    apply_data_dir_env,
    default_qt_session_factory,
    run_metrics_payload,
    save_current_run,
)

# Params restored from a session row live under these keys in ``params_json``.
_SESSION_PARAM_KEYS = (
    "max_cluster_axis",
    "min_surface",
    "min_roundness",
    "reference_threshold",
    "maxcost",
    "quick",
)


class _WorkerSignals(QObject):
    """Signals holder for :class:`AnalysisWorker` (a ``QRunnable`` cannot own signals)."""

    finished = Signal(object)  # the completed AnalysisState
    failed = Signal(str)  # error message


class AnalysisWorker(QRunnable):
    """Run the detection pipeline for a single shot off the UI thread.

    Owns a fresh :class:`AnalysisController` so no analysis state is shared
    across threads. Does no DB, matplotlib, or Qt-widget work — numpy/PIL/core
    only. Results (or errors) are reported via :class:`_WorkerSignals`.
    """

    def __init__(self, image_path: str, params: AnalysisParams) -> None:
        super().__init__()
        self.signals = _WorkerSignals()
        self._image_path = image_path
        self._params = params

    def run(self) -> None:  # pragma: no cover - exercised via SessionController
        try:
            ctrl = AnalysisController()  # fresh per shot — no shared state
            ctrl.load_image(self._image_path)
            ctrl.state.params = self._params  # session pixel_scale + params
            ctrl.apply_threshold()
            ctrl.detect_particles()
            if not ctrl.state.nclusters:
                self.signals.failed.emit("No particles detected")
                return
            self.signals.finished.emit(ctrl.state)
        except Exception as exc:  # ControllerError, OSError, PIL errors, ...
            self.signals.failed.emit(str(exc))


class SessionController(QObject):
    """Own the active session and drive a serial, off-thread shot queue."""

    session_changed = Signal(object)  # the active Session row (or None)
    shot_started = Signal(str)  # image path being analyzed
    shot_finished = Signal(object)  # SavedRun
    shot_failed = Signal(str, str)  # (image_path, error message)
    shot_queued = Signal(str)  # image path enqueued while busy
    needs_calibration = Signal(str)  # image path that arrived before calibration

    def __init__(
        self,
        *,
        session_factory: sessionmaker[OrmSession] | None = None,
        data_dir: Any = None,
        thread_pool: QThreadPool | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        apply_data_dir_env(data_dir)
        self._session_factory = session_factory

        if thread_pool is not None:
            self._thread_pool = thread_pool
        else:
            self._thread_pool = QThreadPool()
            self._thread_pool.setMaxThreadCount(1)  # shots process serially

        self._active: SessionModel | None = None
        self._pixel_scale: float | None = None
        self._params: AnalysisParams | None = None
        self._pending_setting: str | None = None
        self._queue: list[str] = []
        self._busy: bool = False
        self._processed: set[str] = set()  # groundwork for watch-folder dedup (Phase 4)
        # Keep the in-flight worker alive until its terminal slot runs, so its
        # signals object is never GC'd mid-flight.
        self._active_worker: AnalysisWorker | None = None

    # ------------------------------------------------------------------
    # Lazily resolved DB session factory (mirrors QtAnalysisController).
    # ------------------------------------------------------------------
    @property
    def session_factory(self) -> sessionmaker[OrmSession]:
        if self._session_factory is None:
            self._session_factory = default_qt_session_factory()
        return self._session_factory

    @property
    def active_session(self) -> SessionModel | None:
        return self._active

    # ------------------------------------------------------------------
    # Session lifecycle
    # ------------------------------------------------------------------
    def start_session(
        self,
        burr_set_id: int,
        *,
        bean: str | None = None,
        target_d50_um: float | None = None,
        target_tolerance_um: float | None = None,
        watch_folder: str | None = None,
    ) -> SessionModel:
        with session_scope(self.session_factory) as session:
            row = repository.create_session(
                session,
                int(burr_set_id),
                bean=bean,
                target_d50_um=target_d50_um,
                target_tolerance_um=target_tolerance_um,
                watch_folder=watch_folder,
            )
            # Touch the columns we rely on while the row is still attached; with
            # expire_on_commit=False they stay readable after the scope closes.
            _ = (row.id, row.burr_set_id)
        # Queued shots were submitted under the outgoing session; switching away
        # abandons them rather than re-attributing them to the new one.
        self._discard_queued("Session changed; queued shot discarded")
        self._active = row
        self._pixel_scale = None  # a new session is uncalibrated
        self._params = None
        self.session_changed.emit(self._active)
        return self._active

    def resume_session(self, session_id: int) -> SessionModel:
        with session_scope(self.session_factory) as session:
            row = repository.get_session(session, int(session_id))
            if row is None:
                raise ValueError(f"Session {session_id} not found")
            pixel_scale = row.pixel_scale
            params = self._params_from_session(row)
        self._discard_queued("Session changed; queued shot discarded")
        self._active = row
        self._pixel_scale = pixel_scale
        self._params = params
        self.session_changed.emit(self._active)
        return self._active

    def end_session(self) -> None:
        if self._active is None:
            return
        with session_scope(self.session_factory) as session:
            repository.end_session(session, self._active.id)
        # Queued shots belong to the session just ended and there is no calibration
        # left to dispatch them with. A shot already in flight still completes and
        # is saved under its dispatch-time session.
        self._discard_queued("Session ended; queued shot discarded")
        self._active = None
        self._pixel_scale = None
        self._params = None
        self.session_changed.emit(None)

    def recalibrate(self, pixel_scale: float, threshold: float, params_json: dict | None) -> None:
        if self._active is None:
            raise RuntimeError("No active session to calibrate")
        with session_scope(self.session_factory) as session:
            row = repository.update_session(
                session,
                self._active.id,
                pixel_scale=pixel_scale,
                threshold=threshold,
                params_json=params_json,
            )
            self._active = row
            self._pixel_scale = pixel_scale
            self._params = self._params_from_session(row)
        self.session_changed.emit(self._active)

    # ------------------------------------------------------------------
    # Shot intake
    # ------------------------------------------------------------------
    def set_grind_setting(self, value: str | None) -> None:
        self._pending_setting = value

    def submit_shot(self, path: str) -> None:
        if self._active is None:
            raise RuntimeError("No active session; start or resume one first")
        if self._pixel_scale is None:
            # Uncalibrated: route to the calibration flow; do not enqueue.
            self.needs_calibration.emit(path)
            return
        self._queue.append(path)
        if self._busy:
            self.shot_queued.emit(path)
        else:
            self._start_next()

    # ------------------------------------------------------------------
    # Run edits
    # ------------------------------------------------------------------
    def exclude_run(self, run_id: int) -> None:
        with session_scope(self.session_factory) as session:
            repository.set_run_excluded(session, int(run_id), True)
        self.session_changed.emit(self._active)

    def reanalyze_run(self, run_id: int, params_json: dict | None) -> None:
        """Re-run detection for a stored run synchronously (user-initiated, not the hot loop)."""
        with session_scope(self.session_factory) as session:
            run = repository.get_run(session, int(run_id))
            if run is None:
                raise ValueError(f"Run {run_id} not found")
            image_path = run.image_path

        params = self._merge_params(params_json)
        ctrl = AnalysisController()
        ctrl.load_image(image_path)
        ctrl.state.params = params
        ctrl.apply_threshold()
        ctrl.detect_particles()

        with session_scope(self.session_factory) as session:
            repository.update_run(
                session,
                int(run_id),
                params_json=params_json,
                **run_metrics_payload(ctrl.state),
            )
        self.session_changed.emit(self._active)

    # ------------------------------------------------------------------
    # Queue engine
    # ------------------------------------------------------------------
    def _start_next(self) -> None:
        if not self._queue:
            return
        if self._active is None or self._params is None:
            # Defensive: the session lifecycle methods already discard the queue,
            # so this should be unreachable. Drop rather than dispatch with no params.
            self._discard_queued("No calibrated session; queued shot discarded")
            return
        path = self._queue.pop(0)  # FIFO
        self._busy = True
        # Everything the save needs is captured NOW, at dispatch: the active
        # session can be swapped or ended while this shot is still in flight, so
        # reading self._active at save time would attribute it to the wrong one.
        grind_setting = self._pending_setting
        session_id = self._active.id
        burr_set_id = self._active.burr_set_id
        self.shot_started.emit(path)

        worker = AnalysisWorker(path, self._params)
        worker.setAutoDelete(False)  # we manage its lifetime via _active_worker
        worker.signals.finished.connect(
            lambda state, p=path, g=grind_setting, s=session_id, b=burr_set_id: self._on_shot_finished(
                state, path=p, grind_setting=g, session_id=s, burr_set_id=b
            )
        )
        worker.signals.failed.connect(lambda error, p=path: self._on_shot_failed(error, path=p))
        self._active_worker = worker
        self._thread_pool.start(worker)

    def _on_shot_finished(
        self,
        state: Any,
        *,
        path: str,
        grind_setting: str | None,
        session_id: int,
        burr_set_id: int,
    ) -> None:
        # MAIN THREAD (queued cross-thread delivery — see module docstring).
        # session_id/burr_set_id come from the dispatch closure, not self._active.
        try:
            saved: SavedRun = save_current_run(
                self.session_factory,
                state,
                path,
                burr_set_id,
                session_id=session_id,
                grind_setting=grind_setting,
            )
        except Exception as exc:  # DB/storage/IO failure must still drain the queue
            self.shot_failed.emit(path, str(exc))
        else:
            self._processed.add(path)  # only a completed shot counts as processed
            self.shot_finished.emit(saved)
        finally:
            self._finish_shot()

    def _on_shot_failed(self, error: str, *, path: str) -> None:
        # MAIN THREAD. A failed shot must never block the next one.
        self.shot_failed.emit(path, error)
        self._finish_shot()

    def _finish_shot(self) -> None:
        self._active_worker = None
        self._busy = False
        if self._queue:
            self._start_next()

    def _discard_queued(self, reason: str) -> None:
        """Drop every queued path, emitting one terminal signal per discarded shot.

        Keeps signal accounting balanced: every path that emitted ``shot_queued``
        eventually emits exactly one terminal signal (``shot_finished`` or
        ``shot_failed``), so a consumer tracking queue depth never strands a
        pending entry. The queue is cleared before emitting so a consumer that
        re-enters ``submit_shot`` from its slot is not wiped out.
        """
        if not self._queue:
            return
        discarded = list(self._queue)
        self._queue.clear()
        for path in discarded:
            self.shot_failed.emit(path, reason)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _params_from_session(self, row: SessionModel) -> AnalysisParams:
        params = AnalysisParams()
        if row.threshold is not None:
            params.threshold = float(row.threshold)
        if row.pixel_scale is not None:
            params.pixel_scale = float(row.pixel_scale)
        extra = row.params_json or {}
        for key in _SESSION_PARAM_KEYS:
            if key in extra:
                setattr(params, key, extra[key])
        return params

    def _merge_params(self, params_json: dict | None) -> AnalysisParams:
        """Overlay per-run detection overrides onto the session's params.

        Unknown keys raise rather than being dropped, matching the repository
        modules' "unknown field is a caller bug" idiom. Silently discarding them
        would let ``reanalyze_run`` persist a ``params_json`` that contradicts the
        metrics it stored. Calibration (``pixel_scale`` / ``threshold``) is
        session-level and deliberately not overridable per run.

        Note the asymmetry with :meth:`_params_from_session`, which tolerates
        unknown keys: that reads persisted rows, where forward compatibility
        matters, whereas this validates caller input at an API boundary.
        """
        base = self._params if self._params is not None else AnalysisParams()
        merged = replace(base)  # copy — never mutate the session's params in place
        for key, value in (params_json or {}).items():
            if key not in _SESSION_PARAM_KEYS:
                raise ValueError(f"Unknown analysis param: {key!r}. Allowed: {', '.join(_SESSION_PARAM_KEYS)}")
            setattr(merged, key, value)
        return merged


__all__ = ["SessionController", "AnalysisWorker"]
