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

from groundscope.qt.widgets.drift_chart import DriftChart, drift_series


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
