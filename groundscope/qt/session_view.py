"""Session mode: the dial-in cockpit (spec §2).

Assembles the Phase-6a presentation widgets and the Phase-6b interactive ones into one screen
and wires them to a :class:`~groundscope.qt.session_controller.SessionController`. The controller
is *injected* — ``MainWindow`` owns its lifetime, so the same controller drives the launch rule,
the menu bar and this view.

Layout, top to bottom (spec §2): ``SessionHeader`` / a horizontal ``QSplitter`` of PSD | trend /
the grind-setting prompt / ``ShotRail`` / a thin drop-hint footer. ``InspectDrawer`` is *not* in
that layout: it is a plain child widget, raised and geometry-managed over the chart row (see
:meth:`_position_drawer`), which is what "slides over the chart row" means without a second
window to keep on top and in sync.

**One query per refresh.** :meth:`refresh` issues a single ``repository.session_runs`` call and
feeds the result to both charts and (when rebuilding) the rail. Three consumers, one query — the
naive shape here is three, and on a resumed session with a long shot list that is three full
table scans per shot.

**Rail bookkeeping.** ``ShotRail`` keys chips by source path until a run exists, then by run id,
and exposes no "do you already have this path" query. ``_chip_paths`` is this view's mirror of
which paths it has created a chip for, so ``shot_started`` on a shot that never queued (the
common case — ``shot_queued`` only fires when the queue was busy) still finds a chip to mark, and
a retried path reuses the error chip already standing for it (``_chip_paths`` keeps failures,
so a retry re-marks that chip rather than stacking a second one beside it) instead of silently
landing in the rail's lost-in-flight-chip fallback.

**Writes go through the controller.** This view owns *gestures* — drop targets, tool buttons,
drawer wiring, the overlay cache — and never writes a run row or runs detection itself.
``SessionController`` owns both (``exclude_run``/``include_run``, ``set_run_grind_setting``,
``apply_run_edit``, ``redetect_in_region``, ``erase_in_circle``, ``reanalyze_run``), so there is
one place that decides how a run edit is persisted, how it is announced, and which thread
detection runs on. The remaining ``repository`` calls here are *reads* feeding widgets — see the
one-query note above, which is the reason they stay.

**Threading.** Everything here is main-thread: the controller does its detection off-thread and
delivers results back through queued signals, and every DB call below runs inside a Qt slot on
the main thread.
"""

from __future__ import annotations

import logging
from collections import OrderedDict, deque
from pathlib import Path
from typing import Any

from PIL import Image
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from groundscope.data import repository
from groundscope.data.db import session_scope
from groundscope.qt.constants import NO_OVERLAY_HINT, QUEUED_SHOT_DISCARDED_MARKER
from groundscope.qt.controller import first_image_path_from_mime
from groundscope.qt.dialogs.calibration_sheet import CalibrationSheet
from groundscope.qt.feedback import busy_cursor
from groundscope.qt.run_lifecycle import LoadedRun, load_run, loaded_run_from_model
from groundscope.qt.session_controller import SessionController
from groundscope.qt.widgets.inspect_drawer import InspectDrawer
from groundscope.qt.widgets.session_header import SessionHeader
from groundscope.qt.widgets.session_psd_chart import SessionPsdChart
from groundscope.qt.widgets.shot_rail import ShotRail
from groundscope.qt.widgets.trend_chart import TrendChart

log = logging.getLogger(__name__)

#: Fraction of the chart row's height the inspect drawer covers when open (spec §2: "~80%").
_DRAWER_HEIGHT_FRACTION = 0.8

#: How many analyzed shots keep their ``AnalysisState`` for the inspect drawer's overlay. Raw
#: cluster geometry is never persisted (runs store summary metrics + a binned ``psd_json``), so
#: this cache is the *only* source of detection overlays — and each entry pins a full image plus
#: its per-cluster arrays, which is why it is small and strictly most-recent-wins.
_OVERLAY_CACHE_LIMIT = 3

_DROP_HINT = "Drop image anywhere"


