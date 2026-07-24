import numpy as np
import pytest
from PIL import Image

from groundscope.analysis.threshold import threshold_image_data


class TestThresholdImage:
    def test_all_white_no_threshold(self, synthetic_white_image):
        result = threshold_image_data(synthetic_white_image, 58.8)
        assert result["mask_threshold"] is not None
        assert result["mask_threshold"][0].size == 0

    def test_half_dark_image(self):
        arr = np.full((100, 100, 3), 255, dtype=np.uint8)
        arr[:50, :, 2] = 50
        img = Image.fromarray(arr)
        result = threshold_image_data(img, 58.8)
        assert result["mask_threshold"][0].size > 0
        fraction = result["mask_threshold"][0].size / (100 * 100)
        assert fraction > 0.3

    def test_empty_polygon_returns_error(self, synthetic_white_image):
        result = threshold_image_data(
            synthetic_white_image,
            58.8,
            polygon_alpha=np.array([200.0, 210.0, 210.0]),
            polygon_beta=np.array([200.0, 200.0, 210.0]),
        )
        assert result["error"] == "No Image Pixels were Located Inside of the Analysis Region"
        assert result["mask_threshold"] is None

    def test_invalid_threshold_raises(self, synthetic_white_image):
        with pytest.raises(TypeError):
            threshold_image_data(synthetic_white_image, "not_a_number")
