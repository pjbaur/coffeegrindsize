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

__all__ = ["IMAGE_SUFFIXES"]
