"""Writing files: snapshots, background, annotated screenshots and video recordings."""

from __future__ import annotations  # Camera only in annotations: see TYPE_CHECKING

import json
import logging
import queue
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from datetime import datetime
from enum import Enum
from html import escape
from math import isfinite
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING

import cv2
import numpy as np
import tifffile
from src import config
from src.analysis.processing import PowerScale

log = logging.getLogger(__name__)

if TYPE_CHECKING:
    # imported lazily: the cameras package imports this module (simulated camera)
    from cameras.base import Camera


class SnapshotFormat(Enum):
    """(dropdown text, file ending). The TIFFs hold a color image first (that is what
    Windows Explorer previews) and the raw data on the following pages."""

    TIFF = ("TIFF: color + raw data", ".tif")
    PNG = ("PNG: color image only", ".png")

    @property
    def label(self) -> str:
        return self.value[0]

    @property
    def ending(self) -> str:
        return self.value[1]


class RecordingFormat(Enum):
    RAW_TIFF = ("Raw TIFF (all bits)", ".tif")
    COLOR_MP4 = ("Color MP4 (as shown, small)", ".mp4")

    @property
    def label(self) -> str:
        return self.value[0]

    @property
    def ending(self) -> str:
        return self.value[1]


def resolve_save_path(text: str | Path, group: str = "") -> Path:
    """Resolve relative names under the given capture subgroup."""
    path = Path(str(text).strip() or "capture").expanduser()
    return path if path.is_absolute() else config.CAPTURES_DIR / group / path


def unique_path(
    path_without_ending: Path, ending: str, overwrite: bool = False
) -> Path:
    """``path + ending``; with ``overwrite=False`` adds _0, _1, ... if the file exists."""
    path = path_without_ending.with_name(path_without_ending.name + ending)
    if overwrite:
        return path
    i = 0
    while path.exists():
        path = path_without_ending.with_name(f"{path_without_ending.name}_{i}{ending}")
        i += 1
    return path


def strip_ending(path: Path, endings: list[str]) -> Path:
    name = path.name
    for ending in sorted(endings, key=len, reverse=True):
        if name.lower().endswith(ending):
            return path.with_name(name[: -len(ending)])
    return path


def save_snapshot(
    path_without_ending: Path,
    fmt: SnapshotFormat,
    rgb: np.ndarray,
    raw: np.ndarray,
    raw_minus_background: np.ndarray | None,
    info: dict[str, object],
    overwrite: bool = False,
) -> Path:
    """Save one snapshot. ``info`` (fit, signal, settings, ...) is stored as JSON."""
    path = unique_path(path_without_ending, fmt.ending, overwrite)
    path.parent.mkdir(parents=True, exist_ok=True)
    description = json.dumps({"camaconda_snapshot": info}, default=str)
    if fmt is SnapshotFormat.TIFF:
        with tifffile.TiffWriter(path) as tif:
            pages = [(rgb, "rgb", "Color image as shown")]
            pages.append((raw, "minisblack", "Raw"))
            if raw_minus_background is not None:
                pages.append(
                    (raw_minus_background, "minisblack", "Raw minus background")
                )
            for i, (data, photometric, title) in enumerate(pages):
                tif.write(
                    data,
                    photometric=photometric,
                    description=description if i == 0 else title,
                    metadata=None,
                    extratags=(
                        _windows_info("Camaconda snapshot", _SNAPSHOT_COMMENT)
                        if i == 0
                        else ()
                    ),
                )
    elif fmt is SnapshotFormat.PNG:
        if not cv2.imwrite(str(path), cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)):
            raise OSError(f"Could not write PNG image to {path}")
        path.with_name(path.name + ".json").write_text(description, encoding="utf-8")
    return path


def notify_saved(title: str, message: str, path: Path) -> None:
    """Show a clickable PyApp notification without blocking acquisition or the GUI.

    Parameters
    ----------
    title
        Completed operation.
    message
        Summary of the saved data.
    path
        Finalized output file to open on click.
    """
    import pyapp_api

    if pyapp_api.launched():
        worker = threading.Thread(
            target=pyapp_api.notify,
            args=(title, message),
            kwargs={"open_path": str(path.absolute())},
            name="save-notification",
            daemon=True,
        )
        try:
            worker.start()
        except RuntimeError as error:
            log.warning(f"Could not start save notification: {error}")


