"""The worker loops: camera acquisition, Gaussian fit and metrics history.

Each loop object has a ``step()`` method that ``LoopThread`` calls over and over
in its own thread. They talk to the GUI only through ``state.Settings`` (read),
``state.SharedData`` (mailboxes) and ``state.AppSignals`` (notifications).
"""

import copy
import logging
import math
import multiprocessing
import threading
import time
from collections import deque
from collections.abc import Callable, Collection, Iterable, Mapping
from concurrent.futures import Future, ProcessPoolExecutor, ThreadPoolExecutor, wait
from dataclasses import dataclass, field, fields, replace
from pathlib import Path

import cv2
import numpy as np
from cameras import Camera, create_camera
from cameras.base import try_call
from cameras.file_source import FILE_PREFIX, FileCamera
from src import config
from src.analysis.m2 import aperture_notes
from src.analysis.processing import (
    ColormapMode,
    FitSummary,
    FrameAccumulator,
    PowerScale,
    RollingAverage,
    apply_colormap,
    beam_contours_and_levels,
    colormap_limits,
    downscaled_to_full_px,
    draw_beam_contours,
    draw_crosshairs,
    draw_fit_ellipse,
    draw_fit_guides,
    draw_size_overlays,
    draw_text_box_multiline,
    find_peak,
    full_to_downscaled_px,
    linearize_two_photon,
    orient,
    overlay_thickness,
    parse_color_to_rgb,
    valid_fit_geometry,
)
from src.analysis.second_moments import encircled_power_d80_circle, second_moment_widths
from src.analysis.stability import LABELS, sample_key
from src.core.annotation import annotate_image, detail_lines, enlarged, fit_line
from src.core.diff_reference import DiffFrame
from src.core.log import PROBLEM
from src.core.saving import (
    SnapshotFormat,
    VideoRecorder,
    background_path,
    load_camera_limits,
    load_dead_pixels,
    notify_saved,
    read_background,
    save_background_image,
    save_snapshot,
    saved_path_html,
    timestamp,
)
from src.core.state import (
    AppSignals,
    FitIntensityBounds,
    FitJob,
    FitResult,
    ImageAnnotations,
    MetricSample,
    MetricSeries,
    Settings,
    SharedData,
    Status,
)
from src.core.utils import LockedValue, call_by_name, prepare_worker_process
from src.outputs import Overwrite

log = logging.getLogger(__name__)

NO_CAMERA_IMAGE_SHAPE = (512, 640, 3)
_AnalysisScope = tuple[int, bool, int, bool]
_RoiBounds = tuple[int, int, int, int]
_ProfileScope = tuple[_AnalysisScope | None, int | None, _RoiBounds, tuple[int, ...]]


class CameraHandler:
    """Owns the connected camera and handles (re)connecting and read failures."""

    def __init__(self, signals: AppSignals):
        self.signals = signals
        self.camera: Camera | None = None
        self.source: str | None = None
        self.time_of_last_self_correction = float("-inf")
        self.read_failures = 0
        self._read_failure_start: float | None = None
        self._read_error_start: float | None = None  # reads raising, without a break
        self._warned_read_failure = False
        self._last_failed_source: str | None = None
        self.last_error = ""  # why the last connect() failed, for the no-camera image
        # the next frame, read on a helper thread while the loop processes this one
        self._reader: ThreadPoolExecutor | None = None
        self._read_ahead: Future[np.ndarray | None] | None = None
        #: the last frame read ahead was already there when it was asked for (the
        #: processing is slower than the camera); None: it was not read ahead
        self.frame_was_waiting: bool | None = None
        self._reconnect_identity: tuple[str, str] | None = None
        self._run_started: float | None = None
        self.reset_run_reminder()

    @property
    def connected(self) -> bool:
        return self.camera is not None

    def connection_error_for(self, source: str) -> str:
        """Return the last connection error only if it belongs to this source."""
        return self.last_error if source == self._last_failed_source else ""

    def connect(self, source: str, *, bit_depth: int = 8) -> bool:
        self.disconnect(quiet=True)
        if not source:
            return False
        camera = None
        try:
            camera = create_camera(source)
            camera.requested_bit_depth = bit_depth
            camera.open()
            time.sleep(camera.wait_after_open_s)
            if not camera.is_connected():
                raise ConnectionError("camera does not report as connected")
            identity = self._reconnect_identity
            if (
                identity is not None
                and identity[0] == source
                and identity[1] != camera.calibration_key
            ):
                raise ConnectionError(
                    "Camera identity changed. Select the intended camera again."
                )
            zero, full = camera.zero_level, camera.full_scale
            if not np.isfinite((zero, full)).all() or full <= zero:
                raise ValueError(
                    f"Invalid camera power scale: 0%={zero}, 100%={full}. "
                    "Use finite endpoints with full scale above zero."
                )
        except Exception as e:
            if camera is not None:
                try:
                    camera.close()
                except Exception:  # noqa: BLE001, S110
                    pass
            if source.startswith(FILE_PREFIX):
                self.signals.file_error.emit(source, str(e))
                return False
            self.last_error = str(e) or type(e).__name__
            if self._last_failed_source != source:  # warn once, the loop retries
                self._last_failed_source = source
                if isinstance(
                    e, (ConnectionError, ImportError, FileNotFoundError, ValueError)
                ):
                    log.log(PROBLEM, f"Can't connect to {source}: {e}")
                else:
                    log.exception(f"Error connecting to {source}")
                log.info("Try another camera or COM port or replug the cable.")
            return False

        if not isinstance(camera, FileCamera):
            load_camera_limits(camera)
            camera.dead_pixels = load_dead_pixels(camera)
        self.camera = camera
        self.source = source
        self.time_of_last_self_correction = float("-inf")
        self.forget_read_failures()
        self._last_failed_source = None
        self.last_error = ""
        log.info(f"Connected to {camera.description}")
        if not camera.tested_on_hardware:
            log.warning(
                f"{camera.type_name} support is untested on real hardware. "
                "Check the image, the % scale and exposure/gain before trusting values."
            )
        self.signals.source_changed.emit(camera)
        return True

    def disconnect(self, quiet: bool = False, *, unexpected: bool = False) -> None:
        self.reset_run_reminder()
        if not unexpected and not quiet:
            self._reconnect_identity = None
        if self.camera is not None:
            if unexpected and self.source is not None:
                self._reconnect_identity = (self.source, self.camera.calibration_key)
            description = self.camera.description
            self.stop_read_ahead()
            if self._reader is not None:
                self._reader.shutdown()
                self._reader = None
            try:
                self.camera.close()
                if not quiet:
                    log.info(f"Disconnected from {description}.")
            except Exception:
                log.exception(f"Error disconnecting from {description}")
            self.signals.source_changed.emit(None)
            if unexpected and self.source is not None:
                self.signals.connection_lost.emit(self.source)
        self.camera = None
        self.source = None

    def read(self, *, read_ahead: bool = True) -> np.ndarray | None:
        if self.camera is None:
            return None
        error = None
        try:
            image = self._next_frame(read_ahead=read_ahead)
        except Exception as e:  # noqa: BLE001
            if isinstance(self.camera, FileCamera):
                self.signals.file_error.emit(self.source or "", str(e))
                self.disconnect()
                return None
            image, error = None, e
        if image is not None:
            self.forget_read_failures()
            return image

        self.read_failures += 1
        # No frame: warn once after a while and reconnect if it stays like that.
        # (OpenCV keeps reporting "opened" after a USB camera was unplugged.)
        now = time.time()
        if error is None:
            self._read_error_start = None
        elif self._read_error_start is None:
            self._read_error_start = now
        if self._read_failure_start is None:
            self._read_failure_start = now
            return None
        failing_for_s = now - self._read_failure_start
        if (
            failing_for_s > self.camera.warn_after_no_frames_s
            and not self._warned_read_failure
        ):
            self._warned_read_failure = True
            if error is not None:
                log.error(f"Reading the camera failed: {error}")
            else:
                log.log(PROBLEM, f"No image from the camera for {failing_for_s:.1f} s")
        erroring_for_s = (
            0.0 if self._read_error_start is None else now - self._read_error_start
        )
        reconnect_after_s = self.camera.reconnect_after_no_frames_s
        if not self.check_connection():
            return None
        if erroring_for_s > min(
            config.CAMERA_RECONNECT_AFTER_READ_ERRORS_S, reconnect_after_s
        ):
            # an SDK error that persists (e.g. after a USB bus reset) won't go away
            log.log(PROBLEM, f"Reading failed for {erroring_for_s:.1f} s, reconnecting")
            self.disconnect(unexpected=True)
        elif failing_for_s > reconnect_after_s:
            log.log(PROBLEM, f"No image for {failing_for_s:.0f} s, reconnecting")
            self.disconnect(unexpected=True)
        return None

    def stop_read_ahead(self) -> None:
        """Wait for and drop a frame being read ahead.

        Call before any other camera call: the SDK must not be used from two threads at
        once, and a frame read before a control change must not be used after it.
        """
        pending, self._read_ahead = self._read_ahead, None
        if pending is not None:
            wait((pending,))

    def forget_read_failures(self) -> None:
        """Restart the no-frame timers, e.g. after a pause without reading."""
        self._read_failure_start = None
        self._read_error_start = None
        self._warned_read_failure = False

    def check_connection(self) -> bool:
        """Return whether the camera is still there; disconnect it when it is lost."""
        if self.camera is None:
            return False
        if self._is_connected():
            return True
        log.log(PROBLEM, "Lost the connection to the camera")
        self.disconnect(unexpected=True)
        return False

    def reset_run_reminder(self) -> None:
        self._run_started = None
        self._run_reminded = False

    def track_run_reminder(self) -> None:
        camera = self.camera
        if camera is None or camera.is_simulated or self._run_reminded:
            return
        now = time.monotonic()
        if self._run_started is None:
            self._run_started = now
        elif now - self._run_started >= config.CAMERA_RUN_REMINDER_S:
            self._run_reminded = True
            self.signals.camera_run_reminder.emit(camera.description)

    def run_self_correction_if_due(self) -> None:
        camera = self.camera
        if camera is None or not camera.supports_self_correction:
            return
        period = camera.run_self_correction_every_s
        if not period or time.time() < self.time_of_last_self_correction + period:
            return
        self.time_of_last_self_correction = time.time()
        self.stop_read_ahead()
        try:
            camera.run_self_correction()
        except Exception:
            log.exception("Error running the camera self-correction")
            if not self._is_connected():
                self.disconnect(unexpected=True)

    def _next_frame(self, *, read_ahead: bool) -> np.ndarray | None:
        """Read a frame and optionally start the next read after a good one."""
        camera = self.camera
        if camera is None:
            return None
        pending, self._read_ahead = self._read_ahead, None
        self.frame_was_waiting = None if pending is None else pending.done()
        image = pending.result() if pending is not None else camera.read()
        if image is not None and (
            image.ndim != 2 or not image.size or image.dtype.kind not in "iuf"
        ):
            raise ValueError(
                f"Expected a nonempty monochrome image, received {image.shape} {image.dtype}"
            )
        if (
            image is not None
            and read_ahead
            and config.CAMERA_READ_AHEAD
            and camera.read_ahead
        ):
            if self._reader is None:
                self._reader = ThreadPoolExecutor(1, thread_name_prefix="camera-read")
            self._read_ahead = self._reader.submit(camera.read)
        return image

    def _is_connected(self) -> bool:
        self.stop_read_ahead()
        try:
            return self.camera is not None and self.camera.is_connected()
        except Exception:
            log.exception("Error checking the camera connection")
            return False


@dataclass
class SnapshotRequest:
    path_without_ending: Path
    fmt: SnapshotFormat
    frames: int | None  # None: average until ``until`` (perf_counter time)
    overwrite: Overwrite
    until: float = 0.0
    label: str = ""  # that of the request: the user may type the next one meanwhile
    average: FrameAccumulator = field(init=False)

    def __post_init__(self) -> None:
        self.average = FrameAccumulator(self.frames)


@dataclass
class FrameCapture:
    """Averages the next ``frames`` frames for a measurement and can save them as a TIFF.

    Independent of snapshots. The result arrives through
    ``AppSignals.frame_capture_finished`` after the file is written.
    """

    frames: int
    path_without_ending: Path | None = None  # None = don't save an image
    average: FrameAccumulator = field(init=False)

    def __post_init__(self) -> None:
        self.average = FrameAccumulator(self.frames)


@dataclass(frozen=True)
class FrameCaptureResult:
    request: FrameCapture
    frame: np.ndarray | None  # averaged and oriented, like the analyzed image
    raw_peak: np.ndarray | None  # per-pixel maximum of the raw frames
    scale: PowerScale
    background_subtracted: bool  # for all averaged frames
    path: Path | None = None  # saved TIFF
    error: str = ""
    controls: dict[str, float] | None = None


@dataclass
class BackgroundRequest:
    camera: Camera
    until: float
    # camera settings at the start; the capture fails if they change meanwhile
    conditions: dict[str, float | str] = field(default_factory=dict)
    rolling: RollingAverage = field(default_factory=RollingAverage)
    average: FrameAccumulator = field(default_factory=FrameAccumulator)

    def cancel(self) -> None:
        self.rolling.reset()
        self.average.cancel()


@dataclass(frozen=True)
class FrameInfo:
    captured: float
    sequence: int
    shape: tuple[int, ...]
    dtype: str
    minimum: float | None
    maximum: float
    clipped: int
    rotation: int
    mirror: bool
    averaged: int
    image_shape: tuple[int, ...]
    clipped_window: bool
    controls: tuple[tuple[str, float], ...]
    failed: tuple[str, ...]


def averaging_bytes(
    pixels: int, dtype: np.dtype, lengths: tuple[int, int, int], *, corrected: bool
) -> int:
    """Upper bound for live histories and sums, allowing the ROI to grow to full frame."""
    camera, metrics, fit = lengths
    processed = np.dtype(np.float32) if corrected or camera > 1 else dtype
    return sum(
        pixels
        * (count * kind.itemsize + RollingAverage.sum_dtype(kind, count).itemsize)
        for count, kind in ((camera, dtype), (metrics, processed), (fit, processed))
        if count > 1
    )


