"""Region-polygon math and drag-drop mime parsing shared by the Qt controllers.

Through Phase 7b-1 this module also held ``QtAnalysisController``, a ``QObject`` wrapper driving
the manual load → threshold → detect → Save Report pipeline in Library mode. The Session Cockpit
redesign retired that pipeline (spec §1/§2: capture and analysis belong to the cockpit, re-analysis
of a stored run belongs to Library's inspect drawer via ``SessionController``), leaving these two
functions as the module's only surviving exports.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from groundscope.qt.constants import IMAGE_SUFFIXES


def polygon_arrays(
    points: Any,
) -> tuple[NDArray[np.floating[Any]], NDArray[np.floating[Any]]] | tuple[None, None]:
    """Split an ``ImageViewer`` region selection into the analysis layer's alpha/beta arrays.

    The viewer emits a flat list of ``(x, y)`` image coordinates; ``threshold_image_data`` wants
    two parallel float arrays and a closed ring. ``(None, None)`` comes back for anything that
    isn't a usable polygon — no selection at all, or fewer than three points — which is also how
    a caller says "no region, use the whole image".

    Used by ``SessionController.redetect_in_region``, which gets this list from the same
    ``ImageViewer`` region-selection widget the (now-retired) Library workspace controller used
    to share this function with.
    """
    if not points:
        return None, None
    polygon = list(points)
    if len(polygon) < 3:
        return None, None
    if polygon[0] != polygon[-1]:
        polygon.append(polygon[0])
    alpha = np.array([point[0] for point in polygon], dtype=float)
    beta = np.array([point[1] for point in polygon], dtype=float)
    return alpha, beta


def first_image_path_from_mime(mime_data: Any) -> str | None:
    """Return first dropped local image path from Qt mime data."""
    if not mime_data.hasUrls():
        return None
    for url in mime_data.urls():
        if not url.isLocalFile():
            continue
        path = Path(url.toLocalFile())
        if path.suffix.lower() in IMAGE_SUFFIXES:
            return str(path)
    return None
