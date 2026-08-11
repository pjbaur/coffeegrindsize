"""Library mode: the collection tree on the left, a detail pane on the right (spec §3).

Phase 5 parked the whole pre-redesign central layout in here — an ``ImageViewer``, four metric
cards and a ``HistogramPanel`` driven by ``QtAnalysisController`` — as a transitional measure
while Session mode was still a stub. Phase 7b-2 replaces that with what spec §3 actually
describes: a ``QSplitter`` of the 7b-1 ``Sidebar`` and a ``QStackedWidget`` of one small detail
pane per node kind, swapped from the sidebar's selection signals — plus, as of the 2026-08-10
cross-session compare overlay, a ``ComparePane`` for the sidebar's multi-select.

**This view reads; it does not write.** Every query the panes need is issued here (the panes
themselves are database-free, which is what makes them testable against plain namespaces), but
every *write* — excluding a run, editing a grind setting, re-analyzing — goes through the
injected :class:`~groundscope.qt.session_controller.SessionController`, the same one the cockpit
uses. One place decides how a run edit is persisted and announced; deletes and renames stay with
``MainWindow``, which owns the tree refresh they invalidate.

**The inspect drawer lives here too.** Retiring the Phase-5 Analyze menu (7b-2.4) removed the
only route to erase/region/re-analysis for a *stored* run, so Run detail's "Open Inspect" has to
be a real successor rather than a link to one. The drawer is the same ``InspectDrawer`` widget
the cockpit uses, overlaid on the detail stack; the bookkeeping around it is deliberately
smaller (one cached ``AnalysisState``, no shot queue, no rail) because Library inspects one run
at a time and never analyzes a new one.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Any

from PIL import Image
from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from groundscope.data import repository
from groundscope.data.db import session_scope
from groundscope.qt.constants import NO_OVERLAY_HINT
from groundscope.qt.feedback import busy_cursor
from groundscope.qt.library import (
    BurrSetDetailPane,
    CompareEntry,
    ComparePane,
    PlaceholderPane,
    RunDetailPane,
    RunTablePane,
    SessionDetailPane,
)
from groundscope.qt.library._common import EMPTY, format_datetime, format_target, session_target
from groundscope.qt.run_lifecycle import load_run, loaded_run_from_model
from groundscope.qt.session_controller import SessionController
from groundscope.qt.widgets.compare_charts import assign_series_colors, median_d50
from groundscope.qt.widgets.inspect_drawer import InspectDrawer
from groundscope.qt.widgets.sidebar import (
    NODE_ALL_SAMPLES,
    NODE_BURR_SET,
    NODE_FAVORITES,
    NODE_GRINDER,
    NODE_RUN,
    NODE_SESSION,
    Sidebar,
)

log = logging.getLogger(__name__)

#: Fraction of the detail pane's height the inspect drawer covers, matching the cockpit's.
_DRAWER_HEIGHT_FRACTION = 0.8

_START_SESSION_HINT = "No session is running. Start one to record shots."

_COMPARE = "compare"
_COMPARE_LIMIT_HINT = "Compare holds up to 4 sessions."


class LibraryView(QWidget):
    """Tree + detail browser for everything already recorded."""

    #: Spec §1's empty-library entry point: Library mode is where you land with nothing running.
    start_session_requested = Signal()
    resume_session_requested = Signal(int)  # session id
    status_message = Signal(str)

    def __init__(self, controller: SessionController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.controller = controller
        self._selection: tuple[str, int | tuple[int, ...] | None] | None = None
        self._compare_colors: dict[int, str] = {}
        # At most one run's detection geometry, for the drawer's region/erase tools. The cockpit
        # keeps a small LRU because it analyzes a stream of shots; Library only ever produces one
        # state at a time (a Re-analyze the user just asked for), so a single slot is the whole
        # requirement and an LRU here would be machinery with nothing to manage.
        self._overlay_state: tuple[int, Any] | None = None

        self._build()
        self._connect()
        self.refresh_session_state()

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)

        self.start_session_row = QWidget()
        start_layout = QHBoxLayout(self.start_session_row)
        start_layout.setContentsMargins(12, 8, 12, 0)
        self.start_session_button = QPushButton("Start Session")
        self.start_session_button.setProperty("primary", True)
        start_layout.addWidget(self.start_session_button)
        self.start_session_hint = QLabel(_START_SESSION_HINT)
        self.start_session_hint.setObjectName("MetricTag")
        start_layout.addWidget(self.start_session_hint)
        start_layout.addStretch(1)
        outer.addWidget(self.start_session_row)

        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.sidebar = Sidebar()
        self.splitter.addWidget(self.sidebar)

        self.detail_stack = QStackedWidget()
        self.placeholder_pane = PlaceholderPane()
        self.run_pane = RunDetailPane()
        self.session_pane = SessionDetailPane()
        self.burr_set_pane = BurrSetDetailPane()
        self.run_table_pane = RunTablePane()
        self.compare_pane = ComparePane()
        for pane in (
            self.placeholder_pane,
            self.run_pane,
            self.session_pane,
            self.burr_set_pane,
            self.run_table_pane,
            self.compare_pane,
        ):
            self.detail_stack.addWidget(pane)
        self.splitter.addWidget(self.detail_stack)

        self.splitter.setSizes([280, 1100])
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        outer.addWidget(self.splitter, 1)

        # Overlay, not a layout row — see the module docstring and _position_drawer.
        self.drawer = InspectDrawer(self)
        self.drawer.hide()

    def _connect(self) -> None:
        self.sidebar.run_selected.connect(self.show_run)
        self.sidebar.run_open_requested.connect(self.show_run)
        # 7b-1 emitted session_selected with nothing listening; this is its consumer.
        self.sidebar.session_selected.connect(self.show_session)
        self.sidebar.burr_set_selected.connect(self.show_burr_set)
        self.sidebar.grinder_selected.connect(self.show_grinder)
        self.sidebar.all_samples_requested.connect(self.show_all_samples)
        self.sidebar.favorites_requested.connect(self.show_favorites)
        self.sidebar.compare_requested.connect(self.show_compare)
        self.sidebar.compare_limit_hit.connect(self._on_compare_limit_hit)

        self.start_session_button.clicked.connect(self.start_session_requested)
        self.run_pane.open_inspect_requested.connect(self.open_inspect)
        self.session_pane.resume_requested.connect(self.resume_session_requested)
        self.burr_set_pane.session_activated.connect(self._activate_session)
        self.run_table_pane.run_activated.connect(self._activate_run)

        self.drawer.reanalyze_requested.connect(self._on_reanalyze_requested)
        self.drawer.exclude_toggled.connect(self._on_exclude_toggled)
        self.drawer.grind_setting_edited.connect(self._on_grind_setting_edited)
        self.drawer.region_selected.connect(self._on_region_selected)
        self.drawer.erase_requested.connect(self._on_erase_requested)

        self.controller.run_changed.connect(self._on_run_changed)
        self.controller.shot_analyzed.connect(self._on_shot_analyzed)
        self.controller.session_changed.connect(self._on_session_changed)

    # ------------------------------------------------------------------
    # Selection → detail pane
    # ------------------------------------------------------------------
    def show_run(self, run_id: int) -> None:
        self._selection = (NODE_RUN, int(run_id))
        self._render_selection()

    def show_session(self, session_id: int) -> None:
        self._selection = (NODE_SESSION, int(session_id))
        self._render_selection()

    def show_burr_set(self, burr_set_id: int) -> None:
        self._selection = (NODE_BURR_SET, int(burr_set_id))
        self._render_selection()

    def show_grinder(self, grinder_id: int) -> None:
        self._selection = (NODE_GRINDER, int(grinder_id))
        self._render_selection()

    def show_all_samples(self) -> None:
        self._selection = (NODE_ALL_SAMPLES, None)
        self._render_selection()

    def show_favorites(self) -> None:
        self._selection = (NODE_FAVORITES, None)
        self._render_selection()

    def show_compare(self, session_ids: list) -> None:
        self._selection = (_COMPARE, tuple(int(session_id) for session_id in session_ids))
        self._render_selection()

    def _on_compare_limit_hit(self) -> None:
        self.status_message.emit(_COMPARE_LIMIT_HINT)

    def clear_selection(self) -> None:
        """Drop back to the neutral pane — what a delete leaves behind."""
        self._selection = None
        self._render_selection()

    def refresh(self) -> None:
        """Re-read and re-render whatever is currently selected (post-delete, post-edit)."""
        self._render_selection()

    def _render_selection(self) -> None:
        if self._selection is None:
            self._show_placeholder()
            return
        kind, node_id = self._selection
        if kind == NODE_RUN and node_id is not None:
            self._render_run(node_id)
        elif kind == NODE_SESSION and node_id is not None:
            self._render_session(node_id)
        elif kind == NODE_BURR_SET and node_id is not None:
            self._render_burr_set(node_id)
        elif kind == NODE_GRINDER and node_id is not None:
            self._render_grinder(node_id)
        elif kind == NODE_ALL_SAMPLES:
            self._render_flat_runs("All Samples", repository.list_all_runs)
        elif kind == NODE_FAVORITES:
            self._render_flat_runs("Favorites", repository.list_favorites)
        elif kind == _COMPARE and node_id:
            self._render_compare(node_id)
        else:
            self._show_placeholder()

    def _render_run(self, run_id: int) -> None:
        with session_scope(self.controller.session_factory) as db:
            row = repository.get_run(db, run_id)
            if row is None:
                self._show_placeholder()
                return
            run = loaded_run_from_model(row)
            # A legacy run (NULL session_id, spec §4) has no session and therefore no target;
            # it still renders, just without a hit/miss band.
            session = repository.get_session(db, run.session_id) if run.session_id is not None else None
            target = session_target(session)
        self.run_pane.set_run(run, target=target)
        self.detail_stack.setCurrentWidget(self.run_pane)

    def _render_session(self, session_id: int) -> None:
        with session_scope(self.controller.session_factory) as db:
            session = repository.get_session(db, session_id)
            if session is None:
                self._show_placeholder()
                return
            # include_excluded: the run table's job is partly to show that a run WAS excluded.
            runs = [
                loaded_run_from_model(row) for row in repository.session_runs(db, session_id, include_excluded=True)
            ]
            siblings = repository.list_sessions(db, session.burr_set_id)  # newest first
            is_latest = bool(siblings) and int(siblings[0].id) == int(session_id)
        self.session_pane.set_session(session, runs, is_latest=is_latest)
        self.detail_stack.setCurrentWidget(self.session_pane)

    def _render_burr_set(self, burr_set_id: int) -> None:
        with session_scope(self.controller.session_factory) as db:
            burr_set = repository.get_burr_set(db, burr_set_id)
            if burr_set is None:
                self._show_placeholder()
                return
            sessions = repository.list_sessions(db, burr_set_id)
            # One query per session: a burr set holds a handful of sessions, and reading
            # ``session.runs`` instead would lazy-load a relationship off a row that is about
            # to be detached. Rows are snapshotted via ``loaded_run_from_model`` inside the
            # scope so the pane's table (run counts) and drift chart read plain objects.
            runs_by_session = {
                int(session.id): [
                    loaded_run_from_model(row) for row in repository.session_runs(db, session.id, include_excluded=True)
                ]
                for session in sessions
            }
        self.burr_set_pane.set_burr_set(burr_set, sessions, runs_by_session)
        self.detail_stack.setCurrentWidget(self.burr_set_pane)

    def _render_compare(self, session_ids: tuple[int, ...]) -> None:
        """Build one ``CompareEntry`` per surviving session, entirely inside the DB scope.

        A missing session (deleted mid-compare) is silently dropped; fewer than two survivors
        means there is nothing to compare and the placeholder takes over. Colors are assigned
        AFTER survivors are known so a deleted session frees its ``theme.SERIES`` slot.
        """
        raw: list[tuple[Any, list[Any]]] = []
        with session_scope(self.controller.session_factory) as db:
            for session_id in session_ids:
                session = repository.get_session(db, session_id)
                if session is None:
                    continue
                runs = [
                    loaded_run_from_model(row)
                    for row in repository.session_runs(db, session_id, include_excluded=True)
                ]
                burr_set = repository.get_burr_set(db, session.burr_set_id)
                grinder = repository.get_grinder(db, burr_set.grinder_id) if burr_set is not None else None
                label = format_datetime(getattr(session, "started_at", None), fmt="%Y-%m-%d")
                bean = str(getattr(session, "bean", None) or "").strip()
                if bean:
                    label = f"{label} · {bean}"
                info = SimpleNamespace(
                    id=int(session.id),
                    label=label,
                    grinder_name=str(getattr(grinder, "name", None) or EMPTY),
                    burr_set_name=str(getattr(burr_set, "name", None) or EMPTY),
                    target_text=format_target(session_target(session)),
                )
                raw.append((info, runs))
        if len(raw) < 2:
            self._show_placeholder()
            return

        self._compare_colors = assign_series_colors([info.id for info, _runs in raw], self._compare_colors)
        entries = [
            CompareEntry(
                session_id=info.id,
                label=info.label,
                color=self._compare_colors[info.id],
                runs=runs,
                grinder_name=info.grinder_name,
                burr_set_name=info.burr_set_name,
                median_d50_um=median_d50(runs),
                target_text=info.target_text,
            )
            for info, runs in raw
        ]
        self.compare_pane.set_sessions(entries)
        self.detail_stack.setCurrentWidget(self.compare_pane)

    def _render_grinder(self, grinder_id: int) -> None:
        with session_scope(self.controller.session_factory) as db:
            grinder = repository.get_grinder(db, grinder_id)
            if grinder is None:
                self._show_placeholder()
                return
            title = str(grinder.name or "Unnamed grinder")
            runs = [
                loaded_run_from_model(row)
                for burr_set in repository.list_burr_sets(db, grinder_id)
                for row in repository.list_runs_for_burr_set(db, burr_set.id)
            ]
        self.run_table_pane.set_runs(title, runs)
        self.detail_stack.setCurrentWidget(self.run_table_pane)

    def _render_flat_runs(self, title: str, query: Any) -> None:
        with session_scope(self.controller.session_factory) as db:
            runs = [loaded_run_from_model(row) for row in query(db)]
        self.run_table_pane.set_runs(title, runs)
        self.detail_stack.setCurrentWidget(self.run_table_pane)

    def _show_placeholder(self) -> None:
        self.detail_stack.setCurrentWidget(self.placeholder_pane)

    def _activate_session(self, session_id: int) -> None:
        """Drill into a session from the burr-set pane, keeping the tree selection in step."""
        self.sidebar.select_node(NODE_SESSION, int(session_id))
        self.show_session(session_id)

    def _activate_run(self, run_id: int) -> None:
        self.sidebar.select_node(NODE_RUN, int(run_id))
        self.show_run(run_id)

    # ------------------------------------------------------------------
    # Start Session affordance (spec §1's launch rule)
    # ------------------------------------------------------------------
    def refresh_session_state(self) -> None:
        """Show "Start Session" exactly when there is no session to return to.

        Two sources, because neither alone is the whole answer: the controller knows what is
        running *now* (including a resumed session, which keeps its ``ended_at`` and so is not
        ``active_session_any``'s idea of active), and the row query catches an unended session
        left behind by a previous launch that the launch rule has not resumed yet.
        """
        with session_scope(self.controller.session_factory) as db:
            has_active = self.controller.active_session is not None or repository.active_session_any(db) is not None
            empty_library = not repository.list_grinders(db)
        self.start_session_row.setVisible(not has_active)
        self.placeholder_pane.set_empty_library(empty_library)

    def _on_session_changed(self, _session: Any) -> None:
        self.refresh_session_state()
        self._render_selection()

    # ------------------------------------------------------------------
    # Inspect drawer
    # ------------------------------------------------------------------
    def open_inspect(self, run_id: int) -> None:
        """Open the inspect drawer over the detail pane for one stored run."""
        try:
            run = load_run(self.controller.session_factory, run_id)
        except ValueError as exc:
            self.status_message.emit(str(exc))
            return

        with session_scope(self.controller.session_factory) as db:
            session = repository.get_session(db, run.session_id) if run.session_id is not None else None
            session_params = None if session is None else session.params_json

        image = self._load_image(run.image_path)
        self.drawer.open_for(run, session_params=session_params, image=image)
        self._revisit_detection_tools(run_id)
        self._position_drawer()
        self.drawer.raise_()

    def resizeEvent(self, event) -> None:  # noqa: ANN001 - Qt override signature
        super().resizeEvent(event)
        self._position_drawer()

    def _position_drawer(self) -> None:
        """Cover the bottom ~80% of the detail pane, anchored to its bottom edge like the cockpit's."""
        origin = self.detail_stack.mapTo(self, QPoint(0, 0))
        width = self.detail_stack.width()
        full_height = self.detail_stack.height()
        height = int(full_height * _DRAWER_HEIGHT_FRACTION)
        self.drawer.setGeometry(origin.x(), origin.y() + full_height - height, width, height)

    def _revisit_detection_tools(self, run_id: int) -> None:
        """Re-decide the open drawer's overlay and tool state for ``run_id``.

        Same rule the cockpit applies (``SessionView._revisit_detection_tools``): the region and
        erase tools act on an ``AnalysisState`` that is never persisted, so they are live only
        while this view is still holding one for the run on screen. Presenting them as enabled
        otherwise would be a control that silently does nothing.
        """
        if self.drawer.current_run_id != run_id:
            return
        state = self._overlay_state[1] if self._overlay_state is not None and self._overlay_state[0] == run_id else None
        cluster_data = getattr(state, "cluster_data", None) if state is not None else None
        if self.drawer.viewer.has_image and cluster_data:
            self.drawer.viewer.set_cluster_overlays(cluster_data)
            self.drawer.set_detection_tools_enabled(True)
        else:
            self.drawer.viewer.set_cluster_overlays(None)
            self.drawer.set_detection_tools_enabled(False, hint=NO_OVERLAY_HINT)

    def _on_shot_analyzed(self, run_id: int, state: Any) -> None:
        """Cache the fresh state, evicting whatever run held the single slot before it.

        Same rule ``SessionView._on_shot_analyzed`` applies to its LRU (module docstring there):
        every run that stops holding cached state must be revisited, not just the one that
        starts holding it — otherwise a drawer left open on the evicted run keeps its tools
        visually enabled after they have nothing left to act on. Library only ever holds one
        slot (it inspects one stored run at a time, never a stream of shots), so eviction is
        just "a different run_id arrived."
        """
        run_id = int(run_id)
        previous_run_id = self._overlay_state[0] if self._overlay_state is not None else None
        self._overlay_state = (run_id, state)
        if previous_run_id is not None and previous_run_id != run_id:
            self._revisit_detection_tools(previous_run_id)  # this run's state just stopped existing
        self._revisit_detection_tools(run_id)

    def _on_run_changed(self, run_id: int) -> None:
        self._render_selection()
        self._revisit_detection_tools(int(run_id))

    def _on_reanalyze_requested(self, run_id: int, params_json: Any) -> None:
        # params_json passes through untouched: None means "session params apply" (spec §4),
        # which is a different statement from an explicit dict.
        try:
            with busy_cursor():
                self.controller.reanalyze_run(run_id, params_json)
        except (ValueError, RuntimeError) as exc:
            self.status_message.emit(str(exc))
            return
        self.status_message.emit("Run re-analyzed")

    def _on_exclude_toggled(self, run_id: int, excluded: bool) -> None:
        if excluded:
            self.controller.exclude_run(run_id)
        else:
            self.controller.include_run(run_id)

    def _on_grind_setting_edited(self, run_id: int, value: Any) -> None:
        self.controller.set_run_grind_setting(run_id, value)

    def _edit_target(self) -> tuple[int, Any] | None:
        """The (run id, cached state) an erase/region gesture applies to, or None with a report."""
        run_id = self.drawer.current_run_id
        if run_id is None or self._overlay_state is None or self._overlay_state[0] != run_id:
            self.status_message.emit(NO_OVERLAY_HINT)
            return None
        return run_id, self._overlay_state[1]

    def _on_region_selected(self, points: Any) -> None:
        target = self._edit_target()
        if target is None:
            return
        run_id, state = target
        try:
            with busy_cursor():
                self.controller.redetect_in_region(state, points)
        except (ValueError, RuntimeError) as exc:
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
        try:
            self.controller.apply_run_edit(run_id, state)
        except ValueError as exc:  # the run was deleted out from under the open drawer
            self.status_message.emit(str(exc))
            return False
        return True

    def _load_image(self, path: str | None) -> Image.Image | None:
        """Open and fully read an image, or None if it cannot be read.

        Catches broadly for the same reason ``SessionView._load_image`` does: PIL's
        ``DecompressionBombError`` derives straight from ``Exception``, so a narrow guard would
        let a bomb-sized file escape and take out the Qt slot that called us.
        """
        if not path:
            return None
        try:
            image = Image.open(path)
            image.load()
        except Exception:  # noqa: BLE001 - incl. PIL DecompressionBombError; see docstring
            log.warning("Could not read image %s", path, exc_info=True)
            return None
        return image


__all__ = ["LibraryView"]
