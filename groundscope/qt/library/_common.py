"""Formatting and asset helpers shared by the Library detail panes.

Everything here is duck-typed on run/session objects — these helpers are handed ORM rows,
``LoadedRun``s and test namespaces interchangeably, so they read attributes defensively and
answer :data:`EMPTY` rather than raising on a missing or NULL field. A detail pane showing a
dash where a number would be is right; one that raises out of a Qt slot is not.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPixmap

from groundscope.qt import theme

#: What every formatter answers for "no value" — one dash, in one place, so panes agree.
EMPTY = "—"


def format_um(value: Any) -> str:
    """Micrometres, whole numbers: ``"512 µm"``."""
    number = _float_or_none(value)
    return EMPTY if number is None else f"{number:.0f} µm"


def format_ratio(value: Any) -> str:
    """A unitless ratio such as ``span`` (D90/D10), to two decimals."""
    number = _float_or_none(value)
    return EMPTY if number is None else f"{number:.2f}"


def format_count(value: Any) -> str:
    number = _float_or_none(value)
    return EMPTY if number is None else f"{int(number)}"


def format_quality(score: Any, label: Any) -> str:
    """``"73 · Good"``, degrading to just the score, just the label, or a dash."""
    parts = [part for part in (format_count(score), str(label or "").strip()) if part and part != EMPTY]
    return " · ".join(parts) if parts else EMPTY


def format_datetime(value: Any, *, fmt: str = "%Y-%m-%d %H:%M") -> str:
    if value is None or not hasattr(value, "strftime"):
        return EMPTY
    return value.strftime(fmt)


def format_setting(value: Any) -> str:
    text = "" if value is None else str(value).strip()
    return text or "?"


def target_verdict(d50_um: Any, target: tuple[float | None, float | None] | None) -> str | None:
    """``"Hit"``/``"Miss"`` against a session target, or None when either side is missing.

    Same rule as ``ShotChip.apply_target`` (a target with no tolerance is an exact-match
    target, tolerance 0), so the rail and the library never disagree about one run.
    """
    d50 = _float_or_none(d50_um)
    if target is None or d50 is None:
        return None
    target_d50, tolerance = target
    if target_d50 is None:
        return None
    tol = 0.0 if tolerance is None else float(tolerance)
    return "Hit" if abs(d50 - float(target_d50)) <= tol else "Miss"


def load_thumbnail(path: Any, size: int) -> QPixmap:
    """Scaled thumbnail for ``path``, or a neutral placeholder if it is missing/unreadable.

    A run's ``thumbnail_path`` points at a file the app wrote, but the file can be gone (data
    dir moved, image pruned) and the row will still name it. The placeholder is what makes the
    Run pane say "no picture" instead of showing an empty hole.
    """
    pixmap = QPixmap()
    if path:
        try:
            pixmap = QPixmap(str(path))
        except Exception:  # noqa: BLE001 - an unreadable path must never take out a pane
            pixmap = QPixmap()
    if pixmap.isNull():
        placeholder = QPixmap(size, size)
        placeholder.fill(QColor(theme.BORDER))
        return placeholder
    return pixmap.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)


def session_target(session: Any) -> tuple[float | None, float | None] | None:
    """A session's ``(target_d50_um, target_tolerance_um)`` pair, or None when it has no target.

    The charts treat "no target" and "a target of None" identically, but returning None here
    keeps the *caller* honest: a pane can ask "is there a target to describe?" without
    unpacking a tuple whose first element may be meaningless.
    """
    if session is None:
        return None
    target_d50 = getattr(session, "target_d50_um", None)
    if target_d50 is None:
        return None
    return (float(target_d50), _float_or_none(getattr(session, "target_tolerance_um", None)))


def format_target(target: tuple[float | None, float | None] | None) -> str:
    if target is None or target[0] is None:
        return EMPTY
    target_d50, tolerance = target
    if tolerance is None:
        return f"{_trim(target_d50)} µm"
    return f"{_trim(target_d50)}±{_trim(tolerance)} µm"


def _trim(value: float) -> str:
    number = float(value)
    return str(int(number)) if number == int(number) else f"{number:g}"


def _float_or_none(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if number != number else number  # NaN is "no value", not a number to render


__all__ = [
    "EMPTY",
    "format_count",
    "format_datetime",
    "format_quality",
    "format_ratio",
    "format_setting",
    "format_target",
    "format_um",
    "load_thumbnail",
    "session_target",
    "target_verdict",
]