class AcquisitionLoop:
    """Camera thread: read -> background -> orient -> average -> color map -> hand over."""

    def __init__(
        self,
        settings: Settings,
        shared: SharedData,
        signals: AppSignals,
        fit: Callable[[FitJob], FitResult | None] | None = None,
    ):
        """``fit`` fits saved images (``FitLoop.fit``); None: they are saved without."""
        self.settings = settings
        self.shared = shared
        self.signals = signals
        self._fit_saved_image = fit
        self.camera = CameraHandler(signals)
        self.recorder = VideoRecorder(on_finished=self._on_recording_finished)
        self._save_executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="snapshot-save"
        )
        self._restored_camera: Camera | None = None  # see controls_restored
        self._restore_deadline = 0.0  # time.monotonic()
        self._reconnect_requested = True
        self._connect_failures = 0  # failed tries in a row; retries slow down
        self._next_connect_try = 0.0  # time.monotonic()
        self._next_minimized_check = 0.0  # time.monotonic()
        self._shown_message: tuple[str, str] | None = None  # no-camera image text
        self._display_rgb: np.ndarray | None = None  # last colored image
        self._last_connected_source = ""
        self._requested_controls: dict[str, float] = {}  # accepted by the camera
        self._applied_controls: dict[str, float] = {}
        self._verified_controls: set[str] = set()
        # name -> (value, perf_counter time of the next try) after a failed write
        self._failed_controls: dict[str, tuple[float, float]] = {}
        self._exposure_changes = 0  # counted, so Metrics knows which samples are newer
        self._peak_lock = threading.Lock()
        self._peak_hold: float | None = None
        self._background: np.ndarray | None = None
        self._background_conditions: dict[str, float | str] = {}
        self._background_rejected = False
        self._camera_average = RollingAverage()
        self._analysis_average = RollingAverage()  # of the fit region only
        self._fit_region: tuple[int, int, int, int] | None = None
        self._metrics_average = RollingAverage()
        self._metrics_average_length: int | None = None
        self._profile_averages: dict[str, tuple[int, RollingAverage]] = {}
        self._profile_scope: _ProfileScope | None = None
        self._background_request: BackgroundRequest | None = None
        self._snapshot_request: SnapshotRequest | None = None
        self.recording_signature: tuple[object, ...] | None = None
        self._measurement_state = 0
        self._settling = 0
        self._hold_controls_until = 0.0  # time.perf_counter()
        self._sequence = 0
        # Count on the camera thread so even events between saved samples survive.
        self._clipped_frames = 0
        self._background_rejections = 0
        self._interruptions = 0
        self.frame_info: FrameInfo | None = None
        #: the last camera frame before the dead pixel correction (unoriented)
        self.last_raw: np.ndarray | None = None
        self.intervals: tuple[float, ...] = ()
        self._intervals: deque[float] = deque(maxlen=120)
        # time spent inside camera.read() per frame: shows whether the camera or the
        # processing limits the frame rate (diagnostics)
        self.read_waits: tuple[float, ...] = ()
        self._read_waits: deque[float] = deque(maxlen=120)
        #: per frame read ahead: it had arrived before the loop asked for it
        self.frames_waiting: tuple[bool, ...] = ()
        self._frames_waiting: deque[bool] = deque(maxlen=120)
        self._last_read: float | None = None
        self._max_fps = 0
        self._cap_waited = False
        self._frame_rate_capped = False
        self._background_problem = ""
        self._clipped_until = 0

        self._overlay_failed = False
        self._frame_capture: FrameCapture | None = None
        self._diff_capture: FrameAccumulator | None = None
        self._diff_until = 0.0  # end of a timed diff reference (perf_counter)
        self._saturation_notified = False
        # start time, peak %, limit, below the limit since (None: still above)
        self._power_episode: tuple[float, float, float, float | None] | None = None
        self._fps_counter = 0
        self._fps_clock = time.perf_counter()
        self._fps: float | None = None
        self._last_status_time = float("-inf")
        self._last_status: Status | None = None
        self._last_fit_submit = float("-inf")
        self._last_fit_key: tuple[object, ...] | None = None
        self._contours: tuple[tuple[np.ndarray, ...], ...] = ()
        self._contour_levels: tuple[tuple[float, float], ...] = ()  # (fraction, value)
        self._contours_scope: tuple[object, ...] | None = None  # what they belong to
        self._contours_due = 0.0  # time.perf_counter() of the next ones
        self._camera_average_length: int | None = None
        self._analysis_scope: _AnalysisScope | None = None
        self._fit_scope: tuple[object, ...] | None = None
        self._corrected_pixels: tuple[tuple[int, int], ...] = ()
        rim, dashes = config.FIT_ELLIPSE_COLORS
        self._fit_colors = (parse_color_to_rgb(rim), parse_color_to_rgb(dashes))
        self.reset_display()

    # --- requests from the GUI thread ---

    def reset_peak_hold(self) -> None:
        """Reset the highest signal bar reading for this camera session."""
        with self._peak_lock:
            self._peak_hold = None

    @property
    def averaging_capture(self) -> bool:
        """Hold automatic exposure while collecting a fixed-condition image."""
        return any(
            request is not None
            for request in (
                self._snapshot_request,
                self._frame_capture,
                self._background_request,
                self._diff_capture,
            )
        )

    def request_reconnect(self) -> None:
        self._reconnect_requested = True

    def controls_restored(self, camera: Camera) -> None:
        """The settings hold the exposure and gain for ``camera``: measure from now on.

        Needed after each connection with ``Settings.wait_for_controls``.
        """
        self._restored_camera = camera

    def request_snapshot(
        self,
        path_without_ending: Path,
        fmt: SnapshotFormat,
        frames: int,
        overwrite: Overwrite,
        *,
        seconds: float | None = None,
    ) -> None:
        """Average the next ``frames`` frames, or with ``seconds`` all frames that
        arrive within that time (at least one), and save them."""
        if isinstance(self.camera.camera, FileCamera):
            frames, seconds = 1, None
        if seconds is None:
            request = SnapshotRequest(
                path_without_ending, fmt, max(1, frames), overwrite
            )
        else:
            until = time.perf_counter() + max(0.0, float(seconds))
            request = SnapshotRequest(path_without_ending, fmt, None, overwrite, until)
        request.label = self.settings.label
        self._snapshot_request = request

    def request_frame_capture(
        self, frames: int, path_without_ending: Path | None = None
    ) -> FrameCapture:
        """Average the next ``frames`` frames; with a path also save them as TIFF."""
        request = FrameCapture(max(1, frames), path_without_ending)
        self._frame_capture = request
        return request

    def cancel_frame_capture(self) -> None:
        self._frame_capture = None

    def request_diff_reference(
        self, frames: int, *, seconds: float | None = None
    ) -> bool:
        """Start averaging a reference if a camera is supplying frames.

        With ``seconds``: all frames that arrive within that time (at least one).
        """
        if self.shared.diff_frame.get() is None or self._diff_capture is not None:
            return False
        offline = isinstance(self.camera.camera, FileCamera)
        timed = seconds is not None and not offline
        self._diff_capture = FrameAccumulator(
            None if timed else 1 if offline else max(1, frames)
        )
        self._diff_until = time.perf_counter() + max(0.0, seconds or 0.0)
        return True

    def request_background(self, seconds: float) -> BackgroundRequest | None:
        """Start collecting a background for the current camera."""
        camera = self.camera.camera
        if camera is None or isinstance(camera, FileCamera):
            return None
        if self._failed_controls:
            log.log(PROBLEM, "Cannot take background: camera controls unconfirmed")
            return None
        request = BackgroundRequest(
            camera,
            time.perf_counter() + max(0.0, float(seconds)),
            self._control_conditions(camera),
        )
        self._background_request = request
        return request

    def background_status(self) -> tuple[str, tuple[str, ...]]:
        """Return the correction summary and warnings for unchecked controls."""
        camera = self.camera.camera
        if camera is None or not self.shared.background_subtracted.get():
            return "Background subtraction off", ()
        if isinstance(camera, FileCamera):
            return "Recorded background correction in use", ()
        details = []
        unchecked = []
        stored = self._background_conditions
        current = self._control_conditions(camera)
        for key, unit in (
            ("exposure", camera.exposure_unit),
            ("gain", camera.gain_unit),
        ):
            if unit is None:
                continue
            value = current.get(key)
            if (
                not isinstance(stored.get(key), (int, float))
                or not isinstance(value, (int, float))
                or stored.get(f"{key}_unit") is None
            ):
                unchecked.append(key)
            else:
                details.append(f"{key} {value:g} {unit}")
        title = "Background subtracted" + (
            " — " + ", ".join(details) if details else ""
        )
        if unchecked:
            controls = " and ".join(unchecked)
            return title, (
                f"Set {controls} and retake the background to verify the match",
            )
        return title, ()

    def background_exists(self) -> bool:
        camera = self.camera.camera
        return camera is not None and background_path(camera).exists()

    @property
    def fps(self):
        if self._fps is None:
            intervals = tuple(self._intervals)
            if intervals and sum(intervals) > 0:
                return len(intervals) / sum(intervals)
        return self._fps

    @property
    def fps_limit(self) -> str:
        """What held back the latest live frames."""
        if self._frame_rate_capped:
            return f"Camera → Max framerate ({self._max_fps:g} FPS)"
        return frame_rate_limit(self._intervals, self._read_waits, self._frames_waiting)

    def shutdown(self) -> None:
        self.recorder.stop()
        self._save_executor.shutdown(wait=True)
        self.camera.disconnect()

    # --- the loop ---

    def step(self) -> None:
        settings = self.settings
        if settings.window_minimized and not (
            settings.capture_active
            or settings.metrics_in_background
            or self.recorder.is_recording
        ):
            self.camera.reset_run_reminder()
            self._reset_frame_timing()
            self._last_read = None
            self._clear_metrics_frame()
            self.camera.forget_read_failures()  # not reading is no camera failure
            now = time.monotonic()
            if now >= self._next_minimized_check:
                # still notice a lost camera and reconnect it, but rarely
                self._next_minimized_check = now + config.MINIMIZED_CONNECTION_CHECK_S
                if self._reconnect_requested or not self.camera.check_connection():
                    self._connect_if_needed()
            time.sleep(config.MINIMIZED_SLEEP_S)
            return

        if not self._connect_if_needed():
            time.sleep(0.1)
            return

        camera = self.camera.camera
        offline = camera if isinstance(camera, FileCamera) else None
        max_fps = settings.camera_max_fps if offline is None else 0
        if max_fps != self._max_fps:
            if max_fps:
                # A prefetched frame would already be old after the deliberate wait.
                self.camera.stop_read_ahead()
            self._max_fps = max_fps
            self._reset_frame_timing()
        if max_fps and self._last_read is not None:
            wait = self._last_read + 1 / max_fps - time.perf_counter()
            if wait > 0:
                self._cap_waited = True
                # Check for source, settings and shutdown changes during long waits.
                time.sleep(min(wait, 0.02))
                return

        self.camera.run_self_correction_if_due()
        camera = self.camera.camera
        # looked up first: an exposure set just before the answer is applied below
        restoring = self._restoring_controls(camera)
        if camera is not None:
            self._apply_camera_controls(camera)
        read_started = time.perf_counter()
        raw = self.camera.read(read_ahead=not max_fps)
        captured_at = time.perf_counter()
        acquired_at = time.time()
        if raw is None or camera is None:
            if not self.camera.connected:
                self._stop_camera_recording()
            time.sleep(0.005)  # don't spin at 100 % CPU while a camera sends nothing
            return
        if offline is None or offline.fresh:
            self._sequence += 1
        if offline is None:
            self.camera.track_run_reminder()
        scale = PowerScale(camera.zero_level, camera.full_scale)
        raw_max = float(raw.max())
        max_percent = float(scale.to_percent(raw_max))
        # the same unprocessed frame as the signal bar; counting only when needed
        clipped = (
            int(np.count_nonzero(raw >= camera.full_scale))
            if raw_max >= camera.full_scale
            else 0
        )
        self._track_power(
            max_percent,
            camera.max_power_allowed_percent,
            enabled=camera.power_warning_enabled,
            messages=camera.power_messages_enabled,
        )
        if offline is None:
            if clipped:
                self._clipped_frames += 1
            if self._last_read is not None:
                period = captured_at - self._last_read
                intentional_wait = 1 / max_fps if self._cap_waited and max_fps else 0.0
                if period > camera.warn_after_no_frames_s + intentional_wait:
                    self._interruptions += 1
                self._intervals.append(period)
                self._read_waits.append(captured_at - read_started)
                if self.camera.frame_was_waiting is not None:
                    self._frames_waiting.append(self.camera.frame_was_waiting)
            self._last_read = captured_at
            self._frame_rate_capped = self._cap_waited
            self._cap_waited = False
        if restoring:
            return
        if self._settling:
            self._settling -= 1
            return
        self._hold_controls_until = 0.0
        minimum = None
        if settings.diagnostics_visible:
            minimum = float(raw.min())
            self.intervals = tuple(self._intervals)
            self.read_waits = tuple(self._read_waits)
            self.frames_waiting = tuple(self._frames_waiting)
        self.shared.power_scale.set(scale)
        if offline is None:
            self.last_raw = raw  # before the correction, for its preview
            pixels = camera.dead_pixels if settings.correct_dead_pixels else ()
            if pixels != self._corrected_pixels:
                self._corrected_pixels = pixels
                self._measurement_state += 1
                self._camera_average_length = None
                self._profile_averages.clear()
            raw = _replace_dead_pixels(raw, pixels)
        camera_average_frames = 1 if offline else settings.camera_average_frames
        metrics_count = 1 if offline else settings.metrics_average_frames
        fit_count = 1 if offline else settings.analysis_average_frames
        lengths = (camera_average_frames, metrics_count, fit_count)
        if (
            max(lengths) > 1
            and averaging_bytes(
                raw.size,
                raw.dtype,
                lengths,
                corrected=settings.subtract_background
                or settings.two_photon_correction,
            )
            > config.RECORDING_AVERAGE_BYTES
        ):
            # Settings restored before the first frame or a new camera resolution.
            self.signals.averaging_over_budget.emit(lengths)
            return
        if camera_average_frames != self._camera_average_length:
            self._camera_average.reset()
            self._analysis_average.reset()
            self._metrics_average.reset()
            self._camera_average_length = camera_average_frames
            self._clipped_until = 0
        averaged = self._camera_average.add(raw, camera_average_frames, fractional=True)
        rotation, mirror = settings.rotation_deg, settings.mirror
        two_photon = settings.two_photon_correction
        if offline is not None:
            # The stored planes are already oriented and camera-averaged.
            rotation, mirror = offline.rotation, offline.mirrored
            oriented_raw = raw
            corrected = offline.corrected if offline.use_corrected else None
            background_id = id(corrected)
        else:
            background = self._valid_background(averaged)
            background_id = id(background)
            self._collect_background_frame(raw, camera_average_frames)
            oriented_raw = orient(averaged, rotation, mirror)
            corrected = (
                orient(
                    np.subtract(averaged, background, dtype=np.float32),
                    rotation,
                    mirror,
                )
                if background is not None
                else None
            )
        display_frame = corrected if corrected is not None else oriented_raw
        subtracted = corrected is not None
        self.shared.background_subtracted.set(subtracted)
        analysis_scope = (rotation, mirror, background_id, two_photon)
        if analysis_scope != self._analysis_scope:
            self._analysis_average.reset()
            self._metrics_average.reset()
            self._analysis_scope = analysis_scope
        # Invalidate before any capture can attach a result from a different crop.
        # Compare the actual ROI too: two crops can have the same padded fit bounds.
        roi_rect = settings.roi_rect if settings.use_roi else None
        roi_bounds = _roi_bounds(display_frame, roi_rect)
        fit_scope = (
            analysis_scope,
            self._measurement_state,
            camera_average_frames,
            settings.analysis_average_frames,
            roi_bounds,
            display_frame.shape,
            raw.dtype,
            scale.zero_level,
            scale.full_scale,
        )
        if fit_scope != self._fit_scope or (offline is not None and offline.fresh):
            self._fit_scope = fit_scope
            self.shared.invalidate_fit()
            self.shared.beam_sizes.set(None)
            self._analysis_average.reset()
            self._last_fit_submit = float("-inf")
        diff_frame = DiffFrame(
            oriented_raw,
            display_frame if subtracted else None,
            {
                "camera": camera.description,
                "rotation_deg": rotation,
                "mirror": mirror,
                "power_zero_level": scale.zero_level,
                "power_full_scale": scale.full_scale,
                **self._control_conditions(camera),
            },
        )
        if clipped:
            self._clipped_until = self._sequence + camera_average_frames
        self.frame_info = FrameInfo(
            captured_at,
            self._sequence,
            raw.shape,
            str(raw.dtype),
            minimum,
            raw_max,
            clipped,
            rotation,
            mirror,
            max(1, self._camera_average.buffered_frames),
            oriented_raw.shape,
            self._sequence < self._clipped_until,
            tuple(self._applied_controls.items()),
            tuple(self._failed_controls),
        )
        self.shared.diff_frame.set(diff_frame)
        scope = (
            self._measurement_state,
            raw.dtype,
            camera_average_frames,
            analysis_scope,
            scale.zero_level,
            scale.full_scale,
        )
        if self._diff_capture is not None:
            self._collect_diff_reference(self._diff_capture, diff_frame, scope)
        self._collect_snapshot_frame(oriented_raw, corrected, settings, scope)
        self._collect_capture_frame(
            oriented_raw, corrected, settings, scope, raw, rotation, mirror
        )
        camera_signal = display_frame
        if two_photon:
            display_frame = linearize_two_photon(display_frame, scale, subtracted)
        fit_region = self._average_fit_region(display_frame, fit_count)
        self.shared.analysis_frame.set(display_frame)
        if (
            settings.metrics_history_active
            or settings.stability_enabled
            or settings.alignment_shown
            or settings.visible_size_readouts
        ):
            count = metrics_count
            if count != self._metrics_average_length:
                self._metrics_average.reset()
                self._metrics_average_length = count
            metrics_frame = self._metrics_average.add(display_frame, count)
            metadata: MetricSample = {
                "sequence": self._sequence,
                "acquired_at": acquired_at,
                "frame_max_percent": max_percent,
                "measurement_state": self._measurement_state,
                "exposure_changes": self._exposure_changes,
                # NaN unless the signal is proportional to it
                "exposure_time": (
                    self._exposure_time(camera)
                    if subtracted and not two_photon and not offline
                    else np.nan
                ),
                "clipped": float(self.frame_info.clipped_window),
                "background_subtracted": float(subtracted),
                "clipped_frames": self._clipped_frames if not offline else np.nan,
                "background_rejections": self._background_rejections
                if not offline
                else np.nan,
                "interruptions": self._interruptions if not offline else np.nan,
                "fps": np.nan if self._fps is None else self._fps,
            }
            if self._fps is not None:
                metadata["fps"] = self._fps
            if offline:
                metadata["file_frame"] = offline.index + 1
            metadata["captured_at"] = captured_at
            self.shared.metrics_frame.set((captured_at, metrics_frame, metadata))
        else:
            self._clear_metrics_frame()
        self.shared.display_frame.set(display_frame)
        if fit_region is not None and not (
            offline is not None and self._keep_offline_fit()
        ):
            self._submit_fit_job(
                display_frame, fit_region, source=(self._sequence, captured_at)
            )
        self._collect_profiles(
            display_frame, analysis_scope, single=offline is not None
        )

        self._track_power_peak(max_percent)
        bounds = roi_bounds
        height, width = display_frame.shape
        if bounds is None or bounds == (0, 0, width, height):
            roi = display_frame
            power_roi = camera_signal
        else:
            x1, y1, x2, y2 = bounds
            roi = display_frame[y1:y2, x1:x2]
            power_roi = camera_signal[y1:y2, x1:x2] if two_photon else roi
        now = time.perf_counter()
        status_due = now - self._last_status_time >= config.STATUS_UPDATE_PERIOD_S
        mode = settings.colormap_mode
        image_range = None
        shown = settings.image_shown and not self.shared.display_rgb.unread(
            self._display_rgb
        )
        recording = self.recorder.is_recording
        needs_rgb = shown or (recording and self.recorder.needs_color)
        if status_due or (needs_rgb and mode == ColormapMode.RELATIVE):
            image_range = float(display_frame.min()), float(display_frame.max())
        limits = None
        if status_due or needs_rgb:
            limits = colormap_limits(
                display_frame,
                mode,
                scale,
                subtracted,
                settings.colormap_custom_percent,
                image_range=image_range,
                digital_gain=settings.digital_gain,
            )
        colormap = settings.colormap
        rgb = (
            apply_colormap(display_frame, limits, colormap, settings.colormap_log)
            if needs_rgb and limits is not None
            else None
        )
        signature = (
            camera.calibration_key,
            self._measurement_state,
            rotation,
            mirror,
            scale.zero_level,
            scale.full_scale,
            oriented_raw.shape,
            oriented_raw.dtype,
            raw.dtype,
            camera_average_frames,
        )
        self.recording_signature = signature
        if recording:
            self.recorder.add(
                oriented_raw, rgb, signature=signature, captured_at=captured_at
            )
        if shown and rgb is not None:
            saturation_raw = float(scale.to_raw(settings.saturation_percent))
            annotations = ImageAnnotations(
                peak_xy=self._crosshair_peak(power_roi, bounds, settings),
                contours=self._beam_contours(display_frame, bounds),
                saturated=(
                    (
                        raw >= saturation_raw
                        if offline
                        else orient(raw >= saturation_raw, rotation, mirror)
                    )
                    if settings.highlight_saturated and raw_max >= saturation_raw
                    else None
                ),
            )
            self.shared.annotations.set(annotations)
            if annotations.saturated is not None:
                rgb[annotations.saturated] = config.SATURATED_COLOR
            # drawn pixels per camera pixel: lines are one drawn pixel wide or more
            shown_side = min(_shape_on_screen(rgb, settings))
            zoom = 2 if shown_side < settings.half_pixel_lines_below_px else 1
            if zoom > 1:  # several times faster than np.repeat
                rgb = cv2.resize(
                    rgb, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_NEAREST
                )
            self._draw_overlays(
                rgb,
                annotations,
                settings,
                self.shared.beam_sizes.get() or {},
                self.shared.fit_result.get(),
                zoom,
            )
            if camera.is_simulated:
                draw_text_box_multiline(
                    rgb, config.SIMULATED_TEXT, origin=(12, 16), pad=6
                )
            self.shared.display_rgb.set(rgb)
            self._display_rgb = rgb

        if offline:
            offline.fresh = False
            self._fps = offline.fps if offline.recording else None
            # Re-render for ROI and fit edits, without recording duplicate samples.
            time.sleep(
                min(0.01, 0.1 / (offline.fps * offline.speed))
                if offline.playing
                else 0.05
            )
        else:
            self._count_fps()
        if status_due and image_range is not None and limits is not None:
            self._emit_status(
                now,
                max_percent,
                image_range,
                scale,
                subtracted,
                roi,
                roi is display_frame,
                roi_rect,
                color_limits=limits,
                colormap=colormap,
                two_photon=two_photon,
                power_roi=power_roi,
                clipped_pixels=(clipped, raw.size),
                frame_height=display_frame.shape[0],
            )

    def reset_display(self, title: str = "", detail: str = "") -> None:
        """Forget everything that belongs to the previous camera or connection.

        ``title`` and ``detail`` are written on the image shown until frames arrive.
        """
        self._stop_camera_recording()
        if not title:
            title, detail = _no_camera_message(self.settings.source, False)
        self._shown_message = (title, detail)
        self._contours_scope = None
        self._contour_levels = ()
        self._background = None
        self._background_conditions = {}
        self._background_rejected = False
        self._camera_average.reset()
        self.frame_info = None
        self._reset_frame_timing()
        self._last_read = None
        self._background_problem = ""
        self._camera_average_length = None
        self._analysis_average.reset()
        self._analysis_scope = None
        self._fit_scope = None
        self._corrected_pixels = ()
        self._clear_metrics_frame()
        self._saturation_notified = False
        self._peak_hold = None
        self.shared.display_rgb.set(no_camera_image(title, detail))
        self.shared.analysis_frame.set(None)
        self.shared.beam_sizes.set(None)
        self.shared.display_frame.set(None)
        self.shared.diff_frame.set(None)
        self.shared.profiles.set(None)
        self._profile_averages.clear()
        self.shared.invalidate_fit()
        self._power_episode = None
        self._last_status = None
        request = self._background_request
        if self._snapshot_request is not None or request is not None:
            log.log(PROBLEM, "Snapshot/background cancelled: the camera changed")
        if self._snapshot_request is not None:
            self._snapshot_request = None
            self.signals.action_finished.emit("snapshot")
        if request is not None:
            self._background_request = None
            request.cancel()
            self.signals.background_finished.emit(request, False)
        capture = self._frame_capture
        if capture is not None:
            self._frame_capture = None
            capture.average.cancel()
            self.signals.frame_capture_finished.emit(
                FrameCaptureResult(
                    capture, None, None, PowerScale(0, 1), False,
                    error="the camera changed",
                )
            )  # fmt: skip
        if self._diff_capture is not None:
            self._diff_capture = None
            self.signals.diff_reference_finished.emit(None, "The camera changed.")

    # --- helpers ---

    def _stop_camera_recording(self) -> None:
        self.recording_signature = None
        if self.recorder.is_recording:
            self.recorder.stop(wait=False)
            log.warning("Recording stopped: camera disconnected or changed")

    def _valid_background(self, raw: np.ndarray) -> np.ndarray | None:
        if not self.settings.subtract_background:
            self._background_rejected = False
            return None
        if self._background_rejected or self._failed_controls:
            return None
        camera = self.camera.camera
        if camera is None:
            return None
        problem = self._load_background(camera) if self._background is None else None
        background = self._background
        if problem is None and background is not None:
            if background.shape != raw.shape:
                problem = (
                    "The background has a different size than the image. Retake it"
                )
                self._background = None
            else:
                current = self._control_conditions(camera)
                problem = _conditions_mismatch(self._background_conditions, current)
                # Legacy backgrounds may store requested values. Units still apply.
                if problem and not _conditions_mismatch(
                    self._background_conditions, {**current, **self._requested_controls}
                ):
                    problem = None
        if problem:
            log.log(PROBLEM, f"{problem}")
            self._background_problem = problem
            self._background_rejections += 1
            self._background_rejected = True
            self.signals.background_switched_off.emit()
            return None
        self._background_problem = ""
        return self._background

    def _load_background(self, camera: Camera) -> str | None:
        """Load this camera's saved background; the problem if there is none."""
        try:
            loaded = read_background(camera)
        except (OSError, ValueError) as error:
            return f"Could not read the background ({error}). Retake it"
        if loaded is None:
            return "Take a background first"
        self._background, self._background_conditions = loaded
        return None

    def _collect_background_frame(
        self, raw: np.ndarray, camera_average_frames: int
    ) -> None:
        request = self._background_request
        if request is None:
            return
        # Keep a separate rolling window so pre-request light cannot enter the background.
        frame = request.rolling.add(raw, camera_average_frames, fractional=True)
        average = request.average
        scope = (self._measurement_state, raw.dtype, camera_average_frames)
        if not average.add(frame, scope, last=time.perf_counter() >= request.until):
            self._background_request = None
            request.rolling.reset()
            log.log(
                PROBLEM, "Background cancelled: frame format or camera settings changed"
            )
            self.signals.background_finished.emit(request, False)
            return
        if not average.complete:
            return
        self._background_request = None
        request.rolling.reset()
        camera = request.camera
        conditions = request.conditions
        changed = _conditions_mismatch(conditions, self._control_conditions(camera))
        if changed is not None:
            request.cancel()
            log.log(
                PROBLEM,
                "Background not saved: the camera settings changed "
                "during the capture. Take it again",
            )
            self.signals.background_finished.emit(request, False)
            return

        def job():
            saved = False
            try:
                mean, _ = average.finish()
                background = save_background_image(mean, camera, conditions)
                if self.camera.camera is camera:
                    self._background = background
                    self._background_conditions = dict(conditions)
                    self._background_rejected = False
                    self._background_problem = ""
                saved = True
                log.info("Saved background")
            except Exception:
                log.exception("Error saving the background")
            finally:
                self.signals.background_finished.emit(request, saved)

        self._save_executor.submit(job)

    def _collect_snapshot_frame(
        self,
        oriented_raw: np.ndarray,
        minus_bg: np.ndarray | None,
        settings: Settings,
        scope: tuple[object, ...],
    ) -> None:
        request = self._snapshot_request
        if request is None:
            return
        average = request.average
        if not average.add(
            oriented_raw,
            scope,
            corrected=minus_bg,
            clipped=self.frame_info is not None and self.frame_info.clipped_window,
            last=request.frames is None and time.perf_counter() >= request.until,
        ):
            self._snapshot_request = None
            log.log(PROBLEM, "Snapshot cancelled: measurement settings changed")
            self.signals.action_finished.emit("snapshot")
            return
        if not average.complete:
            return
        self._snapshot_request = None
        scale = self.shared.power_scale.get()
        info = self.snapshot_info(clipped=average.clipped)
        info.setdefault("averaged_frames", average.count)
        info["label"] = request.label
        two_photon = settings.two_photon_correction
        info["digital_gain"] = settings.digital_gain
        info["two_photon_correction"] = two_photon
        color_image = self._saved_image_function(settings, scale, info)

        def job():
            try:
                raw, minus = average.finish()
                shown = minus if minus is not None else raw
                if two_photon:
                    shown = linearize_two_photon(shown, scale, minus is not None)
                path = save_snapshot(
                    request.path_without_ending,
                    request.fmt,
                    color_image(shown, minus is not None, raw),
                    raw,
                    minus,
                    info,
                    request.overwrite,
                    shown,
                )
                self.signals.print_html.emit(saved_path_html(path))
            except Exception:
                log.exception("Error saving the snapshot")
            finally:
                self.signals.action_finished.emit("snapshot")

        self._save_executor.submit(job)

    def _saved_image_function(
        self, settings: Settings, scale: PowerScale, info: dict[str, object]
    ) -> Callable[[np.ndarray, bool, np.ndarray], np.ndarray]:
        """Measures and colors a saved image with the settings of now (save thread).

        The returned function takes the image, whether its background is subtracted, and
        the raw image. It replaces the fit and its quality flags in ``info``, which come
        from the live image, with those of the saved image, and returns the color image.
        """
        settings = copy.copy(settings)  # they may change before the image is saved
        settings.visible_shape = None  # line widths for the whole image
        settings.window_minimized = False  # the overlays still belong on the image
        mode = settings.colormap_mode
        custom = settings.colormap_custom_percent
        gain = settings.digital_gain
        colormap, log_colors = settings.colormap, settings.colormap_log
        annotated = settings.annotate_color_image
        roi = settings.roi_rect if settings.use_roi else None
        pixel_size_um = settings.pixel_size_um
        live_sizes = self.shared.beam_sizes.get() or {}
        requested = settings.visible_size_readouts | {
            key for key in ("d80", "d4s_average") if f"{key}_px" in live_sizes
        }
        hidden = settings.hidden_annotations

        def color(shown: np.ndarray, subtracted: bool, raw: np.ndarray) -> np.ndarray:
            fit, sizes = self._measure_saved_image(
                shown, subtracted, settings, scale, requested, info
            )
            limits = colormap_limits(
                shown, mode, scale, subtracted, custom, digital_gain=gain
            )
            rgb = apply_colormap(shown, limits, colormap, log_colors)
            if not annotated:
                return rgb
            bounds = _roi_bounds(shown, roi)
            region = shown
            if bounds is not None:
                x0, y0, x1, y1 = bounds
                region = shown[y0:y1, x0:x1]
            contour_percents: list[tuple[float, float]] = []
            if "overlays" not in hidden:
                if settings.highlight_saturated:
                    limit = float(scale.to_raw(settings.saturation_percent))
                    rgb[raw >= limit] = config.SATURATED_COLOR
                contours, levels = _region_contours(shown, bounds, settings)
                annotations = ImageAnnotations(
                    peak_xy=self._crosshair_peak(region, bounds, settings),
                    contours=contours,
                )
                contour_percents = [
                    (fraction, float(scale.to_percent(level, subtracted)))
                    for fraction, level in levels
                ]
                rgb, zoom = enlarged(rgb)
                rgb = np.ascontiguousarray(rgb)  # for OpenCV
                self._draw_overlays(rgb, annotations, settings, sizes, fit, zoom)
            low, high = (float(v) for v in scale.to_percent(limits, subtracted))
            fit_text = (
                fit_line(fit, pixel_size_um, scale, subtracted, shown.shape[0], hidden)
                if fit is not None
                else ""
            )
            return annotate_image(
                rgb,
                scale.to_percent(region, subtracted),
                (low, high),
                colormap,
                log_colors,
                detail_lines(info, fit_text, sizes, shown.shape[:2], hidden),
                hidden,
                contour_percents,
            )

        return color

    def _measure_saved_image(
        self,
        shown: np.ndarray,
        subtracted: bool,
        settings: Settings,
        scale: PowerScale,
        requested: Collection[str],
        info: dict[str, object],
    ) -> tuple[FitResult | None, dict[str, float]]:
        """Fit and beam sizes of a saved image, also written to its ``info``."""
        rect = settings.roi_rect if settings.use_roi else None
        bounds = _roi_bounds(shown, rect)
        sizes: dict[str, float] = {}
        if bounds is not None:
            x0, y0, x1, y1 = bounds
            sizes = _measure_beam_sizes(
                shown[y0:y1, x0:x1].astype(np.float32),
                requested,
                settings.pixel_size_um,
                (x0, y0),
            )
        flags = info["quality_flags"]
        assert isinstance(flags, dict)
        for name in ("Gaussian", "D4σ", "D80"):
            flags.pop(name, None)
        info.pop("fit", None)
        fit = None
        if settings.fit_enabled and self._fit_saved_image is not None:
            problems = ["No fit of the saved image — check ROI"]
            job = None
            region = _fit_region_bounds(shown, settings)
            if region is not None:
                x0, y0, x1, y1 = region
                crop = shown[y0:y1, x0:x1], x0, y0
                job = _make_fit_job(shown.shape, crop, settings, scale, subtracted)
            if job is not None:
                try:
                    fit = self._fit_saved_image(job)
                except Exception:  # the image is still worth saving
                    log.exception("Error fitting the saved image")
                if fit is not None and not all(math.isfinite(v) for v in fit):
                    fit = None
                if fit is not None:
                    limits = _near_fit_limits(job, fit)
                    problems = _fit_problems(fit, limits, bounds, settings)
                    info["fit"] = _fit_info(fit, settings.pixel_size_um)
            if problems:
                flags["Gaussian"] = problems
        flags.update(_size_flags(sizes))
        return fit, sizes

    def _collect_capture_frame(
        self,
        oriented_raw: np.ndarray,
        minus_bg: np.ndarray | None,
        settings: Settings,
        scope: tuple[object, ...],
        raw_input: np.ndarray,
        rotation: int,
        mirror: bool,
    ) -> None:
        request = self._frame_capture
        if request is None:
            return
        scale = self.shared.power_scale.get()
        average = request.average
        if not average.add(
            oriented_raw,
            scope,
            corrected=minus_bg,
            peak_input=raw_input,
            history=self._camera_average,
            clipped=self.frame_info is not None and self.frame_info.clipped_window,
        ):
            self._frame_capture = None
            self.signals.frame_capture_finished.emit(
                FrameCaptureResult(
                    request,
                    None,
                    None,
                    scale,
                    False,
                    error="measurement settings changed",
                )
            )
            return
        if not average.complete:
            return
        self._frame_capture = None
        request.average = FrameAccumulator(request.frames)
        controls = self._applied_controls.copy()
        two_photon = settings.two_photon_correction
        info = self.snapshot_info(clipped=average.clipped)
        info.setdefault("averaged_frames", average.count)
        info["digital_gain"] = settings.digital_gain
        info["two_photon_correction"] = two_photon
        color_image = self._saved_image_function(settings, scale, info)

        def job(request: FrameCapture = request):
            subtracted = average.corrected is not None
            try:
                raw, minus = average.finish()
                shown = minus if minus is not None else raw
                if two_photon:
                    shown = linearize_two_photon(shown, scale, subtracted)
                assert average.peak is not None
                peak = orient(average.peak, rotation, mirror)
            except Exception as e:  # noqa: BLE001
                result = FrameCaptureResult(
                    request, None, None, scale, False, error=str(e)
                )
            else:
                path, error = None, ""
                if request.path_without_ending is not None:
                    try:
                        path = save_snapshot(
                            request.path_without_ending,
                            SnapshotFormat.TIFF,
                            color_image(shown, subtracted, raw),
                            raw,
                            minus,
                            info,
                        )
                    except Exception as e:  # noqa: BLE001
                        error = f"image not saved: {e}"
                result = FrameCaptureResult(
                    request,
                    np.asarray(shown, dtype=np.float64),
                    peak,
                    scale,
                    subtracted,
                    path,
                    error,
                    controls,
                )
            self.signals.frame_capture_finished.emit(result)

        self._save_executor.submit(job)

    def _collect_diff_reference(
        self,
        capture: FrameAccumulator,
        frame: DiffFrame,
        scope: tuple[object, ...],
    ) -> None:
        assert frame.raw is not None
        last = capture.frames is None and time.perf_counter() >= self._diff_until
        if not capture.add(
            frame.raw, (*scope, frame.info), corrected=frame.corrected, last=last
        ):
            self._diff_capture = None
            self.signals.diff_reference_finished.emit(
                None, "Camera or background settings changed during averaging."
            )
            return
        if not capture.complete:
            return
        self._diff_capture = None
        raw, corrected = capture.finish()
        self.signals.diff_reference_finished.emit(
            DiffFrame(
                raw.astype(np.float32, copy=False),
                corrected.astype(np.float32, copy=False)
                if corrected is not None
                else None,
                {**frame.info, "averaged_frames": capture.count},
            ),
            "",
        )

    def quality_flags(self, *, clipped: bool = False) -> dict[str, list[str]]:
        """Report observed issues separately for common and method-specific checks."""
        frame = self.frame_info
        camera = self.camera.camera
        if camera is None:
            return {"General": ["Camera disconnected"]}
        if frame is None or self._settling or self._camera_average_length is None:
            return {"General": ["Waiting for a frame after camera changes"]}
        settings = self.settings
        general: list[str] = []
        gaussian: list[str] = []
        flags: dict[str, list[str]] = {}
        max_fps = self._max_fps
        intentional_wait = 1 / max_fps if self._cap_waited and max_fps else 0.0
        if time.perf_counter() - frame.captured > (
            camera.warn_after_no_frames_s + intentional_wait
        ):
            general.append("No recent frame — check acquisition")
        if frame.failed:
            general.append("Camera write failed: " + ", ".join(frame.failed))
        if clipped or frame.clipped_window:
            general.append("Full frame reached 100% — check exposure")
        if self._background_problem:
            general.append(self._background_problem)
        elif (
            settings.subtract_background
            and not self.shared.background_subtracted.get()
            and not isinstance(camera, FileCamera)
        ):
            general.append("Background unavailable — retake background")
        if frame.averaged < (self._camera_average_length or 1):
            general.append("Camera average still filling")
        rect = _roi_bounds_from_shape(
            frame.image_shape, settings.roi_rect if settings.use_roi else None
        )
        if rect is None:
            general.append("ROI outside image")
        if settings.fit_enabled:
            fit = self.shared.fit_result.get()
            limits = self.shared.fit_limit_result.get()
            if (
                fit is None
                or not all(math.isfinite(v) for v in fit)
                or time.time() - self.shared.fit_result_time.get()
                > config.METRICS_FIT_FRESHNESS_S
            ):
                gaussian.append("No recent fit — wait or check ROI")
            else:
                reasons = limits[1] if limits and limits[0] is fit else ()
                gaussian += _fit_problems(fit, reasons, rect, settings)
            if (
                not isinstance(camera, FileCamera)
                and max(1, self._analysis_average.buffered_frames)
                < settings.analysis_average_frames
            ):
                gaussian.append("Fit average still filling")
        if general:
            flags["General"] = general
        if gaussian:
            flags["Gaussian"] = gaussian
        flags.update(_size_flags(self.shared.beam_sizes.get() or {}))
        return flags

    def snapshot_info(self, *, clipped: bool = False) -> dict[str, object]:
        """What is stored next to the image data: camera, fit, settings, time."""
        settings = self.settings
        camera = self.camera.camera
        fit = self._fresh_fit()
        scale = self.shared.power_scale.get()
        info: dict[str, object] = {
            "time": timestamp(),
            "label": settings.label,
            "quality_flags": self.quality_flags(clipped=clipped),
            "camera": camera.description if camera else None,
            "pixel_size_um": settings.pixel_size_um,
            "power_zero_level": scale.zero_level,  # raw value = 0 %
            "power_full_scale": scale.full_scale,  # raw value = 100 %
            "background_subtracted": self.shared.background_subtracted.get(),
            "camera_average_frames": settings.camera_average_frames,
            "analysis_average_frames": settings.analysis_average_frames,
            "rotation_deg": settings.rotation_deg,
            "mirror": settings.mirror,
            "measurement_state": self._measurement_state,
            "exposure": self._applied_controls.get("exposure"),
            "exposure_unit": camera.exposure_unit if camera else None,
            "gain": self._applied_controls.get("gain"),
            "gain_unit": camera.gain_unit if camera else None,
            "roi_rect": settings.roi_rect if settings.use_roi else None,  # x, y, w, h
        }
        info["dead_pixel_correction"] = bool(self._corrected_pixels)
        if isinstance(camera, FileCamera):
            info.update(
                rotation_deg=camera.rotation,
                mirror=camera.mirrored,
                source_file=camera.path.name,
                source_frame=camera.index + 1,
                camera_average_frames=camera.info.get("camera_average_frames", 1),
                analysis_average_frames=1,
                dead_pixel_correction=camera.info.get("dead_pixel_correction"),
            )
            source = camera.info
            info["original_capture"] = source.get("original_capture", source)
            info["export_time"] = info["time"]
            for key in (
                "time",
                "camera",
                "exposure",
                "exposure_unit",
                "gain",
                "gain_unit",
                "requested_gain",
                "requested_exposure",
                "verified_controls",
                "averaged_frames",
            ):
                if key in source:
                    info[key] = source[key]
        else:
            info["verified_controls"] = sorted(self._verified_controls)
            for name in ("exposure", "gain"):
                requested = getattr(settings, name)
                used = info[name]
                if requested is None or not isinstance(used, (int, float)):
                    same = requested == used
                else:
                    same = math.isclose(requested, used, rel_tol=1e-6)
                if not same:
                    info[f"requested_{name}"] = requested
        if fit is not None:
            info["fit"] = _fit_info(fit, settings.pixel_size_um)
        return info

    def _fresh_fit(self) -> FitResult | None:
        with self.shared.fit_lock:
            if (
                not self.settings.fit_enabled
                or time.time() - self.shared.fit_result_time.get()
                > config.METRICS_FIT_FRESHNESS_S
            ):
                return None
            return self.shared.fit_result.get()

    def _apply_camera_controls(self, camera: Camera) -> None:
        """Send changed exposure/gain to the camera (always from this thread).

        Only successful writes count as applied; a failed one is retried every
        ``config.CAMERA_CONTROL_RETRY_S`` and reported once per value.
        """
        now = time.perf_counter()
        # Each change restarts the wait for valid frames: one per frame, from a dragged
        # slider, would hold back every frame. A capture needs the new value at once.
        if now < self._hold_controls_until and not self.averaging_capture:
            return
        for name, unit in (
            ("exposure", camera.exposure_unit),
            ("gain", camera.gain_unit),
        ):
            value = getattr(self.settings, name)
            if (
                unit is None
                or value is None
                or self._requested_controls.get(name) == value
            ):
                continue
            failed = self._failed_controls.get(name)
            if failed is not None and failed[0] == value and now < failed[1]:
                continue
            self.camera.stop_read_ahead()  # frames from before the write: dropped
            # not for the first value a newly connected camera gets
            if name == "exposure" and (name in self._requested_controls or failed):
                self._exposure_changes += 1
                if self.settings.reset_peak_on_exposure:
                    self.reset_peak_hold()
            try:
                getattr(camera, f"set_{name}")(value)
            except Exception as e:  # noqa: BLE001
                self._control_changed(camera)
                # the camera's actual value is unknown now
                self._requested_controls.pop(name, None)
                self._applied_controls.pop(name, None)
                self._verified_controls.discard(name)
                self._failed_controls[name] = (
                    value,
                    now + config.CAMERA_CONTROL_RETRY_S,
                )
                if failed is None or failed[0] != value:
                    log.log(PROBLEM, f"Could not set the {name} to {value} {unit}: {e}")
                continue
            self._control_changed(camera)
            self._requested_controls[name] = value
            actual = try_call(getattr(camera, f"actual_{name}"))
            if actual is None:
                self._verified_controls.discard(name)
                actual = camera.nearest_exposure(value) if name == "exposure" else value
            else:
                self._verified_controls.add(name)
            self._applied_controls[name] = actual
            self._failed_controls.pop(name, None)

    def _restoring_controls(self, camera: Camera | None) -> bool:
        """Whether frames may still have the camera's own exposure and gain."""
        return (
            self.settings.wait_for_controls
            and camera is not None
            and not isinstance(camera, FileCamera)
            and (camera.exposure_unit is not None or camera.gain_unit is not None)
            and self._restored_camera is not camera
            and time.monotonic() < self._restore_deadline
        )

    def _control_changed(self, camera: Camera) -> None:
        self._measurement_state += 1
        self._settling = max(0, camera.control_settling_frames)
        if self._settling:
            self._hold_controls_until = (
                time.perf_counter() + config.CAMERA_CONTROL_HOLD_S
            )
        self._camera_average_length = None
        self._profile_averages.clear()
        self._clear_metrics_frame()
        self.shared.latest_metrics.set(None)
        self.shared.beam_sizes.set(None)
        self.shared.invalidate_fit()
        request = self._background_request
        if request is not None:
            self._background_request = None
            request.cancel()
            log.log(PROBLEM, "Background cancelled: camera controls changed")
            self.signals.background_finished.emit(request, False)

    def _control_conditions(self, camera: Camera) -> dict[str, float | str]:
        """Accepted exposure and gain, using camera readback where available."""
        conditions: dict[str, float | str] = {}
        for name, unit in (
            ("exposure", camera.exposure_unit),
            ("gain", camera.gain_unit),
        ):
            if unit is not None and name in self._applied_controls:
                conditions[name] = float(self._applied_controls[name])
                conditions[f"{name}_unit"] = unit
        return conditions

    def _exposure_time(self, camera: Camera) -> float:
        """The applied exposure; NaN if unknown or not in a unit of time."""
        if camera.exposure_unit in (None, "OpenCV units"):  # log2 values
            return np.nan
        return float(self._applied_controls.get("exposure", np.nan))

    def correct_dead_pixels(
        self, raw: np.ndarray, *, force: bool = False
    ) -> np.ndarray:
        """Replace marked dead/hot pixels by the median of their neighbors.

        ``force``: also while Correct Dead Pixels is off (for a preview).
        """
        camera = self.camera.camera
        pixels = camera.dead_pixels if camera is not None else ()
        if not (force or self.settings.correct_dead_pixels) or not pixels:
            return raw
        return _replace_dead_pixels(raw, pixels)

    def _connect_if_needed(self) -> bool:
        """Connect (again) when needed; repeated failures space out the retries."""
        if self._reconnect_requested:
            self._reconnect_requested = False
            self.camera.disconnect()
            self.reset_display(*_CONNECTING)
            self._connect_failures = 0
            self._next_connect_try = 0.0
        if self.camera.connected:
            return True
        now = time.monotonic()
        if now < self._next_connect_try:
            return False
        source = self.settings.source
        if self.camera.connect(source, bit_depth=self.settings.bit_depth):
            # a new connection (also an automatic reconnect) starts with the
            # camera's own settings: send exposure and gain again
            self._connect_failures = 0
            self._settling = 0
            self._hold_controls_until = 0.0
            self._restore_deadline = time.monotonic() + config.CAMERA_RESTORE_TIMEOUT_S
            self._measurement_state += 1
            self._requested_controls = {}
            self._applied_controls = {}
            self._verified_controls.clear()
            self._failed_controls = {}
            self.reset_display()
            if self._last_connected_source == source and not isinstance(
                self.camera.camera, FileCamera
            ):
                self._interruptions += 1
            self._last_connected_source = source
            return True
        self._connect_failures += 1
        # capped: after hours without a camera the power no longer fits a float
        doublings = min(self._connect_failures - 1, 30)
        self._next_connect_try = now + min(
            config.CAMERA_RETRY_MAX_S, config.CAMERA_RETRY_START_S * 2**doublings
        )
        message = _no_camera_message(
            source, source == self._last_connected_source, self.camera.last_error
        )
        if message != self._shown_message:
            self.reset_display(*message)
        return False

    def _clear_metrics_frame(self) -> None:
        if self._metrics_average_length is not None:
            self._metrics_average.reset()
            self._metrics_average_length = None
            self.shared.metrics_frame.set(None)

    def _collect_profiles(
        self,
        frame: np.ndarray,
        analysis_scope: _AnalysisScope | None,
        *,
        single: bool = False,
    ) -> None:
        controls = self.settings.profile_averages
        if not controls:
            if self._profile_averages:
                self._profile_averages.clear()
                self.shared.profiles.set(None)
            return
        region = self.settings.roi_rect if self.settings.use_roi else None
        bounds = _roi_bounds(frame, region)
        if bounds is None:
            self._profile_averages.clear()
            self.shared.profiles.set(None)
            return
        scope = (analysis_scope, self._camera_average_length, bounds, frame.shape)
        if scope != self._profile_scope:
            self._profile_averages.clear()
            self._profile_scope = scope
        for key in self._profile_averages.keys() - controls.keys():
            del self._profile_averages[key]
        x0, y0, x1, y1 = bounds
        crop = frame[y0:y1, x0:x1]
        profiles = {}
        for key, count in controls.items():
            if single:
                count = 1
            previous = self._profile_averages.get(key)
            if previous is None or previous[0] != count:
                previous = (count, RollingAverage())
                self._profile_averages[key] = previous
            reduce = np.max if key == "profile_max" else np.mean
            line = np.concatenate((reduce(crop, axis=0), reduce(crop, axis=1)))
            averaged = previous[1].add(line, count, fractional=True)
            width = x1 - x0
            profiles[key] = (averaged[:width], averaged[width:])
        self.shared.profiles.set((bounds, profiles))

    def _average_fit_region(
        self, frame: np.ndarray, count: int
    ) -> tuple[np.ndarray, int, int] | None:
        """The fit's part of ``frame`` averaged over ``count`` frames, with its offset.

        Only this part (the ROI and a margin) is averaged: averaging whole large frames
        cost more than the rest of the processing.
        """
        settings = self.settings
        region = _fit_region_bounds(frame, settings) if settings.fit_enabled else None
        if region != self._fit_region:
            self._analysis_average.reset()
            self._fit_region = region
        if region is None:
            return None
        x0, y0, x1, y1 = region
        return self._analysis_average.add(frame[y0:y1, x0:x1], count), x0, y0

    def _submit_fit_job(
        self,
        frame: np.ndarray,
        region: tuple[np.ndarray, int, int] | None = None,
        *,
        source: tuple[int, float] | None = None,
    ) -> None:
        """Hand the fit region of ``frame`` to the fit worker.

        ``region`` is the (averaged) crop with its x0, y0; None: crop ``frame`` now.
        """
        settings = self.settings
        if not settings.fit_enabled or self.shared.fit_job.get() is not None:
            return
        if region is None:
            crop = _fit_region_bounds(frame, settings)
            if crop is None:
                return
            x0, y0, x1, y1 = crop
            region = frame[y0:y1, x0:x1], x0, y0
        now = time.perf_counter()
        rate = settings.fit_rate_hz
        if rate > 0 and now - self._last_fit_submit < 1.0 / rate:
            return
        self._last_fit_submit = now
        epoch = self.shared.fit_epoch.get()
        job = _make_fit_job(
            frame.shape,
            region,
            settings,
            self.shared.power_scale.get(),
            self.shared.background_subtracted.get(),
            epoch,
        )
        if job is not None:
            self.shared.fit_job.set(replace(job, source=source))
            self._last_fit_key = self._fit_key()

    def _fit_key(self) -> tuple[object, ...]:
        """Changes with the frame and with every setting the fit depends on."""
        settings = self.settings
        chosen = (
            getattr(settings, f.name)
            for f in fields(settings)
            if f.name.startswith("fit_")
        )
        return (
            self._sequence,
            self.shared.fit_epoch.get(),
            settings.symmetric_fit,
            settings.pixel_size_um,
            *chosen,
        )

    def _keep_offline_fit(self) -> bool:
        """Keep the fit of an unchanged file image; False if it must be fitted."""
        if self._fit_key() != self._last_fit_key:
            return False
        with self.shared.fit_lock:
            if self.shared.fit_result.get() is not None:
                self.shared.fit_result_time.set(
                    time.time()
                )  # still describes the image
        return True

    def _crosshair_peak(
        self,
        power_roi: np.ndarray,
        bounds: tuple[int, int, int, int] | None,
        settings: Settings,
    ) -> tuple[int, int] | None:
        """Brightest pixel of the analyzed region (frame x, y) for its crosshair."""
        if not settings.crosshair_peak:
            return None
        x, y = find_peak(power_roi, settings.peak_blur_px)
        if bounds is not None:
            x, y = x + bounds[0], y + bounds[1]
        return x, y

    def _beam_contours(
        self, display_frame: np.ndarray, bounds: tuple[int, int, int, int] | None
    ) -> tuple[tuple[np.ndarray, ...], ...]:
        """Measured beam outlines in the analyzed region (frame pixel coordinates).

        Those of the last frame while ``Settings.contour_rate_hz`` allows no new ones.
        """
        settings = self.settings
        shown = settings.shown_contours
        if not shown:
            self._contour_levels = ()
            return ()
        scope = (
            shown,
            bounds,
            display_frame.shape,
            settings.contours_of_region,
            self._analysis_scope,
        )
        now = time.perf_counter()
        rate = settings.contour_rate_hz
        if rate > 0 and scope == self._contours_scope and now < self._contours_due:
            return self._contours
        # from the planned time, so frame times that don't fit the rate average out
        period = 1 / rate if rate > 0 else 0.0
        self._contours_due = max(self._contours_due + period, now + period / 2)
        self._contours_scope = scope
        self._contours, self._contour_levels = _region_contours(
            display_frame, bounds, settings
        )
        return self._contours

    def _draw_overlays(
        self,
        rgb: np.ndarray,
        annotations: ImageAnnotations,
        settings: Settings,
        sizes: Mapping[str, float],
        fit: FitResult | None,
        scale: int = 1,
    ) -> None:
        """Every overlay that is on, on the full image enlarged by ``scale``."""
        thickness = _line_width(rgb, scale, settings)
        if annotations.contours:
            draw_beam_contours(
                rgb,
                annotations.contours,
                [color for _fraction, color in config.BEAM_CONTOURS],
                scale=(scale, scale),
                thickness=_line_width(rgb, scale, settings, outline=True),
            )
        points = annotations.crosshairs(settings, sizes, fit)
        if points:
            draw_crosshairs(
                rgb,
                points,
                config.CROSSHAIR_STYLES,
                scale=(scale, scale),
                thickness=thickness,
            )
        if settings.show_d4s_ellipse or settings.show_d80_circle:
            draw_size_overlays(
                rgb,
                sizes,
                d4s=settings.show_d4s_ellipse,
                d80=settings.show_d80_circle,
                scale=(scale, scale),
                thickness=thickness,
            )
        if settings.fit_enabled and fit is not None:
            self._draw_fit_overlay(rgb, fit, settings, scale)

    def _draw_fit_overlay(
        self, rgb: np.ndarray, fit: FitResult, settings: Settings, scale: int = 1
    ) -> None:
        try:
            if not self._render_fit(rgb, fit, settings, scale):
                return  # no clear beam: an implausible fit is expected, not an error
        except (ValueError, OverflowError, TypeError, cv2.error) as error:
            if not self._overlay_failed:  # a plausible fit that failed to draw: a bug
                log.warning(
                    "Couldn't draw the fit overlay (x, y, dx, dy, angle %s): %s",
                    fit[1:6],
                    error,
                )
            self._overlay_failed = True
        else:
            self._overlay_failed = False

    def _render_fit(
        self, rgb: np.ndarray, fit: FitResult, settings: Settings, scale: int = 1
    ) -> bool:
        """Draw the fit into ``rgb``; False, drawing nothing, for an implausible fit."""
        _amp, x, y, d_x, d_y, angle_rad, *_ = fit
        x, y = (x + 0.5) * scale - 0.5, (y + 0.5) * scale - 0.5
        d_x, d_y = d_x * scale, d_y * scale
        angle_deg = math.degrees(angle_rad)
        if not valid_fit_geometry(rgb.shape, x, y, d_x / 2, d_y / 2, angle_deg):
            return False
        thickness = _line_width(rgb, scale, settings)
        if (
            settings.show_fit_minor
            or settings.show_fit_major
            or settings.show_fit_center
        ):
            draw_fit_guides(
                rgb,
                x,
                y,
                d_x,
                d_y,
                angle_rad,
                minor=settings.show_fit_minor,
                major=settings.show_fit_major,
                center=settings.show_fit_center,
                thickness=thickness,
                center_radius=max(7, 3 * thickness),
            )
        if settings.show_fit:
            draw_fit_ellipse(
                rgb,
                x,
                y,
                d_x / 2,
                d_y / 2,
                angle_deg,
                self._fit_colors,
                thickness=_line_width(rgb, scale, settings, outline=True),
            )
        return True

    def _track_power(
        self,
        max_percent: float,
        limit: float,
        *,
        enabled: bool = True,
        messages: bool = True,
    ) -> None:
        """Report signal above the allowed maximum.

        ``enabled``: the camera's high signal banner and alert are on. ``messages``:
        its "Power above ... %" messages in the output (independent of ``enabled``).
        """
        if not enabled:
            self._saturation_notified = False
        elif max_percent >= 100 and not self._saturation_notified:
            self._saturation_notified = True
            self.signals.power_saturated.emit(max_percent)
        elif max_percent < 99:
            self._saturation_notified = False
        if not messages:
            self._power_episode = None  # a later episode starts with a message again
            return
        now = time.time()
        episode = self._power_episode
        if episode is not None and episode[2] != limit:
            self._end_power_episode(now)  # the limit was changed: report the old one
            episode = None
        if max_percent > limit:
            if episode is None:
                self._power_episode = (now, max_percent, limit, None)
                log.warning(f"Power above {limit:g} %: {max_percent:.1f} %")
            else:
                start, peak, _limit, _below = episode
                self._power_episode = (start, max(peak, max_percent), limit, None)
        elif episode is not None:
            # short dips (like the banner's) don't end the episode
            start, peak, _limit, below_since = episode
            if below_since is None:
                below_since = now
                self._power_episode = (start, peak, limit, now)
            if now - below_since >= config.BANNER_HOLD_S:
                self._end_power_episode(below_since)

    def _end_power_episode(self, end: float) -> None:
        episode, self._power_episode = self._power_episode, None
        if episode is None:
            return
        start, peak, limit, below_since = episode
        end = below_since if below_since is not None else end
        log.warning(
            f"Power was above {limit:g} % for {end - start:.1f} s, "
            f"highest: {peak:.1f} %"
        )

    def _reset_frame_timing(self) -> None:
        self.intervals = ()
        self.read_waits = ()
        self.frames_waiting = ()
        self._intervals.clear()
        self._read_waits.clear()
        self._frames_waiting.clear()
        self._fps = None
        self._fps_counter = 0
        self._cap_waited = False
        self._frame_rate_capped = False

    def _count_fps(self) -> None:
        self._fps_counter += 1
        frames = config.FPS_AVERAGING_FRAMES
        if self._max_fps:
            # At low limits a 60-frame sample would take a minute.
            frames = min(frames, max(2, self._max_fps))
        if self._fps_counter >= frames:
            now = time.perf_counter()
            intervals = self._fps_counter - (self._fps is None)
            self._fps = intervals / max(now - self._fps_clock, 1e-9)
            self._fps_clock = now
            self._fps_counter = 0
        elif self._fps_counter == 1 and self._fps is None:
            self._fps_clock = time.perf_counter()

    def _track_power_peak(self, percent: float) -> None:
        # The held peak and the bar fill use the same unaveraged full-frame signal.
        with self._peak_lock:
            if self._peak_hold is None or percent > self._peak_hold:
                self._peak_hold = percent

    def _emit_status(
        self,
        now: float,
        max_percent: float,
        image_range: tuple[float, float],
        scale: PowerScale,
        background_subtracted: bool,
        roi: np.ndarray,
        full_frame: bool,
        roi_rect: _RoiBounds | None,
        *,
        color_limits: tuple[float, float],
        colormap: str,
        two_photon: bool,
        power_roi: np.ndarray,
        clipped_pixels: tuple[int, int] | None = None,
        frame_height: int | None = None,
    ) -> None:
        fit_summary = None
        fit_limits = ()
        fit = self.shared.fit_result.get()
        if self.settings.fit_enabled and fit is not None:
            settings = self.settings
            fit_summary = FitSummary.from_fit(fit, settings.pixel_size_um)
            fit_limit_result = self.shared.fit_limit_result.get()
            if fit_limit_result is not None and fit_limit_result[0] is fit:
                fit_limits = fit_limit_result[1]
        low, high = scale.to_percent(image_range, background_subtracted)
        roi_low, roi_high = (
            (low, high)
            if full_frame
            else scale.to_percent((roi.min(), roi.max()), background_subtracted)
        )
        power_low, power_high = (roi_low, roi_high)
        if power_roi is not roi:
            power_low, power_high = scale.to_percent(
                (power_roi.min(), power_roi.max()), background_subtracted
            )
        # marks on the power bar: about 130,000 pixels of a large region are plenty
        step = 4 if full_frame else max(1, int((power_roi.size / 130_000) ** 0.5))
        sample = power_roi[::step, ::step]
        p05, p50, p95 = scale.to_percent(
            np.percentile(sample, (5, 50, 95)), background_subtracted
        )
        histogram = None
        if self.settings.power_histogram:
            histogram = _level_histogram(sample, scale, background_subtracted)
        sizes = self.shared.beam_sizes.get() or {}
        mean = float(
            scale.to_percent(power_roi.mean(dtype=np.float64), background_subtracted)
        )
        peak_x, peak_y = find_peak(power_roi, self.settings.peak_blur_px)
        if not full_frame and roi_rect is not None:
            x, y, *_ = roi_rect
            peak_x += max(0, x)
            peak_y += max(0, y)
        color_low, color_high = scale.to_percent(color_limits, background_subtracted)
        contour_percents = []
        for fraction, level in (
            self._contour_levels if self.settings.image_shown else ()
        ):
            percent = float(scale.to_percent(level, background_subtracted))
            if two_photon:  # the bar shows the camera signal, the image its square root
                percent = max(0.0, percent) ** 2 / 100
            contour_percents.append((fraction, percent))
        status = Status(
            max_percent=max_percent,
            fps=self._fps,
            fps_limit=self.fps_limit,
            fit_fps=self.shared.fit_fps.get() if self.settings.fit_enabled else None,
            fit_summary=fit_summary,
            fit_limits=fit_limits,
            image_range_percent=(float(low), float(high)),
            roi_range_percent=(float(roi_low), float(roi_high)),
            low_percent=float(p05),
            high_percent=float(p95),
            mean_percent=mean,
            roi_sum_percent=mean * power_roi.size,
            peak_xy_px=(peak_x, peak_y),
            frame_height_px=frame_height,
            peak_hold_percent=self._peak_hold,
            d4s_px=(
                sizes["d4s_minor_px"],
                sizes["d4s_major_px"],
                sizes["d4s_angle_deg"],
            )
            if "d4s_minor_px" in sizes
            else None,
            d80_px=sizes.get("d80_px"),
            roi_power_range_percent=(float(power_low), float(power_high)),
            colormap_limits_percent=(float(color_low), float(color_high)),
            colormap_name=colormap,
            colormap_log=self.settings.colormap_log,
            two_photon_corrected=two_photon,
            clipped_pixels=clipped_pixels,
            median_percent=float(p50),
            histogram=histogram,
            contour_percents=tuple(contour_percents),
        )
        self._last_status_time = now
        if status != self._last_status:
            self.signals.status.emit(status)
            self._last_status = status

    def _on_recording_finished(self, path: Path) -> None:
        recorder = self.recorder
        dropped = (
            f", {recorder.frames_dropped} dropped (saving too slow)"
            if recorder.frames_dropped
            else ""
        )
        if recorder.error is not None:
            log.error(
                f"Recording failed after {recorder.frames_written} frames"
                f"{dropped}: {recorder.error}"
            )
        else:
            log.info(f"Recorded {recorder.frames_written} frames{dropped}")
        if recorder.error is None and recorder.frames_written and path.is_file():
            self.signals.print_html.emit(saved_path_html(path))
        # a system notification only for a recording that ended by itself (max length)
        if (
            recorder.completed
            and recorder.error is None
            and recorder.frames_written
            and path.is_file()
        ):
            count = recorder.frames_written
            notify_saved(
                "Recording finished",
                f"{count:,} {'frame' if count == 1 else 'frames'} saved{dropped}",
                path,
            )
        self.signals.action_finished.emit("recording")


