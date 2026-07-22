"""Phase 6c Session Cockpit assembly + wiring tests.

Offscreen, in-memory DB. Two flavours of run data are used deliberately:

* Where the test is about the *pipeline* (a shot actually analyzing and persisting), it runs the
  real ``SessionController`` over the small synthetic two-circles image with ``quick=True`` and
  ``pixel_scale=10.0`` — the same calibration constants ``tests/qt/test_session_controller.py``
  uses, which detect exactly 2 clusters fast.
* Where the test is about *presentation* (a resumed session repopulating, a chart dropping an
  excluded run), runs are written straight to the DB with ``repository.create_run``. Running
  detection to produce them would be several seconds of nothing the test is asserting on.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime, timedelta
from typing import Any

import pytest
from sqlalchemy.orm import Session, sessionmaker

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QMimeData, QPointF, Qt, QThreadPool, QUrl
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QDialog

from groundscope.data import repository
from groundscope.data.db import session_scope
from groundscope.qt.constants import QUEUED_SHOT_DISCARDED_MARKER
from groundscope.qt.dialogs.calibration_sheet import CalibrationValues
from groundscope.qt.session_controller import SessionController
from groundscope.qt.session_view import SessionView

_CALIBRATION_PARAMS = {
    "quick": True,
    "min_surface": 3.0,
    "max_cluster_axis": 100.0,
    "min_roundness": 0.0,
    "reference_threshold": 0.4,
    "maxcost": 0.35,
}
_CALIBRATION_THRESHOLD = 58.8
_CALIBRATION_PIXEL_SCALE = 10.0

_PSD = {"edges_um": [100.0, 200.0, 400.0], "mass_frac": [0.4, 0.6]}


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture()
def burr_set_id(session_factory: sessionmaker[Session]) -> int:
    with session_scope(session_factory) as session:
        grinder = repository.create_grinder(session, "Niche Zero")
        burr_set = repository.create_burr_set(session, grinder.id, "Mazzer 63mm")
        return burr_set.id


@pytest.fixture()
def good_image(tmp_path, synthetic_two_circles_image) -> str:
    path = tmp_path / "shot.png"
    synthetic_two_circles_image.save(path)
    return str(path)


@pytest.fixture()
def second_good_image(tmp_path, synthetic_two_circles_image) -> str:
    path = tmp_path / "shot2.png"
    synthetic_two_circles_image.save(path)
    return str(path)


@pytest.fixture()
def controller(session_factory, data_dir) -> SessionController:
    thread_pool = QThreadPool()
    thread_pool.setMaxThreadCount(1)
    return SessionController(session_factory=session_factory, thread_pool=thread_pool)


@pytest.fixture()
def view(qtbot, controller) -> SessionView:
    widget = SessionView(controller)
    qtbot.addWidget(widget)
    widget.resize(1200, 800)
    widget.show()
    return widget


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _calibrate(ctrl: SessionController) -> None:
    ctrl.recalibrate(
        pixel_scale=_CALIBRATION_PIXEL_SCALE,
        threshold=_CALIBRATION_THRESHOLD,
        params_json=dict(_CALIBRATION_PARAMS),
    )


def _accept_prompt(qtbot, view: SessionView, value: str) -> None:
    qtbot.keyClicks(view.grind_prompt.edit, value)
    qtbot.keyClick(view.grind_prompt.edit, Qt.Key.Key_Return)


def _line_count(chart) -> int:
    """Total plotted lines across the chart's axes (the empty state plots none)."""
    return sum(len(ax.lines) for ax in chart._figure.axes)


#: A synthesized ``QDropEvent`` holds a *borrowed* pointer to its ``QMimeData`` (in a real drag,
#: the drag source owns it and outlives the drop). Letting either fall out of scope while Qt is
#: still dispatching the event segfaults, so both are pinned here for the module's lifetime.
_DROP_KEEPALIVE: list = []


def _repopulate(view: SessionView) -> None:
    """Put the session's persisted runs on screen, as a real session change would.

    These tests write runs straight to the DB *after* ``start_session`` has already emitted
    ``session_changed``, so they need the one destructive rail rebuild that a genuine session
    change performs. ``refresh()`` deliberately no longer rebuilds by default — that would
    destroy the chips of shots still queued or in flight — so the flag is explicit here.
    """
    view.refresh(rebuild_rail=True)


