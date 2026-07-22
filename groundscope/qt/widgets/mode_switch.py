"""Session/Library segmented mode control (spec §1)."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QPushButton, QWidget

SESSION = 0
LIBRARY = 1

_LABELS = ["Session", "Library"]


class ModeSwitch(QWidget):
    """Two-button segmented control choosing between Session and Library mode."""

    mode_changed = Signal(int)  # 0 = Session, 1 = Library

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._buttons: list[QPushButton] = []
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        for index, label in enumerate(_LABELS):
            button = QPushButton(label)
            button.setCheckable(True)
            button.setProperty("modeSwitchButton", True)
            self._group.addButton(button, index)
            layout.addWidget(button)
            self._buttons.append(button)

        self._buttons[SESSION].setChecked(True)
        self._restyle()
        self._group.idClicked.connect(self._on_clicked)

    @property
    def current_index(self) -> int:
        return self._group.checkedId()

    def set_mode(self, index: int) -> None:
        """Move the checked button to ``index`` without re-emitting ``mode_changed``.

        Guards against signal loops when a caller (e.g. ``MainWindow`` reacting
        to a keyboard shortcut) drives the switch programmatically and does not
        want its own ``mode_changed`` connection to fire back at itself.
        """
        button = self._buttons[index]
        if button.isChecked():
            return
        blocked = self._group.blockSignals(True)
        button.setChecked(True)
        self._group.blockSignals(blocked)
        self._restyle()

    def _on_clicked(self, index: int) -> None:
        self._restyle()
        self.mode_changed.emit(index)

    def _restyle(self) -> None:
        for button in self._buttons:
            button.setProperty("active", button.isChecked())
            button.style().unpolish(button)
            button.style().polish(button)
            button.update()


__all__ = ["ModeSwitch", "SESSION", "LIBRARY"]
