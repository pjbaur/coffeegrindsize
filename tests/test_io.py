import pandas as pd
from numpy.testing import assert_allclose

from groundscope.io.csv_io import build_clusters_dataframe, build_stats_dataframe, load_clusters_dataframe


class TestSaveLoadRoundTrip:
    def test_build_and_read_clusters_csv(self, sample_cluster_data, tmp_path):
        d = sample_cluster_data
        csv_path = tmp_path / "test_session_data.csv"

        build_clusters_dataframe(
            d["surfaces"],
            d["roundness"],
            d["short_axes"],
            d["long_axes"],
            d["volumes"],
            d["pixel_scale"],
        ).to_csv(csv_path)

        df = pd.read_csv(csv_path)
        assert_allclose(df["SURFACE"].values, d["surfaces"], atol=1e-10)
        assert_allclose(df["LONG_AXIS"].values, d["long_axes"], atol=1e-10)
        assert_allclose(df["SHORT_AXIS"].values, d["short_axes"], atol=1e-10)
        assert_allclose(df["VOLUME"].values, d["volumes"], atol=1e-10)
        assert df["PIXEL_SCALE"].iloc[0] == d["pixel_scale"]

    def test_load_clusters_csv(self, sample_csv_content, tmp_path):
        csv_file = tmp_path / "test_data.csv"
        csv_file.write_text(sample_csv_content)

        df = load_clusters_dataframe(csv_file)

        assert len(df) == 2
        assert df["SURFACE"].iloc[0] == 10.5
        assert df["PIXEL_SCALE"].iloc[0] == 10.0

    def test_build_stats_dataframe(self):
        df = build_stats_dataframe(1.2, 0.3, 4.5, 0.6, 7.8, 9.0)

        assert df.to_dict(orient="records") == [
            {
                "AVG_DIAM": 1.2,
                "STD_DIAM": 0.3,
                "AVG_SURF": 4.5,
                "STD_SURF": 0.6,
                "EFF": 7.8,
                "QUAL": 9.0,
            }
        ]


class TestLoadComparisonData:
    def test_load_comparison_data(self, sample_csv_content, tmp_path):
        csv_file = tmp_path / "comparison_data.csv"
        csv_file.write_text(sample_csv_content)

        df = load_clusters_dataframe(csv_file)

        assert len(df) == 2
        assert df["SURFACE"].iloc[0] == 10.5
