"""Headless controller — pipeline + error paths."""

from __future__ import annotations

import numpy as np
import pytest
from PIL import Image

from groundscope.core import AnalysisController, AnalysisParams, AnalysisState, ControllerError


def _two_circles_image() -> Image.Image:
    img = Image.new("RGB", (100, 100), (255, 255, 255))
    arr = np.array(img)
    for cx, cy, radius in [(25, 25, 5), (75, 75, 5)]:
        y_grid, x_grid = np.ogrid[:100, :100]
        mask = (x_grid - cx) ** 2 + (y_grid - cy) ** 2 <= radius**2
        arr[mask, 0] = 20
        arr[mask, 1] = 20
        arr[mask, 2] = 20
    return Image.fromarray(arr)


@pytest.fixture()
def controller() -> AnalysisController:
    return AnalysisController(AnalysisState())


def test_apply_threshold_without_image_raises(controller):
    with pytest.raises(ControllerError, match="not loaded"):
        controller.apply_threshold(threshold=58.8)


def test_detect_particles_without_threshold_raises(controller):
    controller.load_image(_two_circles_image())
    with pytest.raises(ControllerError, match="not thresholded"):
        controller.detect_particles()


def test_compute_statistics_without_clusters_raises(controller):
    with pytest.raises(ControllerError, match="not detected"):
        controller.compute_statistics()


def test_full_pipeline_two_circles(controller):
    controller.load_image(_two_circles_image())
    controller.state.params = AnalysisParams(
        threshold=58.8,
        max_cluster_axis=100.0,
        min_surface=3.0,
        min_roundness=0.0,
        reference_threshold=0.4,
        maxcost=0.35,
        quick=True,  # avoid cost-path complexity for tiny synthetic clusters
        pixel_scale=10.0,
    )
    controller.apply_threshold()
    assert controller.state.mask_threshold is not None
    assert controller.state.img_threshold is not None

    controller.detect_particles()
    st = controller.state
    assert st.nclusters == 2
    assert st.clusters_surface is not None and st.clusters_surface.size == 2
    assert st.img_clusters is not None
    assert st.clusters_long_axis.min() > 0


def test_load_image_resets_state(controller):
    controller.load_image(_two_circles_image())
    controller.state.params.quick = True
    controller.apply_threshold(threshold=58.8)
    assert controller.state.mask_threshold is not None
    controller.load_image(_two_circles_image())
    assert controller.state.mask_threshold is None
    assert controller.state.img_threshold is None
    assert controller.state.cluster_data is None


def test_erase_in_circle_removes_cluster(controller):
    controller.load_image(_two_circles_image())
    controller.state.params = AnalysisParams(
        threshold=58.8,
        max_cluster_axis=100.0,
        min_surface=3.0,
        min_roundness=0.0,
        reference_threshold=0.4,
        maxcost=0.35,
        quick=True,
        pixel_scale=10.0,
    )
    controller.apply_threshold()
    controller.detect_particles()
    assert controller.state.nclusters == 2

    # Erase the cluster centred on (25, 25) in image coordinates.
    erased = controller.erase_in_circle(x=25, y=25, radius=15)
    assert erased == 1
    assert controller.state.nclusters == 1


def test_compute_statistics_returns_finite(controller):
    controller.load_image(_two_circles_image())
    controller.state.params = AnalysisParams(quick=True, pixel_scale=10.0, min_surface=3.0)
    controller.apply_threshold()
    controller.detect_particles()
    stats = controller.compute_statistics()
    assert np.isfinite(stats.diameters_average)
    assert np.isfinite(stats.surfaces_average)
