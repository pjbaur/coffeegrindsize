# Burr-Wear Drift Chart Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the burr-set pane's drift-chart stub with a real chart: D50 at comparable grind settings across the burr set's sessions.

**Architecture:** A new `DriftChart` widget (matplotlib-in-Qt, mirroring `TrendChart`) with pure module-level aggregation (`drift_series`). `BurrSetDetailPane` swaps its `_DRIFT_NOTICE` label for the widget; `library_view._render_burr_set` passes per-session run lists instead of bare counts.

**Tech Stack:** Python 3.10+, PySide6, matplotlib (`FigureCanvasQTAgg`), pytest + pytest-qt (offscreen), SQLAlchemy 2.0 (read path only).

Spec: `docs/superpowers/specs/2026-08-10-burr-wear-drift-chart-design.md` — read it first; it defines all semantics (grouping, median, session-order x-axis, ≥2-session filter, exclusions).

## Global Constraints

- Run tests with: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest -q` — baseline before this work is **360 passed**; it must never drop.
- Lint: `uv run --extra dev ruff check .` must stay clean; run `uv run --extra dev ruff format <touched files>` before each commit.
- Qt widgets are duck-typed: `drift_chart.py` must NOT import `SavedRun`, `LoadedRun`, or anything from `groundscope.data.models` (same rule as `trend_chart.py`).
- `groundscope/analysis` and `groundscope/core` are regression-locked — do not touch them. Verify with `git diff -- groundscope/analysis groundscope/core` (must be empty) before every commit.
- Any edit to an existing test MUST be logged in `.claude/test-change-log.md` (format in project `CLAUDE.md`).
- Append a work-log entry to `.claude/work-log.md` when a task completes or a blocker appears (format in project `CLAUDE.md`).
- Every commit message ends with: `Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>`.

---

### Task 1: `drift_series` aggregation (pure functions)

**Files:**
- Create: `groundscope/qt/widgets/drift_chart.py` (helpers only; widget class arrives in Task 2)
- Create: `tests/qt/test_drift_chart.py`

**Interfaces:**
- Consumes: nothing from other tasks.
- Produces: `drift_series(sessions: Any, runs_by_session: dict[int, Any] | None) -> list[tuple[str, list[tuple[int, float]]]]` — list of `(label, points)` where `points` are `(session_x, median_d50)` sorted by x. Sessions are duck-typed (`id`, `started_at`); runs are duck-typed (`grind_setting`, `d50_um`, `excluded`). Task 2's widget and Task 3's tests call exactly this.

- [ ] **Step 1: Write the failing tests**

Create `tests/qt/test_drift_chart.py`:

```python
"""Drift-chart tests: pure aggregation (drift_series) and the DriftChart widget.

Presentation-layer only — lightweight ``SimpleNamespace`` stubs stand in for ORM rows, the
same way ``test_cockpit_widgets.py`` does.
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

from groundscope.qt.widgets.drift_chart import drift_series


def _session(session_id, started_at):
    return SimpleNamespace(id=session_id, started_at=started_at)


def _run(**kwargs):
    defaults = dict(grind_setting="6.0", d50_um=400.0, excluded=False)
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


# --- drift_series ----------------------------------------------------------------------------


def test_groups_by_setting_and_orders_sessions_by_started_at():
    # Input is newest-first, as repository.list_sessions returns; x must still be oldest → newest.
    sessions = [_session(2, datetime(2026, 7, 20)), _session(1, datetime(2026, 7, 10))]
    runs = {1: [_run(d50_um=520.0)], 2: [_run(d50_um=410.0)]}
    assert drift_series(sessions, runs) == [("6.0", [(1, 520.0), (2, 410.0)])]


def test_normalization_strips_and_casefolds_but_label_keeps_first_seen_case():
    sessions = [_session(1, datetime(2026, 7, 10)), _session(2, datetime(2026, 7, 20))]
    runs = {
        1: [_run(grind_setting=" Fine ", d50_um=300.0)],
        2: [_run(grind_setting="fine", d50_um=340.0)],
    }
    assert drift_series(sessions, runs) == [("Fine", [(1, 300.0), (2, 340.0)])]


def test_single_session_settings_are_dropped():
    sessions = [_session(1, datetime(2026, 7, 10)), _session(2, datetime(2026, 7, 20))]
    runs = {1: [_run(grind_setting="6.0")], 2: [_run(grind_setting="8.0")]}
    assert drift_series(sessions, runs) == []


def test_excluded_nan_and_settingless_runs_are_dropped():
    sessions = [_session(1, datetime(2026, 7, 10)), _session(2, datetime(2026, 7, 20))]
    runs = {
        1: [
            _run(d50_um=500.0),
            _run(excluded=True, d50_um=100.0),
            _run(d50_um=math.nan),
            _run(d50_um=None),
            _run(grind_setting=None, d50_um=100.0),
            _run(grind_setting="   ", d50_um=100.0),
        ],
        2: [_run(d50_um=520.0)],
    }
    assert drift_series(sessions, runs) == [("6.0", [(1, 500.0), (2, 520.0)])]


def test_median_of_a_sessions_runs_at_one_setting():
    sessions = [_session(1, datetime(2026, 7, 10)), _session(2, datetime(2026, 7, 20))]
    runs = {
        1: [_run(d50_um=400.0), _run(d50_um=410.0), _run(d50_um=700.0)],
        2: [_run(d50_um=430.0)],
    }
    assert drift_series(sessions, runs) == [("6.0", [(1, 410.0), (2, 430.0)])]


def test_sessions_with_no_point_leave_a_gap_in_x():
    sessions = [
        _session(1, datetime(2026, 7, 10)),
        _session(2, datetime(2026, 7, 15)),
        _session(3, datetime(2026, 7, 20)),
    ]
    runs = {1: [_run(d50_um=400.0)], 2: [], 3: [_run(d50_um=440.0)]}
    assert drift_series(sessions, runs) == [("6.0", [(1, 400.0), (3, 440.0)])]


def test_started_at_ties_break_by_id():
    same = datetime(2026, 7, 10)
    sessions = [_session(9, same), _session(4, same)]
    runs = {4: [_run(d50_um=400.0)], 9: [_run(d50_um=420.0)]}
    assert drift_series(sessions, runs) == [("6.0", [(1, 400.0), (2, 420.0)])]


def test_series_appear_in_first_seen_order():
    sessions = [_session(1, datetime(2026, 7, 10)), _session(2, datetime(2026, 7, 20))]
    runs = {
        1: [_run(grind_setting="8.0", d50_um=600.0), _run(grind_setting="6.0", d50_um=400.0)],
        2: [_run(grind_setting="6.0", d50_um=420.0), _run(grind_setting="8.0", d50_um=630.0)],
    }
    assert [label for label, _pts in drift_series(sessions, runs)] == ["8.0", "6.0"]


def test_missing_sessions_and_runs_are_fine():
    assert drift_series(None, None) == []
    assert drift_series([_session(1, datetime(2026, 7, 10))], {}) == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest tests/qt/test_drift_chart.py -q`
Expected: collection error — `ModuleNotFoundError: No module named 'groundscope.qt.widgets.drift_chart'`

- [ ] **Step 3: Write the implementation**

Create `groundscope/qt/widgets/drift_chart.py`:

```python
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


def drift_series(
    sessions: Any, runs_by_session: dict[int, Any] | None
) -> list[tuple[str, list[tuple[int, float]]]]:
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


__all__ = ["drift_series"]
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest tests/qt/test_drift_chart.py -q`
Expected: **9 passed**

- [ ] **Step 5: Lint, format, commit**

```bash
uv run --extra dev ruff format groundscope/qt/widgets/drift_chart.py tests/qt/test_drift_chart.py
uv run --extra dev ruff check .
git diff -- groundscope/analysis groundscope/core   # must print nothing
git add groundscope/qt/widgets/drift_chart.py tests/qt/test_drift_chart.py
git commit -m "feat: add drift-series aggregation for burr-wear chart

Pure helpers per the 2026-08-10 drift-chart spec: exact-string setting
grouping (strip+casefold), per-session median D50, session-order x with
id tie-break, 2+-session filter, excluded/NaN/settingless runs dropped.

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 2: `DriftChart` widget

**Files:**
- Modify: `groundscope/qt/widgets/drift_chart.py` (add widget class to Task 1's module)
- Modify: `tests/qt/test_drift_chart.py` (append widget tests)

**Interfaces:**
- Consumes: `drift_series` from Task 1 (signature above).
- Produces: `class DriftChart(QFrame)` with `set_sessions(sessions: Any, runs_by_session: dict[int, Any] | None) -> None` and attribute `_figure` (matplotlib `Figure`, inspected by tests). Task 3's pane instantiates `DriftChart()` and calls `set_sessions`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/qt/test_drift_chart.py` (and add `DriftChart` to the existing import line so it reads `from groundscope.qt.widgets.drift_chart import DriftChart, drift_series`):

```python
# --- DriftChart widget -----------------------------------------------------------------------


def _axis_text(chart):
    return chart._figure.axes[0].texts[0].get_text()


def test_widget_empty_when_no_sessions(qtbot):
    chart = DriftChart()
    qtbot.addWidget(chart)
    chart.set_sessions([], {})
    assert _axis_text(chart) == "No sessions yet."
    assert sum(len(ax.lines) for ax in chart._figure.axes) == 0


def test_widget_empty_when_no_setting_repeats(qtbot):
    chart = DriftChart()
    qtbot.addWidget(chart)
    sessions = [_session(1, datetime(2026, 7, 10)), _session(2, datetime(2026, 7, 20))]
    runs = {1: [_run(grind_setting="6.0")], 2: [_run(grind_setting="8.0")]}
    chart.set_sessions(sessions, runs)
    assert "2+ sessions" in _axis_text(chart)
    assert sum(len(ax.lines) for ax in chart._figure.axes) == 0


def test_widget_draws_one_line_per_comparable_setting(qtbot):
    chart = DriftChart()
    qtbot.addWidget(chart)
    sessions = [_session(1, datetime(2026, 7, 10)), _session(2, datetime(2026, 7, 20))]
    runs = {
        1: [_run(grind_setting="6.0", d50_um=520.0), _run(grind_setting="8.0", d50_um=700.0)],
        2: [_run(grind_setting="6.0", d50_um=410.0), _run(grind_setting="8.0", d50_um=650.0)],
    }
    chart.set_sessions(sessions, runs)
    ax = chart._figure.axes[0]
    assert len(ax.lines) == 2
    assert list(ax.lines[0].get_xdata()) == [1, 2]
    assert list(ax.lines[0].get_ydata()) == [520.0, 410.0]
    assert [t.get_text() for t in ax.get_legend().get_texts()] == ["6.0", "8.0"]
    assert ax.get_xlabel() == "Session (order)"
    assert ax.get_ylabel() == "D50 (µm)"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest tests/qt/test_drift_chart.py -q`
Expected: collection error — `ImportError: cannot import name 'DriftChart'`

- [ ] **Step 3: Write the widget**

In `groundscope/qt/widgets/drift_chart.py`, extend the imports (below the existing `from typing import Any`):

```python
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator
from PySide6.QtWidgets import QFrame, QVBoxLayout

from groundscope.qt import theme
```

Add above `_finite` (module-level constants):

```python
_EMPTY_NO_SESSIONS = "No sessions yet."
_EMPTY_NO_REPEATS = "No setting used in 2+ sessions yet — drift needs repeat settings."
```

Add the class after `drift_series` and update `__all__`:

```python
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
```

(Remove the earlier `__all__ = ["drift_series"]` line from Task 1 — `__all__` is defined once, at the end.)

- [ ] **Step 4: Run tests to verify they pass**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest tests/qt/test_drift_chart.py -q`
Expected: **12 passed**

- [ ] **Step 5: Lint, format, commit**

```bash
uv run --extra dev ruff format groundscope/qt/widgets/drift_chart.py tests/qt/test_drift_chart.py
uv run --extra dev ruff check .
git diff -- groundscope/analysis groundscope/core   # must print nothing
git add groundscope/qt/widgets/drift_chart.py tests/qt/test_drift_chart.py
git commit -m "feat: add DriftChart widget for burr-wear drift

Matplotlib-in-Qt card following the TrendChart pattern; two empty states
(no sessions / no repeated settings) and one legend-labelled line per
comparable setting group.

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 3: Wire the chart into the burr-set pane

**Files:**
- Modify: `groundscope/qt/library/burr_set_pane.py`
- Modify: `groundscope/qt/library_view.py:256-271` (`_render_burr_set`)
- Modify: `tests/qt/test_library.py:219-231` (existing burr-set pane test — log the edit)
- Modify: `.claude/test-change-log.md` (append entry)

**Interfaces:**
- Consumes: `DriftChart` / `set_sessions(sessions, runs_by_session)` from Task 2.
- Produces: `BurrSetDetailPane.set_burr_set(burr_set: Any, sessions: Any, runs_by_session: dict[int, Any] | None = None) -> None` (replaces the `run_counts` parameter) and pane attribute `drift_chart: DriftChart`. `_DRIFT_NOTICE` and `drift_notice` are gone.

- [ ] **Step 1: Update the existing library test to the new behavior (failing first)**

In `tests/qt/test_library.py`, replace the whole test `test_selecting_a_burr_set_shows_its_sessions_and_no_faked_drift_chart` (lines 219-231) with:

```python
def test_selecting_a_burr_set_shows_its_sessions_and_drift_chart(window, seeded):
    library = window.library_view
    library.sidebar.burr_set_selected.emit(seeded["burr_set_id"])

    assert library.detail_stack.currentWidget() is library.burr_set_pane
    assert library.burr_set_pane.session_table.rowCount() == 2
    # Newest first, matching repository.list_sessions.
    assert library.burr_set_pane.session_table.item(0, 1).text() == "Ethiopia"
    assert library.burr_set_pane.session_table.item(1, 1).text() == "Kenya"
    assert library.burr_set_pane.session_table.item(0, 3).text() == "3"  # incl. the excluded run
    # Drift chart (2026-08-10 spec): "6.0" appears in both sessions → one line, oldest → newest.
    # "8.0" is single-session, "9.0" is excluded, and the legacy run has no session — all dropped.
    ax = library.burr_set_pane.drift_chart._figure.axes[0]
    assert len(ax.lines) == 1
    assert list(ax.lines[0].get_xdata()) == [1, 2]
    assert list(ax.lines[0].get_ydata()) == [520.0, 410.0]
    assert [t.get_text() for t in ax.get_legend().get_texts()] == ["6.0"]
```

- [ ] **Step 2: Log the test change**

Append to `.claude/test-change-log.md`:

```markdown
[2026-08-10 00:00] - Test Change: test_selecting_a_burr_set_shows_its_sessions_and_no_faked_drift_chart

### Original Behavior
- Asserted the burr-set pane shows the `_DRIFT_NOTICE` placeholder ("not available yet"),
  because the V1 spec withdrew the drift chart.
- Fails now because the drift chart is being implemented (spec
  `docs/superpowers/specs/2026-08-10-burr-wear-drift-chart-design.md`).

### Change Made
- Renamed to `test_selecting_a_burr_set_shows_its_sessions_and_drift_chart`; the
  drift-notice assertion became assertions on the rendered chart (one "6.0" line across
  both seeded sessions, 520 → 410; single-session / excluded / legacy runs dropped).
- File: `tests/qt/test_library.py`

### Justification
- Requirement changed: the withdrawal the old test pinned down is exactly what this
  feature removes. Session-table assertions are preserved unchanged.

### Risk Assessment
- Not masking a bug — behavior replacement, and the new assertions are strictly stronger
  (they pin data, order, and filtering, not just a label string).

### Linked Code Changes
- `groundscope/qt/library/burr_set_pane.py`, `groundscope/qt/library_view.py`,
  `groundscope/qt/widgets/drift_chart.py`.

### Decision
- ✅ Valid test correction

### Follow-up Required
- None.
```

- [ ] **Step 3: Run the test to verify it fails**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest "tests/qt/test_library.py::test_selecting_a_burr_set_shows_its_sessions_and_drift_chart" -q`
Expected: FAIL — `AttributeError: 'BurrSetDetailPane' object has no attribute 'drift_chart'`

- [ ] **Step 4: Rewrite the pane**

In `groundscope/qt/library/burr_set_pane.py`:

Replace the module docstring (lines 1-8) with:

```python
"""Library burr-set detail: sessions list plus the burr-wear drift chart (spec §3).