def _drop_event(path: str) -> QDropEvent:
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(path)])
    event = QDropEvent(
        QPointF(10.0, 10.0),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    _DROP_KEEPALIVE.extend((mime, event))
    return event


def _persist_run(session_factory, burr_set_id, session_id, **fields):
    defaults = dict(
        image_path="/nonexistent/shot.png",
        thumbnail_path=None,
        captured_at=datetime(2026, 7, 20, 12, 0, 0),
        grind_setting="6.0",
        d50_um=400.0,
        span=1.5,
        n_particles=12,
        psd_json=dict(_PSD),
        session_id=session_id,
        excluded=False,
    )
    defaults.update(fields)
    with session_scope(session_factory) as session:
        run = repository.create_run(session, burr_set_id=burr_set_id, **defaults)
        return run.id


class _FakeCalibrationSheet:
    """Stands in for ``CalibrationSheet``: no reference line to draw, a known result."""

    result = QDialog.DialogCode.Accepted
    opened: list = []

    def __init__(self, image, *, initial_threshold=None, initial_params=None, parent=None):
        type(self).opened.append(image)

    def exec(self):
        return type(self).result

    def values(self) -> CalibrationValues:
        return CalibrationValues(
            pixel_scale=_CALIBRATION_PIXEL_SCALE,
            threshold=_CALIBRATION_THRESHOLD,
            params_json=dict(_CALIBRATION_PARAMS),
        )


@pytest.fixture()
def fake_sheet(monkeypatch):
    from groundscope.qt import session_view as module

    _FakeCalibrationSheet.result = QDialog.DialogCode.Accepted
    _FakeCalibrationSheet.opened = []
    monkeypatch.setattr(module, "CalibrationSheet", _FakeCalibrationSheet)
    return _FakeCalibrationSheet


# ---------------------------------------------------------------------------
# 6c.2 — assembly
# ---------------------------------------------------------------------------
def test_cockpit_builds_all_four_regions_with_the_drawer_hidden(view):
    assert view.header.isVisible()
    assert view.chart_row.isVisible()
    assert view.psd_chart.isVisible()
    assert view.trend_chart.isVisible()
    assert view.rail.isVisible()
    assert view.footer.isVisible()
    # The drawer is an overlay, not a layout row: present as a child, but not shown yet.
    assert view.drawer.parent() is view
    assert not view.drawer.isVisible()
    # Inactive cockpit: the grind prompt only appears when a shot needs a setting.
    assert not view.grind_prompt.isVisible()


def test_trend_chart_gets_the_dominant_share_of_the_chart_row(view):
    psd_width, trend_width = view.chart_row.sizes()
    assert trend_width > psd_width


def test_drawer_overlay_is_positioned_over_the_chart_row_at_about_80_percent(view, controller, burr_set_id, tmp_path):
    controller.start_session(burr_set_id)
    run_id = _persist_run(controller.session_factory, burr_set_id, controller.active_session.id)
    view.rail.chip_clicked.emit(run_id)

    row = view.chart_row.geometry()
    drawer = view.drawer.geometry()
    assert view.drawer.isVisible()
    assert drawer.width() == row.width()
    assert drawer.height() == pytest.approx(row.height() * 0.8, abs=2)
    # Anchored to the bottom of the chart row (it slides up from the rail).
    assert drawer.bottom() == pytest.approx(row.bottom(), abs=2)


def test_drawer_overlay_follows_a_resize(view, controller, burr_set_id):
    controller.start_session(burr_set_id)
    run_id = _persist_run(controller.session_factory, burr_set_id, controller.active_session.id)
    view.rail.chip_clicked.emit(run_id)

    view.resize(900, 600)
    row = view.chart_row.geometry()
    assert view.drawer.geometry().width() == row.width()
    assert view.drawer.geometry().height() == pytest.approx(row.height() * 0.8, abs=2)


# ---------------------------------------------------------------------------
# 6c.3 — shot flow
# ---------------------------------------------------------------------------
def test_dropping_an_image_arms_the_grind_prompt(view, controller, burr_set_id, good_image):
    controller.start_session(burr_set_id)
    _calibrate(controller)

    view.dropEvent(_drop_event(good_image))

    assert view.grind_prompt.isVisible()


def test_accepting_the_grind_prompt_persists_that_setting(qtbot, view, controller, burr_set_id, good_image):
    controller.start_session(burr_set_id)
    _calibrate(controller)

    view.receive_image(good_image)
    with qtbot.waitSignal(controller.shot_finished, timeout=15000) as blocker:
        _accept_prompt(qtbot, view, "6.5")

    saved = blocker.args[0]
    assert saved.grind_setting == "6.5"
    assert not view.grind_prompt.isVisible()


def test_dismissing_the_grind_prompt_persists_null_and_the_chip_shows_question_mark(
    qtbot, view, controller, burr_set_id, good_image
):
    """Spec §6: a dismissed prompt saves the run with a NULL setting rather than blocking it."""
    controller.start_session(burr_set_id)
    _calibrate(controller)

    view.receive_image(good_image)
    with qtbot.waitSignal(controller.shot_finished, timeout=15000) as blocker:
        qtbot.keyClick(view.grind_prompt.edit, Qt.Key.Key_Escape)

    saved = blocker.args[0]
    assert saved.grind_setting is None
    assert view.rail._chips[saved.id]._setting_label.text() == "?"


def test_skip_button_dismisses_the_prompt_too(qtbot, view, controller, burr_set_id, good_image):
    controller.start_session(burr_set_id)
    _calibrate(controller)

    view.receive_image(good_image)
    with qtbot.waitSignal(controller.shot_finished, timeout=15000) as blocker:
        view.grind_prompt.skip_button.click()

    assert blocker.args[0].grind_setting is None


def test_prompt_prefills_with_the_last_accepted_value(qtbot, view, controller, burr_set_id, good_image):
    controller.start_session(burr_set_id)
    _calibrate(controller)

    view.receive_image(good_image)
    with qtbot.waitSignal(controller.shot_finished, timeout=15000):
        _accept_prompt(qtbot, view, "7.25")

    view.receive_image(good_image)
    assert view.grind_prompt.edit.text() == "7.25"


def test_a_second_image_arriving_mid_prompt_is_prompted_after_the_first_resolves(
    qtbot, view, controller, burr_set_id, good_image, second_good_image
):
    """Neither image may be stranded: the prompt queue is FIFO, one prompt at a time."""
    controller.start_session(burr_set_id)
    _calibrate(controller)

    view.receive_image(good_image)
    view.receive_image(second_good_image)
    assert view.grind_prompt.isVisible()

    finished: list = []
    controller.shot_finished.connect(finished.append)

    _accept_prompt(qtbot, view, "1")
    assert view.grind_prompt.isVisible()  # re-armed for the second image
    _accept_prompt(qtbot, view, "2")

    qtbot.waitUntil(lambda: len(finished) == 2, timeout=20000)
    assert sorted(run.grind_setting for run in finished) == ["1", "2"]
    assert not view.grind_prompt.isVisible()


def test_uncalibrated_session_opens_the_calibration_sheet_and_the_shot_then_completes(
    qtbot, view, controller, burr_set_id, good_image, fake_sheet, session_factory
):
    session = controller.start_session(burr_set_id)  # deliberately NOT calibrated
    assert controller._pixel_scale is None

    view.receive_image(good_image)
    with qtbot.waitSignal(controller.shot_finished, timeout=15000) as blocker:
        _accept_prompt(qtbot, view, "6.0")

    assert len(fake_sheet.opened) == 1  # the sheet saw the dropped image
    assert controller._pixel_scale == _CALIBRATION_PIXEL_SCALE
    assert blocker.args[0].session_id == session.id
    with session_scope(session_factory) as db:
        assert len(repository.session_runs(db, session.id)) == 1


def test_cancelling_calibration_discards_the_shot_and_leaves_the_session_uncalibrated(
    qtbot, view, controller, burr_set_id, good_image, fake_sheet, session_factory
):
    """Spec §6, and it must not be swallowed silently — the user gets told."""
    session = controller.start_session(burr_set_id)
    fake_sheet.result = QDialog.DialogCode.Rejected

    messages: list[str] = []
    view.status_message.connect(messages.append)

    view.receive_image(good_image)
    _accept_prompt(qtbot, view, "6.0")

    assert controller._pixel_scale is None
    assert controller.active_session.pixel_scale is None
    with session_scope(session_factory) as db:
        assert repository.session_runs(db, session.id, include_excluded=True) == []
    assert any("alibrat" in message for message in messages)


# ---------------------------------------------------------------------------
# 6c.4 — controller → view wiring
# ---------------------------------------------------------------------------
def test_shot_finished_adds_a_rail_chip_and_redraws_both_charts(qtbot, view, controller, burr_set_id, good_image):
    controller.start_session(burr_set_id)
    _calibrate(controller)
    assert _line_count(view.psd_chart) == 0
    assert _line_count(view.trend_chart) == 0

    view.receive_image(good_image)
    with qtbot.waitSignal(controller.shot_finished, timeout=15000) as blocker:
        _accept_prompt(qtbot, view, "6.0")

    run_id = blocker.args[0].id
    assert run_id in view.rail._chips
    assert view.rail._chips[run_id].property("state") == "ok"
    assert _line_count(view.psd_chart) == 1
    assert _line_count(view.trend_chart) == 1


def test_charts_and_rail_refresh_issues_exactly_one_repository_query(view, controller, burr_set_id, monkeypatch):
    """One query feeds the PSD chart, the trend chart and the rail — not three."""
    from groundscope.qt import session_view as module

    controller.start_session(burr_set_id)
    _persist_run(controller.session_factory, burr_set_id, controller.active_session.id)

    calls: list[int] = []
    real = module.repository.session_runs

    def counting(session, session_id, **kwargs):
        calls.append(session_id)
        return real(session, session_id, **kwargs)

    monkeypatch.setattr(module.repository, "session_runs", counting)
    _repopulate(view)

    assert len(calls) == 1


def test_queued_then_started_then_finished_walks_one_chip_through_its_states(
    qtbot, view, controller, burr_set_id, good_image, second_good_image
):
    controller.start_session(burr_set_id)
    _calibrate(controller)

    view.receive_image(good_image)
    _accept_prompt(qtbot, view, "1")
    # First shot is already in flight, so the second one queues.
    view.receive_image(second_good_image)
    with qtbot.waitSignal(controller.shot_queued, timeout=15000):
        _accept_prompt(qtbot, view, "2")

    assert view.rail._chips[second_good_image].property("state") == "queued"

    finished: list = []
    controller.shot_finished.connect(finished.append)
    qtbot.waitUntil(lambda: len(finished) == 2, timeout=20000)
    assert all(chip.property("state") == "ok" for chip in view.rail._chips.values())


def test_a_shot_that_never_queued_still_gets_a_chip_when_it_starts(qtbot, view, controller, burr_set_id, good_image):
    """``shot_queued`` only fires when the queue is busy; the first shot goes straight to
    ``shot_started`` and must still be represented in the rail."""
    controller.start_session(burr_set_id)
    _calibrate(controller)

    view.receive_image(good_image)
    with qtbot.waitSignal(controller.shot_started, timeout=15000):
        _accept_prompt(qtbot, view, "6.0")

    assert view.rail._chips[good_image].property("state") == "analyzing"


def test_discarded_shot_renders_as_discarded_not_error(
    qtbot, view, controller, burr_set_id, good_image, second_good_image
):
    """A queued shot dropped by End Session is muted ``discarded``, never alarming ``error``.

    Sampled from a probe connected *after* the view's own slot, so it observes the chip right
    after the view handled ``shot_failed``. That is deliberate: ``end_session`` emits
    ``session_changed(None)`` immediately afterwards, and clearing to an inactive cockpit
    rebuilds the rail — so the chip is real but short-lived, and the status message (asserted
    below) is what carries the news past the teardown. That message is now batched onto the
    next event-loop turn so a burst reports once, hence the ``waitUntil`` rather than a
    straight-line assertion.
    """
    controller.start_session(burr_set_id)
    _calibrate(controller)

    view.receive_image(good_image)
    _accept_prompt(qtbot, view, "1")
    view.receive_image(second_good_image)
    with qtbot.waitSignal(controller.shot_queued, timeout=15000):
        _accept_prompt(qtbot, view, "2")
    assert view.rail._chips[second_good_image].property("state") == "queued"

    observed: list[tuple[str, str]] = []
    messages: list[str] = []
    finished: list = []
    view.status_message.connect(messages.append)
    controller.shot_finished.connect(finished.append)
    controller.shot_failed.connect(
        lambda path, reason: observed.append((reason, view.rail._chips[path].property("state")))
    )
    controller.end_session()

    assert len(observed) == 1
    reason, state = observed[0]
    assert QUEUED_SHOT_DISCARDED_MARKER in reason
    assert state == "discarded"

    # Both are pending on the event loop — the batched discard notice and the in-flight shot
    # that end_session lets finish. Waited on together so neither ordering can wedge the test.
    qtbot.waitUntil(lambda: bool(messages) and bool(finished), timeout=15000)
    assert any(QUEUED_SHOT_DISCARDED_MARKER in message for message in messages)


def test_many_discarded_shots_report_once_with_a_count(qtbot, view, controller, burr_set_id):
    """``showMessage`` keeps only the last message, so N per-file emits showed one filename
    and lost the count entirely. One aggregated message is the honest feedback."""
    controller.start_session(burr_set_id)
    _calibrate(controller)
    # Three queued behind an in-flight shot, all discarded together by end_session.
    controller._busy = True
    for name in ("a.png", "b.png", "c.png"):
        controller._queue.append(name)
        controller.shot_queued.emit(name)

    messages: list[str] = []
    view.status_message.connect(messages.append)
    controller.end_session()
    qtbot.waitUntil(lambda: bool(messages), timeout=2000)

    assert len(messages) == 1
    assert "3 queued shots discarded" in messages[0]
    assert messages[0].startswith("Session ended")


def test_a_single_discarded_shot_still_reports_its_own_reason(qtbot, view, controller, burr_set_id):
    controller.start_session(burr_set_id)
    _calibrate(controller)
    controller._busy = True
    controller._queue.append("only.png")
    controller.shot_queued.emit("only.png")

    messages: list[str] = []
    view.status_message.connect(messages.append)
    controller.end_session()
    qtbot.waitUntil(lambda: bool(messages), timeout=2000)

    # Same shape as the plural message, just with a count of one — the view no longer rebuilds
    # the controller's per-path reason format to say it.
    assert messages == ["Session ended; 1 queued shot discarded"]


def test_ending_the_session_from_the_header_still_shows_the_discard_notice(qtbot, window, burr_set_id, monkeypatch):
    """The discard notice must survive the caller's *own* status message.

    Every other discard test calls ``controller.end_session()`` directly, which skips
    ``_on_end_session_requested``'s trailing ``"Session ended"`` — so none of them ever covered
    the ordering. ``showMessage`` keeps only the last message, so a synchronous discard notice is
    simply erased and the user never learns three shots were dropped. This drives the real
    gesture, through the real window, and asserts what the status bar actually ends up showing.
    """
    from groundscope.qt import session_view as module

    controller = window.session_controller
    controller.start_session(burr_set_id)
    _calibrate(controller)
    controller._busy = True  # so the submissions below queue rather than dispatch
    for name in ("a.png", "b.png", "c.png"):
        controller._queue.append(name)
        controller.shot_queued.emit(name)

    monkeypatch.setattr(
        module.QMessageBox,
        "question",
        staticmethod(lambda *a, **k: module.QMessageBox.StandardButton.Yes),
    )
    window.session_view.header.end_session_button.click()

    qtbot.waitUntil(lambda: "3 queued shots discarded" in window.statusBar().currentMessage(), timeout=2000)


def test_starting_a_new_session_still_shows_the_discard_notice(window, burr_set_id, qtbot, monkeypatch):
    """Same clobbering hazard on the other lifecycle path — here it is ``"Session started"``."""
    from groundscope.qt import main_window as module
    from groundscope.qt.dialogs.new_session import NewSessionValues

    controller = window.session_controller
    controller.start_session(burr_set_id)
    _calibrate(controller)
    controller._busy = True
    for name in ("a.png", "b.png"):
        controller._queue.append(name)
        controller.shot_queued.emit(name)

    _FakeNewSessionDialog.values_to_return = NewSessionValues(burr_set_id=burr_set_id)
    monkeypatch.setattr(module, "NewSessionDialog", _FakeNewSessionDialog)
    window._new_session()

    qtbot.waitUntil(lambda: "2 queued shots discarded" in window.statusBar().currentMessage(), timeout=2000)


def test_a_genuine_error_reports_immediately_and_names_the_file(qtbot, view, controller, burr_set_id, tmp_path):
    """Only discards are batched; a real failure keeps its own per-file message."""
    broken = tmp_path / "broken.png"
    broken.write_bytes(b"not a real image")
    controller.start_session(burr_set_id)
    _calibrate(controller)

    messages: list[str] = []
    view.status_message.connect(messages.append)
    view.receive_image(str(broken))
    with qtbot.waitSignal(controller.shot_failed, timeout=15000):
        _accept_prompt(qtbot, view, "6.0")

    assert any(message.startswith("broken.png:") for message in messages)


def test_failed_shot_renders_as_error_and_retry_resubmits(qtbot, view, controller, burr_set_id, tmp_path):
    broken = tmp_path / "broken.png"
    broken.write_bytes(b"not a real image")
    controller.start_session(burr_set_id)
    _calibrate(controller)

    view.receive_image(str(broken))
    with qtbot.waitSignal(controller.shot_failed, timeout=15000):
        _accept_prompt(qtbot, view, "6.0")

    assert view.rail._chips[str(broken)].property("state") == "error"

    with qtbot.waitSignal(controller.shot_started, timeout=15000) as blocker:
        view.rail.retry_requested.emit(str(broken))
    assert blocker.args[0] == str(broken)

    with qtbot.waitSignal(controller.shot_failed, timeout=15000):
        pass


def test_session_changed_updates_header_and_target(view, controller, burr_set_id):
    controller.start_session(burr_set_id, bean="Ethiopia", target_d50_um=400.0, target_tolerance_um=50.0)

    assert "Niche Zero" in view.header.summary_label.text()
    assert "Mazzer 63mm" in view.header.summary_label.text()
    assert "Ethiopia" in view.header.summary_label.text()
    assert view.header.target_label.text() == "400 ± 50 µm"
    assert view.rail._target == (400.0, 50.0)


def test_ending_the_session_clears_to_an_inactive_cockpit(view, controller, burr_set_id, monkeypatch):
    controller.start_session(burr_set_id)
    _persist_run(controller.session_factory, burr_set_id, controller.active_session.id)
    _repopulate(view)
    assert _line_count(view.psd_chart) == 1

    controller.end_session()

    assert view.header.summary_label.text() == "No active session"
    assert _line_count(view.psd_chart) == 0
    assert _line_count(view.trend_chart) == 0
    assert view.rail._chips == {}


def test_watch_folder_changed_syncs_the_header_without_re_emitting_watch_toggled(
    qtbot, view, controller, burr_set_id, tmp_path
):
    """``set_watch_state`` (not ``setChecked``) is the programmatic path — a re-emitted
    ``watch_toggled`` would bounce straight back into ``enable_watch``."""
    controller.start_session(burr_set_id)
    folder = tmp_path / "watched"
    folder.mkdir()

    with qtbot.assertNotEmitted(view.header.watch_toggled):
        controller.enable_watch(str(folder))

    assert view.header.watch_toggle.isChecked()
    assert "watched" in view.footer.text()


def test_watch_folder_lost_reports_it_and_flips_the_header_off(qtbot, view, controller, burr_set_id, tmp_path):
    controller.start_session(burr_set_id)
    folder = tmp_path / "gone"
    folder.mkdir()
    controller.enable_watch(str(folder))

    messages: list[str] = []
    view.status_message.connect(messages.append)
    controller.watch_folder_lost.emit(str(folder))

    assert not view.header.watch_toggle.isChecked()
    assert any("gone" in message for message in messages)
    assert "watching" not in view.footer.text()


def test_toggling_watch_on_picks_a_folder_and_enables_the_watch(view, controller, burr_set_id, tmp_path, monkeypatch):
    from groundscope.qt import session_view as module

    controller.start_session(burr_set_id)
    folder = tmp_path / "airdrop"
    folder.mkdir()
    monkeypatch.setattr(module.QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(folder)))

    view.header.watch_toggle.click()

    assert controller.active_session.watch_folder == str(folder)
    assert view.header.watch_toggle.isChecked()


