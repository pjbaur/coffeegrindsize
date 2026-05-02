"""Right-column metric card — Phase C stub base. Specialized cards land in Phase E."""

from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout


class MetricCard(QFrame):
    def __init__(self, title: str, value: str = "—", tag: str = "") -> None:
        super().__init__()
        self.setObjectName("Card")

        layout = QVBoxLayout(self)

        title_label = QLabel(title)
        title_label.setObjectName("Subheading")
        layout.addWidget(title_label)

        value_label = QLabel(value)
        value_label.setObjectName("Heading")
        layout.addWidget(value_label)

        tag_label = QLabel(tag)
        tag_label.setObjectName("Subheading")
        layout.addWidget(tag_label)