class FitLoop:
    """Fit thread: fits the newest FitJob in a worker process (keeps the GUI responsive)."""

    def __init__(self, settings: Settings, shared: SharedData):
        self.settings = settings
        self.shared = shared
        self._executor: ProcessPoolExecutor | None = None
        self._executor_broken = False
        self._executor_lock = threading.Lock()  # two threads may need the first one
        self._fit_count = 0
        self._fit_clock = time.perf_counter()
        self._last_error = ""  # logged once until a fit succeeds again

    def step(self) -> None:
        settings = self.settings
        if not settings.fit_enabled or (
            settings.window_minimized
            and not (settings.capture_active or settings.metrics_in_background)
        ):
            self._fit_count = 0
            self._fit_clock = time.perf_counter()
            self.shared.fit_fps.set(None)
            time.sleep(0.1)
            return
        job = self.shared.fit_job.swap(None)
        if job is None:
            time.sleep(0.005)
            return
        try:
            result = self.fit(job)
        except Exception as error:
            if repr(error) != self._last_error:
                self._last_error = repr(error)
                log.exception("Error during the fit")
            time.sleep(0.1)
            return
        self._last_error = ""
        with self.shared.fit_lock:
            if (
                not self.settings.fit_enabled
                or job.epoch != self.shared.fit_epoch.get()
                or job.symmetric != self.settings.symmetric_fit
            ):
                return  # the camera or settings changed meanwhile
            self.shared.fit_limit_result.set(
                (result, _near_fit_limits(job, result)) if result is not None else None
            )
            self.shared.fit_source.set(job.source if result is not None else None)
            self.shared.fit_result.set(result)
            self.shared.fit_result_time.set(
                time.time() if result is not None else float("-inf")
            )
        self._count_fit()

    def shutdown(self) -> None:
        if self._executor is not None:
            self._executor.shutdown(wait=False, cancel_futures=True)
        self._executor = None

    def fit(self, job: FitJob) -> FitResult | None:
        """Fit ``job`` in the worker process and wait for it (from any thread)."""
        image = job.image
        h, w = image.shape[:2]
        scale = max(1.0, max(h, w) / config.FIT_MAX_DIMENSION_PX)
        if scale > 1.0:
            size = (max(8, round(w / scale)), max(8, round(h / scale)))
            image = cv2.resize(
                np.asarray(image, np.float32), size, interpolation=cv2.INTER_AREA
            )
        sx, sy = w / image.shape[1], h / image.shape[0]

        guess = None
        previous = self.shared.fit_result.get()
        if previous is not None and np.all(np.isfinite(previous[:7])):
            guess = list(previous[:7])
            guess[1] = full_to_downscaled_px(guess[1] - job.x0, sx)
            guess[2] = full_to_downscaled_px(guess[2] - job.y0, sy)
            guess[3] /= sx
            guess[4] /= sy
        bounds_x = bounds_y = None
        if job.center_bounds is not None:
            x_lo, x_hi, y_lo, y_hi = job.center_bounds
            bounds_x = (
                full_to_downscaled_px(x_lo, sx),
                full_to_downscaled_px(x_hi, sx),
            )
            bounds_y = (
                full_to_downscaled_px(y_lo, sy),
                full_to_downscaled_px(y_hi, sy),
            )

        diameter_bounds = None
        if job.diameter_bounds_px is not None:
            diameter_bounds = tuple(
                tuple(value / scale if value is not None else None for value in pair)
                for pair, scale in zip(job.diameter_bounds_px, (sx, sy))
            )
        args = (
            image,
            config.FIT_MAX_EVALUATIONS,
            guess,
            bounds_x,
            bounds_y,
            job.symmetric,
            sx / sy,
            diameter_bounds,
            *job.intensity_bounds,
        )
        result = self._run(args)
        if result is None:
            return None
        result = list(result)
        result[1] = downscaled_to_full_px(result[1], sx) + job.x0
        result[2] = downscaled_to_full_px(result[2], sy) + job.y0
        result[3] *= sx
        result[4] = result[3] if job.symmetric else result[4] * sy
        return tuple(result)

    def _run(self, args: tuple[object, ...]) -> FitResult | None:
        executor = self._get_executor()
        if executor is not None:
            try:
                # by name: the GUI process never has to import Numba/SciPy
                return executor.submit(call_by_name, *_FIT_FUNCTION, *args).result()
            except Exception as e:  # noqa: BLE001
                log.warning(
                    f"Fit worker process failed ({e}); fitting in this thread (slower)"
                )
                self._executor_broken = True
                self.shutdown()
        return call_by_name(*_FIT_FUNCTION, *args)

    def _get_executor(self):
        with self._executor_lock:
            if self._executor is None and not self._executor_broken:
                self._executor = ProcessPoolExecutor(
                    max_workers=1,
                    mp_context=multiprocessing.get_context("spawn"),
                    initializer=prepare_worker_process,
                )
            return self._executor

    def _count_fit(self) -> None:
        self._fit_count += 1
        if self._fit_count >= config.FIT_FPS_AVERAGING_FITS:
            now = time.perf_counter()
            fit_fps = self._fit_count / max(now - self._fit_clock, 1e-9)
            self.shared.fit_fps.set(fit_fps)
            self._fit_clock = now
            self._fit_count = 0


