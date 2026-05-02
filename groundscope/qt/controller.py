"""Qt signal wrapper around the headless analysis controller."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image
from PySide6.QtCore import QObject, Signal

from groundscope.core.controller import AnalysisController, ControllerError
from groundscope.core.state import AnalysisState


class QtAnalysisController(QObject):
    """Expose ``AnalysisController`` mutations through Qt signals."""

    state_changed = Signal(object)
    statistics_changed = Signal(object)
    status_changed = Signal(str)
    error_occurred = Signal(str)

    def __init__(self, controller: AnalysisController | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.controller = controller if controller is not None else AnalysisController()

    @property
    def state(self) -> AnalysisState:
        return self.controller.state

    def emit_state_changed(self) -> None:
        self.state_changed.emit(self.state)

    def emit_statistics_changed(self) -> None:
        self.statistics_changed.emit(self.state)

    def load_image(self, image: Image.Image | str | Path) -> None:
        try:
            self.controller.load_image(str(image) if isinstance(image, Path) else image)
        except (OSError, ControllerError) as exc:
            self.error_occurred.emit(str(exc))
            return
        self.status_changed.emit("Image loaded")
        self.emit_state_changed()

    def set_region_polygon(self, points: list[tuple[float, float]]) -> None:
        if len(points) < 3:
            return
        polygon = list(points)
        if polygon[0] != polygon[-1]:
            polygon.append(polygon[0])
        alpha = np.array([point[0] for point in polygon], dtype=float)
        beta = np.array([point[1] for point in polygon], dtype=float)
        self.controller.set_region_polygon(alpha, beta)
        self.status_changed.emit("Analysis region selected")
        self.emit_state_changed()

    def set_pixel_scale(self, pixel_scale: float) -> None:
        self.state.params.pixel_scale = float(pixel_scale)
        self.status_changed.emit("Pixel scale set")
        self.emit_state_changed()
        self.emit_statistics_changed()

    def apply_threshold(self) -> None:
        try:
            self.controller.apply_threshold()
        except ControllerError as exc:
            self.error_occurred.emit(str(exc))
            return
        self.status_changed.emit("Threshold applied")
        self.emit_state_changed()

    def detect_particles(self) -> None:
        try:
            self.controller.detect_particles(status_callback=self.status_changed.emit)
        except (ControllerError, ValueError) as exc:
            self.error_occurred.emit(str(exc))
            return
        self.status_changed.emit("Particles detected")
        self.emit_state_changed()
        self.emit_statistics_changed()

    def erase_in_circle(self, x: float, y: float, radius: float) -> int:
        erased = self.controller.erase_in_circle(x, y, radius)
        if erased:
            self.status_changed.emit(f"{erased} clusters erased")
            self.emit_state_changed()
            self.emit_statistics_changed()
        return erased

    def image_path_from_mime(self, mime_data: Any) -> str | None:
        return first_image_path_from_mime(mime_data)


def first_image_path_from_mime(mime_data: Any) -> str | None:
    """Return first dropped local image path from Qt mime data."""
    if not mime_data.hasUrls():
        return None
    for url in mime_data.urls():
        if not url.isLocalFile():
            continue
        path = Path(url.toLocalFile())
        if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}:
            return str(path)
    return None
