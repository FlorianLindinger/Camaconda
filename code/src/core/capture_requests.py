"""What the GUI asks the acquisition loop to capture, and what it gets back."""

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from cameras import Camera
from src.analysis.processing import FrameAccumulator, PowerScale, RollingAverage
from src.core.saving import SnapshotFormat
from src.outputs import Overwrite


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
class FrameConditions:
    """Exposure, gain and scale that belong to one frame, noted when it is read.

    What is saved or measured from a frame uses these: the camera's current values may
    already belong to a later frame.
    """

    scale: PowerScale
    controls: Mapping[str, float]  # "exposure" and "gain", as far as known
    units: Mapping[str, str]  # of the controls that the camera has
    verified: frozenset[str]  # read back from the camera
    failed: tuple[str, ...]  # the camera refused the last value

    def stored(self) -> dict[str, float | str]:
        """The known controls with their units, as saved with a background."""
        values: dict[str, float | str] = {}
        for name, unit in self.units.items():
            if name in self.controls:
                values[name] = float(self.controls[name])
                values[f"{name}_unit"] = unit
        return values

    @property
    def exposure_time(self) -> float:
        """The exposure; NaN if unknown or not in a unit of time."""
        if self.units.get("exposure", "OpenCV units") == "OpenCV units":  # log2 values
            return math.nan
        return float(self.controls.get("exposure", math.nan))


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
    conditions: FrameConditions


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
