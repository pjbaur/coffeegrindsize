"""Headless binned mass-weighted particle-size-distribution snapshot."""

from __future__ import annotations

import numpy as np

from groundscope.core.controller import HistogramOptions, _histogram_bins, _histogram_data
from groundscope.core.state import AnalysisState


def psd_snapshot(state: AnalysisState) -> dict | None:
    """Binned mass-weighted PSD: {"edges_um": [...N+1...], "mass_frac": [...N...]} or None.

    Reuses the histogram figure builder's data/binning helpers but produces the numbers
    headlessly (numpy only, no matplotlib Figure) so it is safe to call off the UI thread.
    Returns None when there are no finite particles / zero total mass, and when the state
    hasn't reached the point where ``_histogram_data`` has what it needs (rather than raising).
    """
    if state.nclusters is None or state.params.pixel_scale is None:
        return None

    opts = HistogramOptions(histogram_type="Mass vs Diameter", x_log=True)
    data, weights, _xlabel, _ylabel, inflate = _histogram_data(state, opts)  # data in mm
    finite = np.isfinite(data) & np.isfinite(weights)
    data, weights = data[finite], weights[finite]
    if data.size == 0 or float(np.nansum(weights)) <= 0:
        return None
    bins = _histogram_bins(data, opts, inflate)  # mm edges
    norm = weights / np.nansum(weights)
    mass_frac, edges = np.histogram(data, bins=bins, weights=norm)
    return {"edges_um": (edges * 1000.0).tolist(), "mass_frac": mass_frac.tolist()}


__all__ = ["psd_snapshot"]
