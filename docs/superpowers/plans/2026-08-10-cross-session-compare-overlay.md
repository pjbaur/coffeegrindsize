# Cross-Session Compare Overlay Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Cmd+click 2–4 sessions in the Library tree to see their PSD curves and D50 trends overlaid in one color-coded detail pane.

**Architecture:** New pure-helper + widget module `groundscope/qt/widgets/compare_charts.py` (two chart widgets, DB-free, duck-typed runs — the `drift_chart.py` pattern), a new DB-free `groundscope/qt/library/compare_pane.py`, sidebar multi-select via `ExtendedSelection` with selection logic centralized on `selectionChanged`, and read-side wiring in `library_view.py` which alone touches the database.

**Tech Stack:** Python 3.10+, PySide6, matplotlib (`FigureCanvasQTAgg`), SQLAlchemy repository layer, pytest + pytest-qt (offscreen).

**Spec:** `docs/superpowers/specs/2026-08-10-cross-session-compare-overlay-design.md` — the authority on every behavior below.

## Global Constraints

- Test command: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest -q` — baseline **374 passed** before Task 1; every task ends green (baseline + all tests added so far).
- Lint: `uv run --extra dev ruff check .` must stay clean.
- Never touch `groundscope/analysis` or `groundscope/core` (regression-locked).
- Existing tests are expected to pass **unmodified**. If an edit to an existing test proves unavoidable, stop and log it in `.claude/test-change-log.md` per project CLAUDE.md before proceeding.
- Chart widgets never import `SavedRun`, `LoadedRun`, or `data.models.*` — duck-typed runs only.
- Series palette is exactly `("#2A78D6", "#EB6834", "#1BAF7A", "#EDA100")` (dataviz-validated on white; do not substitute hues).
- Every commit message ends with: `Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>`.

---

### Task 1: theme.SERIES + pure compare helpers

**Files:**
- Modify: `groundscope/qt/theme.py` (add one constant after `DANGER`, line ~20)
- Create: `groundscope/qt/widgets/compare_charts.py` (helpers only; widgets come in Task 2)
- Create: `tests/qt/test_compare_charts.py`

**Interfaces:**
- Consumes: nothing new.
- Produces (used by Tasks 2, 3, 5):
  - `theme.SERIES: tuple[str, ...]`
  - `CompareGroup(session_id: int, label: str, color: str, runs: list)` frozen dataclass
  - `compare_trend_points(groups) -> tuple[list[list[tuple[float, float]]], str]`
  - `psd_curve(psd_json) -> tuple[list[float], list[float]] | tuple[None, None]`
  - `median_d50(runs) -> float | None`
  - `assign_series_colors(ids: list[int], previous: dict[int, str]) -> dict[int, str]`

- [x] **Step 1: Write the failing tests**

Create `tests/qt/test_compare_charts.py`:

```python
"""Compare-chart tests: pure helpers (Task 1) and the two compare widgets (Task 2).

Presentation-layer only — lightweight ``SimpleNamespace`` stubs stand in for ORM rows, the
same way ``test_drift_chart.py`` does.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import math
from datetime import datetime
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from groundscope.qt import theme
from groundscope.qt.widgets.compare_charts import (
    CompareGroup,
    assign_series_colors,
    compare_trend_points,
    median_d50,
    psd_curve,
)

_PSD = {"edges_um": [100.0, 200.0, 400.0], "mass_frac": [0.4, 0.6]}


def _run(**kwargs):
    defaults = dict(
        id=1, grind_setting="6.0", d50_um=400.0, excluded=False, captured_at=None, psd_json=None
    )
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def _group(session_id=1, label="2026-07-20 · Ethiopia", color="#2A78D6", runs=()):
    return CompareGroup(session_id=session_id, label=label, color=color, runs=list(runs))


# --- theme -----------------------------------------------------------------------------------


def test_series_palette_is_the_validated_four():
    assert theme.SERIES == ("#2A78D6", "#EB6834", "#1BAF7A", "#EDA100")


# --- compare_trend_points --------------------------------------------------------------------


def test_all_numeric_settings_plot_against_grind_setting_sorted():
    groups = [
        _group(runs=[_run(id=2, grind_setting="8.0", d50_um=600.0), _run(id=1, grind_setting="6.0", d50_um=400.0)]),
        _group(session_id=2, runs=[_run(id=3, grind_setting="7.0", d50_um=500.0)]),
    ]
    points, xlabel = compare_trend_points(groups)
    assert xlabel == "Grind Setting"
    assert points == [[(6.0, 400.0), (8.0, 600.0)], [(7.0, 500.0)]]


def test_one_unparseable_setting_anywhere_drops_all_groups_to_shot_order():
    groups = [
        _group(
            runs=[
                _run(id=1, grind_setting="6.0", d50_um=400.0, captured_at=datetime(2026, 7, 20, 10, 0)),
                _run(id=2, grind_setting="fine", d50_um=420.0, captured_at=datetime(2026, 7, 20, 9, 0)),
            ]
        ),
        _group(session_id=2, runs=[_run(id=3, grind_setting="7.0", d50_um=500.0)]),
    ]
    points, xlabel = compare_trend_points(groups)
    assert xlabel == "Shot (order)"
    # Group 1: oldest → newest by captured_at, 1-indexed. Group 2 restarts at 1.
    assert points == [[(1.0, 420.0), (2.0, 400.0)], [(1.0, 500.0)]]


def test_excluded_and_non_finite_runs_drop_before_the_numeric_rule():
    # The only unparseable setting is on an excluded run, so numeric mode survives.
    groups = [
        _group(
            runs=[
                _run(id=1, grind_setting="6.0", d50_um=400.0),
                _run(id=2, grind_setting="coarse", d50_um=500.0, excluded=True),
                _run(id=3, grind_setting="7.0", d50_um=math.nan),
                _run(id=4, grind_setting="8.0", d50_um=None),
            ]
        )
    ]
    points, xlabel = compare_trend_points(groups)
    assert xlabel == "Grind Setting"
    assert points == [[(6.0, 400.0)]]


def test_shot_order_ties_on_captured_at_break_by_id():
    same = datetime(2026, 7, 20, 10, 0)
    groups = [
        _group(
            runs=[
                _run(id=9, grind_setting=None, d50_um=900.0, captured_at=same),
                _run(id=4, grind_setting=None, d50_um=400.0, captured_at=same),
            ]
        )
    ]
    points, _xlabel = compare_trend_points(groups)
    assert points == [[(1.0, 400.0), (2.0, 900.0)]]


def test_empty_inputs_are_fine():
    assert compare_trend_points([]) == ([], "Shot (order)")
    assert compare_trend_points([_group(runs=[])]) == ([[]], "Shot (order)")


# --- psd_curve -------------------------------------------------------------------------------


def test_psd_curve_returns_bin_centers():
    centers, mass = psd_curve(dict(_PSD))
    assert centers == [150.0, 300.0]
    assert mass == [0.4, 0.6]


def test_psd_curve_rejects_malformed_json():
    assert psd_curve(None) == (None, None)
    assert psd_curve("not a dict") == (None, None)
    assert psd_curve({"edges_um": [1.0, 2.0], "mass_frac": [0.5, 0.5]}) == (None, None)


# --- median_d50 ------------------------------------------------------------------------------


def test_median_d50_skips_excluded_and_non_finite():
    runs = [
        _run(d50_um=400.0),
        _run(d50_um=500.0),
        _run(d50_um=600.0),
        _run(d50_um=100.0, excluded=True),
        _run(d50_um=math.nan),
        _run(d50_um=None),
    ]
    assert median_d50(runs) == 500.0


def test_median_d50_empty_is_none():
    assert median_d50([]) is None
    assert median_d50(None) is None


# --- assign_series_colors --------------------------------------------------------------------


def test_colors_assigned_in_id_list_order_from_the_palette():
    colors = assign_series_colors([10, 20], {})
    assert colors == {10: theme.SERIES[0], 20: theme.SERIES[1]}


def test_survivors_keep_their_color_when_one_leaves():
    before = assign_series_colors([10, 20, 30], {})
    after = assign_series_colors([20, 30], before)
    assert after[20] == before[20]
    assert after[30] == before[30]


def test_a_newcomer_takes_the_lowest_freed_slot():
    before = assign_series_colors([10, 20], {})  # 10 → slot 0, 20 → slot 1
    after = assign_series_colors([20, 30], before)  # 10 left; 30 gets freed slot 0
    assert after == {20: theme.SERIES[1], 30: theme.SERIES[0]}
```

- [x] **Step 2: Run tests to verify they fail**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest tests/qt/test_compare_charts.py -q`
Expected: FAIL at import — `No module named 'groundscope.qt.widgets.compare_charts'` (plus the theme test failing on missing `SERIES` if run selectively).

- [x] **Step 3: Implement**

In `groundscope/qt/theme.py`, directly after `DANGER = "#9E3B2C"`:

```python
#: Categorical series palette for multi-session charts (compare overlay). Validated with the
#: dataviz palette validator on the white card surface: CVD-safe adjacent pairs, fixed slot
#: order, never cycled. Aqua/yellow sit below 3:1 contrast on white — any chart using them
#: must pair color with a legend + table (see the compare pane).
SERIES = ("#2A78D6", "#EB6834", "#1BAF7A", "#EDA100")
```

Create `groundscope/qt/widgets/compare_charts.py`:

```python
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
```

- [x] **Step 4: Run tests to verify they pass**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest tests/qt/test_compare_charts.py -q`
Expected: all Task-1 tests PASS.

- [x] **Step 5: Full suite + lint, then commit**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest -q` (374 + new all green) and `uv run --extra dev ruff check .`

```bash
git add groundscope/qt/theme.py groundscope/qt/widgets/compare_charts.py tests/qt/test_compare_charts.py
git commit -m "feat: series palette and pure helpers for session compare

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 2: ComparePsdChart + CompareTrendChart widgets

**Files:**
- Modify: `groundscope/qt/widgets/compare_charts.py` (append widgets below the helpers)
- Modify: `tests/qt/test_compare_charts.py` (append widget tests)

**Interfaces:**
- Consumes: Task 1's `CompareGroup`, `compare_trend_points`, `psd_curve`, `_included`.
- Produces (used by Task 3): `ComparePsdChart.set_groups(groups)`, `CompareTrendChart.set_groups(groups)` — both accept a list of `CompareGroup`.

- [x] **Step 1: Write the failing tests**

Append to `tests/qt/test_compare_charts.py`:

```python
# --- widgets ---------------------------------------------------------------------------------

from groundscope.qt.widgets.compare_charts import ComparePsdChart, CompareTrendChart


def _axis_text(chart):
    return chart._figure.axes[0].texts[0].get_text()


def test_psd_widget_empty_state(qtbot):
    chart = ComparePsdChart()
    qtbot.addWidget(chart)
    chart.set_groups([])
    assert _axis_text(chart) == "No distribution data in the selected sessions."
    assert sum(len(ax.lines) for ax in chart._figure.axes) == 0


def test_psd_widget_draws_every_run_curve_in_its_group_color(qtbot):
    chart = ComparePsdChart()
    qtbot.addWidget(chart)
    groups = [
        _group(
            session_id=1,
            label="A",
            color="#2A78D6",
            runs=[_run(id=1, psd_json=dict(_PSD)), _run(id=2, psd_json=dict(_PSD))],
        ),
        _group(session_id=2, label="B", color="#EB6834", runs=[_run(id=3, psd_json=dict(_PSD))]),
    ]
    chart.set_groups(groups)
    ax = chart._figure.axes[0]
    assert len(ax.lines) == 3  # legend uses proxy handles, not plotted lines
    assert [line.get_color() for line in ax.lines] == ["#2A78D6", "#2A78D6", "#EB6834"]
    assert all(line.get_alpha() == 0.55 for line in ax.lines)
    assert [t.get_text() for t in ax.get_legend().get_texts()] == ["A", "B"]
    assert ax.get_xscale() == "log"
    assert ax.get_xlabel() == "Particle Diameter (µm)"
    assert ax.get_ylabel() == "Fraction of Total Mass"


def test_psd_widget_skips_excluded_and_curveless_runs_but_keeps_the_legend_row(qtbot):
    chart = ComparePsdChart()
    qtbot.addWidget(chart)
    groups = [
        _group(session_id=1, label="A", color="#2A78D6", runs=[_run(id=1, psd_json=dict(_PSD))]),
        _group(
            session_id=2,
            label="B",
            color="#EB6834",
            runs=[_run(id=2, psd_json=None), _run(id=3, psd_json=dict(_PSD), excluded=True)],
        ),
    ]
    chart.set_groups(groups)
    ax = chart._figure.axes[0]
    assert len(ax.lines) == 1  # B contributes no curves...
    assert [t.get_text() for t in ax.get_legend().get_texts()] == ["A", "B"]  # ...but stays identified


def test_psd_widget_empty_when_no_group_has_a_curve(qtbot):
    chart = ComparePsdChart()
    qtbot.addWidget(chart)
    chart.set_groups([_group(runs=[_run(id=1, psd_json=None)])])
    assert _axis_text(chart) == "No distribution data in the selected sessions."


def test_trend_widget_empty_state(qtbot):
    chart = CompareTrendChart()
    qtbot.addWidget(chart)
    chart.set_groups([_group(runs=[])])
    assert _axis_text(chart) == "No shots to compare."
    assert sum(len(ax.lines) for ax in chart._figure.axes) == 0


def test_trend_widget_draws_one_line_per_group_with_points(qtbot):
    chart = CompareTrendChart()
    qtbot.addWidget(chart)
    groups = [
        _group(
            session_id=1,
            label="A",
            color="#2A78D6",
            runs=[_run(id=1, grind_setting="8.0", d50_um=600.0), _run(id=2, grind_setting="6.0", d50_um=400.0)],
        ),
        _group(session_id=2, label="B", color="#EB6834", runs=[]),
    ]
    chart.set_groups(groups)
    ax = chart._figure.axes[0]
    assert len(ax.lines) == 1  # the empty group draws no data line
    assert list(ax.lines[0].get_xdata()) == [6.0, 8.0]
    assert list(ax.lines[0].get_ydata()) == [400.0, 600.0]
    assert ax.lines[0].get_color() == "#2A78D6"
    assert [t.get_text() for t in ax.get_legend().get_texts()] == ["A", "B"]
    assert ax.get_xlabel() == "Grind Setting"
    assert ax.get_ylabel() == "D50 (µm)"


def test_trend_widget_falls_back_to_shot_order_when_any_setting_is_unparseable(qtbot):
    chart = CompareTrendChart()
    qtbot.addWidget(chart)
    groups = [
        _group(session_id=1, label="A", color="#2A78D6", runs=[_run(id=1, grind_setting="6.0", d50_um=400.0)]),
        _group(session_id=2, label="B", color="#EB6834", runs=[_run(id=2, grind_setting="fine", d50_um=500.0)]),
    ]
    chart.set_groups(groups)
    ax = chart._figure.axes[0]
    assert ax.get_xlabel() == "Shot (order)"
    assert [list(line.get_xdata()) for line in ax.lines] == [[1.0], [1.0]]
```

- [x] **Step 2: Run tests to verify they fail**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest tests/qt/test_compare_charts.py -q`
Expected: FAIL — `ImportError: cannot import name 'ComparePsdChart'`.

- [x] **Step 3: Implement the widgets**

Append to `groundscope/qt/widgets/compare_charts.py` (extend the existing imports rather than duplicating them):

```python
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from PySide6.QtWidgets import QFrame, QVBoxLayout

_EMPTY_PSD = "No distribution data in the selected sessions."
_EMPTY_TREND = "No shots to compare."


class _CompareChartBase(QFrame):
    """Shared card/figure scaffolding for the two compare charts (the TrendChart pattern)."""

    def __init__(self, parent=None) -> None:  # noqa: ANN001
        super().__init__(parent)
        self.setObjectName("Card")
        self._figure = Figure(figsize=(5.0, 3.2), dpi=120, facecolor=theme.BG_CARD)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        self.canvas = FigureCanvasQTAgg(self._figure)
        layout.addWidget(self.canvas, 1)

    def _show_empty(self, message: str) -> None:
        self._figure.clear()
        ax = self._figure.add_subplot(111)
        ax.set_axis_off()
        ax.text(0.5, 0.5, message, ha="center", va="center", transform=ax.transAxes, color=theme.TEXT_MUTED)
        self.canvas.draw_idle()

    @staticmethod
    def _legend(ax, groups) -> None:  # noqa: ANN001
        """One full-opacity proxy handle per group, so even a curveless session stays named."""
        ax.legend(handles=[Line2D([], [], color=group.color, linewidth=2.0, label=group.label) for group in groups])


class ComparePsdChart(_CompareChartBase):
    """Every compared session's PSD curves overlaid, thin and translucent, session-colored."""

    def __init__(self, parent=None) -> None:  # noqa: ANN001
        super().__init__(parent)
        self._show_empty(_EMPTY_PSD)

    def set_groups(self, groups: Any) -> None:
        rows = list(groups or [])
        curves: list[tuple[str, list[float], list[float]]] = []
        for group in rows:
            # Not _included: the PSD overlay keys on psd_json, not d50 — the same inclusion
            # rule SessionPsdChart applies (spec: "runs without psd_json appear in trend and
            # summary counts but not the PSD overlay", and vice versa for a d50-less run).
            for run in group.runs or []:
                if getattr(run, "excluded", False):
                    continue
                centers, mass_frac = psd_curve(getattr(run, "psd_json", None))
                if centers is not None:
                    curves.append((group.color, centers, mass_frac))
        if not curves:
            self._show_empty(_EMPTY_PSD)
            return

        self._figure.clear()
        ax = self._figure.add_subplot(111)
        for color, centers, mass_frac in curves:
            ax.plot(centers, mass_frac, color=color, linewidth=1.2, alpha=0.55)
        self._legend(ax, rows)
        ax.set_xscale("log")
        ax.set_xlabel("Particle Diameter (µm)")
        ax.set_ylabel("Fraction of Total Mass")
        self._figure.tight_layout()
        self.canvas.draw_idle()