def test_cancelling_the_watch_folder_picker_leaves_the_toggle_off(view, controller, burr_set_id, monkeypatch):
    from groundscope.qt import session_view as module

    controller.start_session(burr_set_id)
    monkeypatch.setattr(module.QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: ""))

    view.header.watch_toggle.click()

    assert not view.header.watch_toggle.isChecked()
    assert controller.active_session.watch_folder is None


def test_toggling_watch_off_disables_it(view, controller, burr_set_id, tmp_path):
    controller.start_session(burr_set_id)
    folder = tmp_path / "airdrop"
    folder.mkdir()
    controller.enable_watch(str(folder))

    view.header.watch_toggle.click()  # now checked → clicking unchecks

    assert controller.active_session.watch_folder is None
    assert not view.header.watch_toggle.isChecked()


def test_end_session_button_confirms_before_ending(view, controller, burr_set_id, monkeypatch):
    from groundscope.qt import session_view as module

    controller.start_session(burr_set_id)
    monkeypatch.setattr(
        module.QMessageBox,
        "question",
        staticmethod(lambda *a, **k: module.QMessageBox.StandardButton.No),
    )
    view.header.end_session_button.click()
    assert controller.active_session is not None

    monkeypatch.setattr(
        module.QMessageBox,
        "question",
        staticmethod(lambda *a, **k: module.QMessageBox.StandardButton.Yes),
    )
    view.header.end_session_button.click()
    assert controller.active_session is None