def saved_path_html(path: Path) -> str:
    """Terminal message with clickable file and folder links."""
    path = Path(path).resolve()
    file_link = f'<a href="{path.as_uri()}">{escape(path.name)}</a>'
    folder_link = f'<a href="{path.parent.as_uri()}">{escape(str(path.parent))}</a>'
    return f"Saved {file_link} in {folder_link}"


def camera_data_path(camera: Camera) -> Path:
    module = type(camera).__module__.split(".")
    backend = module[-2] if len(module) > 2 else module[-1]
    return config.CAMERA_DATA_DIR / backend / camera.calibration_key


def load_dead_pixels(camera: Camera) -> tuple[tuple[int, int], ...]:
    path = camera_data_path(camera) / "dead_pixels.json"
    try:
        pixels = json.loads(path.read_text(encoding="utf-8"))
        return tuple(
            (row, col)
            for row, col in pixels
            if isinstance(row, int) and isinstance(col, int) and row >= 0 and col >= 0
        )
    except (OSError, TypeError, ValueError):
        return ()


def save_dead_pixels(camera: Camera, pixels: tuple[tuple[int, int], ...]) -> None:
    _write_calibration_json(camera_data_path(camera) / "dead_pixels.json", pixels)


def load_camera_limits(camera: Camera) -> None:
    camera.default_power_scale = (camera.zero_level, camera.full_scale)
    path = camera_data_path(camera) / "limits.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not isinstance(data, dict):
        return
    warning_enabled = data.get("power_warning_enabled")
    if isinstance(warning_enabled, bool):
        camera.power_warning_enabled = warning_enabled
    # the high signal warning level is not remembered: each connection starts at the
    # camera's own (see settings.py), so an accidental change can't stick
    for name in ("run_self_correction_every_s",):
        value = data.get(name)
        if isinstance(value, (int, float)) and 0 <= value and isfinite(value):
            setattr(camera, name, float(value))
    zero, full = data.get("zero_level"), data.get("full_scale")
    if (
        isinstance(zero, (int, float))
        and isinstance(full, (int, float))
        and isfinite(zero)
        and isfinite(full)
        and full > zero
    ):
        camera.zero_level, camera.full_scale = float(zero), float(full)


def save_camera_limits(camera: Camera) -> None:
    """Save per-camera overrides in the camera data folder's limits.json."""
    data: dict[str, float | bool] = {
        "run_self_correction_every_s": camera.run_self_correction_every_s,
    }
    if (camera.zero_level, camera.full_scale) != camera.default_power_scale:
        data["zero_level"] = camera.zero_level
        data["full_scale"] = camera.full_scale
    if camera.power_warning_enabled != type(camera).power_warning_enabled:
        data["power_warning_enabled"] = camera.power_warning_enabled
    _write_calibration_json(camera_data_path(camera) / "limits.json", data)


def background_path(camera: Camera) -> Path:
    return camera_data_path(camera) / "background.tiff"


def save_background(
    frames: list[np.ndarray],
    camera: Camera,
    conditions: dict[str, float | str] | None = None,
) -> np.ndarray:
    """Average ``frames``, save them as this camera's background and return it.

    Parameters
    ----------
    frames
        Frames of equal shape; averaged in float64, stored as float32.
    camera
        Camera whose data folder receives ``background.tiff``.
    conditions
        Camera settings during the capture (see `save_background_image`).
    """
    background = np.mean(np.stack(frames).astype(np.float64), axis=0)
    return save_background_image(background, camera, conditions)


def save_background_image(
    background: np.ndarray,
    camera: Camera,
    conditions: dict[str, float | str] | None = None,
) -> np.ndarray:
    """Save an averaged background (as float32) for ``camera`` and return it.

    Parameters
    ----------
    background
        The averaged image.
    camera
        Camera whose data folder receives ``background.tiff``.
    conditions
        Camera settings during the capture, e.g. ``{"exposure": 250.0,
        "exposure_unit": "us"}``; stored in the file and returned by `read_background`.
    """
    background = np.asarray(background).astype(np.float32)
    path = background_path(camera)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, suffix=".tiff", delete=False) as temporary:
        draft = Path(temporary.name)
    try:
        tifffile.imwrite(
            draft,
            background,
            compression="zlib",
            description=json.dumps({_BACKGROUND_KEY: conditions or {}}),
            metadata=None,
        )
        draft.replace(path)
    finally:
        draft.unlink(missing_ok=True)
    return background


