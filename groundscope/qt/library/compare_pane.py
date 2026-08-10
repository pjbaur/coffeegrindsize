"""Library compare detail: 2-4 sessions' PSD curves and D50 trends overlaid, color-coded.

Spec: ``docs/superpowers/specs/2026-08-10-cross-session-compare-overlay-design.md``. DB-free
like every library pane — ``LibraryView`` builds :class:`CompareEntry` objects (the only place
with database access) and this pane renders them. The summary table is not decoration: two of
the four ``theme.SERIES`` hues sit below 3:1 contrast on white, so the table + legend are the
relief channel that keeps session identity from being color-alone.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QLabel,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from groundscope.qt.library._common import EMPTY, format_um
from groundscope.qt.widgets.compare_charts import CompareGroup, ComparePsdChart, CompareTrendChart

_COLUMNS = ("", "Session", "Grinder › Burr set", "Shots", "Median D50", "Target")


@dataclass(frozen=True)
class CompareEntry:
    """Everything the pane shows about one compared session, precomputed by ``LibraryView``."""

    session_id: int
    label: str
    color: str
    runs: list
    grinder_name: str
    burr_set_name: str
    median_d50_um: float | None
    target_text: str


class ComparePane(QWidget):
    """Read-only side-by-side view of the compared sessions. No signals in V1."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        self.heading = QLabel(EMPTY)
        self.heading.setObjectName("Heading")
        layout.addWidget(self.heading)

        self.table = QTableWidget(0, len(_COLUMNS))
        self.table.setHorizontalHeaderLabels(list(_COLUMNS))
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 24)
        layout.addWidget(self.table)

        charts = QSplitter(Qt.Orientation.Horizontal)
        self.psd_chart = ComparePsdChart()
        self.trend_chart = CompareTrendChart()
        charts.addWidget(self.psd_chart)
        charts.addWidget(self.trend_chart)
        charts.setStretchFactor(0, 1)
        charts.setStretchFactor(1, 1)
        layout.addWidget(charts, 1)

    def set_sessions(self, entries: list[CompareEntry]) -> None:
        rows = list(entries or [])
        if not rows:
            self.heading.setText(EMPTY)
            self.table.setRowCount(0)
            self.psd_chart.set_groups([])
            self.trend_chart.set_groups([])
            return

        self.heading.setText(f"Comparing {len(rows)} sessions")
        self.table.setRowCount(len(rows))
        for row, entry in enumerate(rows):
            swatch = QTableWidgetItem()
            swatch.setBackground(QColor(entry.color))
            values = (
                entry.label,
                f"{entry.grinder_name} › {entry.burr_set_name}",
                str(len(entry.runs)),
                format_um(entry.median_d50_um),
                entry.target_text,
            )
            self.table.setItem(row, 0, swatch)
            for column, text in enumerate(values, start=1):
                self.table.setItem(row, column, QTableWidgetItem(text))

        groups = [
            CompareGroup(session_id=e.session_id, label=e.label, color=e.color, runs=e.runs) for e in rows
        ]
        self.psd_chart.set_groups(groups)
        self.trend_chart.set_groups(groups)


__all__ = ["CompareEntry", "ComparePane"]