def test_recalibrate_chip_opens_the_sheet_on_the_most_recent_shot(
    qtbot, view, controller, burr_set_id, good_image, fake_sheet
):
    controller.start_session(burr_set_id)
    _calibrate(controller)
    view.receive_image(good_image)
    with qtbot.waitSignal(controller.shot_finished, timeout=15000):
        _accept_prompt(qtbot, view, "6.0")

    view.header.calibration_chip.click()

    assert len(fake_sheet.opened) == 1
    assert controller.active_session.threshold == _CALIBRATION_THRESHOLD


def test_recalibrate_without_any_shot_reports_instead_of_opening_the_sheet(view, controller, burr_set_id, fake_sheet):
    controller.start_session(burr_set_id)
    messages: list[str] = []
    view.status_message.connect(messages.append)

    view.header.calibration_chip.click()

    assert fake_sheet.opened == []
    assert messages


# ---------------------------------------------------------------------------
# Inspect drawer wiring + 6c.5 overlay cache
# ---------------------------------------------------------------------------
def test_chip_clicked_opens_the_drawer_for_that_run(view, controller, burr_set_id):
    controller.start_session(burr_set_id)
    run_id = _persist_run(controller.session_factory, burr_set_id, controller.active_session.id)
    _repopulate(view)

    view.rail._chips[run_id].clicked.emit()

    assert view.drawer.isVisible()
    assert view.drawer.current_run_id == run_id


def test_drawer_for_a_run_with_no_cached_state_disables_the_detection_tools(view, controller, burr_set_id):
    """6c.5: raw cluster geometry is not persisted, so a resumed/evicted run has no overlay."""
    controller.start_session(burr_set_id)
    run_id = _persist_run(controller.session_factory, burr_set_id, controller.active_session.id)
    _repopulate(view)

    view.rail.chip_clicked.emit(run_id)

    assert not view.drawer.region_button.isEnabled()
    assert not view.drawer.erase_button.isEnabled()
    assert view.drawer.tools_hint_label.isVisible()
    assert "e-analyz" in view.drawer.tools_hint_label.text()


def test_drawer_for_a_run_analyzed_this_session_enables_the_tools_and_draws_the_overlay(
    qtbot, view, controller, burr_set_id, good_image
):
    controller.start_session(burr_set_id)
    _calibrate(controller)
    view.receive_image(good_image)
    with qtbot.waitSignal(controller.shot_finished, timeout=15000) as blocker:
        _accept_prompt(qtbot, view, "6.0")
    run_id = blocker.args[0].id

    view.rail.chip_clicked.emit(run_id)

    assert view.drawer.region_button.isEnabled()
    assert view.drawer.erase_button.isEnabled()
    assert not view.drawer.tools_hint_label.isVisible()
    assert len(view.drawer.viewer._cluster_items) == 2  # the two synthetic circles


def test_overlay_state_cache_is_bounded_to_three_runs(view, controller, burr_set_id):
    controller.start_session(burr_set_id)
    for run_id in range(1, 6):
        controller.shot_analyzed.emit(run_id, object())

    assert list(view._overlay_states) == [3, 4, 5]


