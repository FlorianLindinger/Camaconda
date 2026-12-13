"""Single-page playback of Camaconda scientific TIFFs."""

import math
import time
from pathlib import Path
from threading import Lock

import numpy as np
import tifffile
from src.core.diff_reference import read_plane, tiff_metadata

from cameras.base import Camera, register_camera

FILE_PREFIX = "offline:"


@register_camera
class FileCamera(Camera):
    """Read stored counts in their saved orientation, without a live device."""

    type_name = "Offline"
    wait_after_open_s = 0.0
    read_ahead = False  # playback position and "fresh" follow each read
    power_warning_enabled = False

    def __init__(self, path: Path):
        self.path = path
        self._file: tifffile.TiffFile | None = None
        self._lock = Lock()
        self.info: dict[str, object] = {}
        self.recording = False
        self.count = 1
        self.fps = 1.0
        self.speed = 1.0
        self.playing = False
        self.index = 0
        self._target = 0
        self._next = 0.0
        self._raw: np.ndarray | None = None
        self.corrected: np.ndarray | None = None
        self.use_corrected = False
        self.fresh = False
        self.rotation = 0
        self.mirrored = False

    @classmethod
    def from_key(cls, key: str) -> Camera | None:
        return (
            cls(Path(key[len(FILE_PREFIX) :])) if key.startswith(FILE_PREFIX) else None
        )

    @property
    def description(self) -> str:
        return f"Offline — {self.path.name}"

    def open(self) -> None:
        self.close()
        tif = tifffile.TiffFile(self.path)
        try:
            meta = tiff_metadata(tif)
            video = meta.get("camaconda_video")
            snapshot = meta.get("camaconda_snapshot")
            self.recording = isinstance(video, dict)
            if isinstance(video, dict):
                self.count = len(tif.pages)
                self.fps = _number(video.get("fps"))
                if self.fps <= 0:
                    raise ValueError("Invalid recording frame rate.")
                self.zero_level = _number(video.get("zero_level"))
                self.full_scale = _number(video.get("full_scale"))
                settings = video.get("settings", {})
                if not isinstance(settings, dict):
                    raise TypeError("Invalid recording settings.")
                self.info = settings
            elif isinstance(snapshot, dict) and len(tif.pages) in (2, 3):
                self.info = snapshot
                self.zero_level = _number(snapshot.get("power_zero_level"))
                self.full_scale = _number(snapshot.get("power_full_scale"))
                self._raw = read_plane(tif.pages[1])
                if len(tif.pages) == 3:
                    self.corrected = read_plane(tif.pages[2])
                    if self.corrected.shape != self._raw.shape:
                        raise ValueError("Snapshot page dimensions disagree.")
                    self.use_corrected = True
            else:
                raise ValueError(
                    "Choose a Camaconda TIFF snapshot or raw TIFF recording."
                )
            if self.full_scale <= self.zero_level:
                raise ValueError("Invalid saved signal scale.")
            pitch = self.info.get("pixel_size_um")
            self.pixel_size_um = _number(pitch) if pitch is not None else None
            if self.pixel_size_um is not None and self.pixel_size_um <= 0:
                self.pixel_size_um = None
            self.rotation = int(_number(self.info.get("rotation_deg", 0)))
            self.mirrored = bool(self.info.get("mirror"))
            self._file = tif
            self.index = self._target = 0
            self.fresh = True
        except Exception:
            tif.close()
            raise

    def initial_roi(self, width: int, height: int) -> tuple[int, int, int, int]:
        """Restore a valid saved ROI, falling back to the whole stored image."""
        roi = self.info.get("roi_rect")
        if isinstance(roi, list) and len(roi) == 4 and all(type(v) is int for v in roi):
            x, y, w, h = roi
            if 0 <= x < x + w <= width and 0 <= y < y + h <= height:
                return x, y, w, h
        return 0, 0, width, height

    def seek(self, index: int) -> None:
        """Pause and request a zero-based frame for the acquisition thread."""
        with self._lock:
            self.playing = False
            self._target = min(max(index, 0), self.count - 1)

    def toggle(self) -> None:
        with self._lock:
            if not self.playing and self._target == self.count - 1:
                self._target = 0
            self.playing = not self.playing and self.count > 1
            self._next = time.monotonic() + 1 / (self.fps * self.speed)

    def read(self) -> np.ndarray:
        tif = self._file
        if tif is None:
            raise OSError("File closed")
        with self._lock:
            now = time.monotonic()
            if self.playing and now >= self._next and self._target == self.index:
                self._target = min(self.index + 1, self.count - 1)
                self._next = max(now, self._next + 1 / (self.fps * self.speed))
            target = self._target
        if self._raw is None or self.index != target:
            self._raw = read_plane(tif.pages[target])
            self.index = target
            self.fresh = True
        with self._lock:
            if target == self.count - 1 and target == self._target:
                self.playing = False
        return self._raw

    def is_connected(self) -> bool:
        return self._file is not None

    def close(self) -> None:
        if self._file is not None:
            self._file.close()
        self._file = None
        self.count = 1
        self._raw = self.corrected = None
        self.playing = self.use_corrected = False


# --- Private helpers ---


def _number(value: object) -> float:
    if isinstance(value, (int, float)) and math.isfinite(value):
        return float(value)
    raise ValueError("Missing or invalid TIFF calibration or timing metadata.")
