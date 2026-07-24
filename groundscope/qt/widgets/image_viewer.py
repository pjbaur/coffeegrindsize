"""Interactive image viewer for the Groundscope center pane."""

from __future__ import annotations

from enum import Enum
from typing import Any

from PIL import Image
from PySide6.QtCore import QPoint, QPointF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QImage,
    QMouseEvent,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsLineItem,
    QGraphicsPixmapItem,
    QGraphicsPolygonItem,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)


class ViewerMode(str, Enum):
    IDLE = "IDLE"
    SELECT_REFERENCE = "SELECT_REFERENCE"
    SELECT_REGION = "SELECT_REGION"
    ERASE = "ERASE"


class _GraphicsImageView(QGraphicsView):
    reference_line_selected = Signal(QPointF, QPointF)
    region_polygon_selected = Signal(object)
    erase_requested = Signal(float, float, float)
    erase_cursor_moved = Signal(float, float, float)

    def __init__(self, scene: QGraphicsScene, parent: QWidget | None = None) -> None:
        super().__init__(scene, parent)
        self.mode = ViewerMode.IDLE
        self.erase_radius = 18.0
        self._zoom = 1.0
        self._reference_start: QPointF | None = None
        self._region_points: list[QPointF] = []
        self._panning = False
        self._pan_start = QPoint()
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    @property
    def zoom(self) -> float:
        return self._zoom

    def set_mode(self, mode: ViewerMode) -> None:
        self.mode = mode
        self._reference_start = None
        self._region_points = []
        self.viewport().setCursor(Qt.CursorShape.CrossCursor if mode != ViewerMode.IDLE else Qt.CursorShape.ArrowCursor)

    def set_zoom(self, value: float) -> None:
        value = max(0.10, min(8.0, value))
        self.resetTransform()
        self.scale(value, value)
        self._zoom = value

    def zoom_by(self, factor: float) -> None:
        self.set_zoom(self._zoom * factor)

    def wheelEvent(self, event: QWheelEvent) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.zoom_by(1.15 if event.angleDelta().y() > 0 else 1 / 1.15)
            event.accept()
            return
        super().wheelEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: ANN001
        if event.key() in {Qt.Key.Key_Plus, Qt.Key.Key_Equal}:
            self.zoom_by(1.15)
            event.accept()
            return
        if event.key() == Qt.Key.Key_Minus:
            self.zoom_by(1 / 1.15)
            event.accept()
            return
        if event.key() == Qt.Key.Key_0:
            self.set_zoom(1.0)
            event.accept()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.MiddleButton or (
            event.button() == Qt.MouseButton.LeftButton and event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        ):
            self._panning = True
            self._pan_start = event.position().toPoint()
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return

        if event.button() == Qt.MouseButton.RightButton and self.mode == ViewerMode.SELECT_REGION:
            self._finish_region()
            event.accept()
            return

        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return

        point = self.mapToScene(event.position().toPoint())
        if self.mode == ViewerMode.SELECT_REFERENCE:
            if self._reference_start is None:
                self._reference_start = point
            else:
                self.reference_line_selected.emit(self._reference_start, point)
                self._reference_start = None
            event.accept()
            return
        if self.mode == ViewerMode.SELECT_REGION:
            self._region_points.append(point)
            event.accept()
            return
        if self.mode == ViewerMode.ERASE:
            self.erase_requested.emit(point.x(), point.y(), self.erase_radius)
            event.accept()
            return

        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if self.mode == ViewerMode.SELECT_REGION:
            self._finish_region()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._panning:
            delta = event.position().toPoint() - self._pan_start
            self._pan_start = event.position().toPoint()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            event.accept()
            return

        if self.mode == ViewerMode.ERASE:
            point = self.mapToScene(event.position().toPoint())
            self.erase_cursor_moved.emit(point.x(), point.y(), self.erase_radius)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._panning:
            self._panning = False
            self.viewport().setCursor(
                Qt.CursorShape.CrossCursor if self.mode != ViewerMode.IDLE else Qt.CursorShape.ArrowCursor
            )
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _finish_region(self) -> None:
        if len(self._region_points) >= 3:
            self.region_polygon_selected.emit([(point.x(), point.y()) for point in self._region_points])
        self._region_points = []


