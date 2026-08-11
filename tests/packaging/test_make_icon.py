"""The icon generator's drawing must be deterministic - rebuilds must not churn the binary."""

import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("PIL")

_MODULE_PATH = Path(__file__).resolve().parents[2] / "packaging" / "make_icon.py"
_spec = importlib.util.spec_from_file_location("make_icon", _MODULE_PATH)
make_icon = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(make_icon)


def test_draw_mark_returns_requested_size_and_mode():
    image = make_icon._draw_mark(128)

    assert image.size == (128, 128)
    assert image.mode == "RGBA"


def test_draw_mark_is_deterministic():
    """Positions are literals, not random, so two calls must be byte-identical."""
    first = make_icon._draw_mark(128)
    second = make_icon._draw_mark(128)

    assert first.tobytes() == second.tobytes()


def test_iconset_covers_every_size_macos_requires():
    names = {name for name, _ in make_icon._ICONSET}

    assert names == {
        "icon_16x16.png",
        "icon_16x16@2x.png",
        "icon_32x32.png",
        "icon_32x32@2x.png",
        "icon_128x128.png",
        "icon_128x128@2x.png",
        "icon_256x256.png",
        "icon_256x256@2x.png",
        "icon_512x512.png",
        "icon_512x512@2x.png",
    }
    assert max(size for _, size in make_icon._ICONSET) == make_icon._MASTER_SIZE


def test_particles_stay_inside_the_canvas():
    for center_x, center_y, radius in make_icon._PARTICLES:
        assert 0.0 < center_x - radius and center_x + radius < 1.0
        assert 0.0 < center_y - radius and center_y + radius < 1.0
