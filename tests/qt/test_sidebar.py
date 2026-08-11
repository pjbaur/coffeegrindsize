"""Phase F Qt sidebar + run lifecycle tests. Phase 7b-1 adds the Session level (spec §3/§4)."""

from __future__ import annotations

import os
from datetime import datetime
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PIL import Image
from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtWidgets import QInputDialog, QLabel, QPushButton, QToolButton
from sqlalchemy.orm import Session, sessionmaker

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from groundscope.data import repository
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
    """Double-clicking a run node opens it, regardless of which collection view built the tree.

    Previously exercised via the flat ``set_run_list`` smart-collection path, retired by 7b-2
    along with the Library workspace it served (spec §3 collections are Grinder > Burr Set >
    Session > Run only). ``_activate_index``'s NODE_RUN branch is unchanged and still live for
    every real tree ``set_collections`` builds, so this now goes through that path instead.
    """
    sidebar = Sidebar()
    qtbot.addWidget(sidebar)
    run = SimpleNamespace(id=42, session_id=None, captured_at=None, grind_setting="12", favorite=False)
    burr_set = SimpleNamespace(id=1, name="Test Burrs", rotation_count=None, sessions=[], runs=[run])
    grinder = SimpleNamespace(id=1, name="Test Grinder", burr_sets=[burr_set])
    sidebar.set_collections([grinder])
    run_index = sidebar.model.item(2).child(0).child(0).index()

    with qtbot.waitSignal(sidebar.run_open_requested) as blocker:
        sidebar._activate_index(run_index)

    assert blocker.args == [42]


def test_main_window_open_run_shows_the_run_detail_pane(qtbot, tmp_path, session_factory):
    """7b-2: "Open Run" swaps the detail side to the Run pane instead of loading the image into
    a Library analysis workspace (which no longer exists — see test_phase_d)."""
    image_path = tmp_path / "stored.png"
    Image.new("RGB", (26, 18), (255, 255, 255)).save(image_path)
    _grinder_id, _burr_set_id, run_id = _seed_collection(session_factory, str(image_path))
    window = MainWindow(session_factory=session_factory)
    qtbot.addWidget(window)

    window.library_view.sidebar.run_open_requested.emit(run_id)

    library = window.library_view
    assert library.detail_stack.currentWidget() is library.run_pane
    assert library.run_pane.run_id == run_id
    assert library.run_pane.d50_label.text() == "500 µm"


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


# ---------------------------------------------------------------------------
# Cross-session compare: multi-select (spec 2026-08-10 compare overlay)
# ---------------------------------------------------------------------------
def _compare_tree(qtbot, n_sessions: int) -> Sidebar:
    sidebar = Sidebar()
    qtbot.addWidget(sidebar)
    sessions = [
        _session_ns(100 + i, started_at=datetime(2026, 7, 10 + i), runs=[_run_ns(200 + i, session_id=100 + i)])
        for i in range(n_sessions)
    ]
    burr_set = _burr_set_ns(9, sessions=sessions)
    grinder = _grinder_ns(3, burr_sets=[burr_set])
    sidebar.set_collections([grinder])
    return sidebar


def _session_index(sidebar: Sidebar, row: int):
    return _burr_item(sidebar).child(row).index()


def test_cmd_clicking_two_sessions_emits_compare_requested_in_click_order(qtbot):
    sidebar = _compare_tree(qtbot, 3)
    sidebar.tree.setCurrentIndex(_session_index(sidebar, 1))  # click 101 first
    with qtbot.waitSignal(sidebar.compare_requested) as blocker:
        sidebar.tree.selectionModel().select(_session_index(sidebar, 0), QItemSelectionModel.SelectionFlag.Select)
    assert blocker.args == [[101, 100]]


def test_a_third_session_extends_the_compare(qtbot):
    sidebar = _compare_tree(qtbot, 3)
    sidebar.tree.setCurrentIndex(_session_index(sidebar, 0))
    sidebar.tree.selectionModel().select(_session_index(sidebar, 1), QItemSelectionModel.SelectionFlag.Select)
    with qtbot.waitSignal(sidebar.compare_requested) as blocker:
        sidebar.tree.selectionModel().select(_session_index(sidebar, 2), QItemSelectionModel.SelectionFlag.Select)
    assert blocker.args == [[100, 101, 102]]


