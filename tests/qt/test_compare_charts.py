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
    ComparePsdChart,
    CompareTrendChart,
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


# --- widgets ---------------------------------------------------------------------------------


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
