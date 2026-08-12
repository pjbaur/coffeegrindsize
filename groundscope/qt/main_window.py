"""Groundscope main window: the two-mode Session/Library shell (spec §1).

**One controller.** Through Phase 7b-1 this window also owned a ``QtAnalysisController`` driving
a manual load → threshold → detect → Save Report pipeline in Library mode, reached from an
"Analyze" menu Phase 5 added as a temporary bridge while Session mode was a stub. Phase 7b-2
retires that bridge: capture and analysis belong to the cockpit (spec §2), review and re-analysis
of a *stored* run belong to Library's inspect drawer, and the window keeps a single
``SessionController``. See ``library_view.py`` for the Library side of that move.

Deletes and renames live here rather than in ``LibraryView`` because they invalidate the
collection tree this window rebuilds: one owner for "the collection changed, redraw it".
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from groundscope.data import repository
from groundscope.data.db import session_scope
from groundscope.data.models import BurrSet, Grinder, Session
from groundscope.qt import run_lifecycle
from groundscope.qt.controller import first_image_path_from_mime
from groundscope.qt.dialogs import NewBurrSetDialog, NewGrinderDialog
from groundscope.qt.dialogs.new_session import NewSessionDialog
from groundscope.qt.library_view import LibraryView
from groundscope.qt.session_controller import SessionController
from groundscope.qt.session_view import SessionView
from groundscope.qt.widgets.mode_switch import LIBRARY, SESSION, ModeSwitch
from groundscope.qt.widgets.sidebar import NODE_BURR_SET, NODE_GRINDER, NODE_RUN, NODE_SESSION

# Rename support per renameable node kind: (repository getter, repository updater, the field
# read for the dialog's prefill and written back, the dialog's prompt label). Runs are not
# renameable (their label is derived, not stored) and have no entry, so `_rename_requested`
# no-ops on them by construction. Sessions have no `name` column; `bean` is the field that
# identifies "which session" in the tree label, so that's what a session rename edits.
_RENAME_SPEC: dict[str, tuple[Any, Any, str, str]] = {
    NODE_GRINDER: (repository.get_grinder, repository.update_grinder, "name", "Grinder name"),
    NODE_BURR_SET: (repository.get_burr_set, repository.update_burr_set, "name", "Burr set name"),
    NODE_SESSION: (repository.get_session, repository.update_session, "bean", "Bean"),
}

# Which lifecycle call actually removes each node kind. Every one of them cascades downward
# through the ORM relationships defined in ``data/models.py`` (Phase 1) for the DB rows, and
# additionally removes every deleted run's stored image/thumbnail files (Phase 8b.1) — this
# table adds no behaviour of its own, it just names the entry point that triggers both. Unlike
# the plain ``repository.delete_*`` functions, these take the session *factory*, not an open
# session: each one owns its own ``session_scope`` so it can collect asset paths before the
# cascade delete removes the rows that hold them.
_DELETERS: dict[str, Any] = {
    NODE_GRINDER: run_lifecycle.delete_grinder_and_assets,
    NODE_BURR_SET: run_lifecycle.delete_burr_set_and_assets,
    NODE_SESSION: run_lifecycle.delete_session_and_assets,
    NODE_RUN: run_lifecycle.delete_run_and_assets,
}


@dataclass(frozen=True)
class _DeletionPlan:
    """What a confirmed delete will remove, and whether it has to end the live session first."""

    prompt: str
    ends_active_session: bool


class MainWindow(QMainWindow):
    def __init__(
        self,
        session_controller: SessionController | None = None,
        parent=None,
        *,
        session_factory=None,
        data_dir=None,
    ) -> None:
        super().__init__(parent)
        self.session_controller = (
            session_controller
            if session_controller is not None
            else SessionController(parent=self, session_factory=session_factory, data_dir=data_dir)
        )
        self._selected_burr_set_id: int | None = None
        self.setWindowTitle("Groundscope")
        self.resize(1400, 900)
        self.setAcceptDrops(True)
        self._build_menus()
        self._build_central()
        self._build_statusbar()
        self._build_shortcuts()
        self._connect_views()
        self._refresh_sidebar()
        self._apply_launch_rule()

    @property
    def session_factory(self):  # noqa: ANN201 - sessionmaker, resolved lazily by the controller
        """The one database handle the window's collection queries go through."""
        return self.session_controller.session_factory

    def _build_menus(self) -> None:
        file_menu = self.menuBar().addMenu("&File")

        new_session_action = QAction("&New Session...", self)
        new_session_action.triggered.connect(self._new_session)
        file_menu.addAction(new_session_action)

        import_shot_action = QAction("&Import Shot...", self)
        import_shot_action.triggered.connect(self._import_shot)
        file_menu.addAction(import_shot_action)

        export_action = QAction("&Export...", self)
        export_action.triggered.connect(self._export)
        file_menu.addAction(export_action)

        file_menu.addSeparator()

        quit_action = QAction("&Quit", self)
        quit_action.setShortcut(QKeySequence.StandardKey.Quit)
        quit_action.triggered.connect(QApplication.instance().quit)
        file_menu.addAction(quit_action)

        help_menu = self.menuBar().addMenu("&Help")
        about_action = QAction("&About Groundscope", self)
        about_action.triggered.connect(self._show_about)
        help_menu.addAction(about_action)

    def _build_central(self) -> None:
        central = QWidget(self)
        layout = QVBoxLayout(central)

        self.mode_switch = ModeSwitch()
        switch_row = QHBoxLayout()
        switch_row.addWidget(self.mode_switch)
        switch_row.addStretch()
        layout.addLayout(switch_row)

        self.stack = QStackedWidget()
        # Injected, not constructed here: MainWindow owns the controller's lifetime (the launch
        # rule, the File menu, both mode views and the delete paths drive the same instance).
        self.session_view = SessionView(self.session_controller)
        self.library_view = LibraryView(self.session_controller)
        self.stack.addWidget(self.session_view)  # index 0 == SESSION
        self.stack.addWidget(self.library_view)  # index 1 == LIBRARY
        layout.addWidget(self.stack, 1)

        self.mode_switch.mode_changed.connect(self.stack.setCurrentIndex)

        self.setCentralWidget(central)

    def _build_statusbar(self) -> None:
        self.statusBar().showMessage("Ready")

    def _build_shortcuts(self) -> None:
        self._session_shortcut = QShortcut(QKeySequence("Ctrl+1"), self)
        self._session_shortcut.activated.connect(lambda: self._set_mode(SESSION))
        self._library_shortcut = QShortcut(QKeySequence("Ctrl+2"), self)
        self._library_shortcut.activated.connect(lambda: self._set_mode(LIBRARY))

    def _connect_views(self) -> None:
        library = self.library_view
        self.session_view.status_message.connect(self.statusBar().showMessage)
        library.status_message.connect(self.statusBar().showMessage)
        library.start_session_requested.connect(self._new_session)
        library.resume_session_requested.connect(self._resume_session)
        library.sidebar.new_grinder_requested.connect(self._new_grinder)
        library.sidebar.new_burr_set_requested.connect(self._new_burr_set)
        library.sidebar.new_session_requested.connect(self._new_session_for_burr_set)
        library.sidebar.burr_set_selected.connect(self._select_burr_set)
        library.sidebar.favorite_toggle_requested.connect(self._toggle_favorite)
        library.sidebar.delete_requested.connect(self._delete_collection_item)
        library.sidebar.rename_requested.connect(self._rename_requested)
        library.sidebar.resume_session_requested.connect(self._resume_session)

    def _apply_launch_rule(self) -> None:
        """Resume an in-progress session on startup, else land in Library (spec §1).

        Cheap on an empty DB: one indexed lookup, no writes, no session created.
        """
        with session_scope(self.session_factory) as session:
            active = repository.active_session_any(session)
            active_id = active.id if active is not None else None
        if active_id is None:
            self._set_mode(LIBRARY)
            return
        self.session_controller.resume_session(active_id)
        self._set_mode(SESSION)

    def _set_mode(self, index: int) -> None:
        self.mode_switch.set_mode(index)
        self.stack.setCurrentIndex(index)

    def dragEnterEvent(self, event) -> None:  # noqa: ANN001
        if first_image_path_from_mime(event.mimeData()) is not None:
            event.acceptProposedAction()
            return
        event.ignore()

    def dropEvent(self, event) -> None:  # noqa: ANN001
        path = first_image_path_from_mime(event.mimeData())
        if path is None:
            event.ignore()
            return
        self._route_image_path(path)
        event.acceptProposedAction()

    def _route_image_path(self, path: str) -> None:
        """Send an incoming image to the cockpit's intake, whichever mode it arrived in.

        There is exactly one place a new image can go now (spec §2): the Session screen, which
        prompts for the grind setting and gates on calibration. A drop made while reading the
        Library therefore switches to Session mode rather than being handled in place — but only
        when there *is* a session to receive it, so an image dropped with nothing running leaves
        the user where they are and hears ``SessionView``'s "no active session" report instead of
        being teleported to an empty cockpit.
        """
        if self.session_controller.active_session is not None:
            self._set_mode(SESSION)
        self.session_view.receive_image(path)

    def _new_session(self) -> None:
        # Takes no arguments on purpose: it is a ``QAction.triggered`` slot, and that signal
        # carries a ``checked`` bool that would land in any parameter offered here — silently, and
        # as a perfectly valid ``int``. Callers that want a particular burr set preselected set
        # ``_selected_burr_set_id`` first (see _new_session_for_burr_set).
        grinders = self._list_grinders_with_burr_sets()
        if not any(grinder.burr_sets for grinder in grinders):
            # First-run dead end: with no burr set anywhere the session dialog is two empty
            # combos and a disabled OK, and grinder creation is otherwise reachable only from
            # the sidebar context menu. Chain the existing creation dialogs instead. Cancel at
            # any step aborts; anything already created stays — it is real data the user asked
            # for, not scaffolding to roll back.
            if not grinders:
                if not self._new_grinder():
                    return
                grinders = self._list_grinders_with_burr_sets()
            sole_grinder_id = grinders[0].id if len(grinders) == 1 else None
            if not self._new_burr_set(sole_grinder_id):
                return
            grinders = self._list_grinders_with_burr_sets()
        dialog = NewSessionDialog(
            grinders, selected_burr_set_id=self._selected_burr_set_id, parent=self
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = dialog.values()
        try:
            self.session_controller.start_session(
                values.burr_set_id,
                bean=values.bean,
                notes=values.notes,
                target_d50_um=values.target_d50_um,
                target_tolerance_um=values.target_tolerance_um,
                watch_folder=values.watch_folder,
            )
        except Exception as exc:  # noqa: BLE001 - a failed create must not leave a half-switched UI
            self._show_error(str(exc))
            return
        self._refresh_collections()
        self._set_mode(SESSION)
        if values.watch_folder and not self.session_controller.is_watching:
            # The folder was asked for but nothing is watching it (not mounted yet, typo'd
            # path). The cockpit has already put the reason in the status bar; overwriting it
            # with "Session started" would report only the half that worked.
            return
        self.statusBar().showMessage("Session started")

    def _new_session_for_burr_set(self, burr_set_id: int) -> None:
        """The burr-set node's "New Session" action: same dialog, preselected on that burr set."""
        self._selected_burr_set_id = int(burr_set_id)
        self._new_session()

    def _import_shot(self) -> None:
        path, _selected_filter = QFileDialog.getOpenFileName(
            self,
            "Import Shot",
            "",
            "Images (*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp)",
        )
        if path:
            self._route_image_path(path)

    def _export(self) -> None:
        self.statusBar().showMessage("Export is not available yet")

    def _show_error(self, message: str) -> None:
        self.statusBar().showMessage(message)

    def _show_about(self) -> None:
        QMessageBox.about(
            self,
            "About Groundscope",
            "Groundscope\n\nCoffee grind particle-size analysis.\n\nOriginally by Jonathan Gagné, MIT 2018.",
        )

    def _refresh_sidebar(self) -> None:
        with session_scope(self.session_factory) as session:
            stmt = (
                select(Grinder)
                .options(
                    selectinload(Grinder.burr_sets).selectinload(BurrSet.runs),
                    selectinload(Grinder.burr_sets).selectinload(BurrSet.sessions).selectinload(Session.runs),
                )
                .order_by(Grinder.name)
            )
            grinders = list(session.scalars(stmt))
            for grinder in grinders:
                grinder.burr_sets.sort(key=lambda burr_set: burr_set.created_at)
                for burr_set in grinder.burr_sets:
                    burr_set.runs.sort(key=lambda run: run.captured_at, reverse=True)
                    # Newest first: set_collections treats position 0 as the resumable session.
                    burr_set.sessions.sort(key=lambda sess: sess.started_at, reverse=True)
                    for sess in burr_set.sessions:
                        sess.runs.sort(key=lambda run: run.captured_at, reverse=True)
            self.library_view.sidebar.set_collections(grinders)

    def _refresh_collections(self) -> None:
        """Rebuild the tree, restore the selection it had, and re-render the detail pane.

        ``set_collections`` discards and rebuilds every item, so a caller that only rebuilt would
        drop the user wherever the fresh model happened to land. Re-selecting by (kind, id) is
        what makes a rename or a favourite toggle leave the view where it was.
        """
        previous = self.library_view.sidebar.selected_node()
        self._refresh_sidebar()
        if previous is not None and previous.id is not None:
            self.library_view.sidebar.select_node(previous.kind, previous.id)
        self.library_view.refresh()
        self.library_view.refresh_session_state()

    def _new_grinder(self) -> bool:
        """Returns True iff the dialog was accepted and the grinder was created."""
        dialog = NewGrinderDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return False
        values = dialog.values()
        try:
            with session_scope(self.session_factory) as session:
                repository.create_grinder(session, values.name, notes=values.notes)
        except Exception as exc:  # noqa: BLE001
            self._show_error(str(exc))
            return False
        self._refresh_collections()
        self.statusBar().showMessage("Grinder created")
        return True

    def _new_burr_set(self, grinder_id: int | None = None) -> bool:
        """Returns True iff the dialog was accepted and the burr set was created."""
        grinders = self._list_grinders()
        dialog = NewBurrSetDialog(grinders, selected_grinder_id=grinder_id, parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return False
        values = dialog.values()
        try:
            with session_scope(self.session_factory) as session:
                burr_set = repository.create_burr_set(
                    session,
                    values.grinder_id,
                    values.name,
                    installed_at=values.installed_at,
                    rotation_count=values.rotation_count,
                    notes=values.notes,
                )
                self._selected_burr_set_id = burr_set.id
        except Exception as exc:  # noqa: BLE001
            self._show_error(str(exc))
            return False
        self._refresh_collections()
        self.statusBar().showMessage("Burr set created")
        return True

    def _select_burr_set(self, burr_set_id: int) -> None:
        self._selected_burr_set_id = burr_set_id

    def _toggle_favorite(self, run_id: int) -> None:
        try:
            with session_scope(self.session_factory) as session:
                repository.toggle_favorite(session, run_id)
        except ValueError as exc:
            self._show_error(str(exc))
            return
        self._refresh_collections()
        self.statusBar().showMessage("Favorite updated")

    # ------------------------------------------------------------------
    # Delete, with a confirmation that names what goes (spec §6)
    # ------------------------------------------------------------------
    def _delete_collection_item(self, kind: str, item_id: int) -> None:
        deleter = _DELETERS.get(kind)
        if deleter is None:
            return
        plan = self._deletion_plan(kind, int(item_id))
        if plan is None:
            return  # already gone; nothing to confirm and nothing to delete
        answer = QMessageBox.question(
            self,
            "Delete",
            plan.prompt,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        if plan.ends_active_session:
            # End before deleting, never instead of: the controller holds the row, its queue and
            # its watch folder. Deleting underneath it would leave the cockpit pointed at a
            # session that no longer exists, still watching a folder for shots it cannot save.
            self.session_controller.end_session()
        try:
            deleter(self.session_factory, int(item_id))
        except ValueError as exc:
            self._show_error(str(exc))
            return
        # The deleted node cannot be re-selected, so drop to the neutral pane rather than
        # leaving the detail side describing a row that is gone.
        self.library_view.clear_selection()
        self._refresh_sidebar()
        self.library_view.refresh_session_state()
        self.statusBar().showMessage("Deleted")

    def _deletion_plan(self, kind: str, item_id: int) -> _DeletionPlan | None:
        """Count what the cascade will take, in one read, or None if the row is already gone.

        "Active" here means *the session this window's controller is holding*, not merely a row
        with ``ended_at IS NULL``: ending is only needed for a session something is actually
        running (its queue, its watcher, its ``_active`` reference), and a resumed session keeps
        its ``ended_at`` — so the row alone answers neither direction of the question.
        """
        held = self.session_controller.active_session
        active_id = None if held is None else int(held.id)
        with session_scope(self.session_factory) as db:
            if kind == NODE_RUN:
                run = repository.get_run(db, item_id)
                if run is None:
                    return None
                return _DeletionPlan("Delete this run? This cannot be undone.", False)

            if kind == NODE_SESSION:
                session = repository.get_session(db, item_id)
                if session is None:
                    return None
                runs = len(repository.session_runs(db, item_id, include_excluded=True))
                return _DeletionPlan(
                    _prompt(f"Delete this session and its {_plural(runs, 'run')}?", active_id == item_id),
                    active_id == item_id,
                )

            if kind == NODE_BURR_SET:
                burr_set = repository.get_burr_set(db, item_id)
                if burr_set is None:
                    return None
                sessions = repository.list_sessions(db, item_id)
                runs = len(repository.list_runs_for_burr_set(db, item_id))
                ends_active = active_id is not None and any(int(s.id) == active_id for s in sessions)
                return _DeletionPlan(
                    _prompt(
                        f'Delete burr set "{burr_set.name}", its {_plural(len(sessions), "session")} '
                        f"and {_plural(runs, 'run')}?",
                        ends_active,
                    ),
                    ends_active,
                )

            grinder = repository.get_grinder(db, item_id)
            if grinder is None:
                return None
            burr_sets = repository.list_burr_sets(db, item_id)
            sessions = [s for burr_set in burr_sets for s in repository.list_sessions(db, burr_set.id)]
            runs = sum(len(repository.list_runs_for_burr_set(db, burr_set.id)) for burr_set in burr_sets)
            ends_active = active_id is not None and any(int(s.id) == active_id for s in sessions)
            return _DeletionPlan(
                _prompt(
                    f'Delete grinder "{grinder.name}", its {_plural(len(burr_sets), "burr set")}, '
                    f"{_plural(len(sessions), 'session')} and {_plural(runs, 'run')}?",
                    ends_active,
                ),
                ends_active,
            )

    def _rename_requested(self, kind: str, item_id: int) -> None:
        spec = _RENAME_SPEC.get(kind)
        if spec is None:
            # Unknown kind, or one with no rename affordance (runs) — see _RENAME_SPEC.
            return
        getter, updater, field, prompt = spec
        current_value = self._current_rename_value(getter, field, item_id)
        if current_value is None:
            return
        new_value, accepted = QInputDialog.getText(self, "Rename", prompt, text=current_value)
        if not accepted:
            return
        new_value = new_value.strip()
        if not new_value:
            return
        try:
            with session_scope(self.session_factory) as session:
                updater(session, item_id, **{field: new_value})
        except ValueError as exc:
            self._show_error(str(exc))
            return
        self._refresh_collections()
        self.statusBar().showMessage("Renamed")

    def _current_rename_value(self, getter, field: str, item_id: int) -> str | None:  # noqa: ANN001
        """Fetch the field a rename dialog should prefill, via the ``_RENAME_SPEC`` getter."""
        with session_scope(self.session_factory) as session:
            obj = getter(session, item_id)
            return None if obj is None else (getattr(obj, field) or "")

    def _resume_session(self, session_id: int) -> None:
        try:
            self.session_controller.resume_session(session_id)
        except ValueError as exc:
            self._show_error(str(exc))
            return
        self._set_mode(SESSION)

    def _list_grinders(self) -> list[Grinder]:
        with session_scope(self.session_factory) as session:
            return repository.list_grinders(session)

    def _list_grinders_with_burr_sets(self) -> list[Grinder]:
        """Grinders with ``burr_sets`` eagerly loaded — the rows outlive the session scope, so a
        lazy load in ``NewSessionDialog`` would raise ``DetachedInstanceError``."""
        with session_scope(self.session_factory) as session:
            stmt = select(Grinder).options(selectinload(Grinder.burr_sets)).order_by(Grinder.name)
            return list(session.scalars(stmt))


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def _prompt(question: str, ends_active_session: bool) -> str:
    """The question, plus the two things a user needs to know before answering it."""
    lines = [question, "", "This cannot be undone."]
    if ends_active_session:
        lines.append("The session running right now is included; deleting ends it first.")
    return "\n".join(lines)