class ImageViewer(QFrame):
    reference_line_selected = Signal(QPointF, QPointF)
    region_polygon_selected = Signal(object)
    erase_requested = Signal(float, float, float)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("Card")
        self._scene = QGraphicsScene(self)
        self._view = _GraphicsImageView(self._scene, self)
        self._pixmap_item: QGraphicsPixmapItem | None = None
        self._reference_item: QGraphicsLineItem | None = None
        self._region_item: QGraphicsPolygonItem | None = None
        self._erase_item: QGraphicsEllipseItem | None = None
        self._cluster_items: list[QGraphicsItem] = []
        self._image_size: tuple[int, int] | None = None
        self._image_object_id: int | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.addLayout(self._build_controls())
        layout.addWidget(self._view, 1)

        self._view.reference_line_selected.connect(self._handle_reference_line)
        self._view.region_polygon_selected.connect(self._handle_region_polygon)
        self._view.erase_requested.connect(self.erase_requested)
        self._view.erase_cursor_moved.connect(self.set_erase_circle)
        self._refresh_controls()

    @property
    def has_image(self) -> bool:
        return self._pixmap_item is not None

    @property
    def zoom(self) -> float:
        return self._view.zoom

    @property
    def scene(self) -> QGraphicsScene:
        return self._scene

    @property
    def mode(self) -> ViewerMode:
        return self._view.mode

    def _build_controls(self) -> QHBoxLayout:
        controls = QHBoxLayout()
        self._chip = QLabel("No image")
        self._chip.setObjectName("Subheading")
        controls.addWidget(self._chip)
        controls.addStretch()

        self._zoom_label = QLabel("100%")
        self._zoom_label.setObjectName("Subheading")
        controls.addWidget(self._zoom_label)

        zoom_out = QToolButton()
        zoom_out.setText("-")
        zoom_out.clicked.connect(lambda: self.zoom_by(1 / 1.15))
        controls.addWidget(zoom_out)

        zoom_in = QToolButton()
        zoom_in.setText("+")
        zoom_in.clicked.connect(lambda: self.zoom_by(1.15))
        controls.addWidget(zoom_in)

        fit = QPushButton("Fit")
        fit.clicked.connect(self.fit_to_view)
        controls.addWidget(fit)
        return controls

    def set_image(self, image: Image.Image | None) -> None:
        self._scene.clear()
        self._pixmap_item = None
        self._reference_item = None
        self._region_item = None
        self._erase_item = None
        self._cluster_items = []
        self._image_size = None
        self._image_object_id = None
        if image is None:
            self._refresh_controls()
            return

        rgba = image.convert("RGBA")
        data = rgba.tobytes("raw", "RGBA")
        qimage = QImage(data, rgba.width, rgba.height, rgba.width * 4, QImage.Format.Format_RGBA8888).copy()
        pixmap = QPixmap.fromImage(qimage)
        self._pixmap_item = self._scene.addPixmap(pixmap)
        self._pixmap_item.setZValue(0)
        self._scene.setSceneRect(0, 0, rgba.width, rgba.height)
        self._image_size = (rgba.width, rgba.height)
        self._image_object_id = id(image)
        self._view.set_zoom(1.0)
        self.fit_to_view()
        self._refresh_controls()

    def update_from_state(self, state: Any) -> None:
        image = state.img_clusters or state.img_threshold or state.img_source
        if image is not None and (
            not self.has_image or self._image_size != image.size or self._image_object_id != id(image)
        ):
            self.set_image(image)
        elif image is None:
            self.set_image(None)
        self.set_region_polygon(state.polygon_alpha, state.polygon_beta)
        self.set_cluster_overlays(state.cluster_data)

    def set_mode(self, mode: ViewerMode | str) -> None:
        self._view.set_mode(ViewerMode(mode))

    def zoom_by(self, factor: float) -> None:
        self._view.zoom_by(factor)
        self._refresh_controls()

    def fit_to_view(self) -> None:
        if self._pixmap_item is None:
            return
        self._view.fitInView(self._pixmap_item, Qt.AspectRatioMode.KeepAspectRatio)
        transform = self._view.transform()
        self._view._zoom = max(transform.m11(), transform.m22())  # noqa: SLF001
        self._refresh_controls()

    def set_reference_line(self, start: QPointF | None, end: QPointF | None) -> None:
        if self._reference_item is not None:
            self._scene.removeItem(self._reference_item)
            self._reference_item = None
        if start is None or end is None:
            return
        pen = QPen(QColor("#5C3A1E"), 2)
        self._reference_item = self._scene.addLine(start.x(), start.y(), end.x(), end.y(), pen)
        self._reference_item.setZValue(20)

    def set_region_polygon(self, alpha: Any, beta: Any) -> None:
        if self._region_item is not None:
            self._scene.removeItem(self._region_item)
            self._region_item = None
        if alpha is None or beta is None:
            return
        points = [QPointF(float(x), float(y)) for x, y in zip(alpha, beta)]
        if len(points) < 3:
            return
        polygon = QPolygonF(points)
        pen = QPen(QColor("#2F6F73"), 2)
        self._region_item = self._scene.addPolygon(polygon, pen)
        self._region_item.setZValue(15)

    def set_erase_circle(self, x: float, y: float, radius: float) -> None:
        if self._erase_item is not None:
            self._scene.removeItem(self._erase_item)
            self._erase_item = None
        pen = QPen(QColor("#9A2E2E"), 1, Qt.PenStyle.DashLine)
        self._erase_item = self._scene.addEllipse(x - radius, y - radius, radius * 2, radius * 2, pen)
        self._erase_item.setZValue(30)

    def set_cluster_overlays(self, cluster_data: list[dict[str, Any]] | None) -> None:
        for item in self._cluster_items:
            self._scene.removeItem(item)
        self._cluster_items = []
        if not cluster_data:
            return
        pen = QPen(QColor("#D1493F"), 1)
        for cluster in cluster_data:
            radius = max(float(cluster["LONG_AXIS"]), 2.0)
            center_x = float(cluster["YMEAN"])
            center_y = float(cluster["XMEAN"])
            item = self._scene.addEllipse(center_x - radius, center_y - radius, radius * 2, radius * 2, pen)
            item.setZValue(10)
            self._cluster_items.append(item)

    def _handle_reference_line(self, start: QPointF, end: QPointF) -> None:
        self.set_reference_line(start, end)
        self.reference_line_selected.emit(start, end)

    def _handle_region_polygon(self, points: object) -> None:
        self.region_polygon_selected.emit(points)

    def _refresh_controls(self) -> None:
        self._chip.setText("Image loaded" if self.has_image else "No image")
        self._zoom_label.setText(f"{round(self._view.zoom * 100):d}%")
