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
            # Qt Style Sheets have no :first-of-type/:last-of-type pseudo-states;
            # a dynamic property is how the outer-corner rounding is selected in
            # QSS, mirroring stepper.py's stepperPill/active/done convention.
            button.setProperty("segment", "first" if index == 0 else "last")
            self._group.addButton(button, index)
            layout.addWidget(button)
            self._buttons.append(button)

        self._buttons[SESSION].setChecked(True)
        self._last_emitted_index = SESSION
        self._restyle()
        self._group.idClicked.connect(self._on_clicked)

    @property
    def current_index(self) -> int:
        return self._group.checkedId()

    def click(self, index: int) -> None:
        """Simulate a user click on segment ``index`` (test/automation helper).

        Unlike :meth:`set_mode`, this goes through the real button-click path
        and does emit ``mode_changed`` when the segment changes, exactly as a
        mouse click would.
        """
        self._buttons[index].click()

    def set_mode(self, index: int) -> None:
        """Move the checked button to ``index`` without re-emitting ``mode_changed``.

        Guards against signal loops when a caller (e.g. ``MainWindow`` reacting
        to a keyboard shortcut) drives the switch programmatically and does not
        want its own ``mode_changed`` connection to fire back at itself.
        """
        if not 0 <= index < len(self._buttons):
            raise ValueError(f"Invalid mode index: {index}")
        button = self._buttons[index]
        if not button.isChecked():
            blocked = self._group.blockSignals(True)
            button.setChecked(True)
            self._group.blockSignals(blocked)
        # Always restyle, even if this index was already checked: keeps the
        # active/inactive dynamic properties self-correcting rather than
        # trusting isChecked() to have never drifted from them.
        self._restyle()
        self._last_emitted_index = index

    def _on_clicked(self, index: int) -> None:
        self._restyle()
        if index == self._last_emitted_index:
            # QPushButton.clicked (and QButtonGroup.idClicked) fires on every
            # click, including a re-click of the already-active segment in an
            # exclusive group — that's not a mode change, so don't emit.
            return
        self._last_emitted_index = index
        self.mode_changed.emit(index)

    def _restyle(self) -> None:
        for button in self._buttons:
            button.setProperty("active", button.isChecked())
            button.style().unpolish(button)
            button.style().polish(button)
            button.update()


__all__ = ["ModeSwitch", "SESSION", "LIBRARY"]