class CompareTrendChart(_CompareChartBase):
    """Every compared session's D50 line overlaid — no span ribbons, no target bands."""

    def __init__(self, parent=None) -> None:  # noqa: ANN001
        super().__init__(parent)
        self._show_empty(_EMPTY_TREND)

    def set_groups(self, groups: Any) -> None:
        rows = list(groups or [])
        points, xlabel = compare_trend_points(rows)
        if not any(points):
            self._show_empty(_EMPTY_TREND)
            return

        self._figure.clear()
        ax = self._figure.add_subplot(111)
        for group, pts in zip(rows, points):
            if pts:
                ax.plot([x for x, _y in pts], [y for _x, y in pts], marker="o", color=group.color, linewidth=1.5)
        self._legend(ax, rows)
        ax.set_xlabel(xlabel)
        ax.set_ylabel("D50 (µm)")
        self._figure.tight_layout()
        self.canvas.draw_idle()
```

Extend `__all__` with `"ComparePsdChart"` and `"CompareTrendChart"`.

- [x] **Step 4: Run tests to verify they pass**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest tests/qt/test_compare_charts.py -q`
Expected: PASS.

- [x] **Step 5: Full suite + lint, then commit**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest -q` and `uv run --extra dev ruff check .`

```bash
git add groundscope/qt/widgets/compare_charts.py tests/qt/test_compare_charts.py
git commit -m "feat: compare PSD and trend chart widgets

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 3: ComparePane

