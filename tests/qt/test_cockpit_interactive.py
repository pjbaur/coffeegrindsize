"""Phase 6b cockpit interactive-widget tests: shot rail, calibration sheet, inspect drawer.

Offscreen. Run stubs are plain ``SimpleNamespace`` objects (never ``SavedRun``/``LoadedRun``/
``data.models.Run`` — see each widget module's docstring for why) and images are small synthetic
PIL images. ``detect_particles`` is never invoked anywhere in this file: the calibration sheet's
whole job is to prove it *never* calls it from the threshold slider.
"""

from __future__ import annotations

import logging
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PIL import Image
from PySide6.QtCore import QPointF

from groundscope.qt.dialogs.calibration_sheet import CalibrationSheet
from groundscope.qt.widgets.image_viewer import ViewerMode
from groundscope.qt.widgets.inspect_drawer import InspectDrawer
from groundscope.qt.widgets.shot_rail import ShotRail


def _run(**kwargs):
    defaults = dict(
        id=1,
        d50_um=400.0,
        span=1.5,
        grind_setting="6.0",
        psd_json=None,
        excluded=False,
        captured_at=datetime(2026, 7, 20, 12, 0, 0),
        thumbnail_path=None,
        params_json=None,
    )
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def _small_image() -> Image.Image:
    return Image.new("RGB", (60, 40), (180, 180, 180))


def _chip_order(rail: ShotRail) -> list:
    """Chip keys in left-to-right layout order (skips the trailing stretch item)."""
    keys = []
    for i in range(rail._track_layout.count()):
        widget = rail._track_layout.itemAt(i).widget()
        if widget is not None:
            keys.append(widget.key)
    return keys


# --- ShotRail --------------------------------------------------------------------------------


def test_shot_rail_set_runs_orders_newest_first(qtbot):
    rail = ShotRail()
    qtbot.addWidget(rail)

    runs = [
        _run(id=1, captured_at=datetime(2026, 7, 20, 9, 0, 0)),
        _run(id=2, captured_at=datetime(2026, 7, 20, 11, 0, 0)),
        _run(id=3, captured_at=datetime(2026, 7, 20, 10, 0, 0)),
    ]
    rail.set_runs(runs)

    assert _chip_order(rail) == [2, 3, 1]


def test_shot_rail_queued_started_finished_transitions_and_rekeys(qtbot):
    rail = ShotRail()
    qtbot.addWidget(rail)
    path = "/tmp/incoming-shot.jpg"

    rail.add_queued(path)
    chip = rail._chips[path]
    assert chip.property("state") == "queued"

    rail.mark_started(path)
    assert chip.property("state") == "analyzing"

    rail.mark_finished(_run(id=42, grind_setting="6.5", d50_um=410.0))

    assert path not in rail._chips
    assert rail._chips[42] is chip  # same widget, re-keyed rather than rebuilt
    assert chip.key == 42
    assert chip.property("state") == "ok"
    assert chip._setting_label.text() == "6.5"
    assert chip._d50_label.text() == "410µm"


def test_shot_rail_mark_finished_accepts_explicit_path_for_correlation(qtbot):
    """mark_finished(run, path=...) lets the caller correlate explicitly instead of trusting the
    rail's own _analyzing_key bookkeeping (review Important-2)."""
    rail = ShotRail()
    qtbot.addWidget(rail)
    path = "/tmp/shot-a.jpg"
    rail.add_queued(path)
    rail.mark_started(path)

    rail.mark_finished(_run(id=99), path=path)

    assert path not in rail._chips
    assert rail._chips[99].key == 99
    assert rail._chips[99].property("state") == "ok"


def test_shot_rail_mark_finished_fallback_logs_and_defuses_the_stray_pulse(qtbot, caplog):
    """A mark_finished with no matching in-flight chip (duplicate/late signal, or the caller's
    correlation disagreeing with our _analyzing_key) must not silently duplicate a chip while
    leaving the real one pulsing forever — review Important-2."""
    rail = ShotRail()
    qtbot.addWidget(rail)

    real_path = "/tmp/real-in-flight-shot.jpg"
    rail.add_queued(real_path)
    rail.mark_started(real_path)
    stray_chip = rail._chips[real_path]
    assert stray_chip.property("state") == "analyzing"
    assert stray_chip._pulse_timer.isActive()

    with caplog.at_level(logging.WARNING, logger="groundscope.qt.widgets.shot_rail"):
        rail.mark_finished(_run(id=7), path="/tmp/unrelated-late-signal.jpg")

    assert "no in-flight chip" in caplog.text
    assert 7 in rail._chips  # a fresh chip was built rather than raising or silently dropping the run
    assert rail._chips[7].property("state") == "ok"
    # The real in-flight chip is still there, still visibly "analyzing" (an honest symptom of the
    # violated invariant) -- but its timer must be stopped, not left ticking forever.
    assert real_path in rail._chips
    assert stray_chip.property("state") == "analyzing"
    assert not stray_chip._pulse_timer.isActive()


