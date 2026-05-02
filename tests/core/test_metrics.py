"""Distribution metrics, qualitative tags, quality score."""

from __future__ import annotations

import math

import numpy as np
import pytest

from groundscope.core.metrics import (
    DistributionMetrics,
    compute_distribution_metrics,
    distribution_tag,
    quality_score,
    uniformity_tag,
)
from groundscope.core.state import AnalysisParams, AnalysisState


def _state_from_diameters(diameters_mm: np.ndarray, pixel_scale: float = 1.0) -> AnalysisState:
    """Build a minimal state where long_axis = short_axis = diameter / 2 * pixel_scale.

    Then ``2*sqrt(long*short)/pixel_scale == diameters_mm`` which is what the
    metrics module expects.
    """
    radii_pix = diameters_mm * pixel_scale / 2.0
    state = AnalysisState()
    state.params = AnalysisParams(pixel_scale=pixel_scale)
    state.nclusters = diameters_mm.size
    state.clusters_long_axis = radii_pix.astype(float)
    state.clusters_short_axis = radii_pix.astype(float)
    state.clusters_surface = np.full(diameters_mm.size, 1.0)
    # Volume in *image-pixel cubed*; metrics divides by pixel_scale**3.
    state.clusters_volume = (np.pi * radii_pix ** 3 * 4.0 / 3.0).astype(float)
    state.clusters_roundness = np.full(diameters_mm.size, 0.85)
    return state


def test_metrics_uniform_distribution_centered_d50():
    diameters = np.linspace(0.4, 0.8, 100)  # mm
    state = _state_from_diameters(diameters)
    m = compute_distribution_metrics(state)
    assert 0.4 <= m.d10_mm <= m.d50_mm <= m.d90_mm <= 0.8
    # With volume-weighted percentiles, larger particles dominate. The mean should sit
    # well above the unweighted midpoint of 0.6.
    assert m.d50_mm > 0.6
    assert m.span > 1.0
    assert m.n_particles == 100


def test_metrics_zero_clusters():
    state = AnalysisState()
    state.nclusters = 0
    m = compute_distribution_metrics(state)
    assert m.n_particles == 0
    assert math.isnan(m.d50_mm)


def test_distribution_tag_buckets():
    assert distribution_tag(300) == "Espresso"
    assert distribution_tag(700) == "Filter"
    assert distribution_tag(1000) == "French Press"
    assert distribution_tag(50) == "Fines"
    assert distribution_tag(2000) == "Coarse"


def test_uniformity_tag():
    assert uniformity_tag(1.2) == "Tight"
    assert uniformity_tag(1.7) == "Good"
    assert uniformity_tag(2.5) == "Wide"
    assert uniformity_tag(5.0) == "Very Wide"


def test_quality_score_perfect_distribution():
    metrics = DistributionMetrics(
        n_particles=10000,
        d10_mm=0.5,
        d50_mm=0.6,
        d90_mm=0.7,  # span = 1.4 — fairly tight
        span=1.4,
        mean_diameter_mm=0.6,
        mean_roundness=1.0,
    )
    score, label = quality_score(metrics)
    assert 70 <= score <= 100
    assert label in {"Good", "Great"}


def test_quality_score_poor_distribution():
    metrics = DistributionMetrics(
        n_particles=5,
        d10_mm=0.1,
        d50_mm=0.5,
        d90_mm=2.5,
        span=25.0,  # extremely wide
        mean_diameter_mm=0.5,
        mean_roundness=0.2,
    )
    score, label = quality_score(metrics)
    assert score < 40
    assert label == "Poor"


def test_quality_score_no_data():
    metrics = DistributionMetrics(0, math.nan, math.nan, math.nan, math.nan, math.nan, math.nan)
    score, label = quality_score(metrics)
    assert score == 0
    assert label == "No data"
