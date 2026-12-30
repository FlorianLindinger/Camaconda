"""Writing files: snapshots, background, annotated screenshots and video recordings."""

from __future__ import annotations  # Camera only in annotations: see TYPE_CHECKING

import csv
import json
import logging
import queue
import shutil
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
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
from src.analysis.processing import PowerScale, RollingAverage
from src.core.diff_reference import open_tiff
from src.core.recording_recovery import (
    INCOMPLETE,
    RunningRecording,
    end_tiff_after,
    is_video,
)
from src.core.session import captures_folder
from src.outputs import Overwrite, publish_numbered, staged_outputs, unique_path

log = logging.getLogger(__name__)

if TYPE_CHECKING:
    # imported lazily: the cameras package imports this module (simulated camera)
    from cameras.base import Camera


class SnapshotFormat(Enum):
    """(dropdown text, file endings: the main file first).

    The color + raw TIFF holds the color image first (that is what Windows Explorer
    previews) and the raw data on the following pages.
    """

    TIFF = ("TIFF: color + raw data", (".tif",))
    TIFF_PNG = ("TIFF + PNG: raw data and color image", (".tif", ".png"))
    PNG = ("PNG: color image only", (".png", ".png.json"))
    RAW_TIFF = ("TIFF: raw data only", (".tif",))
    NUMPY = ("NumPy .npz: raw data", (".npz", ".npz.json"))
    CSV = ("CSV: data as analyzed", (".csv", ".csv.json"))

    @property
    def label(self) -> str:
        return self.value[0]

    @property
    def ending(self) -> str:
        return self.value[1][0]

    @property
    def endings(self) -> tuple[str, ...]:
        """All files the format writes (``ending`` first)."""
        return self.value[1]


class RecordingFormat(Enum):
    RAW_TIFF_MP4 = ("Raw TIFF + color MP4", ".tif")
    RAW_TIFF = ("Raw TIFF (all bits)", ".tif")
    COLOR_MP4 = ("Color MP4 (no overlays, small)", ".mp4")
    COLOR_AVI = ("Color AVI (MJPG, no overlays)", ".avi")

    @property
    def label(self) -> str:
        return self.value[0]

    @property
    def ending(self) -> str:
        return self.value[1]

    @property
    def companions(self) -> tuple[str, ...]:
        return (self.ending + ".frames.csv",) + (
            (".mp4",) if self is RecordingFormat.RAW_TIFF_MP4 else ()
        )

    @property
    def raw(self) -> bool:
        """Writes the camera counts (a TIFF), not the colored image."""
        return self in (RecordingFormat.RAW_TIFF, RecordingFormat.RAW_TIFF_MP4)


