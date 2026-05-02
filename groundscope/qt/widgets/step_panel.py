"""Contextual step panel with image import controls."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFileDialog, QFrame, QGridLayout, QLabel, QPushButton, QVBoxLayout

from groundscope.qt.controller import first_image_path_from_mime


class StepPanel(QFrame):
    image_selected = Signal(str)
    mode_requested = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("Card")
        self.setAcceptDrops(True)

        layout = QGridLayout(self)
        layout.setColumnStretch(0, 1)
        layout.setColumnStretch(1, 1)

        self._heading = QLabel("Step 1 of 5")
        self._heading.setObjectName("Heading")
        layout.addWidget(self._heading, 0, 0)

        self._instruction = QLabel("Drop image or choose file.")
        self._instruction.setObjectName("Subheading")
        self._instruction.setWordWrap(True)
        layout.addWidget(self._instruction, 1, 0)

        choose = QPushButton("Choose Image...")
        choose.setProperty("primary", True)
        choose.clicked.connect(self._choose_image)
        layout.addWidget(choose, 2, 0)

        mode_box = QFrame()
        mode_layout = QVBoxLayout(mode_box)
        for label, mode in [
            ("Reference", "SELECT_REFERENCE"),
            ("Region", "SELECT_REGION"),
            ("Erase", "ERASE"),
            ("Idle", "IDLE"),
        ]:
            button = QPushButton(label)
            button.clicked.connect(lambda _checked=False, selected=mode: self.mode_requested.emit(selected))
            mode_layout.addWidget(button)
        layout.addWidget(mode_box, 0, 1, 3, 1)

        self._tips = QLabel("Image Tips\n- Even light\n- High contrast\n- In-focus particles")
        self._tips.setObjectName("Subheading")
        layout.addWidget(self._tips, 3, 0, 1, 2)

    def update_from_state(self, state: Any) -> None:
        if state.img_source is None:
            self._heading.setText("Step 1 of 5")
            self._instruction.setText("Drop image or choose file.")
            return
        if state.params.pixel_scale is None:
            self._heading.setText("Step 2 of 5")
            self._instruction.setText("Select reference line, then set pixel scale.")
            return
        if state.img_threshold is None:
            self._heading.setText("Step 3 of 5")
            self._instruction.setText("Threshold image, then detect particles.")
            return
        if state.nclusters is None:
            self._heading.setText("Step 4 of 5")
            self._instruction.setText("Review region and erase unwanted particles.")
            return
        self._heading.setText("Step 5 of 5")
        self._instruction.setText(f"{state.nclusters} particles ready for results.")

    def dragEnterEvent(self, event) -> None:  # noqa: ANN001
        if first_image_path_from_mime(event.mimeData()) is not None:
            event.acceptProposedAction()
            return
        event.ignore()

    def dropEvent(self, event) -> None:  # noqa: ANN001
        path = first_image_path_from_mime(event.mimeData())
        if path is None:
            event.ignore()
            return
        self.image_selected.emit(path)
        event.acceptProposedAction()

    def _choose_image(self) -> None:
        path, _selected_filter = QFileDialog.getOpenFileName(
            self,
            "Choose Image",
            str(Path.home()),
            "Images (*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp)",
        )
        if path:
            self.image_selected.emit(path)
