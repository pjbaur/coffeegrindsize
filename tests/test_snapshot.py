"""Golden-file snapshot test.

This is the contract for analysis correctness during the Tk → Qt migration.
The test drives the headless :class:`AnalysisController` (no GUI). The
clustering loop in the controller is a byte-identical extraction of the
legacy ``coffeegrindsize_GUI.launch_psd`` body, so the same synthetic image
must produce the same per-cluster metrics in ``golden_clusters.csv``.

If this test starts failing after a controller change, the controller has
diverged — fix it. Do **not** regenerate the golden file unless the legacy
GUI also produces the new values; that change must be logged in
``.claude/test-change-log.md``.
"""

from __future__ import annotations

import os

import numpy as np
import pandas as pd
import pytest
from numpy.testing import assert_allclose

from groundscope.core import AnalysisController, AnalysisParams, AnalysisState

FIXTURES_DIR = os.path.join(os.path.dirname(__file__), "fixtures")
GOLDEN_CSV = os.path.join(FIXTURES_DIR, "golden_clusters.csv")


def _create_synthetic_psd_image():
    """50x50 image with 3 dark circles at known positions."""
    from PIL import Image

    img = Image.new("RGB", (50, 50), (255, 255, 255))
    arr = np.array(img)
    circles = [(15, 15, 4), (35, 15, 3), (25, 35, 5)]
    for cx, cy, radius in circles:
        y_grid, x_grid = np.ogrid[:50, :50]
        mask = (x_grid - cx) ** 2 + (y_grid - cy) ** 2 <= radius**2
        arr[mask, 0] = 20
        arr[mask, 1] = 20
        arr[mask, 2] = 20
    return Image.fromarray(arr)


def _run_pipeline(controller: AnalysisController) -> dict[str, np.ndarray]:
    img = _create_synthetic_psd_image()
    controller.load_image(img)
    controller.state.params = AnalysisParams(
        threshold=58.8,
        max_cluster_axis=100.0,
        min_surface=3.0,
        min_roundness=0.0,
        reference_threshold=0.4,
        maxcost=0.35,
        quick=False,
        pixel_scale=10.0,
    )

    controller.apply_threshold()
    assert controller.state.mask_threshold is not None

    controller.detect_particles()

    st = controller.state
    return {
        "SURFACE": st.clusters_surface.copy(),
        "LONG_AXIS": st.clusters_long_axis.copy(),
        "SHORT_AXIS": st.clusters_short_axis.copy(),
        "ROUNDNESS": st.clusters_roundness.copy(),
        "VOLUME": st.clusters_volume.copy(),
    }


class TestGoldenFileSnapshot:
    @pytest.fixture()
    def controller(self) -> AnalysisController:
        return AnalysisController(AnalysisState())

    def test_generate_golden_file(self, controller):
        """Generate golden snapshot if it doesn't exist yet."""
        data = _run_pipeline(controller)

        if not os.path.exists(GOLDEN_CSV):
            os.makedirs(FIXTURES_DIR, exist_ok=True)
            df = pd.DataFrame(data)
            df.to_csv(GOLDEN_CSV, index=False)
            pytest.skip("Golden file created — re-run to validate")

        df_golden = pd.read_csv(GOLDEN_CSV)
        assert len(data["SURFACE"]) == len(df_golden), (
            f"Particle count changed: {len(data['SURFACE'])} vs golden {len(df_golden)}"
        )
        assert_allclose(
            data["SURFACE"],
            df_golden["SURFACE"].values,
            atol=1e-10,
            err_msg="SURFACE values diverged from golden file",
        )
        assert_allclose(
            data["LONG_AXIS"],
            df_golden["LONG_AXIS"].values,
            atol=1e-10,
            err_msg="LONG_AXIS values diverged from golden file",
        )
        assert_allclose(
            data["SHORT_AXIS"],
            df_golden["SHORT_AXIS"].values,
            atol=1e-10,
            err_msg="SHORT_AXIS values diverged from golden file",
        )
        assert_allclose(
            data["ROUNDNESS"],
            df_golden["ROUNDNESS"].values,
            atol=1e-10,
            err_msg="ROUNDNESS values diverged from golden file",
        )
        assert_allclose(
            data["VOLUME"],
            df_golden["VOLUME"].values,
            atol=1e-10,
            err_msg="VOLUME values diverged from golden file",
        )
