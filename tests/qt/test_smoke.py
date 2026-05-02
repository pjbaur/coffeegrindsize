"""Smoke tests for the Qt skeleton."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from groundscope.qt.main_window import MainWindow
from groundscope.qt.theme import apply as apply_theme
from groundscope.qt.widgets.metric_card import MetricCard


def test_main_window_constructs(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    assert window.windowTitle() == "Groundscope"


def test_theme_applies(qtbot, qapp):
    apply_theme(qapp)
    # QSS may be empty if file missing in CI; we only assert no exception
    assert qapp.styleSheet() is not None


def test_metric_card_renders(qtbot):
    card = MetricCard("Average Diameter (D50)", "412 μm", "Filter")
    qtbot.addWidget(card)
    card.show()
    assert card.isVisible()
