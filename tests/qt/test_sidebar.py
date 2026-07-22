"""Phase F Qt sidebar + run lifecycle tests. Phase 7b-1 adds the Session level (spec §3/§4)."""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PIL import Image
from PySide6.QtWidgets import QDialog, QInputDialog, QLabel, QPushButton, QToolButton
from sqlalchemy.orm import Session, sessionmaker

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from groundscope.data import repository, storage
from groundscope.data.db import create_in_memory_engine, get_session_factory, init_schema, session_scope
from groundscope.qt.main_window import MainWindow
from groundscope.qt.widgets.mode_switch import SESSION
from groundscope.qt.widgets.sidebar import (
    NODE_ACTIVE_ROLE,
    NODE_BURR_SET,
    NODE_GRINDER,
    NODE_ID_ROLE,
    NODE_KIND_ROLE,
    NODE_RUN,
    NODE_SESSION,
    Sidebar,
)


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


# ---------------------------------------------------------------------------
# Phase 7b-1: Session level (spec §3/§4)
# ---------------------------------------------------------------------------
def _run_ns(run_id: int, *, session_id: int | None = None, captured_at=None, grind_setting=None, favorite=False):
    return SimpleNamespace(
        id=run_id, session_id=session_id, captured_at=captured_at, grind_setting=grind_setting, favorite=favorite
    )


def _session_ns(
    session_id: int,
    *,
    started_at,
    ended_at=None,
    bean=None,
    target_d50_um=None,
    target_tolerance_um=None,
    runs=None,
):
    return SimpleNamespace(
        id=session_id,
        started_at=started_at,
        ended_at=ended_at,
        bean=bean,
        target_d50_um=target_d50_um,
        target_tolerance_um=target_tolerance_um,
        runs=list(runs or []),
    )


def _burr_set_ns(burr_set_id: int, *, name="Mazzer 63mm", rotation_count=0, runs=None, sessions=None):
    return SimpleNamespace(
        id=burr_set_id,
        name=name,
        rotation_count=rotation_count,
        runs=list(runs or []),
        sessions=list(sessions or []),
    )


def _grinder_ns(grinder_id: int, *, name="Niche Zero", burr_sets=None):
    return SimpleNamespace(id=grinder_id, name=name, burr_sets=list(burr_sets or []))


def _burr_item(sidebar: Sidebar):
    """The lone burr-set item under the lone grinder item (grinder is model row 2, after
    the fixed All Samples / Favorites rows)."""
    return sidebar.model.item(2).child(0)


def test_sidebar_nests_session_between_burr_set_and_run(qtbot):
    sidebar = Sidebar()
    qtbot.addWidget(sidebar)
    session_run = _run_ns(201, session_id=55, grind_setting="18")
    session = _session_ns(55, started_at=datetime(2026, 7, 22), bean="Ethiopia", runs=[session_run])
    burr_set = _burr_set_ns(9, sessions=[session])
    grinder = _grinder_ns(3, burr_sets=[burr_set])

    sidebar.set_collections([grinder])

    burr_item = _burr_item(sidebar)
    assert burr_item.rowCount() == 1
    session_item = burr_item.child(0)
    assert session_item.data(NODE_KIND_ROLE) == NODE_SESSION
    assert session_item.data(NODE_ID_ROLE) == 55
    assert session_item.rowCount() == 1
    run_item = session_item.child(0)
    assert run_item.data(NODE_KIND_ROLE) == NODE_RUN
    assert run_item.data(NODE_ID_ROLE) == 201


def test_legacy_run_with_null_session_id_stays_under_the_burr_set(qtbot):
    """Pre-redesign data has no session; the tree must not lose or misplace it (spec §4)."""
    sidebar = Sidebar()
    qtbot.addWidget(sidebar)
    session_run = _run_ns(201, session_id=55)
    session = _session_ns(55, started_at=datetime(2026, 7, 22), runs=[session_run])
    legacy_run = _run_ns(101, session_id=None)
    burr_set = _burr_set_ns(9, runs=[legacy_run], sessions=[session])
    grinder = _grinder_ns(3, burr_sets=[burr_set])

    sidebar.set_collections([grinder])

    burr_item = _burr_item(sidebar)
    # The session and the legacy run sit side by side, directly under the burr set.
    assert burr_item.rowCount() == 2
    kinds = [burr_item.child(row).data(NODE_KIND_ROLE) for row in range(burr_item.rowCount())]
    assert kinds.count(NODE_SESSION) == 1
    assert kinds.count(NODE_RUN) == 1
    legacy_item = next(
        burr_item.child(row)
        for row in range(burr_item.rowCount())
        if burr_item.child(row).data(NODE_KIND_ROLE) == NODE_RUN
    )
    assert legacy_item.data(NODE_ID_ROLE) == 101


