"""ComparePane tests — DB-free, namespace-driven, like the other library pane tests."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from groundscope.qt.library import CompareEntry, ComparePane

_PSD = {"edges_um": [100.0, 200.0, 400.0], "mass_frac": [0.4, 0.6]}


def _run(**kwargs):
    defaults = dict(
        id=1, grind_setting="6.0", d50_um=400.0, excluded=False, captured_at=None, psd_json=dict(_PSD)
    )
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def _entry(**kwargs):
    defaults = dict(
        session_id=1,
        label="2026-07-20 · Ethiopia",
        color="#2A78D6",
        runs=[_run()],
        grinder_name="Niche Zero",
        burr_set_name="Mazzer 63mm",
        median_d50_um=410.0,
        target_text="400±50 µm",
    )
    defaults.update(kwargs)
    return CompareEntry(**defaults)


def test_pane_renders_heading_table_and_charts(qtbot):
    pane = ComparePane()
    qtbot.addWidget(pane)
    entries = [
        _entry(),
        _entry(session_id=2, label="2026-07-10 · Kenya", color="#EB6834", runs=[_run(id=2, d50_um=520.0)]),
    ]
    pane.set_sessions(entries)

    assert pane.heading.text() == "Comparing 2 sessions"
    assert pane.table.rowCount() == 2
    assert pane.table.item(0, 0).background().color().name().upper() == "#2A78D6"
    assert pane.table.item(0, 1).text() == "2026-07-20 · Ethiopia"
    assert pane.table.item(0, 2).text() == "Niche Zero › Mazzer 63mm"
    assert pane.table.item(0, 3).text() == "1"
    assert pane.table.item(0, 4).text() == "410 µm"
    assert pane.table.item(0, 5).text() == "400±50 µm"
    assert sum(len(ax.lines) for ax in pane.psd_chart._figure.axes) == 2
    assert sum(len(ax.lines) for ax in pane.trend_chart._figure.axes) == 2


def test_pane_dashes_a_missing_median(qtbot):
    pane = ComparePane()
    qtbot.addWidget(pane)
    pane.set_sessions([_entry(median_d50_um=None), _entry(session_id=2, color="#EB6834")])
    assert pane.table.item(0, 4).text() == "—"


def test_pane_clears_on_empty(qtbot):
    pane = ComparePane()
    qtbot.addWidget(pane)
    pane.set_sessions([_entry(), _entry(session_id=2, color="#EB6834")])
    pane.set_sessions([])
    assert pane.heading.text() == "—"
    assert pane.table.rowCount() == 0
    assert sum(len(ax.lines) for ax in pane.psd_chart._figure.axes) == 0