def load_background(camera: Camera) -> np.ndarray | None:
    """This camera's background as float32, or None if none was saved."""
    loaded = read_background(camera)
    return None if loaded is None else loaded[0]


def read_background(
    camera: Camera,
) -> tuple[np.ndarray, dict[str, float | str]] | None:
    """(background as float32, capture conditions), or None if none was saved.

    The conditions are empty for backgrounds saved without them.

    Raises
    ------
    OSError, ValueError
        If the file can't be read (``tifffile.TiffFileError`` is a ValueError).
    """
    path = background_path(camera)
    if not path.exists():
        return None
    with tifffile.TiffFile(path) as tif:
        image = tif.asarray().astype(np.float32)
        page = tif.pages[0] if tif.pages else None
        description = page.description if isinstance(page, tifffile.TiffPage) else ""
    stored: object = None
    try:
        decoded: object = json.loads(description)
        if isinstance(decoded, dict):
            stored = decoded.get(_BACKGROUND_KEY)
    except ValueError:
        pass
    conditions: dict[str, float | str] = {
        str(key): value
        for key, value in (stored.items() if isinstance(stored, dict) else ())
        if isinstance(value, (int, float, str)) and not isinstance(value, bool)
    }
    return image, conditions


def video_description(
    zero_level: float,
    full_scale: float,
    fps: float,
    info: Mapping[str, object] | None = None,
) -> str:
    """JSON stored in the first page of a raw recording.

    Holds the signal scale, the frame rate and, if given, ``info``: the camera and
    analysis settings at the start (as in snapshots), under ``"settings"``.
    """
    values: dict[str, object] = {
        "zero_level": float(zero_level),
        "full_scale": float(full_scale),
        "fps": float(fps),
    }
    if info:
        values["settings"] = info
    return json.dumps({"camaconda_video": values}, default=str)


def timestamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class VideoRecorder:
    """Records frames in a background thread so the camera loop never waits for the disk.

    ``add`` is called with every new frame; it keeps every n-th one and stops by itself
    after ``max_seconds`` (0 = no limit). ``on_finished(path)`` is called from the writer
    thread when the recording ends. A raw TIFF recording can write a color MP4 of the
    same frames beside it (``also_mp4`` in `start`).
    """

    def __init__(self, on_finished: Callable[[Path], None] | None = None):
        self.on_finished = on_finished
        self._queue: queue.Queue[np.ndarray | None] = queue.Queue(
            maxsize=config.RECORDING_QUEUE_FRAMES
        )
        self._thread: threading.Thread | None = None
        self._buffer_limit = 1
        self._high_since: float | None = None
        self._warned_buffer = False
        self._accepting = False
        self._stopping = threading.Event()
        self._lock = threading.Lock()
        self.path: Path | None = None
        self.frames_written = 0
        self.frames_dropped = 0
        self.error: str | None = None  # why the last recording failed, if it did
        self.companion: VideoRecorder | None = None  # the MP4 beside a raw TIFF

    @property
    def is_recording(self) -> bool:
        return self._accepting

    @property
    def buffer_fraction(self) -> float:
        return self._queue.qsize() / self._buffer_limit

    def health(self) -> str:
        """Elapsed recording time, average written FPS, buffer use and drops."""
        if not self._accepting:
            return ""
        elapsed = max(0.001, time.perf_counter() - self._start_time)
        minutes, seconds = divmod(int(elapsed), 60)
        return (
            f"REC {minutes // 60:02}:{minutes % 60:02}:{seconds:02}  "
            f"{self.frames_written / elapsed:.1f} fps  "
            f"Buffer {self.buffer_fraction:.0%}  Dropped {self.frames_dropped}"
        )

    @property
    def is_finishing(self) -> bool:
        """Stopped, but the writer is still saving queued frames."""
        thread = self._thread
        return not self._accepting and thread is not None and thread.is_alive()

    def start(
        self,
        path_without_ending: Path,
        fmt: RecordingFormat,
        scale: PowerScale,
        fps: float,
        max_seconds: float = 0.0,
        every_nth: float | str = 1,
        overwrite: bool = False,
        info: Mapping[str, object] | None = None,
        signature: tuple[object, ...] | None = None,
        also_mp4: bool = False,
    ) -> Path:
        """Start writing; returns the file. ``also_mp4``: a raw TIFF gets a color MP4."""
        self.stop()
        self.path = unique_path(path_without_ending, fmt.ending, overwrite)
        self.companion = None
        if also_mp4 and fmt is RecordingFormat.RAW_TIFF:
            self.companion = VideoRecorder()
            self.companion.start(
                self.path.with_suffix(""),
                RecordingFormat.COLOR_MP4,
                scale,
                fps,
                max_seconds,
                every_nth,
                overwrite=True,  # the TIFF's name is already free or chosen
                signature=signature,
            )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fmt = fmt
        self._signature = signature
        self._layout: tuple[object, ...] | None = None
        self._every_nth = max(1, int(every_nth))
        self._max_seconds = float(max_seconds)
        self._frame_counter = 0
        self._high_since = None
        self._warned_buffer = False
        self._start_time = time.perf_counter()
        self.frames_written = 0
        self.frames_dropped = 0
        self.error = None
        self._queue = queue.Queue(maxsize=config.RECORDING_QUEUE_FRAMES)
        self._stopping = threading.Event()
        self._thread = threading.Thread(
            target=self._write_loop,
            args=(self.path, fmt, scale, max(1.0, fps / self._every_nth), info),
            name="video-recorder",
            daemon=True,
        )
        self._accepting = True
        self._thread.start()
        return self.path

    def add(
        self,
        raw: np.ndarray,
        rgb: np.ndarray,
        *,
        signature: tuple[object, ...] | None = None,
    ) -> None:
        if not self._accepting:
            return
        if self.companion is not None:
            self.companion.add(raw, rgb, signature=signature)
        if self._expired():
            self.stop(wait=False)
            return
        frame = raw if self._fmt is RecordingFormat.RAW_TIFF else rgb
        layout = (self._fmt, raw.shape, raw.dtype, rgb.shape, rgb.dtype)
        if self._layout is None:
            self._layout = layout
            self._buffer_limit = max(
                1,
                min(
                    config.RECORDING_QUEUE_FRAMES,
                    config.RECORDING_QUEUE_BYTES // max(1, frame.nbytes),
                ),
            )
            if self._signature is None:
                self._signature = signature
        if layout != self._layout or signature != self._signature:
            self.stop(wait=False)
            log.warning("Recording stopped: camera settings or frame format changed")
            return
        self._frame_counter += 1
        if (self._frame_counter - 1) % self._every_nth:
            return
        # Only the acquisition thread enqueues, so a space cannot disappear
        # while we copy. The writer may free more slots.
        queued = self._queue.qsize()
        if queued >= 0.9 * self._buffer_limit:
            now = time.perf_counter()
            if self._high_since is None:
                self._high_since = now
            elif not self._warned_buffer and now - self._high_since >= 2:
                log.warning(
                    "Recording buffer at least 90% full for 2 s. Reduce the recording rate or use a faster disk."
                )
                self._warned_buffer = True
        else:
            self._high_since = None
            self._warned_buffer = False
        if queued >= self._buffer_limit:
            self.frames_dropped += 1
            return
        try:
            self._queue.put_nowait(np.array(frame, copy=True))
        except queue.Full:
            self.frames_dropped += 1

    def stop(self, wait: bool = True) -> None:
        """End the recording; the writer saves the queued frames first.

        With ``wait=False`` this returns at once, even while the queue is full.
        """
        with self._lock:
            self._accepting = False
            self._stopping.set()
            thread = self._thread
        if self.companion is not None:
            self.companion.stop(wait=wait)
        if wait and thread is not None and thread is not threading.current_thread():
            thread.join()

    def _write_loop(
        self,
        path: Path,
        fmt: RecordingFormat,
        scale: PowerScale,
        fps: float,
        info: Mapping[str, object] | None = None,
    ) -> None:
        writer = None
        try:
            if fmt is RecordingFormat.RAW_TIFF:
                writer = tifffile.TiffWriter(path)
                first = True
                for frame in self._queued_frames():
                    description = (
                        video_description(scale.zero_level, scale.full_scale, fps, info)
                        if first
                        else None
                    )
                    writer.write(
                        frame,
                        compression="zlib",
                        compressionargs={"level": 1},
                        predictor=frame.dtype.kind in "iu",
                        description=description,
                        metadata=None,
                        extratags=(
                            _windows_info("Camaconda recording", _RECORDING_COMMENT)
                            if first
                            else ()
                        ),
                    )
                    first = False
                    self.frames_written += 1
            else:
                for frame in self._queued_frames():
                    if writer is None:
                        h, w = frame.shape[:2]
                        fourcc = cv2.VideoWriter.fourcc(*"mp4v")
                        writer = cv2.VideoWriter(str(path), fourcc, float(fps), (w, h))
                        if not writer.isOpened():
                            writer = None
                            raise OSError("could not open the MP4 encoder")
                    writer.write(cv2.cvtColor(frame, cv2.COLOR_RGB2BGR))
                    self.frames_written += 1
        except Exception as e:  # noqa: BLE001
            self.error = str(e) or type(e).__name__
            self._accepting = False
        finally:
            try:
                if isinstance(writer, tifffile.TiffWriter):
                    writer.close()
                elif writer is not None:
                    writer.release()
            except OSError as error:
                self.error = self.error or f"could not finalize the file: {error}"
            finally:
                if self.error is not None and self.on_finished is None:
                    log.error(f"Recording failed: {self.error}")
                if self.on_finished is not None:
                    self.on_finished(path)

    def _expired(self) -> bool:
        return (
            self._max_seconds > 0
            and time.perf_counter() - self._start_time >= self._max_seconds
        )

    def _queued_frames(self) -> Iterator[np.ndarray]:
        """Queued frames until ``stop`` was called and the queue is empty."""
        while True:
            if self._accepting and self._expired():
                self.stop(wait=False)
            try:
                frame = self._queue.get(timeout=0.05)
            except queue.Empty:
                if self._stopping.is_set():
                    return
                continue
            if frame is not None:
                yield frame