def _seed_collection_with_session_and_legacy_run(factory: sessionmaker[Session]) -> dict[str, int]:
    with session_scope(factory) as session:
        grinder = repository.create_grinder(session, "Niche Zero")
        burr_set = repository.create_burr_set(session, grinder.id, "Mazzer 63mm")
        legacy_run = repository.create_run(session, burr_set.id, image_path="/tmp/legacy.png", grind_setting="12")
        sess = repository.create_session(session, burr_set.id, bean="Ethiopia")
        session_run = repository.create_run(
            session, burr_set.id, image_path="/tmp/shot.png", grind_setting="18", session_id=sess.id
        )
        return {
            "grinder_id": grinder.id,
            "burr_set_id": burr_set.id,
            "legacy_run_id": legacy_run.id,
            "session_id": sess.id,
            "session_run_id": session_run.id,
        }


def test_main_window_refresh_keeps_legacy_run_under_burr_set_alongside_a_real_session(qtbot, session_factory):
    """End-to-end version of the legacy-run requirement, through the real eager-load query
    in ``MainWindow._refresh_sidebar`` rather than hand-built fixtures."""
    ids = _seed_collection_with_session_and_legacy_run(session_factory)
    window = MainWindow(session_factory=session_factory)
    qtbot.addWidget(window)

    burr_item = _burr_item(window.library_view.sidebar)
    kinds = [burr_item.child(row).data(NODE_KIND_ROLE) for row in range(burr_item.rowCount())]
    assert kinds.count(NODE_SESSION) == 1
    assert kinds.count(NODE_RUN) == 1
    legacy_item = next(
        burr_item.child(row)
        for row in range(burr_item.rowCount())
        if burr_item.child(row).data(NODE_KIND_ROLE) == NODE_RUN
    )
    assert legacy_item.data(NODE_ID_ROLE) == ids["legacy_run_id"]


def test_session_label_renders_date_bean_target_and_run_count(qtbot):
    sidebar = Sidebar()
    qtbot.addWidget(sidebar)
    runs = [_run_ns(300 + i, session_id=1) for i in range(6)]
    session = _session_ns(
        1,
        started_at=datetime(2026, 7, 22, 9, 30),
        bean="Ethiopia",
        target_d50_um=400,
        target_tolerance_um=50,
        runs=runs,
    )
    burr_set = _burr_set_ns(9, sessions=[session])
    grinder = _grinder_ns(3, burr_sets=[burr_set])

    sidebar.set_collections([grinder])

    session_item = _burr_item(sidebar).child(0)
    assert session_item.text() == "2026-07-22 · Ethiopia · 400±50 µm · 6 shots"


def test_session_label_degrades_cleanly_without_bean_or_target(qtbot):
    sidebar = Sidebar()
    qtbot.addWidget(sidebar)
    session = _session_ns(2, started_at=datetime(2026, 7, 22), bean=None, target_d50_um=None, runs=[])
    burr_set = _burr_set_ns(9, sessions=[session])
    grinder = _grinder_ns(3, burr_sets=[burr_set])

    sidebar.set_collections([grinder])

    label = _burr_item(sidebar).child(0).text()
    assert "None" not in label
    assert label == "2026-07-22 · 0 shots"


def test_session_label_target_without_tolerance_omits_the_plus_minus(qtbot):
    sidebar = Sidebar()
    qtbot.addWidget(sidebar)
    session = _session_ns(2, started_at=datetime(2026, 7, 22), target_d50_um=400, target_tolerance_um=None, runs=[])
    burr_set = _burr_set_ns(9, sessions=[session])
    grinder = _grinder_ns(3, burr_sets=[burr_set])

    sidebar.set_collections([grinder])

    assert _burr_item(sidebar).child(0).text() == "2026-07-22 · 400 µm · 0 shots"


def test_session_label_singular_shot_count(qtbot):
    sidebar = Sidebar()
    qtbot.addWidget(sidebar)
    session = _session_ns(2, started_at=datetime(2026, 7, 22), runs=[_run_ns(1)])
    burr_set = _burr_set_ns(9, sessions=[session])
    grinder = _grinder_ns(3, burr_sets=[burr_set])

    sidebar.set_collections([grinder])

    assert _burr_item(sidebar).child(0).text() == "2026-07-22 · 1 shot"


