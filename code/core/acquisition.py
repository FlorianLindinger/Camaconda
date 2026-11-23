"""The worker loops: camera acquisition, Gaussian fit and metrics history.

Each loop object has a ``step()`` method that ``qt_helpers.LoopThread`` calls over and over
in its own thread. They talk to the GUI only through ``state.Settings`` (read),
``state.SharedData`` (mailboxes) and ``state.AppSignals`` (notifications).
"""

import multiprocessing
import threading
import time
from collections import deque
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import dataclass

import cv2
import numpy as np

import config
from analysis.processing import (
    FitSummary,
    PowerScale,
    RollingAverage,
    apply_colormap,
    average_frames,
    blend_cached_two_tone_fit_ellipse_inplace,
    build_two_tone_fit_ellipse_overlay,
    colormap_limits,
    downscaled_to_full_px,
    draw_text_box_multiline,
    full_to_downscaled_px,
    orient,
    parse_color_to_rgb,
)
from analysis.second_moments import second_moment_widths
from cameras import Camera, create_camera
from core.saving import (
    SnapshotFormat,
    VideoRecorder,
    background_path,
    load_background,
    save_background,
    save_snapshot,
    saved_path_html,
    timestamp,
)
from core.state import AppSignals, FitJob, Settings, SharedData, Status
from core.utils import call_by_name, clean_sys_path, error_print, round_significant

NO_CAMERA_IMAGE_SHAPE = (512, 640, 3)


class CameraHandler:
    """Owns the connected camera and handles (re)connecting and read failures."""

    def __init__(self, signals: AppSignals):
        self.signals = signals
        self.camera: Camera | None = None
        self.source = None
        self.time_of_last_self_correction = float("-inf")
        self._read_failure_start = None
        self._warned_read_failure = False
        self._last_failed_source = None

    @property
    def connected(self) -> bool:
        return self.camera is not None

    def connect(self, source: str) -> bool:
        self.disconnect(quiet=True)
        if not source:
            return False
        camera = None
        try:
            camera = create_camera(source)
            camera.open()
            time.sleep(config.WAIT_AFTER_OPEN_S)
            if not camera.is_connected():
                raise ConnectionError("camera does not report as connected")
        except Exception as e:  # noqa: BLE001
            if camera is not None:
                try:
                    camera.close()
                except Exception:  # noqa: BLE001, S110
                    pass
            if self._last_failed_source != source:  # warn once, the loop retries
                self._last_failed_source = source
                if isinstance(
                    e, (ConnectionError, ImportError, FileNotFoundError, ValueError)
                ):
                    print(f"[Problem] Can't connect to {source}: {e}")
                else:
                    error_print(f"Error connecting to {source}: {e}")
                print("Try another camera or COM port or replug the cable.")
            return False

        self.camera = camera
        self.source = source
        self.time_of_last_self_correction = float("-inf")
        self._read_failure_start = None
        self._warned_read_failure = False
        self._last_failed_source = None
        print(f"Connected to {camera.description}")
        self.signals.source_changed.emit(camera)
        return True

    def disconnect(self, quiet=False) -> None:
        if self.camera is not None:
            description = self.camera.description
            try:
                self.camera.close()
                if not quiet:
                    print(f"Disconnected from {description}.")
            except Exception as e:  # noqa: BLE001
                error_print(f"Error disconnecting from {description}: {e}")
            self.signals.source_changed.emit(None)
        self.camera = None
        self.source = None

    def read(self) -> np.ndarray | None:
        if self.camera is None:
            return None
        error = None
        try:
            image = self.camera.read()
        except Exception as e:  # noqa: BLE001
            image, error = None, e
        if image is not None:
            self._read_failure_start = None
            self._warned_read_failure = False
            return image

        # No frame: warn once after a while and reconnect if it stays like that.
        # (OpenCV keeps reporting "opened" after a USB camera was unplugged.)
        now = time.time()
        if self._read_failure_start is None:
            self._read_failure_start = now
            return None
        failing_for_s = now - self._read_failure_start
        if (
            failing_for_s > config.WARN_AFTER_NO_FRAMES_S
            and not self._warned_read_failure
        ):
            self._warned_read_failure = True
            if error is not None:
                print(f"[Error] Reading the camera failed: {error}")
            else:
                print(f"[Problem] No image from the camera for {failing_for_s:.1f} s")
        if not self._is_connected():
            print("[Problem] Lost the connection to the camera")
            self.disconnect()
        elif failing_for_s > config.RECONNECT_AFTER_NO_FRAMES_S:
            print(f"[Problem] No image for {failing_for_s:.0f} s, reconnecting")
            self.disconnect()
        return None

    def run_self_correction_if_due(self) -> None:
        camera = self.camera
        if camera is None or not camera.supports_self_correction:
            return
        period = config.RUN_SELF_CORRECTION_EVERY_S
        if not period or time.time() < self.time_of_last_self_correction + period:
            return
        try:
            camera.run_self_correction()
            self.time_of_last_self_correction = time.time()
        except Exception as e:  # noqa: BLE001
            error_print(f"Error running the camera self-correction: {e}")
            if not self._is_connected():
                self.disconnect()

    def _is_connected(self) -> bool:
        try:
            return self.camera is not None and self.camera.is_connected()
        except Exception as e:  # noqa: BLE001
            error_print(f"Error checking the camera connection: {e}")
            return False


