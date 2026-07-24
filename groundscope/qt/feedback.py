"""Small user-feedback helpers shared by the mode views.

A leaf module on purpose: both ``session_view`` and ``library_view`` run the same synchronous,
user-initiated detection gestures and both must say the app is busy while they do. Neither view
should have to import the other to say it.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication


@contextmanager
def busy_cursor() -> Iterator[None]:
    """Show the wait cursor for a synchronous, user-initiated detection run."""
    QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        yield
    finally:
        QGuiApplication.restoreOverrideCursor()


__all__ = ["busy_cursor"]
