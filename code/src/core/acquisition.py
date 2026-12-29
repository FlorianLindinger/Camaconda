"""The camera thread: takes the frames and hands them to everything else.

Each worker loop (here, ``fit_loop`` and ``metrics_loop``) has a ``step()`` method that
``LoopThread`` calls over and over in its own thread. They talk to the GUI only through
``state.Settings`` (read), ``state.SharedData`` (mailboxes) and ``state.AppSignals``
(notifications).
"""

import logging
import math
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, fields, replace
from pathlib import Path

import cv2
import numpy as np
from cameras import Camera
from cameras.file_source import FileCamera
from pyapp.DONT_CHANGE.toolkit.log import PROBLEM
from src import config
from src.analysis.processing import (
    ColormapMode,
    FrameAccumulator,
    PowerScale,
    RollingAverage,
    apply_colormap,
    colormap_limits,
    draw_text_box_multiline,
    linearize_two_photon,
    orient,
)
from src.core.background import Background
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
from src.core.control_writer import ControlWriter
from src.core.diff_reference import DiffFrame
from src.core.fit_loop import fit_info, fit_problems, fit_region_bounds, make_fit_job
from src.core.frame_timing import FrameTiming
from src.core.live_status import frame_status
from src.core.message_image import no_camera_image, no_camera_message
from src.core.overlays import (
    LiveContours,
    OverlayPainter,
    crosshair_peak,
    shape_on_screen,
)
from src.core.power_watch import PowerWatch
from src.core.regions import RoiBounds, roi_bounds, roi_bounds_from_shape
from src.core.saved_image import FitFunction, saved_image_function, size_flags
from src.core.saving import (
    SnapshotFormat,
    VideoRecorder,
    background_path,
    notify_saved,
    save_snapshot,
    saved_path_html,
    timestamp,
)
from src.core.state import (
    AppSignals,
    FitResult,
    ImageAnnotations,
    MetricSample,
    Settings,
    SharedData,
    Status,
)
from src.outputs import Overwrite

log = logging.getLogger(__name__)

_AnalysisScope = tuple[int, bool, int, bool]

_ProfileScope = tuple[_AnalysisScope | None, int | None, RoiBounds, tuple[int, ...]]


@dataclass(frozen=True, eq=False)
class _Reading:
    """One frame as the camera gave it."""

    camera: Camera
    offline: FileCamera | None  # the camera, if it plays a file
    raw: np.ndarray
    raw_max: float
    max_percent: float
    clipped: int  # pixels at full scale
    conditions: FrameConditions
    captured_at: float  # time.perf_counter()
    acquired_at: float  # time.time()

    @property
    def scale(self) -> PowerScale:
        return self.conditions.scale


@dataclass(frozen=True, eq=False)
class _LiveImage:
    """The images made from a reading and the camera average."""

    raw: np.ndarray  # this frame alone, without the dead pixels, not oriented
    oriented_raw: np.ndarray  # averaged
    corrected: np.ndarray | None  # the same minus the background, if subtracted
    shown: np.ndarray  # what is analyzed and shown
    rotation: int
    mirror: bool
    two_photon: bool
    averaged_frames: int
    analysis_scope: _AnalysisScope

    @property
    def subtracted(self) -> bool:
        return self.corrected is not None

    @property
    def signal(self) -> np.ndarray:
        """``shown`` before the two-photon correction."""
        return self.oriented_raw if self.corrected is None else self.corrected


