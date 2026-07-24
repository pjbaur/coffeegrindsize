"""Database-backed run lifecycle helpers for the Qt frontend."""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from groundscope.core.metrics import compute_distribution_metrics, distribution_tag, quality_score
from groundscope.core.psd import psd_snapshot
from groundscope.core.state import AnalysisState
from groundscope.data import repository, storage
from groundscope.data.db import (
    create_engine_for,
    default_db_path,
    ensure_schema,
    get_session_factory,
    session_scope,
)


@dataclass(frozen=True)
class SavedRun:
    """Detached run data returned after saving an analysis."""

    id: int
    burr_set_id: int
    image_path: str
    thumbnail_path: str | None
    captured_at: datetime
    grind_setting: str | None
    dose_g: float | None
    notes: str | None
    favorite: bool
    n_particles: int | None
    d10_um: float | None
    d50_um: float | None
    d90_um: float | None
    span: float | None
    mean_diameter_mm: float | None
    mean_roundness: float | None
    quality_score: int | None
    quality_label: str | None
    distribution_tag: str | None
    session_id: int | None = None
    excluded: bool = False
    params_json: dict | None = None
    psd_json: dict | None = None
    edited: bool = False


@dataclass(frozen=True)
class LoadedRun:
    """Run data needed by Qt to open the stored image and track selection."""

    id: int
    burr_set_id: int
    image_path: str
    thumbnail_path: str | None
    captured_at: datetime
    grind_setting: str | None
    dose_g: float | None
    notes: str | None
    favorite: bool
    n_particles: int | None
    d10_um: float | None
    d50_um: float | None
    d90_um: float | None
    span: float | None
    mean_diameter_mm: float | None
    mean_roundness: float | None
    quality_score: int | None
    quality_label: str | None
    distribution_tag: str | None
    session_id: int | None = None
    excluded: bool = False
    params_json: dict | None = None
    psd_json: dict | None = None
    edited: bool = False


def default_qt_session_factory() -> sessionmaker[Session]:
    """Create the default SQLite-backed session factory and ensure schema exists."""
    engine = create_engine_for(default_db_path())
    ensure_schema(engine)
    return get_session_factory(engine)


def run_metrics_payload(state: AnalysisState) -> dict[str, Any]:
    """Return repository fields derived from the current analysis state."""
    metrics = compute_distribution_metrics(state)
    score, score_label = quality_score(metrics)
    return {
        "n_particles": int(metrics.n_particles),
        "d10_um": _finite_or_none(metrics.d10_mm * 1000.0),
        "d50_um": _finite_or_none(metrics.d50_mm * 1000.0),
        "d90_um": _finite_or_none(metrics.d90_mm * 1000.0),
        "span": _finite_or_none(metrics.span),
        "mean_diameter_mm": _finite_or_none(metrics.mean_diameter_mm),
        "mean_roundness": _finite_or_none(metrics.mean_roundness),
        "quality_score": int(score),
        "quality_label": score_label,
        "distribution_tag": distribution_tag(metrics.d50_um),
        "psd_json": psd_snapshot(state),
    }


def save_current_run(
    session_factory: sessionmaker[Session],
    state: AnalysisState,
    source_image_path: str | Path,
    burr_set_id: int,
    *,
    captured_at: datetime | None = None,
    grind_setting: str | None = None,
    dose_g: float | None = None,
    notes: str | None = None,
    favorite: bool = False,
    session_id: int | None = None,
    excluded: bool = False,
    params_json: dict | None = None,
) -> SavedRun:
    """Copy the current image into app storage and create a run row."""
    if state.nclusters is None:
        raise ValueError("Particles not detected")

    stored_image = storage.copy_image_into_storage(source_image_path)
    thumbnail = storage.make_thumbnail(stored_image)
    payload = {
        "thumbnail_path": str(thumbnail),
        "captured_at": captured_at,
        "grind_setting": grind_setting,
        "dose_g": dose_g,
        "notes": notes,
        "favorite": bool(favorite),
        "session_id": session_id,
        "excluded": bool(excluded),
        "params_json": params_json,
        **run_metrics_payload(state),
    }
    payload = {key: value for key, value in payload.items() if value is not None}

    with session_scope(session_factory) as session:
        run = repository.create_run(
            session,
            burr_set_id=int(burr_set_id),
            image_path=str(stored_image),
            **payload,
        )
        return _saved_run_from_model(run)


def load_run(session_factory: sessionmaker[Session], run_id: int) -> LoadedRun:
    """Fetch a run by id and return detached data for the Qt layer."""
    with session_scope(session_factory) as session:
        run = repository.get_run(session, int(run_id))
        if run is None:
            raise ValueError(f"Run {run_id} not found")
        return loaded_run_from_model(run)


def loaded_run_from_model(run: Any) -> LoadedRun:
    """Snapshot one ORM ``Run`` into a plain, session-independent :class:`LoadedRun`.

    Public because callers that query *many* runs at once (the Session Cockpit rebuilds its
    charts and rail from a single ``repository.session_runs`` query) would otherwise either
    pay one :func:`load_run` round trip per run or hand ORM rows to widgets and quietly depend
    on ``expire_on_commit=False`` keeping them readable past their ``session_scope``. Call it
    inside the scope; the result outlives it.
    """
    return _loaded_run_from_model(run)