class MetricsLoop:
    """Samples ROI width, signal and position every ``METRICS_COLLECT_PERIOD_S`` for the
    metrics plots and, while one runs, for a stability measurement."""

    def __init__(self, settings: Settings, shared: SharedData):
        self.settings = settings
        self.shared = shared
        self.stability = StabilityRun()
        self._reset_requested = True
        self._history = _MetricsHistory(
            (
                *METRIC_KEYS,
                *POSITION_KEYS,
                *SIZE_KEYS,
                *ANGLE_KEYS,
                "fit_error_percent",
                "exposure_changes",
                "exposure_time",
                "clipped",
            ),
            config.METRICS_HISTORY_POINTS,
        )
        self._t0: float | None = None
        self._enable_time = float("-inf")
        self._last_sample_time: float | None = None
        self._file_sequence: float | None = None
        self._file_key: tuple[object, ...] | None = None  # of the last file sample
        self._sizes_scope: tuple[object, ...] | None = None
        self._size_counts = {"d4s": 0, "d80": 0}
        self._rate_start = time.perf_counter()
        self._sizes_due = {"d4s": 0.0, "d80": 0.0}  # time.perf_counter()
        self._measured_sizes: dict[str, float] = {}  # those of the last sample itself
        self._last_history_time: float | None = None
        self._history_gap = False
        self._pause_requested = LockedValue(False)

    def request_reset(self) -> None:
        self._reset_requested = True

    def pause_history(self) -> None:
        """Break the trace at the next sample, even for a pause between ticks."""
        self._pause_requested.set(True)

    def step(self) -> None:
        if self._reset_requested:
            self._reset_requested = False
            self._t0 = None
            self._last_sample_time = None
            self._last_history_time = None
            self._history_gap = False
            self._pause_requested.set(False)
            self._enable_time = time.time() + _METRICS_FIT_WARMUP_S
            self._history.clear()
            self.shared.metrics_series.set(None)
            self.shared.latest_metrics.set(None)

        time.sleep(config.METRICS_COLLECT_PERIOD_S)
        settings = self.settings
        collect_history = settings.metrics_history_active
        recording = self.stability.running
        if not collect_history:
            self._history_gap = True
        publish = collect_history or recording or settings.alignment_shown
        if not (publish or settings.visible_size_readouts):
            self.shared.beam_sizes.set(None)
            return
        captured = self.shared.metrics_frame.get()
        if captured is None:
            self.shared.beam_sizes.set(None)
            return
        if captured[0] == self._last_sample_time:
            return
        captured_at, frame, metadata = captured
        self._last_sample_time = captured_at
        offline = "file_frame" in metadata
        if offline:
            key = self._sample_key(frame, metadata["sequence"])
            if key == self._file_key and self.shared.beam_sizes.get() is not None:
                return
            self._file_key = key
        sample = self._sample(frame, every_size=offline)
        if sample is None:
            return
        sample.update(metadata)
        if "fit_captured_at" in sample:
            sample["fit_age"] = captured_at - sample["fit_captured_at"]
            if (
                not offline
                and not 0 <= sample["fit_age"] <= config.METRICS_FIT_FRESHNESS_S
            ):
                sample = {
                    k: v
                    for k, v in sample.items()
                    if not k.startswith("fit_") and k != "width_um"
                }
        for group in ("d4s", "d80"):
            if any(k.startswith(group + "_") for k in self._measured_sizes):
                sample[group + "_sequence"] = metadata.get("sequence", np.nan)
                sample[group + "_captured_at"] = captured_at
        sample["measured_at"] = time.time()
        if publish:
            self.shared.latest_metrics.set(dict(sample))
        if offline and (collect_history or recording):
            if self._file_sequence == metadata["sequence"]:
                return
            self._file_sequence = metadata["sequence"]
        if collect_history:
            if self._t0 is None:
                self._t0 = captured_at
            sample["t"] = captured_at - self._t0
            previous = self._last_history_time
            # the history keeps a fixed number of points: long histories store fewer
            # samples per second (a long-term run still gets every sample)
            period = history_period_s(settings.metrics_history_s)
            if (
                previous is not None
                and not self._history_gap
                and captured_at - previous < period * 0.999
            ):
                if recording:
                    self.stability.add_capture(captured_at, self._as_measured(sample))
                return
            paused = self._pause_requested.swap(False)
            if previous is not None and (
                self._history_gap
                or paused
                or captured_at - previous > max(1.0, 3 * period)
            ):
                self._history.append({"t": (previous + captured_at) / 2 - self._t0})
            self._history_gap = False
            self._last_history_time = captured_at
            self._history.append(sample)
            self.shared.metrics_series.set(self._history.series())
        if recording:
            self.stability.add_capture(captured_at, self._as_measured(sample))

    def _as_measured(self, sample: MetricSample) -> MetricSample:
        """``sample`` without the beam sizes repeated from an earlier one."""
        return {
            key: value
            for key, value in sample.items()
            if not key.startswith(("d4s_", "d80_"))
            or key in self._measured_sizes
            or key.endswith(("_sequence", "_captured_at"))
        }

    def _sample_key(self, frame: np.ndarray, sequence: object) -> tuple[object, ...]:
        """Changes with everything the sample of a file image depends on."""
        settings = self.settings
        return (
            sequence,
            frame.shape,
            settings.roi_rect if settings.use_roi else None,
            settings.pixel_size_um,
            settings.peak_blur_px,
            settings.two_photon_correction,
            self.shared.background_subtracted.get(),
            self.shared.power_scale.get(),
            self.shared.fit_result.get(),
            self._requested_sizes(),
            settings.metrics_history_active,
            settings.alignment_shown,
            self.stability.running,
        )

    def _requested_sizes(self) -> frozenset[str]:
        settings = self.settings
        requested = settings.visible_size_readouts
        if settings.metrics_history_active:
            requested |= settings.size_plots
        if self.stability.running:
            requested |= settings.stability_quantities - {
                "d4s_sequence",
                "d80_sequence",
                "d4s_age",
                "d80_age",
            }
            if "d4s_angle_deg" in requested:
                requested |= {"d4s_angle"}
        return requested

    def _sample(
        self, frame: np.ndarray, *, every_size: bool = False
    ) -> MetricSample | None:
        """Sample ROI signal, brightest pixel, centroid and any fresh fit.

        ``every_size``: measure the beam sizes regardless of their maximum rates.
        """
        settings = self.settings
        bounds = _roi_bounds(frame, settings.roi_rect if settings.use_roi else None)
        if bounds is None:
            self.shared.beam_sizes.set(None)
            return None
        x1, y1, x2, y2 = bounds
        roi = frame[y1:y2, x1:x2].astype(np.float32)
        scale = self.shared.power_scale.get()
        subtracted = self.shared.background_subtracted.get()
        peak_x, peak_y = find_peak(roi, settings.peak_blur_px)
        peak = maximum = roi[peak_y, peak_x]
        if settings.peak_blur_px > 0:  # the blur moves the position, not the maximum
            x, y = find_peak(roi)
            maximum = roi[y, x]
        # sampled positions count upward from the frame's bottom row (as shown)
        height = frame.shape[0]
        sample = {
            "max": float(scale.to_percent(maximum, subtracted)),
            "peak_x_px": float(x1 + peak_x) if np.isfinite(peak) else np.nan,
            "peak_y_px": float(height - 1 - (y1 + peak_y))
            if np.isfinite(peak)
            else np.nan,
            "mean": float(scale.to_percent(roi.mean(dtype=np.float64), subtracted)),
            "pixels": float(roi.size),
        }
        sample["sum"] = sample["mean"] * sample["pixels"] / 1000.0
        # signal-weighted centroid above the ROI median (robust start for pointing)
        weights = np.maximum(roi - _median(frame[y1:y2, x1:x2]), 0)
        total = float(weights.sum())
        um = settings.pixel_size_um
        sample["centroid_x_um"] = sample["centroid_y_um"] = np.nan
        if total > 0:
            x_weights = weights.sum(axis=0, dtype=np.float64)
            y_weights = weights.sum(axis=1, dtype=np.float64)
            sample["centroid_x_px"] = (
                float(np.arange(roi.shape[1]) @ x_weights) / total + x1
            )
            sample["centroid_y_px"] = (
                height - 1 - (float(np.arange(roi.shape[0]) @ y_weights) / total + y1)
            )
            if um is not None:
                sample["centroid_x_um"] = sample["centroid_x_px"] * um
                sample["centroid_y_um"] = sample["centroid_y_px"] * um

        sample["width_um"] = sample["fit_x_um"] = sample["fit_y_um"] = np.nan
        with self.shared.fit_lock:
            fit = self.shared.fit_result.get()
            fit_time = self.shared.fit_result_time.get()
            source = self.shared.fit_source.get()
        if (
            settings.fit_enabled
            and fit is not None
            and fit_time >= self._enable_time
            and time.time() - fit_time <= config.METRICS_FIT_FRESHNESS_S
        ):
            d_avg = 0.5 * (fit[3] + fit[4])
            if np.isfinite(d_avg) and d_avg > 0:
                summary = FitSummary.from_fit(fit, um)
                sample["fit_time"] = fit_time
                if source is not None:
                    sample["fit_sequence"], sample["fit_captured_at"] = source
                sample["fit_x_px"] = summary.center_x_px
                sample["fit_y_px"] = height - 1 - summary.center_y_px
                sample["fit_d_px"] = float(d_avg)
                sample["fit_d_short_px"] = summary.d_short_px
                sample["fit_d_long_px"] = summary.d_long_px
                if um is not None:
                    sample["width_um"] = d_avg * um
                    sample["fit_x_um"] = fit[1] * um
                    sample["fit_y_um"] = sample["fit_y_px"] * um
                    sample["fit_d_short_um"] = summary.d_short_px * um
                    sample["fit_d_long_um"] = summary.d_long_px * um
                sample["fit_ellipticity"] = summary.ellipticity
                sample["fit_angle_deg"] = summary.angle_deg
                sample["fit_error_percent"] = summary.error_percent
        sizes = self._update_sizes(roi, um, (x1, y1), every_size)
        self.shared.beam_sizes.set(sizes)
        sample.update(sizes)
        return sample

    def _update_sizes(
        self,
        roi: np.ndarray,
        pixel_size_um: float | None,
        origin: tuple[int, int],
        all_due: bool,
    ) -> dict[str, float]:
        """The requested beam sizes: new ones if due, else the last ones."""
        settings = self.settings
        now = time.perf_counter()
        requested = self._requested_sizes()
        scope = (origin, roi.shape, pixel_size_um, requested)
        held = self.shared.beam_sizes.get()
        if held is None or scope != self._sizes_scope:
            held, all_due = dict[str, float](), True
        self._sizes_scope = scope
        sizes: dict[str, float] = {}
        self._measured_sizes = {}
        for group, rate in (
            ("d4s", settings.d4s_rate_hz),
            ("d80", settings.d80_rate_hz),
        ):
            wanted = {key for key in requested if key.startswith(group)}
            if not wanted:
                continue
            if not all_due and rate > 0 and now < self._sizes_due[group]:
                sizes |= {k: v for k, v in held.items() if k.startswith(group)}
                continue
            # from the planned time, so sample times that don't fit the rate average out
            period = 1 / rate if rate > 0 else 0.0
            self._sizes_due[group] = max(
                self._sizes_due[group] + period, now + period / 2
            )
            self._measured_sizes |= _measure_beam_sizes(
                roi, wanted, pixel_size_um, origin
            )
            self._size_counts[group] += 1
        elapsed = now - self._rate_start
        if elapsed >= 1:
            self.shared.size_rates.set(
                (
                    now,
                    self._size_counts["d4s"] / elapsed,
                    self._size_counts["d80"] / elapsed,
                )
            )
            self._size_counts = {"d4s": 0, "d80": 0}
            self._rate_start = now
        return sizes | self._measured_sizes


