"""SQLite engine, session factory, and schema bootstrap.

We use SQLAlchemy 2.0 with the future-style API. SQLite needs ``PRAGMA
foreign_keys=ON`` re-issued on every connection or ON DELETE CASCADE silently
no-ops, so we wire that via ``connect`` event listener.

Alembic is in the dependency list (Phase B1) but full migrations are deferred.
For v1 we initialise via ``Base.metadata.create_all``; ``ensure_schema`` layers
additive column migrations (new tables + ``ALTER TABLE ... ADD COLUMN``) on top
for existing databases, without a full migration framework.
"""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.engine import create_engine as _sa_create_engine
from sqlalchemy.orm import Session, sessionmaker

from groundscope.data.models import Base
from groundscope.data.storage import app_data_dir


def _attach_fk_pragma(engine: Engine) -> None:
    """Ensure SQLite enforces ON DELETE CASCADE and other FK constraints."""

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, connection_record):  # type: ignore[no-untyped-def]
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def default_db_path() -> Path:
    """Resolve the default DB path lazily so tests can override the data dir."""
    return app_data_dir() / "groundscope.db"


def create_engine_for(path: str | Path) -> Engine:
    engine = _sa_create_engine(f"sqlite:///{path}", echo=False, future=True)
    _attach_fk_pragma(engine)
    return engine


def create_in_memory_engine() -> Engine:
    engine = _sa_create_engine("sqlite:///:memory:", echo=False, future=True)
    _attach_fk_pragma(engine)
    return engine


def init_schema(engine: Engine) -> None:
    Base.metadata.create_all(engine)


_NEW_RUN_COLUMNS = [
    ("session_id", "session_id INTEGER REFERENCES sessions(id) ON DELETE CASCADE"),
    ("excluded", "excluded BOOLEAN NOT NULL DEFAULT 0"),
    ("params_json", "params_json JSON"),
    ("psd_json", "psd_json JSON"),
    ("edited", "edited BOOLEAN NOT NULL DEFAULT 0"),
]


def ensure_schema(engine: Engine) -> None:
    """Additive migration: create new tables, ALTER new columns onto ``runs``.

    Safe to call on a fresh DB or an existing one; idempotent.
    """
    Base.metadata.create_all(engine)  # creates the new sessions table on existing DBs
    with engine.begin() as conn:
        cols = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(runs)")}
        for name, ddl in _NEW_RUN_COLUMNS:
            if name not in cols:
                conn.exec_driver_sql(f"ALTER TABLE runs ADD COLUMN {ddl}")


def get_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


@contextmanager
def session_scope(engine_or_factory: Engine | sessionmaker[Session]) -> Iterator[Session]:
    """Yield a session, commit on success, rollback on failure, always close."""
    if isinstance(engine_or_factory, sessionmaker):
        factory = engine_or_factory
    else:
        factory = get_session_factory(engine_or_factory)
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
