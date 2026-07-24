"""Headless binned mass-weighted PSD snapshot."""

from __future__ import annotations

from groundscope.core import AnalysisController, AnalysisParams, AnalysisState
from groundscope.core.psd import psd_snapshot
from groundscope.data import repository
from groundscope.data.db import session_scope
from groundscope.qt.run_lifecycle import load_run, save_current_run


def test_psd_snapshot_two_circles(synthetic_two_circles_image):
    ctrl = AnalysisController(AnalysisState())
    ctrl.load_image(synthetic_two_circles_image)
    ctrl.state.params = AnalysisParams(quick=True, pixel_scale=10.0)
    ctrl.apply_threshold()
    ctrl.detect_particles()

    snap = psd_snapshot(ctrl.state)

    assert snap is not None
    assert len(snap["edges_um"]) == len(snap["mass_frac"]) + 1
    assert abs(sum(snap["mass_frac"]) - 1.0) < 1e-6

    edges = snap["edges_um"]
    assert all(e > 0 for e in edges)
    assert all(b > a for a, b in zip(edges, edges[1:]))


def test_psd_snapshot_empty_state_returns_none():
    assert psd_snapshot(AnalysisState()) is None


def test_psd_json_round_trips_through_save_and_load(synthetic_two_circles_image, session_factory, data_dir, tmp_path):
    ctrl = AnalysisController(AnalysisState())
    ctrl.load_image(synthetic_two_circles_image)
    ctrl.state.params = AnalysisParams(quick=True, pixel_scale=10.0)
    ctrl.apply_threshold()
    ctrl.detect_particles()

    image_path = tmp_path / "sample.png"
    synthetic_two_circles_image.save(image_path)

    with session_scope(session_factory) as session:
        grinder = repository.create_grinder(session, "Test Grinder")
        burr_set = repository.create_burr_set(session, grinder.id, "Test Burrs")
        run_session = repository.create_session(session, burr_set.id)
        burr_set_id = burr_set.id
        session_id = run_session.id

    saved = save_current_run(
        session_factory,
        ctrl.state,
        image_path,
        burr_set_id,
        session_id=session_id,
    )
    assert saved.session_id == session_id
    assert saved.psd_json is not None

    loaded = load_run(session_factory, saved.id)
    assert loaded.session_id == session_id
    assert set(loaded.psd_json.keys()) == {"edges_um", "mass_frac"}
