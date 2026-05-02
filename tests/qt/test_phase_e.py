"""Phase E Qt metric + histogram tests."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from groundscope.core import AnalysisState
from groundscope.core.metrics import compute_distribution_metrics
from groundscope.qt.widgets.histogram_panel import HistogramPanel
from groundscope.qt.widgets.metric_card import DiameterCard, ParticlesCard, QualityCard, UniformityCard
from groundscope.qt.widgets.quality_gauge import QualityGauge


def _state_with_clusters() -> AnalysisState:
    state = AnalysisState()
    state.nclusters = 4
    state.params.pixel_scale = 10.0
    state.clusters_long_axis = np.array([1.0, 2.0, 4.0, 8.0])
    state.clusters_short_axis = np.array([0.8, 1.5, 3.0, 6.0])
    state.clusters_surface = np.array([8.0, 14.0, 28.0, 56.0])
    state.clusters_volume = np.array([2.0, 4.0, 8.0, 16.0])
    state.clusters_roundness = np.array([0.7, 0.8, 0.85, 0.9])
    return state


def test_quality_gauge_renders(qtbot):
    gauge = QualityGauge(73, "Good")
    qtbot.addWidget(gauge)
    gauge.resize(128, 128)
    gauge.show()

    image = gauge.grab().toImage()

    assert not image.isNull()
    assert gauge.score == 73
    assert gauge.tag == "Good"


def test_metric_cards_populate_from_metrics(qtbot):
    metrics = compute_distribution_metrics(_state_with_clusters())
    cards = [DiameterCard(), UniformityCard(), ParticlesCard(), QualityCard()]
    for card in cards:
        qtbot.addWidget(card)
        card.update_from_metrics(metrics)

    assert cards[0].value_label.text().endswith("μm")
    assert cards[1].value_label.text() != "—"
    assert cards[2].value_label.text() == "4"
    assert cards[3].gauge.score > 0


def test_histogram_panel_updates_both_tabs(qtbot):
    panel = HistogramPanel()
    qtbot.addWidget(panel)

    panel.update_from_state(_state_with_clusters())
    assert panel.canvas.figure.axes[0].get_ylabel() == "Fraction of Total Mass"

    panel.tabs.setCurrentIndex(1)
    assert panel.canvas.figure.axes[0].get_ylabel() == "Cumulative Fraction"