**Files:**
- Create: `groundscope/qt/library/compare_pane.py`
- Modify: `groundscope/qt/library/__init__.py` (export `ComparePane`, `CompareEntry`)
- Create: `tests/qt/test_compare_pane.py`

**Interfaces:**
- Consumes: Task 2's `ComparePsdChart`/`CompareTrendChart`, Task 1's `CompareGroup`; `_common.EMPTY`, `_common.format_um`.
- Produces (used by Task 5):
  - `CompareEntry(session_id: int, label: str, color: str, runs: list, grinder_name: str, burr_set_name: str, median_d50_um: float | None, target_text: str)` frozen dataclass
  - `ComparePane.set_sessions(entries: list[CompareEntry])`

- [x] **Step 1: Write the failing tests**

Create `tests/qt/test_compare_pane.py`:

```python
"""ComparePane tests — DB-free, namespace-driven, like the other library pane tests."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from groundscope.qt.library import CompareEntry, ComparePane

_PSD = {"edges_um": [100.0, 200.0, 400.0], "mass_frac": [0.4, 0.6]}


def _run(**kwargs):
    defaults = dict(
        id=1, grind_setting="6.0", d50_um=400.0, excluded=False, captured_at=None, psd_json=dict(_PSD)
    )
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def _entry(**kwargs):
    defaults = dict(
        session_id=1,
        label="2026-07-20 · Ethiopia",
        color="#2A78D6",
        runs=[_run()],
        grinder_name="Niche Zero",
        burr_set_name="Mazzer 63mm",
        median_d50_um=410.0,
        target_text="400±50 µm",
    )
    defaults.update(kwargs)
    return CompareEntry(**defaults)


def test_pane_renders_heading_table_and_charts(qtbot):
    pane = ComparePane()
    qtbot.addWidget(pane)
    entries = [
        _entry(),
        _entry(session_id=2, label="2026-07-10 · Kenya", color="#EB6834", runs=[_run(id=2, d50_um=520.0)]),
    ]
    pane.set_sessions(entries)

    assert pane.heading.text() == "Comparing 2 sessions"
    assert pane.table.rowCount() == 2
    assert pane.table.item(0, 0).background().color().name().upper() == "#2A78D6"
    assert pane.table.item(0, 1).text() == "2026-07-20 · Ethiopia"
    assert pane.table.item(0, 2).text() == "Niche Zero › Mazzer 63mm"
    assert pane.table.item(0, 3).text() == "1"
    assert pane.table.item(0, 4).text() == "410 µm"
    assert pane.table.item(0, 5).text() == "400±50 µm"
    assert sum(len(ax.lines) for ax in pane.psd_chart._figure.axes) == 2
    assert sum(len(ax.lines) for ax in pane.trend_chart._figure.axes) == 2


def test_pane_dashes_a_missing_median(qtbot):
    pane = ComparePane()
    qtbot.addWidget(pane)
    pane.set_sessions([_entry(median_d50_um=None), _entry(session_id=2, color="#EB6834")])
    assert pane.table.item(0, 4).text() == "—"


def test_pane_clears_on_empty(qtbot):
    pane = ComparePane()
    qtbot.addWidget(pane)
    pane.set_sessions([_entry(), _entry(session_id=2, color="#EB6834")])
    pane.set_sessions([])
    assert pane.heading.text() == "—"
    assert pane.table.rowCount() == 0
    assert sum(len(ax.lines) for ax in pane.psd_chart._figure.axes) == 0
```

