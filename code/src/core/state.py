"""State shared between the GUI and the worker threads.

* ``Settings``: what the user chose in the GUI. Only the GUI thread writes it, workers read it
  (single attribute reads/writes are atomic in Python, so no lock is needed).
* ``SharedData``: data the threads hand to each other, each in its own ``LockedValue``.
* ``AppSignals``: worker -> GUI notifications (Qt queues them into the GUI thread).
"""

import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TypeVar

import numpy as np
from pyapp.DONT_CHANGE.toolkit.utils import LockedValue, WatchedValue
from PySide6.QtCore import QObject, Signal
from src import config
from src.analysis.processing import ColormapMode, FitSummary, PowerScale
from src.core.diff_reference import DiffFrame

FitIntensityBounds = tuple[
    tuple[float | None, float | None],
    tuple[float | None, float | None],
    tuple[float | None, float | None],
]
ProfileSample = tuple[
    tuple[int, int, int, int], dict[str, tuple[np.ndarray, np.ndarray]]
]


FitResult = tuple[float, ...]
MetricSample = dict[str, float]
MetricSeries = dict[str, np.ndarray]
_T = TypeVar("_T")


def _box() -> LockedValue[_T | None]:
    return LockedValue[_T | None](None)


@dataclass
class Settings:
    source: str = ""  # camera source key, see cameras.list_sources()
    #: measure a new connection only after ``AcquisitionLoop.controls_restored``
    wait_for_controls: bool = False
    annotate_color_image: bool = True  # color bar and details beside saved color images
    #: keys of annotation.ANNOTATIONS left out of saved color images
    hidden_annotations: frozenset[str] = frozenset()
    bit_depth: int = 8  # the deepest offered one up to this, see Camera.bit_depths
    subtract_background: bool = False
    camera_max_fps: int = 0  # live acquisition limit; 0: unlimited
    display_max_fps: int = 0  # of the shown image only; 0: unlimited
    camera_average_frames: int = 1  # moving average before display, analysis and saving
    analysis_average_frames: int = 1  # additional moving average of the fit region
    rotation_deg: int = 0
    mirror: bool = False
    colormap: str = config.DEFAULT_COLORMAP  # name in src.analysis.processing.COLORMAPS
    colormap_mode: ColormapMode = ColormapMode.ABSOLUTE
    colormap_custom_percent: tuple[float, float] = (0.0, 100.0)
    profile_averages: dict[str, int] = field(default_factory=dict)
    fit_intensity_bounds: FitIntensityBounds = (
        (None, None),
        (None, None),
        (None, None),
    )
    fit_intensity_unit: str = "%"  # of fit_intensity_bounds: "%" or "counts"
    fit_rate_hz: float = config.FIT_MAX_RATE_HZ  # fit starts per second at most, 0: any
    digital_gain: float = 1.0  # display multiplier above the colormap's lower bound
    fit_enabled: bool = False
    symmetric_fit: bool = False
    fit_center_outside_roi: bool = True
    fit_width_larger_than_roi: bool = True
    fit_width_limits_px: tuple[float | None, float | None] = (None, None)
    fit_width_limits_um: tuple[float | None, float | None] = (None, None)
    fit_width_limit_unit: str = "px"
    show_fit: bool = True
    show_fit_minor: bool = False
    show_fit_major: bool = False
    show_fit_center: bool = False
    show_d4s_ellipse: bool = False  # with the D4σ centroid
    show_d80_circle: bool = False
    power_histogram: bool = False  # pixel counts per level beside the power bar
    reset_peak_on_exposure: bool = True  # the power bar's highest reading
    highlight_saturated: bool = True  # pixels at or above saturation_percent in color
    saturation_percent: float = 99.0  # highlight threshold, % of the power scale
    #: fractions of config.BEAM_CONTOURS to outline (measured, not fitted)
    shown_contours: frozenset[float] = frozenset(
        fraction for fraction, _color in config.BEAM_CONTOURS
    )
    contour_rate_hz: float = config.CONTOUR_MAX_RATE_HZ  # at most; 0: every frame
    d4s_rate_hz: float = config.D4S_MAX_RATE_HZ  # at most; 0: every metrics sample
    d4s_binning: bool = False  # live D4σ from 2 × 2 pixel averages
    d80_rate_hz: float = config.D80_MAX_RATE_HZ
    #: shorter image sides where overlay lines change their width; 0: never
    half_pixel_lines_below_px: int = config.HALF_PIXEL_LINES_BELOW_PX
    double_lines_from_px: int = config.DOUBLE_LINES_FROM_PX
    double_outlines_from_px: int = config.DOUBLE_OUTLINES_FROM_PX
    #: contour levels from the peak of the analyzed region instead of the whole image
    contours_of_region: bool = False
    crosshair_peak: bool = False
    crosshair_centroid: bool = False  # the D4σ centroid
    crosshair_fit: bool = False  # the Gaussian fit's center
    use_roi: bool = True
    roi_rect: tuple[int, int, int, int] | None = None  # x, y, w, h in image pixels
    #: (rows, columns) of the camera image that roi_rect belongs to; (0, 0): a message is
    #: shown instead of an image; None: unknown, roi_rect applies to every image
    roi_image_shape: tuple[int, ...] | None = None
    #: height, width of the image part on screen [image pixels]; None: all of it
    visible_shape: tuple[int, int] | None = None
    metrics_enabled: bool = False
    metrics_in_background: bool = False
    alignment_shown: bool = False  # the Alignment tab needs beam positions
    bottom_size_readouts: frozenset[str] = frozenset()
    size_plots: frozenset[str] = frozenset()
    window_minimized: bool = False
    capture_active: bool = False
    label: str = ""  # the user's, stored with saved files
    pixel_size_um: float | None = None
    # camera units (see Camera.exposure_unit); None = leave the camera as it is:
    exposure: float | None = None
    gain: float | None = None
    diagnostics_visible: bool = False
    # Full Image or ROI View on screen: the loop colors the image only then (or to record)
    image_shown: bool = True
    fit_warning_percent: float = config.FIT_ERROR_THRESHOLDS[0]
    correct_dead_pixels: bool = True
    metrics_average_frames: int = 1
    stability_enabled: bool = False
    stability_quantities: frozenset[str] = frozenset()  # see stability.QUANTITIES
    two_photon_correction: bool = False
    colormap_log: bool = False  # logarithmic colors (see processing.apply_colormap)
    peak_blur_px: float = 0.0  # Gaussian σ before searching the brightest pixel
    metrics_history_s: float = config.METRICS_DEFAULT_HISTORY_S

    @property
    def metrics_history_active(self) -> bool:
        return self.metrics_enabled and (
            not self.window_minimized or self.metrics_in_background
        )

    @property
    def visible_size_readouts(self) -> frozenset[str]:
        """Model-free sizes on screen: bottom bar readouts and image overlays."""
        if self.window_minimized:
            return frozenset()
        overlays = {
            key
            for key, shown in (
                (
                    "d4s_minor",
                    self.show_d4s_ellipse or self.crosshair_centroid,
                ),
                ("d80", self.show_d80_circle),
            )
            if shown
        }
        return self.bottom_size_readouts | overlays


