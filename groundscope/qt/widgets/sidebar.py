"""Collections sidebar for the Groundscope Qt interface."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import QModelIndex, QPoint, Qt, Signal
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from groundscope.core.state import AnalysisParams

NODE_KIND_ROLE = int(Qt.ItemDataRole.UserRole) + 1
NODE_ID_ROLE = int(Qt.ItemDataRole.UserRole) + 2
NODE_OBJECT_ROLE = int(Qt.ItemDataRole.UserRole) + 3

NODE_ALL_SAMPLES = "all_samples"
NODE_FAVORITES = "favorites"
NODE_GRINDER = "grinder"
NODE_BURR_SET = "burr_set"
NODE_RUN = "run"

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}


@dataclass(frozen=True)
class SidebarNode:
    """Selected collection-tree node."""

    kind: str
    id: int | None = None
    source: Any | None = None


class ImportDropCard(QFrame):
    """Small image drop target used by the collections sidebar."""

    image_dropped = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self.setAcceptDrops(True)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

        layout = QVBoxLayout(self)
        layout.setSpacing(4)

        title = QLabel("Drop image")
        title.setObjectName("Subheading")
        layout.addWidget(title)

        detail = QLabel("Create a new analysis from a local image file.")
        detail.setWordWrap(True)
        detail.setObjectName("MetricTag")
        layout.addWidget(detail)

    def dragEnterEvent(self, event) -> None:  # noqa: ANN001
        if _first_image_path_from_mime(event.mimeData()) is not None:
            event.acceptProposedAction()
            return
        event.ignore()

    def dropEvent(self, event) -> None:  # noqa: ANN001
        path = _first_image_path_from_mime(event.mimeData())
        if path is None:
            event.ignore()
            return
        self.image_dropped.emit(path)
        event.acceptProposedAction()


class AdvancedSettingsPanel(QFrame):
    """Compact editor for advanced analysis parameters."""

    settings_changed = Signal(dict)

    def __init__(self, params: AnalysisParams | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self._updating = False
        params = params if params is not None else AnalysisParams()

        layout = QFormLayout(self)
        layout.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        layout.setFormAlignment(Qt.AlignmentFlag.AlignTop)
        layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

        self.threshold_spin = QDoubleSpinBox()
        self.threshold_spin.setRange(0.0, 255.0)
        self.threshold_spin.setDecimals(2)
        self.threshold_spin.setValue(float(params.threshold))
        layout.addRow("Threshold", self.threshold_spin)

        self.reference_threshold_spin = QDoubleSpinBox()
        self.reference_threshold_spin.setRange(0.0, 255.0)
        self.reference_threshold_spin.setDecimals(2)
        self.reference_threshold_spin.setValue(float(params.reference_threshold))
        layout.addRow("Reference", self.reference_threshold_spin)

        self.min_surface_spin = QDoubleSpinBox()
        self.min_surface_spin.setRange(0.0, 1_000_000.0)
        self.min_surface_spin.setDecimals(2)
        self.min_surface_spin.setValue(float(params.min_surface))
        layout.addRow("Min surface", self.min_surface_spin)

        self.max_axis_spin = QDoubleSpinBox()
        self.max_axis_spin.setRange(0.0, 1_000_000.0)
        self.max_axis_spin.setDecimals(2)
        self.max_axis_spin.setValue(float(params.max_cluster_axis))
        layout.addRow("Max axis", self.max_axis_spin)

        self.min_roundness_spin = QDoubleSpinBox()
        self.min_roundness_spin.setRange(0.0, 1.0)
        self.min_roundness_spin.setSingleStep(0.05)
        self.min_roundness_spin.setDecimals(3)
        self.min_roundness_spin.setValue(float(params.min_roundness))
        layout.addRow("Roundness", self.min_roundness_spin)

        self.maxcost_spin = QDoubleSpinBox()
        self.maxcost_spin.setRange(0.0, 1_000_000.0)
        self.maxcost_spin.setDecimals(2)
        self.maxcost_spin.setValue(float(params.maxcost))
        layout.addRow("Max cost", self.maxcost_spin)

        self.pixel_scale_spin = QDoubleSpinBox()
        self.pixel_scale_spin.setRange(0.0, 1_000_000.0)
        self.pixel_scale_spin.setDecimals(4)
        self.pixel_scale_spin.setSpecialValueText("Unset")
        self.pixel_scale_spin.setValue(0.0 if params.pixel_scale is None else float(params.pixel_scale))
        layout.addRow("Pixel scale", self.pixel_scale_spin)

        self.quick_check = QCheckBox("Quick clustering")
        self.quick_check.setChecked(bool(params.quick))
        layout.addRow("", self.quick_check)

        for widget in (
            self.threshold_spin,
            self.reference_threshold_spin,
            self.min_surface_spin,
            self.max_axis_spin,
            self.min_roundness_spin,
            self.maxcost_spin,
            self.pixel_scale_spin,
        ):
            widget.valueChanged.connect(self._emit_settings_changed)
        self.quick_check.toggled.connect(self._emit_settings_changed)

    def values(self) -> dict[str, float | bool | None]:
        pixel_scale = self.pixel_scale_spin.value()
        return {
            "threshold": self.threshold_spin.value(),
            "reference_threshold": self.reference_threshold_spin.value(),
            "min_surface": self.min_surface_spin.value(),
            "max_cluster_axis": self.max_axis_spin.value(),
            "min_roundness": self.min_roundness_spin.value(),
            "maxcost": self.maxcost_spin.value(),
            "pixel_scale": None if pixel_scale == 0.0 else pixel_scale,
            "quick": self.quick_check.isChecked(),
        }

    def set_values(self, **values: float | bool | None) -> None:
        self._updating = True
        try:
            if "threshold" in values and values["threshold"] is not None:
                self.threshold_spin.setValue(float(values["threshold"]))
            if "reference_threshold" in values and values["reference_threshold"] is not None:
                self.reference_threshold_spin.setValue(float(values["reference_threshold"]))
            if "min_surface" in values and values["min_surface"] is not None:
                self.min_surface_spin.setValue(float(values["min_surface"]))
            if "max_cluster_axis" in values and values["max_cluster_axis"] is not None:
                self.max_axis_spin.setValue(float(values["max_cluster_axis"]))
            if "min_roundness" in values and values["min_roundness"] is not None:
                self.min_roundness_spin.setValue(float(values["min_roundness"]))
            if "maxcost" in values and values["maxcost"] is not None:
                self.maxcost_spin.setValue(float(values["maxcost"]))
            if "pixel_scale" in values:
                pixel_scale = values["pixel_scale"]
                self.pixel_scale_spin.setValue(0.0 if pixel_scale is None else float(pixel_scale))
            if "quick" in values:
                self.quick_check.setChecked(bool(values["quick"]))
        finally:
            self._updating = False
        self._emit_settings_changed()

    def _emit_settings_changed(self) -> None:
        if self._updating:
            return
        self.settings_changed.emit(self.values())


class Sidebar(QFrame):
    """Left navigation for collections and analysis import actions."""

    new_analysis_requested = Signal()
    all_samples_requested = Signal()
    favorites_requested = Signal()
    grinder_selected = Signal(int)
    burr_set_selected = Signal(int)
    run_selected = Signal(int)
    run_open_requested = Signal(int)
    new_grinder_requested = Signal()
    new_burr_set_requested = Signal(int)
    new_run_requested = Signal(int)
    rename_requested = Signal(str, int)
    delete_requested = Signal(str, int)
    favorite_toggle_requested = Signal(int)
    context_menu_requested = Signal(str, int, QPoint)
    image_dropped = Signal(str)
    advanced_settings_changed = Signal(dict)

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

        self.new_analysis_button = QPushButton("+ New Analysis")
        self.new_analysis_button.setProperty("primary", True)
        self.new_analysis_button.clicked.connect(self.new_analysis_requested.emit)
        layout.addWidget(self.new_analysis_button)

        self.tree = QTreeView()
        self.tree.setHeaderHidden(True)
        self.tree.setEditTriggers(QTreeView.EditTrigger.NoEditTriggers)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.setSelectionBehavior(QTreeView.SelectionBehavior.SelectRows)
        self.tree.setSelectionMode(QTreeView.SelectionMode.SingleSelection)
        self.tree.customContextMenuRequested.connect(self._show_context_menu)
        self.tree.doubleClicked.connect(self._activate_index)
        layout.addWidget(self.tree, 1)

        self.model = QStandardItemModel(self.tree)
        self.tree.setModel(self.model)
        self.tree.selectionModel().currentChanged.connect(self._current_changed)
        self._reset_model()

        self.drop_card = ImportDropCard()
        self.drop_card.image_dropped.connect(self.image_dropped.emit)
        layout.addWidget(self.drop_card)

        self.advanced_button = QToolButton()
        self.advanced_button.setText("Advanced Settings")
        self.advanced_button.setCheckable(True)
        self.advanced_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.advanced_button.setArrowType(Qt.ArrowType.RightArrow)
        self.advanced_button.toggled.connect(self._set_advanced_visible)
        layout.addWidget(self.advanced_button)

        self.advanced_panel = AdvancedSettingsPanel()
        self.advanced_panel.hide()
        self.advanced_panel.settings_changed.connect(self.advanced_settings_changed.emit)
        layout.addWidget(self.advanced_panel)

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
                for run in _iter_children(burr_set, "runs"):
                    run_item = self._make_item(_run_label(run), NODE_RUN, _object_id(run), run)
                    burr_item.appendRow(run_item)
        self.tree.expandToDepth(1)

    def set_run_list(self, title: str, runs: Iterable[Any]) -> None:
        """Show a flat smart collection of runs below the fixed smart entries."""
        self._reset_model()
        root = self._make_item(title, NODE_ALL_SAMPLES if title == "All Samples" else NODE_FAVORITES, None, None)
        self.model.appendRow(root)
        for run in runs:
            root.appendRow(self._make_item(_run_label(run), NODE_RUN, _object_id(run), run))
        self.tree.expandToDepth(0)

    def selected_node(self) -> SidebarNode | None:
        return self._node_from_index(self.tree.currentIndex())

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

    def _current_changed(self, current: QModelIndex, _previous: QModelIndex) -> None:
        node = self._node_from_index(current)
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
            menu.addAction("New Analysis", lambda _checked=False: self.new_analysis_requested.emit())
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
            menu.addAction("New Run", lambda _checked=False, node_id=node.id: self.new_run_requested.emit(node_id))
            menu.addAction(
                "Rename Burr Set",
                lambda _checked=False, node_id=node.id: self.rename_requested.emit(NODE_BURR_SET, node_id),
            )
            menu.addSeparator()
            menu.addAction(
                "Delete Burr Set",
                lambda _checked=False, node_id=node.id: self.delete_requested.emit(NODE_BURR_SET, node_id),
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
        return SidebarNode(kind=str(kind), id=None if node_id is None else int(node_id), source=index.data(NODE_OBJECT_ROLE))

    def _set_advanced_visible(self, visible: bool) -> None:
        self.advanced_button.setArrowType(Qt.ArrowType.DownArrow if visible else Qt.ArrowType.RightArrow)
        self.advanced_panel.setVisible(visible)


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


def _first_image_path_from_mime(mime_data: Any) -> str | None:
    if not mime_data.hasUrls():
        return None
    for url in mime_data.urls():
        if not url.isLocalFile():
            continue
        path = Path(url.toLocalFile())
        if path.suffix.lower() in IMAGE_SUFFIXES:
            return str(path)
    return None


__all__ = [
    "AdvancedSettingsPanel",
    "ImportDropCard",
    "NODE_ALL_SAMPLES",
    "NODE_BURR_SET",
    "NODE_FAVORITES",
    "NODE_GRINDER",
    "NODE_RUN",
    "Sidebar",
    "SidebarNode",
]
