"""Phase 3 Qt SessionController + off-thread worker tests."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from sqlalchemy.orm import Session, sessionmaker

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QThread, QThreadPool
from PySide6.QtWidgets import QApplication

from groundscope.core.controller import AnalysisController
from groundscope.core.state import AnalysisParams
from groundscope.data import repository, storage
from groundscope.data.db import session_scope
from groundscope.qt.constants import QUEUED_SHOT_DISCARDED_MARKER
from groundscope.qt.run_lifecycle import load_run
from groundscope.qt.session_controller import AnalysisWorker, SessionController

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


def test_saved_shot_copies_its_image_and_thumbnail_into_app_storage(
    qtbot, controller, burr_set_id, good_image, session_factory
):
    """The shot pipeline is now the only way a run row is created (7b-2.4 retired Save Report).

    These assertions were carried over from the deleted
    ``tests/qt/test_sidebar.py::test_save_report_creates_run_and_assets``, which pinned them on
    the manual Library path: a saved run must own *copies* under the app's storage dirs (the
    source image the user dropped can be moved or deleted afterwards) and must carry the
    derived metric columns the library reads.
    """
    controller.start_session(burr_set_id)
    _calibrate(controller)

    with qtbot.waitSignal(controller.shot_finished, timeout=10000) as blocker:
        controller.submit_shot(good_image)

    saved = blocker.args[0]
    assert Path(saved.image_path).exists()
    assert Path(saved.thumbnail_path).exists()
    assert Path(saved.image_path) != Path(good_image)  # a copy, not the caller's file
    assert Path(saved.image_path).parent == storage.images_dir()
    assert Path(saved.thumbnail_path).parent == storage.thumbnails_dir()
    assert saved.n_particles == 2
    assert saved.d50_um is not None
    assert saved.quality_score is not None
    assert saved.distribution_tag is not None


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


def test_worker_run_guarantees_one_terminal_signal_even_for_an_exotic_base_exception(good_image):
    """8b.2: ``AnalysisWorker.run()`` catches ``Exception``, not ``BaseException``. Without its
    ``finally`` fallback, something exotic escaping ``detect_particles`` (not a plain ``Exception``)
    would emit neither ``finished`` nor ``failed`` — which, through ``SessionController``, means
    ``_busy`` never clears and every subsequently queued shot hangs forever.

    Exercised as a direct, synchronous call to ``run()`` rather than through a real
    ``QThreadPool``: letting a ``BaseException`` actually cross the C++/Python boundary of a
    ``QRunnable`` running on a worker thread is undefined behaviour in PySide6 (observed to abort
    the process outright), which would make this test itself unsafe to run. Calling ``run()``
    directly keeps the exception inside ordinary Python control flow, exactly where the
    ``finally`` guarantee lives.
    """

    class _ExoticFailure(BaseException):
        """Deliberately not an ``Exception`` subclass — the case the existing `except Exception`
        clause cannot catch."""

    def _raise(self):  # noqa: ANN001 - matches the bound-method signature it replaces
        raise _ExoticFailure("something exotic")

    original_detect_particles = AnalysisController.detect_particles
    AnalysisController.detect_particles = _raise
    try:
        worker = AnalysisWorker(good_image, AnalysisParams())
        finished: list[object] = []
        failed: list[str] = []
        worker.signals.finished.connect(finished.append)
        worker.signals.failed.connect(failed.append)

        with pytest.raises(_ExoticFailure):
            worker.run()

        assert failed == ["Worker failed unexpectedly"]
        assert finished == []
    finally:
        AnalysisController.detect_particles = original_detect_particles

    # Not wedged: a fresh worker (what the controller would dispatch next) still gets exactly one
    # terminal signal of its own — the exotic failure above left no shared state (module
    # docstring: each worker owns a fresh AnalysisController) that could carry over and break the
    # next shot. Either outcome is a legitimate detection result; the point is there is exactly
    # one, matching the normal (non-exotic) success/failure paths pinned elsewhere in this file.
    next_worker = AnalysisWorker(good_image, AnalysisParams())
    finished = []
    failed = []
    next_worker.signals.finished.connect(finished.append)
    next_worker.signals.failed.connect(failed.append)
    next_worker.run()
    assert len(finished) + len(failed) == 1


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

    with qtbot.waitSignal(controller.run_changed, timeout=5000):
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

    with qtbot.waitSignal(controller.run_changed, timeout=10000):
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


# ---------------------------------------------------------------------------
# Phase 7a — run-level edits behind the controller
# ---------------------------------------------------------------------------
def _analyze_one(qtbot, controller, image) -> tuple[int, object]:
    """Submit one shot and return its ``(run id, AnalysisState)``.

    The state comes from ``shot_analyzed``; it is the same object the cockpit caches for the
    inspect drawer's overlay, and the only source of cluster geometry the edit methods can act
    on (nothing persists it).
    """
    states: list = []
    controller.shot_analyzed.connect(lambda _run_id, state: states.append(state))
    with qtbot.waitSignal(controller.shot_finished, timeout=10000) as blocker:
        controller.submit_shot(image)
    return blocker.args[0].id, states[-1]


def test_run_level_edits_emit_run_changed_and_never_session_changed(
    qtbot, controller, burr_set_id, good_image, session_factory
):
    """7a.3: a run edit is not a session change.

    The cockpit hangs its *destructive* rail rebuild off ``session_changed`` (it is the only
    signal that means "different runs entirely"), so re-emitting it for a one-run edit took out
    the path-keyed chips of shots still queued or in flight. ``run_changed`` is the narrow
    counterpart; ``session_changed`` now means only "a different session is active, or none".
    """
    controller.start_session(burr_set_id)
    _calibrate(controller)
    run_id, state = _analyze_one(qtbot, controller, good_image)

    changed: list[int] = []
    sessions: list = []
    controller.run_changed.connect(changed.append)
    controller.session_changed.connect(sessions.append)

    controller.exclude_run(run_id)
    controller.include_run(run_id)
    controller.set_run_grind_setting(run_id, "7.5")
    controller.apply_run_edit(run_id, state)
    controller.reanalyze_run(run_id, params_json=None)

    assert changed == [run_id] * 5
    assert sessions == []


def test_include_run_is_the_un_exclude_counterpart(qtbot, controller, burr_set_id, good_image, session_factory):
    """7a.2: the view used to reach past the controller into ``repository.set_run_excluded``
    for this one direction, because no controller method existed for it."""
    session = controller.start_session(burr_set_id)
    _calibrate(controller)
    run_id, _state = _analyze_one(qtbot, controller, good_image)

    controller.exclude_run(run_id)
    with qtbot.waitSignal(controller.run_changed, timeout=5000):
        controller.include_run(run_id)

    with session_scope(session_factory) as session_db:
        assert len(repository.session_runs(session_db, session.id)) == 1  # back in the included set


def test_set_run_grind_setting_persists_the_value(qtbot, controller, burr_set_id, good_image, session_factory):
    controller.start_session(burr_set_id)
    _calibrate(controller)
    run_id, _state = _analyze_one(qtbot, controller, good_image)

    with qtbot.waitSignal(controller.run_changed, timeout=5000):
        controller.set_run_grind_setting(run_id, "coarse-ish")
    assert load_run(session_factory, run_id).grind_setting == "coarse-ish"

    with qtbot.waitSignal(controller.run_changed, timeout=5000):
        controller.set_run_grind_setting(run_id, None)
    assert load_run(session_factory, run_id).grind_setting is None


def test_erase_then_apply_run_edit_persists_metrics_and_marks_the_run_edited(
    qtbot, controller, burr_set_id, good_image, session_factory
):
    """7a.6: the edit itself is not storable (no cluster geometry is persisted), so the row
    records *that* it was edited — otherwise a later Re-analyze silently reverts it."""
    controller.start_session(burr_set_id)
    _calibrate(controller)
    run_id, state = _analyze_one(qtbot, controller, good_image)
    assert load_run(session_factory, run_id).edited is False

    erased = controller.erase_in_circle(state, 25.0, 25.0, 12.0)  # one of the two synthetic circles
    assert erased == 1

    with qtbot.waitSignal(controller.run_changed, timeout=5000):
        controller.apply_run_edit(run_id, state)

    reloaded = load_run(session_factory, run_id)
    assert reloaded.n_particles == 1
    assert reloaded.edited is True


def test_reanalyze_run_clears_the_edited_marker(qtbot, controller, burr_set_id, good_image, session_factory):
    """A re-analysis recomputes from the stored image, superseding the manual edit."""
    controller.start_session(burr_set_id)
    _calibrate(controller)
    run_id, state = _analyze_one(qtbot, controller, good_image)
    controller.erase_in_circle(state, 25.0, 25.0, 12.0)
    controller.apply_run_edit(run_id, state)
    assert load_run(session_factory, run_id).edited is True

    with qtbot.waitSignal(controller.run_changed, timeout=10000):
        controller.reanalyze_run(run_id, params_json=dict(_CALIBRATION_PARAMS))

    reloaded = load_run(session_factory, run_id)
    assert reloaded.edited is False
    assert reloaded.n_particles == 2  # the erase is gone, as the cleared marker says


def test_redetect_in_region_narrows_the_state_without_touching_the_db(
    qtbot, controller, burr_set_id, good_image, session_factory
):
    """7a.2: detection sits behind the controller, but persisting stays a separate, explicit
    step — the erase path only writes when it actually removed something.

    ``points`` is the viewer's list of ``(x, y)`` image coordinates, the same shape
    ``QtAnalysisController.set_region_polygon`` takes; the session view used to try to unpack it
    into two values, which raised for every real (>= 3 point) selection.
    """
    controller.start_session(burr_set_id)
    _calibrate(controller)
    run_id, state = _analyze_one(qtbot, controller, good_image)

    # A box around the circle at (25, 25); the one at (75, 75) falls outside it.
    controller.redetect_in_region(state, [(10.0, 10.0), (45.0, 10.0), (45.0, 45.0), (10.0, 45.0)])

    assert state.nclusters == 1
    assert load_run(session_factory, run_id).n_particles == 2  # nothing persisted yet
    assert load_run(session_factory, run_id).edited is False


def test_apply_run_edit_with_every_cluster_erased_persists_an_empty_run(
    qtbot, controller, burr_set_id, good_image, session_factory
):
    """Erasing everything is a legitimate (if drastic) edit, not an error.

    ``compute_distribution_metrics`` answers a zero-cluster state with n=0 and NaN percentiles
    rather than raising, and ``psd_snapshot`` documents that it returns None instead of raising,
    so the row ends up honestly empty — and still marked ``edited``, which is what says the
    emptiness was the user's doing rather than a failed detection.
    """
    controller.start_session(burr_set_id)
    _calibrate(controller)
    run_id, state = _analyze_one(qtbot, controller, good_image)
    controller.erase_in_circle(state, 25.0, 25.0, 200.0)  # wide enough to catch both circles
    assert state.nclusters == 0

    with qtbot.waitSignal(controller.run_changed, timeout=5000):
        controller.apply_run_edit(run_id, state)

    reloaded = load_run(session_factory, run_id)
    assert reloaded.n_particles == 0
    assert reloaded.d50_um is None
    assert reloaded.psd_json is None
    assert reloaded.edited is True


def test_reanalyze_run_emits_shot_analyzed_with_the_fresh_state(qtbot, controller, burr_set_id, good_image):
    """7a.5: re-analysis produces exactly the geometry the overlay/tool cache wants, so it
    announces it the same way the shot path does. Still non-terminal: no shot was queued here."""
    controller.start_session(burr_set_id)
    _calibrate(controller)
    run_id, _state = _analyze_one(qtbot, controller, good_image)

    terminal: list = []
    controller.shot_finished.connect(terminal.append)
    controller.shot_failed.connect(lambda *args: terminal.append(args))

    with qtbot.waitSignal(controller.shot_analyzed, timeout=10000) as blocker:
        controller.reanalyze_run(run_id, params_json=dict(_CALIBRATION_PARAMS))

    emitted_id, state = blocker.args
    assert emitted_id == run_id
    assert state.nclusters == 2
    assert terminal == []  # shot_analyzed stays a non-terminal companion


@pytest.mark.qt_no_exception_capture  # the raise below is the point of the test, not a failure
def test_a_raising_shot_analyzed_consumer_cannot_cost_reanalyze_its_run_changed(
    qtbot, controller, burr_set_id, good_image
):
    """The guarded-emit pattern from the shot path applies here too."""
    controller.start_session(burr_set_id)
    _calibrate(controller)
    run_id, _state = _analyze_one(qtbot, controller, good_image)

    def boom(_run_id, _state):
        raise RuntimeError("consumer exploded")

    controller.shot_analyzed.connect(boom)
    changed: list[int] = []
    controller.run_changed.connect(changed.append)

    controller.reanalyze_run(run_id, params_json=dict(_CALIBRATION_PARAMS))

    assert changed == [run_id]


# ---------------------------------------------------------------------------
# Phase 7a — structured discard information
# ---------------------------------------------------------------------------
def test_shots_discarded_carries_the_paths_and_the_cause_structurally(qtbot, controller, burr_set_id):
    """7a.4: the aggregate cause arrives as data, not as ``reason.split(";")[0]``.

    The per-path ``shot_failed`` keeps firing alongside it — one terminal signal per queued
    shot is what queue-depth accounting counts on.
    """
    controller.start_session(burr_set_id)
    _calibrate(controller)
    controller._busy = True  # so the submissions below queue rather than dispatch
    for path in ("a.png", "b.png", "c.png"):
        controller._queue.append(path)
        controller.shot_queued.emit(path)

    bursts: list[tuple[list[str], str]] = []
    failed: list[str] = []
    controller.shots_discarded.connect(lambda paths, cause: bursts.append((list(paths), cause)))
    controller.shot_failed.connect(lambda path, _reason: failed.append(path))

    controller.end_session()

    assert bursts == [(["a.png", "b.png", "c.png"], "Session ended")]
    assert failed == ["a.png", "b.png", "c.png"]


@pytest.mark.qt_no_exception_capture  # the raise below is the point of the test, not a failure
def test_a_raising_shots_discarded_consumer_cannot_abort_the_session_transition(qtbot, controller, burr_set_id):
    """``shots_discarded`` runs consumer code from inside ``_discard_queued``, which lifecycle
    methods call *before* reassigning ``_active`` — an escaping raise would leave ``end_session``
    half-done, with ``_active`` still pointing at the session the caller believes has ended.

    Pins the invariant, not the guard: like the ``shot_analyzed`` sibling, PySide6 may absorb the
    raise inside ``emit()`` on its own, so what matters is that the transition completes.
    """
    controller.start_session(burr_set_id)
    _calibrate(controller)
    controller._busy = True
    controller._queue.append("a.png")
    controller.shot_queued.emit("a.png")

    def boom(_paths, _cause):
        raise RuntimeError("consumer exploded")

    controller.shots_discarded.connect(boom)

    controller.end_session()

    assert controller.active_session is None


def test_no_discard_signal_when_the_queue_was_already_empty(qtbot, controller, burr_set_id):
    controller.start_session(burr_set_id)
    bursts: list = []
    controller.shots_discarded.connect(lambda paths, cause: bursts.append((paths, cause)))

    controller.end_session()

    assert bursts == []


# ---------------------------------------------------------------------------
# Phase 7a — start_session(watch_folder=...) matches resume_session
# ---------------------------------------------------------------------------
def test_start_session_with_a_watch_folder_actually_watches_it(qtbot, controller, burr_set_id, tmp_path):
    """7a.1: start_session persisted the folder and then tore the watcher down, so the header
    read the row and announced it was watching a folder nothing was watching."""
    folder = tmp_path / "airdrop"
    folder.mkdir()

    with qtbot.waitSignal(controller.watch_folder_changed, timeout=2000) as blocker:
        controller.start_session(burr_set_id, watch_folder=str(folder))

    assert blocker.args == [str(folder)]
    assert controller.is_watching
    assert controller.active_session.watch_folder == str(folder)


def test_start_session_with_a_missing_watch_folder_reports_it_instead_of_watching(
    qtbot, controller, burr_set_id, tmp_path
):
    """Same shape as resume_session's not-mounted-yet branch: report, keep the setting, retry later."""
    missing = str(tmp_path / "not-mounted-yet")

    with qtbot.waitSignal(controller.watch_folder_lost, timeout=2000) as blocker:
        controller.start_session(burr_set_id, watch_folder=missing)

    assert blocker.args == [missing]
    assert not controller.is_watching
    assert controller.active_session.watch_folder == missing