@dataclass(frozen=True)
class FitJob:
    """A crop of the analysis frame to fit. Coordinates of the crop in the full image."""

    epoch: int  # results of jobs from an older epoch (before a reset) are dropped
    image: np.ndarray
    x0: int = 0
    y0: int = 0
    center_bounds: tuple[float, float, float, float] | None = (
        None  # x_lo, x_hi, y_lo, y_hi
    )
    symmetric: bool = False
    diameter_bounds_px: (
        tuple[tuple[float | None, float | None], tuple[float | None, float | None]]
        | None
    ) = None
    center_limited_to_roi: bool = False
    width_limit_unit: str = "px"
    roi_width_axes: tuple[bool, bool] = (False, False)
    user_max_width_axes: tuple[bool, bool] = (True, True)
    intensity_bounds: FitIntensityBounds = ((None, None), (None, None), (None, None))
    source: tuple[int, float] | None = None  # sequence and monotonic capture time


@dataclass(frozen=True)
class Status:
    """Numbers for the title bar and signal bar (sent ~20x per second at most)."""

    max_percent: float | None = None
    fps: float | None = None
    fps_limit: str = ""  # what limits the frame rate: camera or processing
    missing_frames: int | None = None  # see FrameTiming.missing_frames
    fit_fps: float | None = None
    fit_summary: FitSummary | None = None
    fit_limits: tuple[str, ...] = ()
    fitted_beam_px: tuple[float, float] | None = None  # both diameters, see fit_loop
    image_range_percent: tuple[float, float] | None = (
        None  # displayed data min/max before colormap clipping
    )
    roi_range_percent: tuple[float, float] | None = None
    peak_hold_percent: float | None = (
        None  # highest full-frame signal reading since reset
    )
    d4s_px: tuple[float, float, float] | None = None  # minor, major, angle in degrees
    d80_px: float | None = None
    d4s_peak_noise: float | None = None  # brightest pixel over the noise (1σ)
    roi_sum_percent: float | None = None  # sum of individual pixel percentages
    peak_xy_px: tuple[int, int] | None = None  # rows from the top, as in the array
    frame_height_px: int | None = None  # of the analyzed frame, to show y from below
    median_percent: float | None = None  # median of the pixel sample
    low_percent: float | None = None  # 5th percentile of the pixel sample
    high_percent: float | None = None  # 95th percentile of the pixel sample
    mean_percent: float | None = None  # arithmetic mean over the active region

    #: sampled pixels per level from 0 to 100 % signal; None: not shown
    histogram: tuple[int, ...] | None = None
    #: (fraction in config.BEAM_CONTOURS, signal [%]) of each beam contour shown
    contour_percents: tuple[tuple[float, float], ...] = ()
    roi_power_range_percent: tuple[float, float] | None = None
    colormap_limits_percent: tuple[float, float] | None = None
    colormap_name: str = ""
    colormap_log: bool = False
    two_photon_corrected: bool = False
    # (pixels at or above 100 % in the full camera frame, all pixels)
    clipped_pixels: tuple[int, int] | None = None

    @property
    def clipped_percent(self) -> float | None:
        """Share of the full camera frame at or above 100 % signal."""
        if self.clipped_pixels is None or not self.clipped_pixels[1]:
            return None
        count, total = self.clipped_pixels
        return 100.0 * count / total

    @property
    def fit_texts(self) -> tuple[str, str, str]:
        return (
            self.fit_summary.texts() if self.fit_summary is not None else ("", "", "")
        )


