"""Groundscope main window — Phase C empty themed shell."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QSplitter,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from groundscope.qt.widgets.histogram_panel import HistogramPanel
from groundscope.qt.widgets.image_viewer import ImageViewer
from groundscope.qt.widgets.metric_card import MetricCard
from groundscope.qt.widgets.sidebar import Sidebar
from groundscope.qt.widgets.step_panel import StepPanel
from groundscope.qt.widgets.stepper import StepperBar


class MainWindow(QMainWindow):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Groundscope")
        self.resize(1400, 900)
        self.setAcceptDrops(True)
        self._build_toolbar()
        self._build_central()
        self._build_statusbar()

    def _build_toolbar(self) -> None:
        toolbar = QToolBar("Main", self)
        toolbar.setMovable(False)
        toolbar.addAction(QAction("Open Image", self))
        toolbar.addAction(QAction("Save Report", self))
        toolbar.addAction(QAction("Settings", self))
        self.addToolBar(toolbar)

    def _build_central(self) -> None:
        central = QWidget(self)
        outer = QHBoxLayout(central)

        splitter = QSplitter(Qt.Orientation.Horizontal, central)

        sidebar = Sidebar()
        splitter.addWidget(sidebar)

        center_splitter = QSplitter(Qt.Orientation.Vertical, splitter)
        top = QWidget()
        top_layout = QVBoxLayout(top)
        stepper = StepperBar()
        stepper.setFixedHeight(48)
        top_layout.addWidget(stepper)
        step_panel = StepPanel()
        step_panel.setFixedHeight(140)
        top_layout.addWidget(step_panel)
        image_viewer = ImageViewer()
        top_layout.addWidget(image_viewer, 1)
        center_splitter.addWidget(top)

        histogram = HistogramPanel()
        center_splitter.addWidget(histogram)
        center_splitter.setSizes([660, 240])
        splitter.addWidget(center_splitter)

        right = QFrame()
        right.setMinimumWidth(280)
        right.setMaximumWidth(360)
        right_layout = QVBoxLayout(right)
        right_layout.addWidget(MetricCard("Average Diameter (D50)", "—", "—"))
        right_layout.addWidget(MetricCard("Uniformity (Span)", "—", "—"))
        right_layout.addWidget(MetricCard("Particles Detected", "—", ""))
        right_layout.addWidget(MetricCard("Quality Score", "—", "—"))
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
