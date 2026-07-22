"""Session Cockpit calibration sheet (spec §2): reference line + physical length → pixel scale,
plus a live thresholded-pixel preview.

Shown modally for a session's first shot and again from the header's calibration chip to
recalibrate. Owns a private, headless ``AnalysisController`` to drive the preview — the task
brief calls this out explicitly (6b.2): the controller is fine to *call* here (``apply_threshold``
is cheap), but ``detect_particles`` must never run from this dialog, full stop — it is far too
slow to run per slider tick. The threshold slider debounces (~150ms) before calling
``apply_threshold`` so a drag doesn't thrash the controller.

Also home to the SELECT_REFERENCE viewer mode — see ``shot_rail.py``'s and ``inspect_drawer.py``'s
module docstrings for the fuller Phase-5-orphaned-modes context.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from math import hypot

from PIL import Image
from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
)

from groundscope.core.controller import AnalysisController, ControllerError
from groundscope.qt.widgets.analysis_params_form import AnalysisParamsForm, params_from_json
from groundscope.qt.widgets.image_viewer import ImageViewer, ViewerMode

_THRESHOLD_DEBOUNCE_MS = 150
_THRESHOLD_RANGE = (0, 255)

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class CalibrationValues:
    pixel_scale: float
    threshold: float
    params_json: dict


class CalibrationSheet(QDialog):
    """Modal: draw a reference line, give its physical length, tune the threshold preview.

    ``initial_threshold``/``initial_params`` seed the sheet when recalibrating an already-
    calibrated session; a fresh (first-shot) calibration leaves them ``None`` and gets
    ``AnalysisParams`` defaults. There is no ``initial_pixel_scale``/reference-line seed by
    design: only the scalar ``pixel_scale`` is persisted (spec §4), not the line's endpoints, so
    recalibration always starts with the reference line undrawn.
    """

    def __init__(
        self,
        image: Image.Image,
        *,
        initial_threshold: float | None = None,
        initial_params: dict | None = None,
        parent=None,  # noqa: ANN001
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Calibrate Session")
        self.setModal(True)

        self.controller = AnalysisController()
        self.controller.load_image(image)
        self.controller.state.params = params_from_json(initial_params, self.controller.state.params)

        self._reference_start: QPointF | None = None
        self._reference_end: QPointF | None = None
        self._pixel_length: float | None = None

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(_THRESHOLD_DEBOUNCE_MS)
        self._debounce.timeout.connect(self._apply_threshold)

        layout = QVBoxLayout(self)

        self.viewer = ImageViewer()
        self.viewer.set_mode(ViewerMode.SELECT_REFERENCE)
        self.viewer.reference_line_selected.connect(self._on_reference_line)
        layout.addWidget(self.viewer, 1)

        form = QFormLayout()

        self.physical_length_spin = QDoubleSpinBox()
        self.physical_length_spin.setRange(0.0, 10_000.0)
        self.physical_length_spin.setDecimals(2)
        self.physical_length_spin.setSuffix(" mm")
        self.physical_length_spin.valueChanged.connect(self._on_physical_length_changed)
        form.addRow("Reference length", self.physical_length_spin)

        self.scale_label = QLabel()
        form.addRow("Pixel scale", self.scale_label)

        self.threshold_slider = QSlider(Qt.Orientation.Horizontal)
        self.threshold_slider.setRange(*_THRESHOLD_RANGE)
        self.threshold_slider.valueChanged.connect(self._on_threshold_slider_changed)
        form.addRow("Threshold", self.threshold_slider)

        layout.addLayout(form)

        advanced_row = QHBoxLayout()
        self.advanced_toggle = QPushButton("Advanced ▾")
        self.advanced_toggle.setCheckable(True)
        self.advanced_toggle.toggled.connect(self._on_advanced_toggled)
        advanced_row.addWidget(self.advanced_toggle)
        advanced_row.addStretch(1)
        layout.addLayout(advanced_row)

        self.advanced_form = AnalysisParamsForm(self.controller.state.params)
        self.advanced_form.setVisible(False)
        layout.addWidget(self.advanced_form)

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

        threshold = initial_threshold if initial_threshold is not None else self.controller.state.params.threshold
        # Blocked: this initial setValue must not arm the debounce timer, which would otherwise
        # fire a second, redundant apply_threshold ~150ms after the explicit call right below.
        self.threshold_slider.blockSignals(True)
        self.threshold_slider.setValue(round(threshold))
        self.threshold_slider.blockSignals(False)
        self._apply_threshold()  # initial preview; a one-time dialog-open call, not a slider tick
        self._update_scale_label()
        self._update_ok_state()

    # -- reference line ----------------------------------------------------------------------

    def _on_reference_line(self, start: QPointF, end: QPointF) -> None:
        self._reference_start = start
        self._reference_end = end
        self._pixel_length = hypot(end.x() - start.x(), end.y() - start.y())
        self._update_scale_label()
        self._update_ok_state()

    def _on_physical_length_changed(self, _value: float) -> None:
        self._update_scale_label()
        self._update_ok_state()

    def _pixel_scale(self) -> float | None:
        physical_mm = self.physical_length_spin.value()
        if self._pixel_length is None or physical_mm <= 0:
            return None
        return self._pixel_length / physical_mm

    def _update_scale_label(self) -> None:
        scale = self._pixel_scale()
        self.scale_label.setText("Draw a reference line" if scale is None else f"{scale:.1f} pix/mm")

    # -- threshold preview ---------------------------------------------------------------------

    def _on_threshold_slider_changed(self, _value: int) -> None:
        self._debounce.start()  # restart on every tick; only the value ~150ms after the last tick fires

    def _apply_threshold(self) -> None:
        try:
            self.controller.apply_threshold(float(self.threshold_slider.value()))
        except ControllerError:
            log.exception("Threshold preview failed")
            return
        self.viewer.set_image(self.controller.state.img_threshold)
        if self._reference_start is not None and self._reference_end is not None:
            # set_image() clears the whole scene, including the reference line; redraw it.
            self.viewer.set_reference_line(self._reference_start, self._reference_end)

    # -- advanced params -----------------------------------------------------------------------

    def _on_advanced_toggled(self, checked: bool) -> None:
        self.advanced_form.setVisible(checked)
        self.advanced_toggle.setText("Advanced ▴" if checked else "Advanced ▾")

    # -- OK gating + result ---------------------------------------------------------------------

    def _update_ok_state(self) -> None:
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(self._pixel_scale() is not None)

    def values(self) -> CalibrationValues:
        scale = self._pixel_scale()
        assert scale is not None, "values() called while OK was disabled"
        return CalibrationValues(
            pixel_scale=scale,
            threshold=float(self.threshold_slider.value()),
            params_json=self.advanced_form.values(),
        )


__all__ = ["CalibrationSheet", "CalibrationValues"]
