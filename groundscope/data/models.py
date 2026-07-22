"""SQLAlchemy 2.0 declarative models for the Collections feature.

Hierarchy: ``Grinder`` → ``BurrSet`` → ``Session`` → ``Run``. ``ON DELETE CASCADE`` is set
both in the SQL schema and via SQLAlchemy ``cascade="all, delete-orphan"`` so
that the cascade fires regardless of whether deletes are issued through the
ORM or by raw SQL.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Optional

from sqlalchemy import JSON, Date, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Grinder(Base):
    __tablename__ = "grinders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)

    burr_sets: Mapped[list["BurrSet"]] = relationship(
        back_populates="grinder",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class BurrSet(Base):
    __tablename__ = "burr_sets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    grinder_id: Mapped[int] = mapped_column(
        ForeignKey("grinders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    installed_at: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    rotation_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)

    grinder: Mapped["Grinder"] = relationship(back_populates="burr_sets")
    runs: Mapped[list["Run"]] = relationship(
        back_populates="burr_set",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    sessions: Mapped[list["Session"]] = relationship(
        back_populates="burr_set",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Session(Base):
    __tablename__ = "sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    burr_set_id: Mapped[int] = mapped_column(
        ForeignKey("burr_sets.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    started_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)

    bean: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    target_d50_um: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    target_tolerance_um: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    pixel_scale: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    threshold: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    params_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    watch_folder: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)

    burr_set: Mapped["BurrSet"] = relationship(back_populates="sessions")
    runs: Mapped[list["Run"]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    burr_set_id: Mapped[int] = mapped_column(
        ForeignKey("burr_sets.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    session_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )

    image_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    thumbnail_path: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)

    captured_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)
    grind_setting: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    dose_g: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    favorite: Mapped[bool] = mapped_column(default=False, index=True, nullable=False)
    excluded: Mapped[bool] = mapped_column(default=False, index=True, nullable=False)
    # Set when a manual erase/region edit rewrote this run's metrics. The edit itself is not
    # storable (no cluster geometry is persisted), so a later re-analysis silently reverts it —
    # this marker is the only record that it ever happened. Cleared by a re-analysis, which
    # supersedes the edit. Not indexed: nothing filters on it.
    edited: Mapped[bool] = mapped_column(default=False, nullable=False)

    # Distribution metrics — populated after the analysis pipeline completes.
    n_particles: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    d10_um: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    d50_um: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    d90_um: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    span: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    mean_diameter_mm: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    mean_roundness: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    quality_score: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    quality_label: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    distribution_tag: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)

    params_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    psd_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)

    burr_set: Mapped["BurrSet"] = relationship(back_populates="runs")
    session: Mapped[Optional["Session"]] = relationship(back_populates="runs")