def test_evicting_the_open_drawers_state_disables_its_tools_while_it_stays_open(
    qtbot, view, controller, burr_set_id, good_image
):
    """The enabled/disabled decision must be revisited, not made once at open.

    Reachable in normal use: a watch folder delivers a batch while the user is inspecting an
    older shot. Without this, both buttons stay live and every gesture silently no-ops — the
    exact state 6c.5 exists to prevent, just reached after opening rather than at open.
    """
    controller.start_session(burr_set_id)
    _calibrate(controller)
    view.receive_image(good_image)
    with qtbot.waitSignal(controller.shot_finished, timeout=15000) as blocker:
        _accept_prompt(qtbot, view, "6.0")
    run_id = blocker.args[0].id

    view.rail.chip_clicked.emit(run_id)
    assert view.drawer.erase_button.isEnabled()

    # Three later shots evict this run's state while the drawer stays open on it.
    for later_id in range(run_id + 1, run_id + 4):
        controller.shot_analyzed.emit(later_id, object())

    assert run_id not in view._overlay_states
    assert view.drawer.current_run_id == run_id  # still open on the evicted run
    assert not view.drawer.erase_button.isEnabled()
    assert not view.drawer.region_button.isEnabled()
    assert view.drawer.tools_hint_label.isVisible()


def test_evicting_a_different_runs_state_leaves_the_open_drawer_alone(qtbot, view, controller, burr_set_id, good_image):
    controller.start_session(burr_set_id)
    _calibrate(controller)
    view.receive_image(good_image)
    with qtbot.waitSignal(controller.shot_finished, timeout=15000) as blocker:
        _accept_prompt(qtbot, view, "6.0")
    run_id = blocker.args[0].id

    view.rail.chip_clicked.emit(run_id)
    # Two more shots: the cache holds 3, so nothing is evicted yet.
    controller.shot_analyzed.emit(run_id + 1, object())
    controller.shot_analyzed.emit(run_id + 2, object())

    assert run_id in view._overlay_states
    assert view.drawer.erase_button.isEnabled()


def test_opening_a_run_whose_image_is_gone_disables_the_tools_after_a_readable_one(
    qtbot, view, controller, burr_set_id, good_image, tmp_path
):
    """6c.5's image half, which a viewer-level ``has_image`` check cannot answer by itself.

    ``InspectDrawer.open_for`` used to skip ``set_image`` when handed ``None``, so the viewer kept
    the *previous* run's pixmap. Opening a run whose file has since been deleted — while its
    ``AnalysisState`` is still in the LRU cache — then found ``has_image`` True, enabled the tools,
    and drew this run's cluster overlays over the last run's image. An erase gesture would map
    coordinates read off image A onto state B.
    """
    controller.start_session(burr_set_id)
    _calibrate(controller)
    view.receive_image(good_image)
    with qtbot.waitSignal(controller.shot_finished, timeout=15000) as blocker:
        _accept_prompt(qtbot, view, "6.0")
    readable_id = blocker.args[0].id

    view.rail.chip_clicked.emit(readable_id)
    assert view.drawer.erase_button.isEnabled()  # the good run: tools live, image on screen
    assert view.drawer.viewer.has_image

    # A second run whose image is gone, but whose detection geometry is still cached.
    vanished_id = _persist_run(
        controller.session_factory,
        burr_set_id,
        controller.active_session.id,
        image_path=str(tmp_path / "deleted-since.png"),
    )
    controller.shot_analyzed.emit(vanished_id, view._overlay_states[readable_id])

    view.rail.chip_clicked.emit(vanished_id)

    assert not view.drawer.viewer.has_image  # the stale pixmap is gone, not inherited
    assert not view.drawer.erase_button.isEnabled()
    assert not view.drawer.region_button.isEnabled()
    assert view.drawer.tools_hint_label.isVisible()
    assert view.drawer.viewer._cluster_items == []


def test_a_tool_gesture_with_no_cached_state_reports_instead_of_no_opping(view, controller, burr_set_id):
    """Backstop: even if the tools are somehow live, a gesture must not vanish silently."""
    controller.start_session(burr_set_id)
    run_id = _persist_run(controller.session_factory, burr_set_id, controller.active_session.id)
    _repopulate(view)
    view.rail.chip_clicked.emit(run_id)  # no cached state → tools disabled

    messages: list[str] = []
    view.status_message.connect(messages.append)
    view.drawer.erase_requested.emit(10.0, 10.0, 5.0)
    view.drawer.region_selected.emit(None)

    assert len(messages) == 2
    assert all("Re-analyze" in message for message in messages)


def test_switching_sessions_drops_the_overlay_cache_but_excluding_a_run_does_not(
    view, controller, burr_set_id, session_factory
):
    """``exclude_run``/``reanalyze_run`` re-emit ``session_changed`` for the *same* session;
    treating that as a session switch would silently disable the drawer's tools."""
    session = controller.start_session(burr_set_id)
    run_id = _persist_run(controller.session_factory, burr_set_id, session.id)
    controller.shot_analyzed.emit(run_id, object())

    controller.exclude_run(run_id)
    assert run_id in view._overlay_states

    controller.start_session(burr_set_id)
    assert view._overlay_states == {}


def test_switching_to_a_different_session_closes_the_open_drawer(view, controller, burr_set_id):
    """N2 (final whole-branch review): ``_on_session_changed`` used to close the drawer only when
    the session became ``None`` — an A -> B switch (a fresh ``start_session``/``resume_session``
    for a *different*, still non-None session) cleared the overlay cache and rebuilt the charts
    but left the drawer open, still showing session A's run over session B's freshly-rebuilt
    charts. The fix reuses the same session-identity comparison (``switched``) the rebuild_rail
    decision already makes, rather than special-casing ``None``.
    """
    session = controller.start_session(burr_set_id)
    run_id = _persist_run(controller.session_factory, burr_set_id, session.id)
    _repopulate(view)
    view.rail.chip_clicked.emit(run_id)
    assert view.drawer.isVisible()

    controller.start_session(burr_set_id)  # a genuinely different session: new row, new id

    assert not view.drawer.isVisible()


def test_excluding_a_run_greys_the_chip_and_drops_it_from_both_charts(view, controller, burr_set_id):
    controller.start_session(burr_set_id)
    session_id = controller.active_session.id
    kept = _persist_run(controller.session_factory, burr_set_id, session_id, grind_setting="5.0")
    dropped = _persist_run(
        controller.session_factory,
        burr_set_id,
        session_id,
        grind_setting="7.0",
        captured_at=datetime(2026, 7, 20, 13, 0, 0),
    )
    _repopulate(view)
    assert _line_count(view.psd_chart) == 2

    view.rail.chip_clicked.emit(dropped)
    view.drawer.exclude_button.setChecked(True)

    assert view.rail._chips[dropped].property("excluded") is True
    assert view.rail._chips[kept].property("excluded") is False
    assert _line_count(view.psd_chart) == 1  # excluded run is gone from the overlay
    trend_x = view.trend_chart._figure.axes[0].lines[0].get_xdata()
    assert list(trend_x) == [5.0]