def test_active_session_carries_a_data_role_not_a_hardcoded_color(qtbot):
    sidebar = Sidebar()
    qtbot.addWidget(sidebar)
    active_session = _session_ns(1, started_at=datetime(2026, 7, 22), ended_at=None, runs=[])
    ended_session = _session_ns(2, started_at=datetime(2026, 7, 20), ended_at=datetime(2026, 7, 21), runs=[])
    burr_set = _burr_set_ns(9, sessions=[active_session, ended_session])
    grinder = _grinder_ns(3, burr_sets=[burr_set])

    sidebar.set_collections([grinder])

    burr_item = _burr_item(sidebar)
    active_item = burr_item.child(0)
    ended_item = burr_item.child(1)

    assert active_item.data(NODE_ACTIVE_ROLE) is True
    assert ended_item.data(NODE_ACTIVE_ROLE) is False
    assert active_item.font().bold() is True
    assert ended_item.font().bold() is False


def test_repeated_set_collections_does_not_leak_child_widgets(qtbot):
    """Regression test for a confirmed leak in an earlier version of this file: it rendered
    each session row via ``tree.setIndexWidget(index, QLabel(...))`` so the "active" look could
    be a QSS dynamic property. ``set_collections`` rebuilds the whole tree on every
    collection-mutating action (new run, delete, rename, ...) — exactly `MainWindow`'s real
    usage pattern — and ``QStandardItemModel.clear()`` does not release widgets attached via
    ``setIndexWidget``, so every rebuild orphaned another full set of session-row ``QLabel``s as
    permanent, invisible children of the tree's viewport. The fix (see ``_mark_active_session``)
    stopped using a per-row widget at all, which should make this structurally impossible."""
    sidebar = Sidebar()
    qtbot.addWidget(sidebar)
    session = _session_ns(1, started_at=datetime(2026, 7, 22), ended_at=None, runs=[])
    burr_set = _burr_set_ns(9, sessions=[session])
    grinder = _grinder_ns(3, burr_sets=[burr_set])

    for _ in range(3):
        sidebar.set_collections([grinder])

    assert sidebar.tree.viewport().findChildren(QLabel) == []


def test_resume_session_action_is_enabled_only_for_the_newest_session(qtbot):
    sidebar = Sidebar()
    qtbot.addWidget(sidebar)
    newest = _session_ns(2, started_at=datetime(2026, 7, 22), runs=[])
    older = _session_ns(1, started_at=datetime(2026, 7, 10), runs=[])
    # Callers hand sessions newest-first (as repository.list_sessions does); position 0 is
    # the only one the sidebar treats as resumable.
    burr_set = _burr_set_ns(9, sessions=[newest, older])
    grinder = _grinder_ns(3, burr_sets=[burr_set])
    sidebar.set_collections([grinder])

    burr_item = _burr_item(sidebar)
    newest_pos = sidebar.tree.visualRect(burr_item.child(0).index()).center()
    older_pos = sidebar.tree.visualRect(burr_item.child(1).index()).center()

    with qtbot.waitSignal(sidebar.resume_session_requested) as blocker:
        sidebar._show_context_menu(newest_pos)
        resume_action = next(a for a in sidebar._context_menu.actions() if a.text() == "Resume Session")
        assert resume_action.isEnabled()
        resume_action.trigger()
    assert blocker.args == [2]

    sidebar._show_context_menu(older_pos)
    resume_action = next(a for a in sidebar._context_menu.actions() if a.text() == "Resume Session")
    assert not resume_action.isEnabled()


def test_resume_action_stays_enabled_for_an_ended_but_newest_session(qtbot):
    """The gate is "most recent for its burr set," not "active" — spec §3 names this
    explicitly, and SessionController.resume_session never checks ended_at either."""
    sidebar = Sidebar()
    qtbot.addWidget(sidebar)
    newest_but_ended = _session_ns(2, started_at=datetime(2026, 7, 22), ended_at=datetime(2026, 7, 22), runs=[])
    older = _session_ns(1, started_at=datetime(2026, 7, 10), runs=[])
    burr_set = _burr_set_ns(9, sessions=[newest_but_ended, older])
    grinder = _grinder_ns(3, burr_sets=[burr_set])
    sidebar.set_collections([grinder])

    newest_pos = sidebar.tree.visualRect(_burr_item(sidebar).child(0).index()).center()
    sidebar._show_context_menu(newest_pos)
    resume_action = next(a for a in sidebar._context_menu.actions() if a.text() == "Resume Session")
    assert resume_action.isEnabled()


