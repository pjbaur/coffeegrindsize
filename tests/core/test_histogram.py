"""Headless histogram figure tests."""

from __future__ import annotations

import numpy as np

from groundscope.core import AnalysisState, HistogramOptions, build_histogram_figure


def _state_with_clusters() -> AnalysisState:
    state = AnalysisState()
    state.nclusters = 3
    state.params.pixel_scale = 10.0
    state.clusters_long_axis = np.array([2.0, 4.0, 8.0])
    state.clusters_short_axis = np.array([1.0, 2.0, 4.0])
    state.clusters_surface = np.array([12.0, 24.0, 48.0])
    state.clusters_volume = np.array([3.0, 6.0, 12.0])
    state.clusters_roundness = np.array([0.75, 0.82, 0.9])
    return state


def test_build_histogram_figure_returns_axes():
    figure = build_histogram_figure(_state_with_clusters(), HistogramOptions(x_log=False))

    assert len(figure.axes) == 1
    assert figure.axes[0].get_xlabel() == "Particle Diameter (mm)"
    assert figure.axes[0].get_ylabel() == "Fraction of Total Mass"


def test_build_cumulative_figure_returns_step_line():
    figure = build_histogram_figure(_state_with_clusters(), HistogramOptions(cumulative=True, x_log=False))

    assert len(figure.axes[0].lines) == 1
    assert figure.axes[0].get_ylabel() == "Cumulative Fraction"
