"""State shared between the GUI and the worker threads.

* ``Settings``: what the user chose in the GUI. Only the GUI thread writes it, workers read it
  (single attribute reads/writes are atomic in Python, so no lock is needed).
* ``SharedData``: data the threads hand to each other, each in its own ``LockedValue``.
* ``AppSignals``: worker -> GUI notifications (Qt queues them into the GUI thread).
"""

from dataclasses import dataclass, field

import numpy as np
from PySide6.QtCore import QObject, Signal

from analysis.processing import ColormapMode, PowerScale
from core.utils import LockedValue


def _box() -> LockedValue:
    return LockedValue(None)


@dataclass
class Settings:
    source: str = ""  # camera source key, see cameras.list_sources()
    subtract_background: bool = False
    display_average_frames: int = 1  # moving average of the shown image
    analysis_average_frames: int = 1  # moving average used for fit, profile and metrics
    rotation_deg: int = 0
    mirror: bool = False
    colormap: str = "Jet"  # name in analysis.processing.COLORMAPS
    colormap_mode: ColormapMode = ColormapMode.RELATIVE
    colormap_custom_percent: tuple[float, float] = (0.0, 100.0)
    fit_enabled: bool = False
    show_fit: bool = True
    use_roi: bool = True
    roi_rect: tuple[int, int, int, int] | None = None  # x, y, w, h in image pixels
    metrics_enabled: bool = False
    logging_enabled: bool = False  # the data logger needs metrics samples
    second_moments_enabled: bool = False
    window_minimized: bool = False
    pixel_size_um: float = 12.0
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


@dataclass(frozen=True)
class Status:
    """Numbers for the title bar and power bar (sent ~20x per second at most)."""

    max_percent: float | None = None
    fps: float | None = None
    fit_fps: float | None = None
    fit_texts: tuple[str, str, str] = ("", "", "")  # full, medium, compact
    image_range_percent: tuple[float, float] | None = None  # shown image min/max
    peak_hold_percent: float | None = None  # brightest pixel since the last reset
    second_moment_texts: tuple[str, str] = ("", "")  # full, short
    median_percent: float | None = None  # of all pixels
    low_percent: float | None = None  # 5th percentile of all pixels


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
    fit_result_time: LockedValue[float] = field(
        default_factory=lambda: LockedValue(float("-inf"))
    )
    fit_fps: LockedValue[float | None] = field(default_factory=_box)
    fit_epoch: LockedValue[int] = field(default_factory=lambda: LockedValue(0))
    metrics_series: LockedValue[dict | None] = field(default_factory=_box)
    latest_metrics: LockedValue[dict | None] = field(
        default_factory=_box
    )  # newest sample
    second_moments: LockedValue[dict | None] = field(default_factory=_box)  # in µm


class AppSignals(QObject):
    status = Signal(object)  # Status
    source_changed = Signal(object)  # the connected Camera or None
    action_finished = Signal(str)  # "snapshot", "background", "recording"
    background_switched_off = Signal()
    print_html = Signal(str)  # colored message for the terminal
