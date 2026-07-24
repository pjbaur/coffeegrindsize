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
here and the consumer there cannot drift apart. ``_discard_queued`` also emits
``shots_discarded(paths, cause)`` *once* per burst, carrying the cause as data:
a whole burst shares one cause, and a consumer that wants to report it once
("Session ended; 3 queued shots discarded") should not have to recover it by
splitting one of the per-path reason strings. The per-path ``shot_failed``
emits are not replaced by it — they are the terminal signals.

``session_changed`` vs. ``run_changed``: ``session_changed`` means "a different
session is active now, or none" and nothing else, because that is the only claim
that justifies a consumer throwing away everything it holds (the cockpit rebuilds
its shot rail from scratch on it, which destroys the chips of shots still queued
or in flight — those have no run row to be rebuilt from). Editing *one* run is a
much smaller claim, so the run-level methods below emit ``run_changed(run_id)``
instead; a consumer repaints that one run and leaves the rest alone.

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
retaining it here is safe. :meth:`reanalyze_run` emits it too, for the same
reason and with the same non-terminal status: it computes exactly the geometry
that cache exists to hold, and no shot was ever queued for it.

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
from groundscope.core.state import AnalysisParams, AnalysisState
from groundscope.data import repository
from groundscope.data.db import session_scope
from groundscope.data.models import Session as SessionModel
from groundscope.qt.constants import IMAGE_SUFFIXES, QUEUED_SHOT_DISCARDED_MARKER
from groundscope.qt.controller import polygon_arrays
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

    def run(self) -> None:
        # One-terminal-signal-per-run guarantee (module docstring's signal-accounting invariant):
        # `emitted` is set the instant either branch below fires, and the `finally` falls back to
        # a generic `failed` if it is still False — the only way that happens is a BaseException
        # that is not an Exception (e.g. something exotic) escaping the try/except entirely,
        # which would otherwise emit nothing and wedge `_busy=True` against an idle pool forever.
        emitted = False
        try:
            ctrl = AnalysisController()  # fresh per shot — no shared state
            ctrl.load_image(self._image_path)
            ctrl.state.params = self._params  # session pixel_scale + params
            ctrl.apply_threshold()
            ctrl.detect_particles()
            if not ctrl.state.nclusters:
                self.signals.failed.emit("No particles detected")
                emitted = True
                return
            self.signals.finished.emit(ctrl.state)
            emitted = True
        except Exception as exc:  # ControllerError, OSError, PIL errors, ...
            self.signals.failed.emit(str(exc))
            emitted = True
        finally:
            if not emitted:
                self.signals.failed.emit("Worker failed unexpectedly")


