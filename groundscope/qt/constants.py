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

# Why the inspect drawer's region/erase tools are disabled for a run. Raw cluster geometry is
# never persisted (spec §4 stores summary metrics plus a binned ``psd_json``), so those tools
# can only act on an ``AnalysisState`` the caller still holds in memory. Both drawer hosts —
# the cockpit (``session_view.py``) and Library's run detail (``library_view.py``) — show this
# same sentence, so it lives here rather than being typed out twice.
NO_OVERLAY_HINT = "Detection detail isn't stored with a run — Re-analyze to recompute it."

__all__ = ["IMAGE_SUFFIXES", "NO_OVERLAY_HINT", "QUEUED_SHOT_DISCARDED_MARKER"]
