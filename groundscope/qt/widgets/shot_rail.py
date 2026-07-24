"""Session Cockpit shot rail: one chip per shot, newest on the left (spec §2.3).

``ShotChip`` visual states are dynamic properties (never Qt pseudo-states — see ``mode_switch.py``'s
``segment``/``active`` convention) so QSS can style them without a class per state:

- ``state="queued"`` — waiting behind another shot.
- ``state="analyzing"`` — in flight; a cheap text-pulse (no ``QMovie`` asset) shows progress.
- ``state="ok"`` — finished; a run-keyed chip with thumbnail/setting/D50 and, if a target is set,
  a hit/miss badge.
- ``state="error"`` — failed; the failure message is the chip's tooltip.
- ``state="discarded"`` — a queued shot dropped on session switch/end. These arrive through the
  same path as ``error`` (``SessionController`` reports them as ordinary failures whose reason
  contains ``constants.QUEUED_SHOT_DISCARDED_MARKER``) but nothing went wrong, so they render
  muted rather than alarming and are not retryable.
- ``excluded`` (bool, independent of the above) — greyed out but still visible in the rail.
"""

from __future__ import annotations

import logging
from datetime import datetime
from functools import partial
from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from groundscope.qt import theme
from groundscope.qt.constants import QUEUED_SHOT_DISCARDED_MARKER

log = logging.getLogger(__name__)

_CHIP_SIZE = (84, 92)
_THUMB_SIZE = 48
_PULSE_INTERVAL_MS = 400


class ShotChip(QFrame):
    """One shot's rail entry. ``key`` is the dict key ``ShotRail`` currently files it under
    (a source path before a run exists, a run id afterwards) — read by ``ShotRail`` at click
    time rather than captured in a closure, so re-keying (``mark_finished``) needs no rewiring."""

    clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ShotChip")
        self.setProperty("shotChip", True)
        self.setProperty("excluded", False)
        self.setFixedSize(*_CHIP_SIZE)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

        self.key: Any = None
        self._d50_um: float | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(2)

        self._thumb = QLabel()
        self._thumb.setFixedSize(_THUMB_SIZE, _THUMB_SIZE)
        self._thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._thumb, alignment=Qt.AlignmentFlag.AlignHCenter)

        info_row = QHBoxLayout()
        info_row.setSpacing(4)
        self._setting_label = QLabel("?")
        self._setting_label.setObjectName("MetricTag")
        info_row.addWidget(self._setting_label)
        self._d50_label = QLabel("—")
        self._d50_label.setObjectName("MetricTag")
        self._d50_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        info_row.addWidget(self._d50_label, 1)
        layout.addLayout(info_row)

        self._status_label = QLabel()
        self._status_label.setObjectName("MetricTag")
        self._status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._status_label)

        self._pulse_timer = QTimer(self)
        self._pulse_timer.setInterval(_PULSE_INTERVAL_MS)
        self._pulse_timer.timeout.connect(self._tick_pulse)
        self._pulse_phase = 0

        self.set_state("queued")

    def mousePressEvent(self, event) -> None:  # noqa: ANN001
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    # -- state -----------------------------------------------------------------------------

    def set_state(self, state: str) -> None:
        self.setProperty("state", state)
        self._pulse_timer.stop()
        if state == "queued":
            self._status_label.setText("Queued")
        elif state == "analyzing":
            self._pulse_phase = 0
            self._tick_pulse()
            self._pulse_timer.start()
        elif state == "error":
            self._status_label.setText("Error")
        elif state == "discarded":
            self._status_label.setText("Discarded")
        elif state == "ok":
            self._status_label.setText("")
        self._restyle(self)

    def set_error(self, state: str, tooltip: str) -> None:
        self.set_state(state)
        self.setToolTip(tooltip)

    def _tick_pulse(self) -> None:
        self._pulse_phase = (self._pulse_phase + 1) % 4
        self._status_label.setText("Analyzing" + "." * self._pulse_phase)

    def stop_pulse(self) -> None:
        """Stop the analyzing-state pulse timer without touching ``state`` or its text.

        Used by ``ShotRail`` to defuse a stray chip's runaway timer when the "at most one chip
        analyzing at a time" invariant is violated, without erasing the "still analyzing" visual
        that's the honest symptom of that violation — see ``ShotRail._stop_stray_analyzing_chips``.
        """
        self._pulse_timer.stop()

    # -- content -----------------------------------------------------------------------------

    def set_thumbnail(self, path: str | None) -> None:
        self._thumb.setPixmap(_load_thumbnail(path, _THUMB_SIZE))

    def set_grind_setting(self, grind_setting: Any) -> None:
        text = str(grind_setting) if grind_setting not in (None, "") else "?"
        self._setting_label.setText(text)

    def set_d50(self, d50_um: float | None) -> None:
        self._d50_um = d50_um
        self._d50_label.setText(f"{d50_um:.0f}µm" if d50_um is not None else "—")

    def set_excluded(self, excluded: bool) -> None:
        self.setProperty("excluded", bool(excluded))
        self._restyle(self)
        if excluded:
            effect = QGraphicsOpacityEffect(self)
            effect.setOpacity(0.45)
            self.setGraphicsEffect(effect)
        else:
            self.setGraphicsEffect(None)

    def apply_target(self, target: tuple[float | None, float | None] | None) -> None:
        """Recompute the hit/miss badge from the stored D50. No-op unless ``state == "ok"``."""
        if self.property("state") != "ok" or target is None or target[0] is None or self._d50_um is None:
            self._status_label.setText("")
            self._status_label.setProperty("hit", None)
            return
        target_d50, tolerance = target
        tol = tolerance if tolerance is not None else 0.0
        hit = abs(self._d50_um - target_d50) <= tol
        self._status_label.setText("Hit" if hit else "Miss")
        self._status_label.setProperty("hit", hit)
        self._restyle(self._status_label)

    @staticmethod
    def _restyle(widget: QWidget) -> None:
        style = widget.style()
        style.unpolish(widget)
        style.polish(widget)
        widget.update()


