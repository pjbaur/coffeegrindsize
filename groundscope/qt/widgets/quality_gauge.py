"""Quality-score gauge widget."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget


class QualityGauge(QWidget):
    """Compact circular gauge for a 0-100 quality score."""

    def __init__(self, score: int = 0, tag: str = "No data", parent=None) -> None:  # noqa: ANN001
        super().__init__(parent)
        self._score = 0
        self._tag = tag
        self.setMinimumSize(112, 112)
        self.set_score(score, tag)

    @property
    def score(self) -> int:
        return self._score

    @property
    def tag(self) -> str:
        return self._tag

    def set_score(self, score: int, tag: str) -> None:
        self._score = max(0, min(100, int(score)))
        self._tag = tag
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: ANN001
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        side = min(self.width(), self.height()) - 18
        rect = QRectF((self.width() - side) / 2, 8, side, side)
        start_angle = 90 * 16
        span_angle = int(-360 * 16 * (self._score / 100.0))

        track_pen = QPen(QColor("#E5E0D8"), 9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(track_pen)
        painter.drawArc(rect, 0, 360 * 16)

        arc_pen = QPen(QColor("#5C3A1E"), 9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(arc_pen)
        painter.drawArc(rect, start_angle, span_angle)

        painter.setPen(QColor("#1F1A15"))
        score_font = QFont(self.font())
        score_font.setPointSize(20)
        score_font.setBold(True)
        painter.setFont(score_font)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, str(self._score))

        painter.setPen(QColor("#6F665D"))
        tag_font = QFont(self.font())
        tag_font.setPointSize(9)
        painter.setFont(tag_font)
        tag_rect = QRectF(0, rect.bottom() - 26, self.width(), 28)
        painter.drawText(tag_rect, Qt.AlignmentFlag.AlignCenter, self._tag)
