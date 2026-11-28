"""Writing files: snapshots, background, annotated screenshots and video recordings."""

from __future__ import annotations  # Camera only in annotations: see TYPE_CHECKING

import json
import queue
import threading
import time
from collections.abc import Callable
from datetime import datetime
from enum import Enum
from html import escape
from math import isfinite
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING

import config
import cv2
import numpy as np
import tifffile
from src.analysis.processing import PowerScale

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
    """Save one snapshot. ``info`` (fit, power, settings, ...) is stored as JSON."""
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
                )
    elif fmt is SnapshotFormat.PNG:
        cv2.imwrite(str(path), cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
        path.with_name(path.name + ".json").write_text(description, encoding="utf-8")
    return path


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
    # the power warning level is not remembered: each connection starts at the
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
    """Correction interval and a power scale that differs from the camera's own
    (``limits.json`` in the camera's data folder)."""
    data: dict[str, float] = {
        "run_self_correction_every_s": camera.run_self_correction_every_s,
    }
    if (camera.zero_level, camera.full_scale) != camera.default_power_scale:
        data["zero_level"] = camera.zero_level
        data["full_scale"] = camera.full_scale
    _write_calibration_json(camera_data_path(camera) / "limits.json", data)


def background_path(camera: Camera) -> Path:
    return camera_data_path(camera) / "background.tiff"


def save_background(frames: list[np.ndarray], camera: Camera) -> np.ndarray:
    """Average ``frames`` (float32: keeps the precision gained by averaging), save them as
    this camera's background and return it."""
    background = np.mean(np.stack(frames).astype(np.float64), axis=0).astype(np.float32)
    path = background_path(camera)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, suffix=".tiff", delete=False) as temporary:
        draft = Path(temporary.name)
    try:
        tifffile.imwrite(draft, background, compression="zlib")
        draft.replace(path)
    finally:
        draft.unlink(missing_ok=True)
    return background


def load_background(camera: Camera) -> np.ndarray | None:
    path = background_path(camera)
    if not path.exists():
        return None
    return tifffile.imread(path).astype(np.float32)


def video_description(
    zero_level: float,
    full_scale: float,
    fps: float,
    info: dict[str, object] | None = None,
) -> str:
    """JSON stored in the first page of a raw recording.

    Holds the power scale, the frame rate and, if given, ``info``: the camera and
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
    thread when the recording ends.
    """

    def __init__(self, on_finished: Callable[[Path], None] | None = None):
        self.on_finished = on_finished
        self._queue: queue.Queue[np.ndarray | None] = queue.Queue(
            maxsize=config.RECORDING_QUEUE_FRAMES
        )
        self._thread: threading.Thread | None = None
        self._accepting = False
        self._lock = threading.Lock()
        self.path: Path | None = None
        self.frames_written = 0
        self.frames_dropped = 0

    @property
    def is_recording(self) -> bool:
        return self._accepting

    def start(
        self,
        path_without_ending: Path,
        fmt: RecordingFormat,
        scale: PowerScale,
        fps: float,
        max_seconds: float = 0.0,
        every_nth: float | str = 1,
        overwrite: bool = False,
        info: dict[str, object] | None = None,
    ) -> Path:
        self.stop()
        self.path = unique_path(path_without_ending, fmt.ending, overwrite)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fmt = fmt
        self._every_nth = max(1, int(every_nth))
        self._max_seconds = float(max_seconds)
        self._frame_counter = 0
        self._start_time = time.perf_counter()
        self.frames_written = 0
        self.frames_dropped = 0
        self._queue = queue.Queue(maxsize=config.RECORDING_QUEUE_FRAMES)
        self._thread = threading.Thread(
            target=self._write_loop,
            args=(self.path, fmt, scale, max(1.0, fps / self._every_nth), info),
            name="video-recorder",
            daemon=True,
        )
        self._accepting = True
        self._thread.start()
        return self.path

    def add(self, raw: np.ndarray, rgb: np.ndarray) -> None:
        if not self._accepting:
            return
        if (
            self._max_seconds > 0
            and time.perf_counter() - self._start_time > self._max_seconds
        ):
            self.stop(wait=False)
            return
        self._frame_counter += 1
        if (self._frame_counter - 1) % self._every_nth:
            return
        frame = raw if self._fmt is RecordingFormat.RAW_TIFF else rgb
        try:
            self._queue.put_nowait(np.array(frame, copy=True))
        except queue.Full:
            self.frames_dropped += 1

    def stop(self, wait: bool = True) -> None:
        with self._lock:
            if self._accepting:
                self._accepting = False
                self._queue.put(None)  # end marker
            thread = self._thread
        if wait and thread is not None and thread is not threading.current_thread():
            thread.join()

    def _write_loop(
        self,
        path: Path,
        fmt: RecordingFormat,
        scale: PowerScale,
        fps: float,
        info: dict[str, object] | None = None,
    ) -> None:
        writer = None
        try:
            if fmt is RecordingFormat.RAW_TIFF:
                writer = tifffile.TiffWriter(path)
                first = True
                while (frame := self._queue.get()) is not None:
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
                    )
                    first = False
                    self.frames_written += 1
            else:
                while (frame := self._queue.get()) is not None:
                    if writer is None:
                        h, w = frame.shape[:2]
                        fourcc = cv2.VideoWriter.fourcc(*"mp4v")
                        writer = cv2.VideoWriter(str(path), fourcc, float(fps), (w, h))
                    writer.write(cv2.cvtColor(frame, cv2.COLOR_RGB2BGR))
                    self.frames_written += 1
        except Exception as e:  # noqa: BLE001
            print(f"[Error] Recording failed: {e}")
            self._accepting = False
        finally:
            try:
                if isinstance(writer, tifffile.TiffWriter):
                    writer.close()
                elif writer is not None:
                    writer.release()
            except OSError as error:
                print(f"[Error] Could not finalize recording: {error}")
            finally:
                if self.on_finished is not None:
                    self.on_finished(path)


# --- Private helpers ---


def _write_calibration_json(
    path: Path, data: dict[str, float] | tuple[tuple[int, int], ...]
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
