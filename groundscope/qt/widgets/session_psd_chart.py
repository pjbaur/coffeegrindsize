"""Session Cockpit PSD overlay: current shot solid, prior session shots ghosted.

Draws from each run's stored ``psd_json`` snapshot rather than a live ``AnalysisState`` (spec
§2.2), so it renders equally well for an in-progress shot or a run pulled back out of the
database. Runs are duck-typed — this module never imports ``SavedRun``, ``LoadedRun``, or
``data.models.Run`` — so the same widget serves the cockpit's chart row, Library's session
detail, and Library's single-run detail (Phase 7); see ``library/run_pane.py``'s docstring for
why a persisted run needs this rather than a live-state-driven chart.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtWidgets import QFrame, QVBoxLayout

from groundscope.qt import theme

_EMPTY_MESSAGE = "Drop a shot to see its distribution."


class SessionPsdChart(QFrame):
    """Overlaid particle-size-distribution curves for a session's runs.

    ``set_runs`` plots each run's stored ``psd_json`` snapshot ({"edges_um": [...N+1...],
    "mass_frac": [...N...]}) as a curve over bin centres. The current run (``current_run_id``,
    else the newest by ``captured_at``) is drawn solid and accented; every other run is
    ghosted (thin, muted, low alpha). A target — ``(target_d50_um, target_tolerance_um)`` — is
    optional: with no target (or a target whose ``target_d50_um`` is ``None``), no band is
    drawn. When a tolerance is given, the target renders as a shaded vertical band spanning
    ``target_d50_um ± target_tolerance_um``; with no tolerance it renders as a single vertical
    line at the target.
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

    def set_runs(
        self,
        runs: Any,
        *,
        target: tuple[float | None, float | None] | None = None,
        current_run_id: int | None = None,
    ) -> None:
        included = [
            run for run in (runs or []) if not getattr(run, "excluded", False) and getattr(run, "psd_json", None)
        ]
        if not included:
            self._show_empty()
            return

        current_id = current_run_id if current_run_id is not None else _newest_run_id(included)

        self._figure.clear()
        ax = self._figure.add_subplot(111)

        plotted = 0
        for run in included:
            centers, mass_frac = _psd_curve(getattr(run, "psd_json", None))
            if centers is None:
                continue
            if getattr(run, "id", None) == current_id:
                ax.plot(centers, mass_frac, color=theme.ACCENT, linewidth=2.0, alpha=1.0, zorder=3)
            else:
                ax.plot(centers, mass_frac, color=theme.TEXT_MUTED, linewidth=1.0, alpha=0.35, zorder=1)
            plotted += 1

        if plotted == 0:
            self._show_empty()
            return

        _draw_target_band(ax, target)

        ax.set_xscale("log")
        ax.set_xlabel("Particle Diameter (µm)")
        ax.set_ylabel("Fraction of Total Mass")
        self._figure.tight_layout()
        self.canvas.draw_idle()

    def _show_empty(self, message: str = _EMPTY_MESSAGE) -> None:
        self._figure.clear()
        ax = self._figure.add_subplot(111)
        ax.set_axis_off()
        ax.text(0.5, 0.5, message, ha="center", va="center", transform=ax.transAxes, color=theme.TEXT_MUTED)
        self.canvas.draw_idle()


def _psd_curve(psd_json: Any) -> tuple[list[float], list[float]] | tuple[None, None]:
    if not isinstance(psd_json, dict):
        return None, None
    edges = psd_json.get("edges_um")
    mass_frac = psd_json.get("mass_frac")
    if not edges or not mass_frac or len(edges) != len(mass_frac) + 1:
        return None, None
    centers = [(edges[i] + edges[i + 1]) / 2.0 for i in range(len(edges) - 1)]
    return centers, mass_frac


def _newest_run_id(runs: list[Any]) -> int | None:
    newest = max(runs, key=lambda run: (_captured_key(run), getattr(run, "id", 0) or 0))
    return getattr(newest, "id", None)


def _captured_key(run: Any) -> datetime:
    return getattr(run, "captured_at", None) or datetime.min


def _draw_target_band(ax: Any, target: tuple[float | None, float | None] | None) -> None:
    if target is None:
        return
    target_d50_um, target_tolerance_um = target
    if target_d50_um is None:
        return
    if target_tolerance_um is None:
        ax.axvline(target_d50_um, color=theme.WARNING, linestyle="--", linewidth=1.2, zorder=2)
    else:
        ax.axvspan(
            target_d50_um - target_tolerance_um,
            target_d50_um + target_tolerance_um,
            color=theme.WARNING,
            alpha=0.15,
            zorder=0,
        )


__all__ = ["SessionPsdChart"]
