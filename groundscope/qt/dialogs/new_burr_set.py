"""Dialog for creating a burr-set collection under a grinder."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Any

from PySide6.QtCore import QDate
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLineEdit,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
)


@dataclass(frozen=True)
class NewBurrSetValues:
    grinder_id: int
    name: str
    installed_at: date | None = None
    rotation_count: int = 0
    notes: str | None = None


class NewBurrSetDialog(QDialog):
    def __init__(
        self,
        grinders: Iterable[Any] | None = None,
        *,
        selected_grinder_id: int | None = None,
        parent=None,  # noqa: ANN001
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("New Burr Set")

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.grinder_combo = QComboBox()
        form.addRow("Grinder", self.grinder_combo)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Burr set name")
        form.addRow("Name", self.name_edit)

        self.has_installed_date_check = QCheckBox("Set install date")
        self.installed_at_edit = QDateEdit()
        self.installed_at_edit.setCalendarPopup(True)
        self.installed_at_edit.setDate(QDate.currentDate())
        form.addRow("", self.has_installed_date_check)
        form.addRow("Installed", self.installed_at_edit)

        self.rotation_count_spin = QSpinBox()
        self.rotation_count_spin.setRange(0, 1_000_000)
        form.addRow("Rotations", self.rotation_count_spin)

        self.notes_edit = QTextEdit()
        self.notes_edit.setPlaceholderText("Optional notes")
        self.notes_edit.setFixedHeight(96)
        form.addRow("Notes", self.notes_edit)

        layout.addLayout(form)

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

        self.name_edit.textChanged.connect(self._update_ok_state)
        self.grinder_combo.currentIndexChanged.connect(self._update_ok_state)
        self.has_installed_date_check.toggled.connect(self.installed_at_edit.setEnabled)
        self.has_installed_date_check.setChecked(False)
        self.installed_at_edit.setEnabled(False)

        self.set_grinders(grinders or [], selected_grinder_id=selected_grinder_id)

    def set_grinders(self, grinders: Iterable[Any], *, selected_grinder_id: int | None = None) -> None:
        self.grinder_combo.clear()
        self.grinder_combo.addItem("Select grinder...", None)
        for grinder in grinders:
            grinder_id = getattr(grinder, "id", None)
            if grinder_id is None:
                continue
            self.grinder_combo.addItem(str(getattr(grinder, "name", f"Grinder {grinder_id}")), int(grinder_id))
        if selected_grinder_id is not None and self.grinder_combo.findData(int(selected_grinder_id)) < 0:
            self.grinder_combo.addItem(f"Grinder {selected_grinder_id}", int(selected_grinder_id))
        if selected_grinder_id is not None:
            index = self.grinder_combo.findData(int(selected_grinder_id))
            if index >= 0:
                self.grinder_combo.setCurrentIndex(index)
        self._update_ok_state()

    def values(self) -> NewBurrSetValues:
        qdate = self.installed_at_edit.date()
        installed_at = None
        if self.has_installed_date_check.isChecked():
            installed_at = date(qdate.year(), qdate.month(), qdate.day())
        notes = self.notes_edit.toPlainText().strip()
        return NewBurrSetValues(
            grinder_id=int(self.grinder_combo.currentData()),
            name=self.name_edit.text().strip(),
            installed_at=installed_at,
            rotation_count=self.rotation_count_spin.value(),
            notes=notes or None,
        )

    def payload(self) -> dict[str, int | str | date | None]:
        values = self.values()
        return {
            "grinder_id": values.grinder_id,
            "name": values.name,
            "installed_at": values.installed_at,
            "rotation_count": values.rotation_count,
            "notes": values.notes,
        }

    def set_values(
        self,
        *,
        grinder_id: int | None = None,
        name: str = "",
        installed_at: date | None = None,
        rotation_count: int = 0,
        notes: str | None = None,
    ) -> None:
        if grinder_id is not None:
            index = self.grinder_combo.findData(int(grinder_id))
            if index < 0:
                self.grinder_combo.addItem(f"Grinder {grinder_id}", int(grinder_id))
                index = self.grinder_combo.findData(int(grinder_id))
            self.grinder_combo.setCurrentIndex(index)
        self.name_edit.setText(name)
        if installed_at is None:
            self.has_installed_date_check.setChecked(False)
        else:
            self.has_installed_date_check.setChecked(True)
            self.installed_at_edit.setDate(QDate(installed_at.year, installed_at.month, installed_at.day))
        self.rotation_count_spin.setValue(int(rotation_count))
        self.notes_edit.setPlainText(notes or "")
        self._update_ok_state()

    def _update_ok_state(self) -> None:
        ok_button = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok_button.setEnabled(bool(self.name_edit.text().strip()) and self.grinder_combo.currentData() is not None)


__all__ = ["NewBurrSetDialog", "NewBurrSetValues"]
