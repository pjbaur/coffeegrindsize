"""Filesystem layout for the Groundscope app data directory.

Images live on the filesystem rather than as DB BLOBs. The DB stores paths.

Layout::

    {app_data}/
    ├── groundscope.db          # SQLite (managed by db.py)
    ├── images/
    │   └── {uuid4}.{ext}       # canonical copy of imported images
    └── thumbnails/
        └── {uuid4}.jpg         # 128px thumbnails for sidebar tree

The base directory resolves to platformdirs' user-data path
(``~/Library/Application Support/Groundscope`` on macOS) unless the
``GROUNDSCOPE_DATA_DIR`` environment variable overrides it (used by tests).
"""

from __future__ import annotations

import logging
import os
import shutil
import uuid
from pathlib import Path

import platformdirs
from PIL import Image

log = logging.getLogger(__name__)

ENV_OVERRIDE = "GROUNDSCOPE_DATA_DIR"


def app_data_dir() -> Path:
    """Return (and lazily create) the app-data root."""
    override = os.environ.get(ENV_OVERRIDE)
    if override:
        path = Path(override).expanduser().resolve()
    else:
        path = Path(platformdirs.user_data_path("Groundscope", "Groundscope"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def images_dir() -> Path:
    path = app_data_dir() / "images"
    path.mkdir(parents=True, exist_ok=True)
    return path


def thumbnails_dir() -> Path:
    path = app_data_dir() / "thumbnails"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _safe_extension(src: Path) -> str:
    ext = src.suffix.lower()
    return ext if ext in {".png", ".jpg", ".jpeg", ".tiff", ".tif", ".bmp", ".webp"} else ".png"


def copy_image_into_storage(src: str | os.PathLike[str]) -> Path:
    """Copy ``src`` into ``images_dir()`` under a fresh UUID4 filename.

    Returns the destination ``Path``. Raises ``FileNotFoundError`` if ``src``
    does not exist.
    """
    src_path = Path(src).expanduser().resolve()
    if not src_path.is_file():
        raise FileNotFoundError(f"image not found: {src}")

    dst = images_dir() / f"{uuid.uuid4()}{_safe_extension(src_path)}"
    shutil.copy2(src_path, dst)
    return dst


def make_thumbnail(image_path: str | os.PathLike[str], size: int = 128) -> Path:
    """Generate a square-fit thumbnail in ``thumbnails_dir()``.

    The thumbnail keeps the aspect ratio (PIL's ``thumbnail()`` semantics),
    is converted to RGB, and is saved as JPEG. The basename of the source is
    reused so the thumbnail can be located later.
    """
    src = Path(image_path).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f"image not found: {image_path}")

    dst = thumbnails_dir() / f"{src.stem}.jpg"
    with Image.open(src) as img:
        img = img.convert("RGB")
        img.thumbnail((size, size))
        img.save(dst, format="JPEG", quality=85)
    return dst


def delete_run_assets(
    image_path: str | os.PathLike[str] | None,
    thumbnail_path: str | os.PathLike[str] | None,
) -> None:
    """Remove a run's stored image and thumbnail, if present.

    Each path is only unlinked when it resolves inside *its own* managed directory
    (``image_path`` inside ``images_dir()``, ``thumbnail_path`` inside ``thumbnails_dir()``) —
    a run's paths should always live there since ``copy_image_into_storage``/``make_thumbnail``
    put them there, but this guards against ever deleting something outside storage. ``None``,
    an already-missing file, a path outside its managed dir, or a failed unlink are all quietly
    skipped (with a warning logged for the latter two); this function never raises, since a
    failed file removal must never abort the DB delete that already happened.
    """
    _delete_if_managed(image_path, images_dir())
    _delete_if_managed(thumbnail_path, thumbnails_dir())


def _delete_if_managed(path: str | os.PathLike[str] | None, managed_dir: Path) -> None:
    if not path:
        return
    resolved = Path(path).expanduser().resolve()
    try:
        resolved.relative_to(managed_dir.resolve())
    except ValueError:
        log.warning("Refusing to delete asset outside managed storage: %s", resolved)
        return
    try:
        resolved.unlink(missing_ok=True)
    except OSError:
        log.warning("Could not delete asset %s", resolved, exc_info=True)
