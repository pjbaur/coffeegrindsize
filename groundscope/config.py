"""Groundscope configuration constants."""

from __future__ import annotations

import os
import time

def_display_advanced_options = False
def_expert_mode = False

# Threshold to select reference dark pixel.
def_reference_threshold = 0.4
nsmooth = 3

def_maxcost = 0.35
def_threshold = 58.8
def_pixel_scale = None
def_max_cluster_axis = 100
def_min_surface = 5
def_min_roundness = 0

def_min_x_axis = 0.01
def_max_x_axis = 10

coffee_cell_size = 20.0
def_session_name = "PSD_" + time.strftime("%Y%m%d_%Hh%Mm%Ss")

original_image_display_name = "Original"
threshold_image_display_name = "Thresholded"
outlines_image_display_name = "Cluster Outlines"
histogram_image_display_name = "Histograms"

default_log_binsize = 0.05
default_binsize = 0.1

reference_objects_dict = {
    "Custom": None,
    "Canadian Quarter": 23.81,
    "Canadian Dollar": 26.5,
    "Canadian Dime": 18.03,
    "Canadian Two Dollars": 28.0,
    "Canadian Five Cents": 21.3,
    "US Quarter": 24.26,
    "US Dollar": 26.92,
    "US Dime": 17.91,
    "US Penny": 19.05,
    "2 Euros": 25.75,
    "1 Euro": 23.25,
    "50 Euro Cents": 24.25,
    "20 Euro Cents": 22.25,
}

def_output_dir = os.path.expanduser("~")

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