def test_un_excluding_a_run_restores_it_to_the_charts(view, controller, burr_set_id):
    controller.start_session(burr_set_id)
    run_id = _persist_run(controller.session_factory, burr_set_id, controller.active_session.id, excluded=True)
    _repopulate(view)
    assert _line_count(view.psd_chart) == 0

    view.rail.chip_clicked.emit(run_id)
    view.drawer.exclude_button.setChecked(False)

    assert _line_count(view.psd_chart) == 1
    assert view.rail._chips[run_id].property("excluded") is False


def test_a_drawer_write_during_an_in_flight_shot_leaves_the_analyzing_chip_alone(
    qtbot, view, controller, burr_set_id, good_image
):
    """Only a session change may rebuild the rail; a per-run edit must not take out other chips."""
    controller.start_session(burr_set_id)
    _calibrate(controller)
    stored = _persist_run(controller.session_factory, burr_set_id, controller.active_session.id)
    _repopulate(view)

    view.receive_image(good_image)
    with qtbot.waitSignal(controller.shot_started, timeout=15000):
        _accept_prompt(qtbot, view, "9.0")
    assert view.rail._chips[good_image].property("state") == "analyzing"

    # Edit a *different*, already-stored run while the shot is still in flight.
    view.rail.chip_clicked.emit(stored)
    view.drawer.grind_setting_edit.setText("3.5")
    view.drawer.grind_setting_edit.editingFinished.emit()

    assert good_image in view.rail._chips  # the in-flight chip survived the write
    assert view.rail._chips[good_image].property("state") == "analyzing"
    # ...and the edited run's own chip still repainted, without a full rebuild.
    assert view.rail._chips[stored]._setting_label.text() == "3.5"

    with qtbot.waitSignal(controller.shot_finished, timeout=15000):
        pass


def test_editing_the_grind_setting_persists_it_and_reflows_the_trend_axis(
    view, controller, burr_set_id, session_factory
):
    """The trend chart's x-axis switches to shot order the moment one setting is unparseable."""
    controller.start_session(burr_set_id)
    run_id = _persist_run(controller.session_factory, burr_set_id, controller.active_session.id)
    _repopulate(view)
    assert view.trend_chart._figure.axes[0].get_xlabel() == "Grind Setting"

    view.rail.chip_clicked.emit(run_id)
    view.drawer.grind_setting_edit.setText("coarse-ish")
    view.drawer.grind_setting_edit.editingFinished.emit()

    with session_scope(session_factory) as db:
        assert repository.get_run(db, run_id).grind_setting == "coarse-ish"
    assert view.trend_chart._figure.axes[0].get_xlabel() == "Shot (order)"


def test_reanalyze_from_the_drawer_reaches_the_controller(
    qtbot, view, controller, burr_set_id, good_image, session_factory
):
    controller.start_session(burr_set_id)
    _calibrate(controller)
    view.receive_image(good_image)
    with qtbot.waitSignal(controller.shot_finished, timeout=15000) as blocker:
        _accept_prompt(qtbot, view, "6.0")
    run_id = blocker.args[0].id

    view.rail.chip_clicked.emit(run_id)
    view.drawer.params_form.min_surface_spin.setValue(4.0)
    view.drawer.reanalyze_button.click()

    with session_scope(session_factory) as db:
        assert repository.get_run(db, run_id).params_json["min_surface"] == 4.0


def test_erasing_particles_updates_the_overlay_and_the_persisted_metrics(
    qtbot, view, controller, burr_set_id, good_image, session_factory
):
    controller.start_session(burr_set_id)
    _calibrate(controller)
    view.receive_image(good_image)
    with qtbot.waitSignal(controller.shot_finished, timeout=15000) as blocker:
        _accept_prompt(qtbot, view, "6.0")
    run_id = blocker.args[0].id

    view.rail.chip_clicked.emit(run_id)
    assert len(view.drawer.viewer._cluster_items) == 2

    # Erase around the first synthetic circle (image coords (25, 25)).
    view.drawer.erase_requested.emit(25.0, 25.0, 12.0)

    assert len(view.drawer.viewer._cluster_items) == 1
    with session_scope(session_factory) as db:
        assert repository.get_run(db, run_id).n_particles == 1


def test_excluding_a_run_while_a_shot_is_in_flight_leaves_the_analyzing_chip_intact(
    qtbot, view, controller, burr_set_id, good_image
):
    """7a.3, the concrete bug the ``run_changed`` split exists to kill.

    ``exclude_run`` used to re-emit ``session_changed``, and ``_on_session_changed`` rebuilds the
    rail destructively — which took the in-flight shot's *path*-keyed chip with it, since no run
    row exists yet to rebuild that chip from. The shot then finished into a rail that had lost
    track of it (``ShotRail.mark_finished``'s lost-chip fallback).
    """
    controller.start_session(burr_set_id)
    _calibrate(controller)
    stored = _persist_run(controller.session_factory, burr_set_id, controller.active_session.id)
    _repopulate(view)

    view.receive_image(good_image)
    with qtbot.waitSignal(controller.shot_started, timeout=15000):
        _accept_prompt(qtbot, view, "9.0")
    assert view.rail._chips[good_image].property("state") == "analyzing"

    # Exclude a *different*, already-stored run while the shot is still in flight.
    view.rail.chip_clicked.emit(stored)
    view.drawer.exclude_button.setChecked(True)

    assert good_image in view.rail._chips
    assert view.rail._chips[good_image].property("state") == "analyzing"
    assert view.rail._chips[stored].property("excluded") is True

    # ...and the shot still completes into that same chip, re-keyed to its run id.
    with qtbot.waitSignal(controller.shot_finished, timeout=15000) as blocker:
        pass
    run_id = blocker.args[0].id
    assert good_image not in view.rail._chips
    assert view.rail._chips[run_id].property("state") == "ok"


def test_recalibrating_while_a_shot_is_in_flight_leaves_the_analyzing_chip_intact(
    qtbot, view, controller, burr_set_id, good_image
):
    """7b-2.5: the rail rebuild now hangs off session *identity*, not off ``session_changed``.

    ``recalibrate`` is the last same-session emitter of ``session_changed``, and the rebuild it
    triggered destroyed the in-flight shot's path-keyed chip — a chip no rebuild can restore,
    because the run row it would be rebuilt from does not exist yet. Deciding from
    ``session_id != self._session_id`` makes that structurally impossible for *any* same-session
    emitter, present or future, rather than exempting this one by name.
    """
    controller.start_session(burr_set_id)
    _calibrate(controller)

    view.receive_image(good_image)
    with qtbot.waitSignal(controller.shot_started, timeout=15000):
        _accept_prompt(qtbot, view, "9.0")
    assert view.rail._chips[good_image].property("state") == "analyzing"

    _calibrate(controller)  # same session, new calibration -> session_changed re-emitted

    assert good_image in view.rail._chips
    assert view.rail._chips[good_image].property("state") == "analyzing"

    # ...and the shot still completes into that same chip, re-keyed to its run id.
    with qtbot.waitSignal(controller.shot_finished, timeout=15000) as blocker:
        pass
    run_id = blocker.args[0].id
    assert good_image not in view.rail._chips
    assert view.rail._chips[run_id].property("state") == "ok"


