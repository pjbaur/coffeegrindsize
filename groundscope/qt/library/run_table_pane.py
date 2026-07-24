"""Flat, sortable run table — the Grinder / All Samples / Favorites detail pane (spec §3).

``QTableView`` + ``QSortFilterProxyModel`` rather than a ``QTableWidget``: sorting has to be
*numeric*, and the displayed strings are formatted ("512 µm", "1.83", "—"). Sorting those
lexicographically would put 1000 µm before 512 µm. Each cell therefore carries the raw
comparable value under :data:`SORT_ROLE`, which the proxy is told to sort on, so what the user
sees and what the sort compares are deliberately two different things.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from PySide6.QtCore import QModelIndex, QSortFilterProxyModel, Qt, Signal
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QLabel,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from groundscope.qt.library._common import (
    EMPTY,
    format_count,
    format_datetime,
    format_ratio,
    format_setting,
    format_um,
)

#: Raw, comparable value behind a formatted cell — what the proxy actually sorts on.
SORT_ROLE = int(Qt.ItemDataRole.UserRole) + 1
#: The run a row stands for, carried on column 0.
RUN_ID_ROLE = int(Qt.ItemDataRole.UserRole) + 2

_COLUMNS = ("Captured", "Grind setting", "D50", "Span", "Quality", "Favorite")

#: Sorts missing values last in ascending order rather than first. A run with no D50 is not
#: "the smallest run"; it is a run with no answer, and burying it beats topping the table with it.
_MISSING = float("inf")


class RunTablePane(QWidget):
    """A flat list of runs from anywhere in the collection, sortable by any column."""

    run_activated = Signal(int)  # run id — double-click opens the Run pane

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        self.title_label = QLabel(EMPTY)
        self.title_label.setObjectName("Heading")
        layout.addWidget(self.title_label)

        self.subtitle_label = QLabel("")
        self.subtitle_label.setObjectName("Subheading")
        layout.addWidget(self.subtitle_label)

        self.model = QStandardItemModel(0, len(_COLUMNS), self)
        self.model.setHorizontalHeaderLabels(list(_COLUMNS))
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortRole(SORT_ROLE)

        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.doubleClicked.connect(self._on_activated)
        layout.addWidget(self.table, 1)

    def set_runs(self, title: str, runs: Any, *, subtitle: str = "") -> None:
        self.title_label.setText(title)
        rows = list(runs or [])
        self.subtitle_label.setText(subtitle or (f"{len(rows)} run" if len(rows) == 1 else f"{len(rows)} runs"))

        self.model.removeRows(0, self.model.rowCount())
        for run in rows:
            self.model.appendRow(_row_for(run))

    def displayed_run_ids(self) -> list[int]:
        """Run ids in the order the table currently shows them (i.e. after any sort)."""
        ids: list[int] = []
        for row in range(self.proxy.rowCount()):
            index = self.proxy.index(row, 0)
            ids.append(int(self.proxy.data(index, RUN_ID_ROLE)))
        return ids

    def _on_activated(self, index: QModelIndex) -> None:
        run_id = self.proxy.data(self.proxy.index(index.row(), 0), RUN_ID_ROLE)
        if run_id is not None:
            self.run_activated.emit(int(run_id))


def _row_for(run: Any) -> list[QStandardItem]:
    captured_at = getattr(run, "captured_at", None)
    favorite = bool(getattr(run, "favorite", False))
    cells = [
        _cell(format_datetime(captured_at), _timestamp_key(captured_at)),
        # Settings are free text ("18", "3.5", "espresso", NULL). Numeric ones are the ones a
        # user reads as a scale, so they get the real order; the rest group together at the end
        # rather than interleaving arbitrarily.
        _cell(format_setting(getattr(run, "grind_setting", None)), _number_key(getattr(run, "grind_setting", None))),
        _cell(format_um(getattr(run, "d50_um", None)), _number_key(getattr(run, "d50_um", None))),
        _cell(format_ratio(getattr(run, "span", None)), _number_key(getattr(run, "span", None))),
        _cell(
            _quality_text(run),
            _number_key(getattr(run, "quality_score", None)),
        ),
        _cell("★" if favorite else "", 1.0 if favorite else 0.0),
    ]
    cells[0].setData(int(getattr(run, "id")), RUN_ID_ROLE)
    return cells


def _quality_text(run: Any) -> str:
    score = format_count(getattr(run, "quality_score", None))
    label = str(getattr(run, "quality_label", None) or "").strip()
    if score == EMPTY:
        return label or EMPTY
    return f"{score} · {label}" if label else score


def _cell(text: str, sort_key: Any) -> QStandardItem:
    item = QStandardItem(text)
    item.setData(sort_key, SORT_ROLE)
    item.setEditable(False)
    return item


def _number_key(value: Any) -> float:
    if value is None:
        return _MISSING
    try:
        number = float(value)
    except (TypeError, ValueError):
        return _MISSING
    return _MISSING if number != number else number


def _timestamp_key(value: Any) -> float:
    if not isinstance(value, datetime):
        return _MISSING
    return value.timestamp()


__all__ = ["RUN_ID_ROLE", "SORT_ROLE", "RunTablePane"]
