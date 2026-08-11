"""Phase 7b-2 Library mode: tree + detail panes, delete cascades, inspect drawer (spec §3/§6).

Offscreen, in-memory DB. Runs are written straight to the database with
``repository.create_run`` wherever the test is about *presentation* — running real detection to
produce them would be seconds of work none of these assertions look at. The two tests that are
about re-analysis (the inspect drawer's successor role for the retired Analyze menu) run the
real pipeline over the synthetic two-circles image, with the same calibration constants
``tests/qt/test_session_controller.py`` uses.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime
from typing import Any

import pytest
from PIL import Image
from sqlalchemy.orm import Session, sessionmaker

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox

from groundscope.data import repository, storage
from groundscope.data.db import session_scope
from groundscope.qt.main_window import MainWindow
from groundscope.qt.widgets.mode_switch import LIBRARY, SESSION
from groundscope.qt.widgets.sidebar import NODE_BURR_SET, NODE_GRINDER, NODE_RUN, NODE_SESSION

_CALIBRATION_PARAMS = {
    "quick": True,
    "min_surface": 3.0,
    "max_cluster_axis": 100.0,
    "min_roundness": 0.0,
    "reference_threshold": 0.4,
    "maxcost": 0.35,
}
_CALIBRATION_THRESHOLD = 58.8
_CALIBRATION_PIXEL_SCALE = 10.0

_PSD = {"edges_um": [100.0, 200.0, 400.0], "mass_frac": [0.4, 0.6]}


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture()
def seeded(session_factory: sessionmaker[Session]) -> dict[str, Any]:
    """Grinder → burr set → two sessions → runs, plus one legacy run with NULL ``session_id``."""
    with session_scope(session_factory) as db:
        grinder = repository.create_grinder(db, "Niche Zero")
        burr_set = repository.create_burr_set(db, grinder.id, "Mazzer 63mm", rotation_count=12)

        older = repository.create_session(
            db, burr_set.id, bean="Kenya", target_d50_um=500.0, target_tolerance_um=25.0, pixel_scale=10.0
        )
        older.started_at = datetime(2026, 7, 10, 9, 0)
        older.ended_at = datetime(2026, 7, 10, 10, 0)

        newest = repository.create_session(
            db,
            burr_set.id,
            bean="Ethiopia",
            target_d50_um=400.0,
            target_tolerance_um=50.0,
            pixel_scale=21.4,
            threshold=_CALIBRATION_THRESHOLD,
            params_json=dict(_CALIBRATION_PARAMS),
        )
        newest.started_at = datetime(2026, 7, 20, 9, 0)
        newest.ended_at = datetime(2026, 7, 20, 11, 0)

        older_run = _run(db, burr_set.id, older.id, captured_at=datetime(2026, 7, 10, 9, 30), d50_um=520.0)
        hit = _run(
            db,
            burr_set.id,
            newest.id,
            captured_at=datetime(2026, 7, 20, 9, 30),
            grind_setting="6.0",
            d50_um=410.0,
            span=1.5,
            quality_score=80,
            quality_label="Good",
        )
        miss = _run(
            db,
            burr_set.id,
            newest.id,
            captured_at=datetime(2026, 7, 20, 10, 0),
            grind_setting="8.0",
            d50_um=700.0,
            span=2.4,
            quality_score=40,
            quality_label="Fair",
            favorite=True,
        )
        excluded = _run(
            db,
            burr_set.id,
            newest.id,
            captured_at=datetime(2026, 7, 20, 10, 30),
            grind_setting="9.0",
            d50_um=300.0,
            excluded=True,
        )
        legacy = _run(db, burr_set.id, None, captured_at=datetime(2025, 1, 1, 8, 0), grind_setting="12", d50_um=650.0)

        return {
            "grinder_id": grinder.id,
            "burr_set_id": burr_set.id,
            "older_session_id": older.id,
            "newest_session_id": newest.id,
            "older_run_id": older_run,
            "hit_run_id": hit,
            "miss_run_id": miss,
            "excluded_run_id": excluded,
            "legacy_run_id": legacy,
        }


@pytest.fixture()
def window(qtbot, session_factory, data_dir) -> MainWindow:
    widget = MainWindow(session_factory=session_factory)
    qtbot.addWidget(widget)
    widget.resize(1200, 800)
    return widget


def _run(db, burr_set_id: int, session_id: int | None, **fields: Any) -> int:
    defaults = dict(
        image_path="/nonexistent/shot.png",
        thumbnail_path=None,
        captured_at=datetime(2026, 7, 20, 12, 0, 0),
        grind_setting="6.0",
        d50_um=400.0,
        span=1.5,
        n_particles=12,
        quality_score=70,
        quality_label="Good",
        psd_json=dict(_PSD),
        session_id=session_id,
        excluded=False,
    )
    defaults.update(fields)
    return repository.create_run(db, burr_set_id=burr_set_id, **defaults).id


def _run_with_real_files(db, burr_set_id: int, session_id: int | None, tmp_path, *, name: str, **fields):
    """Like ``_run``, but ``image_path``/``thumbnail_path`` point at real copied-in files.

    Phase 8b.1's orphaned-asset cleanup needs files that actually exist in ``storage`` to prove
    they get removed; ``_run``'s fake ``/nonexistent/shot.png`` paths (deliberately outside
    storage) exercise the "refuse to delete anything outside the managed dirs" guard instead.
    """
    src = tmp_path / name
    Image.new("RGB", (8, 8), (255, 255, 255)).save(src)
    image = storage.copy_image_into_storage(src)
    thumb = storage.make_thumbnail(image)
    run_id = _run(db, burr_set_id, session_id, image_path=str(image), thumbnail_path=str(thumb), **fields)
    return run_id, image, thumb


def _line_count(chart) -> int:  # noqa: ANN001
    """Total plotted lines across the chart's axes (the empty state plots none)."""
    return sum(len(ax.lines) for ax in chart._figure.axes)


