"""Right-column metric cards."""

from __future__ import annotations

import math

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QSizePolicy, QVBoxLayout

from groundscope.core.metrics import (
    DistributionMetrics,
    distribution_tag,
    quality_score,
    uniformity_tag,
)
from groundscope.core.state import AnalysisState
from groundscope.qt.widgets.quality_gauge import QualityGauge


def _dash_for_nan(value: float, suffix: str = "") -> str:
    if math.isnan(value):
        return "—"
    return f"{value:.0f}{suffix}"


class MetricCard(QFrame):
    def __init__(self, title: str, value: str = "—", tag: str = "") -> None:
        super().__init__()
        self.setObjectName("Card")
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

        self.layout = QVBoxLayout(self)
        self.layout.setSpacing(6)

        self.title_label = QLabel(title)
        self.title_label.setObjectName("Subheading")
        self.title_label.setWordWrap(True)
        self.layout.addWidget(self.title_label)

        self.value_label = QLabel(value)
        self.value_label.setObjectName("Heading")
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.layout.addWidget(self.value_label)

        self.tag_label = QLabel(tag)
        self.tag_label.setObjectName("MetricTag")
        self.tag_label.setWordWrap(True)
        self.layout.addWidget(self.tag_label)

    def set_value(self, value: str, tag: str = "") -> None:
        self.value_label.setText(value)
        self.tag_label.setText(tag)

    def update_from_metrics(self, _metrics: DistributionMetrics | None) -> None:
        self.set_value("—", "—")

    def update_from_state(self, _state: AnalysisState) -> None:
        self.set_value("—", "—")


class DiameterCard(MetricCard):
    def __init__(self) -> None:
        super().__init__("Average Diameter (D50)", "—", "—")

    def update_from_metrics(self, metrics: DistributionMetrics | None) -> None:
        if metrics is None or metrics.n_particles == 0:
            self.set_value("—", "No data")
            return
        self.set_value(_dash_for_nan(metrics.d50_um, " μm"), distribution_tag(metrics.d50_um))


class UniformityCard(MetricCard):
    def __init__(self) -> None:
        super().__init__("Uniformity Span", "—", "D90 / D10")

    def update_from_metrics(self, metrics: DistributionMetrics | None) -> None:
        if metrics is None or metrics.n_particles == 0 or math.isnan(metrics.span):
            self.set_value("—", "No data")
            return
        self.set_value(f"{metrics.span:.2f}", uniformity_tag(metrics.span))


class ParticlesCard(MetricCard):
    def __init__(self) -> None:
        super().__init__("Particles Detected", "—", "")

    def update_from_metrics(self, metrics: DistributionMetrics | None) -> None:
        if metrics is None:
            self.set_value("—", "No data")
            return
        self.set_value(f"{metrics.n_particles:,}", "Detected clusters")


class QualityCard(MetricCard):
    def __init__(self) -> None:
        super().__init__("Quality Score", "—", "—")
        self.value_label.hide()
        self.tag_label.hide()
        self.gauge = QualityGauge()
        self.layout.addWidget(self.gauge, alignment=Qt.AlignmentFlag.AlignHCenter)

    def update_from_metrics(self, metrics: DistributionMetrics | None) -> None:
        if metrics is None:
            self.gauge.set_score(0, "No data")
            return
        score, tag = quality_score(metrics)
        self.gauge.set_score(score, tag)
