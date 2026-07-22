"""Library burr-set detail: the sessions recorded against one set of burrs (spec §3).

**No drift chart.** Spec §3 sketches a long-term burr-wear chart here and "Out of Scope (V1)"
then withdraws it ("Burr-wear drift chart (sessions list ships; chart may be stubbed)"). This
pane therefore ships the sessions list and *says* the chart isn't available — a placeholder
axis drawn from whatever data happened to be to hand would be a claim about burr wear that
nothing here computed.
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

_COLUMNS = ("Started", "Bean", "Target", "Runs")

_DRIFT_NOTICE = "Long-term drift chart (burr wear across sessions): not available yet."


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

        self.drift_notice = QLabel(_DRIFT_NOTICE)
        self.drift_notice.setObjectName("MetricTag")
        self.drift_notice.setWordWrap(True)
        layout.addWidget(self.drift_notice)

    def set_burr_set(self, burr_set: Any, sessions: Any, run_counts: dict[int, int] | None = None) -> None:
        """Render ``burr_set`` and its ``sessions`` (expected newest-first, as the repository lists them).

        ``run_counts`` maps session id → run count. It is passed in rather than read off
        ``session.runs`` so the caller can satisfy it with one aggregate query instead of this
        pane lazy-loading a relationship per row from a detached ORM object.
        """
        counts = run_counts or {}
        rows = list(sessions or [])
        self._session_ids = [int(getattr(item, "id")) for item in rows]

        if burr_set is None:
            self.title_label.setText(EMPTY)
            self.subtitle_label.setText("")
            self.session_table.setRowCount(0)
            return

        self.title_label.setText(str(getattr(burr_set, "name", None) or "Unnamed burr set"))
        self.subtitle_label.setText(_subtitle(burr_set, len(rows)))

        self.session_table.setRowCount(len(rows))
        for row, session in enumerate(rows):
            values = (
                format_datetime(getattr(session, "started_at", None), fmt="%Y-%m-%d %H:%M"),
                str(getattr(session, "bean", None) or "").strip() or EMPTY,
                format_target(session_target(session)),
                str(counts.get(int(getattr(session, "id")), 0)),
            )
            for column, text in enumerate(values):
                self.session_table.setItem(row, column, QTableWidgetItem(text))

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