The drift chart fills the slot spec §3 sketched and "Out of Scope (V1)" withdrew: D50 at
comparable grind settings across this burr set's sessions, so rising D50 at a repeated
setting reads as burr wear. Semantics live in
``docs/superpowers/specs/2026-08-10-burr-wear-drift-chart-design.md`` and
``groundscope/qt/widgets/drift_chart.py``.
"""
```

Add the import (after the `_common` import):

```python
from groundscope.qt.widgets.drift_chart import DriftChart
```

Delete the `_DRIFT_NOTICE` constant (line 29). In `__init__`, replace the `drift_notice` block (lines 62-65) with:

```python
        self.drift_chart = DriftChart()
        layout.addWidget(self.drift_chart, 1)
```

Replace `set_burr_set` entirely with:

```python
    def set_burr_set(self, burr_set: Any, sessions: Any, runs_by_session: dict[int, Any] | None = None) -> None:
        """Render ``burr_set`` and its ``sessions`` (expected newest-first, as the repository lists them).

        ``runs_by_session`` maps session id → that session's runs, excluded runs included —
        the Runs column counts them, and the drift chart filters them itself. It is passed in
        rather than read off ``session.runs`` so the caller can fill it with one query per
        session on an open DB session instead of this pane lazy-loading relationships from
        detached ORM objects.
        """
        runs_map = runs_by_session or {}
        rows = list(sessions or [])
        self._session_ids = [int(getattr(item, "id")) for item in rows]

        if burr_set is None:
            self.title_label.setText(EMPTY)
            self.subtitle_label.setText("")
            self.session_table.setRowCount(0)
            self.drift_chart.set_sessions([], {})
            return

        self.title_label.setText(str(getattr(burr_set, "name", None) or "Unnamed burr set"))
        self.subtitle_label.setText(_subtitle(burr_set, len(rows)))

        self.session_table.setRowCount(len(rows))
        for row, session in enumerate(rows):
            values = (
                format_datetime(getattr(session, "started_at", None), fmt="%Y-%m-%d %H:%M"),
                str(getattr(session, "bean", None) or "").strip() or EMPTY,
                format_target(session_target(session)),
                str(len(runs_map.get(int(getattr(session, "id")), []))),
            )
            for column, text in enumerate(values):
                self.session_table.setItem(row, column, QTableWidgetItem(text))

        self.drift_chart.set_sessions(rows, runs_map)
```

- [ ] **Step 5: Feed runs through `library_view`**

In `groundscope/qt/library_view.py`, replace `_render_burr_set` (lines 256-271) with:

```python
    def _render_burr_set(self, burr_set_id: int) -> None:
        with session_scope(self.controller.session_factory) as db:
            burr_set = repository.get_burr_set(db, burr_set_id)
            if burr_set is None:
                self._show_placeholder()
                return
            sessions = repository.list_sessions(db, burr_set_id)
            # One query per session: a burr set holds a handful of sessions, and reading
            # ``session.runs`` instead would lazy-load a relationship off a row that is about
            # to be detached. Rows are snapshotted via ``loaded_run_from_model`` inside the
            # scope so the pane's table (run counts) and drift chart read plain objects.
            runs_by_session = {
                int(session.id): [
                    loaded_run_from_model(row)
                    for row in repository.session_runs(db, session.id, include_excluded=True)
                ]
                for session in sessions
            }
        self.burr_set_pane.set_burr_set(burr_set, sessions, runs_by_session)
        self.detail_stack.setCurrentWidget(self.burr_set_pane)
```

(`loaded_run_from_model` is already imported at the top of `library_view.py` — `_render_session` uses it.)

- [ ] **Step 6: Run the full suite**

Run: `QT_QPA_PLATFORM=offscreen uv run --extra dev pytest -q`
Expected: **372 passed** (360 baseline + 12 from Tasks 1-2), 0 failures. The edited library test passes; nothing else regresses.

- [ ] **Step 7: Lint, format, commit**

```bash
uv run --extra dev ruff format groundscope/qt/library/burr_set_pane.py groundscope/qt/library_view.py tests/qt/test_library.py
uv run --extra dev ruff check .
git diff -- groundscope/analysis groundscope/core   # must print nothing
git add groundscope/qt/library/burr_set_pane.py groundscope/qt/library_view.py tests/qt/test_library.py .claude/test-change-log.md
git commit -m "feat: wire burr-wear drift chart into the burr-set pane

BurrSetDetailPane swaps the V1 drift-notice stub for DriftChart;
set_burr_set now takes runs_by_session (counts derive from it) and
library_view snapshots each session's runs inside the DB scope.

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 4: Final verification and bookkeeping

**Files:**
- Modify: `BACKLOG.md` (item 1 → shipped)
- Modify: `.claude/work-log.md` (append entry)

**Interfaces:**
- Consumes: Tasks 1-3 committed.
- Produces: nothing for later tasks (this is the last one).

- [ ] **Step 1: Full verification pass**

```bash
QT_QPA_PLATFORM=offscreen uv run --extra dev pytest -q     # expect 372 passed
uv run --extra dev ruff check .                            # clean
git diff -- groundscope/analysis groundscope/core          # empty
uv run python -c "from groundscope.qt.app import main"     # imports
```

If the intermittent `FigureCanvasQTAgg already deleted` teardown message appears, note it in the work-log (known issue, `BACKLOG.md` "Minor / hygiene") — it is not a failure.

- [ ] **Step 2: Mark the backlog item shipped**

In `BACKLOG.md`, replace the item-1 heading line:

```markdown
### 1. Burr-wear drift chart (recommended next — highest user value)
```

with:

```markdown
### 1. Burr-wear drift chart — SHIPPED 2026-08-10
```

and insert directly under that heading (before the existing body):

```markdown
Done: spec `docs/superpowers/specs/2026-08-10-burr-wear-drift-chart-design.md`, plan
`docs/superpowers/plans/2026-08-10-burr-wear-drift-chart.md`. `DriftChart` widget +
`drift_series` aggregation in `groundscope/qt/widgets/drift_chart.py`; stub label replaced
in `burr_set_pane.py`. Original item text kept below for context.
```

- [ ] **Step 3: Append the work-log entry**

Append to `.claude/work-log.md`, filling in the real current time and actual suite result:

```markdown

---

[2026-08-10 HH:MM] - Burr-wear drift chart: implemented and shipped

### Context
Executed docs/superpowers/plans/2026-08-10-burr-wear-drift-chart.md (all 4 tasks), per the
2026-08-10 design spec.

### Actions Taken
- Task 1: `drift_series` aggregation + 9 unit tests (`groundscope/qt/widgets/drift_chart.py`,
  `tests/qt/test_drift_chart.py`).
- Task 2: `DriftChart` widget + 3 offscreen widget tests (same files).
- Task 3: pane wiring — `burr_set_pane.py` stub label → chart, `set_burr_set` takes
  `runs_by_session`; `library_view._render_burr_set` snapshots runs via
  `loaded_run_from_model`; `tests/qt/test_library.py` burr-set test updated (logged in
  `.claude/test-change-log.md`).
- Task 4: full verification; `BACKLOG.md` item 1 marked shipped.

### Decisions
- (Any deviations from the plan go here; "none" if executed as written.)

### Issues / Blockers
- (Note if the intermittent `FigureCanvasQTAgg already deleted` teardown message appeared.)

### Status
- ✅ Completed

### Next Steps
- Next backlog item: cross-session compare overlay (BACKLOG.md item 2).

### Plan Tracking
- docs/superpowers/plans/2026-08-10-burr-wear-drift-chart.md — Tasks 1-4 all checked off.
```

- [ ] **Step 4: Commit**

```bash
git add BACKLOG.md .claude/work-log.md
git commit -m "docs: mark burr-wear drift chart shipped in backlog

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```
