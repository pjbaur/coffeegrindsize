"""Five-pill workflow stepper — Phase C stub. State wiring arrives in Phase D."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

_STEPS = ["1 Import", "2 Scale", "3 Detect", "4 Review", "5 Results"]


class StepperBar(QWidget):
    def __init__(self) -> None:
        super().__init__()
        layout = QHBoxLayout(self)

        for index, label_text in enumerate(_STEPS):
            pill = QFrame()
            pill.setProperty("stepperPill", True)
            if index == 0:
                pill.setProperty("active", True)
            pill_layout = QVBoxLayout(pill)
            label = QLabel(label_text)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pill_layout.addWidget(label)
            layout.addWidget(pill)
