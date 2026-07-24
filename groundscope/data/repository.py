"""CRUD operations for Grinder / BurrSet / Session / Run.

All functions take a SQLAlchemy ``Session`` as their first argument. They do
not commit; the caller controls the transaction boundary (typically via
``session_scope``).

Update / delete on a missing id raises ``ValueError`` rather than silently
no-op'ing — surfacing the bug at the call site.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session as OrmSession

from groundscope.data.models import BurrSet, Grinder, Run, Session, _utcnow


# ---------------------------------------------------------------------------
# Grinder
# ---------------------------------------------------------------------------
def list_grinders(session: OrmSession) -> list[Grinder]:
    return list(session.scalars(select(Grinder).order_by(Grinder.name)))


def get_grinder(session: OrmSession, grinder_id: int) -> Grinder | None:
    return session.get(Grinder, grinder_id)


def create_grinder(session: OrmSession, name: str, notes: str | None = None) -> Grinder:
    g = Grinder(name=name, notes=notes)
    session.add(g)
    session.flush()
    return g


def update_grinder(
    session: OrmSession,
    grinder_id: int,
    *,
    name: str | None = None,
    notes: str | None = None,
) -> Grinder:
    g = session.get(Grinder, grinder_id)
    if g is None:
        raise ValueError(f"Grinder {grinder_id} not found")
    if name is not None:
        g.name = name
    if notes is not None:
        g.notes = notes
    session.flush()
    return g


def delete_grinder(session: OrmSession, grinder_id: int) -> None:
    g = session.get(Grinder, grinder_id)
    if g is None:
        raise ValueError(f"Grinder {grinder_id} not found")
    session.delete(g)
    session.flush()


# ---------------------------------------------------------------------------
# BurrSet
# ---------------------------------------------------------------------------
def list_burr_sets(session: OrmSession, grinder_id: int) -> list[BurrSet]:
    stmt = select(BurrSet).where(BurrSet.grinder_id == grinder_id).order_by(BurrSet.created_at)
    return list(session.scalars(stmt))


def get_burr_set(session: OrmSession, burr_set_id: int) -> BurrSet | None:
    return session.get(BurrSet, burr_set_id)


def create_burr_set(
    session: OrmSession,
    grinder_id: int,
    name: str,
    *,
    installed_at: date | None = None,
    rotation_count: int = 0,
    notes: str | None = None,
) -> BurrSet:
    bs = BurrSet(
        grinder_id=grinder_id,
        name=name,
        installed_at=installed_at,
        rotation_count=rotation_count,
        notes=notes,
    )
    session.add(bs)
    session.flush()
    return bs


def update_burr_set(session: OrmSession, burr_set_id: int, **fields: Any) -> BurrSet:
    bs = session.get(BurrSet, burr_set_id)
    if bs is None:
        raise ValueError(f"BurrSet {burr_set_id} not found")
    _allowed = {"name", "installed_at", "rotation_count", "notes"}
    for key, value in fields.items():
        if key not in _allowed:
            raise ValueError(f"Unknown BurrSet field: {key}")
        setattr(bs, key, value)
    session.flush()
    return bs


def delete_burr_set(session: OrmSession, burr_set_id: int) -> None:
    bs = session.get(BurrSet, burr_set_id)
    if bs is None:
        raise ValueError(f"BurrSet {burr_set_id} not found")
    session.delete(bs)
    session.flush()


def increment_rotations(session: OrmSession, burr_set_id: int, by: int = 1) -> BurrSet:
    bs = session.get(BurrSet, burr_set_id)
    if bs is None:
        raise ValueError(f"BurrSet {burr_set_id} not found")
    bs.rotation_count += int(by)
    session.flush()
    return bs


# ---------------------------------------------------------------------------
# Session
# ---------------------------------------------------------------------------
_SESSION_FIELDS: set[str] = {
    "bean",
    "notes",
    "target_d50_um",
    "target_tolerance_um",
    "pixel_scale",
    "threshold",
    "params_json",
    "watch_folder",
    "ended_at",
}


def create_session(
    session: OrmSession,
    burr_set_id: int,
    *,
    bean: str | None = None,
    notes: str | None = None,
    target_d50_um: float | None = None,
    target_tolerance_um: float | None = None,
    pixel_scale: float | None = None,
    threshold: float | None = None,
    params_json: dict | None = None,
    watch_folder: str | None = None,
) -> Session:
    sess = Session(
        burr_set_id=burr_set_id,
        bean=bean,
        notes=notes,
        target_d50_um=target_d50_um,
        target_tolerance_um=target_tolerance_um,
        pixel_scale=pixel_scale,
        threshold=threshold,
        params_json=params_json,
        watch_folder=watch_folder,
    )
    session.add(sess)
    session.flush()
    return sess


def get_session(session: OrmSession, session_id: int) -> Session | None:
    return session.get(Session, session_id)


def end_session(session: OrmSession, session_id: int) -> Session:
    sess = session.get(Session, session_id)
    if sess is None:
        raise ValueError(f"Session {session_id} not found")
    sess.ended_at = _utcnow()
    session.flush()
    return sess


def active_session(session: OrmSession, burr_set_id: int) -> Session | None:
    stmt = (
        select(Session)
        .where(Session.burr_set_id == burr_set_id, Session.ended_at.is_(None))
        .order_by(Session.started_at.desc())
    )
    return session.scalars(stmt).first()


def active_session_any(session: OrmSession) -> Session | None:
    stmt = select(Session).where(Session.ended_at.is_(None)).order_by(Session.started_at.desc())
    return session.scalars(stmt).first()


def list_sessions(session: OrmSession, burr_set_id: int) -> list[Session]:
    stmt = select(Session).where(Session.burr_set_id == burr_set_id).order_by(Session.started_at.desc())
    return list(session.scalars(stmt))


def update_session(session: OrmSession, session_id: int, **fields: Any) -> Session:
    sess = session.get(Session, session_id)
    if sess is None:
        raise ValueError(f"Session {session_id} not found")
    for key, value in fields.items():
        if key not in _SESSION_FIELDS:
            raise ValueError(f"Unknown Session field: {key}")
        setattr(sess, key, value)
    session.flush()
    return sess


def delete_session(session: OrmSession, session_id: int) -> None:
    """Delete a session; its runs go with it via the ORM cascade on ``Session.runs``."""
    sess = session.get(Session, session_id)
    if sess is None:
        raise ValueError(f"Session {session_id} not found")
    session.delete(sess)
    session.flush()


def session_runs(session: OrmSession, session_id: int, *, include_excluded: bool = False) -> list[Run]:
    stmt = select(Run).where(Run.session_id == session_id)
    if not include_excluded:
        stmt = stmt.where(Run.excluded.is_(False))
    stmt = stmt.order_by(Run.captured_at.desc())
    return list(session.scalars(stmt))


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------
_RUN_FIELDS: set[str] = {
    "image_path",
    "thumbnail_path",
    "captured_at",
    "grind_setting",
    "dose_g",
    "notes",
    "favorite",
    "n_particles",
    "d10_um",
    "d50_um",
    "d90_um",
    "span",
    "mean_diameter_mm",
    "mean_roundness",
    "quality_score",
    "quality_label",
    "distribution_tag",
    "session_id",
    "excluded",
    "edited",
    "params_json",
    "psd_json",
}


def list_runs_for_burr_set(session: OrmSession, burr_set_id: int) -> list[Run]:
    stmt = select(Run).where(Run.burr_set_id == burr_set_id).order_by(Run.captured_at.desc())
    return list(session.scalars(stmt))


def list_all_runs(session: OrmSession) -> list[Run]:
    return list(session.scalars(select(Run).order_by(Run.captured_at.desc())))


def list_favorites(session: OrmSession) -> list[Run]:
    stmt = select(Run).where(Run.favorite.is_(True)).order_by(Run.captured_at.desc())
    return list(session.scalars(stmt))


def get_run(session: OrmSession, run_id: int) -> Run | None:
    return session.get(Run, run_id)


def create_run(
    session: OrmSession,
    burr_set_id: int,
    image_path: str,
    **fields: Any,
) -> Run:
    payload: dict[str, Any] = {"burr_set_id": burr_set_id, "image_path": image_path}
    for key, value in fields.items():
        if key not in _RUN_FIELDS:
            raise ValueError(f"Unknown Run field: {key}")
        payload[key] = value
    run = Run(**payload)
    session.add(run)
    session.flush()
    return run


def update_run(session: OrmSession, run_id: int, **fields: Any) -> Run:
    run = session.get(Run, run_id)
    if run is None:
        raise ValueError(f"Run {run_id} not found")
    for key, value in fields.items():
        if key not in _RUN_FIELDS:
            raise ValueError(f"Unknown Run field: {key}")
        setattr(run, key, value)
    session.flush()
    return run


def toggle_favorite(session: OrmSession, run_id: int) -> Run:
    run = session.get(Run, run_id)
    if run is None:
        raise ValueError(f"Run {run_id} not found")
    run.favorite = not run.favorite
    session.flush()
    return run


def set_run_excluded(session: OrmSession, run_id: int, value: bool) -> Run:
    run = session.get(Run, run_id)
    if run is None:
        raise ValueError(f"Run {run_id} not found")
    run.excluded = value
    session.flush()
    return run


def delete_run(session: OrmSession, run_id: int) -> None:
    run = session.get(Run, run_id)
    if run is None:
        raise ValueError(f"Run {run_id} not found")
    session.delete(run)
    session.flush()


def search_runs(session: OrmSession, query: str) -> list[Run]:
    """LIKE-search across grind_setting, notes, and parent grinder name."""
    if not query:
        return []
    pattern = f"%{query}%"
    stmt = (
        select(Run)
        .join(BurrSet, Run.burr_set_id == BurrSet.id)
        .join(Grinder, BurrSet.grinder_id == Grinder.id)
        .where(
            or_(
                Run.notes.like(pattern),
                Run.grind_setting.like(pattern),
                Grinder.name.like(pattern),
            )
        )
        .order_by(Run.captured_at.desc())
    )
    return list(session.scalars(stmt))


__all__ = [
    "active_session",
    "active_session_any",
    "create_burr_set",
    "create_grinder",
    "create_run",
    "create_session",
    "delete_burr_set",
    "delete_grinder",
    "delete_run",
    "delete_session",
    "end_session",
    "get_burr_set",
    "get_grinder",
    "get_run",
    "get_session",
    "increment_rotations",
    "list_all_runs",
    "list_burr_sets",
    "list_favorites",
    "list_grinders",
    "list_runs_for_burr_set",
    "list_sessions",
    "search_runs",
    "session_runs",
    "set_run_excluded",
    "toggle_favorite",
    "update_burr_set",
    "update_grinder",
    "update_run",
    "update_session",
]
