"""Collections sidebar — Phase C stub. Tree + drag-drop arrives in Phase F."""

from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout


class Sidebar(QFrame):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("Sidebar")
        self.setMinimumWidth(240)
        self.setMaximumWidth(320)

        layout = QVBoxLayout(self)

        heading = QLabel("Collections")
        heading.setObjectName("Heading")
        layout.addWidget(heading)

        placeholder = QLabel("(empty — Phase F)")
        placeholder.setObjectName("Subheading")
        layout.addWidget(placeholder)

        layout.addStretch()
