"""Library drift chart: D50 at comparable grind settings across a burr set's sessions.

Spec: ``docs/superpowers/specs/2026-08-10-burr-wear-drift-chart-design.md``. Duck-typed on
plain objects (see ``session_psd_chart.py``'s module docstring) — never imports ``SavedRun``,
``LoadedRun``, or ``data.models.Run``. Sessions need ``id``/``started_at``; runs need
``grind_setting``/``d50_um``/``excluded``.

**Grouping rule:** runs group by ``grind_setting`` normalized with ``strip()`` +
``casefold()`` — exact match, no numeric parsing ("2.5" and "2.4" are different settings).
Each point is the median ``d50_um`` of a session's surviving runs at that setting; a group
draws only with points in ≥ 2 sessions (one point cannot show drift). X is session order
(oldest → newest by ``started_at``, ties by ``id``, 1-indexed), so every line shares one
scale and a session missing a setting is simply skipped by that line.
"""

from __future__ import annotations

import math
import statistics
from datetime import datetime
from typing import Any


def _finite(value: Any) -> bool:
    return value is not None and math.isfinite(value)


def _normalize_setting(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text.casefold() if text else None


def _session_key(session: Any) -> tuple[datetime, int]:
    started = getattr(session, "started_at", None) or datetime.min
    return (started, int(getattr(session, "id", 0) or 0))


def drift_series(sessions: Any, runs_by_session: dict[int, Any] | None) -> list[tuple[str, list[tuple[int, float]]]]:
    """Per-setting drift series: ``[(label, [(session_x, median_d50), ...]), ...]``.

    Series appear in first-seen order (sessions in x order, runs in supplied order); labels
    keep the first-seen raw setting string (stripped, case preserved). Points sort by x.
    """
    ordered = sorted(list(sessions or []), key=_session_key)
    runs_map = runs_by_session or {}
    labels: dict[str, str] = {}
    buckets: dict[str, dict[int, list[float]]] = {}
    for x, session in enumerate(ordered, start=1):
        for run in runs_map.get(int(getattr(session, "id", 0) or 0)) or []:
            if getattr(run, "excluded", False):
                continue
            d50 = getattr(run, "d50_um", None)
            if not _finite(d50):
                continue
            key = _normalize_setting(getattr(run, "grind_setting", None))
            if key is None:
                continue
            labels.setdefault(key, str(run.grind_setting).strip())
            buckets.setdefault(key, {}).setdefault(x, []).append(float(d50))
    return [
        (labels[key], [(x, statistics.median(values)) for x, values in sorted(by_x.items())])
        for key, by_x in buckets.items()
        if len(by_x) >= 2
    ]


__all__ = ["drift_series"]