def resolve_save_path(text: str | Path, group: str = "") -> Path:
    """Resolve relative names under the given subgroup of the session or captures."""
    path = Path(str(text).strip() or "capture").expanduser()
    return path if path.is_absolute() else captures_folder() / group / path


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
    overwrite: Overwrite = False,
    analyzed: np.ndarray | None = None,
) -> Path:
    """Save one snapshot and return its main file.

    Parameters
    ----------
    path_without_ending
        Where to save; the format adds the ending.
    fmt
        What to write; "TIFF + PNG" writes the PNG beside the TIFF.
    rgb
        The color image.
    raw, raw_minus_background
        Camera values, and those after background subtraction if there was one.
    info
        Fit, signal, settings, ...: stored as JSON, in a ``.json`` file beside formats
        without room for it (PNG, NumPy, CSV).
    overwrite
        Replace all or only confirmed files. The default finds a free number.
    analyzed
        Values the analysis used, for CSV; by default those without corrections
        beyond the background.
    """
    base = path_without_ending
    base.parent.mkdir(parents=True, exist_ok=True)
    description = json.dumps({"camaconda_snapshot": info}, default=str)
    path = base

    def publish(drafts: list[Path]) -> None:
        nonlocal path
        path = publish_numbered(drafts, base, fmt.endings, overwrite)

    # complete files only: a failed save leaves nothing behind and keeps the files it
    # would have replaced
    names = [base.with_name(base.name + ending) for ending in fmt.endings]
    with staged_outputs(*names, publish=publish) as drafts:
        main, beside = drafts[0], drafts[-1]
        if fmt in (
            SnapshotFormat.TIFF,
            SnapshotFormat.TIFF_PNG,
            SnapshotFormat.RAW_TIFF,
        ):
            pages = [] if fmt is SnapshotFormat.RAW_TIFF else [(rgb, "rgb", "Color")]
            pages.append((raw, "minisblack", "Raw"))
            if raw_minus_background is not None:
                pages.append(
                    (raw_minus_background, "minisblack", "Raw minus background")
                )
            description = json.dumps(
                {
                    "camaconda_snapshot": info,
                    "planes": [title for _, _, title in pages],
                },
                default=str,
            )
            with tifffile.TiffWriter(main) as tif:
                for i, (data, photometric, title) in enumerate(pages):
                    tif.write(
                        data,
                        photometric=photometric,
                        compression="zlib",
                        compressionargs={"level": 1},
                        predictor=data.dtype.kind in "iu",
                        description=description if i == 0 else title,
                        metadata=None,
                        extratags=(
                            _windows_info("Camaconda snapshot", _SNAPSHOT_COMMENT)
                            if i == 0 and fmt is not SnapshotFormat.RAW_TIFF
                            else ()
                        ),
                    )
        if fmt in (SnapshotFormat.PNG, SnapshotFormat.TIFF_PNG):
            png = beside if fmt is SnapshotFormat.TIFF_PNG else main
            # not imwrite: on Windows it cannot open paths with characters such as "ü"
            encoded, content = cv2.imencode(
                ".png", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
            )
            if not encoded:
                raise OSError(f"Could not write PNG image to {base}")
            png.write_bytes(content.tobytes())
        if fmt is SnapshotFormat.NUMPY:
            arrays = {"raw": raw}
            if raw_minus_background is not None:
                arrays["raw_minus_background"] = raw_minus_background
            with main.open("wb") as file:
                np.savez_compressed(file, **arrays)
        elif fmt is SnapshotFormat.CSV:
            if analyzed is None:
                analyzed = raw if raw_minus_background is None else raw_minus_background
            np.savetxt(main, analyzed, delimiter=",", fmt="%.6g")
        if fmt in (SnapshotFormat.PNG, SnapshotFormat.NUMPY, SnapshotFormat.CSV):
            beside.write_text(description, encoding="utf-8")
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
    folder = config.CAMERA_DATA_DIR / backend / camera.calibration_key
    return (
        folder / camera.raw_calibration_suffix
        if camera.raw_calibration_suffix
        else folder
    )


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
    for flag in ("power_warning_enabled", "power_messages_enabled"):
        value = data.get(flag)
        if isinstance(value, bool):
            setattr(camera, flag, value)
    for name in ("run_self_correction_every_s", "max_power_allowed_percent"):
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
    for name in (
        "power_warning_enabled",
        "power_messages_enabled",
        "max_power_allowed_percent",
    ):
        if getattr(camera, name) != getattr(type(camera), name):
            data[name] = getattr(camera, name)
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
        If the file can't be read.
    """
    path = background_path(camera)
    if not path.exists():
        return None
    with open_tiff(path) as tif:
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


def recording_memory_error(
    raw: np.ndarray, fmt: RecordingFormat, count: int
) -> str | None:
    """Explain when the requested rolling history and its sums exceed the budget."""
    if count <= 1:
        return None
    color = fmt is not RecordingFormat.RAW_TIFF
    per_frame = (raw.nbytes if fmt.raw else 0) + (3 * raw.size if color else 0)
    sums = 0
    if fmt.raw:
        sums += raw.size * RollingAverage.sum_dtype(raw.dtype, count).itemsize
    if color:
        sums += (
            raw.size * 3 * RollingAverage.sum_dtype(np.dtype(np.uint8), count).itemsize
        )
    total = sums + count * per_frame
    budget = config.RECORDING_AVERAGE_BYTES
    if total <= budget:
        return None
    limit = max(1, (budget - sums) // per_frame)
    return (
        f"Recording average needs {total / 1024**2:.1f} MiB "
        f"(limit {budget / 1024**2:g} MiB). Reduce averaging to {limit} frames or fewer."
    )


class VideoRecorder:
    """Records frames in a background thread so the camera loop never waits for the disk.

    ``add`` is called with every new frame; it can average the last frames, keeps every
    n-th one and stops by itself after ``max_seconds`` (0 = no limit). ``on_finished(path)``
    is called from the writer thread when the recording ends. "Raw TIFF + color MP4"
    writes the MP4 beside the TIFF under the same name.
    """

    def __init__(self, on_finished: Callable[[Path], None] | None = None):
        self.on_finished = on_finished
        self._queue: queue.Queue[
            tuple[np.ndarray, np.ndarray | None, int, float, int]
        ] = queue.Queue(maxsize=config.RECORDING_QUEUE_FRAMES)
        self._thread: threading.Thread | None = None
        self._buffer_limit = 1
        self._high_since: float | None = None
        self._warned_buffer = False
        self._accepting = False
        self._stopping = threading.Event()
        self._lock = threading.Lock()
        self._producer_lock = (
            threading.Lock()
        )  # cleanup waits for averaging, Stop never does
        self.path: Path | None = None
        self.recording_id = 0
        self._disk_status = ""
        self._disk_check = 0.0
        self._space_warned = False
        self.frames_written = 0
        self.frames_dropped = 0
        self.error: str | None = None  # why the last recording failed, if it did
        self.kept: Path | None = None  # main file of a failed recording, if usable
        self._good_drafts = 0  # finished files, the main one first
        #: the last recording reached its maximum length (not stopped early)
        self.completed = False
        self._fmt = RecordingFormat.RAW_TIFF
        self._raw_average = RollingAverage()
        self._rgb_average = RollingAverage()
        self._max_seconds = 0.0
        self._start_time = 0.0

    @property
    def is_recording(self) -> bool:
        return self._accepting

    @property
    def needs_color(self) -> bool:
        """Whether the next frame needs a color image for recording."""
        return (
            self._accepting
            and self._fmt is not RecordingFormat.RAW_TIFF
            and (self._average_frames > 1 or self._frame_counter % self._every_nth == 0)
        )

    @property
    def progress(self) -> float | None:
        """Fraction of the maximum length recorded; None without a maximum."""
        if not self._accepting or self._max_seconds <= 0:
            return None
        return min(1.0, (time.perf_counter() - self._start_time) / self._max_seconds)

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
            f"{self.frames_written / elapsed:.0f} fps  "
            f"Buffer {self.buffer_fraction:.0%}  Dropped {self.frames_dropped}{self._disk_status}"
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
        overwrite: Overwrite = False,
        info: Mapping[str, object] | None = None,
        signature: tuple[object, ...] | None = None,
        average_frames: int = 1,
    ) -> Path:
        """Start writing and return the planned path.

        If a name is taken or a confirmed file changes during capture, the final
        numbered path is available through ``path`` and ``on_finished``.

        ``average_frames``: each recorded frame is the mean of the last this many.
        """
        self.stop()
        self._base = path_without_ending
        self._overwrite = overwrite
        self.recording_id += 1
        self._disk_status = ""
        self._disk_check = 0.0
        self._space_warned = False
        self.path = unique_path(
            path_without_ending, fmt.ending, overwrite, fmt.companions
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fmt = fmt
        self._signature = signature
        self._layout: tuple[object, ...] | None = None
        self._color_shape: tuple[int, ...] | None = None
        self._every_nth = max(1, int(every_nth))
        self._average_frames = max(1, average_frames)
        self._raw_average.reset()
        self._rgb_average.reset()
        self._max_seconds = float(max_seconds)
        self._frame_counter = 0
        self._high_since = None
        self._warned_buffer = False
        self._start_time = time.perf_counter()
        self.frames_written = 0
        self.frames_dropped = 0
        self.error = None
        self.kept = None
        self._good_drafts = 0
        self.completed = False
        self._queue = queue.Queue(maxsize=config.RECORDING_QUEUE_FRAMES)
        self._stopping = threading.Event()
        self._thread = threading.Thread(
            target=self._write_loop,
            args=(self.path, fmt, scale, fps / self._every_nth, info),
            name="video-recorder",
            daemon=True,
        )
        self._accepting = True
        self._thread.start()
        return self.path

    def add(
        self,
        raw: np.ndarray,
        rgb: np.ndarray | None,
        *,
        signature: tuple[object, ...] | None = None,
        captured_at: float | None = None,
    ) -> None:
        """Queue the next compatible frame, averaging only the requested outputs.

        Parameters
        ----------
        raw
            Oriented camera counts.
        rgb
            Unannotated color frame, optional when needs_color is false.
        signature
            Capture settings that must stay constant throughout the recording.
        captured_at
            Frame time on the performance counter clock. Defaults to queue time.
        """
        with self._producer_lock:
            self._add(
                raw,
                rgb,
                signature,
                time.perf_counter() if captured_at is None else captured_at,
            )

    def _add(
        self,
        raw: np.ndarray,
        rgb: np.ndarray | None,
        signature: tuple[object, ...] | None,
        captured_at: float,
    ) -> None:
        if not self._accepting:
            return
        if self._expired():
            self.completed = True
            self.stop(wait=False)
            return
        layout = (raw.shape, raw.dtype)
        if self._layout is None:
            self._layout = layout
            if self._signature is None:
                self._signature = signature
        if layout != self._layout or signature != self._signature:
            self.stop(wait=False)
            log.warning("Recording stopped: camera settings or frame format changed")
            return
        keep = self._frame_counter % self._every_nth == 0
        color = self.needs_color
        self._frame_counter += 1
        if not keep and self._average_frames == 1:
            return
        if color and (
            rgb is None
            or rgb.ndim != 3
            or rgb.shape[2] != 3
            or rgb.dtype != np.uint8
            or not rgb.size
            or (self._fmt.raw and rgb.shape[:2] != raw.shape)
            or (self._color_shape is not None and rgb.shape != self._color_shape)
        ):
            self.error = "Missing or incompatible color frame"
            self.stop(wait=False)
            return
        if not color:
            rgb = None
        elif rgb is not None:
            self._color_shape = rgb.shape
        if self._average_frames > 1:
            if self._frame_counter == 1:
                plane = raw if self._fmt.raw or rgb is None else rgb[:, :, 0]
                reason = recording_memory_error(plane, self._fmt, self._average_frames)
                if reason:
                    self.error = reason
                    self.stop(wait=False)
                    return
            if not keep:
                if self._fmt.raw:
                    self._raw_average.accumulate(raw, self._average_frames)
                if rgb is not None:
                    self._rgb_average.accumulate(rgb, self._average_frames)
                return
            if self._fmt.raw:
                raw = self._raw_average.add(raw, self._average_frames, fractional=True)
            if rgb is not None:
                mean = self._rgb_average.add(rgb, self._average_frames, fractional=True)
                np.rint(mean, out=mean)
                rgb = mean.astype(np.uint8)  # mean of uint8 values stays in range
        if self._frame_counter == 1:
            size = (raw.nbytes if self._fmt.raw else 0) + (
                rgb.nbytes if rgb is not None else 0
            )
            self._buffer_limit = max(
                1,
                min(
                    config.RECORDING_QUEUE_FRAMES, config.RECORDING_QUEUE_BYTES // size
                ),
            )
        # Only the acquisition thread enqueues, so a space cannot disappear
        # while we copy. The writer may free more slots.
        queued = self._queue.qsize()
        if queued >= 0.9 * self._buffer_limit:
            now = time.perf_counter()
            if self._high_since is None:
                self._high_since = now
            elif not self._warned_buffer and now - self._high_since >= 2:
                log.warning(
                    "Recording buffer at least 90% full for 2 s: compressing or the disk "
                    "is too slow. Record fewer frames or only one file, or use a faster disk."
                )
                self._warned_buffer = True
        else:
            self._high_since = None
            self._warned_buffer = False
        if queued >= self._buffer_limit:
            self.frames_dropped += 1
            return
        # A paired recording enqueues and drops both planes together.
        frame = raw if self._fmt.raw else rgb
        assert frame is not None
        extra = rgb if self._fmt is RecordingFormat.RAW_TIFF_MP4 else None
        if self._average_frames == 1:
            frame = frame.copy()
            if extra is not None:
                extra = extra.copy()
        with self._lock:
            if self._accepting:
                self._queue.put_nowait(
                    (
                        frame,
                        extra,
                        self._frame_counter,
                        captured_at,
                        self.frames_dropped,
                    )
                )

    def stop(self, wait: bool = True) -> None:
        """End the recording; the writer saves the queued frames first.

        With ``wait=False`` this returns at once, even while the queue is full.
        """
        with self._lock:
            self._accepting = False
            self._stopping.set()
            thread = self._thread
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
        try:
            paired = fmt is RecordingFormat.RAW_TIFF_MP4
            targets = _recording_paths(path, fmt)
            publish = None if self._overwrite is True else self._publish_new
            with (
                closing(RunningRecording()) as running,
                staged_outputs(
                    *targets, publish=publish, rescue=self._keep_usable
                ) as drafts,
            ):
                running.note(
                    drafts, self._base, (fmt.ending, *fmt.companions), raw=fmt.raw
                )
                self._encode(drafts, fmt, scale, fps, info)
                if self.error or not self.frames_written:
                    raise OSError(self.error or "No frames recorded")
                if fmt.raw:
                    self._good_drafts = 2
                if paired or not fmt.raw:
                    try:
                        _verify_video(
                            drafts[-1] if paired else drafts[0], self.frames_written
                        )
                    except OSError as error:
                        raise OSError(f"{error} {_other_format(fmt)}") from error
                self._good_drafts = len(drafts)
        except Exception as e:  # noqa: BLE001
            self.error = str(e) or type(e).__name__
            if self.kept is not None:
                what = "The raw recording" if fmt.raw else "The video"
                state = (
                    "is complete"
                    if self._good_drafts
                    else f"up to frame {self.frames_written} is kept"
                )
                self.error = (
                    f"{self.error.rstrip('.')}. {what} {state}: {self.kept.name}"
                )
        finally:
            self.stop(wait=False)
            with self._producer_lock:
                self._raw_average.reset()
                self._rgb_average.reset()
                self._queue = queue.Queue(maxsize=config.RECORDING_QUEUE_FRAMES)
            if self.error is not None and self.on_finished is None:
                log.error(f"Recording failed: {self.error}")
            if self.on_finished is not None:
                self.on_finished(self.path or path)

    def _publish_new(self, drafts: list[Path]) -> None:
        self.path = publish_numbered(
            drafts,
            self._base,
            (self._fmt.ending, *self._fmt.companions),
            self._overwrite,
        )

    def _keep_usable(self, drafts: list[Path]) -> None:
        """Save what a failed recording has written, never over an existing file."""
        if not self.frames_written:
            return
        name = self._base
        if not self._good_drafts:
            if self._fmt.raw:
                usable = end_tiff_after(drafts[0], self.frames_written)
            else:
                usable = is_video(drafts[0])
            if not usable:
                return
            name = name.with_name(name.name + INCOMPLETE)
        kept = [d for d in drafts[: self._good_drafts or 2] if d.is_file()]
        self.kept = self.path = publish_numbered(
            kept, name, (self._fmt.ending, *self._fmt.companions), False
        )

    def _encode(
        self,
        drafts: list[Path],
        fmt: RecordingFormat,
        scale: PowerScale,
        fps: float,
        info: Mapping[str, object] | None,
    ) -> None:
        with ExitStack() as resources:
            timing = csv.writer(
                resources.enter_context(
                    # written line by line, for a crash
                    drafts[1].open("w", buffering=1, newline="", encoding="utf-8")
                )
            )
            timing.writerow(
                ["saved_frame", "camera_frame", "elapsed_s", "dropped_total"]
            )
            tif = None
            video = None
            # encodes the color frame while this thread writes the raw one
            video_worker = None
            encoding = None
            dropped = 0

            def write_color(target: cv2.VideoWriter, rgb: np.ndarray) -> None:
                target.write(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))

            for frame, extra, number, captured, dropped in self._queued_frames():
                if fmt.raw and tif is None:
                    tif = tifffile.TiffWriter(drafts[0], bigtiff=True)
                    resources.callback(tif.close)
                color = extra if fmt.raw else frame
                if color is not None:
                    h, w = color.shape[:2]
                    if h % 2 or w % 2:
                        color = np.pad(color, ((0, h % 2), (0, w % 2), (0, 0)))
                    if video is None:
                        codec = "MJPG" if fmt is RecordingFormat.COLOR_AVI else "mp4v"
                        target = drafts[-1] if fmt.raw else drafts[0]
                        # MPEG-4 limits the time base denominator. Keep measured
                        # times in the sidecar and the original rate in the TIFF.
                        encoded_fps = (
                            max(0.01, round(fps, 2)) if codec == "mp4v" else fps
                        )
                        video = cv2.VideoWriter(
                            str(target),
                            cv2.VideoWriter.fourcc(*codec),
                            encoded_fps,
                            (color.shape[1], color.shape[0]),
                        )
                        resources.callback(video.release)
                        if not video.isOpened():
                            raise OSError(
                                f"Could not open the {codec} video encoder at "
                                f"{encoded_fps:g} fps. {_other_format(fmt)}"
                            )
                        if fmt.raw:  # ends before the encoder is released
                            video_worker = resources.enter_context(
                                ThreadPoolExecutor(1, "video-encoder")
                            )
                    if video_worker is None:
                        write_color(video, color)
                    else:
                        encoding = video_worker.submit(write_color, video, color)
                if tif is not None:
                    first = self.frames_written == 0
                    tif.write(
                        frame,
                        photometric="minisblack",
                        compression="zlib",
                        compressionargs={"level": 1},
                        predictor=frame.dtype.kind in "iu",
                        description=video_description(
                            scale.zero_level, scale.full_scale, fps, info
                        )
                        if first
                        else None,
                        metadata=None,
                        extratags=_windows_info(
                            "Camaconda recording", _RECORDING_COMMENT
                        )
                        if first
                        else (),
                    )
                if encoding is not None:
                    encoding.result()  # both files have this frame; raises its errors
                self.frames_written += 1
                timing.writerow(
                    [self.frames_written, number, captured - self._start_time, dropped]
                )
                self._check_space(drafts)
            if (
                self.frames_dropped
                and self.frames_written
                and self.frames_dropped > dropped
            ):
                timing.writerow(["", self._frame_counter, "", self.frames_dropped])

    def _check_space(self, drafts: list[Path]) -> None:
        now = time.perf_counter()
        if now < self._disk_check:
            return
        self._disk_check = now + 5
        try:
            free = shutil.disk_usage(drafts[0].parent).free
            size = sum(p.stat().st_size for p in drafts if p.exists())
        except OSError:
            return
        self._disk_status = f"  {free / 1024**3:.1f} GiB free"
        elapsed = now - self._start_time
        # what the next 10 s write; the reserve holds the queue and the end of the files
        needed = 10 * size / elapsed if elapsed >= 1 else 0
        if self._accepting and free < config.RECORDING_RESERVE_BYTES + needed:
            log.warning(
                f"Recording stopped: only {free / 1024**3:.1f} GiB of disk space left"
            )
            self.stop(wait=False)
            return
        if size and elapsed >= 1:
            seconds = free * (now - self._start_time) / size
            self._disk_status += f" (~{seconds / 60:.0f} min)"
            remaining = self._max_seconds - (now - self._start_time)
            if self._max_seconds:
                self._disk_status += f"  ~{size * self._max_seconds / (now - self._start_time) / 1024**3:.2f} GiB total"
            if not self._space_warned and seconds < (
                remaining if self._max_seconds else 60
            ):
                log.warning(
                    "Recording space may run out in %.1f minutes at the current write rate.",
                    seconds / 60,
                )
                self._space_warned = True

    def _expired(self) -> bool:
        return (
            self._max_seconds > 0
            and time.perf_counter() - self._start_time >= self._max_seconds
        )

    def _queued_frames(
        self,
    ) -> Iterator[tuple[np.ndarray, np.ndarray | None, int, float, int]]:
        """Queued frames until ``stop`` was called and the queue is empty."""
        while True:
            if self._accepting and self._expired():
                self.completed = True
                self.stop(wait=False)
            try:
                frame = self._queue.get(timeout=0.05)
            except queue.Empty:
                if self._stopping.is_set() and self._queue.empty():
                    return
                continue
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


def _other_format(fmt: RecordingFormat) -> str:
    """Advice after an encoder failed: a format that does not need it."""
    video = (
        RecordingFormat.COLOR_MP4
        if fmt is RecordingFormat.COLOR_AVI
        else RecordingFormat.COLOR_AVI
    )
    return f"Record {RecordingFormat.RAW_TIFF.label} or {video.label} instead."


def _verify_video(path: Path, expected: int) -> None:
    """Catch silent codec failures before replacing an earlier recording."""
    capture = cv2.VideoCapture(str(path))
    try:
        if not capture.isOpened() or not capture.read()[0]:
            raise OSError("Recorded video is unreadable.")
        count = capture.get(cv2.CAP_PROP_FRAME_COUNT)
        if count > 0 and round(count) != expected:
            raise OSError(f"Video has {count:g} frames, expected {expected}.")
    finally:
        capture.release()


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


def _recording_paths(path: Path, fmt: RecordingFormat) -> list[Path]:
    base = path.name.removesuffix(fmt.ending)
    return [path, *(path.with_name(base + suffix) for suffix in fmt.companions)]
