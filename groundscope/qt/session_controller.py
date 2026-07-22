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
tracking queue depth can decrement on the terminal signals alone. Every discard
reason is built from ``constants.QUEUED_SHOT_DISCARDED_MARKER`` (the distinct
prefix says *which* discard it was; the shared substring is what
``ShotRail.mark_failed`` matches on to render a muted ``discarded`` chip instead
of an alarming ``error`` one) — one string owned in one place, so the producer
here and the consumer there cannot drift apart.

``shot_analyzed`` companion signal: ``shot_finished`` carries the persisted
``SavedRun``, which holds summary metrics and a binned ``psd_json`` but *not*
raw cluster geometry. A cockpit that wants to draw a detection overlay needs the
``AnalysisState`` itself, so the success path emits ``shot_analyzed(run_id,
state)`` immediately *before* ``shot_finished``. It is explicitly NOT a terminal
signal — it fires only on success and never on failure, so queue-depth
accounting must keep counting ``shot_finished``/``shot_failed`` alone. Emitting
it first leaves ``shot_finished`` as the last word on a shot, and means a
consumer reacting to ``shot_finished`` already has the state cached. The worker
never touches the state again after emitting it (see ``AnalysisWorker``), so
retaining it here is safe.

Watch-folder dedup invariant (``_watch_seen`` vs. ``_processed``): ``_processed``
holds only *successfully completed* shots (Phase 3 moved it to the success path
deliberately, so a failed shot stays retryable). That makes it unusable for
watch-folder dedup — a shot that is queued or still in flight is absent from
``_processed``, so a second ``directoryChanged`` while it is still running would
re-submit the same file. ``_watch_seen`` is a separate, watcher-only set that
records every path the watcher has scheduled, at *schedule* time, regardless of
outcome. The two sets are never conflated: ``_processed`` answers "did this shot
finish", ``_watch_seen`` answers "has the watcher already dealt with this path".

Watcher lifetime invariant: the live ``QFileSystemWatcher`` and any pending
debounce ``QTimer``s belong to one session's watch. Every session-lifecycle
transition (``start_session``, ``resume_session``, ``end_session``,
``disable_watch``) tears them down via :meth:`_stop_watcher` before swapping
``_active`` — the watcher analogue of the capture-at-dispatch/discard-queued
hazard above: without it, a debounce timer scheduled under session A could fire
after B is loaded and either misattribute the shot or spuriously trigger B's
calibration gate.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path
from typing import Any

from PySide6.QtCore import QFileSystemWatcher, QObject, QRunnable, QThreadPool, QTimer, Signal
from sqlalchemy.orm import Session as OrmSession
from sqlalchemy.orm import sessionmaker

from groundscope.core.controller import AnalysisController
from groundscope.core.state import AnalysisParams
from groundscope.data import repository
from groundscope.data.db import session_scope
from groundscope.data.models import Session as SessionModel
from groundscope.qt.constants import IMAGE_SUFFIXES, QUEUED_SHOT_DISCARDED_MARKER
from groundscope.qt.run_lifecycle import (
    SavedRun,
    apply_data_dir_env,
    default_qt_session_factory,
    run_metrics_payload,
    save_current_run,
)

log = logging.getLogger(__name__)

