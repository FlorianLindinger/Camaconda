"""The worker loops: camera acquisition, Gaussian fit and metrics history.

Each loop object has a ``step()`` method that ``LoopThread`` calls over and over
in its own thread. They talk to the GUI only through ``state.Settings`` (read),
``state.SharedData`` (mailboxes) and ``state.AppSignals`` (notifications).
"""

import copy
import logging
import math
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from collections.abc import Set as AbstractSet
from concurrent.futures import ThreadPoolExecutor
from dataclasses import fields, replace
from pathlib import Path

import cv2
import numpy as np
from cameras import Camera
from cameras.base import try_call
from cameras.file_source import FileCamera
from src import config
from src.analysis.processing import (
    ColormapMode,
    FitSummary,
    FrameAccumulator,
    PowerScale,
    RollingAverage,
    apply_colormap,
    beam_contours_and_levels,
    colormap_limits,
    draw_beam_contours,
    draw_crosshairs,
    draw_fit_ellipse,
    draw_fit_guides,
    draw_size_overlays,
    draw_text_box_multiline,
    find_peak,
    linearize_two_photon,
    orient,
    overlay_thickness,
    parse_color_to_rgb,
    valid_fit_geometry,
)
from src.core.annotation import annotate_image, detail_lines, enlarged, fit_line
from src.core.camera_handler import CameraHandler
from src.core.capture_requests import (
    BackgroundRequest,
    FrameCapture,
    FrameCaptureResult,
    FrameConditions,
    FrameInfo,
    SnapshotRequest,
    averaging_bytes,
)
from src.core.diff_reference import DiffFrame
from src.core.fit_loop import (
    fit_info,
    fit_problems,
    fit_region_bounds,
    make_fit_job,
    near_fit_limits,
)
from src.core.log import PROBLEM
from src.core.metrics_loop import measure_beam_sizes
from src.core.regions import RoiBounds, roi_bounds, roi_bounds_from_shape
from src.core.saving import (
    SnapshotFormat,
    VideoRecorder,
    background_path,
    notify_saved,
    read_background,
    save_background_image,
    save_snapshot,
    saved_path_html,
    timestamp,
)
from src.core.state import (
    AppSignals,
    FitJob,
    FitResult,
    ImageAnnotations,
    MetricSample,
    Settings,
    SharedData,
    Status,
)
from src.outputs import Overwrite

log = logging.getLogger(__name__)

NO_CAMERA_IMAGE_SHAPE = (512, 640, 3)

_AnalysisScope = tuple[int, bool, int, bool]

