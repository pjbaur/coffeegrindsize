"""Collections sidebar for the Groundscope Qt interface."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QItemSelection, QItemSelectionModel, QModelIndex, QPoint, Qt, Signal
from PySide6.QtGui import QColor, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QMenu,
    QTreeView,
    QVBoxLayout,
)

from groundscope.qt import theme

NODE_KIND_ROLE = int(Qt.ItemDataRole.UserRole) + 1
NODE_ID_ROLE = int(Qt.ItemDataRole.UserRole) + 2
NODE_OBJECT_ROLE = int(Qt.ItemDataRole.UserRole) + 3
NODE_LATEST_SESSION_ROLE = int(Qt.ItemDataRole.UserRole) + 4
NODE_ACTIVE_ROLE = int(Qt.ItemDataRole.UserRole) + 5

NODE_ALL_SAMPLES = "all_samples"
NODE_FAVORITES = "favorites"
NODE_GRINDER = "grinder"
NODE_BURR_SET = "burr_set"
NODE_SESSION = "session"
NODE_RUN = "run"

_COMPARE_CAP = 4


@dataclass(frozen=True)
class SidebarNode:
    """Selected collection-tree node."""

    kind: str
    id: int | None = None
    source: Any | None = None


class Sidebar(QFrame):
    """Left navigation for the Grinder → Burr Set → Session → Run collection tree (spec §3).

    Image import and analysis-parameter editing used to live here (a drop card and an
    "Advanced Settings" disclosure); the redesign moves both out — import onto the Session
    screen, parameters onto the calibration sheet and inspect drawer — leaving this a pure
    navigation tree.
    """

    all_samples_requested = Signal()
    favorites_requested = Signal()
    grinder_selected = Signal(int)
    burr_set_selected = Signal(int)
    session_selected = Signal(int)
    run_selected = Signal(int)
    run_open_requested = Signal(int)
    new_grinder_requested = Signal()
    new_burr_set_requested = Signal(int)
    # Was ``new_run_requested`` through 7b-1, opening the "New Run" dialog over the Library
    # workspace's manually-analyzed image. 7b-2 retired that workspace (spec §1/§2: shots are
    # captured and saved by the cockpit), so the burr-set node's "record something new here"
    # action is now starting a session on it — the only way a run gets created.
    new_session_requested = Signal(int)
    resume_session_requested = Signal(int)
    rename_requested = Signal(str, int)
    delete_requested = Signal(str, int)
    favorite_toggle_requested = Signal(int)
    context_menu_requested = Signal(str, int, QPoint)
    #: ≥ 2 session nodes selected (Cmd/Ctrl+click): their ids, in click order (spec
    #: 2026-08-10-cross-session-compare-overlay-design.md).
    compare_requested = Signal(list)
    #: A selection tried to push the compare past 4 sessions; the excess was deselected.
    compare_limit_hit = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("Sidebar")
        self.setMinimumWidth(240)
        self.setMaximumWidth(320)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        heading = QLabel("Collections")
        heading.setObjectName("Heading")
        layout.addWidget(heading)

        self.tree = QTreeView()
        self.tree.setHeaderHidden(True)
        self.tree.setEditTriggers(QTreeView.EditTrigger.NoEditTriggers)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.setSelectionBehavior(QTreeView.SelectionBehavior.SelectRows)
        self.tree.setSelectionMode(QTreeView.SelectionMode.ExtendedSelection)
        self.tree.customContextMenuRequested.connect(self._show_context_menu)
        self.tree.doubleClicked.connect(self._activate_index)
        layout.addWidget(self.tree, 1)

        self.model = QStandardItemModel(self.tree)
        self.tree.setModel(self.model)
        self._compare_order: list[int] = []
        self._trimming_selection = False
        self.tree.selectionModel().selectionChanged.connect(self._selection_changed)
        self._reset_model()

    def clear_collections(self) -> None:
        self._reset_model()

    def set_repository_data(self, grinders: Iterable[Any]) -> None:
        self.set_collections(grinders)

    def set_collections(self, grinders: Iterable[Any]) -> None:
        self._reset_model()
        for grinder in grinders:
            grinder_item = self._make_item(_grinder_label(grinder), NODE_GRINDER, _object_id(grinder), grinder)
            self.model.appendRow(grinder_item)
            for burr_set in _iter_children(grinder, "burr_sets"):
                burr_item = self._make_item(_burr_set_label(burr_set), NODE_BURR_SET, _object_id(burr_set), burr_set)
                grinder_item.appendRow(burr_item)
                sessions = _iter_children(burr_set, "sessions")
                for position, session_obj in enumerate(sessions):
                    session_item = self._make_item(
                        _session_label(session_obj), NODE_SESSION, _object_id(session_obj), session_obj
                    )
                    # Callers are expected to hand sessions newest-first (as
                    # repository.list_sessions does); position 0 is then "most recent",
                    # the only session the context menu offers to resume.
                    session_item.setData(position == 0, NODE_LATEST_SESSION_ROLE)
                    _mark_active_session(session_item, session_obj)
                    burr_item.appendRow(session_item)
                    for run in _iter_children(session_obj, "runs"):
                        session_item.appendRow(self._make_item(_run_label(run), NODE_RUN, _object_id(run), run))
                # Legacy runs predate the session level and keep NULL session_id; they still
                # hang directly under their burr set rather than disappearing (spec §4).
                for run in _iter_children(burr_set, "runs"):
                    if getattr(run, "session_id", None) is not None:
                        continue
                    burr_item.appendRow(self._make_item(_run_label(run), NODE_RUN, _object_id(run), run))
        self.tree.expandToDepth(1)

    def selected_node(self) -> SidebarNode | None:
        return self._node_from_index(self.tree.currentIndex())

    def select_node(self, kind: str, node_id: int) -> bool:
        """Re-select a node by kind + id, e.g. to restore selection across a tree rebuild.

        Returns whether a matching node was found.
        """
        index = self._find_index(kind, node_id, QModelIndex())
        if index is None:
            return False
        self.tree.setCurrentIndex(index)
        return True

    def select_all_samples(self) -> None:
        self.tree.setCurrentIndex(self.model.index(0, 0))

    def select_favorites(self) -> None:
        self.tree.setCurrentIndex(self.model.index(1, 0))

    def expand_all_collections(self) -> None:
        self.tree.expandAll()

    def _reset_model(self) -> None:
        self.model.clear()
        self.model.appendRow(self._make_item("All Samples", NODE_ALL_SAMPLES, None, None))
        self.model.appendRow(self._make_item("Favorites", NODE_FAVORITES, None, None))

    def _make_item(self, label: str, kind: str, node_id: int | None, source: Any | None) -> QStandardItem:
        item = QStandardItem(label)
        item.setData(kind, NODE_KIND_ROLE)
        item.setData(node_id, NODE_ID_ROLE)
        item.setData(source, NODE_OBJECT_ROLE)
        item.setEditable(False)
        return item

    def _selection_changed(self, selected: QItemSelection, _deselected: QItemSelection) -> None:
        """Single emission path for the tree: a compare when ≥ 2 sessions are selected, the
        familiar per-kind single-node signal otherwise.

        ``_current_changed`` used to drive the panes; every route into selection —  clicks,
        keyboard, ``select_node``/``setCurrentIndex`` (``ClearAndSelect``) — also changes the
        selection, so handling only ``selectionChanged`` keeps one emission per user action
        instead of two.
        """
        if self._trimming_selection:
            return
        selection_model = self.tree.selectionModel()
        selected_session_ids = {
            int(index.data(NODE_ID_ROLE))
            for index in selection_model.selectedIndexes()
            if index.data(NODE_KIND_ROLE) == NODE_SESSION and index.data(NODE_ID_ROLE) is not None
        }
        self._compare_order = [sid for sid in self._compare_order if sid in selected_session_ids]

        newcomers = [
            index
            for index in selected.indexes()
            if index.data(NODE_KIND_ROLE) == NODE_SESSION
            and index.data(NODE_ID_ROLE) is not None
            and int(index.data(NODE_ID_ROLE)) not in self._compare_order
        ]
        over_cap = []
        for index in newcomers:
            if len(self._compare_order) < _COMPARE_CAP:
                self._compare_order.append(int(index.data(NODE_ID_ROLE)))
            else:
                over_cap.append(index)
        if over_cap:
            # Deselecting re-enters this handler; the guard keeps the trim from recursing.
            self._trimming_selection = True
            try:
                for index in over_cap:
                    selection_model.select(index, QItemSelectionModel.SelectionFlag.Deselect)
                if self.tree.currentIndex() in over_cap:
                    # A real Cmd/Ctrl-click moves Qt's currentIndex to the clicked row even
                    # when the trim above rejects that click's selection; left alone, a later
                    # ambiguous selection change (0 or >1 selected but < 2 sessions) would fall
                    # back to currentIndex() and emit a single-node signal for the rejected,
                    # deselected node instead of a session still in the compare.
                    kept_index = self._find_index(NODE_SESSION, self._compare_order[-1], QModelIndex())
                    if kept_index is not None:
                        selection_model.setCurrentIndex(kept_index, QItemSelectionModel.SelectionFlag.NoUpdate)
            finally:
                self._trimming_selection = False
            self.compare_limit_hit.emit()

        if len(self._compare_order) >= 2:
            self.compare_requested.emit(list(self._compare_order))
            return

        indexes = selection_model.selectedIndexes()
        target = indexes[0] if len(indexes) == 1 else self.tree.currentIndex()
        self._emit_node(self._node_from_index(target))

    def _emit_node(self, node: SidebarNode | None) -> None:
        if node is None:
            return
        if node.kind == NODE_ALL_SAMPLES:
            self.all_samples_requested.emit()
        elif node.kind == NODE_FAVORITES:
            self.favorites_requested.emit()
        elif node.kind == NODE_GRINDER and node.id is not None:
            self.grinder_selected.emit(node.id)
        elif node.kind == NODE_BURR_SET and node.id is not None:
            self.burr_set_selected.emit(node.id)
        elif node.kind == NODE_SESSION and node.id is not None:
            self.session_selected.emit(node.id)
        elif node.kind == NODE_RUN and node.id is not None:
            self.run_selected.emit(node.id)

    def _activate_index(self, index: QModelIndex) -> None:
        node = self._node_from_index(index)
        if node is None:
            return
        if node.kind == NODE_RUN and node.id is not None:
            self.run_open_requested.emit(node.id)
        elif node.kind == NODE_ALL_SAMPLES:
            self.all_samples_requested.emit()
        elif node.kind == NODE_FAVORITES:
            self.favorites_requested.emit()

    def _show_context_menu(self, pos: QPoint) -> None:
        index = self.tree.indexAt(pos)
        if not index.isValid():
            return

        node = self._node_from_index(index)
        if node is None:
            return

        global_pos = self.tree.viewport().mapToGlobal(pos)
        self.context_menu_requested.emit(node.kind, 0 if node.id is None else node.id, global_pos)

        menu = QMenu(self)
        if node.kind in {NODE_ALL_SAMPLES, NODE_FAVORITES}:
            menu.addAction("New Grinder", lambda _checked=False: self.new_grinder_requested.emit())
        elif node.kind == NODE_GRINDER and node.id is not None:
            menu.addAction(
                "New Burr Set",
                lambda _checked=False, node_id=node.id: self.new_burr_set_requested.emit(node_id),
            )
            menu.addAction(
                "Rename Grinder",
                lambda _checked=False, node_id=node.id: self.rename_requested.emit(NODE_GRINDER, node_id),
            )
            menu.addSeparator()
            menu.addAction(
                "Delete Grinder",
                lambda _checked=False, node_id=node.id: self.delete_requested.emit(NODE_GRINDER, node_id),
            )
        elif node.kind == NODE_BURR_SET and node.id is not None:
            menu.addAction(
                "New Session",
                lambda _checked=False, node_id=node.id: self.new_session_requested.emit(node_id),
            )
            menu.addAction(
                "Rename Burr Set",
                lambda _checked=False, node_id=node.id: self.rename_requested.emit(NODE_BURR_SET, node_id),
            )
            menu.addSeparator()
            menu.addAction(
                "Delete Burr Set",
                lambda _checked=False, node_id=node.id: self.delete_requested.emit(NODE_BURR_SET, node_id),
            )
        elif node.kind == NODE_SESSION and node.id is not None:
            resume_action = menu.addAction(
                "Resume Session",
                lambda _checked=False, node_id=node.id: self.resume_session_requested.emit(node_id),
            )
            if not bool(index.data(NODE_LATEST_SESSION_ROLE)):
                # Resuming re-activates whatever session it points at; letting that be an
                # older one would silently fork history away from the burr set's newest
                # session instead of continuing it (spec §3).
                resume_action.setEnabled(False)
                resume_action.setToolTip("Only the most recent session for this burr set can be resumed.")
            menu.addAction(
                "Rename Session",
                lambda _checked=False, node_id=node.id: self.rename_requested.emit(NODE_SESSION, node_id),
            )
            menu.addSeparator()
            menu.addAction(
                "Delete Session",
                lambda _checked=False, node_id=node.id: self.delete_requested.emit(NODE_SESSION, node_id),
            )
        elif node.kind == NODE_RUN and node.id is not None:
            menu.addAction("Open Run", lambda _checked=False, node_id=node.id: self.run_open_requested.emit(node_id))
            menu.addAction(
                "Toggle Favorite",
                lambda _checked=False, node_id=node.id: self.favorite_toggle_requested.emit(node_id),
            )
            menu.addSeparator()
            menu.addAction(
                "Delete Run",
                lambda _checked=False, node_id=node.id: self.delete_requested.emit(NODE_RUN, node_id),
            )
        if not menu.isEmpty():
            self._context_menu = menu
            menu.popup(global_pos)

    def _node_from_index(self, index: QModelIndex) -> SidebarNode | None:
        if not index.isValid():
            return None
        kind = index.data(NODE_KIND_ROLE)
        if kind is None:
            return None
        node_id = index.data(NODE_ID_ROLE)
        return SidebarNode(
            kind=str(kind), id=None if node_id is None else int(node_id), source=index.data(NODE_OBJECT_ROLE)
        )

    def _find_index(self, kind: str, node_id: int, parent: QModelIndex) -> QModelIndex | None:
        for row in range(self.model.rowCount(parent)):
            index = self.model.index(row, 0, parent)
            if index.data(NODE_KIND_ROLE) == kind and index.data(NODE_ID_ROLE) == node_id:
                return index
            found = self._find_index(kind, node_id, index)
            if found is not None:
                return found
        return None


def _object_id(value: Any) -> int | None:
    object_id = getattr(value, "id", None)
    return None if object_id is None else int(object_id)


def _iter_children(value: Any, attr: str) -> list[Any]:
    children = getattr(value, attr, None)
    if children is None:
        return []
    return list(children)


def _grinder_label(grinder: Any) -> str:
    return str(getattr(grinder, "name", f"Grinder {_object_id(grinder) or ''}")).strip() or "Unnamed grinder"


def _burr_set_label(burr_set: Any) -> str:
    name = str(getattr(burr_set, "name", f"Burr set {_object_id(burr_set) or ''}")).strip()
    rotation_count = getattr(burr_set, "rotation_count", None)
    if rotation_count is None:
        return name or "Unnamed burr set"
    return f"{name or 'Unnamed burr set'} ({int(rotation_count)} rotations)"


def _run_label(run: Any) -> str:
    captured_at = getattr(run, "captured_at", None)
    if captured_at is not None and hasattr(captured_at, "strftime"):
        prefix = captured_at.strftime("%Y-%m-%d %H:%M")
    else:
        prefix = f"Run {_object_id(run) or ''}".strip()
    grind_setting = getattr(run, "grind_setting", None)
    label = prefix if not grind_setting else f"{prefix} - {grind_setting}"
    if getattr(run, "favorite", False):
        label = f"{label} (favorite)"
    return label


def _session_label(session_obj: Any) -> str:
    parts: list[str] = []
    started_at = getattr(session_obj, "started_at", None)
    if started_at is not None and hasattr(started_at, "strftime"):
        parts.append(started_at.strftime("%Y-%m-%d"))
    bean = str(getattr(session_obj, "bean", None) or "").strip()
    if bean:
        parts.append(bean)
    target = _session_target_label(session_obj)
    if target is not None:
        parts.append(target)
    run_count = len(_iter_children(session_obj, "runs"))
    parts.append(f"{run_count} shot" if run_count == 1 else f"{run_count} shots")
    return " · ".join(parts)


def _session_target_label(session_obj: Any) -> str | None:
    target_d50 = getattr(session_obj, "target_d50_um", None)
    if target_d50 is None:
        return None
    tolerance = getattr(session_obj, "target_tolerance_um", None)
    if tolerance is None:
        return f"{_format_number(target_d50)} µm"
    return f"{_format_number(target_d50)}±{_format_number(tolerance)} µm"


def _format_number(value: float) -> str:
    number = float(value)
    return str(int(number)) if number == int(number) else f"{number:g}"


def _mark_active_session(session_item: QStandardItem, session_obj: Any) -> None:
    """Mark an active session (``ended_at IS NULL``) directly on its item.

    An earlier version of this rendered each session row with a ``QLabel`` set via
    ``tree.setIndexWidget()`` so the "active" look could be a QSS dynamic property, the
    convention used elsewhere in this codebase (``mode_switch.py`` / ``shot_rail.py``).
    ``QStandardItem`` is not a ``QObject`` and cannot carry a Qt property, but a per-row widget
    turned out to be the wrong way to work around that: ``set_collections`` rebuilds the whole
    tree on every collection-mutating action (``QStandardItemModel.clear()`` does not release
    widgets attached via ``setIndexWidget``), leaking every session row's widget on every
    refresh. Items are cheap and are recreated fresh on every rebuild, so styling one directly —
    a data role for tests plus a bold, themed foreground for the look — needs no cleanup step at
    all.
    """
    is_active = getattr(session_obj, "ended_at", None) is None
    session_item.setData(is_active, NODE_ACTIVE_ROLE)
    if not is_active:
        return
    font = session_item.font()
    font.setBold(True)
    session_item.setFont(font)
    session_item.setForeground(QColor(theme.SUCCESS))


__all__ = [
    "NODE_ACTIVE_ROLE",
    "NODE_ALL_SAMPLES",
    "NODE_BURR_SET",
    "NODE_FAVORITES",
    "NODE_GRINDER",
    "NODE_LATEST_SESSION_ROLE",
    "NODE_RUN",
    "NODE_SESSION",
    "Sidebar",
    "SidebarNode",
]