def test_shot_rail_mark_failed_normal_reason_yields_error_with_tooltip(qtbot):
    rail = ShotRail()
    qtbot.addWidget(rail)
    path = "/tmp/bad-shot.jpg"

    rail.add_queued(path)
    rail.mark_started(path)
    rail.mark_failed(path, "No particles detected")

    chip = rail._chips[path]
    assert chip.property("state") == "error"
    assert chip.toolTip() == "No particles detected"


def test_shot_rail_mark_failed_discarded_reason_yields_discarded_not_error(qtbot):
    rail = ShotRail()
    qtbot.addWidget(rail)
    path = "/tmp/queued-shot.jpg"

    rail.add_queued(path)
    rail.mark_failed(path, "Session changed; queued shot discarded")

    chip = rail._chips[path]
    assert chip.property("state") == "discarded"
    assert chip.property("state") != "error"


def test_shot_rail_set_excluded_greys_but_keeps_chip_present(qtbot):
    rail = ShotRail()
    qtbot.addWidget(rail)
    rail.set_runs([_run(id=1)])

    rail.set_excluded(1, True)
    assert rail._chips[1].property("excluded") is True
    assert 1 in rail._chips  # still present in the rail, per spec §2

    rail.set_excluded(1, False)
    assert rail._chips[1].property("excluded") is False


def test_shot_rail_no_target_shows_no_badge(qtbot):
    rail = ShotRail()
    qtbot.addWidget(rail)
    rail.set_runs([_run(id=1, d50_um=400.0)], target=None)

    assert rail._chips[1]._status_label.text() == ""


def test_shot_rail_target_hit_and_miss_render_differently(qtbot):
    rail = ShotRail()
    qtbot.addWidget(rail)
    rail.set_runs(
        [_run(id=1, d50_um=400.0), _run(id=2, d50_um=600.0)],
        target=(400.0, 50.0),
    )

    hit_chip = rail._chips[1]
    miss_chip = rail._chips[2]
    assert hit_chip._status_label.text() == "Hit"
    assert miss_chip._status_label.text() == "Miss"
    assert hit_chip._status_label.property("hit") is True
    assert miss_chip._status_label.property("hit") is False


def test_shot_rail_set_target_after_the_fact_updates_existing_chips(qtbot):
    rail = ShotRail()
    qtbot.addWidget(rail)
    rail.set_runs([_run(id=1, d50_um=400.0)])
    assert rail._chips[1]._status_label.text() == ""

    rail.set_target((400.0, 50.0))
    assert rail._chips[1]._status_label.text() == "Hit"


def test_shot_rail_chip_clicked_emits_run_id_for_ok_chip(qtbot):
    rail = ShotRail()
    qtbot.addWidget(rail)
    rail.set_runs([_run(id=7)])
    chip = rail._chips[7]

    with qtbot.waitSignal(rail.chip_clicked, timeout=1000, check_params_cb=lambda run_id: run_id == 7):
        chip.clicked.emit()


def test_shot_rail_retry_requested_emits_path_from_error_chip(qtbot):
    rail = ShotRail()
    qtbot.addWidget(rail)
    path = "/tmp/bad-shot.jpg"
    rail.add_queued(path)
    rail.mark_failed(path, "boom")
    chip = rail._chips[path]

    with qtbot.waitSignal(rail.retry_requested, timeout=1000, check_params_cb=lambda p: p == path):
        chip.clicked.emit()


def test_shot_rail_missing_thumbnail_does_not_raise(qtbot):
    rail = ShotRail()
    qtbot.addWidget(rail)

    rail.set_runs([_run(id=1, thumbnail_path="/nonexistent/path/thumb.jpg")])  # must not raise

    assert not rail._chips[1]._thumb.pixmap().isNull()  # placeholder used instead