def test_resume_session_requested_wires_to_session_controller_and_switches_mode(qtbot, session_factory):
    with session_scope(session_factory) as session:
        grinder = repository.create_grinder(session, "Niche Zero")
        burr_set = repository.create_burr_set(session, grinder.id, "Mazzer 63mm")
        sess = repository.create_session(session, burr_set.id, bean="Ethiopia")
        session_id = sess.id

    window = MainWindow(session_factory=session_factory)
    qtbot.addWidget(window)

    window._resume_session(session_id)

    assert window.session_controller.active_session.id == session_id
    assert window.stack.currentIndex() == SESSION


# ---------------------------------------------------------------------------
# Phase 7b-1: Rename (previously stubbed)
# ---------------------------------------------------------------------------
def test_rename_grinder_updates_the_database(qtbot, monkeypatch, session_factory):
    grinder_id, _burr_set_id, _run_id = _seed_collection(session_factory)
    window = MainWindow(session_factory=session_factory)
    qtbot.addWidget(window)

    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *args, **kwargs: ("Baratza Encore", True)))
    window._rename_requested(NODE_GRINDER, grinder_id)

    with session_scope(session_factory) as session:
        assert repository.get_grinder(session, grinder_id).name == "Baratza Encore"


def test_rename_burr_set_updates_the_database(qtbot, monkeypatch, session_factory):
    _grinder_id, burr_set_id, _run_id = _seed_collection(session_factory)
    window = MainWindow(session_factory=session_factory)
    qtbot.addWidget(window)

    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *args, **kwargs: ("SSP MP", True)))
    window._rename_requested(NODE_BURR_SET, burr_set_id)

    with session_scope(session_factory) as session:
        assert repository.get_burr_set(session, burr_set_id).name == "SSP MP"


def test_rename_session_edits_its_bean(qtbot, monkeypatch, session_factory):
    with session_scope(session_factory) as session:
        grinder = repository.create_grinder(session, "Niche Zero")
        burr_set = repository.create_burr_set(session, grinder.id, "Mazzer 63mm")
        sess = repository.create_session(session, burr_set.id, bean="Ethiopia")
        session_id = sess.id

    window = MainWindow(session_factory=session_factory)
    qtbot.addWidget(window)

    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *args, **kwargs: ("Kenya AA", True)))
    window._rename_requested(NODE_SESSION, session_id)

    with session_scope(session_factory) as session:
        assert repository.get_session(session, session_id).bean == "Kenya AA"


def test_rename_whitespace_only_input_writes_nothing(qtbot, monkeypatch, session_factory):
    grinder_id, _burr_set_id, _run_id = _seed_collection(session_factory)
    window = MainWindow(session_factory=session_factory)
    qtbot.addWidget(window)

    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *args, **kwargs: ("   ", True)))
    window._rename_requested(NODE_GRINDER, grinder_id)

    with session_scope(session_factory) as session:
        assert repository.get_grinder(session, grinder_id).name == "Niche Zero"


def test_rename_cancelled_dialog_writes_nothing(qtbot, monkeypatch, session_factory):
    grinder_id, _burr_set_id, _run_id = _seed_collection(session_factory)
    window = MainWindow(session_factory=session_factory)
    qtbot.addWidget(window)

    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *args, **kwargs: ("New Name", False)))
    window._rename_requested(NODE_GRINDER, grinder_id)

    with session_scope(session_factory) as session:
        assert repository.get_grinder(session, grinder_id).name == "Niche Zero"


# ---------------------------------------------------------------------------
# Phase 7b-1: removed affordances (spec §1/§3)
# ---------------------------------------------------------------------------
def test_removed_affordances_are_gone(qtbot):
    sidebar = Sidebar()
    qtbot.addWidget(sidebar)

    assert not hasattr(sidebar, "new_analysis_button")
    assert not hasattr(sidebar, "drop_card")
    assert not hasattr(sidebar, "advanced_button")
    assert not hasattr(sidebar, "advanced_panel")
    assert sidebar.findChildren(QPushButton) == []
    assert sidebar.findChildren(QToolButton) == []
    assert not hasattr(sidebar, "new_analysis_requested")
    assert not hasattr(sidebar, "image_dropped")
    assert not hasattr(sidebar, "advanced_settings_changed")
