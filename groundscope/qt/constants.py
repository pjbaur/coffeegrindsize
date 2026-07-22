"""Shared constants for the Qt layer that don't belong to any one widget or controller.

Kept free of ``QtWidgets``/``QtCore`` imports so headless modules (e.g.
``session_controller.py``, which is imported and tested without a widget tree) can
depend on it without pulling in GUI machinery.
"""

from __future__ import annotations

# Recognized image file suffixes, lowercase, dot-prefixed. Shared by drag-drop mime
# parsing (``controller.py``), the collections sidebar's drag-drop (``widgets/sidebar.py``),
# and watch-folder auto-import (``session_controller.py``) — one definition, not three.
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}

# Substring ``SessionController`` (owner: 6c) puts in a ``shot_failed`` reason when a queued shot
# is dropped on session switch/end rather than having actually failed to analyze (see
# ``SessionController._discard_queued`` for the producer side). ``ShotRail.mark_failed`` (the
# consumer, ``widgets/shot_rail.py``) checks for this substring to render the chip as muted
# ``discarded`` rather than alarming ``error``. One shared constant so the producer and consumer
# can't drift out of sync with each other's string literal.
QUEUED_SHOT_DISCARDED_MARKER = "queued shot discarded"

__all__ = ["IMAGE_SUFFIXES", "QUEUED_SHOT_DISCARDED_MARKER"]