- [x] **Step 2: Run tests to verify they fail**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest tests/qt/test_compare_pane.py -q`
Expected: FAIL — `ImportError: cannot import name 'ComparePane'`.

- [x] **Step 3: Implement**

Create `groundscope/qt/library/compare_pane.py`:

```python
"""Library compare detail: 2-4 sessions' PSD curves and D50 trends overlaid, color-coded.

Spec: ``docs/superpowers/specs/2026-08-10-cross-session-compare-overlay-design.md``. DB-free
like every library pane — ``LibraryView`` builds :class:`CompareEntry` objects (the only place
with database access) and this pane renders them. The summary table is not decoration: two of
the four ``theme.SERIES`` hues sit below 3:1 contrast on white, so the table + legend are the
relief channel that keeps session identity from being color-alone.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QLabel,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from groundscope.qt.library._common import EMPTY, format_um
from groundscope.qt.widgets.compare_charts import CompareGroup, ComparePsdChart, CompareTrendChart

_COLUMNS = ("", "Session", "Grinder › Burr set", "Shots", "Median D50", "Target")


@dataclass(frozen=True)
class CompareEntry:
    """Everything the pane shows about one compared session, precomputed by ``LibraryView``."""

    session_id: int
    label: str
    color: str
    runs: list
    grinder_name: str
    burr_set_name: str
    median_d50_um: float | None
    target_text: str


class ComparePane(QWidget):
    """Read-only side-by-side view of the compared sessions. No signals in V1."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        self.heading = QLabel(EMPTY)
        self.heading.setObjectName("Heading")
        layout.addWidget(self.heading)

        self.table = QTableWidget(0, len(_COLUMNS))
        self.table.setHorizontalHeaderLabels(list(_COLUMNS))
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 24)
        layout.addWidget(self.table)

        charts = QSplitter(Qt.Orientation.Horizontal)
        self.psd_chart = ComparePsdChart()
        self.trend_chart = CompareTrendChart()
        charts.addWidget(self.psd_chart)
        charts.addWidget(self.trend_chart)
        charts.setStretchFactor(0, 1)
        charts.setStretchFactor(1, 1)
        layout.addWidget(charts, 1)

    def set_sessions(self, entries: list[CompareEntry]) -> None:
        rows = list(entries or [])
        if not rows:
            self.heading.setText(EMPTY)
            self.table.setRowCount(0)
            self.psd_chart.set_groups([])
            self.trend_chart.set_groups([])
            return

        self.heading.setText(f"Comparing {len(rows)} sessions")
        self.table.setRowCount(len(rows))
        for row, entry in enumerate(rows):
            swatch = QTableWidgetItem()
            swatch.setBackground(QColor(entry.color))
            values = (
                entry.label,
                f"{entry.grinder_name} › {entry.burr_set_name}",
                str(len(entry.runs)),
                format_um(entry.median_d50_um),
                entry.target_text,
            )
            self.table.setItem(row, 0, swatch)
            for column, text in enumerate(values, start=1):
                self.table.setItem(row, column, QTableWidgetItem(text))

        groups = [
            CompareGroup(session_id=e.session_id, label=e.label, color=e.color, runs=e.runs) for e in rows
        ]
        self.psd_chart.set_groups(groups)
        self.trend_chart.set_groups(groups)


