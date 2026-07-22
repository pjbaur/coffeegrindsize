"""Dialog for starting a new session under a grinder's burr set."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from PySide6.QtWidgets import (
    QComboBox,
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
class NewSessionValues:
    burr_set_id: int
    bean: str | None = None
    target_d50_um: float | None = None
    target_tolerance_um: float | None = None
    watch_folder: str | None = None
    notes: str | None = None


class NewSessionDialog(QDialog):
    def __init__(
        self,
        grinders: Iterable[Any] | None = None,
        *,
        selected_burr_set_id: int | None = None,
        parent=None,  # noqa: ANN001
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("New Session")

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.grinder_combo = QComboBox()
        form.addRow("Grinder", self.grinder_combo)

        self.burr_set_combo = QComboBox()
        form.addRow("Burr set", self.burr_set_combo)

        self.bean_edit = QLineEdit()
        self.bean_edit.setPlaceholderText("Optional bean")
        form.addRow("Bean", self.bean_edit)

        self.target_d50_spin = QDoubleSpinBox()
        self.target_d50_spin.setRange(0.0, 5000.0)
        self.target_d50_spin.setDecimals(1)
        self.target_d50_spin.setSuffix(" µm")
        self.target_d50_spin.setSpecialValueText("Not set")
        form.addRow("Target D50", self.target_d50_spin)

        self.target_tolerance_spin = QDoubleSpinBox()
        self.target_tolerance_spin.setRange(0.0, 2000.0)
        self.target_tolerance_spin.setDecimals(1)
        self.target_tolerance_spin.setSuffix(" µm")
        self.target_tolerance_spin.setSpecialValueText("Not set")
        form.addRow("Tolerance", self.target_tolerance_spin)

        watch_row = QWidget()
        watch_layout = QHBoxLayout(watch_row)
        watch_layout.setContentsMargins(0, 0, 0, 0)
        self.watch_folder_edit = QLineEdit()
        self.watch_folder_edit.setPlaceholderText("Optional watch folder")
        self.browse_button = QPushButton("Browse...")
        self.browse_button.clicked.connect(self._browse_watch_folder)
        watch_layout.addWidget(self.watch_folder_edit, 1)
        watch_layout.addWidget(self.browse_button)
        form.addRow("Watch folder", watch_row)

        self.notes_edit = QTextEdit()
        self.notes_edit.setPlaceholderText("Optional notes")
        self.notes_edit.setFixedHeight(96)
        form.addRow("Notes", self.notes_edit)

        layout.addLayout(form)

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

        self._grinders: list[Any] = []
        self.grinder_combo.currentIndexChanged.connect(self._on_grinder_changed)
        self.burr_set_combo.currentIndexChanged.connect(self._update_ok_state)

        self.set_grinders(grinders or [], selected_burr_set_id=selected_burr_set_id)

    def set_grinders(self, grinders: Iterable[Any], *, selected_burr_set_id: int | None = None) -> None:
        self._grinders = list(grinders)

        self.grinder_combo.blockSignals(True)
        self.grinder_combo.clear()
        self.grinder_combo.addItem("Select grinder...", None)
        for grinder in self._grinders:
            grinder_id = getattr(grinder, "id", None)
            if grinder_id is None:
                continue
            self.grinder_combo.addItem(str(getattr(grinder, "name", f"Grinder {grinder_id}")), int(grinder_id))
        self.grinder_combo.blockSignals(False)

        selected_grinder_id = self._grinder_id_for_burr_set(selected_burr_set_id)
        if selected_grinder_id is not None:
            index = self.grinder_combo.findData(int(selected_grinder_id))
            if index >= 0:
                # Blocked so this doesn't fire _on_grinder_changed and populate the burr-set combo
                # with no selection, only for the explicit call below to immediately redo it.
                self.grinder_combo.blockSignals(True)
                self.grinder_combo.setCurrentIndex(index)
                self.grinder_combo.blockSignals(False)

        self._populate_burr_sets(selected_burr_set_id=selected_burr_set_id)
        self._update_ok_state()

    def values(self) -> NewSessionValues:
        bean = self.bean_edit.text().strip()
        notes = self.notes_edit.toPlainText().strip()
        watch_folder = self.watch_folder_edit.text().strip()
        target_d50 = self.target_d50_spin.value()
        target_tolerance = self.target_tolerance_spin.value()
        return NewSessionValues(
            burr_set_id=int(self.burr_set_combo.currentData()),
            bean=bean or None,
            target_d50_um=None if target_d50 == 0.0 else target_d50,
            target_tolerance_um=None if target_tolerance == 0.0 else target_tolerance,
            watch_folder=watch_folder or None,
            notes=notes or None,
        )

    def set_values(
        self,
        *,
        bean: str = "",
        target_d50_um: float | None = None,
        target_tolerance_um: float | None = None,
        watch_folder: str = "",
        notes: str = "",
    ) -> None:
        self.bean_edit.setText(bean)
        self.target_d50_spin.setValue(0.0 if target_d50_um is None else float(target_d50_um))
        self.target_tolerance_spin.setValue(0.0 if target_tolerance_um is None else float(target_tolerance_um))
        self.watch_folder_edit.setText(watch_folder)
        self.notes_edit.setPlainText(notes)

    def _grinder_id_for_burr_set(self, burr_set_id: int | None) -> int | None:
        if burr_set_id is None:
            return None
        for grinder in self._grinders:
            for burr_set in getattr(grinder, "burr_sets", None) or []:
                if getattr(burr_set, "id", None) == burr_set_id:
                    return getattr(grinder, "id", None)
        return None

    def _on_grinder_changed(self, _index: int) -> None:
        self._populate_burr_sets()
        self._update_ok_state()

    def _populate_burr_sets(self, *, selected_burr_set_id: int | None = None) -> None:
        self.burr_set_combo.blockSignals(True)
        self.burr_set_combo.clear()
        self.burr_set_combo.addItem("Select burr set...", None)
        grinder_id = self.grinder_combo.currentData()
        burr_sets: Iterable[Any] = []
        if grinder_id is not None:
            for grinder in self._grinders:
                if getattr(grinder, "id", None) == grinder_id:
                    burr_sets = getattr(grinder, "burr_sets", None) or []
                    break
        for burr_set in burr_sets:
            burr_set_id = getattr(burr_set, "id", None)
            if burr_set_id is None:
                continue
            self.burr_set_combo.addItem(str(getattr(burr_set, "name", f"Burr set {burr_set_id}")), int(burr_set_id))
        if selected_burr_set_id is not None:
            index = self.burr_set_combo.findData(int(selected_burr_set_id))
            if index >= 0:
                self.burr_set_combo.setCurrentIndex(index)
        self.burr_set_combo.blockSignals(False)

    def _browse_watch_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Choose Watch Folder", "")
        if path:
            self.watch_folder_edit.setText(path)

    def _update_ok_state(self) -> None:
        ok_button = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok_button.setEnabled(self.burr_set_combo.currentData() is not None)


__all__ = ["NewSessionDialog", "NewSessionValues"]
