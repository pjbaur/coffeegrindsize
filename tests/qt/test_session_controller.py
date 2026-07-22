"""Phase 3 Qt SessionController + off-thread worker tests."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from sqlalchemy.orm import Session, sessionmaker

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QThread, QThreadPool
from PySide6.QtWidgets import QApplication

from groundscope.data import repository
from groundscope.data.db import session_scope
from groundscope.qt.constants import QUEUED_SHOT_DISCARDED_MARKER
from groundscope.qt.run_lifecycle import load_run
from groundscope.qt.session_controller import SessionController

# Params that make the two-circle synthetic image detect exactly 2 clusters fast
# (mirrors tests/core/test_controller.py::test_full_pipeline_two_circles).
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


@pytest.fixture()
def burr_set_id(session_factory: sessionmaker[Session]) -> int:
    with session_scope(session_factory) as session:
        grinder = repository.create_grinder(session, "Niche Zero")
        burr_set = repository.create_burr_set(session, grinder.id, "Mazzer 63mm")
        return burr_set.id


@pytest.fixture()
def second_burr_set_id(session_factory: sessionmaker[Session]) -> int:
    with session_scope(session_factory) as session:
        grinder = repository.create_grinder(session, "Comandante C40")
        burr_set = repository.create_burr_set(session, grinder.id, "Red Clix")
        return burr_set.id


@pytest.fixture()
def good_image(tmp_path, synthetic_two_circles_image):
    path = tmp_path / "shot.png"
    synthetic_two_circles_image.save(path)
    return str(path)


@pytest.fixture()
def second_good_image(tmp_path, synthetic_two_circles_image):
    path = tmp_path / "shot2.png"
    synthetic_two_circles_image.save(path)
    return str(path)


@pytest.fixture()
def garbage_image(tmp_path):
    path = tmp_path / "broken.png"
    path.write_bytes(b"not a real image, will fail to open")
    return str(path)


@pytest.fixture()
def controller(session_factory, data_dir):
    # data_dir sets GROUNDSCOPE_DATA_DIR so copy_image_into_storage lands in tmp.
    thread_pool = QThreadPool()
    thread_pool.setMaxThreadCount(1)
    return SessionController(session_factory=session_factory, thread_pool=thread_pool)


def _calibrate(ctrl: SessionController) -> None:
    ctrl.recalibrate(
        pixel_scale=_CALIBRATION_PIXEL_SCALE,
        threshold=_CALIBRATION_THRESHOLD,
        params_json=dict(_CALIBRATION_PARAMS),
    )


def test_happy_path_persists_run_with_psd(qtbot, controller, burr_set_id, good_image, session_factory):
    session = controller.start_session(burr_set_id)
    _calibrate(controller)

    with qtbot.waitSignal(controller.shot_finished, timeout=10000) as blocker:
        controller.submit_shot(good_image)

    saved = blocker.args[0]
    assert saved.session_id == session.id
    assert saved.n_particles == 2

    reloaded = load_run(session_factory, saved.id)
    assert reloaded.session_id == session.id
    assert reloaded.psd_json is not None
    assert reloaded.d50_um is not None
    assert reloaded.d50_um == saved.d50_um


def test_failure_does_not_block_queue(qtbot, controller, burr_set_id, garbage_image, good_image):
    controller.start_session(burr_set_id)
    _calibrate(controller)

    with qtbot.waitSignal(controller.shot_failed, timeout=10000) as fail_blocker:
        controller.submit_shot(garbage_image)
    assert fail_blocker.args[0] == garbage_image
    assert fail_blocker.args[1]  # non-empty error message
    assert controller._busy is False

    # A subsequent good shot still completes — the failed shot did not wedge the queue.
    with qtbot.waitSignal(controller.shot_finished, timeout=10000) as ok_blocker:
        controller.submit_shot(good_image)
    assert ok_blocker.args[0].n_particles == 2


def test_no_particles_reports_failure(qtbot, controller, burr_set_id, tmp_path, synthetic_white_image):
    white = tmp_path / "white.png"
    synthetic_white_image.save(white)
    controller.start_session(burr_set_id)
    _calibrate(controller)

    with qtbot.waitSignal(controller.shot_failed, timeout=10000) as blocker:
        controller.submit_shot(str(white))
    assert blocker.args[0] == str(white)
    assert controller._busy is False


def test_queueing_second_shot_emits_shot_queued(
    qtbot, controller, burr_set_id, good_image, second_good_image, session_factory
):
    session = controller.start_session(burr_set_id)
    _calibrate(controller)

    finished: list = []
    controller.shot_finished.connect(finished.append)

    with qtbot.waitSignal(controller.shot_queued, timeout=10000) as blocker:
        controller.submit_shot(good_image)
        controller.submit_shot(second_good_image)
    assert blocker.args[0] == second_good_image

    qtbot.waitUntil(lambda: len(finished) == 2, timeout=15000)
    assert controller._busy is False

    with session_scope(session_factory) as session_db:
        runs = repository.session_runs(session_db, session.id)
    assert len(runs) == 2


def test_uncalibrated_session_gates_shot(qtbot, controller, burr_set_id, good_image, session_factory):
    session = controller.start_session(burr_set_id)
    # No calibration → _pixel_scale is None.
    assert controller._pixel_scale is None

    with qtbot.waitSignal(controller.needs_calibration, timeout=5000) as blocker:
        controller.submit_shot(good_image)
    assert blocker.args[0] == good_image

    # Nothing enqueued, nothing running, nothing persisted.
    assert controller._busy is False
    assert controller._queue == []
    with session_scope(session_factory) as session_db:
        runs = repository.session_runs(session_db, session.id)
    assert runs == []


def test_submit_without_active_session_raises(controller, good_image):
    with pytest.raises(RuntimeError):
        controller.submit_shot(good_image)


def test_exclude_run_marks_excluded(qtbot, controller, burr_set_id, good_image, session_factory):
    session = controller.start_session(burr_set_id)
    _calibrate(controller)

    with qtbot.waitSignal(controller.shot_finished, timeout=10000) as blocker:
        controller.submit_shot(good_image)
    run_id = blocker.args[0].id

    with qtbot.waitSignal(controller.session_changed, timeout=5000):
        controller.exclude_run(run_id)

    with session_scope(session_factory) as session_db:
        active = repository.session_runs(session_db, session.id)
        with_excluded = repository.session_runs(session_db, session.id, include_excluded=True)
    assert active == []
    assert len(with_excluded) == 1


def test_reanalyze_run_updates_metrics(qtbot, controller, burr_set_id, good_image, session_factory):
    controller.start_session(burr_set_id)
    _calibrate(controller)

    with qtbot.waitSignal(controller.shot_finished, timeout=10000) as blocker:
        controller.submit_shot(good_image)
    run_id = blocker.args[0].id

    with qtbot.waitSignal(controller.session_changed, timeout=10000):
        controller.reanalyze_run(run_id, params_json=dict(_CALIBRATION_PARAMS))

    reloaded = load_run(session_factory, run_id)
    assert reloaded.params_json == dict(_CALIBRATION_PARAMS)
    assert reloaded.n_particles == 2
    assert reloaded.psd_json is not None


def test_reanalyze_run_rejects_calibration_overrides(qtbot, controller, burr_set_id, good_image, session_factory):
    """Calibration is session-level: a per-run override must be rejected, not dropped.

    Dropping it silently would persist a params_json that contradicts the metrics
    actually computed.
    """
    controller.start_session(burr_set_id)
    _calibrate(controller)

    with qtbot.waitSignal(controller.shot_finished, timeout=10000) as blocker:
        controller.submit_shot(good_image)
    saved = blocker.args[0]

    override = {**_CALIBRATION_PARAMS, "pixel_scale": 1.0, "threshold": 5.0}
    with pytest.raises(ValueError, match="pixel_scale"):
        controller.reanalyze_run(saved.id, params_json=override)

    # Rejected before any analysis or write — the stored run is untouched.
    reloaded = load_run(session_factory, saved.id)
    assert reloaded.n_particles == saved.n_particles
    assert reloaded.d50_um == pytest.approx(saved.d50_um)
    assert reloaded.params_json is None


def test_shot_started_fires_and_grind_setting_is_persisted(qtbot, controller, burr_set_id, good_image, session_factory):
    controller.start_session(burr_set_id)
    _calibrate(controller)
    controller.set_grind_setting("4.5")

    started: list[str] = []
    controller.shot_started.connect(started.append)

    with qtbot.waitSignal(controller.shot_finished, timeout=10000) as blocker:
        controller.submit_shot(good_image)

    assert started == [good_image]
    assert blocker.args[0].grind_setting == "4.5"
    assert load_run(session_factory, blocker.args[0].id).grind_setting == "4.5"


def test_grind_setting_is_captured_at_dispatch(qtbot, controller, burr_set_id, good_image):
    controller.start_session(burr_set_id)
    _calibrate(controller)
    controller.set_grind_setting("dispatch-time")

    controller.submit_shot(good_image)
    # Changing the pending setting after dispatch must not affect the in-flight shot.
    controller.set_grind_setting("changed-later")

    with qtbot.waitSignal(controller.shot_finished, timeout=10000) as blocker:
        pass
    assert blocker.args[0].grind_setting == "dispatch-time"


def test_shot_is_saved_under_its_dispatch_session_not_the_current_one(
    qtbot, controller, burr_set_id, second_burr_set_id, good_image, second_good_image, session_factory
):
    """Switching sessions must not re-attribute either the in-flight or the queued shot."""
    session_a = controller.start_session(burr_set_id)
    _calibrate(controller)
    controller.submit_shot(good_image)  # in flight under A
    controller.submit_shot(second_good_image)  # queued under A

    discarded: list[str] = []
    controller.shot_failed.connect(lambda path, _msg: discarded.append(path))

    # Switch to a different session (and burr set) while the first shot is still
    # running. The queued slot cannot run until the event loop spins below, so this
    # is deterministic rather than timing-dependent.
    session_b = controller.start_session(second_burr_set_id)
    assert session_b.id != session_a.id

    # A's queued shot is abandoned, not dispatched under B.
    assert controller._queue == []
    assert discarded == [second_good_image]

    with qtbot.waitSignal(controller.shot_finished, timeout=10000) as blocker:
        pass

    saved = blocker.args[0]
    assert saved.session_id == session_a.id
    assert saved.burr_set_id == burr_set_id

    with session_scope(session_factory) as session_db:
        assert len(repository.session_runs(session_db, session_a.id)) == 1
        assert repository.session_runs(session_db, session_b.id) == []


def test_resume_session_discards_the_previous_sessions_queue(
    qtbot, controller, burr_set_id, good_image, second_good_image, session_factory
):
    """resume_session is the single-action route into the swapped-session hazard."""
    session_b = controller.start_session(burr_set_id)
    _calibrate(controller)
    session_a = controller.start_session(burr_set_id)
    _calibrate(controller)

    controller.submit_shot(good_image)  # in flight under A
    controller.submit_shot(second_good_image)  # queued under A

    discarded: list[str] = []
    controller.shot_failed.connect(lambda path, _msg: discarded.append(path))

    controller.resume_session(session_b.id)
    assert controller._queue == []
    assert discarded == [second_good_image]

    with qtbot.waitSignal(controller.shot_finished, timeout=10000) as blocker:
        pass
    assert blocker.args[0].session_id == session_a.id

    with session_scope(session_factory) as session_db:
        assert repository.session_runs(session_db, session_b.id) == []


def test_end_session_clears_queue_and_inflight_shot_keeps_its_session(
    qtbot, controller, burr_set_id, good_image, second_good_image, session_factory
):
    session = controller.start_session(burr_set_id)
    _calibrate(controller)
    controller.submit_shot(good_image)  # in flight
    controller.submit_shot(second_good_image)  # queued
    assert controller._queue == [second_good_image]

    discarded: list[tuple[str, str]] = []
    controller.shot_failed.connect(lambda path, msg: discarded.append((path, msg)))

    controller.end_session()
    # Queued shots are dropped rather than dispatched with _params=None, and each
    # dropped shot still gets a terminal signal so queue-depth accounting balances.
    assert controller._queue == []
    assert discarded == [(second_good_image, "Session ended; queued shot discarded")]

    # The in-flight shot still completes, attributed to its dispatch-time session.
    with qtbot.waitSignal(controller.shot_finished, timeout=10000) as blocker:
        pass
    assert blocker.args[0].session_id == session.id
    assert controller._busy is False

    with session_scope(session_factory) as session_db:
        runs = repository.session_runs(session_db, session.id)
    assert len(runs) == 1  # the queued shot never ran


def test_discard_reasons_carry_the_shared_marker_the_rail_classifies_on(
    qtbot, controller, burr_set_id, second_burr_set_id, good_image, second_good_image
):
    """Every discard reason must contain ``QUEUED_SHOT_DISCARDED_MARKER``.

    ``ShotRail.mark_failed`` renders a chip as muted ``discarded`` rather than alarming
    ``error`` purely by substring-matching that constant. Asserting on the constant (not on
    a re-typed literal) is what keeps producer and consumer from drifting apart.
    """
    controller.start_session(burr_set_id)
    _calibrate(controller)

    reasons: list[str] = []
    controller.shot_failed.connect(lambda _path, reason: reasons.append(reason))

    # 1. Session ended while a shot was queued.
    controller.submit_shot(good_image)  # in flight
    controller.submit_shot(second_good_image)  # queued
    controller.end_session()
    with qtbot.waitSignal(controller.shot_finished, timeout=10000):
        pass

    # 2. Session switched while a shot was queued.
    controller.start_session(burr_set_id)
    _calibrate(controller)
    controller.submit_shot(good_image)
    controller.submit_shot(second_good_image)
    controller.start_session(second_burr_set_id)
    with qtbot.waitSignal(controller.shot_finished, timeout=10000):
        pass

    assert len(reasons) == 2
    assert all(QUEUED_SHOT_DISCARDED_MARKER in reason for reason in reasons)
    # The distinct prefixes survive: they are what tells the two cases apart.
    assert reasons[0].startswith("Session ended;")
    assert reasons[1].startswith("Session changed;")


def test_defensive_start_next_discard_reason_carries_the_marker(controller, burr_set_id, good_image):
    """The third (defensive, normally unreachable) discard path uses the constant too."""
    controller.start_session(burr_set_id)
    _calibrate(controller)
    controller._queue.append(good_image)
    controller._params = None  # force _start_next's defensive drop

    reasons: list[str] = []
    controller.shot_failed.connect(lambda _path, reason: reasons.append(reason))
    controller._start_next()

    assert reasons == [f"No calibrated session; {QUEUED_SHOT_DISCARDED_MARKER}"]


@pytest.mark.qt_no_exception_capture  # the raise below is the point of the test, not a failure
def test_a_raising_shot_analyzed_consumer_cannot_cost_the_terminal_signal(
    qtbot, controller, burr_set_id, good_image, second_good_image
):
    """``shot_analyzed`` is the only place consumer code runs ahead of a terminal signal.

    This pins the *invariant*, not the mechanism that currently provides it. On PySide6 6.11 a
    raising slot is absorbed inside ``emit()`` and never reaches the controller's ``except``, so
    the guard there is presently dead code and this test would pass without it. That is exactly
    why the assertion is written against observable behaviour: if a future PySide6 propagates out
    of ``emit()`` instead, this test keeps holding the line and the guard starts earning its keep.
    """
    controller.start_session(burr_set_id)
    _calibrate(controller)

    # Records before raising, so the test cannot pass for the wrong reason (a consumer that was
    # never actually invoked would trivially "not cost the terminal signal").
    ran: list[int] = []

    def exploding_consumer(run_id: int, _state: object) -> None:
        ran.append(run_id)
        raise ZeroDivisionError("consumer boom")

    controller.shot_analyzed.connect(exploding_consumer)

    with qtbot.waitSignal(controller.shot_finished, timeout=10000) as blocker:
        controller.submit_shot(good_image)

    assert ran  # the consumer really ran and really raised
    assert blocker.args[0].n_particles == 2  # terminal signal still carried a real run
    assert controller._busy is False

    # And the queue is not wedged: the next shot still runs to completion.
    with qtbot.waitSignal(controller.shot_finished, timeout=10000) as next_blocker:
        controller.submit_shot(second_good_image)
    assert next_blocker.args[0].n_particles == 2


def test_every_queued_shot_gets_exactly_one_terminal_signal(
    qtbot, controller, burr_set_id, good_image, second_good_image
):
    """Phase 5/6 track queue depth as shot_queued +1, terminal -1; it must balance."""
    controller.start_session(burr_set_id)
    _calibrate(controller)

    queued: list[str] = []
    terminal: list[str] = []
    controller.shot_queued.connect(queued.append)
    controller.shot_failed.connect(lambda path, _msg: terminal.append(path))
    controller.shot_finished.connect(lambda _saved: terminal.append("finished"))

    controller.submit_shot(good_image)  # dispatched immediately, never queued
    controller.submit_shot(second_good_image)  # queued
    assert queued == [second_good_image]

    controller.end_session()
    # The queued shot got its terminal signal instead of hanging pending forever.
    assert terminal == [second_good_image]

    with qtbot.waitSignal(controller.shot_finished, timeout=10000):
        pass
    assert terminal == [second_good_image, "finished"]
    assert controller._busy is False


def test_db_write_runs_on_the_main_thread(qtbot, controller, burr_set_id, good_image, monkeypatch):
    """Pin the load-bearing invariant: save_current_run must not run on a worker thread.

    Asserted at the DB call itself rather than inside a ``shot_finished`` slot: if
    ``_on_shot_finished`` ever ran on the pool thread, re-emitting ``shot_finished``
    would be queued back to the main thread and a slot-side check would pass anyway.
    """
    from groundscope.qt import session_controller as sc

    real_save = sc.save_current_run
    recorded: dict[str, object] = {}

    def recording_save(*args, **kwargs):
        recorded["thread"] = QThread.currentThread()
        return real_save(*args, **kwargs)

    monkeypatch.setattr(sc, "save_current_run", recording_save)

    controller.start_session(burr_set_id)
    _calibrate(controller)
    with qtbot.waitSignal(controller.shot_finished, timeout=10000):
        controller.submit_shot(good_image)

    assert recorded["thread"] is QApplication.instance().thread()


def test_failed_shot_is_not_marked_processed(qtbot, controller, burr_set_id, garbage_image, good_image):
    """_processed is the Phase 4 watch-folder dedup set; a failure must stay retryable."""
    controller.start_session(burr_set_id)
    _calibrate(controller)

    with qtbot.waitSignal(controller.shot_failed, timeout=10000):
        controller.submit_shot(garbage_image)
    assert garbage_image not in controller._processed

    with qtbot.waitSignal(controller.shot_finished, timeout=10000):
        controller.submit_shot(good_image)
    assert good_image in controller._processed


def test_resume_session_restores_calibration(qtbot, controller, burr_set_id, good_image, session_factory):
    session = controller.start_session(burr_set_id)
    _calibrate(controller)
    controller.end_session()

    resumed = controller.resume_session(session.id)
    assert resumed.id == session.id
    assert controller._pixel_scale == _CALIBRATION_PIXEL_SCALE

    # Resumed session is calibrated → a shot runs without a needs_calibration gate.
    with qtbot.waitSignal(controller.shot_finished, timeout=10000) as blocker:
        controller.submit_shot(good_image)
    assert blocker.args[0].session_id == session.id