class SessionController(QObject):
    """Own the active session and drive a serial, off-thread shot queue."""

    session_changed = Signal(object)  # a DIFFERENT session is active now (or None) — see module docstring
    run_changed = Signal(int)  # run id — one stored run's row was edited; NOT a session change
    shot_started = Signal(str)  # image path being analyzed
    shot_finished = Signal(object)  # SavedRun
    shot_failed = Signal(str, str)  # (image_path, error message)
    shot_queued = Signal(str)  # image path enqueued while busy
    shot_analyzed = Signal(int, object)  # (run id, AnalysisState) — NOT terminal; see module docstring
    shots_discarded = Signal(list, str)  # (discarded paths, shared cause) — companion to shot_failed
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

    @property
    def is_watching(self) -> bool:
        """Whether a watcher is actually live right now.

        Distinct from ``active_session.watch_folder``, which is only what the row *asks* for: a
        folder that isn't mounted yet stays on the row (so a later resume retries) while nothing
        watches it. Callers wanting to report the truth must ask this, not the row.
        """
        return self._watcher is not None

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
        self._discard_queued("Session changed")
        self._stop_watcher()  # a fresh session starts with no live watcher of its own
        self._active = row
        self._pixel_scale = None  # a new session is uncalibrated
        self._params = None
        self.session_changed.emit(self._active)
        # ``watch_folder`` was persisted onto the row above; something has to actually watch it,
        # or the header reads the row and announces a watch nothing is performing. Same call,
        # same branches as resume_session — the two used to disagree about what the identical
        # argument meant.
        self._start_watch_from_row(watch_folder)
        return self._active

    def resume_session(self, session_id: int) -> SessionModel:
        with session_scope(self.session_factory) as session:
            row = repository.get_session(session, int(session_id))
            if row is None:
                raise ValueError(f"Session {session_id} not found")
            pixel_scale = row.pixel_scale
            params = self._params_from_session(row)
            watch_folder = row.watch_folder
        self._discard_queued("Session changed")
        self._stop_watcher()  # drop the outgoing session's watcher before swapping
        self._active = row
        self._pixel_scale = pixel_scale
        self._params = params
        self.session_changed.emit(self._active)
        self._start_watch_from_row(watch_folder)
        return self._active

    def _start_watch_from_row(self, watch_folder: str | None) -> None:
        """Bring a session's persisted ``watch_folder`` to life, or report that it can't be.

        Shared by :meth:`start_session` and :meth:`resume_session`: both land on a row that may
        carry a folder, and a row saying "watching X" while nothing watches X is the failure
        mode. Call it *after* ``session_changed`` so a consumer has the session before it hears
        about its watch.
        """
        if not watch_folder:
            return
        if Path(watch_folder).is_dir():
            try:
                # Backlog accumulated while the app was closed must not be bulk-imported;
                # enable_watch() re-baselines from the folder's current contents.
                self.enable_watch(watch_folder)
            except (OSError, ValueError, RuntimeError):
                # is_dir() is not a guarantee: iterdir() still raises PermissionError on an
                # unreadable directory, update_session can fail, and the directory can vanish
                # between the two checks. Falling through to the not-available branch keeps the
                # failure *inside* the session transition — letting it escape would abort the
                # caller partway through starting a session that has already been created and
                # announced, leaving the UI half-switched.
                log.exception("Watch folder could not be enabled: %s", watch_folder)
            else:
                return
        # Unlike the _on_directory_changed loss path (where the folder demonstrably vanished
        # while being watched), this folder may just not be mounted yet (external drive, NAS
        # share, a relaunch racing the mount). Persisting None here would permanently erase the
        # setting on a transient failure, so leave the row untouched — _stop_watcher(), not
        # disable_watch() — and let a later resume retry.
        self._stop_watcher()
        self.watch_folder_lost.emit(watch_folder)

    def end_session(self) -> None:
        if self._active is None:
            return
        with session_scope(self.session_factory) as session:
            repository.end_session(session, self._active.id)
        # Queued shots belong to the session just ended and there is no calibration
        # left to dispatch them with. A shot already in flight still completes and
        # is saved under its dispatch-time session.
        self._discard_queued("Session ended")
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
    #
    # Every write to a stored run goes through here rather than through the view
    # reaching into ``repository`` itself: one place decides how a run edit is
    # persisted and how it is announced (``run_changed``, never
    # ``session_changed`` — see the module docstring). The two detection helpers
    # sit here for the same reason, so *all* detection is behind one threading
    # policy: the shot loop runs off-thread, these explicit single-image gestures
    # run synchronously on the caller's thread (they are cheaper than the
    # ``reanalyze_run`` precedent, which has always been synchronous, and the
    # caller shows a wait cursor).
    # ------------------------------------------------------------------
    def exclude_run(self, run_id: int) -> None:
        """Drop a run from the session's charts and stats; it stays visible, greyed."""
        self._set_run_excluded(run_id, True)

    def include_run(self, run_id: int) -> None:
        """Un-exclude a run — the counterpart to :meth:`exclude_run`."""
        self._set_run_excluded(run_id, False)

    def _set_run_excluded(self, run_id: int, value: bool) -> None:
        with session_scope(self.session_factory) as session:
            repository.set_run_excluded(session, int(run_id), value)
        self.run_changed.emit(int(run_id))

    def set_run_grind_setting(self, run_id: int, value: str | None) -> None:
        """Persist a corrected grind setting for one run.

        Not merely cosmetic, which is why it signals: the cockpit's trend chart plots against
        the numeric grind setting only while *every* run's setting parses, so one edit can
        rescale the whole axis.
        """
        with session_scope(self.session_factory) as session:
            repository.update_run(session, int(run_id), grind_setting=value)
        self.run_changed.emit(int(run_id))

    def apply_run_edit(self, run_id: int, state: AnalysisState) -> None:
        """Persist metrics recomputed from a manually edited ``AnalysisState``.

        The edit itself (erased clusters, a region polygon) is *not* stored — spec §4 persists
        no cluster geometry — so a later :meth:`reanalyze_run` recomputes from the image and
        drops it. Persisting the resulting metrics is still right: they are what the charts, the
        rail badge and the library read, and leaving those describing detection the user has
        just overruled would be the worse lie. ``edited`` is the row's record that this
        happened, since nothing else survives to say so.

        An edit that erased *everything* is persisted, not rejected: the metrics layer answers a
        zero-cluster state with n=0 and no percentiles rather than raising, so the row goes
        honestly empty and ``edited`` is what says the emptiness was deliberate. ``ValueError``
        still comes out of the update when the run no longer exists.
        """
        payload = run_metrics_payload(state)  # before the write, so a raise leaves no partial edit
        with session_scope(self.session_factory) as session:
            repository.update_run(session, int(run_id), edited=True, **payload)
        self.run_changed.emit(int(run_id))

    def redetect_in_region(self, state: AnalysisState, points: Any) -> None:
        """Re-run detection over ``state``, restricted to the polygon in ``points``.

        ``points`` is an ``ImageViewer`` region selection — a list of ``(x, y)`` image
        coordinates, or ``None``/too few points to clear the region and use the whole image.
        Mutates ``state`` in place (the caller owns it and redraws its overlay from it) and
        writes nothing: persisting is :meth:`apply_run_edit`'s job, kept separate because the
        erase path only persists when it actually removed something.
        """
        alpha, beta = polygon_arrays(points)
        ctrl = AnalysisController(state)
        ctrl.set_region_polygon(alpha, beta)
        ctrl.apply_threshold()
        ctrl.detect_particles()

    def erase_in_circle(self, state: AnalysisState, x: float, y: float, radius: float) -> int:
        """Remove clusters under an erase gesture from ``state``; returns how many went.

        Mutates ``state`` in place and writes nothing — see :meth:`redetect_in_region`.
        """
        return AnalysisController(state).erase_in_circle(x, y, radius)

    def reanalyze_run(self, run_id: int, params_json: dict | None) -> None:
        """Re-run detection for a stored run synchronously (user-initiated, not the hot loop)."""
        with session_scope(self.session_factory) as session:
            run = repository.get_run(session, int(run_id))
            if run is None:
                raise ValueError(f"Run {run_id} not found")
            image_path = run.image_path
            base = self._base_params_for_run(session, run)

        params = self._merge_params(params_json, base=base)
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
                # A re-analysis recomputes from the stored image, superseding whatever manual
                # edit the marker was recording — so the marker goes with it.
                edited=False,
                **run_metrics_payload(ctrl.state),
            )
        # Fresh geometry exists and nothing else will ever produce it for this run, so hand it
        # to the overlay cache the same way the shot path does. Guarded for the same reason:
        # this companion runs arbitrary consumer code ahead of run_changed and must not be able
        # to cost the run its notification (see _on_shot_finished for the full rationale).
        try:
            self.shot_analyzed.emit(int(run_id), ctrl.state)
        except Exception:  # noqa: BLE001 - must not reach the run_changed emit
            log.exception("shot_analyzed consumer raised; continuing to run_changed")
        self.run_changed.emit(int(run_id))

    # ------------------------------------------------------------------
    # Queue engine
    # ------------------------------------------------------------------
    def _start_next(self) -> None:
        if not self._queue:
            return
        if self._active is None or self._params is None:
            # Defensive: the session lifecycle methods already discard the queue,
            # so this should be unreachable. Drop rather than dispatch with no params.
            self._discard_queued("No calibrated session")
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

    def _discard_queued(self, cause: str) -> None:
        """Drop every queued path, emitting one terminal signal per discarded shot.

        Keeps signal accounting balanced: every path that emitted ``shot_queued``
        eventually emits exactly one terminal signal (``shot_finished`` or
        ``shot_failed``), so a consumer tracking queue depth never strands a
        pending entry. The queue is cleared before emitting so a consumer that
        re-enters ``submit_shot`` from its slot is not wiped out.

        ``cause`` is the human-readable reason for the whole burst ("Session
        ended"). Each path's ``shot_failed`` reason is that cause plus the shared
        ``QUEUED_SHOT_DISCARDED_MARKER``, and the burst is then announced once via
        ``shots_discarded(paths, cause)`` so a consumer summarizing it gets the
        cause as data instead of parsing it back out of a reason string.
        """
        if not self._queue:
            return
        discarded = list(self._queue)
        self._queue.clear()
        reason = f"{cause}; {QUEUED_SHOT_DISCARDED_MARKER}"
        for path in discarded:
            self.shot_failed.emit(path, reason)
        # Guarded for the same reason shot_analyzed is, only more so: this runs arbitrary
        # consumer code from inside a session transition, *before* _active is reassigned. A
        # raising consumer escaping here would abandon end_session halfway, leaving _active
        # pointing at a session the caller believes has ended.
        try:
            self.shots_discarded.emit(discarded, cause)
        except Exception:  # noqa: BLE001 - must not abort the session transition around us
            log.exception("shots_discarded consumer raised; continuing the session transition")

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

    def _base_params_for_run(self, session: OrmSession, run: Any) -> AnalysisParams:
        """Calibration + params to re-analyze ``run`` under: *its own* session's, not the active one.

        In the cockpit the two are the same thing — every run in the rail belongs to the active
        session, and ``recalibrate`` writes its new values to that session's row as well as to
        ``self._params``, so reading either gives the same answer. Library mode is where they
        diverge: a run is inspected and re-analyzed from a detail pane while a *different*
        session, or none at all, is active. Taking ``self._params`` there would re-run detection
        under the wrong calibration and persist metrics computed at the wrong pixel scale — or,
        with the default ``pixel_scale=None``, fail outright in the metrics layer.

        Falls back to the active session's params, then to defaults, for a run with no session of
        its own (a legacy row, spec §4). Nothing recorded the calibration those were analyzed
        under, so there is no better answer to give than the current one.
        """
        session_id = getattr(run, "session_id", None)
        if session_id is not None:
            row = repository.get_session(session, int(session_id))
            if row is not None:
                return self._params_from_session(row)
        return self._params if self._params is not None else AnalysisParams()

    def _merge_params(self, params_json: dict | None, *, base: AnalysisParams | None = None) -> AnalysisParams:
        """Overlay per-run detection overrides onto ``base`` (default: the active session's params).

        Unknown keys raise rather than being dropped, matching the repository
        modules' "unknown field is a caller bug" idiom. Silently discarding them
        would let ``reanalyze_run`` persist a ``params_json`` that contradicts the
        metrics it stored. Calibration (``pixel_scale`` / ``threshold``) is
        session-level and deliberately not overridable per run.

        Note the asymmetry with :meth:`_params_from_session`, which tolerates
        unknown keys: that reads persisted rows, where forward compatibility
        matters, whereas this validates caller input at an API boundary.
        """
        if base is None:
            base = self._params if self._params is not None else AnalysisParams()
        merged = replace(base)  # copy — never mutate the session's params in place
        for key, value in (params_json or {}).items():
            if key not in _SESSION_PARAM_KEYS:
                raise ValueError(f"Unknown analysis param: {key!r}. Allowed: {', '.join(_SESSION_PARAM_KEYS)}")
            setattr(merged, key, value)
        return merged


__all__ = ["SessionController", "AnalysisWorker"]
