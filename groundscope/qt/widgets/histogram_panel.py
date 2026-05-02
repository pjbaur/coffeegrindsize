"""Bottom histogram panel."""

from __future__ import annotations

from pathlib import Path

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from groundscope.core.controller import ControllerError, HistogramOptions, build_histogram_figure
from groundscope.core.state import AnalysisState


class HistogramPanel(QFrame):
    """Embedded matplotlib PSD panel with Histogram/Cumulative tabs."""

    status_requested = Signal(str)
    error_requested = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("Card")
        self._state: AnalysisState | None = None
        self._figure = Figure(figsize=(7.0, 2.35), dpi=120, facecolor="#FFFFFF")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        header = QWidget()
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(0, 0, 0, 0)
        title = QLabel("Particle Size Distribution")
        title.setObjectName("Subheading")
        header_layout.addWidget(title)

        self.tabs = QTabBar()
        self.tabs.addTab("Histogram")
        self.tabs.addTab("Cumulative")
        self.tabs.currentChanged.connect(self._refresh)
        header_layout.addWidget(self.tabs)

        self.download_button = QPushButton("Download PNG")
        self.download_button.clicked.connect(self._download_png)
        header_layout.addWidget(self.download_button)
        layout.addWidget(header)

        self.canvas = FigureCanvasQTAgg(self._figure)
        layout.addWidget(self.canvas, 1)
        self._show_empty("Run particle detection to populate the distribution.")

    def update_from_state(self, state: AnalysisState) -> None:
        self._state = state
        self._refresh()

    def _refresh(self) -> None:
        if self._state is None or self._state.nclusters is None:
            self._show_empty("Run particle detection to populate the distribution.")
            return
        cumulative = self.tabs.currentIndex() == 1
        try:
            self._figure = build_histogram_figure(self._state, HistogramOptions(cumulative=cumulative))
        except (ControllerError, ValueError) as exc:
            self._show_empty(str(exc))
            return
        self.canvas.figure = self._figure
        self._figure.set_canvas(self.canvas)
        self.canvas.draw_idle()

    def _show_empty(self, message: str) -> None:
        self._figure.clear()
        ax = self._figure.add_subplot(111)
        ax.set_axis_off()
        ax.text(0.5, 0.5, message, ha="center", va="center", transform=ax.transAxes, color="#6F665D")
        self.canvas.figure = self._figure
        self._figure.set_canvas(self.canvas)
        self.canvas.draw_idle()

    def _download_png(self) -> None:
        path, _selected_filter = QFileDialog.getSaveFileName(
            self,
            "Save Histogram",
            str(Path.home() / "groundscope-histogram.png"),
            "PNG Images (*.png)",
        )
        if not path:
            return
        self._figure.savefig(path, dpi=180, bbox_inches="tight")
        self.status_requested.emit(f"Histogram saved to {path}")