def test_shot_rail_set_runs_called_twice_replaces_rather_than_accumulates(qtbot):
    rail = ShotRail()
    qtbot.addWidget(rail)

    rail.set_runs([_run(id=1), _run(id=2)])
    assert set(rail._chips.keys()) == {1, 2}

    rail.set_runs([_run(id=3)])

    assert set(rail._chips.keys()) == {3}
    assert _chip_order(rail) == [3]


# --- CalibrationSheet --------------------------------------------------------------------------


def test_calibration_sheet_ok_disabled_until_reference_line_and_physical_length(qtbot):
    dialog = CalibrationSheet(_small_image())
    qtbot.addWidget(dialog)
    ok_button = dialog.buttons.button(dialog.buttons.StandardButton.Ok)
    assert not ok_button.isEnabled()

    dialog.viewer.reference_line_selected.emit(QPointF(0.0, 0.0), QPointF(100.0, 0.0))
    assert not ok_button.isEnabled()  # line drawn, but no physical length yet

    dialog.physical_length_spin.setValue(10.0)
    assert ok_button.isEnabled()


def test_calibration_sheet_pixel_scale_computed_from_known_line(qtbot):
    dialog = CalibrationSheet(_small_image())
    qtbot.addWidget(dialog)

    dialog.viewer.reference_line_selected.emit(QPointF(0.0, 0.0), QPointF(100.0, 0.0))  # 100px
    dialog.physical_length_spin.setValue(10.0)  # 10mm -> 10 pix/mm

    assert dialog.values().pixel_scale == pytest.approx(10.0)


def test_calibration_sheet_slider_debounces_and_never_calls_detect_particles(qtbot, monkeypatch):
    dialog = CalibrationSheet(_small_image())
    qtbot.addWidget(dialog)

    apply_spy = MagicMock(wraps=dialog.controller.apply_threshold)
    detect_spy = MagicMock()
    monkeypatch.setattr(dialog.controller, "apply_threshold", apply_spy)
    monkeypatch.setattr(dialog.controller, "detect_particles", detect_spy)

    # Simulate a drag: several ticks in quick succession before the ~150ms debounce can fire.
    dialog.threshold_slider.setValue(90)
    dialog.threshold_slider.setValue(110)
    dialog.threshold_slider.setValue(120)
    qtbot.wait(300)

    apply_spy.assert_called_once_with(120.0)  # only the last tick survives the debounce
    detect_spy.assert_not_called()


def test_calibration_sheet_values_returns_entered_scale_threshold_params(qtbot):
    dialog = CalibrationSheet(_small_image())
    qtbot.addWidget(dialog)

    dialog.viewer.reference_line_selected.emit(QPointF(0.0, 0.0), QPointF(50.0, 0.0))
    dialog.physical_length_spin.setValue(5.0)
    dialog.threshold_slider.setValue(75)
    qtbot.wait(300)

    values = dialog.values()
    assert values.pixel_scale == pytest.approx(10.0)
    assert values.threshold == 75.0
    assert set(values.params_json.keys()) == {
        "max_cluster_axis",
        "min_surface",
        "min_roundness",
        "reference_threshold",
        "maxcost",
        "quick",
    }


# --- InspectDrawer -----------------------------------------------------------------------------


def test_inspect_drawer_open_for_prefills_grind_setting_and_exclude_state(qtbot):
    drawer = InspectDrawer()
    qtbot.addWidget(drawer)

    drawer.open_for(_run(id=3, grind_setting="6.5", excluded=True))

    assert drawer.grind_setting_edit.text() == "6.5"
    assert drawer.exclude_button.isChecked() is True


def test_inspect_drawer_untouched_reanalyze_emits_none(qtbot):
    """NULL/absent params_json means 'session params apply' — an untouched drawer must reflect
    that by emitting None, not a dict of (possibly non-default) baseline values."""
    drawer = InspectDrawer()
    qtbot.addWidget(drawer)
    drawer.open_for(_run(id=3, params_json=None), session_params={"quick": True})

    with qtbot.waitSignal(drawer.reanalyze_requested, timeout=1000) as blocker:
        drawer.reanalyze_button.click()

    assert blocker.args == [3, None]


def test_inspect_drawer_modified_reanalyze_emits_dict(qtbot):
    drawer = InspectDrawer()
    qtbot.addWidget(drawer)
    drawer.open_for(_run(id=3, params_json=None), session_params=None)

    drawer.params_form.quick_check.setChecked(True)

    with qtbot.waitSignal(drawer.reanalyze_requested, timeout=1000) as blocker:
        drawer.reanalyze_button.click()

    run_id, params = blocker.args
    assert run_id == 3
    assert params["quick"] is True


