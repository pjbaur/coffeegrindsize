"""The stylesheet ships as package data so it survives PyInstaller freezing."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from groundscope.qt import theme


def test_load_qss_returns_stylesheet_text():
    qss = theme.load_qss()

    assert qss.strip(), "stylesheet loaded as package data should not be empty"
    assert "QWidget" in qss


def test_load_qss_warns_and_degrades_when_missing(monkeypatch, caplog):
    """A packaging slip must not crash the app - it loses styling and says so."""

    def _boom(_package):
        raise ModuleNotFoundError("no such package")

    monkeypatch.setattr(theme.resources, "files", _boom)

    with caplog.at_level("WARNING"):
        assert theme.load_qss() == ""

    assert "Groundscope QSS not found" in caplog.text