def test_start_session_survives_an_enable_watch_failure(qtbot, controller, burr_set_id, tmp_path, monkeypatch):
    """``is_dir()`` is not a guarantee, and the failure must stay inside the transition.

    ``enable_watch`` still reaches ``iterdir()`` (``PermissionError`` on an unreadable directory)
    and ``update_session``, and the directory can vanish between the check and the call. Now that
    the call happens *inside* ``start_session``, letting it escape would abort the caller partway
    through a session that has already been created and announced — the window would report the
    error and stay in Library mode with a live session behind it.
    """
    folder = tmp_path / "unreadable"
    folder.mkdir()

    def boom(_folder: str) -> None:
        raise PermissionError("Permission denied")

    monkeypatch.setattr(controller, "enable_watch", boom)

    with qtbot.waitSignal(controller.watch_folder_lost, timeout=2000) as blocker:
        session = controller.start_session(burr_set_id, watch_folder=str(folder))

    assert blocker.args == [str(folder)]
    assert session is controller.active_session  # the transition completed rather than unwinding
    assert not controller.is_watching


def test_starting_a_session_without_a_watch_folder_stops_any_previous_watch(
    qtbot, controller, burr_set_id, second_burr_set_id, tmp_path
):
    folder = tmp_path / "airdrop"
    folder.mkdir()
    controller.start_session(burr_set_id, watch_folder=str(folder))
    assert controller.is_watching

    controller.start_session(second_burr_set_id)

    assert not controller.is_watching