def test_a_fifth_session_is_refused_and_reports_the_cap(qtbot):
    sidebar = _compare_tree(qtbot, 5)
    sidebar.tree.setCurrentIndex(_session_index(sidebar, 0))
    model = sidebar.tree.selectionModel()
    for row in range(1, 4):
        model.select(_session_index(sidebar, row), QItemSelectionModel.SelectionFlag.Select)
    with qtbot.waitSignal(sidebar.compare_limit_hit):
        model.select(_session_index(sidebar, 4), QItemSelectionModel.SelectionFlag.Select)
    selected_sessions = [
        index for index in model.selectedIndexes() if index.data(NODE_KIND_ROLE) == NODE_SESSION
    ]
    assert len(selected_sessions) == 4
    assert not model.isSelected(_session_index(sidebar, 4))


def test_non_session_nodes_do_not_join_the_compare(qtbot):
    sidebar = _compare_tree(qtbot, 2)
    run_index = _burr_item(sidebar).child(0).child(0).index()  # run 200 under session 100
    sidebar.tree.setCurrentIndex(_session_index(sidebar, 0))
    sidebar.tree.selectionModel().select(_session_index(sidebar, 1), QItemSelectionModel.SelectionFlag.Select)
    with qtbot.waitSignal(sidebar.compare_requested) as blocker:
        sidebar.tree.selectionModel().select(run_index, QItemSelectionModel.SelectionFlag.Select)
    assert blocker.args == [[100, 101]]


def test_deselecting_down_to_one_session_emits_its_single_node_signal(qtbot):
    sidebar = _compare_tree(qtbot, 2)
    sidebar.tree.setCurrentIndex(_session_index(sidebar, 0))
    sidebar.tree.selectionModel().select(_session_index(sidebar, 1), QItemSelectionModel.SelectionFlag.Select)
    with qtbot.waitSignal(sidebar.session_selected) as blocker:
        sidebar.tree.selectionModel().select(_session_index(sidebar, 0), QItemSelectionModel.SelectionFlag.Deselect)
    assert blocker.args == [101]


def test_a_plain_click_after_a_compare_collapses_to_single_selection(qtbot):
    sidebar = _compare_tree(qtbot, 3)
    sidebar.tree.setCurrentIndex(_session_index(sidebar, 0))
    sidebar.tree.selectionModel().select(_session_index(sidebar, 1), QItemSelectionModel.SelectionFlag.Select)
    with qtbot.waitSignal(sidebar.session_selected) as blocker:
        sidebar.tree.setCurrentIndex(_session_index(sidebar, 2))  # setCurrentIndex is ClearAndSelect
    assert blocker.args == [102]
    selected = sidebar.tree.selectionModel().selectedIndexes()
    assert len(selected) == 1


def test_single_selection_signals_still_flow_for_every_node_kind(qtbot):
    sidebar = _compare_tree(qtbot, 2)
    with qtbot.waitSignal(sidebar.burr_set_selected) as blocker:
        sidebar.tree.setCurrentIndex(_burr_item(sidebar).index())
    assert blocker.args == [9]
    with qtbot.waitSignal(sidebar.grinder_selected) as blocker:
        sidebar.tree.setCurrentIndex(sidebar.model.item(2).index())
    assert blocker.args == [3]
    with qtbot.waitSignal(sidebar.all_samples_requested):
        sidebar.select_all_samples()


def test_a_rejected_over_cap_selection_moves_current_index_off_the_trimmed_node(qtbot):
    """A real Cmd/Ctrl-click in ExtendedSelection moves currentIndex to the clicked row even
    when that click only toggles the selection (no Shift held) — including when the click's
    selection is then rejected by the cap trim. Left stale, a later ambiguous selection change
    (0 selected, here) would fall back to currentIndex() and emit for the rejected, deselected
    node instead of a session still part of the compare.

    A raw ``selectionModel().select(index, Select | Current)`` call does *not* reproduce this:
    Qt's ``Current`` flag has drag-selection replace semantics there (each call replaces the
    previous ``Current``-tagged range instead of adding to it), unlike a real click. Only an
    actual simulated mouse click reproduces the currentIndex staleness this test guards.
    """
    sidebar = _compare_tree(qtbot, 5)

    def ctrl_click(row: int) -> None:
        qtbot.mouseClick(
            sidebar.tree.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.ControlModifier,
            sidebar.tree.visualRect(_session_index(sidebar, row)).center(),
        )

    for row in range(4):
        ctrl_click(row)
    fifth = _session_index(sidebar, 4)
    with qtbot.waitSignal(sidebar.compare_limit_hit):
        ctrl_click(4)  # over the cap; the trim rejects it but Qt has already moved current here
    assert sidebar.tree.currentIndex() != fifth

    with qtbot.waitSignal(sidebar.session_selected) as blocker:
        sidebar.tree.selectionModel().clearSelection()
    assert blocker.args == [103]