def apply_data_dir_env(data_dir: str | Path | None) -> None:
    """Set the storage data-dir override for callers that inject a test data dir."""
    if data_dir is not None:
        os.environ[storage.ENV_OVERRIDE] = str(Path(data_dir).expanduser())


# ---------------------------------------------------------------------------
# Delete + orphaned-asset cleanup
#
# The ORM cascade (see ``repository.delete_session`` et al.) removes DB rows fine on its own,
# but it does not know about the image/thumbnail files a run's rows point at, so those would be
# left behind on disk forever. Each function below collects every descendant run's asset paths
# BEFORE calling the cascading delete — the rows (and the paths on them) are gone afterwards —
# deletes the rows, then removes the files. A failed or refused file removal
# (``storage.delete_run_assets``) never raises, so it can never abort a DB delete that already
# committed.
# ---------------------------------------------------------------------------
def _run_assets(runs: Any) -> list[tuple[str, str | None]]:
    return [(str(run.image_path), run.thumbnail_path) for run in runs]


def delete_run_and_assets(session_factory: sessionmaker[Session], run_id: int) -> None:
    """Delete one run's DB row and its stored image/thumbnail files."""
    with session_scope(session_factory) as session:
        run = repository.get_run(session, int(run_id))
        assets = _run_assets([run] if run is not None else [])
        repository.delete_run(session, int(run_id))  # raises ValueError if missing
    for image_path, thumbnail_path in assets:
        storage.delete_run_assets(image_path, thumbnail_path)


def delete_session_and_assets(session_factory: sessionmaker[Session], session_id: int) -> None:
    """Delete a session, its runs (ORM cascade), and every one of those runs' asset files."""
    with session_scope(session_factory) as session:
        assets = _run_assets(repository.session_runs(session, int(session_id), include_excluded=True))
        repository.delete_session(session, int(session_id))  # raises ValueError if missing
    for image_path, thumbnail_path in assets:
        storage.delete_run_assets(image_path, thumbnail_path)


def delete_burr_set_and_assets(session_factory: sessionmaker[Session], burr_set_id: int) -> None:
    """Delete a burr set, its sessions and runs (ORM cascade), and their asset files."""
    with session_scope(session_factory) as session:
        assets = _run_assets(repository.list_runs_for_burr_set(session, int(burr_set_id)))
        repository.delete_burr_set(session, int(burr_set_id))  # raises ValueError if missing
    for image_path, thumbnail_path in assets:
        storage.delete_run_assets(image_path, thumbnail_path)


def delete_grinder_and_assets(session_factory: sessionmaker[Session], grinder_id: int) -> None:
    """Delete a grinder, everything under it (ORM cascade), and their asset files."""
    with session_scope(session_factory) as session:
        assets = [
            asset
            for burr_set in repository.list_burr_sets(session, int(grinder_id))
            for asset in _run_assets(repository.list_runs_for_burr_set(session, burr_set.id))
        ]
        repository.delete_grinder(session, int(grinder_id))  # raises ValueError if missing
    for image_path, thumbnail_path in assets:
        storage.delete_run_assets(image_path, thumbnail_path)


def _finite_or_none(value: float) -> float | None:
    return float(value) if math.isfinite(value) else None


def _saved_run_from_model(run: Any) -> SavedRun:
    return SavedRun(
        id=int(run.id),
        burr_set_id=int(run.burr_set_id),
        image_path=str(run.image_path),
        thumbnail_path=run.thumbnail_path,
        captured_at=run.captured_at,
        grind_setting=run.grind_setting,
        dose_g=run.dose_g,
        notes=run.notes,
        favorite=bool(run.favorite),
        n_particles=run.n_particles,
        d10_um=run.d10_um,
        d50_um=run.d50_um,
        d90_um=run.d90_um,
        span=run.span,
        mean_diameter_mm=run.mean_diameter_mm,
        mean_roundness=run.mean_roundness,
        quality_score=run.quality_score,
        quality_label=run.quality_label,
        distribution_tag=run.distribution_tag,
        session_id=run.session_id,
        excluded=bool(run.excluded),
        params_json=run.params_json,
        psd_json=run.psd_json,
        edited=bool(run.edited),
    )


def _loaded_run_from_model(run: Any) -> LoadedRun:
    return LoadedRun(
        id=int(run.id),
        burr_set_id=int(run.burr_set_id),
        image_path=str(run.image_path),
        thumbnail_path=run.thumbnail_path,
        captured_at=run.captured_at,
        grind_setting=run.grind_setting,
        dose_g=run.dose_g,
        notes=run.notes,
        favorite=bool(run.favorite),
        n_particles=run.n_particles,
        d10_um=run.d10_um,
        d50_um=run.d50_um,
        d90_um=run.d90_um,
        span=run.span,
        mean_diameter_mm=run.mean_diameter_mm,
        mean_roundness=run.mean_roundness,
        quality_score=run.quality_score,
        quality_label=run.quality_label,
        distribution_tag=run.distribution_tag,
        session_id=run.session_id,
        excluded=bool(run.excluded),
        params_json=run.params_json,
        psd_json=run.psd_json,
        edited=bool(run.edited),
    )


__all__ = [
    "LoadedRun",
    "SavedRun",
    "apply_data_dir_env",
    "default_qt_session_factory",
    "delete_burr_set_and_assets",
    "delete_grinder_and_assets",
    "delete_run_and_assets",
    "delete_session_and_assets",
    "load_run",
    "loaded_run_from_model",
    "run_metrics_payload",
    "save_current_run",
]
