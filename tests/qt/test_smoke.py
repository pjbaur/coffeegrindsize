"""Smoke tests for the Qt skeleton."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QToolBar

from groundscope.data import repository
from groundscope.data.db import session_scope
from groundscope.qt.main_window import MainWindow
from groundscope.qt.theme import apply as apply_theme
from groundscope.qt.widgets.metric_card import MetricCard
from groundscope.qt.widgets.mode_switch import LIBRARY, SESSION, ModeSwitch


def test_main_window_constructs(qtbot, session_factory):
    window = MainWindow(session_factory=session_factory)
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


def test_no_toolbar_exists(qtbot, session_factory):
    """Spec §1 removes the QToolBar; its actions move into the menu bar."""
    window = MainWindow(session_factory=session_factory)
    qtbot.addWidget(window)

    assert window.findChildren(QToolBar) == []


def test_mode_switch_toggles_stacked_index(qtbot, session_factory):
    window = MainWindow(session_factory=session_factory)
    qtbot.addWidget(window)

    assert window.stack.currentIndex() == LIBRARY  # empty DB: launch rule lands in Library

    window.mode_switch.click(SESSION)
    assert window.stack.currentIndex() == SESSION

    window.mode_switch.click(LIBRARY)
    assert window.stack.currentIndex() == LIBRARY


def test_mode_switch_set_mode_does_not_reemit_mode_changed(qtbot):
    switch = ModeSwitch()
    qtbot.addWidget(switch)

    with qtbot.assertNotEmitted(switch.mode_changed):
        switch.set_mode(LIBRARY)
    assert switch.current_index == LIBRARY


def test_mode_switch_reclicking_active_segment_does_not_reemit(qtbot):
    switch = ModeSwitch()
    qtbot.addWidget(switch)
    with qtbot.waitSignal(switch.mode_changed):
        switch.click(LIBRARY)  # real click: changes mode, emits once

    with qtbot.assertNotEmitted(switch.mode_changed):
        switch.click(LIBRARY)  # re-click of the already-active segment


def test_cmd_1_and_cmd_2_switch_modes(qtbot, session_factory):
    window = MainWindow(session_factory=session_factory)
    qtbot.addWidget(window)
    with qtbot.waitActive(window):
        window.show()
        window.activateWindow()

    qtbot.keyClick(window, Qt.Key.Key_1, Qt.KeyboardModifier.ControlModifier)
    assert window.stack.currentIndex() == SESSION
    assert window.mode_switch.current_index == SESSION

    qtbot.keyClick(window, Qt.Key.Key_2, Qt.KeyboardModifier.ControlModifier)
    assert window.stack.currentIndex() == LIBRARY
    assert window.mode_switch.current_index == LIBRARY


def test_launch_rule_starts_in_session_mode_with_active_session(qtbot, session_factory):
    with session_scope(session_factory) as session:
        grinder = repository.create_grinder(session, "Niche Zero")
        burr_set = repository.create_burr_set(session, grinder.id, "Mazzer 63mm")
        repository.create_session(session, burr_set.id)

    window = MainWindow(session_factory=session_factory)
    qtbot.addWidget(window)

    assert window.stack.currentIndex() == SESSION
    assert window.mode_switch.current_index == SESSION
    assert window.session_controller.active_session is not None


def test_launch_rule_starts_in_library_mode_with_empty_db(qtbot, session_factory):
    window = MainWindow(session_factory=session_factory)
    qtbot.addWidget(window)

    assert window.stack.currentIndex() == LIBRARY
    assert window.mode_switch.current_index == LIBRARY
    assert window.session_controller.active_session is None
