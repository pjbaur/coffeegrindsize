"""Cross-session compare charts: PSD curves and D50 trends for 2-4 sessions, color-coded.

Spec: ``docs/superpowers/specs/2026-08-10-cross-session-compare-overlay-design.md``. Duck-typed
on plain run objects (see ``session_psd_chart.py``'s module docstring) — never imports
``SavedRun``, ``LoadedRun``, or ``data.models.Run``. Colors come in on each
:class:`CompareGroup`, assigned by ``LibraryView`` from ``theme.SERIES`` so a session keeps its
color while the compare selection changes around it.

**Trend x-axis rule (global all-or-nothing):** if EVERY included run of EVERY group has a
``grind_setting`` that parses as float, all groups plot against that number ("Grind Setting");
if ANY does not, ALL groups fall back to per-session shot order — each group's included runs
oldest → newest by ``captured_at`` (ties by ``id``), 1-indexed — labelled "Shot (order)". The
scales are never mixed. No target bands (targets are per-session) and no span ribbons (up to
four overlapping ribbons are unreadable; the PSD overlay already shows spread).
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from groundscope.qt import theme


@dataclass(frozen=True)
class CompareGroup:
    """One compared session: identity for the legend, color, and its runs (excluded included)."""

    session_id: int
    label: str
    color: str
    runs: list


def _finite(value: Any) -> bool:
    return value is not None and math.isfinite(value)


def _parse_setting(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _captured_key(run: Any) -> datetime:
    return getattr(run, "captured_at", None) or datetime.min


def _included(runs: Any) -> list[Any]:
    return [
        run for run in (runs or []) if not getattr(run, "excluded", False) and _finite(getattr(run, "d50_um", None))
    ]


def compare_trend_points(groups: Any) -> tuple[list[list[tuple[float, float]]], str]:
    """Per-group ``(x, d50)`` point lists (aligned with ``groups`` order) plus the axis label.

    Applies the global all-or-nothing x rule from the module docstring. Points sort by x.
    """
    per_group = [_included(group.runs) for group in (groups or [])]
    all_runs = [run for runs in per_group for run in runs]
    numeric = bool(all_runs) and all(
        _parse_setting(getattr(run, "grind_setting", None)) is not None for run in all_runs
    )
    points: list[list[tuple[float, float]]] = []
    for runs in per_group:
        if numeric:
            pts = sorted((_parse_setting(run.grind_setting), float(run.d50_um)) for run in runs)
        else:
            ordered = sorted(runs, key=lambda run: (_captured_key(run), int(getattr(run, "id", 0) or 0)))
            pts = [(float(i), float(run.d50_um)) for i, run in enumerate(ordered, start=1)]
        points.append(pts)
    return points, ("Grind Setting" if numeric else "Shot (order)")


def psd_curve(psd_json: Any) -> tuple[list[float], list[float]] | tuple[None, None]:
    """Bin centers + mass fractions from a run's ``psd_json`` snapshot, or ``(None, None)``.

    Same validity rule as ``session_psd_chart._psd_curve`` (kept self-contained here, the way
    ``drift_chart`` keeps its own helpers): ``edges_um`` must be one longer than ``mass_frac``.
    """
    if not isinstance(psd_json, dict):
        return None, None
    edges = psd_json.get("edges_um")
    mass_frac = psd_json.get("mass_frac")
    if not edges or not mass_frac or len(edges) != len(mass_frac) + 1:
        return None, None
    centers = [(edges[i] + edges[i + 1]) / 2.0 for i in range(len(edges) - 1)]
    return centers, mass_frac


def median_d50(runs: Any) -> float | None:
    """Median ``d50_um`` of the included runs, or None when none survive."""
    values = [float(run.d50_um) for run in _included(runs)]
    return statistics.median(values) if values else None


def assign_series_colors(ids: list[int], previous: dict[int, str]) -> dict[int, str]:
    """Stable ``session_id → theme.SERIES`` slot map for the sessions in a compare.

    A session already in ``previous`` keeps its color; departed sessions free their slots; a
    newcomer takes the lowest free slot, in ``ids`` order (the sidebar's click order). Callers
    never pass more ids than ``theme.SERIES`` has slots — the sidebar caps the selection at 4.
    """
    colors = {session_id: previous[session_id] for session_id in ids if session_id in previous}
    free = [color for color in theme.SERIES if color not in set(colors.values())]
    for session_id in ids:
        if session_id not in colors:
            colors[session_id] = free.pop(0)
    return colors


__all__ = [
    "CompareGroup",
    "assign_series_colors",
    "compare_trend_points",
    "median_d50",
    "psd_curve",
]
