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


def test_reanalyze_run_ignores_calibration_overrides(qtbot, controller, burr_set_id, good_image, session_factory):
    controller.start_session(burr_set_id)
    _calibrate(controller)

    with qtbot.waitSignal(controller.shot_finished, timeout=10000) as blocker:
        controller.submit_shot(good_image)
    saved = blocker.args[0]

    # A per-run override must not clobber the session's calibration. Applying
    # pixel_scale=1.0 would inflate d50 ~10x; threshold=5.0 would find 0 particles.
    override = {**_CALIBRATION_PARAMS, "pixel_scale": 1.0, "threshold": 5.0}
    with qtbot.waitSignal(controller.session_changed, timeout=10000):
        controller.reanalyze_run(saved.id, params_json=override)

    reloaded = load_run(session_factory, saved.id)
    assert reloaded.n_particles == 2
    assert reloaded.d50_um == pytest.approx(saved.d50_um)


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
    qtbot, controller, burr_set_id, second_burr_set_id, good_image, session_factory
):
    """Switching sessions mid-flight must not re-attribute the in-flight shot."""
    session_a = controller.start_session(burr_set_id)
    _calibrate(controller)
    controller.submit_shot(good_image)

    # Switch to a different session (and burr set) while the shot is still running.
    # The queued slot cannot run until the event loop spins below, so this is
    # deterministic rather than timing-dependent.
    session_b = controller.start_session(second_burr_set_id)
    assert session_b.id != session_a.id

    with qtbot.waitSignal(controller.shot_finished, timeout=10000) as blocker:
        pass

    saved = blocker.args[0]
    assert saved.session_id == session_a.id
    assert saved.burr_set_id == burr_set_id

    with session_scope(session_factory) as session_db:
        assert len(repository.session_runs(session_db, session_a.id)) == 1
        assert repository.session_runs(session_db, session_b.id) == []


def test_end_session_clears_queue_and_inflight_shot_keeps_its_session(
    qtbot, controller, burr_set_id, good_image, second_good_image, session_factory
):
    session = controller.start_session(burr_set_id)
    _calibrate(controller)
    controller.submit_shot(good_image)  # in flight
    controller.submit_shot(second_good_image)  # queued
    assert controller._queue == [second_good_image]

    controller.end_session()
    # Queued shots are dropped rather than dispatched with _params=None.
    assert controller._queue == []

    # The in-flight shot still completes, attributed to its dispatch-time session.
    with qtbot.waitSignal(controller.shot_finished, timeout=10000) as blocker:
        pass
    assert blocker.args[0].session_id == session.id
    assert controller._busy is False

    with session_scope(session_factory) as session_db:
        runs = repository.session_runs(session_db, session.id)
    assert len(runs) == 1  # the queued shot never ran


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