class ShotRail(QFrame):
    """Fixed-height, horizontally-scrolling strip of ``ShotChip``s, newest on the left."""

    FIXED_HEIGHT = 96

    chip_clicked = Signal(int)  # run id (ok chips only)
    retry_requested = Signal(str)  # source path (error chips only)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self.setFixedHeight(self.FIXED_HEIGHT)

        self._chips: dict[Any, ShotChip] = {}
        self._analyzing_key: str | None = None
        self._target: tuple[float | None, float | None] | None = None

        outer = QHBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(self._scroll)

        self._track = QWidget()
        self._track_layout = QHBoxLayout(self._track)
        self._track_layout.setContentsMargins(4, 4, 4, 4)
        self._track_layout.setSpacing(6)
        self._track_layout.addStretch(1)  # keeps chips left-packed as newest-first insertions land at 0
        self._scroll.setWidget(self._track)

    # -- controller-facing API ----------------------------------------------------------------

    def add_queued(self, path: str) -> None:
        chip = self._new_chip(path)
        chip.set_thumbnail(path)
        self._track_layout.insertWidget(0, chip)  # newest on the left

    def mark_started(self, path: str) -> None:
        chip = self._chips.get(path)
        if chip is None:
            return
        chip.set_state("analyzing")
        self._analyzing_key = path

    def mark_finished(self, run: Any, *, path: str | None = None) -> None:
        """Re-key the in-flight chip to ``run.id``.

        ``path`` lets the caller correlate explicitly instead of trusting our own
        ``_analyzing_key`` bookkeeping; omitted (the common case, matching
        ``SessionController``'s strict-serial queue), it falls back to ``_analyzing_key``. Explicit
        correlation matters because this rail has no way to independently verify that
        ``_analyzing_key`` still points at the shot that's actually finishing — a duplicate/late
        signal, or any future relaxation of "at most one shot in flight", would otherwise re-key
        the wrong chip silently.
        """
        source_key = path if path is not None else self._analyzing_key
        chip = self._chips.pop(source_key, None) if source_key is not None else None
        if chip is None:
            # The "exactly one path-keyed chip is in flight" invariant this rail relies on was
            # violated (duplicate/late mark_finished, or two shots overlapping) — surface it
            # loudly rather than quietly manufacturing a lookalike chip: log so it's diagnosable,
            # and defuse any chip still ticking as "analyzing" so it isn't a runaway QTimer/an
            # orphaned chip that pulses forever with nothing to end it.
            log.warning(
                "ShotRail.mark_finished: no in-flight chip for key %r (run id=%s); "
                "building a new chip instead of re-keying",
                source_key,
                getattr(run, "id", None),
            )
            self._stop_stray_analyzing_chips()
            chip = self._new_chip(None)
            self._track_layout.insertWidget(0, chip)

        run_id = getattr(run, "id")
        chip.key = run_id
        chip.set_thumbnail(getattr(run, "thumbnail_path", None))
        chip.set_grind_setting(getattr(run, "grind_setting", None))
        chip.set_d50(getattr(run, "d50_um", None))
        chip.set_state("ok")
        chip.set_excluded(bool(getattr(run, "excluded", False)))
        chip.apply_target(self._target)
        self._chips[run_id] = chip
        if self._analyzing_key == source_key:
            self._analyzing_key = None

    def mark_failed(self, path: str, reason: str) -> None:
        chip = self._chips.get(path)
        if chip is None:
            return
        state = "discarded" if QUEUED_SHOT_DISCARDED_MARKER in reason else "error"
        chip.set_error(state, reason)
        if self._analyzing_key == path:
            self._analyzing_key = None

    def set_runs(self, runs: Any, *, target: tuple[float | None, float | None] | None = None) -> None:
        """Rebuild the rail from persisted runs (session resume). Newest first."""
        self._target = target
        self._clear()
        ordered = sorted(runs or [], key=lambda run: (_captured_key(run), getattr(run, "id", 0) or 0), reverse=True)
        for run in ordered:
            chip = self._new_chip(getattr(run, "id"))
            chip.set_thumbnail(getattr(run, "thumbnail_path", None))
            chip.set_grind_setting(getattr(run, "grind_setting", None))
            chip.set_d50(getattr(run, "d50_um", None))
            chip.set_state("ok")
            chip.set_excluded(bool(getattr(run, "excluded", False)))
            chip.apply_target(target)
            self._track_layout.insertWidget(self._track_layout.count() - 1, chip)  # append before the trailing stretch

    def update_run(self, run: Any) -> None:
        """Repaint one already-run-keyed chip in place from ``run``. No-op if it isn't here.

        The targeted counterpart to :meth:`set_runs`. A caller that changed exactly one run (an
        edited grind setting, metrics recomputed after an erase) can repaint just that chip;
        going through ``set_runs`` instead would clear the whole rail, taking with it the
        path-keyed chips of shots still queued or in flight — which have no run row to be
        rebuilt from, so they would simply vanish until their own signals re-created them.
        """
        chip = self._chips.get(getattr(run, "id", None))
        if chip is None:
            return
        chip.set_thumbnail(getattr(run, "thumbnail_path", None))
        chip.set_grind_setting(getattr(run, "grind_setting", None))
        chip.set_d50(getattr(run, "d50_um", None))
        chip.set_excluded(bool(getattr(run, "excluded", False)))
        chip.apply_target(self._target)  # D50 may have moved across the hit/miss boundary

    def set_excluded(self, run_id: int, excluded: bool) -> None:
        chip = self._chips.get(run_id)
        if chip is not None:
            chip.set_excluded(excluded)

    def set_target(self, target: tuple[float | None, float | None] | None) -> None:
        self._target = target
        for chip in self._chips.values():
            chip.apply_target(target)

    # -- internals -----------------------------------------------------------------------------

    def _new_chip(self, key: Any) -> ShotChip:
        chip = ShotChip()
        chip.key = key
        if key is not None:
            self._chips[key] = chip
        chip.clicked.connect(partial(self._on_chip_clicked, chip))
        return chip

    def _on_chip_clicked(self, chip: ShotChip) -> None:
        state = chip.property("state")
        if state == "ok":
            self.chip_clicked.emit(chip.key)
        elif state == "error":
            self.retry_requested.emit(chip.key)

    def _clear(self) -> None:
        for chip in self._chips.values():
            self._track_layout.removeWidget(chip)
            chip.setParent(None)
            chip.deleteLater()
        self._chips.clear()
        self._analyzing_key = None

    def _stop_stray_analyzing_chips(self) -> None:
        """Defuse any chip still pulsing as ``"analyzing"`` — see ``mark_finished``'s fallback."""
        for chip in self._chips.values():
            if chip.property("state") == "analyzing":
                chip.stop_pulse()


def _captured_key(run: Any) -> datetime:
    return getattr(run, "captured_at", None) or datetime.min


def _load_thumbnail(path: str | None, size: int) -> QPixmap:
    pixmap = QPixmap()
    if path:
        try:
            pixmap = QPixmap(str(path))
        except Exception:  # noqa: BLE001 - a bad/unreadable path must never crash a chip
            pixmap = QPixmap()
    if pixmap.isNull():
        return _placeholder_pixmap(size)
    return pixmap.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)


def _placeholder_pixmap(size: int) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(QColor(theme.BORDER))
    return pixmap


__all__ = ["ShotChip", "ShotRail"]