_ProfileScope = tuple[_AnalysisScope | None, int | None, RoiBounds, tuple[int, ...]]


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
            self._current_conditions(camera).stored(),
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
        current = self._current_conditions(camera).stored()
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
        # a frame read ahead is from after the last change as well: see stop_read_ahead
        conditions = self._current_conditions(camera) if camera is not None else None
        read_started = time.perf_counter()
        raw = self.camera.read(read_ahead=not max_fps)
        captured_at = time.perf_counter()
        acquired_at = time.time()
        if raw is None or camera is None or conditions is None:
            if not self.camera.connected:
                self._stop_camera_recording()
            time.sleep(0.005)  # don't spin at 100 % CPU while a camera sends nothing
            return
        if offline is None or offline.fresh:
            self._sequence += 1
        if offline is None:
            self.camera.track_run_reminder()
        scale = conditions.scale
        raw_max = float(raw.max())
        max_percent = float(scale.to_percent(raw_max))
        # the same unprocessed frame as the signal bar; counting only when needed
        clipped = (
            int(np.count_nonzero(raw >= scale.full_scale))
            if raw_max >= scale.full_scale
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
            background = self._valid_background(averaged, conditions)
            background_id = id(background)
            self._collect_background_frame(raw, camera_average_frames, conditions)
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
        analyzed_bounds = roi_bounds(display_frame, roi_rect)
        fit_scope = (
            analysis_scope,
            self._measurement_state,
            camera_average_frames,
            settings.analysis_average_frames,
            analyzed_bounds,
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
                **conditions.stored(),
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
            conditions,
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
                    conditions.exposure_time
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
        bounds = analyzed_bounds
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

    def _valid_background(
        self, raw: np.ndarray, conditions: FrameConditions
    ) -> np.ndarray | None:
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
                current = conditions.stored()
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
        self,
        raw: np.ndarray,
        camera_average_frames: int,
        frame_conditions: FrameConditions,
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
        changed = _conditions_mismatch(conditions, frame_conditions.stored())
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
            bounds = roi_bounds(shown, roi)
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
        requested: AbstractSet[str],
        info: dict[str, object],
    ) -> tuple[FitResult | None, dict[str, float]]:
        """Fit and beam sizes of a saved image, also written to its ``info``."""
        rect = settings.roi_rect if settings.use_roi else None
        bounds = roi_bounds(shown, rect)
        sizes: dict[str, float] = {}
        if bounds is not None:
            x0, y0, x1, y1 = bounds
            sizes = measure_beam_sizes(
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
            region = fit_region_bounds(shown, settings)
            if region is not None:
                x0, y0, x1, y1 = region
                crop = shown[y0:y1, x0:x1], x0, y0
                job = make_fit_job(shown.shape, crop, settings, scale, subtracted)
            if job is not None:
                try:
                    fit = self._fit_saved_image(job)
                except Exception:  # the image is still worth saving
                    log.exception("Error fitting the saved image")
                if fit is not None and not all(math.isfinite(v) for v in fit):
                    fit = None
                if fit is not None:
                    limits = near_fit_limits(job, fit)
                    problems = fit_problems(fit, limits, bounds, settings)
                    info["fit"] = fit_info(fit, settings.pixel_size_um)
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
        controls = dict(self.frame_info.conditions.controls) if self.frame_info else {}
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
        failed = frame.conditions.failed
        if failed:
            general.append("Camera write failed: " + ", ".join(failed))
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
        rect = roi_bounds_from_shape(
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
                gaussian += fit_problems(fit, reasons, rect, settings)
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
        frame = self.frame_info
        used: FrameConditions | None = None
        if frame is not None:
            used = frame.conditions
        elif camera is not None:  # no frame yet
            used = self._current_conditions(camera)
        controls = used.controls if used is not None else {}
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
            "rotation_deg": frame.rotation if frame else settings.rotation_deg,
            "mirror": frame.mirror if frame else settings.mirror,
            "measurement_state": self._measurement_state,
            "exposure": controls.get("exposure"),
            "exposure_unit": camera.exposure_unit if camera else None,
            "gain": controls.get("gain"),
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
            info["verified_controls"] = sorted(used.verified) if used else []
            for name in ("exposure", "gain"):
                requested = getattr(settings, name)
                actual = info[name]
                if requested is None or not isinstance(actual, (int, float)):
                    same = requested == actual
                else:
                    same = math.isclose(requested, actual, rel_tol=1e-6)
                if not same:
                    info[f"requested_{name}"] = requested
        if fit is not None:
            info["fit"] = fit_info(fit, settings.pixel_size_um)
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

    def _current_conditions(self, camera: Camera) -> FrameConditions:
        """What the next frame is taken with, using camera readback where available."""
        units = {"exposure": camera.exposure_unit, "gain": camera.gain_unit}
        return FrameConditions(
            PowerScale(camera.zero_level, camera.full_scale),
            self._applied_controls.copy(),
            {name: unit for name, unit in units.items() if unit is not None},
            frozenset(self._verified_controls),
            tuple(self._failed_controls),
        )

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
        bounds = roi_bounds(frame, region)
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
        region = fit_region_bounds(frame, settings) if settings.fit_enabled else None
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
            crop = fit_region_bounds(frame, settings)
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
        job = make_fit_job(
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
        roi_rect: RoiBounds | None,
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
            d4s_peak_noise=sizes.get("d4s_peak_noise"),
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


_CONNECTING = ("Connecting...", "")

_MIN_FRAMES_FOR_WAITING_SHARE = 10  # read-ahead frames before judging by them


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


_WEAK_PEAK_TO_NOISE = 20.0  # below: noise clearly changes D4σ


def _size_flags(sizes: Mapping[str, float]) -> dict[str, list[str]]:
    """Quality flags of measured D4σ and D80 sizes."""
    flags = {}
    hidden = "Noise hides the beam size — use a smaller ROI or average frames"
    if sizes.get("d4s_hidden"):
        flags["D4σ"] = [hidden]
    elif sizes.get("d4s_truncated"):
        # a larger ROI would add noise to a weak beam
        weak = sizes.get("d4s_peak_noise", math.inf) < _WEAK_PEAK_TO_NOISE
        advice = "average frames, then enlarge ROI" if weak else "enlarge ROI"
        flags["D4σ"] = [f"Three-diameter window crosses ROI edge — {advice}"]
    if sizes.get("d80_hidden"):
        flags["D80"] = [hidden]
    elif sizes.get("d80_truncated"):
        flags["D80"] = ["D80 circle reaches ROI edge — enlarge ROI"]
    return flags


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
