"""Groundscope-specific configuration.

Re-exports the legacy ``coffeegrindsize.config`` constants and adds new
constants used by the modern UI: distribution tag thresholds, quality-score
weights, etc. Defaults are sourced from coffee-prep literature and are
tunable.
"""

from __future__ import annotations

from coffeegrindsize.config import (
    coffee_cell_size,
    def_display_advanced_options,
    def_expert_mode,
    def_max_cluster_axis,
    def_max_x_axis,
    def_maxcost,
    def_min_roundness,
    def_min_surface,
    def_min_x_axis,
    def_output_dir,
    def_pixel_scale,
    def_reference_threshold,
    def_session_name,
    def_threshold,
    default_binsize,
    default_log_binsize,
    histogram_image_display_name,
    nsmooth,
    original_image_display_name,
    outlines_image_display_name,
    reference_objects_dict,
    threshold_image_display_name,
)

# ---------------------------------------------------------------------------
# Distribution tags — qualitative D50 buckets shown next to the diameter card
# ---------------------------------------------------------------------------
# Ranges in micrometres. Source: typical coffee prep literature; tunable.
D50_RANGES_UM: dict[str, tuple[float, float]] = {
    "Espresso": (200.0, 400.0),
    "Filter": (500.0, 900.0),
    "French Press": (800.0, 1200.0),
}

# Order matters for adjacent-range disambiguation when D50 falls in overlap.
D50_RANGE_ORDER: tuple[str, ...] = ("Espresso", "Filter", "French Press")

# ---------------------------------------------------------------------------
# Uniformity (span = D90/D10) qualitative tag
# ---------------------------------------------------------------------------
# Lower span = tighter (better) distribution. Tunable.
UNIFORMITY_SPAN_THRESHOLDS: dict[str, float] = {
    "Tight": 1.4,
    "Good": 2.0,
    "Wide": 3.0,
}

# ---------------------------------------------------------------------------
# Quality score (0–100) weighted composite
# ---------------------------------------------------------------------------
# Components:
#   uniformity  — based on span; tighter = higher
#   roundness   — average roundness across detected clusters
#   count       — log-scaled count, capped
QUALITY_WEIGHTS: dict[str, float] = {
    "uniformity": 60.0,
    "roundness": 25.0,
    "count": 15.0,
}

# Quality-score band labels.
QUALITY_BANDS: tuple[tuple[float, str], ...] = (
    (40.0, "Poor"),
    (60.0, "Fair"),
    (80.0, "Good"),
    (101.0, "Great"),
)


__all__ = [
    "D50_RANGES_UM",
    "D50_RANGE_ORDER",
    "QUALITY_BANDS",
    "QUALITY_WEIGHTS",
    "UNIFORMITY_SPAN_THRESHOLDS",
    "coffee_cell_size",
    "def_display_advanced_options",
    "def_expert_mode",
    "def_max_cluster_axis",
    "def_max_x_axis",
    "def_maxcost",
    "def_min_roundness",
    "def_min_surface",
    "def_min_x_axis",
    "def_output_dir",
    "def_pixel_scale",
    "def_reference_threshold",
    "def_session_name",
    "def_threshold",
    "default_binsize",
    "default_log_binsize",
    "histogram_image_display_name",
    "nsmooth",
    "original_image_display_name",
    "outlines_image_display_name",
    "reference_objects_dict",
    "threshold_image_display_name",
]