@dataclass
class SnapshotRequest:
    path_without_ending: object  # Path
    fmt: SnapshotFormat
    frames: int
    overwrite: bool


class AcquisitionLoop:
    """Camera thread: read -> background -> orient -> average -> color map -> hand over."""

    def __init__(self, settings: Settings, shared: SharedData, signals: AppSignals):
        self.settings = settings
        self.shared = shared
        self.signals = signals
        self.camera = CameraHandler(signals)
        self.recorder = VideoRecorder(on_finished=self._on_recording_finished)
        self._save_executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="snapshot-save"
        )
        self._reconnect_requested = True
        self._showing_disconnected = False
        self._applied_controls = {}
        self._background_until = 0.0
        self._peak_hold = None
        self._background = None
        self._background_rejected = False
        self._display_average = RollingAverage()
        self._analysis_average = RollingAverage()
        self._snapshot_request = None
        self._snapshot_raw = []
        self._snapshot_minus_bg = []
        self._background_frames_needed = False
        self._background_until = 0.0
        self._background_frames = []
        self._power_episode = None  # (start time, peak %) while above the allowed power
        self._fps_counter = 0
        self._fps_clock = time.perf_counter()
        self._fps = None
        self._last_status_time = float("-inf")
        self._last_status = None
        self._last_fit_submit = float("-inf")
        self._overlay_key = None
        self._overlay = None
        self._fit_colors = tuple(
            parse_color_to_rgb(c) for c in config.FIT_ELLIPSE_COLORS
        )
        self.reset_display()

    # --- requests from the GUI thread ---

    def reset_peak_hold(self) -> None:
        """Forget the brightest pixel seen so far (power bar peak line)."""
        self._peak_hold = None

    def request_reconnect(self) -> None:
        self._reconnect_requested = True

    def request_snapshot(self, path_without_ending, fmt, frames, overwrite) -> None:
        self._snapshot_raw, self._snapshot_minus_bg = [], []
        self._snapshot_request = SnapshotRequest(
            path_without_ending, fmt, frames, overwrite
        )

    def request_background(self, seconds: float) -> None:
        """Average the frames of the next ``seconds`` (at least one frame)."""
        self._background_frames = []
        self._background_until = time.perf_counter() + max(0.0, float(seconds))
        self._background_frames_needed = True

    def background_exists(self) -> bool:
        camera = self.camera.camera
        return camera is not None and background_path(camera.type_name).exists()

    @property
    def fps(self):
        return self._fps

    def shutdown(self) -> None:
        self.recorder.stop()
        self._save_executor.shutdown(wait=True)
        self.camera.disconnect()

    # --- the loop ---

    def step(self) -> None:
        settings = self.settings
        if settings.window_minimized and not self.recorder.is_recording:
            time.sleep(config.MINIMIZED_SLEEP_S)
            return

        if self._reconnect_requested:
            self._reconnect_requested = False
            self.camera.disconnect()
            self.reset_display()
            self._showing_disconnected = False
            self._applied_controls = {}
        if not self.camera.connected:
            if self.camera.connect(settings.source):
                self.reset_display()
                self._showing_disconnected = False
            else:
                if not self._showing_disconnected:
                    self.reset_display()
                    self._showing_disconnected = True
                time.sleep(0.1)
                return

        self.camera.run_self_correction_if_due()
        raw = self.camera.read()
        camera = self.camera.camera
        if raw is None or camera is None:
            time.sleep(0.005)  # don't spin at 100 % CPU while a camera sends nothing
            return
        self._apply_camera_controls(camera)
        raw = self._correct_dead_pixels(raw)
        scale = PowerScale(camera.zero_level, camera.full_scale)
        self.shared.power_scale.set(scale)
        max_percent = float(scale.to_percent(raw.max()))
        self._track_power(max_percent)
        if self._peak_hold is None or max_percent > self._peak_hold:
            self._peak_hold = max_percent
        # median and 5th percentile of a pixel sample (fast) for the power bar
        low, median = np.percentile(raw[::4, ::4], (5, 50))
        pixel_percent = (float(scale.to_percent(low)), float(scale.to_percent(median)))

        background = self._valid_background(raw)
        minus_bg = (
            np.subtract(raw, background, dtype=np.float32)
            if background is not None
            else None
        )
        self.shared.background_subtracted.set(minus_bg is not None)

        self._collect_background_frame(raw)
        oriented_raw = orient(raw, settings.rotation_deg, settings.mirror)
        oriented = (
            orient(minus_bg, settings.rotation_deg, settings.mirror)
            if minus_bg is not None
            else oriented_raw
        )
        self._collect_snapshot_frame(oriented_raw, minus_bg, settings)

        display_frame = self._display_average.add(
            oriented, settings.display_average_frames
        )
        analysis_frame = self._analysis_average.add(
            oriented, settings.analysis_average_frames
        )
        self.shared.analysis_frame.set(analysis_frame)
        self.shared.display_frame.set(display_frame)
        self._submit_fit_job(analysis_frame)

        limits = colormap_limits(
            display_frame,
            settings.colormap_mode,
            scale,
            minus_bg is not None,
            settings.colormap_custom_percent,
        )
        rgb = apply_colormap(display_frame, limits, settings.colormap)
        self.recorder.add(oriented_raw, rgb)
        self._draw_fit_overlay(rgb)
        if camera.is_simulated:
            draw_text_box_multiline(rgb, config.SIMULATED_TEXT, origin=(12, 16), pad=6)
        self.shared.display_rgb.set(rgb)

        self._count_fps()
        self._emit_status(
            max_percent, limits, scale, minus_bg is not None, pixel_percent
        )

    def reset_display(self) -> None:
        """Forget everything that belongs to the previous camera or connection."""
        self._background = None  # backgrounds are per camera type
        self._background_rejected = False
        self._display_average.reset()
        self._analysis_average.reset()
        self.shared.display_rgb.set(no_camera_image())
        self.shared.analysis_frame.set(None)
        self.shared.display_frame.set(None)
        self.shared.fit_job.set(None)
        self.shared.fit_result.set(None)
        self.shared.fit_epoch.set(self.shared.fit_epoch.get() + 1)
        self._fps = None
        self._fps_counter = 0
        self._power_episode = None
        self._last_status = None
        if self._snapshot_request is not None or self._background_frames_needed:
            print("[Problem] Snapshot/background cancelled: the camera changed")
            self._snapshot_request = None
            self._background_frames_needed = False
            self.signals.action_finished.emit("snapshot")
            self.signals.action_finished.emit("background")

    # --- helpers ---

    def _valid_background(self, raw):
        if not self.settings.subtract_background:
            self._background_rejected = False
            return None
        if self._background_rejected:
            return None
        camera = self.camera.camera
        if camera is None:
            return None
        if self._background is None:
            self._background = load_background(camera.type_name)
        problem = None
        if self._background is None:
            problem = "Take a background first"
        elif self._background.shape != raw.shape:
            problem = "The background has a different size than the image. Retake it"
            self._background = None
        if problem:
            print(f"[Problem] {problem}")
            self._background_rejected = True
            self.signals.background_switched_off.emit()
            return None
        return self._background

    def _collect_background_frame(self, raw) -> None:
        if not self._background_frames_needed:
            return
        self._background_frames.append(raw.copy())
        if time.perf_counter() < self._background_until:
            return
        frames, self._background_frames = self._background_frames, []
        self._background_frames_needed = False

        camera = self.camera.camera
        if camera is None:
            return
        camera_type = camera.type_name

        def job():
            try:
                self._background = save_background(frames, camera_type)
                self._background_rejected = False
                print("Saved background")
            except Exception as e:  # noqa: BLE001
                error_print(f"Error saving the background: {e}")
            finally:
                self.signals.action_finished.emit("background")

        self._save_executor.submit(job)

    def _collect_snapshot_frame(self, oriented_raw, minus_bg, settings) -> None:
        request = self._snapshot_request
        if request is None:
            return
        self._snapshot_raw.append(oriented_raw.copy())
        if minus_bg is not None:
            self._snapshot_minus_bg.append(
                orient(minus_bg, settings.rotation_deg, settings.mirror)
            )
        if len(self._snapshot_raw) < request.frames:
            return
        raw_frames, self._snapshot_raw = self._snapshot_raw, []
        minus_bg_frames, self._snapshot_minus_bg = self._snapshot_minus_bg, []
        self._snapshot_request = None
        scale = self.shared.power_scale.get()
        info = self.snapshot_info()
        custom = settings.colormap_custom_percent

        def job():
            try:
                raw = average_frames(raw_frames)
                # bg-subtracted only if it was on for the whole averaging period:
                minus = (
                    average_frames(minus_bg_frames)
                    if len(minus_bg_frames) == len(raw_frames)
                    else None
                )
                shown = minus if minus is not None else raw
                limits = colormap_limits(
                    shown, settings.colormap_mode, scale, minus is not None, custom
                )
                path = save_snapshot(
                    request.path_without_ending,
                    request.fmt,
                    apply_colormap(shown, limits, settings.colormap),
                    raw,
                    minus,
                    info,
                    request.overwrite,
                )
                self.signals.print_html.emit(saved_path_html(path))
            except Exception as e:  # noqa: BLE001
                error_print(f"Error saving the snapshot: {e}")
            finally:
                self.signals.action_finished.emit("snapshot")

        self._save_executor.submit(job)

    def snapshot_info(self) -> dict:
        """What is stored next to the image data: camera, fit, settings, time."""
        settings = self.settings
        camera = self.camera.camera
        fit = self.shared.fit_result.get()
        scale = self.shared.power_scale.get()
        info: dict[str, object] = {
            "time": timestamp(),
            "camera": camera.description if camera else None,
            "pixel_size_um": settings.pixel_size_um,
            "power_zero_level": scale.zero_level,  # raw value = 0 %
            "power_full_scale": scale.full_scale,  # raw value = 100 %
            "background_subtracted": bool(self.shared.background_subtracted.get()),
            "display_average_frames": settings.display_average_frames,
            "analysis_average_frames": settings.analysis_average_frames,
            "rotation_deg": settings.rotation_deg,
            "mirror": settings.mirror,
        }
        if fit is not None and settings.fit_enabled:
            summary = FitSummary.from_fit(fit, settings.pixel_size_um)
            info["fit"] = {
                "d_short_um": summary.d_short_um,
                "d_long_um": summary.d_long_um,
                "ellipticity": summary.ellipticity,
                "angle_deg": summary.angle_deg,
                "center_x_px": summary.center_x_px,
                "center_y_px": summary.center_y_px,
                "error_percent": summary.error_percent,
            }
        return info

    def _apply_camera_controls(self, camera) -> None:
        """Send changed exposure/gain to the camera (always from this thread)."""
        for name, unit in (
            ("exposure", camera.exposure_unit),
            ("gain", camera.gain_unit),
        ):
            value = getattr(self.settings, name)
            if (
                unit is None
                or value is None
                or self._applied_controls.get(name) == value
            ):
                continue
            self._applied_controls[name] = value
            try:
                getattr(camera, f"set_{name}")(value)
            except Exception as e:  # noqa: BLE001
                print(f"[Problem] Could not set the {name} to {value} {unit}: {e}")

    def _correct_dead_pixels(self, raw):
        """Replace marked dead/hot pixels by the median of their neighbors."""
        pixels = self.settings.dead_pixels
        if not self.settings.correct_dead_pixels or not pixels:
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

    def _submit_fit_job(self, frame) -> None:
        settings = self.settings
        if not settings.fit_enabled or self.shared.fit_job.get() is not None:
            return
        now = time.perf_counter()
        if now - self._last_fit_submit < 1.0 / config.FIT_MAX_RATE_HZ:
            return
        self._last_fit_submit = now
        h, w = frame.shape[:2]
        x0, y0, x1, y1 = 0, 0, w, h
        bounds = None
        if settings.use_roi and settings.roi_rect is not None:
            rx, ry, rw, rh = settings.roi_rect
            pad_x, pad_y = int(rw * 0.2), int(rh * 0.2)  # fit a bit around the ROI
            x0, y0 = max(0, rx - pad_x), max(0, ry - pad_y)
            x1, y1 = min(w, rx + rw + pad_x), min(h, ry + rh + pad_y)
            if x1 - x0 < 8 or y1 - y0 < 8:
                return
            # the center must stay inside the ROI (crop coordinates)
            bounds = (rx - x0, rx - x0 + rw, ry - y0, ry - y0 + rh)
        self.shared.fit_job.set(
            FitJob(
                epoch=self.shared.fit_epoch.get(),
                image=frame[y0:y1, x0:x1].copy(),
                x0=x0,
                y0=y0,
                center_bounds=bounds,
            )
        )

    def _draw_fit_overlay(self, rgb) -> None:
        settings = self.settings
        fit = self.shared.fit_result.get()
        if not (settings.fit_enabled and settings.show_fit) or fit is None:
            return
        _amp, x, y, d_x, d_y, angle_rad, *_ = fit
        angle_deg = float(np.degrees(angle_rad))
        key = (
            rgb.shape[:2],
            *(round(float(v), 2) for v in (x, y, d_x, d_y, angle_deg)),
        )
        if key != self._overlay_key:
            self._overlay = build_two_tone_fit_ellipse_overlay(
                rgb.shape,
                x,
                y,
                d_x / 2,
                d_y / 2,
                angle_deg,
                dash_period=config.FIT_ELLIPSE_DASH_PERIOD,
                dash_on=config.FIT_ELLIPSE_DASH_PERIOD / 2,
                thickness=config.FIT_ELLIPSE_THICKNESS,
                line_type=cv2.LINE_8,
            )
            self._overlay_key = key
        blend_cached_two_tone_fit_ellipse_inplace(
            rgb,
            self._overlay,
            self._fit_colors[0],
            self._fit_colors[1],
            config.FIT_ELLIPSE_ALPHA,
        )

    def _track_power(self, max_percent) -> None:
        """Print when the power goes above the allowed maximum and how high it got."""
        limit = config.MAX_POWER_ALLOWED_PERCENT
        if max_percent >= limit:
            if self._power_episode is None:
                self._power_episode = (time.time(), max_percent)
                print(f"[Warning] Power above {limit:g} %: {max_percent:.1f} %")
            else:
                start, peak = self._power_episode
                self._power_episode = (start, max(peak, max_percent))
        elif self._power_episode is not None:
            start, peak = self._power_episode
            self._power_episode = None
            print(
                f"[Warning] Power was above {limit:g} % for {time.time() - start:.1f} s, "
                f"highest: {peak:.1f} %"
            )

    def _count_fps(self) -> None:
        self._fps_counter += 1
        if self._fps_counter >= config.FPS_AVERAGING_FRAMES:
            now = time.perf_counter()
            self._fps = self._fps_counter / max(now - self._fps_clock, 1e-9)
            self._fps_clock = now
            self._fps_counter = 0
        elif self._fps_counter == 1 and self._fps is None:
            self._fps_clock = time.perf_counter()

    def _emit_status(
        self, max_percent, limits, scale, background_subtracted, pixel_percent
    ) -> None:
        now = time.perf_counter()
        if now - self._last_status_time < config.STATUS_UPDATE_PERIOD_S:
            return
        fit_texts = ("", "", "")
        fit = self.shared.fit_result.get()
        if self.settings.fit_enabled and fit is not None:
            settings = self.settings
            fit_texts = FitSummary.from_fit(fit, settings.pixel_size_um).texts()
        low, high = (float(scale.to_percent(v, background_subtracted)) for v in limits)
        status = Status(
            max_percent=max_percent,
            fps=float(round_significant(self._fps, 2)) if self._fps else None,
            fit_fps=self.shared.fit_fps.get() if self.settings.fit_enabled else None,
            fit_texts=fit_texts,
            image_range_percent=(low, high),
            low_percent=pixel_percent[0],
            peak_hold_percent=self._peak_hold,
            second_moment_texts=self._second_moments(),
            median_percent=pixel_percent[1],
        )
        if status != self._last_status:
            self.signals.status.emit(status)
            self._last_status = status
            self._last_status_time = now

    def _second_moments(self) -> tuple[str, str]:
        """ISO 11146 D4σ widths of the ROI (analysis frame) as title texts."""
        settings = self.settings
        if not settings.second_moments_enabled:
            self.shared.second_moments.set(None)
            return ("", "")
        frame = self.shared.analysis_frame.get()
        if frame is None:
            return ("", "")
        crop = frame
        if settings.use_roi and settings.roi_rect is not None:
            x, y, w, h = settings.roi_rect
            crop = frame[max(0, y) : max(0, y + h), max(0, x) : max(0, x + w)]
        moments = second_moment_widths(crop) if crop.size else None
        if moments is None:
            self.shared.second_moments.set(None)
            return ("", "")
        um = settings.pixel_size_um
        major, minor = moments.d_major * um, moments.d_minor * um
        self.shared.second_moments.set({"d4s_major_um": major, "d4s_minor_um": minor})
        angle = np.degrees(moments.angle_rad) % 180
        full = (
            "D4σ (ISO 11146, = 1/e² for a Gaussian) Minor|Major [µm]: "
            f"{minor:.0f} | {major:.0f} | Angle: {angle:.1f}°"
        )
        return (full, f"D4σ [µm]: {minor:.0f}|{major:.0f}")

    def _on_recording_finished(self, path) -> None:
        recorder = self.recorder
        dropped = (
            f", {recorder.frames_dropped} dropped (disk too slow)"
            if recorder.frames_dropped
            else ""
        )
        print(f"Recorded {recorder.frames_written} frames{dropped}")
        self.signals.print_html.emit(saved_path_html(path))
        self.signals.action_finished.emit("recording")


