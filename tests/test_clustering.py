import numpy as np

from groundscope.analysis.clustering import quick_cluster


class TestQuickCluster:
    def test_single_pixel(self):
        xlist = np.array([5])
        ylist = np.array([5])
        result = quick_cluster(xlist, ylist, 5, 5)
        assert set(result) == {0}

    def test_adjacent_pixels(self):
        xlist = np.array([0, 1])
        ylist = np.array([0, 0])
        result = quick_cluster(xlist, ylist, 0, 0)
        assert set(result) == {0, 1}

    def test_diagonal_not_connected(self):
        xlist = np.array([0, 1])
        ylist = np.array([0, 1])
        result = quick_cluster(xlist, ylist, 0, 0)
        assert set(result) == {0}

    def test_l_shape(self):
        xlist = np.array([0, 1, 2, 2, 2])
        ylist = np.array([0, 0, 0, 1, 2])
        result = quick_cluster(xlist, ylist, 0, 0)
        assert set(result) == {0, 1, 2, 3, 4}

    def test_two_blobs(self):
        xlist = np.array([0, 1, 5, 6])
        ylist = np.array([0, 0, 0, 0])
        result = quick_cluster(xlist, ylist, 0, 0)
        assert set(result) == {0, 1}