def test_reanalyzing_keeps_the_open_drawers_tools_live_on_the_fresh_geometry(
    qtbot, view, controller, burr_set_id, good_image
):
    """7a.5: a re-analysis computes exactly the geometry the tools need, so switching them off
    right afterwards was throwing away the answer. ``reanalyze_run`` now announces the new state
    via ``shot_analyzed`` and the cockpit re-decides from the refilled cache."""
    controller.start_session(burr_set_id)
    _calibrate(controller)
    view.receive_image(good_image)
    with qtbot.waitSignal(controller.shot_finished, timeout=15000) as blocker:
        _accept_prompt(qtbot, view, "6.0")
    run_id = blocker.args[0].id

    view.rail.chip_clicked.emit(run_id)
    assert view.drawer.erase_button.isEnabled()
    stale_state = view._overlay_states[run_id]

    view.drawer.reanalyze_button.click()

    assert view._overlay_states[run_id] is not stale_state  # cache refilled, not invalidated
    assert view.drawer.erase_button.isEnabled()
    assert view.drawer.region_button.isEnabled()
    assert not view.drawer.tools_hint_label.isVisible()
    assert len(view.drawer.viewer._cluster_items) == 2  # overlay redrawn from the new state


def test_reanalyzing_a_resumed_run_brings_its_detection_tools_back(qtbot, view, controller, burr_set_id, good_image):
    """The everyday payoff: a run from a resumed session has no cached geometry, so its tools
    open disabled with the "Re-analyze to recompute it" hint. Doing exactly that must work."""
    controller.start_session(burr_set_id)
    _calibrate(controller)
    run_id = _persist_run(controller.session_factory, burr_set_id, controller.active_session.id, image_path=good_image)
    _repopulate(view)

    view.rail.chip_clicked.emit(run_id)
    assert not view.drawer.erase_button.isEnabled()

    view.drawer.reanalyze_button.click()

    assert view.drawer.erase_button.isEnabled()
    assert view.drawer.region_button.isEnabled()
    assert len(view.drawer.viewer._cluster_items) == 2


def test_selecting_a_region_in_the_drawer_re_detects_and_persists(
    qtbot, view, controller, burr_set_id, good_image, session_factory
):
    """The viewer emits a list of ``(x, y)`` image points for a region; the cockpit used to try
    to unpack that into two values, so every real selection raised inside the slot."""
    controller.start_session(burr_set_id)
    _calibrate(controller)
    view.receive_image(good_image)
    with qtbot.waitSignal(controller.shot_finished, timeout=15000) as blocker:
        _accept_prompt(qtbot, view, "6.0")
    run_id = blocker.args[0].id

    view.rail.chip_clicked.emit(run_id)
    messages: list[str] = []
    view.status_message.connect(messages.append)

    # A box around the circle at (25, 25); the one at (75, 75) falls outside it.
    view.drawer.region_selected.emit([(10.0, 10.0), (45.0, 10.0), (45.0, 45.0), (10.0, 45.0)])

    assert len(view.drawer.viewer._cluster_items) == 1
    assert any("1 particles" in message for message in messages)
    with session_scope(session_factory) as db:
        run = repository.get_run(db, run_id)
        assert run.n_particles == 1
        assert run.edited is True


def test_erasing_particles_marks_the_run_as_edited(qtbot, view, controller, burr_set_id, good_image, session_factory):
    """7a.6: nothing persists the erase itself, so the row records that it happened."""
    controller.start_session(burr_set_id)
    _calibrate(controller)
    view.receive_image(good_image)
    with qtbot.waitSignal(controller.shot_finished, timeout=15000) as blocker:
        _accept_prompt(qtbot, view, "6.0")
    run_id = blocker.args[0].id
    with session_scope(session_factory) as db:
        assert repository.get_run(db, run_id).edited is False

    view.rail.chip_clicked.emit(run_id)
    view.drawer.erase_requested.emit(25.0, 25.0, 12.0)

    with session_scope(session_factory) as db:
        assert repository.get_run(db, run_id).edited is True


def test_closing_the_drawer_forgets_its_run(view, controller, burr_set_id):
    controller.start_session(burr_set_id)
    run_id = _persist_run(controller.session_factory, burr_set_id, controller.active_session.id)
    _repopulate(view)

    view.rail.chip_clicked.emit(run_id)
    view.drawer.close_button.click()

    assert not view.drawer.isVisible()
    assert view.drawer.current_run_id is None


# ---------------------------------------------------------------------------
# 6c.6 — resume
# ---------------------------------------------------------------------------
def test_resumed_session_repopulates_header_charts_and_rail(view, controller, burr_set_id, session_factory):
    with session_scope(session_factory) as db:
        session = repository.create_session(
            db, burr_set_id, bean="Kenya", target_d50_um=400.0, target_tolerance_um=50.0, pixel_scale=10.0
        )
        session_id = session.id
    base = datetime(2026, 7, 20, 12, 0, 0)
    for index in range(3):
        _persist_run(
            session_factory,
            burr_set_id,
            session_id,
            grind_setting=str(5 + index),
            captured_at=base + timedelta(minutes=index),
        )

    controller.resume_session(session_id)

    assert "Kenya" in view.header.summary_label.text()
    assert view.header.calibration_chip.property("calibrated") is True
    assert _line_count(view.psd_chart) == 3
    assert len(view.rail._chips) == 3
    assert view.rail._target == (400.0, 50.0)


def test_no_active_session_reports_instead_of_swallowing_a_dropped_image(view, controller, good_image):
    messages: list[str] = []
    view.status_message.connect(messages.append)

    view.receive_image(good_image)

    assert not view.grind_prompt.isVisible()
    assert messages


# ---------------------------------------------------------------------------
# 6c.6 — MainWindow integration
# ---------------------------------------------------------------------------
class _FakeNewSessionDialog:
    values_to_return: Any = None

    def __init__(self, grinders=None, *, selected_burr_set_id=None, parent=None):
        type(self).grinders_seen = list(grinders or [])

    def exec(self):
        return QDialog.DialogCode.Accepted

    def values(self):
        return type(self).values_to_return


@pytest.fixture()
def window(qtbot, session_factory, data_dir):
    from groundscope.qt.main_window import MainWindow

    widget = MainWindow(session_factory=session_factory)
    qtbot.addWidget(widget)
    widget.resize(1200, 800)
    return widget


def test_new_session_menu_starts_a_session_and_switches_to_session_mode(
    window, session_factory, burr_set_id, monkeypatch
):
    from groundscope.qt import main_window as module
    from groundscope.qt.dialogs.new_session import NewSessionValues
    from groundscope.qt.widgets.mode_switch import SESSION

    _FakeNewSessionDialog.values_to_return = NewSessionValues(
        burr_set_id=burr_set_id,
        bean="Ethiopia",
        target_d50_um=400.0,
        target_tolerance_um=50.0,
        notes="first dial-in",
    )
    monkeypatch.setattr(module, "NewSessionDialog", _FakeNewSessionDialog)

    window._new_session()

    session = window.session_controller.active_session
    assert session is not None
    assert session.bean == "Ethiopia"
    assert session.target_d50_um == 400.0
    assert session.notes == "first dial-in"
    assert window.stack.currentIndex() == SESSION
    assert "Ethiopia" in window.session_view.header.summary_label.text()


def test_new_session_with_a_watch_folder_actually_starts_watching(window, burr_set_id, tmp_path, monkeypatch):
    """Persisting the folder without installing a watcher would leave the header claiming to
    watch a folder nothing is watching."""
    from groundscope.qt import main_window as module
    from groundscope.qt.dialogs.new_session import NewSessionValues

    folder = tmp_path / "airdrop"
    folder.mkdir()
    _FakeNewSessionDialog.values_to_return = NewSessionValues(burr_set_id=burr_set_id, watch_folder=str(folder))
    monkeypatch.setattr(module, "NewSessionDialog", _FakeNewSessionDialog)

    window._new_session()

    assert window.session_controller._watcher is not None
    assert window.session_controller.active_session.watch_folder == str(folder)
    assert window.session_view.header.watch_toggle.isChecked()


