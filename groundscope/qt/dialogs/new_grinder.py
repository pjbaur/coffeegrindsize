"""Dialog for creating a grinder collection."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QLineEdit, QTextEdit, QVBoxLayout


@dataclass(frozen=True)
class NewGrinderValues:
    name: str
    notes: str | None = None


class NewGrinderDialog(QDialog):
    def __init__(self, parent=None) -> None:  # noqa: ANN001
        super().__init__(parent)
        self.setWindowTitle("New Grinder")

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Grinder name")
        form.addRow("Name", self.name_edit)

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
        self._update_ok_state()

    def values(self) -> NewGrinderValues:
        notes = self.notes_edit.toPlainText().strip()
        return NewGrinderValues(name=self.name_edit.text().strip(), notes=notes or None)

    def payload(self) -> dict[str, str | None]:
        values = self.values()
        return {"name": values.name, "notes": values.notes}

    def set_values(self, *, name: str = "", notes: str | None = None) -> None:
        self.name_edit.setText(name)
        self.notes_edit.setPlainText(notes or "")
        self._update_ok_state()

    def _update_ok_state(self) -> None:
        ok_button = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok_button.setEnabled(bool(self.name_edit.text().strip()))


__all__ = ["NewGrinderDialog", "NewGrinderValues"]
