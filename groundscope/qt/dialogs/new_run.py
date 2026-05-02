"""Dialog for creating a saved analysis run."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from PySide6.QtCore import QDate, QDateTime, QTime
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)


@dataclass(frozen=True)
class NewRunValues:
    burr_set_id: int
    image_path: str
    captured_at: datetime
    grind_setting: str | None = None
    dose_g: float | None = None
    notes: str | None = None
    favorite: bool = False


class NewRunDialog(QDialog):
    def __init__(
        self,
        burr_sets: Iterable[Any] | None = None,
        *,
        selected_burr_set_id: int | None = None,
        image_path: str = "",
        parent=None,  # noqa: ANN001
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("New Run")

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.burr_set_combo = QComboBox()
        form.addRow("Burr set", self.burr_set_combo)

        image_row = QWidget()
        image_layout = QHBoxLayout(image_row)
        image_layout.setContentsMargins(0, 0, 0, 0)
        self.image_path_edit = QLineEdit(image_path)
        self.image_path_edit.setPlaceholderText("Image path")
        self.browse_button = QPushButton("Browse...")
        self.browse_button.clicked.connect(self._browse_image)
        image_layout.addWidget(self.image_path_edit, 1)
        image_layout.addWidget(self.browse_button)
        form.addRow("Image", image_row)

        self.captured_at_edit = QDateTimeEdit()
        self.captured_at_edit.setCalendarPopup(True)
        self.captured_at_edit.setDateTime(QDateTime.currentDateTime())
        form.addRow("Captured", self.captured_at_edit)

        self.grind_setting_edit = QLineEdit()
        self.grind_setting_edit.setPlaceholderText("Example: 6.2, 14 clicks, EK 7")
        form.addRow("Setting", self.grind_setting_edit)

        self.dose_spin = QDoubleSpinBox()
        self.dose_spin.setRange(0.0, 500.0)
        self.dose_spin.setDecimals(2)
        self.dose_spin.setSuffix(" g")
        self.dose_spin.setSpecialValueText("Not set")
        form.addRow("Dose", self.dose_spin)

        self.favorite_check = QCheckBox("Favorite")
        form.addRow("", self.favorite_check)

        self.notes_edit = QTextEdit()
        self.notes_edit.setPlaceholderText("Optional notes")
        self.notes_edit.setFixedHeight(96)
        form.addRow("Notes", self.notes_edit)

        layout.addLayout(form)

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

        self.burr_set_combo.currentIndexChanged.connect(self._update_ok_state)
        self.image_path_edit.textChanged.connect(self._update_ok_state)
        self.set_burr_sets(burr_sets or [], selected_burr_set_id=selected_burr_set_id)
        self._update_ok_state()

    def set_burr_sets(self, burr_sets: Iterable[Any], *, selected_burr_set_id: int | None = None) -> None:
        self.burr_set_combo.clear()
        self.burr_set_combo.addItem("Select burr set...", None)
        for burr_set in burr_sets:
            burr_set_id = getattr(burr_set, "id", None)
            if burr_set_id is None:
                continue
            self.burr_set_combo.addItem(str(getattr(burr_set, "name", f"Burr set {burr_set_id}")), int(burr_set_id))
        if selected_burr_set_id is not None and self.burr_set_combo.findData(int(selected_burr_set_id)) < 0:
            self.burr_set_combo.addItem(f"Burr set {selected_burr_set_id}", int(selected_burr_set_id))
        if selected_burr_set_id is not None:
            index = self.burr_set_combo.findData(int(selected_burr_set_id))
            if index >= 0:
                self.burr_set_combo.setCurrentIndex(index)
        self._update_ok_state()

    def values(self) -> NewRunValues:
        qdatetime = self.captured_at_edit.dateTime()
        qdate = qdatetime.date()
        qtime = qdatetime.time()
        captured_at = datetime(
            qdate.year(),
            qdate.month(),
            qdate.day(),
            qtime.hour(),
            qtime.minute(),
            qtime.second(),
        )
        grind_setting = self.grind_setting_edit.text().strip()
        dose_g = self.dose_spin.value()
        notes = self.notes_edit.toPlainText().strip()
        return NewRunValues(
            burr_set_id=int(self.burr_set_combo.currentData()),
            image_path=self.image_path_edit.text().strip(),
            captured_at=captured_at,
            grind_setting=grind_setting or None,
            dose_g=None if dose_g == 0.0 else dose_g,
            notes=notes or None,
            favorite=self.favorite_check.isChecked(),
        )

    def payload(self) -> dict[str, int | str | datetime | float | bool | None]:
        values = self.values()
        return {
            "burr_set_id": values.burr_set_id,
            "image_path": values.image_path,
            "captured_at": values.captured_at,
            "grind_setting": values.grind_setting,
            "dose_g": values.dose_g,
            "notes": values.notes,
            "favorite": values.favorite,
        }

    def set_values(
        self,
        *,
        burr_set_id: int | None = None,
        image_path: str = "",
        captured_at: datetime | None = None,
        grind_setting: str | None = None,
        dose_g: float | None = None,
        notes: str | None = None,
        favorite: bool = False,
    ) -> None:
        if burr_set_id is not None:
            index = self.burr_set_combo.findData(int(burr_set_id))
            if index < 0:
                self.burr_set_combo.addItem(f"Burr set {burr_set_id}", int(burr_set_id))
                index = self.burr_set_combo.findData(int(burr_set_id))
            self.burr_set_combo.setCurrentIndex(index)
        self.image_path_edit.setText(image_path)
        if captured_at is not None:
            qdate = QDate(captured_at.year, captured_at.month, captured_at.day)
            qtime = QTime(captured_at.hour, captured_at.minute, captured_at.second)
            self.captured_at_edit.setDateTime(QDateTime(qdate, qtime))
        self.grind_setting_edit.setText(grind_setting or "")
        self.dose_spin.setValue(0.0 if dose_g is None else float(dose_g))
        self.notes_edit.setPlainText(notes or "")
        self.favorite_check.setChecked(favorite)
        self._update_ok_state()

    def _browse_image(self) -> None:
        path, _selected_filter = QFileDialog.getOpenFileName(
            self,
            "Choose Image",
            "",
            "Images (*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp)",
        )
        if path:
            self.image_path_edit.setText(path)

    def _update_ok_state(self) -> None:
        ok_button = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok_button.setEnabled(self.burr_set_combo.currentData() is not None and bool(self.image_path_edit.text().strip()))


__all__ = ["NewRunDialog", "NewRunValues"]
