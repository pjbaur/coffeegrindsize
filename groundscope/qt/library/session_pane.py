"""Library session detail: one session's trend, PSD overlay, run table and identity (spec §3)."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from groundscope.qt.library._common import (
    EMPTY,
    format_datetime,
    format_ratio,
    format_setting,
    format_target,
    format_um,
    session_target,
    target_verdict,
)
from groundscope.qt.widgets.session_psd_chart import SessionPsdChart
from groundscope.qt.widgets.trend_chart import TrendChart

_COLUMNS = ("Grind setting", "D50", "Span", "vs target", "Excluded")

#: Only the most recent session per burr set is resumable — resuming an older one would fork
#: history away from the newest rather than continuing it (spec §3, and the same rule the
#: sidebar's context menu enforces).
_RESUME_TOOLTIP = "Continue this session in the cockpit."


class SessionDetailPane(QWidget):
    """Everything one session says about itself, without opening the cockpit."""

    resume_requested = Signal(int)  # session id

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._session_id: int | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        header = QHBoxLayout()
        self.title_label = QLabel(EMPTY)
        self.title_label.setObjectName("Heading")
        header.addWidget(self.title_label)
        header.addStretch(1)
        self.resume_button = QPushButton("Resume Session")
        self.resume_button.setProperty("primary", True)
        self.resume_button.setToolTip(_RESUME_TOOLTIP)
        self.resume_button.setVisible(False)
        self.resume_button.clicked.connect(self._on_resume_clicked)
        header.addWidget(self.resume_button)
        layout.addLayout(header)

        self.summary_label = QLabel("")
        self.summary_label.setObjectName("Subheading")
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)

        charts = QSplitter(Qt.Orientation.Horizontal)
        self.psd_chart = SessionPsdChart()
        self.trend_chart = TrendChart()
        charts.addWidget(self.psd_chart)
        charts.addWidget(self.trend_chart)
        charts.setStretchFactor(0, 1)
        charts.setStretchFactor(1, 1)
        layout.addWidget(charts, 1)

        self.run_table = QTableWidget(0, len(_COLUMNS))
        self.run_table.setHorizontalHeaderLabels(list(_COLUMNS))
        self.run_table.verticalHeader().setVisible(False)
        self.run_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.run_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.run_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.run_table, 1)

    @property
    def session_id(self) -> int | None:
        return self._session_id

    def set_session(self, session: Any, runs: Any, *, is_latest: bool = False) -> None:
        """Render ``session`` and its ``runs`` (excluded ones included — see below).

        ``runs`` is expected to carry excluded runs too: the table's whole point is to show that
        a run *was* excluded, and both charts already drop excluded runs themselves. Passing the
        filtered list instead would silently hide runs the user deliberately set aside.
        """
        self._session_id = None if session is None else int(getattr(session, "id"))
        rows = list(runs or [])

        if session is None:
            self.title_label.setText(EMPTY)
            self.summary_label.setText("")
            self.resume_button.setVisible(False)
            self.psd_chart.set_runs([])
            self.trend_chart.set_runs([])
            self.run_table.setRowCount(0)
            return

        target = session_target(session)
        self.title_label.setText(format_datetime(getattr(session, "started_at", None), fmt="%Y-%m-%d %H:%M"))
        self.summary_label.setText(_summary(session, target, len(rows)))
        # Resume re-activates whatever it points at, so the affordance exists only where doing
        # that continues history instead of forking it.
        self.resume_button.setVisible(bool(is_latest))

        self.psd_chart.set_runs(rows, target=target)
        self.trend_chart.set_runs(rows, target=target)
        self._fill_table(rows, target)

    def _fill_table(self, runs: list[Any], target: tuple[float | None, float | None] | None) -> None:
        self.run_table.setRowCount(len(runs))
        for row, run in enumerate(runs):
            verdict = target_verdict(getattr(run, "d50_um", None), target)
            values = (
                format_setting(getattr(run, "grind_setting", None)),
                format_um(getattr(run, "d50_um", None)),
                format_ratio(getattr(run, "span", None)),
                verdict or EMPTY,
                "Yes" if getattr(run, "excluded", False) else "",
            )
            for column, text in enumerate(values):
                self.run_table.setItem(row, column, QTableWidgetItem(text))

    def _on_resume_clicked(self) -> None:
        if self._session_id is not None:
            self.resume_requested.emit(self._session_id)


def _summary(session: Any, target: tuple[float | None, float | None] | None, run_count: int) -> str:
    """Bean · target · calibration · shot count, skipping whatever the session doesn't have."""
    parts: list[str] = []
    bean = str(getattr(session, "bean", None) or "").strip()
    if bean:
        parts.append(bean)
    if target is not None:
        parts.append(f"target {format_target(target)}")
    pixel_scale = getattr(session, "pixel_scale", None)
    # "Not calibrated" is stated rather than omitted: a session with no pixel scale cannot
    # analyze a shot at all, which is the single most useful thing this line can say.
    parts.append(f"{float(pixel_scale):.1f} px/mm" if pixel_scale is not None else "not calibrated")
    parts.append(f"{run_count} shot" if run_count == 1 else f"{run_count} shots")
    ended_at = getattr(session, "ended_at", None)
    parts.append("ended " + format_datetime(ended_at, fmt="%Y-%m-%d") if ended_at is not None else "active")
    return " · ".join(parts)


__all__ = ["SessionDetailPane"]
