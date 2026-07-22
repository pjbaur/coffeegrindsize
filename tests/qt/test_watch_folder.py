"""Phase 4 Qt SessionController watch-folder tests.

Fixtures and calibration constants are duplicated (minimally) from
``tests/qt/test_session_controller.py`` rather than imported, since test modules
are not meant to be import targets for one another.
"""

from __future__ import annotations

import os
import shutil

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from sqlalchemy.orm import Session, sessionmaker

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QThreadPool

from groundscope.data import repository
from groundscope.data.db import session_scope
from groundscope.qt.session_controller import SessionController

# Params that make the two-circle synthetic image detect exactly 2 clusters fast
# (mirrors tests/qt/test_session_controller.py's calibration constants).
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


@pytest.fixture()
def watch_dir(tmp_path):
    path = tmp_path / "watch"
    path.mkdir()
    return path


# ---------------------------------------------------------------------------
# 1. Auto-import: real QFileSystemWatcher end-to-end.
# ---------------------------------------------------------------------------
def test_auto_import_on_new_file(
    qtbot, controller, burr_set_id, watch_dir, synthetic_two_circles_image, session_factory
):
    session = controller.start_session(burr_set_id)
    _calibrate(controller)
    controller.enable_watch(str(watch_dir))

    dest = watch_dir / "shot.png"
    with qtbot.waitSignal(controller.shot_finished, timeout=5000) as blocker:
        synthetic_two_circles_image.save(dest)

    saved = blocker.args[0]
    assert saved.session_id == session.id
    assert saved.n_particles == 2

    with session_scope(session_factory) as session_db:
        runs = repository.session_runs(session_db, session.id)
    assert len(runs) == 1


# ---------------------------------------------------------------------------
# 2. No double-submit: two directoryChanged notifications for the same new file
#    must not result in two submissions. Driven via the slot directly (per the
#    brief's allowance for logic-focused cases) since real OS-level duplicate
#    notifications are not reliably reproducible on demand.
# ---------------------------------------------------------------------------
def test_directory_changed_twice_does_not_double_submit(
    qtbot, controller, burr_set_id, watch_dir, synthetic_two_circles_image, session_factory
):
    session = controller.start_session(burr_set_id)
    _calibrate(controller)
    controller.enable_watch(str(watch_dir))

    dest = watch_dir / "shot.png"
    synthetic_two_circles_image.save(dest)

    started: list[str] = []
    controller.shot_started.connect(started.append)

    # Simulate the OS/editor firing directoryChanged twice for one write.
    controller._on_directory_changed(str(watch_dir))
    controller._on_directory_changed(str(watch_dir))

    with qtbot.waitSignal(controller.shot_finished, timeout=5000):
        pass

    assert started == [str(dest)]  # exactly one submission, not two

    with session_scope(session_factory) as session_db:
        runs = repository.session_runs(session_db, session.id)
    assert len(runs) == 1


# ---------------------------------------------------------------------------
# 3. Backlog present before enable_watch must NOT be bulk-imported.
# ---------------------------------------------------------------------------
def test_backlog_present_before_enable_is_not_imported(
    qtbot, controller, burr_set_id, watch_dir, synthetic_two_circles_image, session_factory
):
    backlog = watch_dir / "backlog.png"
    synthetic_two_circles_image.save(backlog)

    session = controller.start_session(burr_set_id)
    _calibrate(controller)
    controller.enable_watch(str(watch_dir))

    # The backlog file was baselined at enable time, not queued.
    assert str(backlog) in controller._watch_seen

    started: list[str] = []
    controller.shot_started.connect(started.append)

    # Trigger a directory change unrelated to the backlog (an unrelated new file).
    (watch_dir / "note.txt").write_text("hello")
    controller._on_directory_changed(str(watch_dir))

    qtbot.wait(700)  # exceeds the 500ms debounce; nothing should fire

    assert started == []
    with session_scope(session_factory) as session_db:
        runs = repository.session_runs(session_db, session.id)
    assert runs == []


# ---------------------------------------------------------------------------
# 4. Non-image files are ignored.
# ---------------------------------------------------------------------------
def test_non_image_file_produces_no_shot(qtbot, controller, burr_set_id, watch_dir):
    controller.start_session(burr_set_id)
    _calibrate(controller)
    controller.enable_watch(str(watch_dir))

    (watch_dir / "notes.txt").write_text("not an image")

    started: list[str] = []
    controller.shot_started.connect(started.append)

    controller._on_directory_changed(str(watch_dir))
    qtbot.wait(700)

    assert started == []


# ---------------------------------------------------------------------------
# 5. Folder disappears: real QFileSystemWatcher end-to-end.
# ---------------------------------------------------------------------------
def test_watch_folder_lost_when_directory_removed(qtbot, controller, burr_set_id, watch_dir):
    controller.start_session(burr_set_id)
    _calibrate(controller)
    controller.enable_watch(str(watch_dir))

    changed: list = []
    controller.watch_folder_changed.connect(changed.append)

    with qtbot.waitSignal(controller.watch_folder_lost, timeout=5000) as blocker:
        shutil.rmtree(watch_dir)

    assert blocker.args[0] == str(watch_dir)
    assert changed == [None]  # watch_folder_changed(None) accompanies the loss
    assert controller.active_session.watch_folder is None