# --- Private helpers ---


_BACKGROUND_KEY = "camaconda_background"
# shown by Windows Explorer under Properties > Details > Comments
_SNAPSHOT_COMMENT = (
    "Camaconda snapshot. Page 1: color image as shown. Page 2: camera counts "
    "(dead pixels replaced, averaged, rotated/mirrored as shown). Page 3, if present: "
    "page 2 minus the background. Time, camera, settings and fit: JSON in the "
    "description of page 1, e.g. in Python: "
    "tifffile.TiffFile(path).pages[0].description"
)
_RECORDING_COMMENT = (
    "Camaconda raw recording: one page per frame, camera counts (dead pixels "
    "replaced, averaged, rotated/mirrored as shown). Power scale, frame rate and "
    "settings: JSON in the description of page 1, e.g. in Python: "
    "tifffile.TiffFile(path).pages[0].description"
)
# Windows "XP" tags: UTF-16 text stored as BYTE values
_XP_TITLE_TAG, _XP_COMMENT_TAG, _XP_SUBJECT_TAG = 0x9C9B, 0x9C9C, 0x9C9F


def _windows_info(
    title: str, comment: str
) -> tuple[tuple[int, int, int, bytes, bool], ...]:
    """TIFF extra tags with the title, subject and comment Windows Explorer shows.

    Without them Explorer shows the JSON description as title and subject.
    """
    return tuple(
        _xp_tag(code, text)
        for code, text in (
            (_XP_TITLE_TAG, title),
            (_XP_SUBJECT_TAG, title),
            (_XP_COMMENT_TAG, comment),
        )
    )


def _xp_tag(code: int, text: str) -> tuple[int, int, int, bytes, bool]:
    data = (text + "\0").encode("utf-16-le")
    return (code, 1, len(data), data, True)


def _write_calibration_json(
    path: Path, data: dict[str, float | bool] | tuple[tuple[int, int], ...]
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        dir=path.parent, mode="w", encoding="utf-8", suffix=".json", delete=False
    ) as temporary:
        draft = Path(temporary.name)
    try:
        draft.write_text(json.dumps(data), encoding="utf-8")
        draft.replace(path)
    finally:
        draft.unlink(missing_ok=True)
