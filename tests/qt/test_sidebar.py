"""Phase F Qt sidebar + run lifecycle tests."""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PIL import Image
from PySide6.QtWidgets import QDialog
from sqlalchemy.orm import Session, sessionmaker

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from groundscope.data import repository, storage
from groundscope.data.db import create_in_memory_engine, get_session_factory, init_schema, session_scope
from groundscope.qt.main_window import MainWindow
from groundscope.qt.widgets.sidebar import Sidebar


@pytest.fixture()
def session_factory() -> sessionmaker[Session]:
    engine = create_in_memory_engine()
    init_schema(engine)
    return get_session_factory(engine)


def _seed_collection(factory: sessionmaker[Session], image_path: str = "/tmp/sample.png") -> tuple[int, int, int]:
    with session_scope(factory) as session:
        grinder = repository.create_grinder(session, "Niche Zero")
        burr_set = repository.create_burr_set(session, grinder.id, "Mazzer 63mm", rotation_count=12)
        run = repository.create_run(
            session,
            burr_set.id,
            image_path=image_path,
            grind_setting="18",
            favorite=True,
            n_particles=4,
            d10_um=300.0,
            d50_um=500.0,
            d90_um=900.0,
            span=3.0,
            mean_diameter_mm=0.55,
            mean_roundness=0.8,
        )
        return grinder.id, burr_set.id, run.id


def _model_texts(model) -> list[str]:  # noqa: ANN001
    texts: list[str] = []

    def visit(item) -> None:  # noqa: ANN001
        texts.append(item.text())
        for row in range(item.rowCount()):
            visit(item.child(row))

    for row in range(model.rowCount()):
        visit(model.item(row))
    return texts


def _populate_state_for_save(window: MainWindow) -> None:
    state = window.controller.state
    state.nclusters = 4
    state.params.pixel_scale = 10.0
    state.clusters_long_axis = np.array([1.0, 2.0, 4.0, 8.0])
    state.clusters_short_axis = np.array([0.8, 1.5, 3.0, 6.0])
    state.clusters_surface = np.array([8.0, 14.0, 28.0, 56.0])
    state.clusters_volume = np.array([2.0, 4.0, 8.0, 16.0])
    state.clusters_roundness = np.array([0.7, 0.8, 0.85, 0.9])


def test_sidebar_tree_populates_from_repository(qtbot, session_factory):
    _seed_collection(session_factory)

    window = MainWindow(session_factory=session_factory)
    qtbot.addWidget(window)

    texts = _model_texts(window.library_view.sidebar.model)
    assert "All Samples" in texts
    assert "Favorites" in texts
    assert "Niche Zero" in texts
    assert any("Mazzer 63mm" in text for text in texts)
    assert any("18" in text for text in texts)


def test_sidebar_emits_run_open_requested(qtbot):
    sidebar = Sidebar()
    qtbot.addWidget(sidebar)
    run = SimpleNamespace(id=42, captured_at=None, grind_setting="12", favorite=False)
    sidebar.set_run_list("All Samples", [run])
    run_index = sidebar.model.item(2).child(0).index()

    with qtbot.waitSignal(sidebar.run_open_requested) as blocker:
        sidebar._activate_index(run_index)

    assert blocker.args == [42]


def test_main_window_open_run_loads_image(qtbot, tmp_path, session_factory):
    image_path = tmp_path / "stored.png"
    Image.new("RGB", (26, 18), (255, 255, 255)).save(image_path)
    _grinder_id, _burr_set_id, run_id = _seed_collection(session_factory, str(image_path))
    window = MainWindow(session_factory=session_factory)
    qtbot.addWidget(window)

    with qtbot.waitSignal(window.controller.state_changed):
        window._open_run(run_id)

    assert window.library_view.image_viewer.has_image
    assert window.controller.state.img_source.size == (26, 18)
    assert window.controller.selected_run_id == run_id
    assert window.library_view.diameter_card.value_label.text() == "500 μm"


def test_save_report_creates_run_and_assets(qtbot, tmp_path, monkeypatch, session_factory):
    monkeypatch.setenv(storage.ENV_OVERRIDE, str(tmp_path / "data"))
    image_path = tmp_path / "input.png"
    Image.new("RGB", (32, 24), (250, 250, 250)).save(image_path)
    _grinder_id, burr_set_id, _run_id = _seed_collection(session_factory)
    window = MainWindow(session_factory=session_factory)
    qtbot.addWidget(window)
    window._load_image_path(str(image_path))
    _populate_state_for_save(window)

    class AcceptedRunDialog:
        def __init__(self, *args, **kwargs) -> None:  # noqa: ANN002, ANN003
            pass

        def exec(self) -> QDialog.DialogCode:
            return QDialog.DialogCode.Accepted

        def values(self):  # noqa: ANN201
            return SimpleNamespace(
                burr_set_id=burr_set_id,
                captured_at=None,
                grind_setting="espresso",
                dose_g=18.0,
                notes="saved from test",
                favorite=True,
            )

    monkeypatch.setattr("groundscope.qt.main_window.NewRunDialog", AcceptedRunDialog)
    window._save_report(burr_set_id)

    with session_scope(session_factory) as session:
        runs = repository.list_runs_for_burr_set(session, burr_set_id)
        saved = next(run for run in runs if run.grind_setting == "espresso")
        assert Path(saved.image_path).exists()
        assert Path(saved.thumbnail_path).exists()
        assert Path(saved.image_path).parent == storage.images_dir()
        assert Path(saved.thumbnail_path).parent == storage.thumbnails_dir()
        assert saved.n_particles == 4
        assert saved.d50_um is not None
        assert saved.quality_score is not None
        assert saved.distribution_tag is not None


def test_new_run_dialog_payload(qtbot):
    from groundscope.qt.dialogs import NewRunDialog

    burr_set = SimpleNamespace(id=7, name="SSP MP")
    dialog = NewRunDialog([burr_set], selected_burr_set_id=7, image_path="/tmp/image.png")
    qtbot.addWidget(dialog)
    dialog.grind_setting_edit.setText("5.1")
    dialog.dose_spin.setValue(20.0)
    dialog.favorite_check.setChecked(True)

    payload = dialog.payload()

    assert payload["burr_set_id"] == 7
    assert payload["image_path"] == "/tmp/image.png"
    assert payload["grind_setting"] == "5.1"
    assert payload["dose_g"] == 20.0
    assert payload["favorite"] is True
