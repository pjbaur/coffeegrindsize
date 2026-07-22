"""Session Cockpit trend chart: D50 vs. grind setting (or shot order), with a span band.

Duck-typed on run objects (see ``session_psd_chart.py``'s module docstring) — never imports
``SavedRun``, ``LoadedRun``, or ``data.models.Run``.
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtWidgets import QFrame, QVBoxLayout

from groundscope.qt import theme

_EMPTY_MESSAGE = "No shots yet."


class TrendChart(QFrame):
    """D50 vs. grind setting, tracking whether the burr adjustment is dialing toward target.

    **X-axis rule:** each included run's ``grind_setting`` is parsed as a float. If EVERY
    included run parses, the chart plots against that numeric value and labels the axis
    "Grind Setting". If ANY included run's setting is ``None`` or fails to parse, ALL points
    fall back to shot order instead (oldest → newest by ``captured_at``, ties broken by
    ``id``, 1-indexed) and the axis is labelled "Shot (order)". The two scales are never
    mixed within one plot — it's all-numeric or all-shot-order.

    **Span band:** ``span`` (D90/D10, a ratio ≥ 1) is not a size — it is turned into a visual
    band around each point by ``[d50 / sqrt(span), d50 * sqrt(span)]`` and drawn as a shaded
    ribbon under the D50 line (points with no ``span`` collapse the ribbon to zero width at
    that x). This is a rough, symmetric-in-log-space visualization choice, not a statistical
    confidence interval.

    A target — ``(target_d50_um, target_tolerance_um)`` — is optional: with no target (or a
    target whose ``target_d50_um`` is ``None``), no band is drawn. With a tolerance, the
    target renders as a shaded horizontal band at ``target_d50_um ± target_tolerance_um``;
    with no tolerance it renders as a single horizontal line.
    """

    def __init__(self, parent=None) -> None:  # noqa: ANN001
        super().__init__(parent)
        self.setObjectName("Card")
        self._figure = Figure(figsize=(5.0, 3.2), dpi=120, facecolor=theme.BG_CARD)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        self.canvas = FigureCanvasQTAgg(self._figure)
        layout.addWidget(self.canvas, 1)
        self._show_empty()

    def set_runs(self, runs: Any, *, target: tuple[float | None, float | None] | None = None) -> None:
        included = [
            run for run in (runs or []) if not getattr(run, "excluded", False) and _finite(getattr(run, "d50_um", None))
        ]
        if not included:
            self._show_empty()
            return

        xs, xlabel = _resolve_x(included)
        points = sorted(zip(xs, included), key=lambda pair: pair[0])
        xs_sorted = [x for x, _run in points]
        ys = [float(run.d50_um) for _x, run in points]
        lows, highs = _span_band(points)

        self._figure.clear()
        ax = self._figure.add_subplot(111)

        _draw_target_band(ax, target)
        if any(low != high for low, high in zip(lows, highs)):
            ax.fill_between(xs_sorted, lows, highs, color=theme.ACCENT, alpha=0.15, zorder=1)
        ax.plot(xs_sorted, ys, marker="o", color=theme.ACCENT, linewidth=1.5, zorder=3)

        ax.set_xlabel(xlabel)
        ax.set_ylabel("D50 (µm)")
        self._figure.tight_layout()
        self.canvas.draw_idle()

    def _show_empty(self, message: str = _EMPTY_MESSAGE) -> None:
        self._figure.clear()
        ax = self._figure.add_subplot(111)
        ax.set_axis_off()
        ax.text(0.5, 0.5, message, ha="center", va="center", transform=ax.transAxes, color=theme.TEXT_MUTED)
        self.canvas.draw_idle()


def _finite(value: Any) -> bool:
    return value is not None and math.isfinite(value)


def _parse_setting(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _resolve_x(runs: list[Any]) -> tuple[list[float], str]:
    parsed = [_parse_setting(getattr(run, "grind_setting", None)) for run in runs]
    if all(value is not None for value in parsed):
        return parsed, "Grind Setting"

    order = sorted(range(len(runs)), key=lambda i: (_captured_key(runs[i]), getattr(runs[i], "id", 0) or 0))
    xs = [0.0] * len(runs)
    for rank, i in enumerate(order, start=1):
        xs[i] = float(rank)
    return xs, "Shot (order)"


def _captured_key(run: Any) -> datetime:
    return getattr(run, "captured_at", None) or datetime.min


def _span_band(points: list[tuple[float, Any]]) -> tuple[list[float], list[float]]:
    lows: list[float] = []
    highs: list[float] = []
    for _x, run in points:
        d50 = float(run.d50_um)
        span = getattr(run, "span", None)
        if span is not None and _finite(span) and span > 0:
            factor = math.sqrt(span)
            lows.append(d50 / factor)
            highs.append(d50 * factor)
        else:
            lows.append(d50)
            highs.append(d50)
    return lows, highs


def _draw_target_band(ax: Any, target: tuple[float | None, float | None] | None) -> None:
    if target is None:
        return
    target_d50_um, target_tolerance_um = target
    if target_d50_um is None:
        return
    if target_tolerance_um is None:
        ax.axhline(target_d50_um, color=theme.WARNING, linestyle="--", linewidth=1.2, zorder=2)
    else:
        ax.axhspan(
            target_d50_um - target_tolerance_um,
            target_d50_um + target_tolerance_um,
            color=theme.WARNING,
            alpha=0.15,
            zorder=0,
        )


__all__ = ["TrendChart"]
