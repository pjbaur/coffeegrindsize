
import pytest

from groundscope.analysis.statistics import compute_particle_statistics
from groundscope.core import AnalysisController, ControllerError


class TestUpdateStatistics:
    def test_basic_statistics(self, sample_cluster_data):
        d = sample_cluster_data
        stats = compute_particle_statistics(
            d["long_axes"],
            d["short_axes"],
            d["surfaces"],
            d["volumes"],
            d["pixel_scale"],
        )

        assert stats.diameters_average > 0
        assert stats.diameters_stddev > 0
        assert stats.surfaces_average > 0
        assert stats.surfaces_stddev > 0
        assert stats.effs_average > 0
        assert stats.quality > 0

    def test_no_clusters_raises(self):
        controller = AnalysisController()

        with pytest.raises(ControllerError, match="Particles not detected"):
            controller.compute_statistics()

    def test_invalid_pixel_scale_raises(self, sample_cluster_data):
        d = sample_cluster_data
        controller = AnalysisController()
        controller.state.nclusters = 10
        controller.state.clusters_surface = d["surfaces"]
        controller.state.clusters_long_axis = d["long_axes"]
        controller.state.clusters_short_axis = d["short_axes"]
        controller.state.clusters_volume = d["volumes"]

        with pytest.raises(ValueError):
            controller.compute_statistics(pixel_scale="not_a_number")
