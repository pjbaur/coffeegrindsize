"""Phase D Qt interaction tests."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PIL import Image
from PySide6.QtCore import QMimeData, QUrl

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from groundscope.qt.controller import QtAnalysisController, first_image_path_from_mime
from groundscope.qt.main_window import MainWindow
from groundscope.qt.widgets.image_viewer import ImageViewer, ViewerMode
from groundscope.qt.widgets.stepper import StepperBar


def test_qt_controller_load_image_emits_state_changed(qtbot, tmp_path):
    image_path = tmp_path / "sample.png"
    Image.new("RGB", (20, 12), (255, 255, 255)).save(image_path)
    controller = QtAnalysisController()

    with qtbot.waitSignal(controller.state_changed):
        controller.load_image(image_path)

    assert controller.state.img_source is not None
    assert controller.state.img_source.size == (20, 12)


def test_image_viewer_sets_image_and_mode(qtbot):
    viewer = ImageViewer()
    qtbot.addWidget(viewer)

    viewer.set_image(Image.new("RGB", (30, 20), (255, 255, 255)))
    viewer.set_mode(ViewerMode.ERASE)
    viewer.zoom_by(1.15)

    assert viewer.has_image
    assert viewer.mode == ViewerMode.ERASE
    assert viewer.zoom > 0.10
    assert len(viewer.scene.items()) >= 1


def test_stepper_reflects_state_progress(qtbot):
    controller = QtAnalysisController()
    stepper = StepperBar()
    qtbot.addWidget(stepper)

    stepper.update_from_state(controller.state)
    assert stepper.active_index == 0

    controller.load_image(Image.new("RGB", (10, 10), (255, 255, 255)))
    stepper.update_from_state(controller.state)
    assert stepper.active_index == 1

    controller.set_pixel_scale(100)
    stepper.update_from_state(controller.state)
    assert stepper.active_index == 2


def test_main_window_load_image_updates_viewer(qtbot, tmp_path):
    image_path = tmp_path / "sample.png"
    Image.new("RGB", (24, 18), (255, 255, 255)).save(image_path)
    window = MainWindow()
    qtbot.addWidget(window)

    with qtbot.waitSignal(window.controller.state_changed):
        window._load_image_path(str(image_path))

    assert window.image_viewer.has_image
    assert window.stepper.active_index == 1


def test_first_image_path_from_mime(tmp_path):
    image_path = tmp_path / "sample.png"
    image_path.write_bytes(b"not decoded here")
    text_path = tmp_path / "notes.txt"
    text_path.write_text("ignore")
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(text_path)), QUrl.fromLocalFile(str(image_path))])

    assert first_image_path_from_mime(mime) == str(image_path)
