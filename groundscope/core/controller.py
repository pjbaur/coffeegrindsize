"""Headless analysis controller.

Wraps the legacy pipeline so that it can be driven from any frontend (Tk, Qt,
tests) without instantiating a GUI. Methods operate on an
:class:`AnalysisState`; logic is byte-identical to the legacy
``coffeegrindsize_GUI`` methods so that the golden snapshot test continues to
pass.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np
from numpy.typing import NDArray
from PIL import Image

from coffeegrindsize.analysis.clustering import quick_cluster
from coffeegrindsize.analysis.geometry import smooth
from coffeegrindsize.analysis.statistics import ParticleStatistics, compute_particle_statistics
from coffeegrindsize.analysis.threshold import threshold_image_data
from coffeegrindsize.config import nsmooth

from groundscope.core.state import AnalysisParams, AnalysisState

StatusCallback = Callable[[str], None]


class ControllerError(RuntimeError):
    """Raised when the pipeline cannot proceed (bad input, missing prerequisites)."""


class AnalysisController:
    """Drives the analysis pipeline against an :class:`AnalysisState`."""

    def __init__(self, state: AnalysisState | None = None) -> None:
        self.state = state if state is not None else AnalysisState()

    # ------------------------------------------------------------------
    # Image lifecycle
    # ------------------------------------------------------------------
    def load_image(self, image: Image.Image | str) -> None:
        """Load image (PIL Image or filesystem path) and reset all state."""
        if isinstance(image, str):
            image = Image.open(image)
        self.state.reset()
        self.state.img_source = image

    def set_region_polygon(
        self,
        polygon_alpha: NDArray[np.floating[Any]] | None,
        polygon_beta: NDArray[np.floating[Any]] | None,
    ) -> None:
        self.state.polygon_alpha = polygon_alpha
        self.state.polygon_beta = polygon_beta

    # ------------------------------------------------------------------
    # Step: threshold
    # ------------------------------------------------------------------
    def apply_threshold(self, threshold: float | None = None) -> None:
        """Run blue-channel thresholding inside the optional region polygon."""
        st = self.state
        if st.img_source is None:
            raise ControllerError("Original image not loaded")

        if threshold is not None:
            st.params.threshold = float(threshold)

        result = threshold_image_data(
            st.img_source,
            st.params.threshold,
            st.polygon_alpha,
            st.polygon_beta,
        )
        st.imdata = result["imdata"]
        st.background_median = result["background_median"]
        st.mask_threshold = result["mask_threshold"]
        st.mask_threshold_edge = result["mask_threshold_edge"]

        if result["error"] is not None:
            raise ControllerError(result["error"])

        st.img_threshold = result["img_threshold"]

    # ------------------------------------------------------------------
    # Step: particle detection
    # ------------------------------------------------------------------
    def detect_particles(
        self,
        params: AnalysisParams | None = None,
        status_callback: StatusCallback | None = None,
    ) -> None:
        """Run the legacy clustering pipeline.

        Body extracted byte-identical from
        ``coffeegrindsize_GUI.launch_psd`` (lines 1915–2222 of
        ``coffeegrindsize/ui/app.py``). The clustering loop is bit-identical so
        ``tests/fixtures/golden_clusters.csv`` continues to match exactly.
        """
        st = self.state
        if st.mask_threshold is None:
            raise ControllerError("Image not thresholded")
        if st.imdata is None or st.background_median is None or st.img_source is None:
            raise ControllerError("Threshold step did not populate state")

        if params is not None:
            st.params = params

        max_cluster_axis = float(st.params.max_cluster_axis)
        min_surface = float(st.params.min_surface)
        min_roundness_var = float(st.params.min_roundness)
        reference_threshold = float(st.params.reference_threshold)
        maxcost = float(st.params.maxcost)
        quick_flag = 1 if st.params.quick else 0

        sort_indices = np.argsort(st.imdata[st.mask_threshold].astype(float))
        mask_threshold_sorted = (
            st.mask_threshold[0][sort_indices],
            st.mask_threshold[1][sort_indices],
        )

        X_mask = mask_threshold_sorted[0].astype(float)
        Y_mask = mask_threshold_sorted[1].astype(float)
        nmask = mask_threshold_sorted[0].size

        imdata_mask = st.imdata[mask_threshold_sorted].astype(float)

        cluster_data: list[dict[str, Any]] = []

        counted = np.zeros(nmask, dtype=bool)
        for i in range(nmask):

            if i % 10 == 0 and status_callback is not None:
                frac_counted = np.sum(counted) / float(nmask) * 100
                frac_counted = np.minimum(frac_counted, 99.9)
                status_callback(
                    "Iteration #" + str(i)
                    + "; Fraction of thresholded pixels that were analyzed: "
                    + f"{frac_counted:.1f} %"
                )

            iopen = np.where(~counted)[0]
            if iopen.size == 0:
                break

            icurrent = iopen[0]

            dopen2 = (X_mask[icurrent] - X_mask[iopen]) ** 2 + (Y_mask[icurrent] - Y_mask[iopen]) ** 2
            iwithinmax = np.where(dopen2 <= max_cluster_axis ** 2)
            if iwithinmax[0].size == 0:
                counted[icurrent] = True
                continue

            ipreclust = iopen[iwithinmax]
            qc_indices = quick_cluster(X_mask[ipreclust], Y_mask[ipreclust], X_mask[icurrent], Y_mask[icurrent])
            iclust = ipreclust[qc_indices]

            if iclust.size < min_surface:
                counted[icurrent] = True
                continue

            if quick_flag == 1:
                iclust_filtered = np.arange(iclust.size)
                maxcost_along_path = np.full(iclust.size, np.nan)
                cost = np.full(iclust.size, np.nan)
            else:
                dcurrent2 = (X_mask[iclust] - X_mask[icurrent]) ** 2 + (Y_mask[iclust] - Y_mask[icurrent]) ** 2
                iclust = iclust[np.argsort(dcurrent2)]

                icurrent_in_clust = np.where(iclust == icurrent)
                if icurrent_in_clust[0].size != 1:
                    raise ValueError("The starting pixel was not found in a cluster. This should never happen !")

                cost = (imdata_mask[iclust] - imdata_mask[icurrent]) ** 2 / st.background_median ** 2
                cost = np.maximum(cost, 0)

                iclust_filtered = np.copy(icurrent_in_clust[0])
                maxcost_along_path = np.full(iclust.size, np.nan)
                for ci in range(iclust.size):
                    if iclust[ci] == icurrent:
                        continue

                    idark_in_list = np.where(
                        imdata_mask[iclust[iclust_filtered]]
                        <= ((st.background_median - imdata_mask[icurrent]) * reference_threshold + imdata_mask[icurrent])
                    )
                    idark = iclust[iclust_filtered[idark_in_list[0]]]

                    if idark.size == 0:
                        raise ValueError(
                            "There should be at least one dark pixel in the cluster, this should never happen !"
                        )

                    if idark.size > 1:
                        dist2 = (X_mask[idark] - X_mask[iclust[ci]]) ** 2 + (Y_mask[idark] - Y_mask[iclust[ci]]) ** 2
                        idark = idark[np.argmin(dist2)]

                    if iclust[ci] == idark:
                        maxcost_along_path[ci] = 0.0
                    else:
                        x1 = X_mask[iclust[ci]]
                        y1 = Y_mask[iclust[ci]]
                        x2 = X_mask[idark]
                        y2 = Y_mask[idark]
                        x0 = X_mask[iclust]
                        y0 = Y_mask[iclust]

                        ddline = np.abs((y2 - y1) * x0 - (x2 - x1) * y0 + x2 * y1 - y2 * x1) / np.sqrt(
                            (y2 - y1) ** 2 + (x2 - x1) ** 2
                        )
                        dd1 = np.sqrt((x1 - x0) ** 2 + (y1 - y0) ** 2)
                        dd2 = np.sqrt((x2 - x0) ** 2 + (y2 - y0) ** 2)
                        dd12 = np.sqrt((x2 - x1) ** 2 + (y2 - y1) ** 2)

                        ipath = np.where((ddline <= np.sqrt(2.0)) & (dd1 <= dd12) & (dd2 <= dd12))
                        ddonline = np.sqrt(dd2[ipath[0]] ** 2 - ddline[ipath[0]] ** 2)
                        ipath = ipath[0][np.argsort(ddonline)]
                        ddonline_sorted = np.sqrt(dd2[ipath] ** 2 - ddline[ipath] ** 2)

                        if np.diff(ddonline_sorted).max() > np.sqrt(2.0) * 1.01:
                            maxcost_along_path[ci] = None
                            continue

                        cost_path = cost[ipath]

                        if nsmooth < cost_path.size:
                            cost_path_sm = smooth(cost_path, nsmooth) * nsmooth
                        else:
                            cost_path_sm = np.full(cost_path.size, np.sum(cost_path))

                        maxcost_along_path[ci] = np.max(cost_path_sm)

                    if maxcost_along_path[ci] < maxcost:
                        iclust_filtered = np.append(iclust_filtered, ci)

            counted[iclust] = True

            if iclust_filtered.size < min_surface:
                continue

            xlist = X_mask[iclust[iclust_filtered]]
            ylist = Y_mask[iclust[iclust_filtered]]
            zlist = imdata_mask[iclust[iclust_filtered]]

            if xlist.min() <= 0:
                continue
            if xlist.max() >= st.img_source.size[1] - 1:
                continue
            if ylist.min() <= 0:
                continue
            if ylist.max() >= st.img_source.size[0] - 1:
                continue

            if st.mask_threshold_edge is not None:
                cluster_is_on_edge = False
                for ei in range(st.mask_threshold_edge.size):
                    x_edge_i = st.mask_threshold[0][st.mask_threshold_edge[ei]]
                    y_edge_i = st.mask_threshold[1][st.mask_threshold_edge[ei]]
                    found_on_edge = np.where((xlist == x_edge_i) & (ylist == y_edge_i))
                    if found_on_edge[0].size != 0:
                        cluster_is_on_edge = True
                        break
                if cluster_is_on_edge:
                    continue

            surface_multiplier = (st.background_median - zlist.min()) / st.background_median
            surface_multiplier = np.maximum(surface_multiplier, 1.0)

            surface = float(iclust_filtered.size) * surface_multiplier

            xmean = np.mean(xlist)
            ymean = np.mean(ylist)

            dlist = np.sqrt((xlist - xmean) ** 2 + (ylist - ymean) ** 2)
            dlist = np.maximum(dlist, 1e-4)
            axis = np.max(dlist)

            if axis > max_cluster_axis:
                continue

            if surface == 1:
                roundness = 1
            else:
                roundness = float(surface) / (np.pi * float(axis) ** 2)

            if roundness < min_roundness_var:
                continue

            short_axis = surface / (np.pi * axis)
            volume = np.pi * short_axis ** 2 * axis

            clusteri_data = {
                "CLUSTER_ID": i,
                "SURFACE": surface,
                "XLIST": xlist.astype(int),
                "YLIST": ylist.astype(int),
                "LONG_AXIS": axis,
                "ROUNDNESS": roundness,
                "VOLUME": volume,
                "SHORT_AXIS": short_axis,
                "XMEAN": xmean,
                "YMEAN": ymean,
                "XSTART": X_mask[icurrent].astype(int),
                "YSTART": Y_mask[icurrent].astype(int),
                "ZLIST": zlist,
                "ICLUST_FILTERED": iclust[iclust_filtered],
                "ICLUST": iclust,
                "MAXCOST_ALONG_PATH": maxcost_along_path,
                "COST": cost,
            }
            cluster_data.append(clusteri_data)

        st.cluster_data = cluster_data
        self._refresh_cluster_arrays()

    def _refresh_cluster_arrays(self) -> None:
        """Populate cluster_* arrays + ``img_clusters`` from ``cluster_data``.

        Body extracted from ``coffeegrindsize_GUI.refresh_cluster_data``
        (lines 2225–2290).
        """
        st = self.state
        assert st.cluster_data is not None
        assert st.img_source is not None

        st.nclusters = len(st.cluster_data)
        st.clusters_surface = np.full(st.nclusters, np.nan)
        st.clusters_long_axis = np.full(st.nclusters, np.nan)
        st.clusters_roundness = np.full(st.nclusters, np.nan)
        st.clusters_short_axis = np.full(st.nclusters, np.nan)
        st.clusters_volume = np.full(st.nclusters, np.nan)
        st.clusters_xmean = np.full(st.nclusters, np.nan)
        st.clusters_ymean = np.full(st.nclusters, np.nan)
        for i in range(st.nclusters):
            st.clusters_surface[i] = st.cluster_data[i]["SURFACE"]
            st.clusters_long_axis[i] = st.cluster_data[i]["LONG_AXIS"]
            st.clusters_roundness[i] = st.cluster_data[i]["ROUNDNESS"]
            st.clusters_short_axis[i] = st.cluster_data[i]["SHORT_AXIS"]
            st.clusters_volume[i] = st.cluster_data[i]["VOLUME"]
            st.clusters_xmean[i] = st.cluster_data[i]["XMEAN"]
            st.clusters_ymean[i] = st.cluster_data[i]["YMEAN"]

        imdata_3d = np.array(st.img_source)
        cluster_map_display = np.copy(imdata_3d)

        for i in range(st.nclusters):
            xlist = st.cluster_data[i]["XLIST"]
            ylist = st.cluster_data[i]["YLIST"]
            for point_index in range(xlist.size):
                ineigh = np.where(
                    (np.abs(xlist - xlist[point_index]) <= 1)
                    & (np.abs(ylist - ylist[point_index]) <= 1)
                )
                if ineigh[0].size == 9:
                    continue

                cluster_map_display[xlist[point_index], ylist[point_index], 0] = 255
                cluster_map_display[xlist[point_index], ylist[point_index], 1] = 0
                cluster_map_display[xlist[point_index], ylist[point_index], 2] = 0

            xmean = int(round(st.cluster_data[i]["XMEAN"]))
            ymean = int(round(st.cluster_data[i]["YMEAN"]))
            cluster_map_display[xmean, ymean, 0] = 80
            cluster_map_display[xmean, ymean, 1] = 80
            cluster_map_display[xmean, ymean, 2] = 255

        st.img_clusters = Image.fromarray(cluster_map_display)

    # ------------------------------------------------------------------
    # Step: erase clusters in a circle
    # ------------------------------------------------------------------
    def erase_in_circle(self, x: float, y: float, radius: float) -> int:
        """Remove clusters whose centroid falls within the circle. Returns count erased."""
        st = self.state
        if st.cluster_data is None or st.nclusters is None:
            return 0
        keep: list[dict[str, Any]] = []
        erased = 0
        # Tk axes: cluster XMEAN/YMEAN are image-row/column. Distance is computed in
        # the same image-pixel space the caller provides.
        for cluster in st.cluster_data:
            cx = float(cluster["YMEAN"])
            cy = float(cluster["XMEAN"])
            if (cx - x) ** 2 + (cy - y) ** 2 <= radius ** 2:
                erased += 1
            else:
                keep.append(cluster)
        if erased > 0:
            st.cluster_data = keep
            self._refresh_cluster_arrays()
        return erased

    # ------------------------------------------------------------------
    # Step: statistics
    # ------------------------------------------------------------------
    def compute_statistics(self, pixel_scale: float | None = None) -> ParticleStatistics:
        st = self.state
        if st.nclusters is None:
            raise ControllerError("Particles not detected")
        if pixel_scale is not None:
            st.params.pixel_scale = float(pixel_scale)
        if st.params.pixel_scale is None:
            raise ControllerError("Pixel scale not set")
        return compute_particle_statistics(
            st.clusters_long_axis,
            st.clusters_short_axis,
            st.clusters_surface,
            st.clusters_volume,
            float(st.params.pixel_scale),
        )
