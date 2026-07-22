"""Library mode: collections sidebar + image viewer + metric cards + histogram.

Phase 5 reparents the pre-redesign central layout wholesale into this widget so
the working UI keeps functioning under the new Session/Library shell. Phase 7
restructures this into the tree+detail browser from spec §3 — until then, the
widgets and their controller wiring are unchanged from the pre-Phase-5 window.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QSplitter, QVBoxLayout, QWidget

from groundscope.qt.widgets.histogram_panel import HistogramPanel
from groundscope.qt.widgets.image_viewer import ImageViewer
from groundscope.qt.widgets.metric_card import DiameterCard, ParticlesCard, QualityCard, UniformityCard
from groundscope.qt.widgets.sidebar import Sidebar


class LibraryView(QWidget):
    """Today's collections browser, reparented under the mode stack.

    Owns only widget construction and layout — signal wiring to the
    :class:`~groundscope.qt.controller.QtAnalysisController` and to
    ``MainWindow`` actions (open run, save report, ...) stays in
    ``MainWindow._connect_controller``, unchanged in spirit from before Phase
    5, just addressed through this view's attributes.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        splitter = QSplitter(Qt.Orientation.Horizontal, self)

        self.sidebar = Sidebar()
        splitter.addWidget(self.sidebar)

        self.image_viewer = ImageViewer()
        self.histogram = HistogramPanel()

        center_splitter = QSplitter(Qt.Orientation.Vertical, splitter)
        center_splitter.addWidget(self.image_viewer)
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


__all__ = ["LibraryView"]
