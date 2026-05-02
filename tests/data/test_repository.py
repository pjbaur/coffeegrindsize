"""CRUD repository — happy paths, cascades, error paths."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date

import pytest
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from groundscope.data import repository as repo
from groundscope.data.db import create_in_memory_engine, get_session_factory, init_schema
from groundscope.data.models import BurrSet, Grinder, Run


@pytest.fixture()
def engine() -> Engine:
    eng = create_in_memory_engine()
    init_schema(eng)
    return eng


@pytest.fixture()
def session(engine: Engine) -> Iterator[Session]:
    factory = get_session_factory(engine)
    s = factory()
    try:
        yield s
    finally:
        s.rollback()
        s.close()


# ---------------------------------------------------------------------------
# Grinder
# ---------------------------------------------------------------------------
def test_grinder_create_list_get_alphabetical(session: Session):
    repo.create_grinder(session, name="Niche Zero")
    repo.create_grinder(session, name="Comandante", notes="hand grinder")
    repo.create_grinder(session, name="DF64")

    listed = repo.list_grinders(session)
    assert [g.name for g in listed] == ["Comandante", "DF64", "Niche Zero"]

    g = repo.get_grinder(session, listed[0].id)
    assert g is not None
    assert g.notes == "hand grinder"


def test_grinder_unique_name_constraint(session: Session):
    repo.create_grinder(session, name="DF64")
    with pytest.raises(IntegrityError):
        repo.create_grinder(session, name="DF64")
        session.flush()


def test_grinder_update_and_delete(session: Session):
    g = repo.create_grinder(session, name="Niche")
    repo.update_grinder(session, g.id, name="Niche Zero", notes="62mm")
    fetched = repo.get_grinder(session, g.id)
    assert fetched is not None
    assert fetched.name == "Niche Zero"
    assert fetched.notes == "62mm"

    repo.delete_grinder(session, g.id)
    assert repo.get_grinder(session, g.id) is None


def test_grinder_update_missing_raises(session: Session):
    with pytest.raises(ValueError, match="Grinder 999"):
        repo.update_grinder(session, 999, name="x")


def test_grinder_delete_missing_raises(session: Session):
    with pytest.raises(ValueError, match="Grinder 999"):
        repo.delete_grinder(session, 999)


# ---------------------------------------------------------------------------
# BurrSet
# ---------------------------------------------------------------------------
def test_burr_set_crud_under_grinder(session: Session):
    g = repo.create_grinder(session, name="DF64")
    bs1 = repo.create_burr_set(session, g.id, name="SSP HU", installed_at=date(2025, 1, 1))
    bs2 = repo.create_burr_set(session, g.id, name="Stock", rotation_count=12)

    listed = repo.list_burr_sets(session, g.id)
    assert {b.name for b in listed} == {"SSP HU", "Stock"}

    repo.update_burr_set(session, bs1.id, notes="seasoned 5kg")
    assert repo.get_burr_set(session, bs1.id).notes == "seasoned 5kg"

    repo.delete_burr_set(session, bs2.id)
    assert repo.get_burr_set(session, bs2.id) is None


def test_burr_set_increment_rotations(session: Session):
    g = repo.create_grinder(session, name="DF64")
    bs = repo.create_burr_set(session, g.id, name="Stock")
    repo.increment_rotations(session, bs.id, by=5)
    repo.increment_rotations(session, bs.id, by=2)
    assert repo.get_burr_set(session, bs.id).rotation_count == 7


def test_burr_set_unknown_field_raises(session: Session):
    g = repo.create_grinder(session, name="DF64")
    bs = repo.create_burr_set(session, g.id, name="Stock")
    with pytest.raises(ValueError, match="Unknown BurrSet field"):
        repo.update_burr_set(session, bs.id, bogus=42)


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------
def _setup_run_parents(session: Session) -> int:
    g = repo.create_grinder(session, name="Niche Zero")
    bs = repo.create_burr_set(session, g.id, name="Burrs A")
    return bs.id


def test_run_crud_with_metrics(session: Session):
    bs_id = _setup_run_parents(session)
    run = repo.create_run(
        session,
        burr_set_id=bs_id,
        image_path="/data/img/abc.png",
        thumbnail_path="/data/thumb/abc.jpg",
        grind_setting="3.2",
        dose_g=18.0,
        notes="V60 grind",
        d10_um=300.0,
        d50_um=600.0,
        d90_um=900.0,
        span=3.0,
        n_particles=12345,
        quality_score=82,
        quality_label="Good",
        distribution_tag="Filter",
    )
    assert run.id is not None

    fetched = repo.get_run(session, run.id)
    assert fetched is not None
    assert fetched.d50_um == 600.0
    assert fetched.distribution_tag == "Filter"
    assert fetched.favorite is False


def test_run_unknown_field_raises(session: Session):
    bs_id = _setup_run_parents(session)
    with pytest.raises(ValueError, match="Unknown Run field"):
        repo.create_run(session, burr_set_id=bs_id, image_path="/a.png", made_up=1)


def test_run_toggle_favorite(session: Session):
    bs_id = _setup_run_parents(session)
    run = repo.create_run(session, burr_set_id=bs_id, image_path="/a.png")
    assert run.favorite is False
    repo.toggle_favorite(session, run.id)
    assert repo.get_run(session, run.id).favorite is True
    repo.toggle_favorite(session, run.id)
    assert repo.get_run(session, run.id).favorite is False


def test_run_list_favorites(session: Session):
    bs_id = _setup_run_parents(session)
    repo.create_run(session, burr_set_id=bs_id, image_path="/a.png")
    fav = repo.create_run(session, burr_set_id=bs_id, image_path="/b.png", favorite=True)

    favs = repo.list_favorites(session)
    assert [r.id for r in favs] == [fav.id]


def test_run_list_for_burr_set_orders_by_captured_at_desc(session: Session):
    bs_id = _setup_run_parents(session)
    from datetime import datetime

    older = repo.create_run(
        session, burr_set_id=bs_id, image_path="/a.png", captured_at=datetime(2024, 1, 1)
    )
    newer = repo.create_run(
        session, burr_set_id=bs_id, image_path="/b.png", captured_at=datetime(2025, 1, 1)
    )
    runs = repo.list_runs_for_burr_set(session, bs_id)
    assert [r.id for r in runs] == [newer.id, older.id]


def test_run_search_matches_notes_and_grinder_name(session: Session):
    g = repo.create_grinder(session, name="Comandante C40")
    bs = repo.create_burr_set(session, g.id, name="MK4")
    repo.create_run(session, burr_set_id=bs.id, image_path="/a.png", notes="V60 morning")
    repo.create_run(session, burr_set_id=bs.id, image_path="/b.png", grind_setting="20 clicks")

    by_notes = repo.search_runs(session, "V60")
    assert len(by_notes) == 1
    by_grinder = repo.search_runs(session, "Comandante")
    assert len(by_grinder) == 2
    by_setting = repo.search_runs(session, "20 clicks")
    assert len(by_setting) == 1
    empty = repo.search_runs(session, "")
    assert empty == []


# ---------------------------------------------------------------------------
# Cascade deletes
# ---------------------------------------------------------------------------
def test_cascade_delete_grinder_removes_burr_sets_and_runs(session: Session):
    g = repo.create_grinder(session, name="DF64")
    bs = repo.create_burr_set(session, g.id, name="Stock")
    run = repo.create_run(session, burr_set_id=bs.id, image_path="/a.png")
    bs_id, run_id = bs.id, run.id

    repo.delete_grinder(session, g.id)
    session.expire_all()
    assert repo.get_burr_set(session, bs_id) is None
    assert repo.get_run(session, run_id) is None


def test_cascade_delete_burr_set_removes_runs(session: Session):
    g = repo.create_grinder(session, name="DF64")
    bs = repo.create_burr_set(session, g.id, name="Stock")
    run = repo.create_run(session, burr_set_id=bs.id, image_path="/a.png")
    run_id = run.id

    repo.delete_burr_set(session, bs.id)
    session.expire_all()
    assert repo.get_run(session, run_id) is None
