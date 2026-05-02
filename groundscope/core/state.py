"""Headless pipeline state.

``AnalysisState`` is the single source of truth for an in-progress particle
analysis. The controller mutates it; the UI reads from it.

Kept intentionally close to the legacy ``coffeegrindsize_GUI`` instance
attribute set so behaviour stays bit-identical against ``golden_clusters.csv``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
from numpy.typing import NDArray
from PIL import Image

from coffeegrindsize.config import (
    def_max_cluster_axis,
    def_maxcost,
    def_min_roundness,
    def_min_surface,
    def_pixel_scale,
    def_reference_threshold,
    def_threshold,
)


@dataclass
class AnalysisParams:
    """User-tunable knobs for the pipeline."""

    threshold: float = def_threshold
    max_cluster_axis: float = float(def_max_cluster_axis)
    min_surface: float = float(def_min_surface)
    min_roundness: float = float(def_min_roundness)
    reference_threshold: float = def_reference_threshold
    maxcost: float = def_maxcost
    quick: bool = False
    pixel_scale: float | None = def_pixel_scale


@dataclass
class AnalysisState:
    """All pipeline-derived data for a single image."""

    # Inputs
    img_source: Image.Image | None = None

    # Region selection (analysis polygon)
    polygon_alpha: NDArray[np.floating[Any]] | None = None
    polygon_beta: NDArray[np.floating[Any]] | None = None

    # Threshold step
    imdata: NDArray[np.uint8] | None = None
    background_median: float | None = None
    mask_threshold: tuple[NDArray[np.intp], NDArray[np.intp]] | None = None
    mask_threshold_edge: NDArray[np.intp] | None = None
    img_threshold: Image.Image | None = None

    # Particle detection step
    cluster_data: list[dict[str, Any]] | None = None
    nclusters: int | None = None
    clusters_surface: NDArray[np.floating[Any]] | None = None
    clusters_long_axis: NDArray[np.floating[Any]] | None = None
    clusters_short_axis: NDArray[np.floating[Any]] | None = None
    clusters_roundness: NDArray[np.floating[Any]] | None = None
    clusters_volume: NDArray[np.floating[Any]] | None = None
    clusters_xmean: NDArray[np.floating[Any]] | None = None
    clusters_ymean: NDArray[np.floating[Any]] | None = None
    img_clusters: Image.Image | None = None

    # Histogram step
    img_histogram: Image.Image | None = None

    # Parameters in effect for the most recent run
    params: AnalysisParams = field(default_factory=AnalysisParams)

    def reset(self) -> None:
        """Reset all derived state. Used when loading a new image."""
        self.polygon_alpha = None
        self.polygon_beta = None
        self.imdata = None
        self.background_median = None
        self.mask_threshold = None
        self.mask_threshold_edge = None
        self.img_threshold = None
        self.cluster_data = None
        self.nclusters = None
        self.clusters_surface = None
        self.clusters_long_axis = None
        self.clusters_short_axis = None
        self.clusters_roundness = None
        self.clusters_volume = None
        self.clusters_xmean = None
        self.clusters_ymean = None
        self.img_clusters = None
        self.img_histogram = None