# Debounce before submitting a newly-seen watched file: it may still be writing.
_WATCH_DEBOUNCE_MS = 500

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
    shot_analyzed = Signal(int, object)  # (run id, AnalysisState) — NOT terminal; see module docstring
    needs_calibration = Signal(str)  # image path that arrived before calibration
    watch_folder_changed = Signal(object)  # new watch folder (str), or None when disabled
    watch_folder_lost = Signal(str)  # a watched folder vanished (unmounted/deleted)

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
        self._processed: set[str] = set()  # completed shots (retry-safe) — NOT watch dedup, see _watch_seen
        # Keep the in-flight worker alive until its terminal slot runs, so its
        # signals object is never GC'd mid-flight.
        self._active_worker: AnalysisWorker | None = None
        # Watch-folder state. See module docstring for the _watch_seen vs.
        # _processed distinction and the watcher lifetime invariant.
        self._watcher: QFileSystemWatcher | None = None
        self._watch_seen: set[str] = set()
        self._pending_watch_timers: dict[str, QTimer] = {}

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
        notes: str | None = None,
        target_d50_um: float | None = None,
        target_tolerance_um: float | None = None,
        watch_folder: str | None = None,
    ) -> SessionModel:
        with session_scope(self.session_factory) as session:
            row = repository.create_session(
                session,
                int(burr_set_id),
                bean=bean,
                notes=notes,
                target_d50_um=target_d50_um,
                target_tolerance_um=target_tolerance_um,
                watch_folder=watch_folder,
            )
            # Touch the columns we rely on while the row is still attached; with
            # expire_on_commit=False they stay readable after the scope closes.
            _ = (row.id, row.burr_set_id)
        # Queued shots were submitted under the outgoing session; switching away
        # abandons them rather than re-attributing them to the new one.
        self._discard_queued(f"Session changed; {QUEUED_SHOT_DISCARDED_MARKER}")
        self._stop_watcher()  # a fresh session starts with no live watcher of its own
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
            watch_folder = row.watch_folder
        self._discard_queued(f"Session changed; {QUEUED_SHOT_DISCARDED_MARKER}")
        self._stop_watcher()  # drop the outgoing session's watcher before swapping
        self._active = row
        self._pixel_scale = pixel_scale
        self._params = params
        self.session_changed.emit(self._active)
        if watch_folder:
            # Backlog accumulated while the app was closed must not be bulk-imported;
            # enable_watch() re-baselines from the folder's current contents.
            if Path(watch_folder).is_dir():
                self.enable_watch(watch_folder)
            else:
                # Unlike the _on_directory_changed loss path (where the folder
                # demonstrably vanished while being watched), this folder may just
                # not be mounted yet (external drive, NAS share, a relaunch racing
                # the mount). Persisting None here would permanently erase the
                # setting on a transient failure, so leave the row untouched —
                # _stop_watcher(), not disable_watch() — and let a later resume
                # retry.
                self._stop_watcher()
                self.watch_folder_lost.emit(watch_folder)
        return self._active

    def end_session(self) -> None:
        if self._active is None:
            return
        with session_scope(self.session_factory) as session:
            repository.end_session(session, self._active.id)
        # Queued shots belong to the session just ended and there is no calibration
        # left to dispatch them with. A shot already in flight still completes and
        # is saved under its dispatch-time session.
        self._discard_queued(f"Session ended; {QUEUED_SHOT_DISCARDED_MARKER}")
        # Stop watching, but do NOT persist watch_folder=None on the row being
        # ended: a resumed session must still know which folder to re-watch, so
        # this calls _stop_watcher() directly rather than the persisting
        # disable_watch().
        self._stop_watcher()
        self._active = None
        self._pixel_scale = None
        self._params = None
        # Watching genuinely stops even though the ended row keeps its persisted
        # watch_folder (see the _stop_watcher() comment above) — emit so a UI
        # toggle bound to this signal doesn't show a stale "watching" state.
        self.watch_folder_changed.emit(None)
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
    # Watch folder
    # ------------------------------------------------------------------
    def enable_watch(self, folder: str) -> None:
        """Start auto-importing new images that appear in ``folder``.

        Raises ``ValueError`` if the directory does not exist: this is a
        synchronous, caller-supplied argument, so a bad path should surface
        immediately to the caller like any other invalid-argument error (compare
        ``resume_session``'s ``ValueError`` on an unknown id). ``watch_folder_lost``
        is reserved for the asynchronous case — a folder that *was* valid
        vanishing out from under an already-running watch.
        """
        if self._active is None:
            raise RuntimeError("No active session to watch")
        target = Path(folder)
        if not target.is_dir():
            raise ValueError(f"Watch folder does not exist: {folder}")

        if self._watcher is not None and self._active.watch_folder == str(target):
            # Already live-watching this exact folder: treat re-enabling as a
            # no-op rather than tearing down and rebaselining. A rebaseline here
            # would fold any file currently mid-debounce into the fresh baseline
            # (already "seen") without ever submitting it.
            return

        self._stop_watcher()  # drop any previous watcher/timers before rebaselining

        # Baseline the folder's existing contents so enabling a watch on a folder
        # that already holds a backlog of images does not bulk-import its history
        # (e.g. pointing at ~/AirDrop) — only files that appear *after* this point
        # are imported.
        seen = {str(entry) for entry in target.iterdir() if entry.is_file() and entry.suffix.lower() in IMAGE_SUFFIXES}

        # Persist BEFORE installing the watcher: if update_session raises, the
        # controller must not be left actively watching a folder the DB was never
        # told about.
        with session_scope(self.session_factory) as session:
            row = repository.update_session(session, self._active.id, watch_folder=str(target))
            self._active = row

        self._watch_seen = seen
        watcher = QFileSystemWatcher(self)
        watcher.addPath(str(target))
        watcher.directoryChanged.connect(self._on_directory_changed)
        self._watcher = watcher
        self.watch_folder_changed.emit(str(target))

    def disable_watch(self) -> None:
        """Stop watching and persist the change.

        Idempotent — safe to call whether or not a watch is currently active; it
        always ends in the same not-watching state and always emits
        ``watch_folder_changed(None)``, so a UI toggle can bind to it directly
        without first checking prior state.
        """
        self._stop_watcher()
        if self._active is not None and self._active.watch_folder is not None:
            with session_scope(self.session_factory) as session:
                row = repository.update_session(session, self._active.id, watch_folder=None)
                self._active = row
        self.watch_folder_changed.emit(None)

    def _on_directory_changed(self, path: str) -> None:
        folder = Path(path)
        if not folder.is_dir():
            # The watched directory itself vanished (unmounted/deleted): stop
            # watching and let the UI toggle reflect it (spec §6: "the toggle
            # flips off and the status bar reports it").
            self.disable_watch()
            self.watch_folder_lost.emit(path)
            return

        try:
            candidates = [
                entry
                for entry in sorted(folder.iterdir())
                if entry.is_file() and entry.suffix.lower() in IMAGE_SUFFIXES
            ]
        except OSError:
            # is_dir() above can still return True for a brief window before a
            # mid-unmount directory (or one that just lost read permission) fully
            # disappears; iterdir()/is_file() is where that actually surfaces.
            # Treat it the same as the vanished-directory case rather than letting
            # the exception escape this Qt slot.
            self.disable_watch()
            self.watch_folder_lost.emit(path)
            return

        for entry in candidates:
            entry_path = str(entry)
            if entry_path in self._watch_seen:
                continue
            # Record at schedule time, not at fire time, so a second
            # directoryChanged during the debounce window cannot double-schedule
            # this file — this is _watch_seen's whole job (see module docstring).
            self._watch_seen.add(entry_path)
            self._schedule_watch_submit(entry_path)

    def _schedule_watch_submit(self, path: str) -> None:
        """Arm (or re-arm) the debounce timer for ``path``, capturing its current size.

        The captured size is compared against the size at fire time in
        :meth:`_submit_watched_file`; a mismatch means the file is still being
        written, so the timer is re-armed rather than submitting a partial file.
        """
        try:
            size = Path(path).stat().st_size
        except OSError:
            size = -1  # unreadable right now; the fire-time exists() check drops it if still gone
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda p=path, sz=size: self._submit_watched_file(p, sz))
        self._pending_watch_timers[path] = timer  # keep alive until it fires
        timer.start(_WATCH_DEBOUNCE_MS)

    def _submit_watched_file(self, path: str, last_size: int) -> None:
        self._pending_watch_timers.pop(path, None)
        if not Path(path).exists():
            return  # vanished during the debounce window
        if self._active is None or self._pixel_scale is None:
            return  # session ended (or is not yet calibrated) while this was debouncing
        try:
            current_size = Path(path).stat().st_size
        except OSError:
            return  # vanished between the exists() check and stat(); drop silently
        if current_size != last_size:
            # Still growing (e.g. a large TIFF over AirDrop/SMB): re-arm instead of
            # submitting a truncated file. ``path`` stays in _watch_seen throughout,
            # so this is not treated as a "new" file by _on_directory_changed.
            self._schedule_watch_submit(path)
            return
        self.submit_shot(path)

    def _stop_watcher(self) -> None:
        """Tear down the live watcher and any pending debounce timers.

        Internal — no DB write, no signal (see :meth:`disable_watch` for the
        persisting, signal-emitting public counterpart). Called from every
        session-lifecycle transition; see the watcher lifetime invariant in the
        module docstring for why.
        """
        if self._watcher is not None:
            directories = self._watcher.directories()
            if directories:
                self._watcher.removePaths(directories)
            self._watcher.directoryChanged.disconnect(self._on_directory_changed)
            self._watcher.deleteLater()
            self._watcher = None
        for timer in self._pending_watch_timers.values():
            timer.stop()
            timer.deleteLater()
        self._pending_watch_timers.clear()
        self._watch_seen.clear()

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
            self._discard_queued(f"No calibrated session; {QUEUED_SHOT_DISCARDED_MARKER}")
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
            # Non-terminal companion, emitted first so a shot_finished consumer already has
            # the detection geometry cached (see the module docstring's shot_analyzed note).
            # Isolated: this is the only place arbitrary consumer code runs *ahead* of a
            # terminal signal, and a non-terminal companion must never be able to cost a shot
            # its terminal signal.
            #
            # Belt-and-braces, deliberately: on PySide6 6.11 a raising slot is absorbed inside
            # emit() itself (printed via the unraisable hook) and never reaches this except, so
            # today the invariant holds without help and this catch is dead code. It is kept
            # because that behavior is version- and binding-dependent — PyQt aborts the process,
            # and older/other builds propagate out of emit() — and this invariant is too
            # load-bearing to rest on an undocumented property of one binding version. The
            # regression test pins the *invariant* (shot_finished still fires), not this
            # mechanism, so it stays meaningful whichever way a future PySide6 jumps.
            try:
                self.shot_analyzed.emit(saved.id, state)
            except Exception:  # noqa: BLE001 - see above; must not reach the terminal emit
                log.exception("shot_analyzed consumer raised; continuing to shot_finished")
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
