"""Qt signal wrapper around the headless analysis controller."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray
from PIL import Image
from PySide6.QtCore import QObject, Signal
from sqlalchemy.orm import Session, sessionmaker

from groundscope.core.controller import AnalysisController, ControllerError
from groundscope.core.state import AnalysisState
from groundscope.qt.constants import IMAGE_SUFFIXES
from groundscope.qt.run_lifecycle import (
    LoadedRun,
    SavedRun,
    apply_data_dir_env,
    default_qt_session_factory,
    load_run,
    save_current_run,
)


class QtAnalysisController(QObject):
    """Expose ``AnalysisController`` mutations through Qt signals."""

    state_changed = Signal(object)
    statistics_changed = Signal(object)
    status_changed = Signal(str)
    error_occurred = Signal(str)
    run_saved = Signal(object)
    run_loaded = Signal(object)
    selected_run_changed = Signal(object)

    def __init__(
        self,
        controller: AnalysisController | None = None,
        parent: QObject | None = None,
        *,
        session_factory: sessionmaker[Session] | None = None,
        data_dir: str | Path | None = None,
    ) -> None:
        super().__init__(parent)
        apply_data_dir_env(data_dir)
        self.controller = controller if controller is not None else AnalysisController()
        self._session_factory = session_factory
        self._current_image_path: str | None = _image_path_from_source(self.state.img_source)
        self._selected_run_id: int | None = None

    @property
    def state(self) -> AnalysisState:
        return self.controller.state

    @property
    def session_factory(self) -> sessionmaker[Session]:
        if self._session_factory is None:
            self._session_factory = default_qt_session_factory()
        return self._session_factory

    @property
    def current_image_path(self) -> str | None:
        return self._current_image_path

    @property
    def selected_run_id(self) -> int | None:
        return self._selected_run_id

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
        self._current_image_path = _image_path_from_input(image)
        self._set_selected_run_id(None)
        self.status_changed.emit("Image loaded")
        self.emit_state_changed()

    def set_region_polygon(self, points: list[tuple[float, float]]) -> None:
        alpha, beta = polygon_arrays(points)
        if alpha is None:
            return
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

    def save_current_run(
        self,
        burr_set_id: int,
        *,
        captured_at: datetime | None = None,
        grind_setting: str | None = None,
        dose_g: float | None = None,
        notes: str | None = None,
        favorite: bool = False,
    ) -> SavedRun | None:
        """Persist the current analyzed image as a run and select it."""
        if self._current_image_path is None:
            self.error_occurred.emit("Current image was not loaded from a file")
            return None
        try:
            saved = save_current_run(
                self.session_factory,
                self.state,
                self._current_image_path,
                burr_set_id,
                captured_at=captured_at,
                grind_setting=grind_setting,
                dose_g=dose_g,
                notes=notes,
                favorite=favorite,
            )
        except (OSError, ValueError, ControllerError) as exc:
            self.error_occurred.emit(str(exc))
            return None

        self._current_image_path = saved.image_path
        self._set_selected_run_id(saved.id)
        self.status_changed.emit("Run saved")
        self.run_saved.emit(saved)
        return saved

    def load_run(self, run_id: int) -> LoadedRun | None:
        """Load a stored run's image and select the run."""
        try:
            loaded = load_run(self.session_factory, run_id)
            self.controller.load_image(loaded.image_path)
        except (OSError, ValueError, ControllerError) as exc:
            self.error_occurred.emit(str(exc))
            return None

        self._current_image_path = loaded.image_path
        self._set_selected_run_id(loaded.id)
        self.status_changed.emit("Run loaded")
        self.emit_state_changed()
        self.run_loaded.emit(loaded)
        return loaded

    def open_run(self, run_id: int) -> LoadedRun | None:
        """Alias for UI code that treats run loading as an open action."""
        return self.load_run(run_id)

    def _set_selected_run_id(self, run_id: int | None) -> None:
        if self._selected_run_id == run_id:
            return
        self._selected_run_id = run_id
        self.selected_run_changed.emit(run_id)


def polygon_arrays(
    points: Any,
) -> tuple[NDArray[np.floating[Any]], NDArray[np.floating[Any]]] | tuple[None, None]:
    """Split an ``ImageViewer`` region selection into the analysis layer's alpha/beta arrays.

    The viewer emits a flat list of ``(x, y)`` image coordinates; ``threshold_image_data`` wants
    two parallel float arrays and a closed ring. ``(None, None)`` comes back for anything that
    isn't a usable polygon — no selection at all, or fewer than three points — which is also how
    a caller says "no region, use the whole image".

    Shared by both Qt controllers: the Library workspace (``QtAnalysisController``) and the
    cockpit's inspect drawer (``SessionController.redetect_in_region``) get the same list from
    the same widget, so they must agree on how to read it.
    """
    if not points:
        return None, None
    polygon = list(points)
    if len(polygon) < 3:
        return None, None
    if polygon[0] != polygon[-1]:
        polygon.append(polygon[0])
    alpha = np.array([point[0] for point in polygon], dtype=float)
    beta = np.array([point[1] for point in polygon], dtype=float)
    return alpha, beta


def first_image_path_from_mime(mime_data: Any) -> str | None:
    """Return first dropped local image path from Qt mime data."""
    if not mime_data.hasUrls():
        return None
    for url in mime_data.urls():
        if not url.isLocalFile():
            continue
        path = Path(url.toLocalFile())
        if path.suffix.lower() in IMAGE_SUFFIXES:
            return str(path)
    return None


def _image_path_from_input(image: Image.Image | str | Path) -> str | None:
    if isinstance(image, Path):
        return str(image)
    if isinstance(image, str):
        return image
    return _image_path_from_source(image)


def _image_path_from_source(image: Image.Image | None) -> str | None:
    if image is None:
        return None
    filename = getattr(image, "filename", None)
    return str(filename) if filename else None
