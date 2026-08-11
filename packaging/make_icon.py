"""Generate ``packaging/Groundscope.icns`` from a flat, code-drawn mark.

Run from the repository root::

    uv run --extra dev python packaging/make_icon.py

The mark is placeholder-quality on purpose: a rounded square in the brand accent
with a scatter of ground particles across it. Because it is drawn from literals
rather than randomness, re-running produces byte-identical output. Swapping in
real artwork later means editing ``_draw_mark`` - not reverse-engineering a
binary.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

# Mirrors groundscope.qt.theme; duplicated so the generator has no Qt import.
ACCENT = "#5C3A1E"
BG_APP = "#FAFAF7"

#: Supersampling factor. Draw large, downsample once, get clean curves.
_SUPERSAMPLE = 4

#: (center_x, center_y, radius), as fractions of the canvas. Loosely a grind
#: distribution: a few boulders, many fines.
_PARTICLES: tuple[tuple[float, float, float], ...] = (
    (0.32, 0.30, 0.105),
    (0.63, 0.26, 0.072),
    (0.75, 0.47, 0.045),
    (0.50, 0.45, 0.058),
    (0.28, 0.55, 0.050),
    (0.44, 0.66, 0.078),
    (0.66, 0.68, 0.036),
    (0.22, 0.74, 0.030),
    (0.78, 0.74, 0.026),
    (0.55, 0.79, 0.022),
    (0.36, 0.42, 0.024),
    (0.70, 0.36, 0.020),
    (0.42, 0.20, 0.018),
    (0.60, 0.56, 0.016),
)

#: macOS iconset contents: (filename, pixel size).
_ICONSET: tuple[tuple[str, int], ...] = (
    ("icon_16x16.png", 16),
    ("icon_16x16@2x.png", 32),
    ("icon_32x32.png", 32),
    ("icon_32x32@2x.png", 64),
    ("icon_128x128.png", 128),
    ("icon_128x128@2x.png", 256),
    ("icon_256x256.png", 256),
    ("icon_256x256@2x.png", 512),
    ("icon_512x512.png", 512),
    ("icon_512x512@2x.png", 1024),
)

_MASTER_SIZE = 1024


def _draw_mark(size: int) -> Image.Image:
    """Draw the mark at ``size`` px square, supersampled then downsampled."""
    canvas = size * _SUPERSAMPLE
    image = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    # macOS rounded-square silhouette; 22% corner radius reads as native.
    draw.rounded_rectangle(
        (0, 0, canvas - 1, canvas - 1),
        radius=int(canvas * 0.22),
        fill=ACCENT,
    )

    for fraction_x, fraction_y, fraction_r in _PARTICLES:
        center_x = fraction_x * canvas
        center_y = fraction_y * canvas
        radius = fraction_r * canvas
        draw.ellipse(
            (center_x - radius, center_y - radius, center_x + radius, center_y + radius),
            fill=BG_APP,
        )

    return image.resize((size, size), Image.LANCZOS)


def build_icns(destination: Path) -> Path:
    """Render every iconset size and pack them into ``destination``."""
    if shutil.which("iconutil") is None:
        raise RuntimeError("iconutil not found; this script only runs on macOS")

    master = _draw_mark(_MASTER_SIZE)

    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / "Groundscope.iconset"
        iconset.mkdir()

        for name, size in _ICONSET:
            resized = master if size == _MASTER_SIZE else master.resize((size, size), Image.LANCZOS)
            resized.save(iconset / name, format="PNG")

        destination.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["iconutil", "--convert", "icns", str(iconset), "--output", str(destination)],
            check=True,
        )

    return destination


def main() -> int:
    output = build_icns(Path(__file__).resolve().parent / "Groundscope.icns")
    print(f"wrote {output} ({output.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