def _accept_next_question(monkeypatch, answer: QMessageBox.StandardButton) -> list[str]:
    """Patch ``QMessageBox.question`` to ``answer``, capturing the prompts it was shown."""
    prompts: list[str] = []

    def fake_question(_parent, _title, text, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003
        prompts.append(text)
        return answer

    monkeypatch.setattr(QMessageBox, "question", staticmethod(fake_question))
    return prompts


# ---------------------------------------------------------------------------
# 7b-2.1 — each node kind swaps to its own detail pane
# ---------------------------------------------------------------------------
def test_nothing_selected_shows_the_placeholder_pane(window):
    library = window.library_view
    assert library.detail_stack.currentWidget() is library.placeholder_pane


def test_selecting_a_run_shows_the_run_pane_with_its_metrics(window, seeded):
    library = window.library_view
    library.sidebar.run_selected.emit(seeded["hit_run_id"])

    assert library.detail_stack.currentWidget() is library.run_pane
    assert library.run_pane.run_id == seeded["hit_run_id"]
    assert library.run_pane.d50_label.text() == "410 µm"
    assert library.run_pane.span_label.text() == "1.50"
    assert library.run_pane.particles_label.text() == "12"
    assert library.run_pane.quality_label.text() == "80 · Good"
    assert _line_count(library.run_pane.psd_chart) == 1  # exactly this run's curve


def test_selecting_a_session_shows_the_session_pane(window, seeded):
    """7b-1 emitted ``session_selected`` with nothing connected; this is its consumer."""
    library = window.library_view
    library.sidebar.session_selected.emit(seeded["newest_session_id"])

    assert library.detail_stack.currentWidget() is library.session_pane
    assert library.session_pane.session_id == seeded["newest_session_id"]
    assert "Ethiopia" in library.session_pane.summary_label.text()
    assert "400±50 µm" in library.session_pane.summary_label.text()
    assert "21.4 px/mm" in library.session_pane.summary_label.text()


def test_selecting_a_burr_set_shows_its_sessions_and_drift_chart(window, seeded):
    library = window.library_view
    library.sidebar.burr_set_selected.emit(seeded["burr_set_id"])

    assert library.detail_stack.currentWidget() is library.burr_set_pane
    assert library.burr_set_pane.session_table.rowCount() == 2
    # Newest first, matching repository.list_sessions.
    assert library.burr_set_pane.session_table.item(0, 1).text() == "Ethiopia"
    assert library.burr_set_pane.session_table.item(1, 1).text() == "Kenya"
    assert library.burr_set_pane.session_table.item(0, 3).text() == "3"  # incl. the excluded run
    # Drift chart (2026-08-10 spec): "6.0" appears in both sessions → one line, oldest → newest.
    # "8.0" is single-session, "9.0" is excluded, and the legacy run has no session — all dropped.
    ax = library.burr_set_pane.drift_chart._figure.axes[0]
    assert len(ax.lines) == 1
    assert list(ax.lines[0].get_xdata()) == [1, 2]
    assert list(ax.lines[0].get_ydata()) == [520.0, 410.0]
    assert [t.get_text() for t in ax.get_legend().get_texts()] == ["6.0"]


def test_selecting_a_grinder_shows_a_flat_run_table(window, seeded):
    library = window.library_view
    library.sidebar.grinder_selected.emit(seeded["grinder_id"])

    assert library.detail_stack.currentWidget() is library.run_table_pane
    assert library.run_table_pane.title_label.text() == "Niche Zero"
    assert len(library.run_table_pane.displayed_run_ids()) == 5  # every run under the grinder


def test_all_samples_and_favorites_fill_the_flat_table(window, seeded):
    library = window.library_view

    library.sidebar.all_samples_requested.emit()
    assert library.detail_stack.currentWidget() is library.run_table_pane
    assert library.run_table_pane.title_label.text() == "All Samples"
    assert len(library.run_table_pane.displayed_run_ids()) == 5

    library.sidebar.favorites_requested.emit()
    assert library.run_table_pane.title_label.text() == "Favorites"
    assert library.run_table_pane.displayed_run_ids() == [seeded["miss_run_id"]]


def test_a_legacy_run_with_no_session_is_reachable_and_renders(window, seeded):
    """Pre-redesign rows keep ``session_id`` NULL (spec §4) and must not become unopenable."""
    library = window.library_view
    library.sidebar.run_selected.emit(seeded["legacy_run_id"])

    assert library.detail_stack.currentWidget() is library.run_pane
    assert library.run_pane.run_id == seeded["legacy_run_id"]
    assert library.run_pane.d50_label.text() == "650 µm"
    assert _line_count(library.run_pane.psd_chart) == 1


# ---------------------------------------------------------------------------
# 7b-2.2 — pane content
# ---------------------------------------------------------------------------
def test_edited_badge_appears_only_for_an_edited_run(window, seeded, session_factory):
    library = window.library_view

    library.sidebar.run_selected.emit(seeded["hit_run_id"])
    assert library.run_pane.edited_badge.isHidden()

    with session_scope(session_factory) as db:
        repository.update_run(db, seeded["hit_run_id"], edited=True)
    library.refresh()

    assert not library.run_pane.edited_badge.isHidden()


def test_session_pane_charts_and_run_table_cover_every_run_including_excluded(window, seeded):
    library = window.library_view
    library.sidebar.session_selected.emit(seeded["newest_session_id"])

    pane = library.session_pane
    # Three runs in the session; the excluded one is in the table but dropped by both charts.
    assert pane.run_table.rowCount() == 3
    assert _line_count(pane.psd_chart) == 2
    assert _line_count(pane.trend_chart) == 1  # one D50 series across the included runs
    settings = [pane.run_table.item(row, 0).text() for row in range(pane.run_table.rowCount())]
    assert set(settings) == {"6.0", "8.0", "9.0"}
    excluded_column = [pane.run_table.item(row, 4).text() for row in range(pane.run_table.rowCount())]
    assert excluded_column.count("Yes") == 1


def test_session_pane_marks_hit_and_miss_against_the_target(window, seeded):
    library = window.library_view
    library.sidebar.session_selected.emit(seeded["newest_session_id"])

    pane = library.session_pane
    by_setting = {
        pane.run_table.item(row, 0).text(): pane.run_table.item(row, 3).text()
        for row in range(pane.run_table.rowCount())
    }
    assert by_setting["6.0"] == "Hit"  # 410 µm, target 400±50
    assert by_setting["8.0"] == "Miss"  # 700 µm


def test_resume_button_shows_only_for_the_most_recent_session(window, seeded):
    library = window.library_view

    library.sidebar.session_selected.emit(seeded["newest_session_id"])
    assert not library.session_pane.resume_button.isHidden()

    library.sidebar.session_selected.emit(seeded["older_session_id"])
    assert library.session_pane.resume_button.isHidden()


def test_resume_button_resumes_the_session_and_switches_mode(window, seeded, qtbot):
    library = window.library_view
    library.sidebar.session_selected.emit(seeded["newest_session_id"])

    library.session_pane.resume_button.click()

    assert window.session_controller.active_session.id == seeded["newest_session_id"]
    assert window.stack.currentIndex() == SESSION


def test_flat_table_sorts_numerically_not_lexicographically(window, seeded):
    """Cells display formatted text ("1000 µm" sorts before "512 µm" as a string), so the proxy
    sorts on the raw value carried under ``SORT_ROLE`` instead."""
    library = window.library_view
    library.sidebar.all_samples_requested.emit()
    table = library.run_table_pane.table

    table.sortByColumn(2, Qt.SortOrder.AscendingOrder)  # D50
    ascending = library.run_table_pane.displayed_run_ids()
    table.sortByColumn(2, Qt.SortOrder.DescendingOrder)
    descending = library.run_table_pane.displayed_run_ids()

    assert ascending != descending
    assert ascending == list(reversed(descending))
    assert ascending[0] == seeded["excluded_run_id"]  # 300 µm, the smallest
    assert ascending[-1] == seeded["miss_run_id"]  # 700 µm, the largest


def test_double_clicking_a_flat_table_row_opens_the_run_pane(window, seeded):
    library = window.library_view
    library.sidebar.all_samples_requested.emit()

    library.run_table_pane.run_activated.emit(seeded["hit_run_id"])

    assert library.detail_stack.currentWidget() is library.run_pane
    assert library.run_pane.run_id == seeded["hit_run_id"]


def test_double_clicking_a_burr_sets_session_row_drills_into_it(window, seeded):
    library = window.library_view
    library.sidebar.burr_set_selected.emit(seeded["burr_set_id"])

    library.burr_set_pane.session_activated.emit(seeded["older_session_id"])

    assert library.detail_stack.currentWidget() is library.session_pane
    assert library.session_pane.session_id == seeded["older_session_id"]


# ---------------------------------------------------------------------------
# 7b-2.2 — "Start Session", the empty-library entry point (spec §1)
# ---------------------------------------------------------------------------
def test_start_session_button_shows_when_no_session_is_active(window, seeded):
    assert window.stack.currentIndex() == LIBRARY  # launch rule: nothing active
    assert not window.library_view.start_session_row.isHidden()


def test_start_session_button_hides_once_a_session_is_running(window, seeded):
    window.session_controller.resume_session(seeded["newest_session_id"])
    assert window.library_view.start_session_row.isHidden()

    window.session_controller.end_session()
    assert not window.library_view.start_session_row.isHidden()


def test_start_session_button_opens_the_new_session_dialog(window, seeded, monkeypatch):
    from groundscope.qt import main_window as module

    constructed: list[int | None] = []

    class RejectingDialog:
        def __init__(self, _grinders=None, *, selected_burr_set_id=None, parent=None):  # noqa: ANN001
            constructed.append(selected_burr_set_id)

        def exec(self):  # noqa: ANN201
            return 0  # QDialog.DialogCode.Rejected

    monkeypatch.setattr(module, "NewSessionDialog", RejectingDialog)
    window.library_view.start_session_button.click()

    assert len(constructed) == 1


def test_burr_set_new_session_action_preselects_that_burr_set(window, seeded, monkeypatch):
    """7b-2.4 replaced the burr-set node's "New Run" (which needed the retired Library
    workspace) with "New Session" — the only route by which a run gets recorded there now."""
    from groundscope.qt import main_window as module

    constructed: list[int | None] = []

    class RejectingDialog:
        def __init__(self, _grinders=None, *, selected_burr_set_id=None, parent=None):  # noqa: ANN001
            constructed.append(selected_burr_set_id)

        def exec(self):  # noqa: ANN201
            return 0  # QDialog.DialogCode.Rejected

    monkeypatch.setattr(module, "NewSessionDialog", RejectingDialog)
    window.library_view.sidebar.new_session_requested.emit(seeded["burr_set_id"])

    assert constructed == [seeded["burr_set_id"]]


def test_new_session_from_the_menu_does_not_read_the_actions_checked_flag(window, seeded, monkeypatch):
    """``QAction.triggered`` carries a ``checked`` bool. A slot that accepted it would take
    ``False`` as a burr-set id — a valid ``int`` in Python, and silently the wrong one."""
    from groundscope.qt import main_window as module

    constructed: list[int | None] = []

    class RejectingDialog:
        def __init__(self, _grinders=None, *, selected_burr_set_id=None, parent=None):  # noqa: ANN001
            constructed.append(selected_burr_set_id)

        def exec(self):  # noqa: ANN201
            return 0

    monkeypatch.setattr(module, "NewSessionDialog", RejectingDialog)
    window.library_view.sidebar.burr_set_selected.emit(seeded["burr_set_id"])
    # Every intermediate is held in a local. PySide6 ties the submenu's lifetime to its
    # top-level QAction wrapper, so letting ``menuBar().actions()`` fall out of scope between
    # steps deletes the QMenu out from under the action we are about to trigger.
    menu_bar_actions = window.menuBar().actions()
    file_menu = menu_bar_actions[0].menu()
    file_actions = file_menu.actions()
    new_session_action = next(action for action in file_actions if action.text() == "&New Session...")

    new_session_action.trigger()

    assert constructed == [seeded["burr_set_id"]]


# ---------------------------------------------------------------------------
# 7b-2.3 — delete cascades, confirmed, naming what goes (spec §6)
# ---------------------------------------------------------------------------
def test_deleting_a_session_confirms_and_cascades_to_its_runs(window, seeded, session_factory, monkeypatch):
    prompts = _accept_next_question(monkeypatch, QMessageBox.StandardButton.Yes)

    window.library_view.sidebar.delete_requested.emit(NODE_SESSION, seeded["newest_session_id"])

    assert "3 runs" in prompts[0]
    with session_scope(session_factory) as db:
        assert repository.get_session(db, seeded["newest_session_id"]) is None
        assert repository.get_run(db, seeded["hit_run_id"]) is None
        assert repository.get_run(db, seeded["excluded_run_id"]) is None
        # Everything outside the cascade survives.
        assert repository.get_run(db, seeded["older_run_id"]) is not None
        assert repository.get_run(db, seeded["legacy_run_id"]) is not None


def test_cancelling_a_session_delete_removes_nothing(window, seeded, session_factory, monkeypatch):
    _accept_next_question(monkeypatch, QMessageBox.StandardButton.No)

    window.library_view.sidebar.delete_requested.emit(NODE_SESSION, seeded["newest_session_id"])

    with session_scope(session_factory) as db:
        assert repository.get_session(db, seeded["newest_session_id"]) is not None
        assert repository.get_run(db, seeded["hit_run_id"]) is not None


def test_deleting_a_burr_set_names_its_sessions_and_runs_and_cascades(window, seeded, session_factory, monkeypatch):
    prompts = _accept_next_question(monkeypatch, QMessageBox.StandardButton.Yes)

    window.library_view.sidebar.delete_requested.emit(NODE_BURR_SET, seeded["burr_set_id"])

    assert "2 sessions" in prompts[0]
    assert "5 runs" in prompts[0]  # incl. the legacy run hanging off the burr set directly
    with session_scope(session_factory) as db:
        assert repository.get_burr_set(db, seeded["burr_set_id"]) is None
        assert repository.list_sessions(db, seeded["burr_set_id"]) == []
        assert repository.list_all_runs(db) == []
        assert repository.get_grinder(db, seeded["grinder_id"]) is not None


def test_deleting_a_grinder_names_everything_below_it_and_cascades(window, seeded, session_factory, monkeypatch):
    prompts = _accept_next_question(monkeypatch, QMessageBox.StandardButton.Yes)

    window.library_view.sidebar.delete_requested.emit(NODE_GRINDER, seeded["grinder_id"])

    assert "1 burr set" in prompts[0]
    assert "2 sessions" in prompts[0]
    assert "5 runs" in prompts[0]
    with session_scope(session_factory) as db:
        assert repository.get_grinder(db, seeded["grinder_id"]) is None
        assert repository.list_all_runs(db) == []


def test_deleting_a_run_confirms_and_leaves_its_siblings(window, seeded, session_factory, monkeypatch):
    prompts = _accept_next_question(monkeypatch, QMessageBox.StandardButton.Yes)

    window.library_view.sidebar.delete_requested.emit(NODE_RUN, seeded["hit_run_id"])

    assert "cannot be undone" in prompts[0]
    with session_scope(session_factory) as db:
        assert repository.get_run(db, seeded["hit_run_id"]) is None
        assert repository.get_run(db, seeded["miss_run_id"]) is not None


def test_deleting_the_active_session_warns_and_ends_it_first(window, seeded, session_factory, monkeypatch):
    """Deleting the row the controller is holding would leave the cockpit pointed at a session
    that no longer exists — still watching a folder for shots it could not save."""
    window.session_controller.resume_session(seeded["newest_session_id"])
    prompts = _accept_next_question(monkeypatch, QMessageBox.StandardButton.Yes)

    window.library_view.sidebar.delete_requested.emit(NODE_SESSION, seeded["newest_session_id"])

    assert "running right now" in prompts[0]
    assert window.session_controller.active_session is None
    with session_scope(session_factory) as db:
        assert repository.get_session(db, seeded["newest_session_id"]) is None


def test_deleting_a_burr_set_holding_the_active_session_ends_it_first(window, seeded, session_factory, monkeypatch):
    window.session_controller.resume_session(seeded["newest_session_id"])
    prompts = _accept_next_question(monkeypatch, QMessageBox.StandardButton.Yes)

    window.library_view.sidebar.delete_requested.emit(NODE_BURR_SET, seeded["burr_set_id"])

    assert "running right now" in prompts[0]
    assert window.session_controller.active_session is None


def test_deleting_a_run_removes_its_stored_image_and_thumbnail(window, seeded, session_factory, monkeypatch, tmp_path):
    """8b.1: the DB cascade alone leaves copied-in image/thumbnail files behind forever; the
    delete flow must remove them too, and only them (a sibling run's files must survive)."""
    with session_scope(session_factory) as db:
        run_id, image, thumb = _run_with_real_files(
            db, seeded["burr_set_id"], seeded["newest_session_id"], tmp_path, name="doomed.png"
        )
        _sibling_id, sibling_image, sibling_thumb = _run_with_real_files(
            db, seeded["burr_set_id"], seeded["newest_session_id"], tmp_path, name="sibling.png"
        )
    assert image.exists() and thumb.exists()

    _accept_next_question(monkeypatch, QMessageBox.StandardButton.Yes)
    window.library_view.sidebar.delete_requested.emit(NODE_RUN, run_id)

    with session_scope(session_factory) as db:
        assert repository.get_run(db, run_id) is None
    assert not image.exists()
    assert not thumb.exists()
    assert sibling_image.exists()
    assert sibling_thumb.exists()


def test_deleting_a_session_removes_every_one_of_its_runs_stored_files(
    window, seeded, session_factory, monkeypatch, tmp_path
):
    with session_scope(session_factory) as db:
        _r1, image1, thumb1 = _run_with_real_files(
            db, seeded["burr_set_id"], seeded["newest_session_id"], tmp_path, name="a.png"
        )
        _r2, image2, thumb2 = _run_with_real_files(
            db, seeded["burr_set_id"], seeded["newest_session_id"], tmp_path, name="b.png"
        )

    _accept_next_question(monkeypatch, QMessageBox.StandardButton.Yes)
    window.library_view.sidebar.delete_requested.emit(NODE_SESSION, seeded["newest_session_id"])

    with session_scope(session_factory) as db:
        assert repository.get_session(db, seeded["newest_session_id"]) is None
    for image, thumb in ((image1, thumb1), (image2, thumb2)):
        assert not image.exists()
        assert not thumb.exists()


def test_delete_drops_the_detail_pane_back_to_the_placeholder(window, seeded, monkeypatch):
    library = window.library_view
    library.sidebar.run_selected.emit(seeded["hit_run_id"])
    assert library.detail_stack.currentWidget() is library.run_pane

    _accept_next_question(monkeypatch, QMessageBox.StandardButton.Yes)
    library.sidebar.delete_requested.emit(NODE_RUN, seeded["hit_run_id"])

    assert library.detail_stack.currentWidget() is library.placeholder_pane


# ---------------------------------------------------------------------------
# 7b-2.4 — "Open Inspect": the retired Analyze menu's successor for a stored run
# ---------------------------------------------------------------------------
def test_open_inspect_opens_the_drawer_on_the_selected_run(window, seeded):
    library = window.library_view
    library.sidebar.run_selected.emit(seeded["hit_run_id"])

    library.run_pane.inspect_button.click()

    assert library.drawer.current_run_id == seeded["hit_run_id"]
    assert library.drawer.grind_setting_edit.text() == "6.0"
    # No AnalysisState is cached for a stored run, so the detection tools say why they're off
    # instead of presenting as live controls that do nothing.
    assert not library.drawer.region_button.isEnabled()
    assert not library.drawer.erase_button.isEnabled()
    assert "Re-analyze" in library.drawer.tools_hint_label.text()


def test_open_inspect_on_a_missing_run_reports_instead_of_raising(window, seeded):
    window.library_view.open_inspect(999_999)
    assert "not found" in window.statusBar().currentMessage()


def test_drawer_exclude_toggle_persists_and_repaints_the_pane(window, seeded, session_factory):
    library = window.library_view
    library.sidebar.session_selected.emit(seeded["newest_session_id"])
    library.open_inspect(seeded["hit_run_id"])

    library.drawer.exclude_button.setChecked(True)

    with session_scope(session_factory) as db:
        assert repository.get_run(db, seeded["hit_run_id"]).excluded is True
    # The session pane redrew: two of three runs are now excluded, so one curve is left.
    assert _line_count(library.session_pane.psd_chart) == 1


def test_drawer_grind_setting_edit_persists(window, seeded, session_factory):
    library = window.library_view
    library.open_inspect(seeded["hit_run_id"])

    library.drawer.grind_setting_edit.setText("7.5")
    library.drawer.grind_setting_edit.editingFinished.emit()

    with session_scope(session_factory) as db:
        assert repository.get_run(db, seeded["hit_run_id"]).grind_setting == "7.5"


def test_reanalyze_from_library_uses_the_runs_own_session_calibration(
    qtbot, window, session_factory, tmp_path, synthetic_two_circles_image, data_dir
):
    """The workflow 7b-2.4 hands the retired Analyze menu's re-analysis job to.

    ``reanalyze_run`` used to take its base params from whatever session was *active*. Library
    re-analyzes runs while a different session — or none — is active, so the base now comes from
    the run's own session row. Without that, this re-analysis would run with the default
    ``pixel_scale=None`` and fail in the metrics layer instead of reproducing the run.
    """
    image = tmp_path / "shot.png"
    synthetic_two_circles_image.save(image)
    with session_scope(session_factory) as db:
        grinder = repository.create_grinder(db, "Niche Zero")
        burr_set = repository.create_burr_set(db, grinder.id, "Mazzer 63mm")
        session = repository.create_session(
            db,
            burr_set.id,
            pixel_scale=_CALIBRATION_PIXEL_SCALE,
            threshold=_CALIBRATION_THRESHOLD,
            params_json=dict(_CALIBRATION_PARAMS),
        )
        run_id = _run(db, burr_set.id, session.id, image_path=str(image), n_particles=None, d50_um=None)

    library = window.library_view
    assert window.session_controller.active_session is None  # nothing running: the divergent case
    library.sidebar.run_selected.emit(run_id)
    library.run_pane.inspect_button.click()

    with qtbot.waitSignal(window.session_controller.run_changed, timeout=15000):
        library.drawer.reanalyze_button.click()

    with session_scope(session_factory) as db:
        reanalyzed = repository.get_run(db, run_id)
        assert reanalyzed.n_particles == 2
        assert reanalyzed.d50_um is not None
    assert window.statusBar().currentMessage() == "Run re-analyzed"
    # Fresh geometry exists now, so the erase/region tools come alive on this run.
    assert library.drawer.region_button.isEnabled()
    assert library.drawer.erase_button.isEnabled()


def test_erasing_in_the_library_drawer_persists_the_edit_and_badges_the_run(
    qtbot, window, session_factory, tmp_path, synthetic_two_circles_image, data_dir
):
    """The other half of the retired manual pipeline: erase a mis-detected particle on a stored
    run. Unlike the old Save Report path (which created a *duplicate* row), this rewrites the
    run in place and marks it ``edited``."""
    image = tmp_path / "shot.png"
    synthetic_two_circles_image.save(image)
    with session_scope(session_factory) as db:
        grinder = repository.create_grinder(db, "Niche Zero")
        burr_set = repository.create_burr_set(db, grinder.id, "Mazzer 63mm")
        session = repository.create_session(
            db,
            burr_set.id,
            pixel_scale=_CALIBRATION_PIXEL_SCALE,
            threshold=_CALIBRATION_THRESHOLD,
            params_json=dict(_CALIBRATION_PARAMS),
        )
        run_id = _run(db, burr_set.id, session.id, image_path=str(image))

    library = window.library_view
    library.sidebar.run_selected.emit(run_id)
    library.run_pane.inspect_button.click()
    with qtbot.waitSignal(window.session_controller.run_changed, timeout=15000):
        library.drawer.reanalyze_button.click()

    with qtbot.waitSignal(window.session_controller.run_changed, timeout=15000):
        library.drawer.erase_requested.emit(25.0, 25.0, 8.0)  # the top-left circle

    with session_scope(session_factory) as db:
        edited = repository.get_run(db, run_id)
        assert edited.n_particles == 1
        assert edited.edited is True
    assert not library.run_pane.edited_badge.isHidden()


def test_a_different_runs_shot_analyzed_evicts_and_disables_the_open_drawers_tools(
    qtbot, window, session_factory, tmp_path, synthetic_two_circles_image, data_dir
):
    """N1 (final whole-branch review): Library's single-slot overlay cache must evict
    symmetrically with SessionView's LRU (``SessionView._on_shot_analyzed``'s eviction loop).

    Reachable in normal use: a watch folder keeps feeding the cockpit while the user has the
    Library inspect drawer open on an unrelated run. Before this fix, a cockpit shot finishing
    for a different run overwrote the one overlay slot and revisited only the *new* run_id — the
    open drawer, still showing the outgoing run, never got told its state was gone, so its
    erase/region buttons stayed visually enabled with nothing left for them to act on (the next
    gesture would only be caught by the ``_edit_target`` backstop, not by the buttons looking
    disabled up front).
    """
    image = tmp_path / "shot.png"
    synthetic_two_circles_image.save(image)
    with session_scope(session_factory) as db:
        grinder = repository.create_grinder(db, "Niche Zero")
        burr_set = repository.create_burr_set(db, grinder.id, "Mazzer 63mm")
        session = repository.create_session(
            db,
            burr_set.id,
            pixel_scale=_CALIBRATION_PIXEL_SCALE,
            threshold=_CALIBRATION_THRESHOLD,
            params_json=dict(_CALIBRATION_PARAMS),
        )
        run_id = _run(db, burr_set.id, session.id, image_path=str(image))

    library = window.library_view
    library.sidebar.run_selected.emit(run_id)
    library.run_pane.inspect_button.click()
    with qtbot.waitSignal(window.session_controller.run_changed, timeout=15000):
        library.drawer.reanalyze_button.click()
    assert library.drawer.erase_button.isEnabled()  # real cached geometry, tools live

    # A cockpit shot for a DIFFERENT run completes while this drawer is still open on run_id.
    window.session_controller.shot_analyzed.emit(run_id + 1, object())

    assert library.drawer.current_run_id == run_id  # drawer is still open on the same run
    assert not library.drawer.erase_button.isEnabled()
    assert not library.drawer.region_button.isEnabled()
    assert "Re-analyze" in library.drawer.tools_hint_label.text()


def test_erase_without_cached_geometry_reports_instead_of_silently_doing_nothing(window, seeded):
    library = window.library_view
    library.open_inspect(seeded["hit_run_id"])

    library.drawer.erase_requested.emit(10.0, 10.0, 5.0)

    assert "Re-analyze" in window.statusBar().currentMessage()


# ---------------------------------------------------------------------------
# Cross-session compare overlay (spec 2026-08-10)
# ---------------------------------------------------------------------------
def test_show_compare_renders_the_compare_pane(window, seeded):
    library = window.library_view
    library.show_compare([seeded["older_session_id"], seeded["newest_session_id"]])

    assert library.detail_stack.currentWidget() is library.compare_pane
    assert library.compare_pane.heading.text() == "Comparing 2 sessions"
    assert library.compare_pane.table.rowCount() == 2
    # Kenya session row: identity, path, shot count, target text all filled in.
    assert library.compare_pane.table.item(0, 1).text() == "2026-07-10 · Kenya"
    assert library.compare_pane.table.item(0, 2).text() == "Niche Zero › Mazzer 63mm"
    assert _line_count(library.compare_pane.psd_chart) > 0
    assert _line_count(library.compare_pane.trend_chart) > 0


def test_sidebar_compare_signal_routes_to_show_compare(window, seeded):
    library = window.library_view
    library.sidebar.compare_requested.emit([seeded["older_session_id"], seeded["newest_session_id"]])
    assert library.detail_stack.currentWidget() is library.compare_pane


def test_compare_colors_stick_to_their_sessions(window, seeded, session_factory):
    library = window.library_view
    with session_scope(session_factory) as db:
        third = repository.create_session(db, seeded["burr_set_id"], bean="Colombia")
        third_id = third.id

    library.show_compare([seeded["older_session_id"], seeded["newest_session_id"]])
    newest_color = library._compare_colors[seeded["newest_session_id"]]
    library.show_compare([seeded["newest_session_id"], third_id])
    assert library._compare_colors[seeded["newest_session_id"]] == newest_color


def test_compare_with_a_missing_session_drops_it(window, seeded):
    library = window.library_view
    library.show_compare([seeded["older_session_id"], seeded["newest_session_id"], 999_999])
    assert library.detail_stack.currentWidget() is library.compare_pane
    assert library.compare_pane.table.rowCount() == 2


def test_compare_below_two_survivors_shows_the_placeholder(window, seeded):
    library = window.library_view
    library.show_compare([seeded["older_session_id"], 999_999])
    assert library.detail_stack.currentWidget() is library.placeholder_pane


def test_refresh_rerenders_the_compare(window, seeded):
    library = window.library_view
    library.show_compare([seeded["older_session_id"], seeded["newest_session_id"]])
    library.refresh()
    assert library.detail_stack.currentWidget() is library.compare_pane


def test_compare_limit_hit_surfaces_a_status_message(window, qtbot):
    library = window.library_view
    with qtbot.waitSignal(library.status_message) as blocker:
        library.sidebar.compare_limit_hit.emit()
    assert blocker.args == ["Compare holds up to 4 sessions."]
