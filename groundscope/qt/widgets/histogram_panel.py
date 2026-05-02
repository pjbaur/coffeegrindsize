"""Bottom histogram panel — Phase C stub. Matplotlib canvas + tabs arrive in Phase E."""

from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout


class HistogramPanel(QFrame):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("Card")

        layout = QVBoxLayout(self)

        placeholder = QLabel("(histogram — Phase E)")
        placeholder.setObjectName("Subheading")
        layout.addWidget(placeholder)
