"""Connect, read and reconnect the camera for the acquisition loop."""

import logging
import time
from concurrent.futures import Future, ThreadPoolExecutor, wait

import numpy as np
from cameras import Camera, create_camera
from cameras.file_source import FILE_PREFIX, FileCamera
from pyapp.DONT_CHANGE.toolkit.log import PROBLEM
from src import config
from src.core.saving import load_camera_limits, load_dead_pixels
from src.core.state import AppSignals

log = logging.getLogger(__name__)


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
        now = time.monotonic()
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
        if not period or time.monotonic() < self.time_of_last_self_correction + period:
            return
        self.time_of_last_self_correction = time.monotonic()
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
