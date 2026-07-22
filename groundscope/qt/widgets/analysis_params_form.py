"""Shared editor for the six detection-tuning parameters (Session Cockpit spec §2).

Used by both ``CalibrationSheet`` (session-level defaults) and ``InspectDrawer`` (per-run
overrides) so the field set and ranges live in exactly one place. Threshold and pixel scale are
NOT here — those are calibration-level concerns owned by ``CalibrationSheet`` directly.
"""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtWidgets import QCheckBox, QDoubleSpinBox, QFormLayout, QWidget

from groundscope.core.state import AnalysisParams

#: Fields this form edits, in the same order as ``AnalysisParams`` minus ``threshold``/``pixel_scale``.
FIELDS: tuple[str, ...] = (
    "max_cluster_axis",
    "min_surface",
    "min_roundness",
    "reference_threshold",
    "maxcost",
    "quick",
)


class AnalysisParamsForm(QWidget):
    """Editable form for ``max_cluster_axis`` / ``min_surface`` / ``min_roundness`` /
    ``reference_threshold`` / ``maxcost`` / ``quick``.

    ``values()`` always returns a complete dict of the six fields; it does not know about
    "unchanged from baseline" — callers compare against :meth:`is_at_baseline` (or a stored
    baseline dict) to decide whether an override should collapse to ``None`` before persisting.
    """

    def __init__(self, baseline: AnalysisParams | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        layout = QFormLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.max_axis_spin = QDoubleSpinBox()
        self.max_axis_spin.setRange(0.0, 100_000.0)
        self.max_axis_spin.setDecimals(1)
        layout.addRow("Max cluster axis", self.max_axis_spin)

        self.min_surface_spin = QDoubleSpinBox()
        self.min_surface_spin.setRange(0.0, 100_000.0)
        self.min_surface_spin.setDecimals(1)
        layout.addRow("Min surface", self.min_surface_spin)

        self.min_roundness_spin = QDoubleSpinBox()
        self.min_roundness_spin.setRange(0.0, 1.0)
        self.min_roundness_spin.setSingleStep(0.05)
        self.min_roundness_spin.setDecimals(3)
        layout.addRow("Min roundness", self.min_roundness_spin)

        self.reference_threshold_spin = QDoubleSpinBox()
        self.reference_threshold_spin.setRange(0.0, 1.0)
        self.reference_threshold_spin.setSingleStep(0.05)
        self.reference_threshold_spin.setDecimals(2)
        layout.addRow("Reference threshold", self.reference_threshold_spin)

        self.maxcost_spin = QDoubleSpinBox()
        self.maxcost_spin.setRange(0.0, 10.0)
        self.maxcost_spin.setDecimals(2)
        layout.addRow("Max cost", self.maxcost_spin)

        self.quick_check = QCheckBox("Quick clustering")
        layout.addRow("", self.quick_check)

        self.set_values(baseline if baseline is not None else AnalysisParams())

    def set_values(self, params: AnalysisParams) -> None:
        self.max_axis_spin.setValue(float(params.max_cluster_axis))
        self.min_surface_spin.setValue(float(params.min_surface))
        self.min_roundness_spin.setValue(float(params.min_roundness))
        self.reference_threshold_spin.setValue(float(params.reference_threshold))
        self.maxcost_spin.setValue(float(params.maxcost))
        self.quick_check.setChecked(bool(params.quick))

    def values(self) -> dict[str, float | bool]:
        return {
            "max_cluster_axis": self.max_axis_spin.value(),
            "min_surface": self.min_surface_spin.value(),
            "min_roundness": self.min_roundness_spin.value(),
            "reference_threshold": self.reference_threshold_spin.value(),
            "maxcost": self.maxcost_spin.value(),
            "quick": self.quick_check.isChecked(),
        }

    def is_at_baseline(self, baseline: AnalysisParams) -> bool:
        """True if every field still matches ``baseline`` (nothing was edited)."""
        current = self.values()
        return (
            current["max_cluster_axis"] == float(baseline.max_cluster_axis)
            and current["min_surface"] == float(baseline.min_surface)
            and current["min_roundness"] == float(baseline.min_roundness)
            and current["reference_threshold"] == float(baseline.reference_threshold)
            and current["maxcost"] == float(baseline.maxcost)
            and current["quick"] == bool(baseline.quick)
        )


def params_from_json(params_json: dict | None, base: AnalysisParams | None = None) -> AnalysisParams:
    """Overlay a persisted ``params_json`` dict onto a baseline ``AnalysisParams``.

    Tolerates unknown/extra keys (forward-compatible read of persisted data, mirroring
    ``SessionController._params_from_session``'s tolerant-read convention) rather than raising.
    """
    params = replace(base) if base is not None else AnalysisParams()
    for key, value in (params_json or {}).items():
        if key in FIELDS:
            setattr(params, key, value)
    return params


__all__ = ["FIELDS", "AnalysisParamsForm", "params_from_json"]
