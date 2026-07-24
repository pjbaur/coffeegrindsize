"""Phase 8b.1: deleting a run/session/burr set/grinder also removes its stored asset files.

``run_lifecycle`` is Qt-free (DB + filesystem only), so these tests exercise it directly rather
than through ``MainWindow`` — no ``QMessageBox`` confirmation to stub, no ``QApplication`` needed.
Every test uses the ``data_dir`` fixture so storage never touches the real app-data dir; runs are
seeded with *real* copied-in files (via ``storage.copy_image_into_storage``/``make_thumbnail``),
unlike ``test_library.py``'s fake ``/nonexistent/shot.png`` paths, since the point here is
verifying files actually disappear.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy.orm import Session, sessionmaker

from groundscope.data import repository, storage
from groundscope.data.db import session_scope
from groundscope.qt import run_lifecycle


@pytest.fixture()
def grinder_and_burr_set(session_factory: sessionmaker[Session]) -> tuple[int, int]:
    with session_scope(session_factory) as db:
        grinder = repository.create_grinder(db, "Niche Zero")
        burr_set = repository.create_burr_set(db, grinder.id, "Mazzer 63mm")
        return grinder.id, burr_set.id


def _seed_run(
    session_factory: sessionmaker[Session],
    burr_set_id: int,
    session_id: int | None,
    tmp_path: Path,
    *,
    name: str = "shot.png",
) -> tuple[int, Path, Path]:
    """Seed a run whose ``image_path``/``thumbnail_path`` point at real files in storage."""
    src = tmp_path / name
    Image.new("RGB", (8, 8), (255, 255, 255)).save(src)
    image = storage.copy_image_into_storage(src)
    thumb = storage.make_thumbnail(image)
    with session_scope(session_factory) as db:
        run = repository.create_run(
            db,
            burr_set_id=burr_set_id,
            image_path=str(image),
            thumbnail_path=str(thumb),
            session_id=session_id,
        )
        return run.id, image, thumb


# ---------------------------------------------------------------------------
# delete_run_and_assets
# ---------------------------------------------------------------------------
def test_delete_run_and_assets_removes_the_row_and_both_files(
    session_factory, data_dir, grinder_and_burr_set, tmp_path
):
    _grinder_id, burr_set_id = grinder_and_burr_set
    run_id, image, thumb = _seed_run(session_factory, burr_set_id, None, tmp_path)

    run_lifecycle.delete_run_and_assets(session_factory, run_id)

    with session_scope(session_factory) as db:
        assert repository.get_run(db, run_id) is None
    assert not image.exists()
    assert not thumb.exists()


def test_delete_run_and_assets_leaves_a_sibling_runs_files_alone(
    session_factory, data_dir, grinder_and_burr_set, tmp_path
):
    _grinder_id, burr_set_id = grinder_and_burr_set
    run_id, image, thumb = _seed_run(session_factory, burr_set_id, None, tmp_path, name="a.png")
    _sibling_id, sibling_image, sibling_thumb = _seed_run(session_factory, burr_set_id, None, tmp_path, name="b.png")

    run_lifecycle.delete_run_and_assets(session_factory, run_id)

    assert not image.exists()
    assert not thumb.exists()
    assert sibling_image.exists()
    assert sibling_thumb.exists()


def test_delete_run_and_assets_missing_run_raises_and_touches_no_files(
    session_factory, data_dir, grinder_and_burr_set, tmp_path
):
    _grinder_id, burr_set_id = grinder_and_burr_set
    _run_id, image, thumb = _seed_run(session_factory, burr_set_id, None, tmp_path)

    with pytest.raises(ValueError):
        run_lifecycle.delete_run_and_assets(session_factory, 999_999)

    assert image.exists()
    assert thumb.exists()


# ---------------------------------------------------------------------------
# delete_session_and_assets
# ---------------------------------------------------------------------------
def test_delete_session_and_assets_removes_every_run_in_the_session(
    session_factory, data_dir, grinder_and_burr_set, tmp_path
):
    _grinder_id, burr_set_id = grinder_and_burr_set
    with session_scope(session_factory) as db:
        session_id = repository.create_session(db, burr_set_id).id

    _r1, image1, thumb1 = _seed_run(session_factory, burr_set_id, session_id, tmp_path, name="a.png")
    _r2, image2, thumb2 = _seed_run(session_factory, burr_set_id, session_id, tmp_path, name="b.png")
    # An excluded run is still part of the session's asset footprint.
    with session_scope(session_factory) as db:
        run_id, image3, thumb3 = _seed_run(session_factory, burr_set_id, session_id, tmp_path, name="c.png")
        repository.set_run_excluded(db, run_id, True)

    run_lifecycle.delete_session_and_assets(session_factory, session_id)

    with session_scope(session_factory) as db:
        assert repository.get_session(db, session_id) is None
    for image, thumb in ((image1, thumb1), (image2, thumb2), (image3, thumb3)):
        assert not image.exists()
        assert not thumb.exists()


def test_delete_session_and_assets_leaves_other_sessions_files_alone(
    session_factory, data_dir, grinder_and_burr_set, tmp_path
):
    _grinder_id, burr_set_id = grinder_and_burr_set
    with session_scope(session_factory) as db:
        doomed_id = repository.create_session(db, burr_set_id).id
        survivor_id = repository.create_session(db, burr_set_id).id

    _seed_run(session_factory, burr_set_id, doomed_id, tmp_path, name="doomed.png")
    _sid, survivor_image, survivor_thumb = _seed_run(session_factory, burr_set_id, survivor_id, tmp_path, name="ok.png")

    run_lifecycle.delete_session_and_assets(session_factory, doomed_id)

    assert survivor_image.exists()
    assert survivor_thumb.exists()
    with session_scope(session_factory) as db:
        assert repository.get_session(db, survivor_id) is not None


def test_delete_session_and_assets_missing_session_raises_and_touches_no_files(
    session_factory, data_dir, grinder_and_burr_set, tmp_path
):
    _grinder_id, burr_set_id = grinder_and_burr_set
    with session_scope(session_factory) as db:
        session_id = repository.create_session(db, burr_set_id).id
    _run_id, image, thumb = _seed_run(session_factory, burr_set_id, session_id, tmp_path)

    with pytest.raises(ValueError):
        run_lifecycle.delete_session_and_assets(session_factory, 999_999)

    assert image.exists()
    assert thumb.exists()


# ---------------------------------------------------------------------------
# delete_burr_set_and_assets / delete_grinder_and_assets
# ---------------------------------------------------------------------------
def test_delete_burr_set_and_assets_removes_every_descendant_runs_files(
    session_factory, data_dir, grinder_and_burr_set, tmp_path
):
    _grinder_id, burr_set_id = grinder_and_burr_set
    with session_scope(session_factory) as db:
        session_id = repository.create_session(db, burr_set_id).id

    # One run hung directly off the burr set (legacy, NULL session_id) and one under a session —
    # both are within the burr set's cascade.
    _r1, legacy_image, legacy_thumb = _seed_run(session_factory, burr_set_id, None, tmp_path, name="legacy.png")
    _r2, sess_image, sess_thumb = _seed_run(session_factory, burr_set_id, session_id, tmp_path, name="sess.png")

    run_lifecycle.delete_burr_set_and_assets(session_factory, burr_set_id)

    with session_scope(session_factory) as db:
        assert repository.get_burr_set(db, burr_set_id) is None
    for image, thumb in ((legacy_image, legacy_thumb), (sess_image, sess_thumb)):
        assert not image.exists()
        assert not thumb.exists()


def test_delete_grinder_and_assets_removes_every_descendant_runs_files_across_burr_sets(
    session_factory, data_dir, grinder_and_burr_set, tmp_path
):
    grinder_id, burr_set_id = grinder_and_burr_set
    with session_scope(session_factory) as db:
        second_burr_set = repository.create_burr_set(db, grinder_id, "SSP MP")

    _r1, image1, thumb1 = _seed_run(session_factory, burr_set_id, None, tmp_path, name="a.png")
    _r2, image2, thumb2 = _seed_run(session_factory, second_burr_set.id, None, tmp_path, name="b.png")

    run_lifecycle.delete_grinder_and_assets(session_factory, grinder_id)

    with session_scope(session_factory) as db:
        assert repository.get_grinder(db, grinder_id) is None
    for image, thumb in ((image1, thumb1), (image2, thumb2)):
        assert not image.exists()
        assert not thumb.exists()


def test_delete_grinder_and_assets_missing_grinder_raises(session_factory, data_dir, grinder_and_burr_set):
    with pytest.raises(ValueError):
        run_lifecycle.delete_grinder_and_assets(session_factory, 999_999)
