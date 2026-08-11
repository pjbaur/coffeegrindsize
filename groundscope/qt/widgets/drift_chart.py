"""Library drift chart: D50 at comparable grind settings across a burr set's sessions.

Spec: ``docs/superpowers/specs/2026-08-10-burr-wear-drift-chart-design.md``. Duck-typed on
plain objects (see ``session_psd_chart.py``'s module docstring) — never imports ``SavedRun``,
``LoadedRun``, or ``data.models.Run``. Sessions need ``id``/``started_at``; runs need
``grind_setting``/``d50_um``/``excluded``.

**Grouping rule:** runs group by ``grind_setting`` normalized with ``strip()`` +
``casefold()`` — exact match, no numeric parsing ("2.5" and "2.4" are different settings).
Each point is the median ``d50_um`` of a session's surviving runs at that setting; a group
draws only with points in ≥ 2 sessions (one point cannot show drift). X is session order
(oldest → newest by ``started_at``, ties by ``id``, 1-indexed), so every line shares one
scale and a session missing a setting is simply skipped by that line.
"""

from __future__ import annotations

import math
import statistics
from datetime import datetime
from typing import Any

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator
from PySide6.QtWidgets import QFrame, QVBoxLayout

from groundscope.qt import theme

_EMPTY_NO_SESSIONS = "No sessions yet."
_EMPTY_NO_REPEATS = "No setting used in 2+ sessions yet — drift needs repeat settings."


def _finite(value: Any) -> bool:
    return value is not None and math.isfinite(value)


def _normalize_setting(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text.casefold() if text else None


def _session_key(session: Any) -> tuple[datetime, int]:
    started = getattr(session, "started_at", None) or datetime.min
    return (started, int(getattr(session, "id", 0) or 0))


def drift_series(sessions: Any, runs_by_session: dict[int, Any] | None) -> list[tuple[str, list[tuple[int, float]]]]:
    """Per-setting drift series: ``[(label, [(session_x, median_d50), ...]), ...]``.

    Series appear in first-seen order (sessions in x order, runs in supplied order); labels
    keep the first-seen raw setting string (stripped, case preserved). Points sort by x.
    """
    ordered = sorted(list(sessions or []), key=_session_key)
    runs_map = runs_by_session or {}
    labels: dict[str, str] = {}
    buckets: dict[str, dict[int, list[float]]] = {}
    for x, session in enumerate(ordered, start=1):
        for run in runs_map.get(int(getattr(session, "id", 0) or 0)) or []:
            if getattr(run, "excluded", False):
                continue
            d50 = getattr(run, "d50_um", None)
            if not _finite(d50):
                continue
            key = _normalize_setting(getattr(run, "grind_setting", None))
            if key is None:
                continue
            labels.setdefault(key, str(run.grind_setting).strip())
            buckets.setdefault(key, {}).setdefault(x, []).append(float(d50))
    return [
        (labels[key], [(x, statistics.median(values)) for x, values in sorted(by_x.items())])
        for key, by_x in buckets.items()
        if len(by_x) >= 2
    ]


class DriftChart(QFrame):
    """D50 at comparable settings across sessions — burr wear over a burr set's life.

    One line per setting group (matplotlib's default color cycle distinguishes them; a
    single accent color cannot), legend labelled with the raw setting string. No target
    band: targets are per-session, and this chart spans many sessions.
    """

    def __init__(self, parent=None) -> None:  # noqa: ANN001
        super().__init__(parent)
        self.setObjectName("Card")
        self._figure = Figure(figsize=(5.0, 3.2), dpi=120, facecolor=theme.BG_CARD)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        self.canvas = FigureCanvasQTAgg(self._figure)
        layout.addWidget(self.canvas, 1)
        self._show_empty(_EMPTY_NO_SESSIONS)

    def set_sessions(self, sessions: Any, runs_by_session: dict[int, Any] | None) -> None:
        rows = list(sessions or [])
        if not rows:
            self._show_empty(_EMPTY_NO_SESSIONS)
            return
        series = drift_series(rows, runs_by_session)
        if not series:
            self._show_empty(_EMPTY_NO_REPEATS)
            return

        self._figure.clear()
        ax = self._figure.add_subplot(111)
        for label, points in series:
            xs = [x for x, _y in points]
            ys = [y for _x, y in points]
            ax.plot(xs, ys, marker="o", linewidth=1.5, label=label)
        ax.set_xlabel("Session (order)")
        ax.set_ylabel("D50 (µm)")
        ax.xaxis.set_major_locator(MaxNLocator(integer=True))
        ax.legend()
        self._figure.tight_layout()
        self.canvas.draw_idle()

    def _show_empty(self, message: str) -> None:
        self._figure.clear()
        ax = self._figure.add_subplot(111)
        ax.set_axis_off()
        ax.text(0.5, 0.5, message, ha="center", va="center", transform=ax.transAxes, color=theme.TEXT_MUTED)
        self.canvas.draw_idle()


__all__ = ["DriftChart", "drift_series"]