def test_inspect_drawer_untouched_reanalyze_with_existing_override_preserves_it(qtbot):
    """Review Important-1: a run that already carries a per-run params_json override must not have
    it silently cleared to None by an unedited Re-analyze click — an entirely ordinary interaction
    ("open inspect, hit Re-analyze"), not an edge case. Only a run with NO prior override should
    collapse an untouched form to None."""
    drawer = InspectDrawer()
    qtbot.addWidget(drawer)
    override = {"quick": True, "max_cluster_axis": 250.0}
    drawer.open_for(_run(id=4, params_json=override), session_params={"quick": False})

    with qtbot.waitSignal(drawer.reanalyze_requested, timeout=1000) as blocker:
        drawer.reanalyze_button.click()

    run_id, params = blocker.args
    assert run_id == 4
    assert params == override  # the run's own override, verbatim -- not None, not expanded/merged


def test_inspect_drawer_edit_then_revert_to_baseline_re_emits_none(qtbot):
    """Round-trip for the None/dict boundary (review Minor-6): editing a field and then setting it
    back to its original baseline value must land back on the same untouched-baseline outcome —
    here, no prior override, so back-at-baseline means None again, not a dict."""
    drawer = InspectDrawer()
    qtbot.addWidget(drawer)
    drawer.open_for(_run(id=6, params_json=None), session_params=None)  # baseline: quick=False

    drawer.params_form.quick_check.setChecked(True)
    drawer.params_form.quick_check.setChecked(False)  # back to the original baseline value

    with qtbot.waitSignal(drawer.reanalyze_requested, timeout=1000) as blocker:
        drawer.reanalyze_button.click()

    assert blocker.args == [6, None]


def test_inspect_drawer_region_and_erase_buttons_set_viewer_mode(qtbot):
    drawer = InspectDrawer()
    qtbot.addWidget(drawer)
    drawer.open_for(_run(id=1))

    drawer.region_button.click()
    assert drawer.viewer.mode == ViewerMode.SELECT_REGION

    drawer.erase_button.click()
    assert drawer.viewer.mode == ViewerMode.ERASE


def test_inspect_drawer_region_button_toggles_back_to_idle_on_second_click(qtbot):
    drawer = InspectDrawer()
    qtbot.addWidget(drawer)
    drawer.open_for(_run(id=1))

    drawer.region_button.click()
    assert drawer.viewer.mode == ViewerMode.SELECT_REGION

    drawer.region_button.click()
    assert drawer.viewer.mode == ViewerMode.IDLE


def test_inspect_drawer_switching_tools_clears_the_other_buttons_checked_state(qtbot):
    drawer = InspectDrawer()
    qtbot.addWidget(drawer)
    drawer.open_for(_run(id=1))

    drawer.region_button.click()
    drawer.erase_button.click()

    assert drawer.viewer.mode == ViewerMode.ERASE
    assert drawer.erase_button.isChecked() is True
    assert drawer.region_button.isChecked() is False


def test_inspect_drawer_exclude_toggled_emits_true_then_false(qtbot):
    drawer = InspectDrawer()
    qtbot.addWidget(drawer)
    drawer.open_for(_run(id=5, excluded=False))

    with qtbot.waitSignal(
        drawer.exclude_toggled, timeout=1000, check_params_cb=lambda run_id, value: (run_id, value) == (5, True)
    ):
        drawer.exclude_button.click()

    with qtbot.waitSignal(
        drawer.exclude_toggled, timeout=1000, check_params_cb=lambda run_id, value: (run_id, value) == (5, False)
    ):
        drawer.exclude_button.click()


def test_inspect_drawer_grind_setting_edited_emits_on_edit(qtbot):
    drawer = InspectDrawer()
    qtbot.addWidget(drawer)
    drawer.open_for(_run(id=9, grind_setting="6.0"))

    drawer.grind_setting_edit.setText("7.0")
    with qtbot.waitSignal(
        drawer.grind_setting_edited, timeout=1000, check_params_cb=lambda run_id, value: (run_id, value) == (9, "7.0")
    ):
        drawer.grind_setting_edit.editingFinished.emit()


def test_inspect_drawer_closed_fires_on_close(qtbot):
    drawer = InspectDrawer()
    qtbot.addWidget(drawer)
    drawer.open_for(_run(id=1))

    with qtbot.waitSignal(drawer.closed, timeout=1000):
        drawer.close()