@dataclass(frozen=True, eq=False)
class ImageAnnotations:
    """What the camera thread found for the image overlays (frame pixel coordinates)."""

    peak_xy: tuple[int, int] | None = None  # brightest pixel (after the peak blur)
    #: per level of config.BEAM_CONTOURS, OpenCV contours (see beam_contours)
    contours: tuple[tuple[np.ndarray, ...], ...] = ()
    saturated: np.ndarray | None = None  # bool mask of the shown image, if any pixel

    def crosshairs(
        self,
        settings: Settings,
        sizes: Mapping[str, float] | None,
        fit: FitResult | None,
    ) -> dict[str, tuple[float, float]]:
        """Frame (x, y) of each crosshair switched on whose point is known."""
        points: dict[str, tuple[float, float]] = {}
        if settings.crosshair_peak and self.peak_xy is not None:
            points["peak"] = (float(self.peak_xy[0]), float(self.peak_xy[1]))
        if settings.crosshair_centroid and sizes and "d4s_cx" in sizes:
            points["centroid"] = (sizes["d4s_cx"], sizes["d4s_cy"])
        if settings.crosshair_fit and settings.fit_enabled and fit is not None:
            points["fit"] = (float(fit[1]), float(fit[2]))
        return points


@dataclass
class SharedData:
    """Each field is a ``LockedValue`` mailbox; ``None`` = nothing yet."""

    analysis_frame: LockedValue[np.ndarray | None] = field(
        default_factory=_box
    )  # oriented
    display_frame: LockedValue[np.ndarray | None] = field(
        default_factory=_box
    )  # before colors
    display_rgb: WatchedValue[np.ndarray | None] = field(
        default_factory=lambda: WatchedValue(None)
    )  # main view
    diff_frame: LockedValue[DiffFrame | None] = field(default_factory=_box)
    background_subtracted: LockedValue[bool] = field(
        default_factory=lambda: LockedValue(False)
    )
    power_scale: LockedValue[PowerScale] = field(
        default_factory=lambda: LockedValue(PowerScale(0, 1))
    )
    profiles: LockedValue[ProfileSample | None] = field(default_factory=_box)
    fit_job: LockedValue["FitJob | None"] = field(default_factory=_box)
    fit_result: LockedValue[FitResult | None] = field(
        default_factory=_box
    )  # image coordinates
    fit_limit_result: LockedValue[tuple[FitResult, tuple[str, ...]] | None] = field(
        default_factory=_box
    )
    #: with the fit it belongs to: the beam diameters in pixels of the fitted image
    fitted_beam_px: LockedValue[tuple[FitResult, tuple[float, float]] | None] = field(
        default_factory=_box
    )
    fit_result_time: LockedValue[float] = field(
        default_factory=lambda: LockedValue(float("-inf"))
    )
    fit_source: LockedValue[tuple[int, float] | None] = field(default_factory=_box)
    fit_fps: LockedValue[float | None] = field(default_factory=_box)
    fit_lock: threading.Lock = field(default_factory=threading.Lock)
    fit_epoch: LockedValue[int] = field(default_factory=lambda: LockedValue(0))
    size_rates: LockedValue[tuple[float, float, float] | None] = field(
        default_factory=_box
    )
    metrics_series: LockedValue[MetricSeries | None] = field(default_factory=_box)
    latest_metrics: LockedValue[MetricSample | None] = field(
        default_factory=_box
    )  # newest sample
    beam_sizes: LockedValue[dict[str, float] | None] = field(default_factory=_box)
    metrics_frame: LockedValue[tuple[float, np.ndarray, MetricSample] | None] = field(
        default_factory=_box
    )  # monotonic capture time, averaged frame and acquisition metadata
    annotations: LockedValue[ImageAnnotations] = field(
        default_factory=lambda: LockedValue(ImageAnnotations())
    )

    def invalidate_fit(self) -> None:
        """Discard queued and completed fits atomically with worker publication."""
        with self.fit_lock:
            self.fit_epoch.set(self.fit_epoch.get() + 1)
            self.fit_job.set(None)
            self.fit_source.set(None)
            self.fit_result.set(None)
            self.fit_limit_result.set(None)
            self.fitted_beam_px.set(None)
            self.fit_result_time.set(float("-inf"))


class AppSignals(QObject):
    camera_run_reminder = Signal(str)
    power_saturated = Signal(float)
    status = Signal(object)  # Status
    file_error = Signal(str, str)
    source_changed = Signal(object)  # the connected Camera or None
    connection_lost = Signal(str)  # key of the source that dropped
    action_finished = Signal(str)  # "snapshot" or "recording"
    snapshot_saved = Signal()  # before action_finished; not after an error
    background_finished = Signal(object, bool)  # BackgroundRequest, saved successfully
    background_switched_off = Signal()
    averaging_over_budget = Signal(object)
    print_html = Signal(str)  # colored message for the terminal
    frame_capture_finished = Signal(object)  # FrameCaptureResult
    diff_reference_finished = Signal(object, str)  # DiffFrame or None, error