__all__ = ["CompareEntry", "ComparePane"]
```

In `groundscope/qt/library/__init__.py`, add the import and the two `__all__` entries:

```python
from groundscope.qt.library.compare_pane import CompareEntry, ComparePane
```

(keep `__all__` alphabetized: `"CompareEntry"`, `"ComparePane"` slot in after `"BurrSetDetailPane"`).

- [x] **Step 4: Run tests to verify they pass**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest tests/qt/test_compare_pane.py -q`
Expected: PASS.

- [x] **Step 5: Full suite + lint, then commit**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest -q` and `uv run --extra dev ruff check .`

```bash
git add groundscope/qt/library/compare_pane.py groundscope/qt/library/__init__.py tests/qt/test_compare_pane.py
git commit -m "feat: compare detail pane with summary table and overlay charts

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 4: Sidebar multi-select

**Files:**
- Modify: `groundscope/qt/widgets/sidebar.py`
- Modify: `tests/qt/test_sidebar.py` (**append** new tests only; existing tests untouched)

**Interfaces:**
- Consumes: nothing new.
- Produces (used by Task 5): `Sidebar.compare_requested = Signal(list)` (session ids, click order), `Sidebar.compare_limit_hit = Signal()`.

**Behavior being built (spec "Sidebar multi-select"):** `ExtendedSelection`; selection logic centralized on `selectionChanged`; ≥2 selected session nodes → `compare_requested`; <2 → the existing per-kind single-node emission (for the lone selected node if exactly one node is selected, else for the current node); non-session nodes never count toward a compare; a selection change that would push the compare past 4 sessions deselects the newcomers beyond the fourth and fires `compare_limit_hit` once. `_current_changed` is **removed** — every caller reaches selection through `setCurrentIndex` (which is `ClearAndSelect`, so it fires `selectionChanged`), and one emission path means no double renders.

- [x] **Step 1: Write the failing tests**

Append to `tests/qt/test_sidebar.py`:

