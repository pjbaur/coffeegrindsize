"""Phase 6a cockpit presentation-widget tests: header, PSD overlay, trend chart, new-session dialog.

Presentation widgets only — lightweight ``SimpleNamespace`` run stubs stand in for
``SavedRun``/``LoadedRun``/``data.models.Run``; the analysis pipeline is never run here.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from groundscope.qt import theme
from groundscope.qt.dialogs.new_session import NewSessionDialog
from groundscope.qt.widgets.session_header import SessionHeader
from groundscope.qt.widgets.session_psd_chart import SessionPsdChart
from groundscope.qt.widgets.trend_chart import TrendChart


def _run(**kwargs):
    defaults = dict(
        id=1,
        d50_um=400.0,
        span=1.5,
        grind_setting="6.0",
        psd_json={"edges_um": [100.0, 200.0, 300.0], "mass_frac": [0.4, 0.6]},
        excluded=False,
        captured_at=datetime(2026, 7, 20, 12, 0, 0),
    )
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


# --- NewSessionDialog --------------------------------------------------------------------


def _grinder_with_burr_set(grinder_id=3, burr_set_id=7):
    burr_set = SimpleNamespace(id=burr_set_id, name="SSP MP")
    return SimpleNamespace(id=grinder_id, name="Niche Zero", burr_sets=[burr_set])


def test_new_session_dialog_ok_disabled_until_burr_set_chosen(qtbot):
    grinder = _grinder_with_burr_set()
    dialog = NewSessionDialog([grinder])
    qtbot.addWidget(dialog)

    ok_button = dialog.buttons.button(dialog.buttons.StandardButton.Ok)
    assert not ok_button.isEnabled()

    index = dialog.grinder_combo.findData(grinder.id)
    dialog.grinder_combo.setCurrentIndex(index)
    burr_index = dialog.burr_set_combo.findData(7)
    assert burr_index >= 0
    dialog.burr_set_combo.setCurrentIndex(burr_index)

    assert ok_button.isEnabled()


def test_new_session_dialog_values_round_trip(qtbot):
    grinder = _grinder_with_burr_set()
    dialog = NewSessionDialog([grinder], selected_burr_set_id=7)
    qtbot.addWidget(dialog)

    dialog.bean_edit.setText("  Ethiopia Yirgacheffe  ")
    dialog.target_d50_spin.setValue(400.0)
    dialog.target_tolerance_spin.setValue(50.0)
    dialog.watch_folder_edit.setText("/tmp/watch")

    values = dialog.values()
    assert values.burr_set_id == 7
    assert values.bean == "Ethiopia Yirgacheffe"
    assert values.target_d50_um == 400.0
    assert values.target_tolerance_um == 50.0
    assert values.watch_folder == "/tmp/watch"


def test_new_session_dialog_unset_targets_yield_none(qtbot):
    grinder = _grinder_with_burr_set()
    dialog = NewSessionDialog([grinder], selected_burr_set_id=7)
    qtbot.addWidget(dialog)

    # Special-value "Not set" state is the spin boxes' default (0.0) — leave them untouched.
    values = dialog.values()
    assert values.target_d50_um is None
    assert values.target_tolerance_um is None
    assert values.bean is None
    assert values.watch_folder is None


# --- SessionHeader -------------------------------------------------------------------------


def test_session_header_calibration_chip_reflects_pixel_scale(qtbot):
    header = SessionHeader()
    qtbot.addWidget(header)

    session = SimpleNamespace(
        bean="Ethiopia",
        target_d50_um=None,
        target_tolerance_um=None,
        pixel_scale=21.4,
        watch_folder=None,
    )
    header.update_from_session(session, grinder_name="Niche Zero", burr_set_name="SSP MP")
    assert "21.4" in header.calibration_chip.text()
    assert header.calibration_chip.property("calibrated") is True

    session = SimpleNamespace(
        bean="Ethiopia", target_d50_um=None, target_tolerance_um=None, pixel_scale=None, watch_folder=None
    )
    header.update_from_session(session)
    assert header.calibration_chip.text() == "Not calibrated"
    assert header.calibration_chip.property("calibrated") is False


def test_session_header_no_target_label(qtbot):
    header = SessionHeader()
    qtbot.addWidget(header)

    session = SimpleNamespace(
        bean=None, target_d50_um=None, target_tolerance_um=None, pixel_scale=None, watch_folder=None
    )
    header.update_from_session(session)
    assert header.target_label.text() == "No target"

    session = SimpleNamespace(
        bean=None, target_d50_um=400.0, target_tolerance_um=50.0, pixel_scale=None, watch_folder=None
    )
    header.update_from_session(session)
    assert header.target_label.text() == "400 ± 50 µm"


def test_session_header_signals_fire(qtbot):
    header = SessionHeader()
    qtbot.addWidget(header)

    with qtbot.waitSignal(header.recalibrate_requested, timeout=1000):
        header.calibration_chip.click()

    with qtbot.waitSignal(header.end_session_requested, timeout=1000):
        header.end_session_button.click()

    with qtbot.waitSignal(header.watch_toggled, timeout=1000, check_params_cb=lambda checked: checked is True):
        header.watch_toggle.click()


def test_session_header_set_watch_state_does_not_emit(qtbot):
    header = SessionHeader()
    qtbot.addWidget(header)

    with qtbot.assertNotEmitted(header.watch_toggled):
        header.set_watch_state("/Users/paul/AirDrop")
    assert header.watch_toggle.isChecked()
    assert "AirDrop" in header.watch_toggle.text()

    with qtbot.assertNotEmitted(header.watch_toggled):
        header.set_watch_state(None)
    assert not header.watch_toggle.isChecked()


# --- SessionPsdChart -----------------------------------------------------------------------


def test_session_psd_chart_renders_a_curve_per_run(qtbot):
    chart = SessionPsdChart()
    qtbot.addWidget(chart)

    runs = [_run(id=1), _run(id=2), _run(id=3)]
    chart.set_runs(runs)

    ax = chart.canvas.figure.axes[0]
    assert len(ax.lines) == 3


def test_session_psd_chart_omits_excluded_and_psd_less_runs(qtbot):
    chart = SessionPsdChart()
    qtbot.addWidget(chart)

    runs = [
        _run(id=1),
        _run(id=2, excluded=True),
        _run(id=3, psd_json=None),
    ]
    chart.set_runs(runs)

    ax = chart.canvas.figure.axes[0]
    assert len(ax.lines) == 1


def test_session_psd_chart_no_target_draws_no_band(qtbot):
    chart = SessionPsdChart()
    qtbot.addWidget(chart)

    chart.set_runs([_run(id=1)], target=None)
    ax = chart.canvas.figure.axes[0]
    assert len(ax.patches) == 0


def test_session_psd_chart_target_with_tolerance_draws_band(qtbot):
    chart = SessionPsdChart()
    qtbot.addWidget(chart)

    chart.set_runs([_run(id=1)], target=(400.0, 50.0))
    ax = chart.canvas.figure.axes[0]
    assert len(ax.patches) == 1


def test_session_psd_chart_target_without_tolerance_draws_single_line(qtbot):
    chart = SessionPsdChart()
    qtbot.addWidget(chart)
    runs = [_run(id=1)]

    chart.set_runs(runs, target=None)
    lines_without_target = len(chart.canvas.figure.axes[0].lines)

    chart.set_runs(runs, target=(400.0, None))
    ax = chart.canvas.figure.axes[0]
    assert len(ax.patches) == 0  # a line, not a shaded axvspan band
    assert len(ax.lines) == lines_without_target + 1
    target_line = next(line for line in ax.lines if line.get_linestyle() == "--")
    assert target_line.get_color() == theme.WARNING


def test_session_psd_chart_empty_input_shows_empty_state(qtbot):
    chart = SessionPsdChart()
    qtbot.addWidget(chart)

    chart.set_runs([])
    ax = chart.canvas.figure.axes[0]
    assert len(ax.texts) == 1
    assert not ax.axison


def test_session_psd_chart_malformed_psd_json_does_not_raise(qtbot):
    chart = SessionPsdChart()
    qtbot.addWidget(chart)

    malformed = _run(id=1, psd_json={"edges_um": [1.0, 2.0, 3.0], "mass_frac": [0.5, 0.5, 0.5]})
    chart.set_runs([malformed])  # mismatched lengths: 3 edges, 3 fractions (want N-1)

    ax = chart.canvas.figure.axes[0]
    assert len(ax.lines) == 0


# --- TrendChart ------------------------------------------------------------------------------


def test_trend_chart_numeric_settings_use_numeric_axis(qtbot):
    chart = TrendChart()
    qtbot.addWidget(chart)

    runs = [_run(id=1, grind_setting="6.0", d50_um=400.0), _run(id=2, grind_setting="6.5", d50_um=420.0)]
    chart.set_runs(runs)

    ax = chart.canvas.figure.axes[0]
    assert ax.get_xlabel() == "Grind Setting"
    trend_line = ax.lines[0]
    assert list(trend_line.get_xdata()) == [6.0, 6.5]


def test_trend_chart_unparseable_setting_falls_back_to_shot_order(qtbot):
    chart = TrendChart()
    qtbot.addWidget(chart)

    runs = [
        _run(id=1, grind_setting="6.0", d50_um=400.0, captured_at=datetime(2026, 7, 20, 9, 0, 0)),
        _run(id=2, grind_setting="EK 7", d50_um=420.0, captured_at=datetime(2026, 7, 20, 10, 0, 0)),
        _run(id=3, grind_setting=None, d50_um=410.0, captured_at=datetime(2026, 7, 20, 8, 0, 0)),
    ]
    chart.set_runs(runs)

    ax = chart.canvas.figure.axes[0]
    assert ax.get_xlabel() == "Shot (order)"
    trend_line = ax.lines[0]
    # oldest -> newest by captured_at: run 3 (08:00), run 1 (09:00), run 2 (10:00) => ranks 1,2,3
    assert list(trend_line.get_xdata()) == [1.0, 2.0, 3.0]
    assert list(trend_line.get_ydata()) == [410.0, 400.0, 420.0]


def test_trend_chart_excludes_excluded_and_nan_d50_runs(qtbot):
    chart = TrendChart()
    qtbot.addWidget(chart)

    runs = [
        _run(id=1, grind_setting="6.0", d50_um=400.0),
        _run(id=2, grind_setting="6.5", d50_um=420.0, excluded=True),
        _run(id=3, grind_setting="7.0", d50_um=None),
        _run(id=4, grind_setting="7.5", d50_um=float("nan")),
    ]
    chart.set_runs(runs)

    ax = chart.canvas.figure.axes[0]
    trend_line = ax.lines[0]
    assert len(trend_line.get_xdata()) == 1


def test_trend_chart_no_target_draws_no_band(qtbot):
    chart = TrendChart()
    qtbot.addWidget(chart)

    chart.set_runs([_run(id=1)], target=None)
    ax = chart.canvas.figure.axes[0]
    assert len(ax.patches) == 0


def test_trend_chart_target_with_tolerance_draws_band(qtbot):
    chart = TrendChart()
    qtbot.addWidget(chart)

    chart.set_runs([_run(id=1)], target=(400.0, 50.0))
    ax = chart.canvas.figure.axes[0]
    assert len(ax.patches) == 1


def test_trend_chart_target_without_tolerance_draws_single_line(qtbot):
    chart = TrendChart()
    qtbot.addWidget(chart)
    runs = [_run(id=1)]

    chart.set_runs(runs, target=None)
    lines_without_target = len(chart.canvas.figure.axes[0].lines)

    chart.set_runs(runs, target=(400.0, None))
    ax = chart.canvas.figure.axes[0]
    assert len(ax.patches) == 0  # a line, not a shaded axhspan band
    assert len(ax.lines) == lines_without_target + 1
    target_line = next(line for line in ax.lines if line.get_linestyle() == "--")
    assert target_line.get_color() == theme.WARNING


def test_trend_chart_span_band_drawn_when_span_present(qtbot):
    chart = TrendChart()
    qtbot.addWidget(chart)

    runs = [
        _run(id=1, grind_setting="6.0", d50_um=400.0, span=1.5),
        _run(id=2, grind_setting="6.5", d50_um=420.0, span=2.0),
    ]
    chart.set_runs(runs)

    ax = chart.canvas.figure.axes[0]
    assert len(ax.collections) == 1


def test_trend_chart_no_span_band_when_span_absent(qtbot):
    chart = TrendChart()
    qtbot.addWidget(chart)

    runs = [
        _run(id=1, grind_setting="6.0", d50_um=400.0, span=None),
        _run(id=2, grind_setting="6.5", d50_um=420.0, span=None),
    ]
    chart.set_runs(runs)

    ax = chart.canvas.figure.axes[0]
    assert len(ax.collections) == 0


def test_trend_chart_partial_span_pinches_the_band_where_span_is_missing(qtbot):
    """Docstring-documented behavior: a point with no ``span`` collapses the ribbon to
    zero width at that x rather than dropping out of the band entirely."""
    chart = TrendChart()
    qtbot.addWidget(chart)

    runs = [
        _run(id=1, grind_setting="6.0", d50_um=400.0, span=1.5),
        _run(id=2, grind_setting="6.5", d50_um=420.0, span=None),
    ]
    chart.set_runs(runs)

    ax = chart.canvas.figure.axes[0]
    assert len(ax.collections) == 1
    vertices = ax.collections[0].get_paths()[0].vertices

    ys_at_missing_span = [y for x, y in vertices if x == pytest.approx(6.5)]
    assert ys_at_missing_span
    assert all(y == pytest.approx(420.0) for y in ys_at_missing_span)

    ys_at_present_span = [y for x, y in vertices if x == pytest.approx(6.0)]
    assert max(ys_at_present_span) > 400.0
    assert min(ys_at_present_span) < 400.0


def test_trend_chart_empty_input_shows_empty_state(qtbot):
    chart = TrendChart()
    qtbot.addWidget(chart)

    chart.set_runs([])
    ax = chart.canvas.figure.axes[0]
    assert len(ax.texts) == 1
    assert not ax.axison
