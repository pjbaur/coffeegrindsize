"""Session Cockpit header: identity, target, calibration, watch folder, end session."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton


class SessionHeader(QFrame):
    """Fixed-height strip summarizing the active session (spec §2.1).

    ``update_from_session`` is the read path: it accepts a session-like object exposing
    ``bean``, ``target_d50_um``, ``target_tolerance_um``, ``pixel_scale``, and
    ``watch_folder`` (or ``None`` to clear to an inactive state). Grinder and burr-set names
    are passed in separately because the session row itself does not carry them.
    """

    recalibrate_requested = Signal()
    watch_toggled = Signal(bool)
    end_session_requested = Signal()

    def __init__(self, parent=None) -> None:  # noqa: ANN001
        super().__init__(parent)
        self.setObjectName("SessionHeader")
        self.setFixedHeight(64)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 8, 16, 8)
        layout.setSpacing(16)

        self.summary_label = QLabel()
        self.summary_label.setObjectName("Subheading")
        layout.addWidget(self.summary_label, 1)

        self.target_label = QLabel()
        layout.addWidget(self.target_label)

        self.calibration_chip = QPushButton()
        self.calibration_chip.setFlat(True)
        self.calibration_chip.setProperty("calibrationChip", True)
        self.calibration_chip.clicked.connect(self.recalibrate_requested.emit)
        layout.addWidget(self.calibration_chip)

        self.watch_toggle = QPushButton()
        self.watch_toggle.setCheckable(True)
        self.watch_toggle.toggled.connect(self.watch_toggled.emit)
        layout.addWidget(self.watch_toggle)

        self.end_session_button = QPushButton("End Session")
        self.end_session_button.clicked.connect(self.end_session_requested.emit)
        layout.addWidget(self.end_session_button)

        self.update_from_session(None)

    def update_from_session(
        self,
        session: Any | None,
        *,
        grinder_name: str | None = None,
        burr_set_name: str | None = None,
    ) -> None:
        if session is None:
            self.summary_label.setText("No active session")
            self.target_label.setText("No target")
            self._set_calibration_chip(None)
            self.set_watch_state(None)
            return

        bean = getattr(session, "bean", None)
        identity = " · ".join(part for part in (grinder_name, burr_set_name, bean) if part)
        self.summary_label.setText(identity or "Session")

        self.target_label.setText(
            _format_target(getattr(session, "target_d50_um", None), getattr(session, "target_tolerance_um", None))
        )
        self._set_calibration_chip(getattr(session, "pixel_scale", None))
        self.set_watch_state(getattr(session, "watch_folder", None))

    def set_watch_state(self, folder: str | None) -> None:
        """Sync the watch-folder toggle to ``folder`` without emitting ``watch_toggled``."""
        self.watch_toggle.blockSignals(True)
        self.watch_toggle.setChecked(folder is not None)
        self.watch_toggle.setText(_watch_label(folder))
        self.watch_toggle.blockSignals(False)

    def _set_calibration_chip(self, pixel_scale: float | None) -> None:
        calibrated = pixel_scale is not None
        self.calibration_chip.setText(f"✓ {pixel_scale:.1f} pix/mm" if calibrated else "Not calibrated")
        self.calibration_chip.setProperty("calibrated", calibrated)
        style = self.calibration_chip.style()
        style.unpolish(self.calibration_chip)
        style.polish(self.calibration_chip)


def _format_target(target_d50_um: float | None, target_tolerance_um: float | None) -> str:
    if target_d50_um is None:
        return "No target"
    if target_tolerance_um is None:
        return f"{target_d50_um:g} µm"
    return f"{target_d50_um:g} ± {target_tolerance_um:g} µm"


def _watch_label(folder: str | None) -> str:
    if not folder:
        return "Watch Folder"
    return f"Watching: {Path(folder).name}"


__all__ = ["SessionHeader"]