def test_new_session_with_an_unusable_watch_folder_leaves_the_toggle_off(window, burr_set_id, tmp_path, monkeypatch):
    from groundscope.qt import main_window as module
    from groundscope.qt.dialogs.new_session import NewSessionValues

    _FakeNewSessionDialog.values_to_return = NewSessionValues(
        burr_set_id=burr_set_id, watch_folder=str(tmp_path / "nope")
    )
    monkeypatch.setattr(module, "NewSessionDialog", _FakeNewSessionDialog)

    window._new_session()

    assert window.session_controller.active_session is not None
    assert window.session_controller._watcher is None
    assert not window.session_view.header.watch_toggle.isChecked()


def test_new_session_hands_the_watch_folder_to_start_session_itself(window, burr_set_id, tmp_path, monkeypatch):
    """7a.1: the folder now rides on ``start_session``; the window no longer has to follow up
    with its own ``enable_watch`` call to undo ``start_session``'s tear-down."""
    from groundscope.qt import main_window as module
    from groundscope.qt.dialogs.new_session import NewSessionValues

    folder = tmp_path / "airdrop"
    folder.mkdir()
    _FakeNewSessionDialog.values_to_return = NewSessionValues(burr_set_id=burr_set_id, watch_folder=str(folder))
    monkeypatch.setattr(module, "NewSessionDialog", _FakeNewSessionDialog)

    real_start = window.session_controller.start_session
    recorded: dict[str, Any] = {}

    def recording_start(*args, **kwargs):
        recorded.update(kwargs)
        return real_start(*args, **kwargs)

    monkeypatch.setattr(window.session_controller, "start_session", recording_start)

    window._new_session()

    assert recorded["watch_folder"] == str(folder)
    assert window.session_controller.is_watching
    assert window.session_controller.active_session.watch_folder == str(folder)


def test_new_session_still_switches_to_session_mode_when_the_watch_fails(window, burr_set_id, tmp_path, monkeypatch):
    """The harm I-3 names: an ``enable_watch`` failure now lands in ``_new_session``'s except
    (the call moved inside ``start_session``), which returns before ``_set_mode(SESSION)`` — a
    live session with the window still showing Library."""
    from groundscope.qt import main_window as module
    from groundscope.qt.dialogs.new_session import NewSessionValues
    from groundscope.qt.widgets.mode_switch import SESSION

    folder = tmp_path / "unreadable"
    folder.mkdir()
    _FakeNewSessionDialog.values_to_return = NewSessionValues(burr_set_id=burr_set_id, watch_folder=str(folder))
    monkeypatch.setattr(module, "NewSessionDialog", _FakeNewSessionDialog)

    def boom(_folder: str) -> None:
        raise PermissionError("Permission denied")

    monkeypatch.setattr(window.session_controller, "enable_watch", boom)

    window._new_session()

    assert window.session_controller.active_session is not None
    assert window.stack.currentIndex() == SESSION
    assert not window.session_controller.is_watching


def test_new_session_with_an_unusable_watch_folder_still_reports_why(window, burr_set_id, tmp_path, monkeypatch):
    """The "Session started" banner must not paper over a watch folder that never started."""
    from groundscope.qt import main_window as module
    from groundscope.qt.dialogs.new_session import NewSessionValues

    _FakeNewSessionDialog.values_to_return = NewSessionValues(
        burr_set_id=burr_set_id, watch_folder=str(tmp_path / "nope")
    )
    monkeypatch.setattr(module, "NewSessionDialog", _FakeNewSessionDialog)

    window._new_session()

    assert "nope" in window.statusBar().currentMessage()


def test_import_shot_in_session_mode_uses_the_cockpit_flow(window, burr_set_id, good_image, monkeypatch):
    from groundscope.qt import main_window as module
    from groundscope.qt.widgets.mode_switch import SESSION

    window.session_controller.start_session(burr_set_id)
    window._set_mode(SESSION)
    monkeypatch.setattr(module.QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (good_image, "")))

    window._import_shot()

    # isHidden(), not isVisible(): the window itself is never shown in these tests, and an
    # unshown ancestor makes every descendant "not visible" regardless of its own state.
    assert not window.session_view.grind_prompt.isHidden()


def test_window_drop_in_session_mode_reaches_the_cockpit(window, burr_set_id, good_image):
    from groundscope.qt.widgets.mode_switch import SESSION

    window.session_controller.start_session(burr_set_id)
    window._set_mode(SESSION)

    window.dropEvent(_drop_event(good_image))

    assert not window.session_view.grind_prompt.isHidden()


def test_import_shot_in_library_mode_switches_to_the_cockpit(window, burr_set_id, good_image, monkeypatch):
    """7b-2.4: the Library workspace loader is gone; an image arriving there goes to the cockpit.

    Replaces ``test_import_shot_in_library_mode_still_loads_into_the_workspace``, which pinned
    the opposite behaviour (spec §2 gives the Session screen sole ownership of image intake).
    """
    from groundscope.qt import main_window as module
    from groundscope.qt.widgets.mode_switch import LIBRARY, SESSION

    window.session_controller.start_session(burr_set_id)
    window._set_mode(LIBRARY)
    monkeypatch.setattr(module.QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (good_image, "")))

    window._import_shot()

    assert window.stack.currentIndex() == SESSION
    assert not window.session_view.grind_prompt.isHidden()


def test_import_shot_with_no_active_session_stays_put_and_says_why(window, good_image, monkeypatch):
    """Nowhere to send it: the user keeps their place in the Library and hears the reason,
    rather than being dropped into an empty cockpit that silently swallowed the image."""
    from groundscope.qt import main_window as module
    from groundscope.qt.widgets.mode_switch import LIBRARY

    window._set_mode(LIBRARY)
    monkeypatch.setattr(module.QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (good_image, "")))

    window._import_shot()

    assert window.stack.currentIndex() == LIBRARY
    assert "No active session" in window.statusBar().currentMessage()


def test_cockpit_status_messages_reach_the_status_bar(window, burr_set_id):
    window.session_controller.start_session(burr_set_id)
    window.session_view.status_message.emit("Session ended")
    assert window.statusBar().currentMessage() == "Session ended"


def test_launch_rule_resume_repopulates_the_cockpit(qtbot, session_factory, data_dir):
    """The launch rule resumes an active session; its runs must be on screen, not just in the DB."""
    from groundscope.qt.main_window import MainWindow
    from groundscope.qt.widgets.mode_switch import SESSION

    with session_scope(session_factory) as db:
        grinder = repository.create_grinder(db, "Niche Zero")
        burr_set = repository.create_burr_set(db, grinder.id, "Mazzer 63mm")
        session = repository.create_session(db, burr_set.id, bean="Kenya", pixel_scale=10.0)
        burr_set_id, session_id = burr_set.id, session.id
    _persist_run(session_factory, burr_set_id, session_id)

    window = MainWindow(session_factory=session_factory)
    qtbot.addWidget(window)

    assert window.stack.currentIndex() == SESSION
    assert "Kenya" in window.session_view.header.summary_label.text()
    assert len(window.session_view.rail._chips) == 1
    assert _line_count(window.session_view.psd_chart) == 1