class AcquisitionLoop:
    """Camera thread: read -> background -> orient -> average -> color map -> hand over."""

    def __init__(
        self,
        settings: Settings,
        shared: SharedData,
        signals: AppSignals,
        fit: FitFunction | None = None,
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
        self.controls = ControlWriter(
            settings,
            self.camera,
            on_change=self._restart_measurements,
            on_exposure_change=self._before_new_exposure,
        )
        self.background = Background(
            settings, signals, self.camera, self._save_executor
        )
        self.power = PowerWatch(signals)
        self.timing = FrameTiming()
        self.contours = LiveContours(settings)
        self._overlays = OverlayPainter()

        self._reconnect_requested = True
        self._connect_failures = 0  # failed tries in a row; retries slow down
        self._next_connect_try = 0.0  # time.monotonic()
        self._next_minimized_check = 0.0  # time.monotonic()
        self._last_connected_source = ""
        self._shown_message: tuple[str, str] | None = None  # no-camera image text
        self._display_rgb: np.ndarray | None = None  # last colored image
        self._display_shape: tuple[int, ...] | None = None  # of its camera image

        self._camera_average = RollingAverage()
        self._camera_average_length: int | None = None
        self._analysis_average = RollingAverage()  # of the fit region only
        self._fit_region: tuple[int, int, int, int] | None = None
        self._metrics_average = RollingAverage()
        self._metrics_average_length: int | None = None
        self._profile_averages: dict[str, tuple[int, RollingAverage]] = {}
        self._profile_scope: _ProfileScope | None = None

        self._snapshot_request: SnapshotRequest | None = None
        self._frame_capture: FrameCapture | None = None
        self._diff_capture: FrameAccumulator | None = None
        self._diff_until = 0.0  # end of a timed diff reference (perf_counter)
        self.recording_signature: tuple[object, ...] | None = None

        self._sequence = 0
        self._measurement_state = 0  # counts the changes that end an average
        self._analysis_scope: _AnalysisScope | None = None
        self._fit_scope: tuple[object, ...] | None = None
        self._corrected_pixels: tuple[tuple[int, int], ...] = ()
        # Count on the camera thread so even events between saved samples survive.
        self._clipped_frames = 0
        self._interruptions = 0
        self._recording_losses = _RecordingLosses()
        self._clipped_until = 0
        self.frame_info: FrameInfo | None = None
        #: the last camera frame before the dead pixel correction (unoriented)
        self.last_raw: np.ndarray | None = None

        self._last_status_time = float("-inf")
        self._last_status: Status | None = None
        self._last_fit_submit = float("-inf")
        self._last_fit_key: tuple[object, ...] | None = None
        self.reset_display()

    # --- requests from the GUI thread ---

    def reset_peak_hold(self) -> None:
        """Reset the highest signal bar reading for this camera session."""
        self.power.reset_peak()

    @property
    def averaging_capture(self) -> bool:
        """Hold automatic exposure while collecting a fixed-condition image."""
        return any(
            request is not None
            for request in (
                self._snapshot_request,
                self._frame_capture,
                self.background.request,
                self._diff_capture,
            )
        )

    def request_reconnect(self) -> None:
        self._reconnect_requested = True

    def controls_restored(self, camera: Camera) -> None:
        """The settings hold the exposure and gain for ``camera``: measure from now on.

        Needed after each connection with ``Settings.wait_for_controls``.
        """
        self.controls.restored(camera)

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
        if self.controls.failed:
            log.log(PROBLEM, "Cannot take background: camera controls unconfirmed")
            return None
        request = BackgroundRequest(
            camera,
            time.perf_counter() + max(0.0, float(seconds)),
            self.controls.conditions(camera).stored(),
        )
        self.background.request = request
        return request

    def background_status(self) -> tuple[str, tuple[str, ...]]:
        """Return the correction summary and warnings for unchecked controls."""
        camera = self.camera.camera
        return self.background.status(
            camera,
            self.controls.conditions(camera) if camera is not None else None,
            self.shared.background_subtracted.get(),
        )

    def background_exists(self) -> bool:
        camera = self.camera.camera
        return camera is not None and background_path(camera).exists()

    @property
    def fps(self) -> float | None:
        return self.timing.fps

    @property
    def fps_limit(self) -> str:
        """What held back the latest live frames."""
        return self.timing.limit

    @property
    def intervals(self) -> tuple[float, ...]:
        """The latest times between frames [s]."""
        return self.timing.intervals

    def shutdown(self) -> None:
        self.recorder.stop()
        self._save_executor.shutdown(wait=True)
        self.camera.disconnect()

    # --- the loop ---

    def step(self) -> None:
        if self._pause_while_minimized():
            return
        if not self._connect_if_needed():
            time.sleep(0.1)
            return
        reading = self._read_frame()
        if reading is None:
            return
        image = self._live_image(reading)
        if image is None:
            return
        # Compare the actual ROI too: two crops can have the same padded fit bounds.
        settings = self.settings
        roi_rect = settings.roi_rect if settings.use_roi else None
        bounds = roi_bounds(image.shown, roi_rect)
        # Invalidate before any capture can attach a result from a different crop.
        self._forget_outdated_results(reading, image, bounds)
        self._collect_captures(reading, image)
        self._hand_over_for_analysis(reading, image)
        self.power.hold_peak(reading.max_percent)
        self._show(reading, image, bounds, roi_rect)

    def _pause_while_minimized(self) -> bool:
        """Without a use for the frames, only check the connection now and then."""
        settings = self.settings
        if not settings.window_minimized or (
            settings.capture_active
            or settings.metrics_in_background
            or self.recorder.is_recording
        ):
            return False
        self.camera.reset_run_reminder()
        self.timing.forget_last_frame()
        self._clear_metrics_frame()
        self.camera.forget_read_failures()  # not reading is no camera failure
        now = time.monotonic()
        if now >= self._next_minimized_check:
            # still notice a lost camera and reconnect it, but rarely
            self._next_minimized_check = now + config.MINIMIZED_CONNECTION_CHECK_S
            if self._reconnect_requested or not self.camera.check_connection():
                self._connect_if_needed()
        time.sleep(config.MINIMIZED_SLEEP_S)
        return True

    def _read_frame(self) -> _Reading | None:
        """The next frame; None if there is none yet or it must not be used."""
        settings, timing = self.settings, self.timing
        camera = self.camera.camera
        offline = camera if isinstance(camera, FileCamera) else None
        max_fps = settings.camera_max_fps if offline is None else 0
        if self._held_back(max_fps):
            return None

        self.camera.run_self_correction_if_due()
        camera = self.camera.camera
        # looked up first: an exposure set just before the answer is applied below
        restoring = self.controls.restoring(camera)
        if camera is not None:
            # a capture needs the new value at once
            self.controls.apply(camera, at_once=self.averaging_capture)
        # a frame read ahead is from after the last change as well: see stop_read_ahead
        conditions = self.controls.conditions(camera) if camera is not None else None
        read_started = time.perf_counter()
        raw = self.camera.read(read_ahead=not max_fps)
        captured_at = time.perf_counter()
        acquired_at = time.time()
        if raw is None or camera is None or conditions is None:
            if not self.camera.connected:
                self._stop_camera_recording()
            time.sleep(0.005)  # don't spin at 100 % CPU while a camera sends nothing
            return None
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
        self.power.track(
            max_percent,
            camera.max_power_allowed_percent,
            enabled=camera.power_warning_enabled,
            messages=camera.power_messages_enabled,
        )
        if offline is None:
            if clipped:
                self._clipped_frames += 1
            longest = camera.warn_after_no_frames_s + timing.intentional_wait
            period = timing.note_frame(
                captured_at,
                captured_at - read_started,
                was_waiting=self.camera.frame_was_waiting,
            )
            if period is not None and period > longest:
                self._interruptions += 1
        if restoring or self.controls.skip_frame():
            timing.expect_new_rate()
            return None
        return _Reading(
            camera,
            offline,
            raw,
            raw_max,
            max_percent,
            clipped,
            conditions,
            captured_at,
            acquired_at,
        )

    def _held_back(self, max_fps: int) -> bool:
        """Wait a little if the frame rate limit does not allow the next frame yet."""
        timing = self.timing
        if max_fps != timing.max_fps:
            if max_fps:
                # A prefetched frame would already be old after the deliberate wait.
                self.camera.stop_read_ahead()
            timing.max_fps = max_fps
            timing.reset()
        if not max_fps or timing.last_read is None:
            return False
        wait = timing.last_read + 1 / max_fps - time.perf_counter()
        if wait <= 0:
            return False
        timing.cap_waited = True
        # Check for source, settings and shutdown changes during long waits.
        time.sleep(min(wait, 0.02))
        return True

    def _live_image(self, reading: _Reading) -> _LiveImage | None:
        """Correct, average and orient a frame; None if averaging needs too much memory."""
        settings, offline = self.settings, reading.offline
        raw = reading.raw
        self.shared.power_scale.set(reading.scale)
        if offline is None:
            self.last_raw = raw  # before the correction, for its preview
            pixels = reading.camera.dead_pixels if settings.correct_dead_pixels else ()
            if pixels != self._corrected_pixels:
                self._corrected_pixels = pixels
                self._measurement_state += 1
                self._camera_average_length = None
                self._profile_averages.clear()
            raw = _replace_dead_pixels(raw, pixels)
        frames = 1 if offline else settings.camera_average_frames
        lengths = (
            frames,
            1 if offline else settings.metrics_average_frames,
            1 if offline else settings.analysis_average_frames,
        )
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
            return None
        if frames != self._camera_average_length:
            self._camera_average.reset()
            self._analysis_average.reset()
            self._metrics_average.reset()
            self._camera_average_length = frames
            self._clipped_until = 0
        averaged = self._camera_average.add(raw, frames, fractional=True)
        rotation, mirror = settings.rotation_deg, settings.mirror
        two_photon = settings.two_photon_correction
        if offline is not None:
            # The stored planes are already oriented and camera-averaged.
            rotation, mirror = offline.rotation, offline.mirrored
            oriented_raw = raw
            corrected = offline.corrected if offline.use_corrected else None
            background_id = id(corrected)
        else:
            background = self.background.valid_for(
                averaged, reading.conditions, self.controls.requested
            )
            background_id = id(background)
            self.background.collect(
                raw, frames, reading.conditions, self._measurement_state
            )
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
        subtracted = corrected is not None
        self.shared.background_subtracted.set(subtracted)
        shown = corrected if corrected is not None else oriented_raw
        if two_photon:
            shown = linearize_two_photon(shown, reading.scale, subtracted)
        return _LiveImage(
            raw,
            oriented_raw,
            corrected,
            shown,
            rotation,
            mirror,
            two_photon,
            frames,
            (rotation, mirror, background_id, two_photon),
        )

    def _forget_outdated_results(
        self, reading: _Reading, image: _LiveImage, bounds: RoiBounds | None
    ) -> None:
        """Restart averages, fit and beam sizes when the frames changed their meaning."""
        if image.analysis_scope != self._analysis_scope:
            self._analysis_average.reset()
            self._metrics_average.reset()
            self._analysis_scope = image.analysis_scope
        scale, offline = reading.scale, reading.offline
        fit_scope = (
            image.analysis_scope,
            self._measurement_state,
            image.averaged_frames,
            self.settings.analysis_average_frames,
            bounds,
            image.shown.shape,
            image.raw.dtype,
            scale.zero_level,
            scale.full_scale,
        )
        if fit_scope != self._fit_scope or (offline is not None and offline.fresh):
            self._fit_scope = fit_scope
            self.shared.invalidate_fit()
            self.shared.beam_sizes.set(None)
            self._analysis_average.reset()
            self._last_fit_submit = float("-inf")

    def _collect_captures(self, reading: _Reading, image: _LiveImage) -> None:
        """Describe the frame and add it to the requested images."""
        settings, scale = self.settings, reading.scale
        frames, raw = image.averaged_frames, image.raw
        diff_frame = DiffFrame(
            image.oriented_raw,
            image.corrected,
            {
                "camera": reading.camera.description,
                "rotation_deg": image.rotation,
                "mirror": image.mirror,
                "power_zero_level": scale.zero_level,
                "power_full_scale": scale.full_scale,
                **reading.conditions.stored(),
            },
        )
        if reading.clipped:
            self._clipped_until = self._sequence + frames
        self.frame_info = FrameInfo(
            reading.captured_at,
            self._sequence,
            raw.shape,
            str(raw.dtype),
            float(reading.raw.min()) if settings.diagnostics_visible else None,
            reading.raw_max,
            reading.clipped,
            image.rotation,
            image.mirror,
            max(1, self._camera_average.buffered_frames),
            image.oriented_raw.shape,
            self._sequence < self._clipped_until,
            reading.conditions,
        )
        self.shared.diff_frame.set(diff_frame)
        scope = (
            self._measurement_state,
            raw.dtype,
            frames,
            image.analysis_scope,
            scale.zero_level,
            scale.full_scale,
        )
        if self._diff_capture is not None:
            self._collect_diff_reference(self._diff_capture, diff_frame, scope)
        self._collect_snapshot_frame(
            image.oriented_raw, image.corrected, settings, scope
        )
        self._collect_capture_frame(
            image.oriented_raw,
            image.corrected,
            settings,
            scope,
            raw,
            image.rotation,
            image.mirror,
        )

    def _hand_over_for_analysis(self, reading: _Reading, image: _LiveImage) -> None:
        """Give the frame to the metrics and fit threads and the profiles."""
        settings, offline = self.settings, reading.offline
        frame = image.shown
        fit_region = self._average_fit_region(
            frame, 1 if offline else settings.analysis_average_frames
        )
        self.shared.analysis_frame.set(frame)
        # a new camera: the region is still that of the image before
        region_known = not settings.use_roi or (
            settings.roi_image_shape in (None, frame.shape)
        )
        if region_known and (
            settings.metrics_history_active
            or settings.stability_enabled
            or settings.alignment_shown
            or settings.visible_size_readouts
        ):
            count = 1 if offline else settings.metrics_average_frames
            if count != self._metrics_average_length:
                self._metrics_average.reset()
                self._metrics_average_length = count
            self.shared.metrics_frame.set(
                (
                    reading.captured_at,
                    self._metrics_average.add(frame, count),
                    self._metrics_metadata(reading, image),
                )
            )
        else:
            self._clear_metrics_frame()
        self.shared.display_frame.set(frame)
        if (
            fit_region is not None
            and region_known
            and not (offline is not None and self._keep_offline_fit())
        ):
            self._submit_fit_job(
                frame, fit_region, source=(self._sequence, reading.captured_at)
            )
        self._collect_profiles(frame, image.analysis_scope, single=offline is not None)

    def _metrics_metadata(self, reading: _Reading, image: _LiveImage) -> MetricSample:
        """What the metrics store about the frame besides their own values."""
        offline, info = reading.offline, self.frame_info
        fps = self.timing.measured_fps
        metadata: MetricSample = {
            "sequence": self._sequence,
            "acquired_at": reading.acquired_at,
            "captured_at": reading.captured_at,
            "frame_max_percent": reading.max_percent,
            "measurement_state": self._measurement_state,
            "exposure_changes": self.controls.exposure_changes,
            # NaN unless the signal is proportional to it
            "exposure_time": (
                reading.conditions.exposure_time
                if image.subtracted and not image.two_photon and not offline
                else np.nan
            ),
            "clipped": float(info is not None and info.clipped_window),
            "background_subtracted": float(image.subtracted),
            "clipped_frames": np.nan if offline else self._clipped_frames,
            "background_rejections": np.nan if offline else self.background.rejections,
            "interruptions": np.nan if offline else self._interruptions,
            "fps": np.nan if fps is None else fps,
        }
        if offline:
            metadata["file_frame"] = offline.index + 1
        return metadata

    def _show(
        self,
        reading: _Reading,
        image: _LiveImage,
        bounds: RoiBounds | None,
        roi_rect: RoiBounds | None,
    ) -> None:
        """Color the frame for the screen and the recording, and report its values."""
        settings, scale, offline = self.settings, reading.scale, reading.offline
        frame = image.shown
        height, width = frame.shape
        if bounds is None or bounds == (0, 0, width, height):
            roi, power_roi = frame, image.signal
        else:
            x1, y1, x2, y2 = bounds
            roi = frame[y1:y2, x1:x2]
            power_roi = image.signal[y1:y2, x1:x2] if image.two_photon else roi
        now = time.perf_counter()
        status_due = now - self._last_status_time >= config.STATUS_UPDATE_PERIOD_S
        mode = settings.colormap_mode
        # also without a visible image panel once per image size: the window finds the
        # analyzed region from the drawn image
        shown = (
            settings.image_shown or frame.shape != self._display_shape
        ) and not self.shared.display_rgb.unread(self._display_rgb)
        needs_rgb = shown or (self.recorder.is_recording and self.recorder.needs_color)
        image_range = None
        if status_due or (needs_rgb and mode == ColormapMode.RELATIVE):
            image_range = float(frame.min()), float(frame.max())
        limits = None
        if status_due or needs_rgb:
            limits = colormap_limits(
                frame,
                mode,
                scale,
                image.subtracted,
                settings.colormap_custom_percent,
                image_range=image_range,
                digital_gain=settings.digital_gain,
            )
        colormap = settings.colormap
        rgb = (
            apply_colormap(frame, limits, colormap, settings.colormap_log)
            if needs_rgb and limits is not None
            else None
        )
        self._record(reading, image, rgb)
        if shown and rgb is not None:
            self._draw_and_show(reading, image, rgb, power_roi, bounds)

        if offline:
            offline.fresh = False
            self.timing.measured_fps = offline.fps if offline.recording else None
            # Re-render for ROI and fit edits, without recording duplicate samples.
            time.sleep(
                min(0.01, 0.1 / (offline.fps * offline.speed))
                if offline.playing
                else 0.05
            )
        else:
            self.timing.count_frame()
        if status_due and image_range is not None and limits is not None:
            self._last_status_time = now
            self._emit_status(
                frame_status(
                    settings,
                    self.shared,
                    max_percent=reading.max_percent,
                    image_range=image_range,
                    scale=scale,
                    background_subtracted=image.subtracted,
                    roi=roi,
                    full_frame=roi is frame,
                    roi_rect=roi_rect,
                    color_limits=limits,
                    colormap=colormap,
                    two_photon=image.two_photon,
                    power_roi=power_roi,
                    contour_levels=self.contours.levels,
                    peak_hold=self.power.peak,
                    fps=self.timing.measured_fps,
                    fps_limit=self.fps_limit,
                    missing_frames=(None if offline else self.timing.missing_frames),
                    clipped_pixels=(reading.clipped, image.raw.size),
                    frame_height=height,
                )
            )

    def _record(
        self, reading: _Reading, image: _LiveImage, rgb: np.ndarray | None
    ) -> None:
        scale = reading.scale
        signature = (
            reading.camera.calibration_key,
            self._measurement_state,
            image.rotation,
            image.mirror,
            scale.zero_level,
            scale.full_scale,
            image.oriented_raw.shape,
            image.oriented_raw.dtype,
            image.raw.dtype,
            image.averaged_frames,
        )
        self.recording_signature = signature
        if self.recorder.is_recording:
            if self.recorder.recording_id != self._recording_losses.recording_id:
                self._recording_losses = _RecordingLosses(self.recorder.recording_id)
            if reading.offline is None:
                self._recording_losses.note_frame(self.timing)
            self.recorder.add(
                image.oriented_raw,
                rgb,
                signature=signature,
                captured_at=reading.captured_at,
            )

    def _draw_and_show(
        self,
        reading: _Reading,
        image: _LiveImage,
        rgb: np.ndarray,
        power_roi: np.ndarray,
        bounds: RoiBounds | None,
    ) -> None:
        settings = self.settings
        saturation_raw = float(reading.scale.to_raw(settings.saturation_percent))
        saturated = None
        if settings.highlight_saturated and reading.raw_max >= saturation_raw:
            saturated = image.raw >= saturation_raw
            if reading.offline is None:
                saturated = orient(saturated, image.rotation, image.mirror)
        annotations = ImageAnnotations(
            peak_xy=crosshair_peak(power_roi, bounds, settings),
            contours=self.contours.measure(image.shown, bounds, self._analysis_scope),
            saturated=saturated,
        )
        self.shared.annotations.set(annotations)
        if annotations.saturated is not None:
            rgb[annotations.saturated] = config.SATURATED_COLOR
        # drawn pixels per camera pixel: lines are one drawn pixel wide or more
        shown_side = min(shape_on_screen(rgb, settings))
        zoom = 2 if shown_side < settings.half_pixel_lines_below_px else 1
        if zoom > 1:  # several times faster than np.repeat
            rgb = cv2.resize(
                rgb, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_NEAREST
            )
        self._overlays.draw(
            rgb,
            annotations,
            settings,
            self.shared.beam_sizes.get() or {},
            self.shared.fit_result.get(),
            zoom,
        )
        if reading.camera.is_simulated:
            draw_text_box_multiline(rgb, config.SIMULATED_TEXT, origin=(12, 16), pad=6)
        self.shared.display_rgb.set(rgb)
        self._display_rgb = rgb
        self._display_shape = image.shown.shape

    def reset_display(self, title: str = "", detail: str = "") -> None:
        """Forget everything that belongs to the previous camera or connection.

        ``title`` and ``detail`` are written on the image shown until frames arrive.
        """
        self._stop_camera_recording()
        if not title:
            title, detail = no_camera_message(self.settings.source, False)
        self._shown_message = (title, detail)
        self.contours.reset()
        self.background.reset()
        self._camera_average.reset()
        self.frame_info = None
        self.timing.forget_last_frame()
        self._camera_average_length = None
        self._analysis_average.reset()
        self._analysis_scope = None
        self._fit_scope = None
        self._corrected_pixels = ()
        self._clear_metrics_frame()
        self.power.reset()
        self._display_shape = None
        if self.settings.roi_image_shape is not None:  # else: no window sets it
            self.settings.roi_image_shape = (0, 0)
        # before the message: the window tells by it that no camera image follows
        self.shared.display_frame.set(None)
        self.shared.display_rgb.set(no_camera_image(title, detail))
        self.shared.analysis_frame.set(None)
        self.shared.beam_sizes.set(None)
        self.shared.diff_frame.set(None)
        self.shared.profiles.set(None)
        self._profile_averages.clear()
        self.shared.invalidate_fit()
        self._last_status = None
        if self._snapshot_request is not None or self.background.request is not None:
            log.log(PROBLEM, "Snapshot/background cancelled: the camera changed")
        if self._snapshot_request is not None:
            self._snapshot_request = None
            self.signals.action_finished.emit("snapshot")
        self.background.cancel_request()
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
                self.signals.snapshot_saved.emit()
                self.signals.print_html.emit(saved_path_html(path))
            except Exception:
                log.exception("Error saving the snapshot")
            finally:
                self.signals.action_finished.emit("snapshot")

        self._save_executor.submit(job)

    def _saved_image_function(
        self, settings: Settings, scale: PowerScale, info: dict[str, object]
    ) -> Callable[[np.ndarray, bool, np.ndarray], np.ndarray]:
        return saved_image_function(
            settings,
            scale,
            info,
            live_sizes=self.shared.beam_sizes.get() or {},
            fit=self._fit_saved_image,
        )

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
        if (
            frame is None
            or self.controls.settling
            or self._camera_average_length is None
        ):
            return {"General": ["Waiting for a frame after camera changes"]}
        settings = self.settings
        general: list[str] = []
        gaussian: list[str] = []
        flags: dict[str, list[str]] = {}
        if time.perf_counter() - frame.captured > (
            camera.warn_after_no_frames_s + self.timing.intentional_wait
        ):
            general.append("No recent frame — check acquisition")
        failed = frame.conditions.failed
        if failed:
            general.append("Camera write failed: " + ", ".join(failed))
        if clipped or frame.clipped_window:
            general.append("Full frame reached 100% — check exposure")
        if self.background.problem:
            general.append(self.background.problem)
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
        flags.update(size_flags(self.shared.beam_sizes.get() or {}))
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
            used = self.controls.conditions(camera)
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

    def _restart_measurements(self) -> None:
        """After an exposure or gain write: nothing from before it counts."""
        self._measurement_state += 1
        self._camera_average_length = None
        self._profile_averages.clear()
        self._clear_metrics_frame()
        self.shared.latest_metrics.set(None)
        self.shared.beam_sizes.set(None)
        self.shared.invalidate_fit()
        if self.background.cancel_request():
            log.log(PROBLEM, "Background cancelled: camera controls changed")

    def _before_new_exposure(self) -> None:
        if self.settings.reset_peak_on_exposure:
            self.power.reset_peak()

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
            self.controls.connected()
            self.timing.forget_missing_frames()
            self._measurement_state += 1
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
        message = no_camera_message(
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

    def _emit_status(self, status: Status) -> None:
        if status != self._last_status:
            self.signals.status.emit(status)
            self._last_status = status

    def _warn_about_lost_frames(self) -> None:
        recorder, losses = self.recorder, self._recording_losses
        reasons = []
        if recorder.frames_dropped:
            reasons.append(
                f"{recorder.frames_dropped} were not saved, because compressing or the "
                "disk was too slow"
            )
        known = losses.recording_id == recorder.recording_id
        if known and losses.missing:
            reasons.append(
                f"about {losses.missing} from the camera did not arrive, "
                "because of a busy computer, the cable or USB port, or the camera"
            )
        if reasons:
            log.warning(f"The recording lost frames: {'; '.join(reasons)}.")
        if known and losses.mostly_slow:
            log.warning(
                "The recording can miss more frames than counted: Camaconda was slower "
                "than the camera. See the hover text of the camera FPS."
            )

    def _on_recording_finished(self, path: Path) -> None:
        recorder = self.recorder
        dropped = (
            f", {recorder.frames_dropped} dropped (saving too slow)"
            if recorder.frames_dropped
            else ""
        )
        if recorder.error is not None:
            log.error(
                f"Recording {'failed' if recorder.kept is None else 'incomplete'} "
                f"after {recorder.frames_written} frames"
                f"{dropped}: {recorder.error}"
            )
        else:
            log.info(f"Recorded {recorder.frames_written} frames{dropped}")
        self._warn_about_lost_frames()
        usable = recorder.error is None or recorder.kept is not None
        if usable and recorder.frames_written and path.is_file():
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


# --- Private helpers ---


_CONNECTING = ("Connecting...", "")

_FRAMES_PER_SPEED_CHECK = 30


@dataclass
class _RecordingLosses:
    """Camera frames that one recording never got. Written by the camera thread only."""

    recording_id: int | None = None
    missing: int = 0  # about, see FrameTiming.missing_frames
    _last_count: int | None = None
    _frames: int = 0
    _slow_checks: int = 0

    def note_frame(self, timing: FrameTiming) -> None:
        count = timing.missing_frames
        if count is not None and self._last_count is not None:
            self.missing += max(0, count - self._last_count)
        self._last_count = count
        self._frames += 1
        if self._frames % _FRAMES_PER_SPEED_CHECK == 0:
            self._slow_checks += timing.limit.startswith("processing")

    @property
    def mostly_slow(self) -> bool:
        """Processing took longer than a frame lasts: that leaves no gaps to count."""
        checks = self._frames // _FRAMES_PER_SPEED_CHECK
        return checks > 0 and self._slow_checks >= 0.5 * checks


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