METRIC_KEYS = (
    "t",
    "width_um",
    "max",
    "mean",
    "pixels",
    "centroid_x_um",
    "centroid_y_um",
    "fit_x_um",
    "fit_y_um",
)


POSITION_KEYS = ("fit_x_px", "fit_y_px", "peak_x_px", "peak_y_px")
SIZE_KEYS = (
    "fit_d_short_px",
    "fit_d_long_px",
    "d4s_minor_px",
    "d4s_major_px",
    "d4s_average_px",
    "d80_px",
)
#: long axis angles [°], counter-clockwise from horizontal, 0-180
ANGLE_KEYS = ("fit_angle_deg", "d4s_angle_deg")


def history_period_s(history_s: float) -> float:
    """Seconds between stored history points so ``history_s`` fits the point budget."""
    return max(
        config.METRICS_COLLECT_PERIOD_S, history_s / config.METRICS_HISTORY_POINTS
    )


class StabilityRun:
    """Records metrics for a set time, then reports statistics (pointing, signal, width)."""

    def __init__(self):
        self.running = False
        self.duration_s = 0.0  # 0: until stopped
        self.every_s = 0.0  # 0: keep every sample
        self.start_time = 0.0  # time.time() at the start
        self._start_clock = 0.0
        self.completed = False  # ended by its duration, not stopped
        self._samples = _MetricsHistory(("t", *map(sample_key, LABELS)))
        self._last_t: float | None = None  # of the last kept sample
        # beam sizes are measured less often: kept until the next kept sample
        self._late_sizes: MetricSample = {}
        self._lock = threading.Lock()

    def start(
        self,
        duration_s: float,
        every_s: float = 0.0,
        quantities: Iterable[str] | None = None,
    ) -> None:
        """Record from now on for ``duration_s`` (0: until stopped).

        Parameters
        ----------
        duration_s
            Length of the run in seconds; 0 records until `stop`.
        every_s
            Keep at most one sample per this many seconds; 0 keeps every sample.
        quantities
            Keep only these keys of ``stability.QUANTITIES``; None keeps all.
        """
        if quantities is None:
            quantities = LABELS
        with self._lock:
            self._samples = _MetricsHistory(("t", *map(sample_key, quantities)))
            self._last_t = None
            self._late_sizes = {}
            self.duration_s = float(duration_s)
            self.every_s = float(every_s)
            self.start_time = time.time()
            self._start_clock = time.perf_counter()
            self.completed = False
            self.running = True

    def stop(self, *, completed: bool = False) -> None:
        """End the run; ``completed``: its duration is over (not stopped early)."""
        with self._lock:
            if self.running:
                self.completed = completed
            self.running = False

    def add_capture(self, captured_at: float, sample: MetricSample) -> None:
        """Use the monotonic frame clock, anchored to the run's wall time."""
        self.add(self.start_time + max(0.0, captured_at - self._start_clock), sample)

    def add(self, now: float, sample: MetricSample) -> None:
        with self._lock:
            if not self.running:
                return
            t = now - self.start_time
            # Keep each model-free measurement together with its source. Fits
            # already carry their own timestamp and must never be merged piecemeal.
            for group in ("d4s_", "d80_"):
                measured = {k: v for k, v in sample.items() if k.startswith(group)}
                if measured:
                    self._late_sizes = {
                        k: v
                        for k, v in self._late_sizes.items()
                        if not k.startswith(group)
                    }
                    self._late_sizes.update(measured)
            # the first sample at or after each multiple of every_s
            if (
                self._last_t is None
                or self.every_s <= 0
                or t // self.every_s > self._last_t // self.every_s
            ):
                row = {**self._late_sizes, **sample, "t": t}
                for group in ("d4s", "d80"):
                    source = row.get(group + "_captured_at")
                    if source is not None and "captured_at" in row:
                        row[group + "_age"] = row["captured_at"] - source
                self._samples.append(row)
                self._late_sizes = {}
                self._last_t = t
            if 0 < self.duration_s <= t:
                self.running = False
                self.completed = True

    @property
    def elapsed(self) -> float:
        return time.perf_counter() - self._start_clock

    @property
    def progress(self) -> float:
        """Fraction of the duration done; 0 for a run until stopped."""
        if self.duration_s <= 0:
            return 0.0
        elapsed = self.elapsed if self.running else self.duration_s
        return min(1.0, elapsed / self.duration_s)

    def series(self, keys: Iterable[str] = METRIC_KEYS) -> MetricSeries:
        """Arrays of "t" and ``keys`` over the samples (NaN where one was missing)."""
        with self._lock:
            stored = self._samples.series()
        return {
            key: stored[key] if key in stored else np.full(len(stored["t"]), np.nan)
            for key in ("t", *keys)
        }


