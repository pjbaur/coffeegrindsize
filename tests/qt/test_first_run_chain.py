"""First-run guided chain: New Session on an empty DB walks through grinder and burr-set creation.

Spec: docs/superpowers/specs/2026-08-12-first-run-guided-chain-design.md — the chain runs only
when no burr set exists anywhere; any existing burr set leaves _new_session unchanged.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from typing import Any

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtWidgets import QDialog

from groundscope.data import repository
from groundscope.data.db import session_scope
from groundscope.qt.dialogs.new_burr_set import NewBurrSetValues
from groundscope.qt.dialogs.new_grinder import NewGrinderValues
from groundscope.qt.dialogs.new_session import NewSessionValues


class _FakeNewGrinderDialog:
    accept = True
    constructed = False

    def __init__(self, parent=None):  # noqa: ANN001
        type(self).constructed = True

    def exec(self):
        return QDialog.DialogCode.Accepted if type(self).accept else QDialog.DialogCode.Rejected

    def values(self):
        return NewGrinderValues(name="Kingrinder K6")


class _FakeNewBurrSetDialog:
    accept = True
    constructed = False
    grinders_seen: list[Any] = []
    selected_grinder_id_seen: Any = "unset"

    def __init__(self, grinders=None, *, selected_grinder_id=None, parent=None):  # noqa: ANN001
        type(self).constructed = True
        type(self).grinders_seen = list(grinders or [])
        type(self).selected_grinder_id_seen = selected_grinder_id

    def exec(self):
        return QDialog.DialogCode.Accepted if type(self).accept else QDialog.DialogCode.Rejected

    def values(self):
        return NewBurrSetValues(grinder_id=type(self).grinders_seen[0].id, name="Stock burrs")


class _FakeNewSessionDialog:
    constructed = False
    selected_burr_set_id_seen: Any = "unset"

    def __init__(self, grinders=None, *, selected_burr_set_id=None, parent=None):  # noqa: ANN001
        type(self).constructed = True
        type(self).grinders_seen = list(grinders or [])
        type(self).selected_burr_set_id_seen = selected_burr_set_id

    def exec(self):
        return QDialog.DialogCode.Accepted

    def values(self):
        burr_set = type(self).grinders_seen[0].burr_sets[0]
        return NewSessionValues(burr_set_id=burr_set.id)


@pytest.fixture()
def window(qtbot, session_factory, data_dir):
    from groundscope.qt.main_window import MainWindow

    widget = MainWindow(session_factory=session_factory)
    qtbot.addWidget(widget)
    widget.resize(1200, 800)
    return widget


@pytest.fixture()
def _fake_dialogs(monkeypatch):
    from groundscope.qt import main_window as module

    for fake in (_FakeNewGrinderDialog, _FakeNewBurrSetDialog, _FakeNewSessionDialog):
        fake.constructed = False
    _FakeNewGrinderDialog.accept = True
    _FakeNewBurrSetDialog.accept = True
    monkeypatch.setattr(module, "NewGrinderDialog", _FakeNewGrinderDialog)
    monkeypatch.setattr(module, "NewBurrSetDialog", _FakeNewBurrSetDialog)
    monkeypatch.setattr(module, "NewSessionDialog", _FakeNewSessionDialog)


def _counts(session_factory):
    """(grinder count, burr-set count) — list_burr_sets is per-grinder, so sum over grinders."""
    with session_scope(session_factory) as session:
        grinders = repository.list_grinders(session)
        burr_sets = sum(len(repository.list_burr_sets(session, grinder.id)) for grinder in grinders)
        return len(grinders), burr_sets


def test_empty_db_runs_the_full_chain_to_a_started_session(window, session_factory, _fake_dialogs):
    from groundscope.qt.widgets.mode_switch import SESSION

    window._new_session()

    assert _counts(session_factory) == (1, 1)
    assert _FakeNewSessionDialog.constructed
    assert window.session_controller.active_session is not None
    assert window.stack.currentIndex() == SESSION


def test_chain_preselects_the_created_grinder_and_burr_set(window, session_factory, _fake_dialogs):
    window._new_session()

    with session_scope(session_factory) as session:
        grinder = repository.list_grinders(session)[0]
        burr_set = repository.list_burr_sets(session, grinder.id)[0]
    assert _FakeNewBurrSetDialog.selected_grinder_id_seen == grinder.id
    assert _FakeNewSessionDialog.selected_burr_set_id_seen == burr_set.id


def test_cancel_at_grinder_step_creates_nothing_and_stops(window, session_factory, _fake_dialogs):
    _FakeNewGrinderDialog.accept = False

    window._new_session()

    assert _counts(session_factory) == (0, 0)
    assert not _FakeNewBurrSetDialog.constructed
    assert not _FakeNewSessionDialog.constructed


def test_cancel_at_burr_set_step_keeps_the_grinder_and_stops(window, session_factory, _fake_dialogs):
    _FakeNewBurrSetDialog.accept = False

    window._new_session()

    assert _counts(session_factory) == (1, 0)
    assert not _FakeNewSessionDialog.constructed


def test_existing_grinder_without_burr_sets_skips_the_grinder_step(window, session_factory, _fake_dialogs):
    with session_scope(session_factory) as session:
        grinder_id = repository.create_grinder(session, "Pre-existing").id

    window._new_session()

    assert not _FakeNewGrinderDialog.constructed
    assert _FakeNewBurrSetDialog.constructed
    assert _FakeNewBurrSetDialog.selected_grinder_id_seen == grinder_id
    assert _FakeNewSessionDialog.constructed