class FitLoop:
    """Fit thread: fits the newest FitJob in a worker process (keeps the GUI responsive)."""

    def __init__(self, settings: Settings, shared: SharedData):
        self.settings = settings
        self.shared = shared
        self._executor = None
        self._executor_broken = False
        self._fit_count = 0
        self._fit_clock = time.perf_counter()

    def step(self) -> None:
        if self.settings.window_minimized or not self.settings.fit_enabled:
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
            result = self._fit(job)
        except Exception as e:  # noqa: BLE001
            error_print(f"Error during the fit: {e}")
            time.sleep(0.1)
            return
        if job.epoch != self.shared.fit_epoch.get():
            return  # the camera or settings changed meanwhile
        self.shared.fit_result.set(result)
        self.shared.fit_result_time.set(
            time.time() if result is not None else float("-inf")
        )
        self._count_fit()

    def shutdown(self) -> None:
        if self._executor is not None:
            self._executor.shutdown(wait=False, cancel_futures=True)
        self._executor = None

    def _fit(self, job: FitJob):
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

        args = (image, config.FIT_MAX_EVALUATIONS, guess, bounds_x, bounds_y)
        result = self._run(args)
        if result is None:
            return None
        result = list(result)
        result[1] = downscaled_to_full_px(result[1], sx) + job.x0
        result[2] = downscaled_to_full_px(result[2], sy) + job.y0
        result[3] *= sx
        result[4] *= sy
        return tuple(result)

    def _run(self, args):
        executor = self._get_executor()
        if executor is not None:
            try:
                # by name: the GUI process never has to import Numba/SciPy
                return executor.submit(call_by_name, *_FIT_FUNCTION, *args).result()
            except Exception as e:  # noqa: BLE001
                print(
                    f"[Warning] Fit worker process failed ({e}); fitting in this thread (slower)"
                )
                self._executor_broken = True
                self.shutdown()
        return call_by_name(*_FIT_FUNCTION, *args)

    def _get_executor(self):
        if self._executor is None and not self._executor_broken:
            self._executor = ProcessPoolExecutor(
                max_workers=1,
                mp_context=multiprocessing.get_context("spawn"),
                initializer=clean_sys_path,
            )
        return self._executor

    def _count_fit(self) -> None:
        self._fit_count += 1
        if self._fit_count >= config.FIT_FPS_AVERAGING_FITS:
            now = time.perf_counter()
            fit_fps = self._fit_count / max(now - self._fit_clock, 1e-9)
            self.shared.fit_fps.set(float(round_significant(fit_fps, 2)))
            self._fit_clock = now
            self._fit_count = 0


