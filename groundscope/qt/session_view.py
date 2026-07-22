"""Session mode: the dial-in cockpit (spec §2). Stubbed until Phase 6."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget


class SessionView(QWidget):
    """Placeholder for the Session cockpit built in Phase 6.

    Holds no controller wiring yet — ``MainWindow`` already owns a
    :class:`~groundscope.qt.session_controller.SessionController` per spec
    §5, but this view does not consume it until the cockpit (header, charts,
    shot rail, drop handling) lands.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        label = QLabel("Session cockpit coming in Phase 6.")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(label)


__all__ = ["SessionView"]
