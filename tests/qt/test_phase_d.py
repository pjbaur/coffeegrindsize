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


def test_phase_5_analyze_bridge_is_retired(qtbot, session_factory):
    """7b-2.4: the Analyze menu and the Library-side manual pipeline are gone (spec §1).

    Phase 5 added Analyze ▸ Threshold/Detect plus ``_load_image_path`` as a temporary bridge,
    because removing the toolbar had left no way to analyze anything while Session mode was a
    stub. Both halves of that bridge now have real successors — a new image is captured and
    analyzed by the cockpit, and a *stored* run is re-analyzed from Library's inspect drawer —
    so this pins their removal (and the removal of the workspace widgets they drove) rather
    than leaving the dead limb reachable. Spec §1's menu bar is File + Help only.
    """
    window = MainWindow(session_factory=session_factory)
    qtbot.addWidget(window)

    for gone in ("controller", "threshold_action", "detect_action", "_load_image_path", "_save_report"):
        assert not hasattr(window, gone), gone
    for gone in ("image_viewer", "histogram", "metric_cards", "diameter_card"):
        assert not hasattr(window.library_view, gone), gone
    assert [action.text() for action in window.menuBar().actions()] == ["&File", "&Help"]


def test_first_image_path_from_mime(tmp_path):
    image_path = tmp_path / "sample.png"
    image_path.write_bytes(b"not decoded here")
    text_path = tmp_path / "notes.txt"
    text_path.write_text("ignore")
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(text_path)), QUrl.fromLocalFile(str(image_path))])

    assert first_image_path_from_mime(mime) == str(image_path)