```python
# ---------------------------------------------------------------------------
# Cross-session compare: multi-select (spec 2026-08-10 compare overlay)
# ---------------------------------------------------------------------------
from PySide6.QtCore import QItemSelectionModel


def _compare_tree(qtbot, n_sessions: int) -> Sidebar:
    sidebar = Sidebar()
    qtbot.addWidget(sidebar)
    sessions = [
        _session_ns(100 + i, started_at=datetime(2026, 7, 10 + i), runs=[_run_ns(200 + i, session_id=100 + i)])
        for i in range(n_sessions)
    ]
    burr_set = _burr_set_ns(9, sessions=sessions)
    grinder = _grinder_ns(3, burr_sets=[burr_set])
    sidebar.set_collections([grinder])
    return sidebar


def _session_index(sidebar: Sidebar, row: int):
    return _burr_item(sidebar).child(row).index()


def test_cmd_clicking_two_sessions_emits_compare_requested_in_click_order(qtbot):
    sidebar = _compare_tree(qtbot, 3)
    sidebar.tree.setCurrentIndex(_session_index(sidebar, 1))  # click 101 first
    with qtbot.waitSignal(sidebar.compare_requested) as blocker:
        sidebar.tree.selectionModel().select(_session_index(sidebar, 0), QItemSelectionModel.SelectionFlag.Select)
    assert blocker.args == [[101, 100]]


def test_a_third_session_extends_the_compare(qtbot):
    sidebar = _compare_tree(qtbot, 3)
    sidebar.tree.setCurrentIndex(_session_index(sidebar, 0))
    sidebar.tree.selectionModel().select(_session_index(sidebar, 1), QItemSelectionModel.SelectionFlag.Select)
    with qtbot.waitSignal(sidebar.compare_requested) as blocker:
        sidebar.tree.selectionModel().select(_session_index(sidebar, 2), QItemSelectionModel.SelectionFlag.Select)
    assert blocker.args == [[100, 101, 102]]


def test_a_fifth_session_is_refused_and_reports_the_cap(qtbot):
    sidebar = _compare_tree(qtbot, 5)
    sidebar.tree.setCurrentIndex(_session_index(sidebar, 0))
    model = sidebar.tree.selectionModel()
    for row in range(1, 4):
        model.select(_session_index(sidebar, row), QItemSelectionModel.SelectionFlag.Select)
    with qtbot.waitSignal(sidebar.compare_limit_hit):
        model.select(_session_index(sidebar, 4), QItemSelectionModel.SelectionFlag.Select)
    selected_sessions = [
        index for index in model.selectedIndexes() if index.data(NODE_KIND_ROLE) == NODE_SESSION
    ]
    assert len(selected_sessions) == 4
    assert not model.isSelected(_session_index(sidebar, 4))


def test_non_session_nodes_do_not_join_the_compare(qtbot):
    sidebar = _compare_tree(qtbot, 2)
    run_index = _burr_item(sidebar).child(0).child(0).index()  # run 200 under session 100
    sidebar.tree.setCurrentIndex(_session_index(sidebar, 0))
    sidebar.tree.selectionModel().select(_session_index(sidebar, 1), QItemSelectionModel.SelectionFlag.Select)
    with qtbot.waitSignal(sidebar.compare_requested) as blocker:
        sidebar.tree.selectionModel().select(run_index, QItemSelectionModel.SelectionFlag.Select)
    assert blocker.args == [[100, 101]]


def test_deselecting_down_to_one_session_emits_its_single_node_signal(qtbot):
    sidebar = _compare_tree(qtbot, 2)
    sidebar.tree.setCurrentIndex(_session_index(sidebar, 0))
    sidebar.tree.selectionModel().select(_session_index(sidebar, 1), QItemSelectionModel.SelectionFlag.Select)
    with qtbot.waitSignal(sidebar.session_selected) as blocker:
        sidebar.tree.selectionModel().select(_session_index(sidebar, 0), QItemSelectionModel.SelectionFlag.Deselect)
    assert blocker.args == [101]


def test_a_plain_click_after_a_compare_collapses_to_single_selection(qtbot):
    sidebar = _compare_tree(qtbot, 3)
    sidebar.tree.setCurrentIndex(_session_index(sidebar, 0))
    sidebar.tree.selectionModel().select(_session_index(sidebar, 1), QItemSelectionModel.SelectionFlag.Select)
    with qtbot.waitSignal(sidebar.session_selected) as blocker:
        sidebar.tree.setCurrentIndex(_session_index(sidebar, 2))  # setCurrentIndex is ClearAndSelect
    assert blocker.args == [102]
    selected = sidebar.tree.selectionModel().selectedIndexes()
    assert len(selected) == 1


def test_single_selection_signals_still_flow_for_every_node_kind(qtbot):
    sidebar = _compare_tree(qtbot, 2)
    with qtbot.waitSignal(sidebar.burr_set_selected) as blocker:
        sidebar.tree.setCurrentIndex(_burr_item(sidebar).index())
    assert blocker.args == [9]
    with qtbot.waitSignal(sidebar.grinder_selected) as blocker:
        sidebar.tree.setCurrentIndex(sidebar.model.item(2).index())
    assert blocker.args == [3]
    with qtbot.waitSignal(sidebar.all_samples_requested):
        sidebar.select_all_samples()
```

- [x] **Step 2: Run tests to verify they fail**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest tests/qt/test_sidebar.py -q`
Expected: the new tests FAIL (`Sidebar` has no `compare_requested`); every pre-existing test still PASSES.

- [x] **Step 3: Implement**

In `groundscope/qt/widgets/sidebar.py`:

1. Add `QItemSelectionModel` and `QItemSelection` to the `PySide6.QtCore` import.
2. Module constant after the node-kind constants: `_COMPARE_CAP = 4`.
3. New signals after `context_menu_requested`:

```python
    #: ≥ 2 session nodes selected (Cmd/Ctrl+click): their ids, in click order (spec
    #: 2026-08-10-cross-session-compare-overlay-design.md).
    compare_requested = Signal(list)
    #: A selection tried to push the compare past 4 sessions; the excess was deselected.
    compare_limit_hit = Signal()
```

4. In `__init__`, change the selection mode line and the signal hookup (replacing the `currentChanged` connect):

```python
        self.tree.setSelectionMode(QTreeView.SelectionMode.ExtendedSelection)
        ...
        self.model = QStandardItemModel(self.tree)
        self.tree.setModel(self.model)
        self._compare_order: list[int] = []
        self._trimming_selection = False
        self.tree.selectionModel().selectionChanged.connect(self._selection_changed)
        self._reset_model()
```

5. Replace `_current_changed` with the centralized handler plus the extracted emitter:

```python
    def _selection_changed(self, selected: QItemSelection, _deselected: QItemSelection) -> None:
        """Single emission path for the tree: a compare when ≥ 2 sessions are selected, the
        familiar per-kind single-node signal otherwise.

        ``_current_changed`` used to drive the panes; every route into selection —  clicks,
        keyboard, ``select_node``/``setCurrentIndex`` (``ClearAndSelect``) — also changes the
        selection, so handling only ``selectionChanged`` keeps one emission per user action
        instead of two.
        """
        if self._trimming_selection:
            return
        selection_model = self.tree.selectionModel()
        selected_session_ids = {
            int(index.data(NODE_ID_ROLE))
            for index in selection_model.selectedIndexes()
            if index.data(NODE_KIND_ROLE) == NODE_SESSION and index.data(NODE_ID_ROLE) is not None
        }
        self._compare_order = [sid for sid in self._compare_order if sid in selected_session_ids]

        newcomers = [
            index
            for index in selected.indexes()
            if index.data(NODE_KIND_ROLE) == NODE_SESSION
            and index.data(NODE_ID_ROLE) is not None
            and int(index.data(NODE_ID_ROLE)) not in self._compare_order
        ]
        over_cap = []
        for index in newcomers:
            if len(self._compare_order) < _COMPARE_CAP:
                self._compare_order.append(int(index.data(NODE_ID_ROLE)))
            else:
                over_cap.append(index)
        if over_cap:
            # Deselecting re-enters this handler; the guard keeps the trim from recursing.
            self._trimming_selection = True
            try:
                for index in over_cap:
                    selection_model.select(index, QItemSelectionModel.SelectionFlag.Deselect)
            finally:
                self._trimming_selection = False
            self.compare_limit_hit.emit()

        if len(self._compare_order) >= 2:
            self.compare_requested.emit(list(self._compare_order))
            return

        indexes = selection_model.selectedIndexes()
        target = indexes[0] if len(indexes) == 1 else self.tree.currentIndex()
        self._emit_node(self._node_from_index(target))

    def _emit_node(self, node: SidebarNode | None) -> None:
        if node is None:
            return
        if node.kind == NODE_ALL_SAMPLES:
            self.all_samples_requested.emit()
        elif node.kind == NODE_FAVORITES:
            self.favorites_requested.emit()
        elif node.kind == NODE_GRINDER and node.id is not None:
            self.grinder_selected.emit(node.id)
        elif node.kind == NODE_BURR_SET and node.id is not None:
            self.burr_set_selected.emit(node.id)
        elif node.kind == NODE_SESSION and node.id is not None:
            self.session_selected.emit(node.id)
        elif node.kind == NODE_RUN and node.id is not None:
            self.run_selected.emit(node.id)