class GrindSettingPrompt(QFrame):
    """Non-modal inline prompt for one shot's grind setting (spec §2's "prompt chip").

    Deliberately not a ``QDialog``: the dial-in loop is shoot → analyze → adjust → repeat, and a
    modal would stop the user zooming a chart or reading the previous shot while this one is
    still being answered. Enter accepts; Escape or Skip dismisses. An empty field accepts as
    "no setting", which is the same outcome as dismissing (spec §6: the run saves with a NULL
    setting rather than being blocked on the answer).
    """

    accepted = Signal(str)  # entered text; "" means "no setting", same as dismissing
    dismissed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("GrindPrompt")
        self.setProperty("grindPrompt", True)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 6, 12, 6)
        layout.setSpacing(8)

        self.label = QLabel()
        self.label.setObjectName("MetricTag")
        layout.addWidget(self.label)

        self.edit = QLineEdit()
        self.edit.setPlaceholderText("Grind setting")
        self.edit.setFixedWidth(160)
        self.edit.returnPressed.connect(self._on_return_pressed)
        layout.addWidget(self.edit)

        self.skip_button = QPushButton("Skip")
        self.skip_button.clicked.connect(lambda: self.dismissed.emit())
        layout.addWidget(self.skip_button)
        layout.addStretch(1)

        self.hide()

    def arm(self, image_path: str, *, initial: str | None = None) -> None:
        self.label.setText(f"Grind setting for {Path(image_path).name}")
        self.edit.setText(initial or "")
        self.edit.selectAll()
        self.show()
        self.edit.setFocus()

    def _on_return_pressed(self) -> None:
        self.accepted.emit(self.edit.text().strip())

    def keyPressEvent(self, event) -> None:  # noqa: ANN001 - Qt override signature
        # QLineEdit ignores Escape, so it bubbles up to here from the focused field.
        if event.key() == Qt.Key.Key_Escape:
            self.dismissed.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class SessionView(QWidget):
    """The Session Cockpit: header, charts, shot rail, drop footer, inspect drawer overlay."""

    #: Routed to the window's status bar. The view has no status bar of its own, and swallowing
    #: these (a cancelled calibration, a vanished watch folder, a failed shot) is exactly the
    #: silent-failure mode spec §6 calls out.
    status_message = Signal(str)

    def __init__(self, controller: SessionController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.controller = controller

        self._runs: list[LoadedRun] = []
        self._session_id: int | None = None
        self._watch_folder: str | None = None
        self._last_grind_setting: str | None = None
        self._last_image_path: str | None = None
        self._inflight_path: str | None = None
        self._chip_paths: set[str] = set()
        self._prompt_queue: deque[str] = deque()
        self._overlay_states: OrderedDict[int, Any] = OrderedDict()

        self.setAcceptDrops(True)
        self._build()
        self._connect()
        self._on_session_changed(controller.active_session)

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------
    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        self.header = SessionHeader()
        layout.addWidget(self.header)

        self.chart_row = QSplitter(Qt.Orientation.Horizontal)
        self.psd_chart = SessionPsdChart()
        self.trend_chart = TrendChart()
        self.chart_row.addWidget(self.psd_chart)
        self.chart_row.addWidget(self.trend_chart)
        # The trend chart is the dial-in surface — "am I converging on target?" — so it takes the
        # dominant share and keeps it through resizes.
        self.chart_row.setStretchFactor(0, 1)
        self.chart_row.setStretchFactor(1, 2)
        self.chart_row.setSizes([400, 800])
        layout.addWidget(self.chart_row, 1)

        self.grind_prompt = GrindSettingPrompt()
        layout.addWidget(self.grind_prompt)

        self.rail = ShotRail()
        layout.addWidget(self.rail)

        self.footer = QLabel(_DROP_HINT)
        self.footer.setObjectName("DropHint")
        layout.addWidget(self.footer)

        # Overlay, not a layout row: parented to the view and positioned by hand over the chart
        # row, so it covers the charts instead of squeezing them.
        self.drawer = InspectDrawer(self)
        self.drawer.hide()

    def _connect(self) -> None:
        controller = self.controller
        controller.session_changed.connect(self._on_session_changed)
        controller.run_changed.connect(self._on_run_changed)
        controller.shots_discarded.connect(self._on_shots_discarded)
        controller.shot_queued.connect(self._on_shot_queued)
        controller.shot_started.connect(self._on_shot_started)
        controller.shot_analyzed.connect(self._on_shot_analyzed)
        controller.shot_finished.connect(self._on_shot_finished)
        controller.shot_failed.connect(self._on_shot_failed)
        controller.needs_calibration.connect(self._on_needs_calibration)
        controller.watch_folder_changed.connect(self._on_watch_folder_changed)
        controller.watch_folder_lost.connect(self._on_watch_folder_lost)

        self.header.recalibrate_requested.connect(self._on_recalibrate_requested)
        self.header.watch_toggled.connect(self._on_watch_toggled)
        self.header.end_session_requested.connect(self._on_end_session_requested)

        self.grind_prompt.accepted.connect(self._on_prompt_accepted)
        self.grind_prompt.dismissed.connect(self._on_prompt_dismissed)

        self.rail.chip_clicked.connect(self._on_chip_clicked)
        self.rail.retry_requested.connect(self._submit)

        self.drawer.reanalyze_requested.connect(self._on_reanalyze_requested)
        self.drawer.exclude_toggled.connect(self._on_exclude_toggled)
        self.drawer.grind_setting_edited.connect(self._on_grind_setting_edited)
        self.drawer.region_selected.connect(self._on_region_selected)
        self.drawer.erase_requested.connect(self._on_erase_requested)

    # ------------------------------------------------------------------
    # Drawer overlay geometry
    # ------------------------------------------------------------------
    def resizeEvent(self, event) -> None:  # noqa: ANN001 - Qt override signature
        super().resizeEvent(event)
        self._position_drawer()

    def _position_drawer(self) -> None:
        """Cover the bottom ~80% of the chart row, full width.

        Anchored to the row's *bottom* edge rather than centred: the drawer conceptually slides
        up from the rail the user just clicked, and leaving the top strip of the charts visible
        keeps the current PSD curve in sight while inspecting a shot.
        """
        row = self.chart_row.geometry()
        height = int(row.height() * _DRAWER_HEIGHT_FRACTION)
        self.drawer.setGeometry(row.x(), row.y() + row.height() - height, row.width(), height)

    # ------------------------------------------------------------------
    # Image intake (drop / watch folder / File ▸ Import Shot)
    # ------------------------------------------------------------------
    def dragEnterEvent(self, event) -> None:  # noqa: ANN001 - Qt override signature
        if first_image_path_from_mime(event.mimeData()) is not None:
            event.acceptProposedAction()
            return
        event.ignore()

    def dropEvent(self, event) -> None:  # noqa: ANN001 - Qt override signature
        path = first_image_path_from_mime(event.mimeData())
        if path is None:
            event.ignore()
            return
        self.receive_image(path)
        event.acceptProposedAction()

    def receive_image(self, path: str) -> None:
        """Single entry point for an arriving shot, whatever brought it in.

        Queued rather than prompted-immediately: a burst (two drops, or a watch folder emptying
        a card) must not have the second image silently replace the first image's pending
        prompt. One prompt at a time, FIFO, every image eventually submitted.
        """
        if self.controller.active_session is None:
            self.status_message.emit("No active session — start one from File ▸ New Session…")
            return
        self._prompt_queue.append(path)
        if not self.grind_prompt.isVisible():
            self._arm_next_prompt()

    def _arm_next_prompt(self) -> None:
        if not self._prompt_queue:
            self.grind_prompt.hide()
            return
        self.grind_prompt.arm(self._prompt_queue[0], initial=self._last_grind_setting)

    def _on_prompt_accepted(self, value: str) -> None:
        setting = value.strip() or None
        if setting is not None:
            self._last_grind_setting = setting
        self._resolve_prompt(setting)

    def _on_prompt_dismissed(self) -> None:
        self._resolve_prompt(None)

    def _resolve_prompt(self, setting: str | None) -> None:
        if not self._prompt_queue:
            return
        path = self._prompt_queue.popleft()
        self.grind_prompt.hide()
        self.controller.set_grind_setting(setting)
        self._submit(path)
        self._arm_next_prompt()

    def _submit(self, path: str) -> None:
        self._last_image_path = path
        try:
            self.controller.submit_shot(path)
        except RuntimeError as exc:  # no active session (raced with End Session)
            self.status_message.emit(str(exc))

    # ------------------------------------------------------------------
    # Calibration
    # ------------------------------------------------------------------
    def _on_needs_calibration(self, path: str) -> None:
        """The session has no pixel scale yet, so this shot routes to the sheet first (spec §6)."""
        # Loading is the caller's job so "couldn't open it" and "you declined it" stay distinct.
        # Folding both into one falsey return told a user who never saw a dialog that they had
        # cancelled one.
        image = self._load_image(path)
        if image is None:
            self.status_message.emit(
                f"Could not open {Path(path).name} — shot discarded; the session is still uncalibrated"
            )
            return
        if not self._run_calibration_sheet(image):
            self.status_message.emit(
                f"Calibration cancelled — {Path(path).name} discarded; the session is still uncalibrated"
            )
            return
        self._submit(path)  # now calibrated; the same shot goes through for real

    def _on_recalibrate_requested(self) -> None:
        path = self._calibration_image_path()
        if path is None:
            self.status_message.emit("Nothing to calibrate from yet — drop a shot first")
            return
        image = self._load_image(path)
        if image is None:
            self.status_message.emit(f"Could not open {Path(path).name}")
            return
        if self._run_calibration_sheet(image):
            self.status_message.emit("Session recalibrated")

    def _run_calibration_sheet(self, image: Image.Image) -> bool:
        """Show the sheet for an already-loaded ``image`` and apply the result.

        Returns True only when the user accepted — a False return means exactly "declined",
        never "something went wrong", so the caller can word its message honestly.
        """
        session = self.controller.active_session
        sheet = CalibrationSheet(
            image,
            initial_threshold=getattr(session, "threshold", None),
            initial_params=getattr(session, "params_json", None),
            parent=self,
        )
        if sheet.exec() != QDialog.DialogCode.Accepted:
            return False
        values = sheet.values()
        self.controller.recalibrate(values.pixel_scale, values.threshold, values.params_json)
        return True

    def _calibration_image_path(self) -> str | None:
        """The most recent shot's image: this session's last arrival, else the newest stored run."""
        if self._last_image_path is not None and Path(self._last_image_path).exists():
            return self._last_image_path
        for run in self._runs:  # session_runs orders newest first
            if Path(run.image_path).exists():
                return run.image_path
        return None

    # ------------------------------------------------------------------
    # Controller → view
    # ------------------------------------------------------------------
    def _on_session_changed(self, session: Any) -> None:
        session_id = getattr(session, "id", None)
        # Everything destructive below hangs off session *identity*, not off the signal. The
        # signal alone does not mean "a different session": ``recalibrate`` re-emits it for the
        # same one, and there is no way to stop a future same-session emitter appearing. Deciding
        # from the id makes that structurally harmless — a same-session emit can never clear the
        # overlay cache (disabling the drawer's tools mid-inspection) nor rebuild the rail
        # (destroying the path-keyed chips of shots still queued or in flight, which no rebuild
        # can restore because their run rows do not exist yet). Run edits do not arrive here at
        # all; they come through ``run_changed``.
        switched = session_id != self._session_id
        if switched:
            self._overlay_states.clear()
            self._prompt_queue.clear()
            self._last_image_path = None
            self._session_id = session_id
        self._watch_folder = getattr(session, "watch_folder", None)

        grinder_name, burr_set_name = self._identity_names(session)
        self.header.update_from_session(session, grinder_name=grinder_name, burr_set_name=burr_set_name)
        self._update_footer()
        if session is None:
            self.grind_prompt.hide()
        if switched:
            # An open drawer shows one run's detection state; a different session (or no session)
            # invalidates it just as thoroughly as the overlay-cache clear a few lines up does —
            # leaving it open would keep showing a run from a session that is no longer active,
            # over charts that just got rebuilt out from under it.
            self.drawer.close()
        self.refresh(rebuild_rail=switched)  # the only destructive rebuild — see refresh()

    def _on_run_changed(self, run_id: int) -> None:
        """One stored run's row changed: repaint the charts and just that run's chip.

        Deliberately *not* a rail rebuild. This is the whole point of the controller emitting
        ``run_changed`` rather than ``session_changed`` for run edits: excluding a run while a
        shot was in flight used to go through :meth:`_on_session_changed`, whose rebuild wiped
        the in-flight shot's path-keyed chip — a chip no rebuild can restore, because the run
        row it would be rebuilt from does not exist yet.
        """
        self.refresh(current_run_id=run_id)
        self._repaint_chip(run_id)

    def refresh(self, *, current_run_id: int | None = None, rebuild_rail: bool = False) -> None:
        """Re-read this session's runs ONCE and repaint everything that draws from them.

        ``rebuild_rail`` defaults to False because rebuilding is *destructive*: ``set_runs``
        clears every chip, including the path-keyed ones for shots still queued or in flight,
        which then have to be re-created by their own signals. Only a genuine session change
        (where those chips belong to the session being left) should pay that. Every other
        caller — a run edit, a completed shot — repaints the charts here and touches just the
        one chip it changed via :meth:`ShotRail.update_run`.
        """
        session = self.controller.active_session
        if session is None:
            self._runs = []
        else:
            with session_scope(self.controller.session_factory) as db:
                # include_excluded: excluded runs stay visible (greyed) in the rail; the charts
                # drop them themselves. Querying twice to get both views would be the second
                # scan this method exists to avoid.
                rows = repository.session_runs(db, session.id, include_excluded=True)
                self._runs = [loaded_run_from_model(row) for row in rows]

        target = self._target()
        self.psd_chart.set_runs(self._runs, target=target, current_run_id=current_run_id)
        self.trend_chart.set_runs(self._runs, target=target)
        if rebuild_rail:
            self.rail.set_runs(self._runs, target=target)
            self._chip_paths.clear()  # set_runs destroys every path-keyed chip

    def _target(self) -> tuple[float | None, float | None] | None:
        session = self.controller.active_session
        if session is None:
            return None
        return (session.target_d50_um, session.target_tolerance_um)

    def _on_shot_queued(self, path: str) -> None:
        self._ensure_chip(path)

    def _on_shot_started(self, path: str) -> None:
        self._ensure_chip(path)
        self.rail.mark_started(path)
        self._inflight_path = path

    def _on_shot_analyzed(self, run_id: int, state: Any) -> None:
        self._overlay_states[run_id] = state
        self._overlay_states.move_to_end(run_id)
        while len(self._overlay_states) > _OVERLAY_CACHE_LIMIT:
            evicted, _state = self._overlay_states.popitem(last=False)
            self._revisit_detection_tools(evicted)  # this run's state just stopped existing
        # ...and this one's just started (or was replaced, when a re-analysis sent us here):
        # if the drawer is open on it, it now has geometry to draw and tools to enable.
        self._revisit_detection_tools(run_id)

    def _on_shot_finished(self, run: Any) -> None:
        self.rail.mark_finished(run, path=self._inflight_path)
        self._chip_paths.discard(self._inflight_path or "")
        self._inflight_path = None
        # Rail already updated in place — rebuilding it here would wipe the queued and error
        # chips for shots this one doesn't know about.
        self.refresh(current_run_id=run.id, rebuild_rail=False)

    def _on_shot_failed(self, path: str, reason: str) -> None:
        self._ensure_chip(path)
        self.rail.mark_failed(path, reason)  # classifies discarded vs. error from the shared marker
        if self._inflight_path == path:
            self._inflight_path = None

        if QUEUED_SHOT_DISCARDED_MARKER not in reason:
            # A genuine failure is one shot's own news: name the file and say it now. A discard
            # says nothing here — the whole burst is reported once by _on_shots_discarded, which
            # the controller emits right after these per-path terminal signals.
            self.status_message.emit(f"{Path(path).name}: {reason}")

    def _on_shots_discarded(self, paths: list[str], cause: str) -> None:
        """Report a whole discard burst in one message, on the next event-loop turn.

        One message per shot would be N emits into a status bar that only ever shows the last, so
        the user would see a single arbitrary filename and no idea three shots went. The
        controller hands the burst and its shared ``cause`` over as data, so nothing here has to
        accumulate emits or parse a reason string to recover why it happened.

        The deferral is still load-bearing, for the *other* half of the problem: discards are
        raised from inside ``end_session``/``start_session``, so the caller that invoked them
        emits its own "Session ended" / "Session started" immediately afterwards — and a status
        bar keeps only the last message. Reporting synchronously means the news that shots were
        dropped is written and then erased before anyone sees it.
        """
        if not paths:
            return
        count = len(paths)
        noun = "shot" if count == 1 else "shots"
        message = f"{cause}; {count} queued {noun} discarded"
        QTimer.singleShot(0, lambda: self.status_message.emit(message))

    def _ensure_chip(self, path: str) -> None:
        if path in self._chip_paths:
            return
        self._chip_paths.add(path)
        self.rail.add_queued(path)

    def _on_watch_folder_changed(self, folder: Any) -> None:
        self._watch_folder = folder
        self.header.set_watch_state(folder)  # never setChecked: that would re-emit watch_toggled
        self._update_footer()

    def _on_watch_folder_lost(self, folder: str) -> None:
        self._watch_folder = None
        self.header.set_watch_state(None)
        self._update_footer()
        self.status_message.emit(f"Watch folder is no longer available: {folder}")

    def _update_footer(self) -> None:
        suffix = f" · watching {self._watch_folder}" if self._watch_folder else ""
        self.footer.setText(f"{_DROP_HINT}{suffix}")

    # ------------------------------------------------------------------
    # Header actions
    # ------------------------------------------------------------------
    def _on_watch_toggled(self, enabled: bool) -> None:
        if not enabled:
            self.controller.disable_watch()
            return
        folder = QFileDialog.getExistingDirectory(self, "Choose Watch Folder", "")
        if not folder:
            self.header.set_watch_state(self._watch_folder)  # cancelled: undo the optimistic check
            return
        try:
            self.controller.enable_watch(folder)
        except (RuntimeError, ValueError) as exc:
            self.status_message.emit(str(exc))
            self.header.set_watch_state(self._watch_folder)

    def _on_end_session_requested(self) -> None:
        if self.controller.active_session is None:
            return
        answer = QMessageBox.question(
            self,
            "End Session",
            "End this session? Shots waiting in the queue are discarded.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.controller.end_session()
        self.status_message.emit("Session ended")

    # ------------------------------------------------------------------
    # Inspect drawer
    # ------------------------------------------------------------------
    def _on_chip_clicked(self, run_id: int) -> None:
        try:
            run = load_run(self.controller.session_factory, run_id)
        except ValueError as exc:
            self.status_message.emit(str(exc))
            return

        image = self._load_image(run.image_path)
        session = self.controller.active_session
        self.drawer.open_for(run, session_params=getattr(session, "params_json", None), image=image)

        self._revisit_detection_tools(run_id)
        self._position_drawer()
        self.drawer.raise_()

    def _on_reanalyze_requested(self, run_id: int, params_json: Any) -> None:
        # params_json is passed through untouched: None means "session params apply" (spec §4),
        # which is a different statement from an explicit dict, so it must not be normalized.
        try:
            with busy_cursor():
                self.controller.reanalyze_run(run_id, params_json)
        except (ValueError, RuntimeError) as exc:
            self.status_message.emit(str(exc))
            return
        # No cache surgery here: reanalyze_run announces its fresh state through shot_analyzed,
        # so _on_shot_analyzed has already refilled the cache and _revisit_detection_tools has
        # already re-decided the drawer against it.
        self.status_message.emit("Run re-analyzed")

    def _repaint_chip(self, run_id: int) -> None:
        """Push one run's freshly-read row back onto its rail chip.

        The targeted alternative to a rail rebuild for the write paths (see :meth:`refresh`).
        Reads from ``self._runs``, which the preceding ``refresh()`` just repopulated, so this
        costs no extra query.
        """
        for run in self._runs:
            if run.id == run_id:
                self.rail.update_run(run)
                return

    def _revisit_detection_tools(self, run_id: int) -> None:
        """Re-decide the open drawer's overlay and tool state for ``run_id``.

        6c.5: the erase/region tools operate on an in-session ``AnalysisState``. A run whose
        state was never cached (resumed session, evicted, legacy row) or whose image cannot be
        read has nothing for them to act on, so they are disabled with a hint rather than
        presented as live controls that quietly do nothing.

        Made at open, but not *only* at open — the cached state behind the decision can vanish
        (LRU eviction while the drawer stays open, which a watch folder delivering a batch is
        enough to cause) or appear (a re-analysis recomputing the geometry) underneath it. Every
        caller routes through here so the two directions cannot drift apart.
        """
        if self.drawer.current_run_id != run_id:
            return
        state = self._overlay_states.get(run_id)
        cluster_data = getattr(state, "cluster_data", None) if state is not None else None
        if self.drawer.viewer.has_image and cluster_data:
            self.drawer.viewer.set_cluster_overlays(cluster_data)
            self.drawer.set_detection_tools_enabled(True)
        else:
            self.drawer.viewer.set_cluster_overlays(None)
            self.drawer.set_detection_tools_enabled(False, hint=NO_OVERLAY_HINT)

    def _on_exclude_toggled(self, run_id: int, excluded: bool) -> None:
        # Both directions go through the controller, which persists and emits run_changed —
        # _on_run_changed then refreshes the charts and repaints this one chip (including its
        # greyed-out state), so there is nothing left to do by hand here.
        if excluded:
            self.controller.exclude_run(run_id)
        else:
            self.controller.include_run(run_id)

    def _on_grind_setting_edited(self, run_id: int, value: Any) -> None:
        self.controller.set_run_grind_setting(run_id, value)

    def _edit_target(self) -> tuple[int, Any] | None:
        """The (run id, cached state) an erase/region gesture applies to, or None with a report.

        The tool buttons are already disabled whenever there is no cached state, so reaching
        here empty-handed means the two got out of sync. Reporting rather than returning
        silently is the backstop for that: a gesture the user made must never just evaporate.
        """
        run_id = self.drawer.current_run_id
        state = self._overlay_states.get(run_id) if run_id is not None else None
        if state is None:
            self.status_message.emit(NO_OVERLAY_HINT)
            return None
        return run_id, state

    def _on_region_selected(self, points: Any) -> None:
        target = self._edit_target()
        if target is None:
            return
        run_id, state = target
        # Synchronous on purpose, matching SessionController.reanalyze_run: this is an explicit
        # user gesture, not the hot shoot-analyze loop, and a region only ever shrinks the work.
        # The cursor is this layer's job — the controller runs the detection, the view says the
        # app is busy.
        try:
            with busy_cursor():
                self.controller.redetect_in_region(state, points)
        except (ValueError, RuntimeError) as exc:  # ControllerError is a RuntimeError
            # Same contract as _on_reanalyze_requested, which wraps the equivalent call: a
            # failure in one must not escape the slot while the other reports it.
            self.status_message.emit(str(exc))
            return
        self.drawer.viewer.set_cluster_overlays(state.cluster_data)
        if not self._persist_edit(run_id, state):
            return
        self.status_message.emit(f"Re-detected inside the region: {state.nclusters} particles")

    def _on_erase_requested(self, x: float, y: float, radius: float) -> None:
        target = self._edit_target()
        if target is None:
            return
        run_id, state = target
        erased = self.controller.erase_in_circle(state, x, y, radius)
        if not erased:
            self.status_message.emit("No particles in that circle")
            return
        self.drawer.viewer.set_cluster_overlays(state.cluster_data)
        if not self._persist_edit(run_id, state):
            return
        self.status_message.emit(f"Erased {erased} particle(s)")

    def _persist_edit(self, run_id: int, state: Any) -> bool:
        """Hand an edited state to the controller to persist; False (and reported) if it can't.

        Reachable failure: the run was deleted out from under the open drawer, so the update
        raises ``Run N not found``. Erasing *every* cluster is not a failure — that persists an
        honestly empty run (see ``SessionController.apply_run_edit``). The boolean keeps the
        caller from following a failed write with a cheerful success message, and the catch
        keeps the failure from escaping a Qt slot.
        """
        try:
            self.controller.apply_run_edit(run_id, state)
        except ValueError as exc:
            self.status_message.emit(str(exc))
            return False
        return True

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _identity_names(self, session: Any) -> tuple[str | None, str | None]:
        """Resolve grinder + burr-set names for the header in one lookup."""
        if session is None:
            return None, None
        with session_scope(self.controller.session_factory) as db:
            burr_set = repository.get_burr_set(db, session.burr_set_id)
            if burr_set is None:
                return None, None
            grinder = repository.get_grinder(db, burr_set.grinder_id)
            return (grinder.name if grinder is not None else None), burr_set.name

    def _load_image(self, path: str | None) -> Image.Image | None:
        """Open and fully read an image, or None if it cannot be read.

        Catches broadly on purpose. The obvious ``(OSError, ValueError)`` misses PIL's
        ``DecompressionBombError``, which derives straight from ``Exception`` — so a
        bomb-sized file would escape a narrow guard and take out the Qt slot that called us.
        Every caller here treats None as "tell the user and carry on", and no failure to read
        one image is worth losing the cockpit over.
        """
        if not path:
            return None
        try:
            image = Image.open(path)
            image.load()  # force the read now, while we can still report the failure
        except Exception:  # noqa: BLE001 - incl. PIL DecompressionBombError; see docstring
            log.warning("Could not read image %s", path, exc_info=True)
            return None
        return image


__all__ = ["GrindSettingPrompt", "SessionView"]