class MetricsLoop:
    """Samples ROI width, power and position every ``METRICS_COLLECT_PERIOD_S`` for the
    metrics plots and, while one runs, for a stability measurement."""

    def __init__(self, settings: Settings, shared: SharedData):
        self.settings = settings
        self.shared = shared
        self.stability = StabilityRun()
        self._reset_requested = True
        n = config.METRICS_HISTORY_LENGTH
        self._history = {key: deque(maxlen=n) for key in METRIC_KEYS}
        self._t0 = None
        self._enable_time = float("-inf")

    def request_reset(self) -> None:
        self._reset_requested = True

    def step(self) -> None:
        if self._reset_requested:
            self._reset_requested = False
            self._t0 = None
            self._enable_time = time.time() + config.METRICS_FIT_WARMUP_S
            for values in self._history.values():
                values.clear()
            self.shared.metrics_series.set(None)

        time.sleep(config.METRICS_COLLECT_PERIOD_S)
        settings = self.settings
        if not (
            settings.metrics_enabled
            or settings.logging_enabled
            or self.stability.running
        ):
            return
        sample = self._sample()
        if sample is None:
            return
        now = time.time()
        if self._t0 is None:
            self._t0 = now
        sample["t"] = now - self._t0
        for key in METRIC_KEYS:
            self._history[key].append(sample.get(key, np.nan))
        self.shared.metrics_series.set(
            {k: np.asarray(v, np.float64) for k, v in self._history.items()}
        )
        self.shared.latest_metrics.set(dict(sample))
        self.stability.add(now, sample)

    def _sample(self) -> dict | None:
        """One sample: ROI max/mean/sum power, centroid and fit (if fresh)."""
        settings = self.settings
        frame = self.shared.analysis_frame.get()
        if frame is None:
            return None
        img_h, img_w = frame.shape[:2]
        x, y, w, h = (
            settings.roi_rect
            if settings.use_roi and settings.roi_rect
            else (0, 0, img_w, img_h)
        )
        x1, y1, x2, y2 = max(0, x), max(0, y), min(img_w, x + w), min(img_h, y + h)
        if x2 <= x1 or y2 <= y1:
            return None
        roi = frame[y1:y2, x1:x2].astype(np.float32)
        scale = self.shared.power_scale.get()
        subtracted = bool(self.shared.background_subtracted.get())
        sample = {
            "max": float(scale.to_percent(roi.max(), subtracted)),
            "mean": float(scale.to_percent(roi.mean(dtype=np.float64), subtracted)),
            "pixels": float(roi.size),
        }
        sample["sum"] = sample["mean"] * sample["pixels"] / 1000.0
        # power-weighted centroid above the ROI median (robust start for pointing)
        weights = np.maximum(roi - np.median(roi), 0)
        total = float(weights.sum())
        um = settings.pixel_size_um
        if total > 0:
            rows, cols = np.indices(weights.shape)
            sample["centroid_x_um"] = (float((cols * weights).sum()) / total + x1) * um
            sample["centroid_y_um"] = (float((rows * weights).sum()) / total + y1) * um
        else:
            sample["centroid_x_um"] = sample["centroid_y_um"] = np.nan

        sample["width_um"] = sample["fit_x_um"] = sample["fit_y_um"] = np.nan
        fit = self.shared.fit_result.get()
        fit_time = self.shared.fit_result_time.get()
        if (
            settings.fit_enabled
            and fit is not None
            and fit_time >= self._enable_time
            and time.time() - fit_time <= config.METRICS_FIT_FRESHNESS_S
        ):
            d_avg = 0.5 * (fit[3] + fit[4])
            if 0 < d_avg <= config.METRICS_WIDTH_MAX_FACTOR * max(x2 - x1, y2 - y1):
                summary = FitSummary.from_fit(fit, um)
                sample["width_um"] = d_avg * um
                sample["fit_x_um"] = fit[1] * um
                sample["fit_y_um"] = fit[2] * um
                sample["fit_d_short_um"] = summary.d_short_um
                sample["fit_d_long_um"] = summary.d_long_um
                sample["fit_ellipticity"] = summary.ellipticity
                sample["fit_angle_deg"] = summary.angle_deg
                sample["fit_error_percent"] = summary.error_percent
        sample.update(self.shared.second_moments.get() or {})
        return sample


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


