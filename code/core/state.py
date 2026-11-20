"""State shared between the GUI and the worker threads.

* ``Settings``: what the user chose in the GUI. Only the GUI thread writes it, workers read it
  (single attribute reads/writes are atomic in Python, so no lock is needed).
* ``SharedData``: data the threads hand to each other, each in its own ``LockedValue``.
* ``AppSignals``: worker -> GUI notifications (Qt queues them into the GUI thread).
"""

from dataclasses import dataclass, field

from PySide6.QtCore import QObject, Signal

from analysis.processing import ColormapMode, PowerScale
from core.utils import LockedValue


@dataclass
class Settings:
    source: str = ""  # camera source key, see cameras.list_sources()
    subtract_background: bool = False
    display_average_frames: int = 1  # moving average of the shown image
    analysis_average_frames: int = 1  # moving average used for fit, profile and metrics
    rotation_deg: int = 0
    mirror: bool = False
    colormap_mode: ColormapMode = ColormapMode.RELATIVE
    colormap_custom_percent: tuple[float, float] = (0.0, 100.0)
    fit_enabled: bool = False
    show_fit: bool = True
    use_roi: bool = True
    roi_rect: tuple[int, int, int, int] | None = None  # x, y, w, h in image pixels
    metrics_enabled: bool = False
    window_minimized: bool = False
    pixel_size_um: float = 12.0
    # camera units (see Camera.exposure_unit); None = leave the camera as it is:
    exposure: float | None = None
    digital_exposure: float = 1.0  # display only: multiplies the signal above 0 %
    gain: float | None = None
    correct_dead_pixels: bool = True
    dead_pixels: tuple = ()  # (row, col) in raw camera coordinates
    reference_px: tuple[float, float] | None = None  # reference marker in image pixels
    fiber_mfd_um: float = 0.0  # fiber mode field diameter for the coupling estimate


@dataclass(frozen=True)
class FitJob:
    """A crop of the analysis frame to fit. Coordinates of the crop in the full image."""

    epoch: int  # results of jobs from an older epoch (before a reset) are dropped
    image: object  # np.ndarray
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
    median_percent: float | None = None  # of all pixels
    low_percent: float | None = None  # 5th percentile of all pixels


@dataclass
class SharedData:
    analysis_frame: LockedValue = field(default_factory=LockedValue)  # 2-D, oriented
    display_frame: LockedValue = field(
        default_factory=LockedValue
    )  # 2-D, before color map
    display_rgb: LockedValue = field(
        default_factory=LockedValue
    )  # what the main view shows
    background_subtracted: LockedValue = field(
        default_factory=lambda: LockedValue(False)
    )
    power_scale: LockedValue = field(
        default_factory=lambda: LockedValue(PowerScale(0, 1))
    )
    fit_job: LockedValue = field(default_factory=LockedValue)  # FitJob
    fit_result: LockedValue = field(
        default_factory=LockedValue
    )  # full-image coordinates
    fit_result_time: LockedValue = field(
        default_factory=lambda: LockedValue(float("-inf"))
    )
    fit_fps: LockedValue = field(default_factory=LockedValue)
    fit_epoch: LockedValue = field(default_factory=lambda: LockedValue(0))
    metrics_series: LockedValue = field(default_factory=LockedValue)


class AppSignals(QObject):
    status = Signal(object)  # Status
    source_changed = Signal(object)  # the connected Camera or None
    action_finished = Signal(str)  # "snapshot", "background", "recording"
    background_switched_off = Signal()
    print_html = Signal(str)  # colored message for the terminal
