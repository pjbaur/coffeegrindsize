"""Library run detail: one stored run, read-only, plus the way into the inspect drawer (spec §3).

**Why ``SessionPsdChart`` and not ``HistogramPanel``.** The plan document named ``HistogramPanel``
here, but it cannot serve: ``HistogramPanel.update_from_state()`` wants a live ``AnalysisState``
(clusters, axes, volumes), and a persisted run carries only summary metrics and a binned
``psd_json`` snapshot — the raw geometry is never stored (spec §4). ``SessionPsdChart`` draws from
exactly that snapshot, so a one-element run list renders this run's curve with no re-analysis.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from groundscope.qt.library._common import (
    EMPTY,
    format_count,
    format_datetime,
    format_quality,
    format_ratio,
    format_setting,
    format_um,
    load_thumbnail,
)
from groundscope.qt.widgets.session_psd_chart import SessionPsdChart

_THUMBNAIL_SIZE = 220
_NO_NOTES = "No notes."
_EDITED_BADGE = "Edited"
_EDITED_TOOLTIP = (
    "This run's metrics were rewritten by a manual erase/region edit. The edit itself is not "
    "stored, so re-analyzing recomputes from the image and drops it."
)


class RunDetailPane(QWidget):
    """Read-only summary of one stored run.

    Deliberately has no write path of its own: every edit to a run belongs to the inspect
    drawer, which this pane only *asks for* via :attr:`open_inspect_requested`. That keeps one
    place (``SessionController``) deciding how a run edit is persisted and announced.
    """

    open_inspect_requested = Signal(int)  # run id

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._run_id: int | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        header = QHBoxLayout()
        self.title_label = QLabel(EMPTY)
        self.title_label.setObjectName("Heading")
        header.addWidget(self.title_label)

        self.edited_badge = QLabel(_EDITED_BADGE)
        self.edited_badge.setObjectName("MetricTag")
        self.edited_badge.setProperty("edited", True)
        self.edited_badge.setToolTip(_EDITED_TOOLTIP)
        self.edited_badge.setVisible(False)
        header.addWidget(self.edited_badge)
        header.addStretch(1)
        layout.addLayout(header)

        self.subtitle_label = QLabel(EMPTY)
        self.subtitle_label.setObjectName("Subheading")
        layout.addWidget(self.subtitle_label)

        metrics = QFrame()
        metrics.setObjectName("Card")
        metrics_layout = QGridLayout(metrics)
        metrics_layout.setContentsMargins(12, 8, 12, 8)
        self.d50_label = _add_metric(metrics_layout, 0, "D50")
        self.span_label = _add_metric(metrics_layout, 1, "Span")
        self.particles_label = _add_metric(metrics_layout, 2, "Particles")
        self.quality_label = _add_metric(metrics_layout, 3, "Quality")
        layout.addWidget(metrics)

        body = QHBoxLayout()
        body.setSpacing(12)
        self.thumbnail_label = QLabel()
        self.thumbnail_label.setFixedSize(_THUMBNAIL_SIZE, _THUMBNAIL_SIZE)
        self.thumbnail_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        body.addWidget(self.thumbnail_label)

        self.psd_chart = SessionPsdChart()
        body.addWidget(self.psd_chart, 1)
        layout.addLayout(body, 1)

        self.notes_label = QLabel(_NO_NOTES)
        self.notes_label.setWordWrap(True)
        self.notes_label.setObjectName("MetricTag")
        layout.addWidget(self.notes_label)

        actions = QHBoxLayout()
        self.inspect_button = QPushButton("Open Inspect")
        self.inspect_button.setProperty("primary", True)
        self.inspect_button.setEnabled(False)
        self.inspect_button.clicked.connect(self._on_inspect_clicked)
        actions.addWidget(self.inspect_button)
        actions.addStretch(1)
        layout.addLayout(actions)

    @property
    def run_id(self) -> int | None:
        return self._run_id

    def set_run(self, run: Any, *, target: tuple[float | None, float | None] | None = None) -> None:
        """Render ``run``; ``None`` empties the pane (a run that was just deleted, say)."""
        self._run_id = None if run is None else int(getattr(run, "id"))
        self.inspect_button.setEnabled(self._run_id is not None)

        if run is None:
            self.title_label.setText(EMPTY)
            self.subtitle_label.setText("")
            self.edited_badge.setVisible(False)
            for label in (self.d50_label, self.span_label, self.particles_label, self.quality_label):
                label.setText(EMPTY)
            self.thumbnail_label.setPixmap(load_thumbnail(None, _THUMBNAIL_SIZE))
            self.notes_label.setText(_NO_NOTES)
            self.psd_chart.set_runs([])
            return

        self.title_label.setText(format_datetime(getattr(run, "captured_at", None)))
        self.subtitle_label.setText(self._subtitle(run))
        # 7a added the ``edited`` column precisely so a manually-edited run is self-describing:
        # the edit leaves no other trace, so without this badge the pane would present rewritten
        # metrics as if detection had produced them.
        self.edited_badge.setVisible(bool(getattr(run, "edited", False)))

        self.d50_label.setText(format_um(getattr(run, "d50_um", None)))
        self.span_label.setText(format_ratio(getattr(run, "span", None)))
        self.particles_label.setText(format_count(getattr(run, "n_particles", None)))
        self.quality_label.setText(
            format_quality(getattr(run, "quality_score", None), getattr(run, "quality_label", None))
        )

        self.thumbnail_label.setPixmap(load_thumbnail(getattr(run, "thumbnail_path", None), _THUMBNAIL_SIZE))
        self.notes_label.setText(str(getattr(run, "notes", None) or "").strip() or _NO_NOTES)
        # One-element list, current_run_id pinned: this run draws solid rather than being ghosted
        # by the "newest wins" default, which is meaningless for a single curve.
        self.psd_chart.set_runs([run], target=target, current_run_id=self._run_id)

    def _subtitle(self, run: Any) -> str:
        parts = [f"Setting {format_setting(getattr(run, 'grind_setting', None))}"]
        if getattr(run, "excluded", False):
            parts.append("excluded from session")
        if getattr(run, "favorite", False):
            parts.append("favorite")
        return " · ".join(parts)

    def _on_inspect_clicked(self) -> None:
        if self._run_id is not None:
            self.open_inspect_requested.emit(self._run_id)


def _add_metric(layout: QGridLayout, column: int, caption: str) -> QLabel:
    caption_label = QLabel(caption)
    caption_label.setObjectName("MetricTag")
    layout.addWidget(caption_label, 0, column)
    value_label = QLabel(EMPTY)
    value_label.setObjectName("Subheading")
    layout.addWidget(value_label, 1, column)
    return value_label


__all__ = ["RunDetailPane"]
