"""storage.py — app-data layout helpers."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from groundscope.data import storage


@pytest.fixture()
def isolated_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv(storage.ENV_OVERRIDE, str(tmp_path))
    return tmp_path


def test_app_data_dir_uses_env_override(isolated_data_dir):
    assert storage.app_data_dir() == isolated_data_dir
    assert isolated_data_dir.is_dir()


def test_images_and_thumbnails_dirs_created(isolated_data_dir):
    images = storage.images_dir()
    thumbs = storage.thumbnails_dir()
    assert images == isolated_data_dir / "images"
    assert thumbs == isolated_data_dir / "thumbnails"
    assert images.is_dir()
    assert thumbs.is_dir()


def test_copy_image_into_storage_copies_to_uuid_filename(isolated_data_dir, tmp_path):
    src = tmp_path / "input.png"
    Image.new("RGB", (8, 8), (255, 255, 255)).save(src)

    dst = storage.copy_image_into_storage(src)
    assert dst.exists()
    assert dst.parent == storage.images_dir()
    assert dst.suffix == ".png"
    # UUID-style basename: 36 chars including dashes for uuid4 hex form.
    assert len(dst.stem) == 36


def test_copy_image_unknown_extension_falls_back_to_png(isolated_data_dir, tmp_path):
    src = tmp_path / "data.bin"
    src.write_bytes(b"not really an image, but we test the suffix policy")

    dst = storage.copy_image_into_storage(src)
    assert dst.suffix == ".png"


def test_copy_missing_image_raises(isolated_data_dir, tmp_path):
    with pytest.raises(FileNotFoundError):
        storage.copy_image_into_storage(tmp_path / "missing.png")


def test_make_thumbnail_writes_jpeg(isolated_data_dir, tmp_path):
    src = tmp_path / "big.png"
    Image.new("RGB", (512, 512), (10, 200, 30)).save(src)

    thumb = storage.make_thumbnail(src, size=64)
    assert thumb.exists()
    assert thumb.suffix == ".jpg"
    assert thumb.parent == storage.thumbnails_dir()
    with Image.open(thumb) as img:
        assert max(img.size) <= 64


def test_make_thumbnail_missing_raises(isolated_data_dir, tmp_path):
    with pytest.raises(FileNotFoundError):
        storage.make_thumbnail(tmp_path / "nope.png")


def test_delete_run_assets_removes_both_files(isolated_data_dir, tmp_path):
    src = tmp_path / "input.png"
    Image.new("RGB", (8, 8), (255, 255, 255)).save(src)
    image = storage.copy_image_into_storage(src)
    thumb = storage.make_thumbnail(image)
    assert image.exists()
    assert thumb.exists()

    storage.delete_run_assets(str(image), str(thumb))

    assert not image.exists()
    assert not thumb.exists()


def test_delete_run_assets_tolerates_a_missing_thumbnail(isolated_data_dir, tmp_path):
    src = tmp_path / "input.png"
    Image.new("RGB", (8, 8), (255, 255, 255)).save(src)
    image = storage.copy_image_into_storage(src)

    storage.delete_run_assets(str(image), None)

    assert not image.exists()


def test_delete_run_assets_already_gone_is_a_noop(isolated_data_dir):
    missing_image = storage.images_dir() / "missing.png"
    missing_thumb = storage.thumbnails_dir() / "missing.jpg"

    storage.delete_run_assets(str(missing_image), str(missing_thumb))  # must not raise


def test_delete_run_assets_accepts_none_for_both(isolated_data_dir):
    storage.delete_run_assets(None, None)  # must not raise


def test_delete_run_assets_refuses_a_path_outside_the_managed_dirs(isolated_data_dir, tmp_path):
    outside_image = tmp_path / "not_managed.png"
    outside_image.write_bytes(b"fake")
    outside_thumb = tmp_path / "not_managed.jpg"
    outside_thumb.write_bytes(b"fake")

    storage.delete_run_assets(str(outside_image), str(outside_thumb))

    assert outside_image.exists()
    assert outside_thumb.exists()


def test_delete_run_assets_refuses_a_thumbnail_path_inside_images_dir(isolated_data_dir, tmp_path):
    """Each path is checked against *its own* managed dir — a thumbnail path cannot smuggle
    itself in by pointing at the images dir instead."""
    src = tmp_path / "input.png"
    Image.new("RGB", (8, 8), (255, 255, 255)).save(src)
    image = storage.copy_image_into_storage(src)

    storage.delete_run_assets(None, str(image))

    assert image.exists()
