"""Groundscope main window."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QSplitter,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from groundscope.core.metrics import compute_distribution_metrics
from groundscope.qt.controller import QtAnalysisController, first_image_path_from_mime
from groundscope.qt.widgets.histogram_panel import HistogramPanel
from groundscope.qt.widgets.image_viewer import ImageViewer, ViewerMode
from groundscope.qt.widgets.metric_card import DiameterCard, ParticlesCard, QualityCard, UniformityCard
from groundscope.qt.widgets.sidebar import Sidebar
from groundscope.qt.widgets.step_panel import StepPanel
from groundscope.qt.widgets.stepper import StepperBar


class MainWindow(QMainWindow):
    def __init__(self, controller: QtAnalysisController | None = None, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller if controller is not None else QtAnalysisController(parent=self)
        self.setWindowTitle("Groundscope")
        self.resize(1400, 900)
        self.setAcceptDrops(True)
        self._build_toolbar()
        self._build_central()
        self._build_statusbar()
        self._connect_controller()
        self.controller.emit_state_changed()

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

        toolbar.addAction(QAction("Save Report", self))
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
        self.image_viewer.region_polygon_selected.connect(self.controller.set_region_polygon)
        self.image_viewer.erase_requested.connect(self.controller.erase_in_circle)
        self.image_viewer.reference_line_selected.connect(self._reference_line_selected)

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
