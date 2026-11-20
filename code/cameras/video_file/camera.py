"""Plays a video file as if it were a camera (recordings, exported test video, snapshots)."""

import json
import os
import time
from pathlib import Path

import cv2
import numpy as np
import tifffile

from cameras.base import Camera, Source, register_camera, to_grayscale
from cameras.video_file import settings

VIDEO_FILE_KEY = "file"


@register_camera
class VideoFileCamera(Camera):
    """Plays a video file in a loop as if it were a camera.

    Multi-page TIFF files keep the raw values (e.g. 16 bit), other formats (mp4, avi, ...) are
    read with OpenCV and converted to grayscale. A TIFF written by ``write_video_tiff`` (recordings, exported test video) stores
    ``zero_level``, ``full_scale`` and ``fps``; explicit arguments override them. Snapshots saved
    by the GUI work too: only their grayscale pages are played.
    """

    type_name = "video file"
    is_simulated = True

    def __init__(self, path, fps=None, zero_level=None, full_scale=None, loop=True):
        self.path = Path(path)
        self._fps_arg = fps
        self._zero_arg = zero_level
        self._full_arg = full_scale
        self.loop = loop
        self.fps = settings.DEFAULT_FPS
        self._frames = None
        self._capture = None
        self._index = 0
        self._next_frame_t = 0.0

    def open(self) -> None:
        if not self.path.is_file():
            raise FileNotFoundError(f'Video file not found: "{self.path}"')
        metadata = {}
        if self.path.suffix.lower() in (".tif", ".tiff"):
            self._frames, metadata = _load_tiff_frames(self.path)
            dtype = self._frames.dtype
        else:
            capture = cv2.VideoCapture(os.fspath(self.path))
            if not capture.isOpened():
                raise ConnectionError(f'OpenCV can\'t open video "{self.path}"')
            self._capture = capture
            metadata["fps"] = capture.get(cv2.CAP_PROP_FPS)
            dtype = np.dtype(np.uint8)

        default_full = (
            float(np.iinfo(dtype).max) if np.issubdtype(dtype, np.integer) else 1.0
        )
        self.zero_level = float(
            first_not_none(self._zero_arg, metadata.get("zero_level"), 0.0)
        )
        self.full_scale = float(
            first_not_none(self._full_arg, metadata.get("full_scale"), default_full)
        )
        fps = first_not_none(self._fps_arg, metadata.get("fps"))
        self.fps = float(fps) if fps and float(fps) > 0 else settings.DEFAULT_FPS
        self._index = 0
        self._next_frame_t = time.perf_counter()

    @property
    def num_frames(self) -> int:
        if self._frames is not None:
            return len(self._frames)
        if self._capture is not None:
            return int(self._capture.get(cv2.CAP_PROP_FRAME_COUNT))
        return 0

    def read(self) -> np.ndarray | None:
        # Pace like a real camera, so the GUI doesn't spin at 100 % CPU.
        now = time.perf_counter()
        if self._next_frame_t > now:
            time.sleep(self._next_frame_t - now)
        self._next_frame_t = max(self._next_frame_t, now - 1.0) + 1.0 / self.fps

        if self._frames is not None:
            if self._index >= len(self._frames):
                if not self.loop:
                    return None
                self._index = 0
            frame = self._frames[self._index]
            self._index += 1
            return frame
        if self._capture is None:
            return None
        success, frame = self._capture.read()
        if not success and self.loop:
            self._capture.set(cv2.CAP_PROP_POS_FRAMES, 0)
            success, frame = self._capture.read()
        return to_grayscale(frame) if success else None

    def is_connected(self) -> bool:
        return self._frames is not None or (
            self._capture is not None and bool(self._capture.isOpened())
        )

    def close(self) -> None:
        if self._capture is not None:
            self._capture.release()
        self._capture = None
        self._frames = None

    @property
    def description(self) -> str:
        return f'video file "{self.path.name}"'

    @classmethod
    def list_sources(cls) -> list[Source]:
        return [
            Source(VIDEO_FILE_KEY, f"Video file: {Path(settings.VIDEO_FILE_PATH).name}")
        ]

    @classmethod
    def from_key(cls, key):
        if key == VIDEO_FILE_KEY:
            return cls(settings.VIDEO_FILE_PATH, loop=settings.LOOP)
        return None


def video_description(zero_level: float, full_scale: float, fps: float) -> str:
    """TIFF page description that ``VideoFileCamera`` reads the calibration and fps from."""
    values = {
        "zero_level": float(zero_level),
        "full_scale": float(full_scale),
        "fps": float(fps),
    }
    return json.dumps({_METADATA_KEY: values})


def first_not_none(*values):
    for value in values:
        if value is not None:
            return value
    return None


# --- Private helpers ---

_METADATA_KEY = "camaconda_video"


def _load_tiff_frames(path: Path) -> tuple[np.ndarray, dict]:
    """Return (frames as N x H x W array, shaped metadata dict) of a TIFF file."""
    with tifffile.TiffFile(path) as tif:
        metadata = {}
        description = tif.pages[0].description if tif.pages else ""  # type:ignore[union-attr]
        if description.startswith("{"):
            try:
                metadata = json.loads(description).get(_METADATA_KEY, {})
            except (ValueError, AttributeError):
                metadata = {}
        pages = [page.asarray() for page in tif.pages]  # type:ignore[union-attr]
    frames = [page for page in pages if page.ndim == 2]
    if not frames:  # only color pages: convert them
        frames = [cv2.cvtColor(page, cv2.COLOR_RGB2GRAY) for page in pages]
    # A GUI snapshot holds raw (uint16) and raw-background (int32) pages: play the first kind.
    first = frames[0]
    frames = [f for f in frames if f.shape == first.shape and f.dtype == first.dtype]
    return np.ascontiguousarray(np.stack(frames)), metadata
