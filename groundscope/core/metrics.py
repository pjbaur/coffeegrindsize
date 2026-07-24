"""Distribution metrics + qualitative tagging.

Computes the metrics displayed on the right-hand cards of the Groundscope UI:
D10 / D50 / D90, span (D90/D10), quality score 0–100, distribution tag
(Espresso / Filter / French Press / Coarse), and uniformity tag (Tight /
Good / Wide).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

from groundscope.config import (
    D50_RANGE_ORDER,
    D50_RANGES_UM,
    QUALITY_BANDS,
    QUALITY_WEIGHTS,
    UNIFORMITY_SPAN_THRESHOLDS,
)
from groundscope.core.state import AnalysisState


@dataclass(frozen=True)
class DistributionMetrics:
    """Particle-size distribution metrics, in millimetres unless noted."""

    n_particles: int
    d10_mm: float
    d50_mm: float
    d90_mm: float
    span: float
    mean_diameter_mm: float
    mean_roundness: float

    @property
    def d50_um(self) -> float:
        return self.d50_mm * 1000.0


def _diameters_mm(state: AnalysisState) -> NDArray[np.floating[Any]]:
    if (
        state.clusters_long_axis is None
        or state.clusters_short_axis is None
        or state.params.pixel_scale is None
    ):
        raise ValueError("State missing cluster axes or pixel_scale")
    return 2 * np.sqrt(state.clusters_long_axis * state.clusters_short_axis) / float(state.params.pixel_scale)


def _weights(state: AnalysisState) -> NDArray[np.floating[Any]]:
    """Weight each particle by its volume (≈ mass).

    Matches the ``Mass vs Diameter`` weighting used in the legacy histogram
    and is the relevant weighting for sensory-relevant percentiles.
    """
    if state.clusters_volume is None or state.params.pixel_scale is None:
        raise ValueError("State missing volumes or pixel_scale")
    volumes_mm3 = state.clusters_volume / float(state.params.pixel_scale) ** 3
    total = float(np.nansum(volumes_mm3))
    if total <= 0:
        return np.full(volumes_mm3.size, 1.0 / max(volumes_mm3.size, 1))
    return volumes_mm3 / total


def _weighted_percentile(values: NDArray[np.floating[Any]], weights: NDArray[np.floating[Any]], q: float) -> float:
    """Linear-interpolated weighted percentile (q in [0, 1]).

    Uses the standard CDF inversion: order by value, walk the cumulative
    weight, and linearly interpolate at the requested fraction.
    """
    order = np.argsort(values)
    v = values[order]
    w = weights[order]
    cdf = np.cumsum(w)
    total = cdf[-1] if cdf.size else 0.0
    if total <= 0 or v.size == 0:
        return float("nan")
    cdf = cdf / total
    return float(np.interp(q, cdf, v))


def compute_distribution_metrics(state: AnalysisState) -> DistributionMetrics:
    """Compute D10/D50/D90/span/mean from current state."""
    if state.nclusters is None or state.nclusters == 0:
        return DistributionMetrics(
            n_particles=0,
            d10_mm=float("nan"),
            d50_mm=float("nan"),
            d90_mm=float("nan"),
            span=float("nan"),
            mean_diameter_mm=float("nan"),
            mean_roundness=float("nan"),
        )

    diameters = _diameters_mm(state)
    weights = _weights(state)

    d10 = _weighted_percentile(diameters, weights, 0.10)
    d50 = _weighted_percentile(diameters, weights, 0.50)
    d90 = _weighted_percentile(diameters, weights, 0.90)
    span = (d90 / d10) if d10 > 0 else float("nan")

    mean_d = float(np.nansum(diameters * weights) / np.nansum(weights))
    mean_r = float(np.nanmean(state.clusters_roundness)) if state.clusters_roundness is not None else float("nan")

    return DistributionMetrics(
        n_particles=int(state.nclusters),
        d10_mm=d10,
        d50_mm=d50,
        d90_mm=d90,
        span=span,
        mean_diameter_mm=mean_d,
        mean_roundness=mean_r,
    )


def distribution_tag(d50_um: float) -> str:
    """Qualitative bucket for a D50 expressed in micrometres."""
    if math.isnan(d50_um):
        return "Unknown"
    for name in D50_RANGE_ORDER:
        lo, hi = D50_RANGES_UM[name]
        if lo <= d50_um <= hi:
            return name
    # Outside all ranges — choose nearest by distance to range midpoint.
    if d50_um < D50_RANGES_UM[D50_RANGE_ORDER[0]][0]:
        return "Fines"
    if d50_um > D50_RANGES_UM[D50_RANGE_ORDER[-1]][1]:
        return "Coarse"
    # Fallback: nearest range.
    best = min(
        D50_RANGE_ORDER,
        key=lambda n: abs(d50_um - sum(D50_RANGES_UM[n]) / 2.0),
    )
    return best


def uniformity_tag(span: float) -> str:
    if math.isnan(span):
        return "Unknown"
    if span <= UNIFORMITY_SPAN_THRESHOLDS["Tight"]:
        return "Tight"
    if span <= UNIFORMITY_SPAN_THRESHOLDS["Good"]:
        return "Good"
    if span <= UNIFORMITY_SPAN_THRESHOLDS["Wide"]:
        return "Wide"
    return "Very Wide"


def quality_score(metrics: DistributionMetrics) -> tuple[int, str]:
    """Composite 0–100 score + label.

    Components scaled by the weights in ``QUALITY_WEIGHTS``:

    - uniformity: tight span → high. Linear from span=1 (full marks) to span=2.5 (zero).
    - roundness:  mean roundness ∈ [0, 1] mapped linearly.
    - count:      log10(n)/3 capped at 1 (i.e. n=1000 → full marks).
    """
    if metrics.n_particles == 0 or math.isnan(metrics.span):
        return 0, "No data"

    w = QUALITY_WEIGHTS
    span = metrics.span
    uniformity_unit = max(0.0, min(1.0, (2.5 - span) / 1.5))

    roundness = metrics.mean_roundness
    roundness_unit = 0.0 if math.isnan(roundness) else max(0.0, min(1.0, float(roundness)))

    count_unit = max(0.0, min(1.0, math.log10(max(metrics.n_particles, 1)) / 3.0))

    score = (
        uniformity_unit * w["uniformity"]
        + roundness_unit * w["roundness"]
        + count_unit * w["count"]
    )
    score_int = int(round(max(0.0, min(100.0, score))))

    label = "No data"
    for upper, name in QUALITY_BANDS:
        if score_int < upper:
            label = name
            break
    return score_int, label
