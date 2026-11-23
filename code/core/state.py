"""State shared between the GUI and the worker threads.

* ``Settings``: what the user chose in the GUI. Only the GUI thread writes it, workers read it
  (single attribute reads/writes are atomic in Python, so no lock is needed).
* ``SharedData``: data the threads hand to each other, each in its own ``LockedValue``.
* ``AppSignals``: worker -> GUI notifications (Qt queues them into the GUI thread).
"""

from dataclasses import dataclass, field

import numpy as np
from PySide6.QtCore import QObject, Signal

import config
from analysis.processing import ColormapMode, FitSummary, PowerScale
from core.utils import LockedValue


def _box() -> LockedValue:
    return LockedValue(None)


@dataclass
class Settings:
    source: str = ""  # camera source key, see cameras.list_sources()
    subtract_background: bool = False
    camera_average_frames: int = 1  # moving average before display, analysis and saving
    analysis_average_frames: int = 1  # moving average used for fit, profile and metrics
    rotation_deg: int = 0
    mirror: bool = False
    colormap: str = config.DEFAULT_COLORMAP  # name in analysis.processing.COLORMAPS
    colormap_mode: ColormapMode = ColormapMode.RELATIVE
    colormap_custom_percent: tuple[float, float] = (0.0, 100.0)
    digital_gain: float = 1.0  # display multiplier above the colormap's lower bound
    fit_enabled: bool = False
    symmetric_fit: bool = False
    fit_center_outside_roi: bool = True
    fit_width_larger_than_roi: bool = True
    fit_width_limits_px: tuple[float | None, float | None] = (None, None)
    fit_width_limits_um: tuple[float | None, float | None] = (None, None)
    fit_width_limit_unit: str = "px"
    show_fit: bool = False
    show_fit_minor: bool = False
    show_fit_major: bool = False
    show_fit_center: bool = False
    use_roi: bool = True
    roi_rect: tuple[int, int, int, int] | None = None  # x, y, w, h in image pixels
    metrics_enabled: bool = False
    metrics_in_background: bool = False
    logging_enabled: bool = False  # the data logger needs metrics samples
    bottom_size_readouts: frozenset[str] = frozenset()
    logged_sizes: frozenset[str] = frozenset()
    size_plots: frozenset[str] = frozenset()
    window_minimized: bool = False
    capture_active: bool = False
    pixel_size_um: float | None = None
    # camera units (see Camera.exposure_unit); None = leave the camera as it is:
    exposure: float | None = None
    gain: float | None = None
    correct_dead_pixels: bool = True
    dead_pixels: tuple = ()  # (row, col) in raw camera coordinates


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


@dataclass(frozen=True)
class Status:
    """Numbers for the title bar and power bar (sent ~20x per second at most)."""

    max_percent: float | None = None
    fps: float | None = None
    fit_fps: float | None = None
    fit_summary: FitSummary | None = None
    fit_limits: tuple[str, ...] = ()
    image_range_percent: tuple[float, float] | None = (
        None  # displayed data min/max before colormap clipping
    )
    roi_range_percent: tuple[float, float] | None = None
    peak_hold_percent: float | None = None  # highest averaged ROI pixel since reset
    d4s_px: tuple[float, float, float] | None = None  # minor, major, angle in degrees
    d80_px: float | None = None
    roi_sum_percent: float | None = None
    peak_xy_px: tuple[int, int] | None = None
    median_percent: float | None = None  # median of the pixel sample
    low_percent: float | None = None  # 5th percentile of the pixel sample
    high_percent: float | None = None  # 95th percentile of the pixel sample
    mean_percent: float | None = None  # arithmetic mean over the active region

    @property
    def fit_texts(self) -> tuple[str, str, str]:
        return (
            self.fit_summary.texts() if self.fit_summary is not None else ("", "", "")
        )


@dataclass
class SharedData:
    """Each field is a ``LockedValue`` mailbox; ``None`` = nothing yet."""

    analysis_frame: LockedValue[np.ndarray | None] = field(
        default_factory=_box
    )  # oriented
    display_frame: LockedValue[np.ndarray | None] = field(
        default_factory=_box
    )  # before colors
    display_rgb: LockedValue[np.ndarray | None] = field(
        default_factory=_box
    )  # main view
    background_subtracted: LockedValue[bool] = field(
        default_factory=lambda: LockedValue(False)
    )
    power_scale: LockedValue[PowerScale] = field(
        default_factory=lambda: LockedValue(PowerScale(0, 1))
    )
    fit_job: LockedValue["FitJob | None"] = field(default_factory=_box)
    fit_result: LockedValue[tuple | None] = field(
        default_factory=_box
    )  # image coordinates
    fit_limit_result: LockedValue[tuple | None] = field(default_factory=_box)
    fit_result_time: LockedValue[float] = field(
        default_factory=lambda: LockedValue(float("-inf"))
    )
    fit_fps: LockedValue[float | None] = field(default_factory=_box)
    fit_epoch: LockedValue[int] = field(default_factory=lambda: LockedValue(0))
    metrics_series: LockedValue[dict | None] = field(default_factory=_box)
    latest_metrics: LockedValue[dict | None] = field(
        default_factory=_box
    )  # newest sample
    beam_sizes: LockedValue[dict | None] = field(default_factory=_box)


class AppSignals(QObject):
    status = Signal(object)  # Status
    source_changed = Signal(object)  # the connected Camera or None
    connection_lost = Signal(str)  # key of the source that dropped
    action_finished = Signal(str)  # "snapshot" or "recording"
    background_finished = Signal(object, bool)  # BackgroundRequest, saved successfully
    background_switched_off = Signal()
    print_html = Signal(str)  # colored message for the terminal