class StabilityRun:
    """Records metrics for a set time, then reports statistics (pointing, power, width)."""

    def __init__(self):
        self.running = False
        self.duration_s = 0.0
        self.start_time = 0.0
        self.samples = []
        self._lock = threading.Lock()

    def start(self, duration_s: float) -> None:
        with self._lock:
            self.samples = []
            self.duration_s = float(duration_s)
            self.start_time = time.time()
            self.running = True

    def stop(self) -> None:
        self.running = False

    def add(self, now: float, sample: dict) -> None:
        if not self.running:
            return
        with self._lock:
            self.samples.append({**sample, "t": now - self.start_time})
        if now - self.start_time >= self.duration_s:
            self.running = False

    @property
    def progress(self) -> float:
        if self.duration_s <= 0:
            return 0.0
        elapsed = time.time() - self.start_time if self.running else self.duration_s
        return min(1.0, elapsed / self.duration_s)

    def series(self) -> dict:
        with self._lock:
            samples = list(self.samples)
        return {
            key: np.asarray([s.get(key, np.nan) for s in samples], np.float64)
            for key in METRIC_KEYS
        }


_FIT_FUNCTION = ("analysis.fitting", "fit_2d_gaussian")


def no_camera_image() -> np.ndarray:
    image = np.zeros(NO_CAMERA_IMAGE_SHAPE, dtype=np.uint8)
    text = "No Camera Connected"
    font, size, thickness = cv2.FONT_HERSHEY_SIMPLEX, 1.6, 4
    (text_w, text_h), _ = cv2.getTextSize(text, font, size, thickness)
    origin = ((image.shape[1] - text_w) // 2, (image.shape[0] + text_h) // 2)
    cv2.putText(
        image, text, origin, font, size, (255, 255, 255), thickness, cv2.LINE_AA
    )
    return image
