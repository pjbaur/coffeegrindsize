"""Neutral Library detail pane: what the right-hand side shows before anything is selected."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

_MESSAGE = "Select a grinder, burr set, session or run to see its details."
_EMPTY_LIBRARY_HINT = "Nothing here yet — start a session to record your first shots."


class PlaceholderPane(QWidget):
    """Says why the pane is blank instead of just being blank."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        layout = QVBoxLayout(self)
        layout.addStretch(1)

        self.message_label = QLabel(_MESSAGE)
        self.message_label.setObjectName("Subheading")
        self.message_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message_label.setWordWrap(True)
        layout.addWidget(self.message_label)

        layout.addStretch(1)

    def set_empty_library(self, empty: bool) -> None:
        """Swap in the empty-collection wording, which points at the way out rather than at a
        selection the user has nothing to make."""
        self.message_label.setText(_EMPTY_LIBRARY_HINT if empty else _MESSAGE)


__all__ = ["PlaceholderPane"]
