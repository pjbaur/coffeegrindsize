"""Library burr-set detail: sessions list plus the burr-wear drift chart (spec §3).

The drift chart fills the slot spec §3 sketched and "Out of Scope (V1)" withdrew: D50 at
comparable grind settings across this burr set's sessions, so rising D50 at a repeated
setting reads as burr wear. Semantics live in
``docs/superpowers/specs/2026-08-10-burr-wear-drift-chart-design.md`` and
``groundscope/qt/widgets/drift_chart.py``.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from groundscope.qt.library._common import EMPTY, format_datetime, format_target, session_target
from groundscope.qt.widgets.drift_chart import DriftChart

_COLUMNS = ("Started", "Bean", "Target", "Runs")


class BurrSetDetailPane(QWidget):
    """A burr set's sessions, newest first."""

    session_activated = Signal(int)  # session id — double-click drills into the Session pane

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._session_ids: list[int] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        self.title_label = QLabel(EMPTY)
        self.title_label.setObjectName("Heading")
        layout.addWidget(self.title_label)

        self.subtitle_label = QLabel("")
        self.subtitle_label.setObjectName("Subheading")
        layout.addWidget(self.subtitle_label)

        self.session_table = QTableWidget(0, len(_COLUMNS))
        self.session_table.setHorizontalHeaderLabels(list(_COLUMNS))
        self.session_table.verticalHeader().setVisible(False)
        self.session_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.session_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.session_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.session_table.doubleClicked.connect(self._on_activated)
        layout.addWidget(self.session_table, 1)

        self.drift_chart = DriftChart()
        layout.addWidget(self.drift_chart, 1)

    def set_burr_set(self, burr_set: Any, sessions: Any, runs_by_session: dict[int, Any] | None = None) -> None:
        """Render ``burr_set`` and its ``sessions`` (expected newest-first, as the repository lists them).

        ``runs_by_session`` maps session id → that session's runs, excluded runs included —
        the Runs column counts them, and the drift chart filters them itself. It is passed in
        rather than read off ``session.runs`` so the caller can fill it with one query per
        session on an open DB session instead of this pane lazy-loading relationships from
        detached ORM objects.
        """
        runs_map = runs_by_session or {}
        rows = list(sessions or [])
        self._session_ids = [int(getattr(item, "id")) for item in rows]

        if burr_set is None:
            self.title_label.setText(EMPTY)
            self.subtitle_label.setText("")
            self.session_table.setRowCount(0)
            self.drift_chart.set_sessions([], {})
            return

        self.title_label.setText(str(getattr(burr_set, "name", None) or "Unnamed burr set"))
        self.subtitle_label.setText(_subtitle(burr_set, len(rows)))

        self.session_table.setRowCount(len(rows))
        for row, session in enumerate(rows):
            values = (
                format_datetime(getattr(session, "started_at", None), fmt="%Y-%m-%d %H:%M"),
                str(getattr(session, "bean", None) or "").strip() or EMPTY,
                format_target(session_target(session)),
                str(len(runs_map.get(int(getattr(session, "id")), []))),
            )
            for column, text in enumerate(values):
                self.session_table.setItem(row, column, QTableWidgetItem(text))

        self.drift_chart.set_sessions(rows, runs_map)

    def _on_activated(self, index: Any) -> None:
        row = index.row()
        if 0 <= row < len(self._session_ids):
            self.session_activated.emit(self._session_ids[row])


def _subtitle(burr_set: Any, session_count: int) -> str:
    parts: list[str] = []
    rotation_count = getattr(burr_set, "rotation_count", None)
    if rotation_count is not None:
        parts.append(f"{int(rotation_count)} rotations")
    installed_at = getattr(burr_set, "installed_at", None)
    if installed_at is not None:
        parts.append(f"installed {format_datetime(installed_at, fmt='%Y-%m-%d')}")
    parts.append(f"{session_count} session" if session_count == 1 else f"{session_count} sessions")
    return " · ".join(parts)


__all__ = ["BurrSetDetailPane"]