_FIT_FUNCTION = ("src.analysis.fitting", "fit_2d_gaussian")


def no_camera_image(title: str = "No Camera Selected", detail: str = "") -> np.ndarray:
    """Black image with ``title`` and smaller ``detail`` text below it.

    ``detail`` lines (separated by newlines) wrap at word boundaries to fit the image.
    """
    image = np.zeros(NO_CAMERA_IMAGE_SHAPE, dtype=np.uint8)
    font = cv2.FONT_HERSHEY_SIMPLEX
    lines = [(title, 1.6, 4, (255, 255, 255))]
    max_width = image.shape[1] - 40
    for paragraph in detail.splitlines():
        lines += [
            (text, 0.6, 1, (190, 190, 190))
            for text in _wrap_text(paragraph, font, 0.6, 1, max_width)
        ]
    sizes = [
        cv2.getTextSize(text, font, size, width)[0] for text, size, width, _ in lines
    ]
    gap = 14
    y = (image.shape[0] - sum(h for _, h in sizes) - gap * (len(lines) - 1)) // 2
    for (text, size, width, color), (text_w, text_h) in zip(lines, sizes):
        y += text_h
        origin = ((image.shape[1] - text_w) // 2, y)
        cv2.putText(image, text, origin, font, size, color, width, cv2.LINE_AA)
        y += gap if text != title else 2 * gap
    return image


def frame_rate_limit(
    intervals: Iterable[float],
    read_waits: Iterable[float],
    frames_waiting: Iterable[bool] = (),
) -> str:
    """Whether the camera or the processing limits the frame rate, with the numbers.

    Parameters
    ----------
    intervals
        Recent times between frames [s].
    read_waits
        Time spent waiting inside the camera's ``read()`` for those frames [s].
    frames_waiting
        Per frame read ahead: whether it had already arrived when the loop asked.

    Notes
    -----
    A frame that already waits when the loop is ready for it means the processing
    is slower than the camera. Cameras without read-ahead fall back to the share of
    each frame period spent waiting inside ``read()``.
    """
    intervals, read_waits = list(intervals), list(read_waits)
    waiting = list(frames_waiting)
    if not intervals or not read_waits:
        return "waiting for frames"
    period = sum(intervals) / len(intervals)
    wait = sum(read_waits) / len(read_waits)
    numbers = (
        f"{1000 * wait:.0f} of {1000 * period:.0f} ms per frame waiting for the camera"
    )
    if len(waiting) >= _MIN_FRAMES_FOR_WAITING_SHARE:
        share = sum(waiting) / len(waiting)
        numbers = f"{share:.0%} of frames were already waiting, {numbers}"
        return f"processing ({numbers})" if share >= 0.5 else f"camera ({numbers})"
    # reading blocks for a good share of each frame only when the camera is slower
    return f"camera ({numbers})" if wait >= 0.3 * period else f"processing ({numbers})"


# --- Private helpers ---


class _MetricsHistory:
    """The newest ``max_points`` samples (None: all), added without copying the others.

    Converting the whole history for each sample holds the GIL for tens of
    milliseconds once it is long, which freezes the GUI.
    """

    def __init__(self, keys: Iterable[str], max_points: int | None = None) -> None:
        self._keys = tuple(dict.fromkeys(keys))
        self._max_points = max_points
        self.clear()

    def clear(self) -> None:
        # always a new array: other threads may still read the one handed out
        self._values = np.empty((len(self._keys), 2 * (self._max_points or 2048)))
        self._end = 0

    def append(self, sample: MetricSample) -> None:
        """Add ``sample``; its missing keys are stored as NaN."""
        if self._end == self._values.shape[1]:
            kept = self._max_points or self._end
            values = np.empty((len(self._keys), 2 * kept))
            values[:, :kept] = self._values[:, -kept:]
            self._values, self._end = values, kept
        self._values[:, self._end] = [sample.get(key, np.nan) for key in self._keys]
        self._end += 1

    def series(self) -> MetricSeries:
        """Views of the stored samples; later samples do not change them."""
        shown = slice(max(0, self._end - (self._max_points or self._end)), self._end)
        return {key: row[shown] for key, row in zip(self._keys, self._values)}


_CONNECTING = ("Connecting...", "")
_MIN_FRAMES_FOR_WAITING_SHARE = 10  # read-ahead frames before judging by them
# a fit this close to a center limit [px] or a width limit [fraction] is "near" it
_FIT_LIMIT_CENTER_MARGIN_PX = 0.5
_FIT_LIMIT_WIDTH_MARGIN = 0.01
_METRICS_FIT_WARMUP_S = 0.25  # metrics ignore fits for this long after a reset


def _replace_dead_pixels(
    raw: np.ndarray, pixels: tuple[tuple[int, int], ...]
) -> np.ndarray:
    if not pixels:
        return raw
    rows, cols = np.asarray(pixels, dtype=np.intp).T
    inside = (rows < raw.shape[0]) & (cols < raw.shape[1])
    rows, cols = rows[inside], cols[inside]
    if rows.size == 0:
        return raw
    corrected = raw.copy()
    source = raw if raw.dtype in (np.uint8, np.uint16) else raw.astype(np.float32)
    corrected[rows, cols] = cv2.medianBlur(source, 3)[rows, cols]
    return corrected


def _conditions_mismatch(
    stored: dict[str, float | str], current: dict[str, float | str]
) -> str | None:
    """Why a background taken under ``stored`` doesn't fit ``current``, or None.

    Settings missing on either side (old backgrounds, cameras without the control)
    are not compared.
    """
    for name in ("exposure", "gain"):
        then, now = stored.get(name), current.get(name)
        if not isinstance(then, (int, float)) or not isinstance(now, (int, float)):
            continue
        unit = current.get(f"{name}_unit", "")
        old_unit = stored.get(f"{name}_unit")
        microseconds = ("µs", "μs", "us")
        equivalent = (
            name == "exposure" and old_unit in microseconds and unit in microseconds
        )
        if old_unit and unit and old_unit != unit and not equivalent:
            return (
                f"Background {name} unit changed from {old_unit} to {unit}. Retake it"
            )
        if not math.isclose(float(then), float(now), rel_tol=1e-6, abs_tol=1e-12):
            return (
                f"The background was taken at {name} {then:g} {unit}, now it is "
                f"{now:g} {unit}. Retake it"
            ).replace("  ", " ")
    return None


def _no_camera_message(
    source: str, was_connected: bool, error: str = ""
) -> tuple[str, str]:
    """Text of the image shown without frames: why there are none, what to do."""
    if not source:
        return (
            "No Camera Selected",
            "Choose a camera under Camera in the sidebar, or press Connect.",
        )
    reason = f"{error}\n" if error else ""
    if was_connected:
        hint = (
            "Reconnecting automatically when it is back. "
            "Check the cable and that no other program uses the camera."
        )
        return "Camera Disconnected", reason + hint
    hint = (
        "Retrying automatically. Close other programs using the camera, "
        "check the cable, or choose another camera."
    )
    return "Can't Open Camera", reason + hint


def _wrap_text(
    text: str, font: int, size: float, width: int, max_width: int
) -> list[str]:
    lines: list[str] = []
    for word in text.split():
        candidate = f"{lines[-1]} {word}" if lines else word
        if lines and cv2.getTextSize(candidate, font, size, width)[0][0] <= max_width:
            lines[-1] = candidate
        else:
            lines.append(word)
    return lines


def _fit_region_bounds(
    frame: np.ndarray, settings: Settings
) -> tuple[int, int, int, int] | None:
    """(x0, y0, x1, y1) of the fitted crop: the ROI plus 20 % on each side."""
    h, w = frame.shape[:2]
    if not settings.use_roi or settings.roi_rect is None:
        return 0, 0, w, h
    roi = _roi_bounds(frame, settings.roi_rect)
    if roi is None:
        return None
    rx, ry, right, bottom = roi
    rw, rh = right - rx, bottom - ry
    pad_x, pad_y = int(rw * 0.2), int(rh * 0.2)  # fit a bit around the ROI
    x0, y0 = max(0, rx - pad_x), max(0, ry - pad_y)
    x1, y1 = min(w, rx + rw + pad_x), min(h, ry + rh + pad_y)
    if x1 - x0 < 8 or y1 - y0 < 8:
        return None
    return x0, y0, x1, y1


def _make_fit_job(
    frame_shape: tuple[int, ...],
    region: tuple[np.ndarray, int, int],
    settings: Settings,
    scale: PowerScale,
    subtracted: bool,
    epoch: int = 0,
) -> FitJob | None:
    """Fit of ``region`` (a crop with its x0, y0) with the limits from ``settings``."""
    image, x0, y0 = region
    h, w = frame_shape[:2]
    bounds = (-0.5, w - 0.5, -0.5, h - 0.5)
    center_limited_to_roi = False
    width_limit_unit = settings.fit_width_limit_unit
    minimum, maximum = settings.fit_width_limits_px
    if width_limit_unit == "µm":
        pixel_size = settings.pixel_size_um
        minimum, maximum = (
            (
                value / pixel_size if value is not None else None
                for value in settings.fit_width_limits_um
            )
            if pixel_size
            else (None, None)
        )
    # both diameters turn with the beam, so the longer image side limits each of them
    limit = max(w, h, minimum or 0) if maximum is None else maximum
    max_x = max_y = limit
    roi_width_axes = (False, False)
    if settings.use_roi and settings.roi_rect is not None:
        roi = _roi_bounds_from_shape(frame_shape, settings.roi_rect)
        if roi is None:
            return None
        rx, ry, right, bottom = roi
        rw, rh = right - rx, bottom - ry
        center_limited_to_roi = not settings.fit_center_outside_roi
        cx1, cy1, cx2, cy2 = roi if center_limited_to_roi else (0, 0, w, h)
        bounds = (cx1 - x0 - 0.5, cx2 - x0 - 0.5, cy1 - y0 - 0.5, cy2 - y0 - 0.5)
        if not settings.fit_width_larger_than_roi:
            max_x, max_y = min(rw, limit), min(rh, limit)
            roi_width_axes = (max_x == rw, max_y == rh)
    return FitJob(
        epoch=epoch,
        image=image.copy(),
        x0=x0,
        y0=y0,
        center_bounds=bounds,
        symmetric=settings.symmetric_fit,
        intensity_bounds=_fit_intensity_bounds_counts(
            settings, scale, subtracted, float(np.ptp(image))
        ),
        diameter_bounds_px=((minimum, max_x), (minimum, max_y)),
        center_limited_to_roi=center_limited_to_roi,
        width_limit_unit=width_limit_unit,
        roi_width_axes=roi_width_axes,
        user_max_width_axes=(max_x == maximum, max_y == maximum),
    )


def _fit_intensity_bounds_counts(
    settings: Settings, scale: PowerScale, subtracted: bool, image_range: float
) -> FitIntensityBounds:
    """The fit's intensity limits in camera counts (they may be set in %).

    Without a maximum the amplitude is limited to 100 % of the camera range, or to
    ``image_range`` (counts) if the fitted image spans more than that.
    """
    (a_min, a_max), *others = settings.fit_intensity_bounds
    if a_max is None:
        a_max = max(scale.span, image_range)
        if settings.fit_intensity_unit == "%":
            a_max = a_max / scale.span * 100.0
        a_max = max(a_max, a_min or 0.0)
    offset, peak = others
    if settings.fit_intensity_unit != "%":
        return (a_min, a_max), offset, peak

    def counts(value: float | None, *, amplitude: bool) -> float | None:
        if value is None:
            return None
        if amplitude:  # a height above the offset: only the span counts
            return float(value) / 100.0 * scale.span
        return float(scale.to_raw(value, subtracted))

    (o_min, o_max), (p_min, p_max) = offset, peak
    return (
        (counts(a_min, amplitude=True), counts(a_max, amplitude=True)),
        (counts(o_min, amplitude=False), counts(o_max, amplitude=False)),
        (counts(p_min, amplitude=False), counts(p_max, amplitude=False)),
    )


def _region_contours(
    image: np.ndarray, bounds: tuple[int, int, int, int] | None, settings: Settings
) -> tuple[tuple[tuple[np.ndarray, ...], ...], tuple[tuple[float, float], ...]]:
    """Beam outlines in the analyzed region (image pixel coordinates) and their values.

    The outlines have one entry per ``config.BEAM_CONTOURS`` level, empty when hidden, so
    that colors stay matched. The values are (fraction, image value) of the shown ones.
    """
    region = image
    x1, y1 = 0, 0
    if bounds is not None:
        x1, y1, x2, y2 = bounds
        region = image[y1:y2, x1:x2]
    fractions = [fraction for fraction, _color in config.BEAM_CONTOURS]
    wanted = [fraction for fraction in fractions if fraction in settings.shown_contours]
    if not wanted:
        return (), ()
    own_levels = region.shape == image.shape or settings.contours_of_region
    contours, levels = beam_contours_and_levels(
        region, wanted, reference=None if own_levels else image
    )
    found = dict(zip(wanted, contours))
    offset = np.array([[[x1, y1]]], dtype=np.int32)
    outlines = tuple(tuple(c + offset for c in found.get(f, ())) for f in fractions)
    return outlines, tuple(zip(wanted, levels))


def _shape_on_screen(rgb: np.ndarray, settings: Settings) -> tuple[int, int]:
    """(height, width) of the part of the image the view shows."""
    height, width = rgb.shape[:2]
    visible = settings.visible_shape or (height, width)
    return min(visible[0], height), min(visible[1], width)


def _line_width(
    rgb: np.ndarray, zoom: int, settings: Settings, *, outline: bool = False
) -> int:
    """Stroke width [image px] for the part on screen: zooming in magnifies it.

    Images drawn enlarged by ``zoom`` always get the thinnest lines.
    """
    if zoom > 1:
        return 1
    return overlay_thickness(
        _shape_on_screen(rgb, settings),
        settings.double_outlines_from_px if outline else settings.double_lines_from_px,
    )


def _fit_info(fit: FitResult, pixel_size_um: float | None) -> dict[str, object]:
    """The fit as stored in saved files."""
    summary = FitSummary.from_fit(fit, pixel_size_um)
    info: dict[str, object] = {
        "d_short_um": summary.d_short_um,
        "d_long_um": summary.d_long_um,
        "ellipticity": summary.ellipticity,
        "angle_deg": summary.angle_deg,
        "center_x_px": summary.center_x_px,
        "center_y_px": summary.center_y_px,
        "error_percent": summary.error_percent,
    }
    if pixel_size_um is None:
        info.update(d_short_px=summary.d_short_px, d_long_px=summary.d_long_px)
    return info


def _fit_problems(
    fit: FitResult,
    near_limits: Collection[str],
    roi: _RoiBounds | None,
    settings: Settings,
) -> list[str]:
    """Quality flags of a finite fit."""
    problems = []
    if fit[7] * 100 >= settings.fit_warning_percent:
        problems.append(f"Fit error {fit[7] * 100:.0f}% — review fit")
    if near_limits:
        problems.append("Check fit limits: " + ", ".join(near_limits))
    if roi is not None:
        left, top, right, bottom = roi
        _, x, y, dx, dy, angle, *_ = fit
        c, s = math.cos(angle), math.sin(angle)
        if math.hypot(dx * c, dy * s) / 2 >= min(
            x - left + 0.5, right - x - 0.5
        ) or math.hypot(dx * s, dy * c) / 2 >= min(y - top + 0.5, bottom - y - 0.5):
            problems.append("Ellipse reaches the ROI edge — enlarge ROI")
    return problems


def _size_flags(sizes: Mapping[str, float]) -> dict[str, list[str]]:
    """Quality flags of measured D4σ and D80 sizes."""
    flags = {}
    if sizes.get("d4s_truncated"):
        flags["D4σ"] = ["Three-diameter window crosses ROI edge — enlarge ROI"]
    if sizes.get("d80_truncated"):
        flags["D80"] = ["D80 circle reaches ROI edge — enlarge ROI"]
    return flags


def _measure_beam_sizes(
    roi: np.ndarray,
    requested: Collection[str],
    pixel_size_um: float | None,
    origin: tuple[int, int],
) -> dict[str, float]:
    """Requested model-free sizes; "*_cx"/"*_cy": centers in frame pixels."""
    sizes = {}
    if "d80" in requested:
        circle = encircled_power_d80_circle(roi)
        if circle is not None:
            sizes["d80_cx"] = circle[0] + origin[0]
            sizes["d80_cy"] = circle[1] + origin[1]
            sizes["d80_px"] = circle[2]
            cx, cy, diameter = circle
            if diameter / 2 >= min(
                cx + 0.5, cy + 0.5, roi.shape[1] - cx - 0.5, roi.shape[0] - cy - 0.5
            ):
                sizes["d80_truncated"] = 1.0
    if {"d4s_minor", "d4s_major", "d4s_average", "d4s_angle"}.intersection(requested):
        moments = second_moment_widths(roi) if np.isfinite(roi).all() else None
        if moments is not None:
            if aperture_notes(moments, roi.shape):
                sizes["d4s_truncated"] = 1.0
            sizes.update(
                d4s_minor_px=moments.d_minor,
                d4s_major_px=moments.d_major,
                d4s_average_px=(moments.d_minor + moments.d_major) / 2,
                d4s_angle_deg=float(np.degrees(moments.angle_rad) % 180),
                d4s_cx=moments.center_x + origin[0],
                d4s_cy=moments.center_y + origin[1],
            )
    if pixel_size_um is not None:
        for key, value in tuple(sizes.items()):
            if key.endswith("_px"):
                sizes[key.removesuffix("_px") + "_um"] = value * pixel_size_um
    return sizes


def _near_fit_limits(job: FitJob, result: FitResult) -> tuple[str, ...]:
    _, x, y, dx, dy, *_ = result
    reasons = []
    if job.center_bounds is not None:
        left, right, top, bottom = job.center_bounds
        if (
            min(
                x - job.x0 - left,
                right - (x - job.x0),
                y - job.y0 - top,
                bottom - (y - job.y0),
            )
            <= _FIT_LIMIT_CENTER_MARGIN_PX
        ):
            reasons.append("ROI edge" if job.center_limited_to_roi else "frame edge")
    if job.diameter_bounds_px is not None:
        widths = tuple(zip((dx, dy), job.diameter_bounds_px))
        margin = _FIT_LIMIT_WIDTH_MARGIN
        if any(
            low is not None and value - low <= low * margin
            for value, (low, _) in widths
        ):
            reasons.append(f"min width [{job.width_limit_unit}]")
        near_max = tuple(
            high is not None and high - value <= high * margin
            for value, (_, high) in widths
        )
        if any(near and roi for near, roi in zip(near_max, job.roi_width_axes)):
            reasons.append("ROI width")
        if any(near and user for near, user in zip(near_max, job.user_max_width_axes)):
            reasons.append(f"max width [{job.width_limit_unit}]")
        if any(
            near and not roi and not user
            for near, roi, user in zip(
                near_max, job.roi_width_axes, job.user_max_width_axes
            )
        ):
            reasons.append("image size")
    for name, value, (low, high) in zip(
        ("amplitude", "offset", "peak"),
        (result[0], result[6], result[0] + result[6]),
        job.intensity_bounds,
    ):
        if low == high:
            continue
        tolerance = max(1e-6, abs(result[0]) * _FIT_LIMIT_WIDTH_MARGIN)
        if low is not None and value - low <= tolerance:
            reasons.append(f"min {name}")
        if high is not None and high - value <= tolerance:
            reasons.append(f"max {name}")
    return tuple(reasons)


def _level_histogram(
    pixels: np.ndarray, scale: PowerScale, background_subtracted: bool
) -> tuple[int, ...]:
    """Pixels per level from 0 to 100 % signal; those beyond count at the ends."""
    bins = config.POWER_HISTOGRAM_BINS
    zero = np.float32(scale.to_raw(0, background_subtracted))
    levels = np.subtract(pixels, zero, dtype=np.float32)
    levels *= np.float32(bins / scale.span)
    np.clip(levels, 0, bins - 0.5, out=levels)
    levels[np.isnan(levels)] = -1  # outside the histogram: not counted
    # several times faster than np.histogram
    counts = cv2.calcHist([np.ascontiguousarray(levels)], [0], None, [bins], [0, bins])
    return tuple(counts.ravel().astype(int).tolist())


def _median(image: np.ndarray) -> float:
    """``np.median``, from a histogram for camera integers (about 10x faster)."""
    if image.dtype not in (np.uint8, np.uint16):
        return float(np.median(image))
    levels = np.iinfo(image.dtype).max + 1
    counts = cv2.calcHist([image], [0], None, [levels], [0, levels]).ravel()
    below = np.cumsum(counts, dtype=np.float64)
    middle = ((image.size - 1) // 2 + 1, image.size // 2 + 1)
    return float(np.searchsorted(below, middle).mean())


def _roi_bounds(frame: np.ndarray, rect: _RoiBounds | None) -> _RoiBounds | None:
    return _roi_bounds_from_shape(frame.shape, rect)


def _roi_bounds_from_shape(
    shape: tuple[int, ...], rect: _RoiBounds | None
) -> _RoiBounds | None:
    height, width = shape[:2]
    if rect is None:
        return (0, 0, width, height)
    x, y, w, h = rect
    x1, y1, x2, y2 = max(0, x), max(0, y), min(width, x + w), min(height, y + h)
    return (x1, y1, x2, y2) if x2 > x1 and y2 > y1 else None
