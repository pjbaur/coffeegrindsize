"""Five-pill workflow stepper."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

_STEPS = ["1 Import", "2 Scale", "3 Detect", "4 Review", "5 Results"]


class StepperBar(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self._pills: list[QFrame] = []
        self._active_index = 0
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        for index, label_text in enumerate(_STEPS):
            pill = QFrame()
            pill.setProperty("stepperPill", True)
            pill_layout = QVBoxLayout(pill)
            pill_layout.setContentsMargins(10, 4, 10, 4)
            label = QLabel(label_text)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pill_layout.addWidget(label)
            layout.addWidget(pill)
            self._pills.append(pill)

        self.set_step_state(active_index=0, done_count=0)

    @property
    def active_index(self) -> int:
        return self._active_index

    def update_from_state(self, state: Any) -> None:
        done = [
            state.img_source is not None,
            state.img_source is not None and state.params.pixel_scale is not None,
            state.img_threshold is not None,
            state.nclusters is not None,
            state.nclusters is not None and state.params.pixel_scale is not None,
        ]
        done_count = 0
        for item in done:
            if not item:
                break
            done_count += 1
        active_index = min(done_count, len(_STEPS) - 1)
        self.set_step_state(active_index=active_index, done_count=done_count)

    def set_step_state(self, active_index: int, done_count: int) -> None:
        self._active_index = active_index
        for index, pill in enumerate(self._pills):
            pill.setProperty("active", index == active_index)
            pill.setProperty("done", index < done_count)
            pill.style().unpolish(pill)
            pill.style().polish(pill)
            pill.update()
