"""Session model + repository — CRUD, active-session lookup, cascades, migration."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session as OrmSession

from groundscope.data import repository as repo
from groundscope.data.db import (
    create_in_memory_engine,
    ensure_schema,
    get_session_factory,
    init_schema,
)


@pytest.fixture()
def engine() -> Engine:
    eng = create_in_memory_engine()
    init_schema(eng)
    return eng


@pytest.fixture()
def session(engine: Engine) -> Iterator[OrmSession]:
    factory = get_session_factory(engine)
    s = factory()
    try:
        yield s
    finally:
        s.rollback()
        s.close()


def _setup_burr_set(session: OrmSession) -> int:
    g = repo.create_grinder(session, name="Niche Zero")
    bs = repo.create_burr_set(session, g.id, name="Burrs A")
    return bs.id


# ---------------------------------------------------------------------------
# CRUD round-trip
# ---------------------------------------------------------------------------
def test_session_create_get_roundtrip(session: OrmSession):
    bs_id = _setup_burr_set(session)
    sess = repo.create_session(
        session,
        bs_id,
        bean="Ethiopia Guji",
        notes="dial-in",
        target_d50_um=650.0,
        target_tolerance_um=25.0,
        pixel_scale=10.0,
        threshold=128.0,
        params_json={"cluster_min_size": 5},
        watch_folder="/data/watch",
    )
    assert sess.id is not None
    assert sess.ended_at is None

    fetched = repo.get_session(session, sess.id)
    assert fetched is not None
    assert fetched.bean == "Ethiopia Guji"
    assert fetched.params_json == {"cluster_min_size": 5}
    assert fetched.watch_folder == "/data/watch"


def test_get_session_missing_returns_none(session: OrmSession):
    assert repo.get_session(session, 999) is None


def test_session_update_fields(session: OrmSession):
    bs_id = _setup_burr_set(session)
    sess = repo.create_session(session, bs_id)
    repo.update_session(session, sess.id, bean="Colombia", target_d50_um=700.0)
    fetched = repo.get_session(session, sess.id)
    assert fetched.bean == "Colombia"
    assert fetched.target_d50_um == 700.0


def test_session_update_unknown_field_raises(session: OrmSession):
    bs_id = _setup_burr_set(session)
    sess = repo.create_session(session, bs_id)
    with pytest.raises(ValueError, match="Unknown Session field"):
        repo.update_session(session, sess.id, bogus=1)


def test_session_update_missing_raises(session: OrmSession):
    with pytest.raises(ValueError, match="Session 999"):
        repo.update_session(session, 999, bean="x")


def test_list_sessions_orders_started_at_desc(session: OrmSession):
    bs_id = _setup_burr_set(session)
    from datetime import datetime

    older = repo.create_session(session, bs_id, params_json=None)
    older.started_at = datetime(2024, 1, 1)
    newer = repo.create_session(session, bs_id, params_json=None)
    newer.started_at = datetime(2025, 1, 1)
    session.flush()

    listed = repo.list_sessions(session, bs_id)
    assert [s.id for s in listed] == [newer.id, older.id]


# ---------------------------------------------------------------------------
# active_session / active_session_any / end_session
# ---------------------------------------------------------------------------
def test_active_session_returns_newest_unended(session: OrmSession):
    bs_id = _setup_burr_set(session)
    first = repo.create_session(session, bs_id)
    second = repo.create_session(session, bs_id)

    repo.end_session(session, first.id)

    active = repo.active_session(session, bs_id)
    assert active is not None
    assert active.id == second.id


def test_active_session_none_when_all_ended(session: OrmSession):
    bs_id = _setup_burr_set(session)
    sess = repo.create_session(session, bs_id)
    repo.end_session(session, sess.id)
    assert repo.active_session(session, bs_id) is None


def test_end_session_sets_ended_at(session: OrmSession):
    bs_id = _setup_burr_set(session)
    sess = repo.create_session(session, bs_id)
    assert sess.ended_at is None

    ended = repo.end_session(session, sess.id)
    assert ended.ended_at is not None


def test_end_session_missing_raises(session: OrmSession):
    with pytest.raises(ValueError, match="Session 999"):
        repo.end_session(session, 999)


def test_active_session_any_returns_global_newest(session: OrmSession):
    g = repo.create_grinder(session, name="Niche Zero")
    bs1 = repo.create_burr_set(session, g.id, name="Burrs A")
    bs2 = repo.create_burr_set(session, g.id, name="Burrs B")

    repo.create_session(session, bs1.id)
    second = repo.create_session(session, bs2.id)

    active = repo.active_session_any(session)
    assert active is not None
    assert active.id == second.id


def test_active_session_any_none_when_no_sessions(session: OrmSession):
    assert repo.active_session_any(session) is None


# ---------------------------------------------------------------------------
# session_runs / excluded / legacy runs
# ---------------------------------------------------------------------------
def test_session_runs_excludes_by_default(session: OrmSession):
    bs_id = _setup_burr_set(session)
    sess = repo.create_session(session, bs_id)
    kept = repo.create_run(session, burr_set_id=bs_id, image_path="/a.png", session_id=sess.id)
    excluded = repo.create_run(session, burr_set_id=bs_id, image_path="/b.png", session_id=sess.id, excluded=True)

    runs = repo.session_runs(session, sess.id)
    assert [r.id for r in runs] == [kept.id]

    all_runs = repo.session_runs(session, sess.id, include_excluded=True)
    assert {r.id for r in all_runs} == {kept.id, excluded.id}


def test_session_runs_orders_captured_at_desc(session: OrmSession):
    from datetime import datetime

    bs_id = _setup_burr_set(session)
    sess = repo.create_session(session, bs_id)
    older = repo.create_run(
        session,
        burr_set_id=bs_id,
        image_path="/a.png",
        session_id=sess.id,
        captured_at=datetime(2024, 1, 1),
    )
    newer = repo.create_run(
        session,
        burr_set_id=bs_id,
        image_path="/b.png",
        session_id=sess.id,
        captured_at=datetime(2025, 1, 1),
    )
    runs = repo.session_runs(session, sess.id)
    assert [r.id for r in runs] == [newer.id, older.id]


def test_set_run_excluded(session: OrmSession):
    bs_id = _setup_burr_set(session)
    run = repo.create_run(session, burr_set_id=bs_id, image_path="/a.png")
    assert run.excluded is False

    repo.set_run_excluded(session, run.id, True)
    assert repo.get_run(session, run.id).excluded is True

    repo.set_run_excluded(session, run.id, False)
    assert repo.get_run(session, run.id).excluded is False


def test_set_run_excluded_missing_raises(session: OrmSession):
    with pytest.raises(ValueError, match="Run 999"):
        repo.set_run_excluded(session, 999, True)


def test_run_accepts_new_fields(session: OrmSession):
    bs_id = _setup_burr_set(session)
    run = repo.create_run(
        session,
        burr_set_id=bs_id,
        image_path="/a.png",
        params_json={"threshold": 128},
        psd_json={"d50_um": 600.0},
    )
    fetched = repo.get_run(session, run.id)
    assert fetched.params_json == {"threshold": 128}
    assert fetched.psd_json == {"d50_um": 600.0}


def test_legacy_run_with_null_session_id_lists_under_burr_set(session: OrmSession):
    bs_id = _setup_burr_set(session)
    legacy = repo.create_run(session, burr_set_id=bs_id, image_path="/legacy.png")
    assert legacy.session_id is None

    runs = repo.list_runs_for_burr_set(session, bs_id)
    assert [r.id for r in runs] == [legacy.id]


# ---------------------------------------------------------------------------
# Cascades
# ---------------------------------------------------------------------------
def test_delete_session_cascades_runs(session: OrmSession):
    bs_id = _setup_burr_set(session)
    sess = repo.create_session(session, bs_id)
    run = repo.create_run(session, burr_set_id=bs_id, image_path="/a.png", session_id=sess.id)
    run_id = run.id

    s = session.get(type(sess), sess.id)
    session.delete(s)
    session.flush()
    session.expire_all()

    assert repo.get_run(session, run_id) is None


def test_delete_burr_set_cascades_runs_and_sessions(session: OrmSession):
    bs_id = _setup_burr_set(session)
    sess = repo.create_session(session, bs_id)
    run = repo.create_run(session, burr_set_id=bs_id, image_path="/a.png", session_id=sess.id)
    sess_id, run_id = sess.id, run.id

    repo.delete_burr_set(session, bs_id)
    session.expire_all()

    assert repo.get_run(session, run_id) is None
    assert repo.get_session(session, sess_id) is None


# ---------------------------------------------------------------------------
# ensure_schema migration
# ---------------------------------------------------------------------------
def test_ensure_schema_idempotent_and_adds_columns():
    eng = create_in_memory_engine()
    ensure_schema(eng)
    ensure_schema(eng)  # must not raise on second call

    with eng.begin() as conn:
        cols = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(runs)")}
    assert {"session_id", "excluded", "params_json", "psd_json", "edited"} <= cols


def test_ensure_schema_migrates_genuine_legacy_db():
    """Exercise the real ALTER TABLE branch: a raw pre-Phase-1 ``runs`` table
    (no session_id/excluded/params_json/psd_json/edited), not one produced by
    ``create_all`` (which already has the new columns and never touches the
    ``if name not in cols`` branch)."""
    eng = create_in_memory_engine()
    with eng.begin() as conn:
        conn.exec_driver_sql(
            """
            CREATE TABLE runs (
                id INTEGER PRIMARY KEY,
                burr_set_id INTEGER NOT NULL,
                image_path VARCHAR(1024) NOT NULL,
                thumbnail_path VARCHAR(1024),
                captured_at DATETIME NOT NULL,
                grind_setting VARCHAR(64),
                dose_g FLOAT,
                notes TEXT,
                favorite BOOLEAN NOT NULL,
                n_particles INTEGER,
                d10_um FLOAT,
                d50_um FLOAT,
                d90_um FLOAT,
                span FLOAT,
                mean_diameter_mm FLOAT,
                mean_roundness FLOAT,
                quality_score INTEGER,
                quality_label VARCHAR(32),
                distribution_tag VARCHAR(32),
                created_at DATETIME NOT NULL
            )
            """
        )
        conn.exec_driver_sql(
            """
            INSERT INTO runs (
                id, burr_set_id, image_path, thumbnail_path, captured_at,
                grind_setting, dose_g, notes, favorite, n_particles,
                d10_um, d50_um, d90_um, span, mean_diameter_mm,
                mean_roundness, quality_score, quality_label,
                distribution_tag, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                1,
                42,
                "/legacy/img.png",
                "/legacy/thumb.jpg",
                "2024-06-01 00:00:00",
                "3.2",
                18.0,
                "pre-migration run",
                0,
                12345,
                300.0,
                600.0,
                900.0,
                3.0,
                0.6,
                0.85,
                82,
                "Good",
                "Filter",
                "2024-06-01 00:00:00",
            ),
        )

    ensure_schema(eng)

    with eng.begin() as conn:
        cols = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(runs)")}
        assert {"session_id", "excluded", "params_json", "psd_json", "edited"} <= cols

        row = conn.exec_driver_sql(
            "SELECT burr_set_id, image_path, notes, favorite, d50_um, session_id, edited FROM runs WHERE id = 1"
        ).fetchone()

    assert row is not None
    burr_set_id, image_path, notes, favorite, d50_um, session_id, edited = row
    assert burr_set_id == 42
    assert image_path == "/legacy/img.png"
    assert notes == "pre-migration run"
    assert favorite == 0
    assert d50_um == 600.0
    assert session_id is None  # new column, added nullable, legacy row untouched
    # ...whereas ``edited`` is NOT NULL, so the ALTER's DEFAULT 0 has to backfill the legacy
    # row: a NULL here would make every pre-existing run unreadable through the ORM.
    assert edited == 0
