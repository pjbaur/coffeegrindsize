"""Left step-panel card — Phase C stub. Drag-drop + contextual content arrive in Phase D."""

from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QVBoxLayout


class StepPanel(QFrame):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("Card")

        layout = QVBoxLayout(self)

        heading = QLabel("Step 1 of 5")
        heading.setObjectName("Heading")
        layout.addWidget(heading)

        instruction = QLabel("Drop an image here or click below.")
        instruction.setObjectName("Subheading")
        layout.addWidget(instruction)

        choose = QPushButton("Choose Image…")
        choose.setProperty("primary", True)
        layout.addWidget(choose)

        layout.addStretch()