```

The tree has a single column, so `selectedIndexes()` is one index per selected row; no per-column dedup is needed.

- [x] **Step 4: Run the sidebar-touching suites to verify they pass**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest tests/qt/test_sidebar.py tests/qt/test_library.py -q`
Expected: PASS — new tests green, existing tree/selection tests unaffected. If a pre-existing test fails, diagnose the root cause first (the likely culprit is emission timing through `_selection_changed`); do not edit the test without the test-change-log protocol.

- [x] **Step 5: Full suite + lint, then commit**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest -q` and `uv run --extra dev ruff check .`

```bash
git add groundscope/qt/widgets/sidebar.py tests/qt/test_sidebar.py
git commit -m "feat: multi-select session compare signals in the library sidebar

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 5: LibraryView wiring + integration

**Files:**
- Modify: `groundscope/qt/library_view.py`
- Modify: `tests/qt/test_library.py` (**append** new tests only; existing tests untouched)

**Interfaces:**
- Consumes: Task 3's `ComparePane`/`CompareEntry`, Task 1's `assign_series_colors`/`median_d50`, Task 4's sidebar signals; existing `repository.get_session` / `session_runs` / `get_burr_set` / `get_grinder`, `loaded_run_from_model`, `_common.format_datetime` / `format_target` / `session_target` / `EMPTY`.
- Produces: `LibraryView.show_compare(session_ids: list)`; compare renders on `self.compare_pane`.

- [x] **Step 1: Write the failing tests**

Append to `tests/qt/test_library.py`:

```python
# ---------------------------------------------------------------------------
# Cross-session compare overlay (spec 2026-08-10)
# ---------------------------------------------------------------------------
def test_show_compare_renders_the_compare_pane(window, seeded):
    library = window.library_view
    library.show_compare([seeded["older_session_id"], seeded["newest_session_id"]])

    assert library.detail_stack.currentWidget() is library.compare_pane
    assert library.compare_pane.heading.text() == "Comparing 2 sessions"
    assert library.compare_pane.table.rowCount() == 2
    # Kenya session row: identity, path, shot count, target text all filled in.
    assert library.compare_pane.table.item(0, 1).text() == "2026-07-10 · Kenya"
    assert library.compare_pane.table.item(0, 2).text() == "Niche Zero › Mazzer 63mm"
    assert _line_count(library.compare_pane.psd_chart) > 0
    assert _line_count(library.compare_pane.trend_chart) > 0


def test_sidebar_compare_signal_routes_to_show_compare(window, seeded):
    library = window.library_view
    library.sidebar.compare_requested.emit([seeded["older_session_id"], seeded["newest_session_id"]])
    assert library.detail_stack.currentWidget() is library.compare_pane


def test_compare_colors_stick_to_their_sessions(window, seeded, session_factory):
    library = window.library_view
    with session_scope(session_factory) as db:
        third = repository.create_session(db, seeded["burr_set_id"], bean="Colombia")
        third_id = third.id

    library.show_compare([seeded["older_session_id"], seeded["newest_session_id"]])
    newest_color = library._compare_colors[seeded["newest_session_id"]]
    library.show_compare([seeded["newest_session_id"], third_id])
    assert library._compare_colors[seeded["newest_session_id"]] == newest_color


def test_compare_with_a_missing_session_drops_it(window, seeded):
    library = window.library_view
    library.show_compare([seeded["older_session_id"], seeded["newest_session_id"], 999_999])
    assert library.detail_stack.currentWidget() is library.compare_pane
    assert library.compare_pane.table.rowCount() == 2


def test_compare_below_two_survivors_shows_the_placeholder(window, seeded):
    library = window.library_view
    library.show_compare([seeded["older_session_id"], 999_999])
    assert library.detail_stack.currentWidget() is library.placeholder_pane


def test_refresh_rerenders_the_compare(window, seeded):
    library = window.library_view
    library.show_compare([seeded["older_session_id"], seeded["newest_session_id"]])
    library.refresh()
    assert library.detail_stack.currentWidget() is library.compare_pane


def test_compare_limit_hit_surfaces_a_status_message(window, qtbot):
    library = window.library_view
    with qtbot.waitSignal(library.status_message) as blocker:
        library.sidebar.compare_limit_hit.emit()
    assert blocker.args == ["Compare holds up to 4 sessions."]
```

- [x] **Step 2: Run tests to verify they fail**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest tests/qt/test_library.py -q`
Expected: new tests FAIL (`LibraryView` has no `show_compare` / `compare_pane`); existing tests PASS.

- [x] **Step 3: Implement**

In `groundscope/qt/library_view.py`:

1. Imports: add `ComparePane` and `CompareEntry` to the `groundscope.qt.library` import; change the `_common` import to `from groundscope.qt.library._common import EMPTY, format_datetime, format_target, session_target`; add `from groundscope.qt.widgets.compare_charts import assign_series_colors, median_d50`.
2. Module constants after `_START_SESSION_HINT`:

```python
_COMPARE = "compare"
_COMPARE_LIMIT_HINT = "Compare holds up to 4 sessions."
```

3. In `__init__`, next to `self._selection`: `self._compare_colors: dict[int, str] = {}`.
4. In `_build`, create `self.compare_pane = ComparePane()` beside the other panes and add it to the `detail_stack` loop.
5. In `_connect`:

```python
        self.sidebar.compare_requested.connect(self.show_compare)
        self.sidebar.compare_limit_hit.connect(self._on_compare_limit_hit)
