"""Center image viewer — Phase C stub. QGraphicsView pipeline arrives in Phase D."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout


class ImageViewer(QFrame):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("Card")

        layout = QVBoxLayout(self)

        placeholder = QLabel("(no image loaded)")
        placeholder.setObjectName("Subheading")
        placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(placeholder)
