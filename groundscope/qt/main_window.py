"""Groundscope main window."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QMessageBox,
    QSplitter,
    QToolBar,
    QVBoxLayout,
    QWidget,
)
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from groundscope.core.metrics import DistributionMetrics, compute_distribution_metrics
from groundscope.data import repository
from groundscope.data.db import session_scope
from groundscope.data.models import BurrSet, Grinder
from groundscope.qt.controller import QtAnalysisController, first_image_path_from_mime
from groundscope.qt.dialogs import NewBurrSetDialog, NewGrinderDialog, NewRunDialog
from groundscope.qt.widgets.histogram_panel import HistogramPanel
from groundscope.qt.widgets.image_viewer import ImageViewer, ViewerMode
from groundscope.qt.widgets.metric_card import DiameterCard, ParticlesCard, QualityCard, UniformityCard
from groundscope.qt.widgets.sidebar import NODE_BURR_SET, NODE_GRINDER, NODE_RUN, Sidebar
from groundscope.qt.widgets.step_panel import StepPanel
from groundscope.qt.widgets.stepper import StepperBar


class MainWindow(QMainWindow):
    def __init__(self, controller: QtAnalysisController | None = None, parent=None, **controller_options) -> None:
        super().__init__(parent)
        self.controller = controller if controller is not None else QtAnalysisController(parent=self, **controller_options)
        self._selected_burr_set_id: int | None = None
        self.setWindowTitle("Groundscope")
        self.resize(1400, 900)
        self.setAcceptDrops(True)
        self._build_menus()
        self._build_toolbar()
        self._build_central()
        self._build_statusbar()
        self._connect_controller()
        self._refresh_sidebar()
        self.controller.emit_state_changed()

    def _build_menus(self) -> None:
        help_menu = self.menuBar().addMenu("&Help")
        about_action = QAction("&About Groundscope", self)
        about_action.triggered.connect(self._show_about)
        help_menu.addAction(about_action)

    def _build_toolbar(self) -> None:
        toolbar = QToolBar("Main", self)
        toolbar.setMovable(False)
        self.open_action = QAction("Open Image", self)
        self.open_action.triggered.connect(self._choose_image)
        toolbar.addAction(self.open_action)

        self.threshold_action = QAction("Threshold", self)
        self.threshold_action.triggered.connect(self.controller.apply_threshold)
        toolbar.addAction(self.threshold_action)

        self.detect_action = QAction("Detect", self)
        self.detect_action.triggered.connect(self.controller.detect_particles)
        toolbar.addAction(self.detect_action)

        self.save_report_action = QAction("Save Report", self)
        self.save_report_action.triggered.connect(self._save_report)
        toolbar.addAction(self.save_report_action)
        toolbar.addAction(QAction("Settings", self))
        self.addToolBar(toolbar)

    def _build_central(self) -> None:
        central = QWidget(self)
        outer = QHBoxLayout(central)

        splitter = QSplitter(Qt.Orientation.Horizontal, central)

        self.sidebar = Sidebar()
        splitter.addWidget(self.sidebar)

        center_splitter = QSplitter(Qt.Orientation.Vertical, splitter)
        top = QWidget()
        top_layout = QVBoxLayout(top)
        self.stepper = StepperBar()
        self.stepper.setFixedHeight(48)
        top_layout.addWidget(self.stepper)
        self.step_panel = StepPanel()
        self.step_panel.setFixedHeight(180)
        top_layout.addWidget(self.step_panel)
        self.image_viewer = ImageViewer()
        top_layout.addWidget(self.image_viewer, 1)
        center_splitter.addWidget(top)

        self.histogram = HistogramPanel()
        center_splitter.addWidget(self.histogram)
        center_splitter.setSizes([660, 240])
        splitter.addWidget(center_splitter)

        right = QFrame()
        right.setMinimumWidth(280)
        right.setMaximumWidth(360)
        right_layout = QVBoxLayout(right)
        self.diameter_card = DiameterCard()
        self.uniformity_card = UniformityCard()
        self.particles_card = ParticlesCard()
        self.quality_card = QualityCard()
        self.metric_cards = [
            self.diameter_card,
            self.uniformity_card,
            self.particles_card,
            self.quality_card,
        ]
        for card in self.metric_cards:
            right_layout.addWidget(card)
        right_layout.addStretch()
        splitter.addWidget(right)

        splitter.setSizes([260, 880, 300])
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 0)

        outer.addWidget(splitter)
        self.setCentralWidget(central)

    def _build_statusbar(self) -> None:
        self.statusBar().showMessage("Ready")

    def _connect_controller(self) -> None:
        self.controller.state_changed.connect(self.stepper.update_from_state)
        self.controller.state_changed.connect(self.step_panel.update_from_state)
        self.controller.state_changed.connect(self.image_viewer.update_from_state)
        self.controller.state_changed.connect(self._update_metrics)
        self.controller.state_changed.connect(self.histogram.update_from_state)
        self.controller.statistics_changed.connect(self._update_metrics)
        self.controller.statistics_changed.connect(self.histogram.update_from_state)
        self.controller.status_changed.connect(self.statusBar().showMessage)
        self.controller.error_occurred.connect(self._show_error)
        self.histogram.status_requested.connect(self.statusBar().showMessage)
        self.histogram.error_requested.connect(self._show_error)
        self.step_panel.image_selected.connect(self._load_image_path)
        self.step_panel.mode_requested.connect(self.image_viewer.set_mode)
        self.sidebar.new_analysis_requested.connect(self._choose_image)
        self.sidebar.image_dropped.connect(self._load_image_path)
        self.sidebar.new_grinder_requested.connect(self._new_grinder)
        self.sidebar.new_burr_set_requested.connect(self._new_burr_set)
        self.sidebar.new_run_requested.connect(self._save_report)
        self.sidebar.burr_set_selected.connect(self._select_burr_set)
        self.sidebar.run_selected.connect(self._select_run_parent)
        self.sidebar.run_open_requested.connect(self._open_run)
        self.sidebar.all_samples_requested.connect(self._show_all_samples)
        self.sidebar.favorites_requested.connect(self._show_favorites)
        self.sidebar.favorite_toggle_requested.connect(self._toggle_favorite)
        self.sidebar.delete_requested.connect(self._delete_collection_item)
        self.sidebar.rename_requested.connect(self._rename_requested)
        self.sidebar.advanced_settings_changed.connect(self._apply_advanced_settings)
        self.image_viewer.region_polygon_selected.connect(self.controller.set_region_polygon)
        self.image_viewer.erase_requested.connect(self.controller.erase_in_circle)
        self.image_viewer.reference_line_selected.connect(self._reference_line_selected)
        self.controller.run_saved.connect(self._run_saved)
        self.controller.run_loaded.connect(self._run_loaded)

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
        self._load_image_path(path)
        event.acceptProposedAction()

    def _choose_image(self) -> None:
        path, _selected_filter = QFileDialog.getOpenFileName(
            self,
            "Open Image",
            "",
            "Images (*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp)",
        )
        if path:
            self._load_image_path(path)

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
        self.image_viewer.set_mode(ViewerMode.IDLE)
        self.statusBar().showMessage("Reference line selected")

    def _update_metrics(self, state) -> None:  # noqa: ANN001
        try:
            metrics = compute_distribution_metrics(state)
        except ValueError:
            metrics = None
        for card in self.metric_cards:
            card.update_from_metrics(metrics)

    def _refresh_sidebar(self) -> None:
        with session_scope(self.controller.session_factory) as session:
            stmt = (
                select(Grinder)
                .options(selectinload(Grinder.burr_sets).selectinload(BurrSet.runs))
                .order_by(Grinder.name)
            )
            grinders = list(session.scalars(stmt))
            for grinder in grinders:
                grinder.burr_sets.sort(key=lambda burr_set: burr_set.created_at)
                for burr_set in grinder.burr_sets:
                    burr_set.runs.sort(key=lambda run: run.captured_at, reverse=True)
            self.sidebar.set_collections(grinders)

    def _show_all_samples(self) -> None:
        with session_scope(self.controller.session_factory) as session:
            self.sidebar.set_run_list("All Samples", repository.list_all_runs(session))
        self.statusBar().showMessage("Showing all samples")

    def _show_favorites(self) -> None:
        with session_scope(self.controller.session_factory) as session:
            self.sidebar.set_run_list("Favorites", repository.list_favorites(session))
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

    def _rename_requested(self, _kind: str, _item_id: int) -> None:
        self.statusBar().showMessage("Rename is not available yet")

    def _apply_advanced_settings(self, values: dict) -> None:
        for key, value in values.items():
            setattr(self.controller.state.params, key, value)
        self.controller.emit_state_changed()
        self.controller.emit_statistics_changed()

    def _run_saved(self, _saved) -> None:  # noqa: ANN001
        self._refresh_sidebar()

    def _run_loaded(self, loaded) -> None:  # noqa: ANN001
        self._selected_burr_set_id = loaded.burr_set_id
        metrics = _metrics_from_loaded_run(loaded)
        if metrics is not None:
            for card in self.metric_cards:
                card.update_from_metrics(metrics)

    def _list_grinders(self) -> list[Grinder]:
        with session_scope(self.controller.session_factory) as session:
            return repository.list_grinders(session)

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
