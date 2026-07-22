"""Groundscope main window: the two-mode Session/Library shell (spec §1)."""

from __future__ import annotations

from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from groundscope.core.metrics import DistributionMetrics, compute_distribution_metrics
from groundscope.data import repository
from groundscope.data.db import session_scope
from groundscope.data.models import BurrSet, Grinder, Session
from groundscope.qt.controller import QtAnalysisController, first_image_path_from_mime
from groundscope.qt.dialogs import NewBurrSetDialog, NewGrinderDialog, NewRunDialog
from groundscope.qt.dialogs.new_session import NewSessionDialog
from groundscope.qt.library_view import LibraryView
from groundscope.qt.session_controller import SessionController
from groundscope.qt.session_view import SessionView
from groundscope.qt.widgets.image_viewer import ViewerMode
from groundscope.qt.widgets.mode_switch import LIBRARY, SESSION, ModeSwitch
from groundscope.qt.widgets.sidebar import NODE_BURR_SET, NODE_GRINDER, NODE_RUN, NODE_SESSION


class MainWindow(QMainWindow):
    def __init__(
        self,
        controller: QtAnalysisController | None = None,
        session_controller: SessionController | None = None,
        parent=None,
        *,
        session_factory=None,
        data_dir=None,
        **controller_options,
    ) -> None:
        super().__init__(parent)
        self.controller = (
            controller
            if controller is not None
            else QtAnalysisController(
                parent=self, session_factory=session_factory, data_dir=data_dir, **controller_options
            )
        )
        self.session_controller = (
            session_controller
            if session_controller is not None
            else SessionController(parent=self, session_factory=session_factory, data_dir=data_dir)
        )
        self._selected_burr_set_id: int | None = None
        self.setWindowTitle("Groundscope")
        self.resize(1400, 900)
        self.setAcceptDrops(True)
        self._build_menus()
        self._build_central()
        self._build_statusbar()
        self._build_shortcuts()
        self._connect_controller()
        self._refresh_sidebar()
        self.controller.emit_state_changed()
        self._apply_launch_rule()
        # currentChanged only fires on an actual index change, so the launch rule
        # landing on the stack's already-default index (Session, 0) would
        # otherwise leave Threshold/Detect at their QAction default of enabled.
        self._update_analyze_actions_enabled()

    def _build_menus(self) -> None:
        file_menu = self.menuBar().addMenu("&File")

        new_session_action = QAction("&New Session...", self)
        new_session_action.triggered.connect(self._new_session)
        file_menu.addAction(new_session_action)

        import_shot_action = QAction("&Import Shot...", self)
        import_shot_action.triggered.connect(self._import_shot)
        file_menu.addAction(import_shot_action)

        save_report_action = QAction("&Save Report...", self)
        save_report_action.triggered.connect(self._save_report)
        file_menu.addAction(save_report_action)

        export_action = QAction("&Export...", self)
        export_action.triggered.connect(self._export)
        file_menu.addAction(export_action)

        file_menu.addSeparator()

        quit_action = QAction("&Quit", self)
        quit_action.setShortcut(QKeySequence.StandardKey.Quit)
        quit_action.triggered.connect(QApplication.instance().quit)
        file_menu.addAction(quit_action)

        # Bridge: the old toolbar's Threshold/Detect actions land here so Library
        # mode's manual pipeline stays reachable (spec §1's "must remain
        # reachable" constraint). Session mode gets its own automatic pipeline in
        # Phase 6 and does not need these; see _update_analyze_actions_enabled.
        analyze_menu = self.menuBar().addMenu("&Analyze")
        self.threshold_action = QAction("Apply &Threshold", self)
        self.threshold_action.triggered.connect(self.controller.apply_threshold)
        analyze_menu.addAction(self.threshold_action)

        self.detect_action = QAction("&Detect Particles", self)
        self.detect_action.triggered.connect(self.controller.detect_particles)
        analyze_menu.addAction(self.detect_action)

        help_menu = self.menuBar().addMenu("&Help")
        about_action = QAction("&About Groundscope", self)
        about_action.triggered.connect(self._show_about)
        help_menu.addAction(about_action)

    def _build_central(self) -> None:
        central = QWidget(self)
        layout = QVBoxLayout(central)

        self.mode_switch = ModeSwitch()
        switch_row = QHBoxLayout()
        switch_row.addWidget(self.mode_switch)
        switch_row.addStretch()
        layout.addLayout(switch_row)

        self.stack = QStackedWidget()
        # Injected, not constructed here: MainWindow owns the controller's lifetime (the launch
        # rule and the File menu drive the same instance the cockpit is bound to).
        self.session_view = SessionView(self.session_controller)
        self.library_view = LibraryView()
        self.stack.addWidget(self.session_view)  # index 0 == SESSION
        self.stack.addWidget(self.library_view)  # index 1 == LIBRARY
        layout.addWidget(self.stack, 1)

        self.mode_switch.mode_changed.connect(self.stack.setCurrentIndex)
        self.stack.currentChanged.connect(self._update_analyze_actions_enabled)

        self.setCentralWidget(central)

    def _build_statusbar(self) -> None:
        self.statusBar().showMessage("Ready")

    def _build_shortcuts(self) -> None:
        self._session_shortcut = QShortcut(QKeySequence("Ctrl+1"), self)
        self._session_shortcut.activated.connect(lambda: self._set_mode(SESSION))
        self._library_shortcut = QShortcut(QKeySequence("Ctrl+2"), self)
        self._library_shortcut.activated.connect(lambda: self._set_mode(LIBRARY))

    def _connect_controller(self) -> None:
        library = self.library_view
        self.session_view.status_message.connect(self.statusBar().showMessage)
        self.controller.state_changed.connect(library.image_viewer.update_from_state)
        self.controller.state_changed.connect(self._update_metrics)
        self.controller.state_changed.connect(library.histogram.update_from_state)
        self.controller.statistics_changed.connect(self._update_metrics)
        self.controller.statistics_changed.connect(library.histogram.update_from_state)
        self.controller.status_changed.connect(self.statusBar().showMessage)
        self.controller.error_occurred.connect(self._show_error)
        library.histogram.status_requested.connect(self.statusBar().showMessage)
        library.histogram.error_requested.connect(self._show_error)
        library.sidebar.new_grinder_requested.connect(self._new_grinder)
        library.sidebar.new_burr_set_requested.connect(self._new_burr_set)
        library.sidebar.new_run_requested.connect(self._save_report)
        library.sidebar.burr_set_selected.connect(self._select_burr_set)
        library.sidebar.run_selected.connect(self._select_run_parent)
        library.sidebar.run_open_requested.connect(self._open_run)
        library.sidebar.all_samples_requested.connect(self._show_all_samples)
        library.sidebar.favorites_requested.connect(self._show_favorites)
        library.sidebar.favorite_toggle_requested.connect(self._toggle_favorite)
        library.sidebar.delete_requested.connect(self._delete_collection_item)
        library.sidebar.rename_requested.connect(self._rename_requested)
        library.sidebar.resume_session_requested.connect(self._resume_session)
        library.image_viewer.region_polygon_selected.connect(self.controller.set_region_polygon)
        library.image_viewer.erase_requested.connect(self.controller.erase_in_circle)
        library.image_viewer.reference_line_selected.connect(self._reference_line_selected)
        self.controller.run_saved.connect(self._run_saved)
        self.controller.run_loaded.connect(self._run_loaded)

    def _apply_launch_rule(self) -> None:
        """Resume an in-progress session on startup, else land in Library (spec §1).

        Cheap on an empty DB: one indexed lookup, no writes, no session created.
        """
        with session_scope(self.session_controller.session_factory) as session:
            active = repository.active_session_any(session)
            active_id = active.id if active is not None else None
        if active_id is None:
            self._set_mode(LIBRARY)
            return
        self.session_controller.resume_session(active_id)
        self._set_mode(SESSION)

    def _set_mode(self, index: int) -> None:
        self.mode_switch.set_mode(index)
        self.stack.setCurrentIndex(index)

    def _update_analyze_actions_enabled(self) -> None:
        """Gate Threshold/Detect to Library mode (Session drives its own pipeline)."""
        library_active = self.stack.currentIndex() == LIBRARY
        self.threshold_action.setEnabled(library_active)
        self.detect_action.setEnabled(library_active)

    def dragEnterEvent(self, event) -> None:  # noqa: ANN001
        if first_image_path_from_mime(event.mimeData()) is not None:
            event.acceptProposedAction()
            return
        event.ignore()

    def dropEvent(self, event) -> None:  # noqa: ANN001
        path = first_image_path_from_mime(event.mimeData())
        if path is None:
            event.ignore()
            return
        self._route_image_path(path)
        event.acceptProposedAction()

    def _route_image_path(self, path: str) -> None:
        """Send an incoming image to the active mode's intake (drop target or Import Shot).

        Library mode loads it straight into the analysis workspace, as before. Session mode
        hands it to the cockpit's intake rather than straight to ``submit_shot``: the
        grind-setting prompt and the uncalibrated-session gate both live there.
        """
        if self.stack.currentIndex() == LIBRARY:
            self._load_image_path(path)
            return
        self.session_view.receive_image(path)

    def _new_session(self) -> None:
        dialog = NewSessionDialog(self._list_grinders_with_burr_sets(), parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = dialog.values()
        try:
            self.session_controller.start_session(
                values.burr_set_id,
                bean=values.bean,
                notes=values.notes,
                target_d50_um=values.target_d50_um,
                target_tolerance_um=values.target_tolerance_um,
                watch_folder=values.watch_folder,
            )
        except Exception as exc:  # noqa: BLE001 - a failed create must not leave a half-switched UI
            self._show_error(str(exc))
            return
        self._set_mode(SESSION)
        if values.watch_folder and not self.session_controller.is_watching:
            # The folder was asked for but nothing is watching it (not mounted yet, typo'd
            # path). The cockpit has already put the reason in the status bar; overwriting it
            # with "Session started" would report only the half that worked.
            return
        self.statusBar().showMessage("Session started")

    def _import_shot(self) -> None:
        path, _selected_filter = QFileDialog.getOpenFileName(
            self,
            "Import Shot",
            "",
            "Images (*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp)",
        )
        if path:
            self._route_image_path(path)

    def _export(self) -> None:
        self.statusBar().showMessage("Export is not available yet")

    def _load_image_path(self, path: str) -> None:
        self.controller.load_image(path)

    def _show_error(self, message: str) -> None:
        self.statusBar().showMessage(message)

    def _show_about(self) -> None:
        QMessageBox.about(
            self,
            "About Groundscope",
            "Groundscope\n\nCoffee grind particle-size analysis.\n\nOriginally by Jonathan Gagné, MIT 2018.",
        )

    def _reference_line_selected(self, _start, _end) -> None:  # noqa: ANN001
        self.library_view.image_viewer.set_mode(ViewerMode.IDLE)
        self.statusBar().showMessage("Reference line selected")

    def _update_metrics(self, state) -> None:  # noqa: ANN001
        try:
            metrics = compute_distribution_metrics(state)
        except ValueError:
            metrics = None
        for card in self.library_view.metric_cards:
            card.update_from_metrics(metrics)

    def _refresh_sidebar(self) -> None:
        with session_scope(self.controller.session_factory) as session:
            stmt = (
                select(Grinder)
                .options(
                    selectinload(Grinder.burr_sets).selectinload(BurrSet.runs),
                    selectinload(Grinder.burr_sets).selectinload(BurrSet.sessions).selectinload(Session.runs),
                )
                .order_by(Grinder.name)
            )
            grinders = list(session.scalars(stmt))
            for grinder in grinders:
                grinder.burr_sets.sort(key=lambda burr_set: burr_set.created_at)
                for burr_set in grinder.burr_sets:
                    burr_set.runs.sort(key=lambda run: run.captured_at, reverse=True)
                    # Newest first: set_collections treats position 0 as the resumable session.
                    burr_set.sessions.sort(key=lambda sess: sess.started_at, reverse=True)
                    for sess in burr_set.sessions:
                        sess.runs.sort(key=lambda run: run.captured_at, reverse=True)
            self.library_view.sidebar.set_collections(grinders)

    def _show_all_samples(self) -> None:
        with session_scope(self.controller.session_factory) as session:
            self.library_view.sidebar.set_run_list("All Samples", repository.list_all_runs(session))
        self.statusBar().showMessage("Showing all samples")

    def _show_favorites(self) -> None:
        with session_scope(self.controller.session_factory) as session:
            self.library_view.sidebar.set_run_list("Favorites", repository.list_favorites(session))
        self.statusBar().showMessage("Showing favorites")

    def _new_grinder(self) -> None:
        dialog = NewGrinderDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = dialog.values()
        try:
            with session_scope(self.controller.session_factory) as session:
                repository.create_grinder(session, values.name, notes=values.notes)
        except Exception as exc:  # noqa: BLE001
            self._show_error(str(exc))
            return
        self._refresh_sidebar()
        self.statusBar().showMessage("Grinder created")

    def _new_burr_set(self, grinder_id: int | None = None) -> None:
        grinders = self._list_grinders()
        dialog = NewBurrSetDialog(grinders, selected_grinder_id=grinder_id, parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = dialog.values()
        try:
            with session_scope(self.controller.session_factory) as session:
                burr_set = repository.create_burr_set(
                    session,
                    values.grinder_id,
                    values.name,
                    installed_at=values.installed_at,
                    rotation_count=values.rotation_count,
                    notes=values.notes,
                )
                self._selected_burr_set_id = burr_set.id
        except Exception as exc:  # noqa: BLE001
            self._show_error(str(exc))
            return
        self._refresh_sidebar()
        self.statusBar().showMessage("Burr set created")

    def _save_report(self, burr_set_id: int | None = None) -> None:
        selected_burr_set_id = burr_set_id or self._selected_burr_set_id
        burr_sets = self._list_burr_sets()
        dialog = NewRunDialog(
            burr_sets,
            selected_burr_set_id=selected_burr_set_id,
            image_path=self.controller.current_image_path or "",
            parent=self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = dialog.values()
        saved = self.controller.save_current_run(
            values.burr_set_id,
            captured_at=values.captured_at,
            grind_setting=values.grind_setting,
            dose_g=values.dose_g,
            notes=values.notes,
            favorite=values.favorite,
        )
        if saved is not None:
            self._selected_burr_set_id = saved.burr_set_id

    def _open_run(self, run_id: int) -> None:
        self.controller.open_run(run_id)

    def _select_burr_set(self, burr_set_id: int) -> None:
        self._selected_burr_set_id = burr_set_id

    def _select_run_parent(self, run_id: int) -> None:
        with session_scope(self.controller.session_factory) as session:
            run = repository.get_run(session, run_id)
            if run is not None:
                self._selected_burr_set_id = run.burr_set_id

    def _toggle_favorite(self, run_id: int) -> None:
        try:
            with session_scope(self.controller.session_factory) as session:
                repository.toggle_favorite(session, run_id)
        except ValueError as exc:
            self._show_error(str(exc))
            return
        self._refresh_sidebar()
        self.statusBar().showMessage("Favorite updated")

    def _delete_collection_item(self, kind: str, item_id: int) -> None:
        try:
            with session_scope(self.controller.session_factory) as session:
                if kind == NODE_GRINDER:
                    repository.delete_grinder(session, item_id)
                elif kind == NODE_BURR_SET:
                    repository.delete_burr_set(session, item_id)
                elif kind == NODE_RUN:
                    repository.delete_run(session, item_id)
                else:
                    return
        except ValueError as exc:
            self._show_error(str(exc))
            return
        self._refresh_sidebar()
        self.statusBar().showMessage("Collection item deleted")

    def _rename_requested(self, kind: str, item_id: int) -> None:
        current_name = self._current_rename_value(kind, item_id)
        if current_name is None:
            # Unknown id, or a kind with no rename affordance (runs: their label is derived,
            # not stored — the sidebar never sends this signal for them, but stay a no-op if it
            # ever does).
            return
        prompt = {NODE_GRINDER: "Grinder name", NODE_BURR_SET: "Burr set name", NODE_SESSION: "Bean"}.get(kind, "Name")
        new_value, accepted = QInputDialog.getText(self, "Rename", prompt, text=current_name)
        if not accepted:
            return
        new_value = new_value.strip()
        if not new_value:
            return
        previous_selection = self.library_view.sidebar.selected_node()
        try:
            with session_scope(self.controller.session_factory) as session:
                if kind == NODE_GRINDER:
                    repository.update_grinder(session, item_id, name=new_value)
                elif kind == NODE_BURR_SET:
                    repository.update_burr_set(session, item_id, name=new_value)
                elif kind == NODE_SESSION:
                    repository.update_session(session, item_id, bean=new_value)
                else:
                    return
        except ValueError as exc:
            self._show_error(str(exc))
            return
        self._refresh_sidebar()
        if previous_selection is not None and previous_selection.id is not None:
            self.library_view.sidebar.select_node(previous_selection.kind, previous_selection.id)
        self.statusBar().showMessage("Renamed")

    def _current_rename_value(self, kind: str, item_id: int) -> str | None:
        """Fetch the field a rename dialog should prefill and write back for ``kind``.

        Sessions have no ``name`` column; the redesign renames a session by editing its
        ``bean`` instead (the field that best identifies "which session" in the tree label).
        """
        with session_scope(self.controller.session_factory) as session:
            if kind == NODE_GRINDER:
                grinder = repository.get_grinder(session, item_id)
                return None if grinder is None else grinder.name
            if kind == NODE_BURR_SET:
                burr_set = repository.get_burr_set(session, item_id)
                return None if burr_set is None else burr_set.name
            if kind == NODE_SESSION:
                sess = repository.get_session(session, item_id)
                return None if sess is None else (sess.bean or "")
            return None

    def _resume_session(self, session_id: int) -> None:
        try:
            self.session_controller.resume_session(session_id)
        except ValueError as exc:
            self._show_error(str(exc))
            return
        self._set_mode(SESSION)

    def _run_saved(self, _saved) -> None:  # noqa: ANN001
        self._refresh_sidebar()

    def _run_loaded(self, loaded) -> None:  # noqa: ANN001
        self._selected_burr_set_id = loaded.burr_set_id
        metrics = _metrics_from_loaded_run(loaded)
        if metrics is not None:
            for card in self.library_view.metric_cards:
                card.update_from_metrics(metrics)

    def _list_grinders(self) -> list[Grinder]:
        with session_scope(self.controller.session_factory) as session:
            return repository.list_grinders(session)

    def _list_grinders_with_burr_sets(self) -> list[Grinder]:
        """Grinders with ``burr_sets`` eagerly loaded — the rows outlive the session scope, so a
        lazy load in ``NewSessionDialog`` would raise ``DetachedInstanceError``."""
        with session_scope(self.controller.session_factory) as session:
            stmt = select(Grinder).options(selectinload(Grinder.burr_sets)).order_by(Grinder.name)
            return list(session.scalars(stmt))

    def _list_burr_sets(self) -> list[BurrSet]:
        with session_scope(self.controller.session_factory) as session:
            return list(session.scalars(select(BurrSet).order_by(BurrSet.created_at)))


def _metrics_from_loaded_run(loaded) -> DistributionMetrics | None:  # noqa: ANN001
    if loaded.n_particles is None:
        return None
    return DistributionMetrics(
        n_particles=int(loaded.n_particles),
        d10_mm=_um_to_mm(loaded.d10_um),
        d50_mm=_um_to_mm(loaded.d50_um),
        d90_mm=_um_to_mm(loaded.d90_um),
        span=_float_or_nan(loaded.span),
        mean_diameter_mm=_float_or_nan(loaded.mean_diameter_mm),
        mean_roundness=_float_or_nan(loaded.mean_roundness),
    )


def _um_to_mm(value: float | None) -> float:
    return _float_or_nan(value) / 1000.0


def _float_or_nan(value: float | None) -> float:
    return float("nan") if value is None else float(value)