```

6. New methods beside `show_session`:

```python
    def show_compare(self, session_ids: list) -> None:
        self._selection = (_COMPARE, tuple(int(session_id) for session_id in session_ids))
        self._render_selection()

    def _on_compare_limit_hit(self) -> None:
        self.status_message.emit(_COMPARE_LIMIT_HINT)
```

7. In `_render_selection`, add a branch before the `else`:

```python
        elif kind == _COMPARE and node_id:
            self._render_compare(node_id)
```

(`node_id` is the id tuple here; the existing `kind, node_id = self._selection` unpack is untouched.)

8. New render method beside `_render_burr_set`:

```python
    def _render_compare(self, session_ids: tuple[int, ...]) -> None:
        """Build one ``CompareEntry`` per surviving session, entirely inside the DB scope.

        A missing session (deleted mid-compare) is silently dropped; fewer than two survivors
        means there is nothing to compare and the placeholder takes over. Colors are assigned
        AFTER survivors are known so a deleted session frees its ``theme.SERIES`` slot.
        """
        raw: list[tuple[Any, list[Any]]] = []
        with session_scope(self.controller.session_factory) as db:
            for session_id in session_ids:
                session = repository.get_session(db, session_id)
                if session is None:
                    continue
                runs = [
                    loaded_run_from_model(row)
                    for row in repository.session_runs(db, session_id, include_excluded=True)
                ]
                burr_set = repository.get_burr_set(db, session.burr_set_id)
                grinder = repository.get_grinder(db, burr_set.grinder_id) if burr_set is not None else None
                label = format_datetime(getattr(session, "started_at", None), fmt="%Y-%m-%d")
                bean = str(getattr(session, "bean", None) or "").strip()
                if bean:
                    label = f"{label} · {bean}"
                info = SimpleNamespace(
                    id=int(session.id),
                    label=label,
                    grinder_name=str(getattr(grinder, "name", None) or EMPTY),
                    burr_set_name=str(getattr(burr_set, "name", None) or EMPTY),
                    target_text=format_target(session_target(session)),
                )
                raw.append((info, runs))
        if len(raw) < 2:
            self._show_placeholder()
            return

        self._compare_colors = assign_series_colors([info.id for info, _runs in raw], self._compare_colors)
        entries = [
            CompareEntry(
                session_id=info.id,
                label=info.label,
                color=self._compare_colors[info.id],
                runs=runs,
                grinder_name=info.grinder_name,
                burr_set_name=info.burr_set_name,
                median_d50_um=median_d50(runs),
                target_text=info.target_text,
            )
            for info, runs in raw
        ]
        self.compare_pane.set_sessions(entries)
        self.detail_stack.setCurrentWidget(self.compare_pane)
```

Add `from types import SimpleNamespace` to the module imports. Everything read off the ORM rows happens inside the scope; the namespaces + snapshotted runs are what leaves it — same discipline as `_render_burr_set`.

9. Update the module docstring's pane list sentence to mention the compare pane (one clause; the docstring's claims must stay true).

- [x] **Step 4: Run tests to verify they pass**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest tests/qt/test_library.py tests/qt/test_sidebar.py -q`
Expected: PASS.

- [x] **Step 5: Full suite + lint, then commit**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest -q` and `uv run --extra dev ruff check .`

```bash
git add groundscope/qt/library_view.py tests/qt/test_library.py
git commit -m "feat: wire cross-session compare overlay into library view

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 6: Final verification + bookkeeping

**Files:**
- Modify: `BACKLOG.md` (mark item 2 shipped)
- Modify: `.claude/work-log.md` (append entry)
- Modify: `docs/superpowers/plans/2026-08-10-cross-session-compare-overlay.md` (check off all boxes)

- [x] **Step 1: Full verification**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest -q`
Expected: 374 baseline + every test added in Tasks 1–5, all passing; record the actual total.
Run: `uv run --extra dev ruff check .`
Expected: clean.

- [x] **Step 2: Mark BACKLOG.md item 2 shipped**

Change the item-2 heading to `### 2. Cross-session compare overlay — SHIPPED 2026-08-10` and insert above the original text:

```markdown
Done: spec `docs/superpowers/specs/2026-08-10-cross-session-compare-overlay-design.md`, plan
`docs/superpowers/plans/2026-08-10-cross-session-compare-overlay.md`. Compare charts + pane in
`groundscope/qt/widgets/compare_charts.py` / `groundscope/qt/library/compare_pane.py`; sidebar
multi-select (2-4 sessions) in `sidebar.py`. Original item text kept below for context.
```

- [x] **Step 3: Append the work-log entry**

Append to `.claude/work-log.md` (fill in the actual time and test count):

```markdown

[2026-08-10 HH:MM] - Cross-session compare overlay: implemented and shipped

### Context
Executed docs/superpowers/plans/2026-08-10-cross-session-compare-overlay.md (all 6 tasks),
per the 2026-08-10 design spec.

### Actions Taken
- Task 1: theme.SERIES + pure helpers (compare_trend_points, psd_curve, median_d50,
  assign_series_colors) in groundscope/qt/widgets/compare_charts.py + unit tests.
- Task 2: ComparePsdChart / CompareTrendChart widgets + offscreen tests.
- Task 3: ComparePane + CompareEntry in groundscope/qt/library/compare_pane.py + tests.
- Task 4: sidebar ExtendedSelection, compare_requested/compare_limit_hit, 4-session cap;
  emission centralized on selectionChanged (tests appended to test_sidebar.py).
- Task 5: LibraryView show_compare/_render_compare wiring + integration tests.
- Task 6: full verification; BACKLOG.md item 2 marked shipped.

### Decisions
- (note anything that diverged from the plan, or "none")

### Issues / Blockers
- (or "None.")

### Status
- ✅ Completed

### Next Steps
- Next backlog item: macOS packaging (BACKLOG.md item 3) or Continuity Camera (item 4).

### Plan Tracking
- docs/superpowers/plans/2026-08-10-cross-session-compare-overlay.md — Tasks 1-6 checked off.
```

- [x] **Step 4: Commit**

```bash
git add BACKLOG.md .claude/work-log.md docs/superpowers/plans/2026-08-10-cross-session-compare-overlay.md
git commit -m "docs: mark cross-session compare overlay shipped

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```
