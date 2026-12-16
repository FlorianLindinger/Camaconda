"""Simulated beam: a synthetic test video with a known ground truth (no camera needed).

The scenario loops every ``SCENARIO_LENGTH_S`` seconds (times in seconds):

====== =====================================================================
 0- 4   static round beam in the center
 4-10   moving beam (Lissajous path), changing ellipticity, rotation and size
10-14   power ramp up to ``RAMP_PEAK_PERCENT`` (power warning above 100 %)
14-16   beam off: background only (the fit must not report nonsense)
16-18   small beam near the top left corner
18-20   main beam plus a weaker ghost reflection
20-24   weak, noisy beam
====== =====================================================================

On top: a background gradient, large warm/cold spots, vignetting, fixed-pattern noise,
temporal noise, hot pixels and a slow drift. Pixel values use the FLIR Boson scale, so the
% values in the GUI match the numbers below.

Export it as a file: ``python -m cameras.simulated.camera test_video.tif`` (16 bit with calibration) or ``... test_video.mp4`` (color preview); relative paths go into the captures folder.
"""

import argparse
import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import tifffile
from src.config import CAPTURES_DIR
from src.core.saving import video_description

from cameras import flir_boson
from cameras.base import Camera, register_camera
from cameras.simulated.settings import (  # re-exported
    DRIFT_PERCENT,
    FIXED_NOISE_PERCENT,
    FPS,
    GHOST_OFFSET_PX,
    GHOST_PERCENT,
    GRADIENT_PERCENT,
    HEIGHT,
    HOT_PIXEL_COUNT,
    HOT_PIXEL_PERCENT,
    MAIN_BEAM_DIAMETER_PX,
    MAIN_BEAM_PERCENT,
    MAX_POWER_ALLOWED_PERCENT,
    MOVING_DIAMETER_RANGE_PX,
    MOVING_MAX_ELLIPTICITY,
    MOVING_PATH_FRACTION,
    POWER_MESSAGES_ENABLED,
    POWER_WARNING_ENABLED,
    RAMP_PEAK_PERCENT,
    SCENARIO_LENGTH_S,
    SEED,
    SMALL_BEAM_DIAMETER_PX,
    SMALL_BEAM_PERCENT,
    SPOT_COUNT,
    SPOT_MAX_PERCENT,
    TEMPORAL_NOISE_PERCENT,
    VIGNETTE_PERCENT,
    WEAK_BEAM_PERCENT,
    WIDTH,
)

SIMULATED_KEY = "simulated"  # source key of the test video


@dataclass(frozen=True)
class Beam:
    """One Gaussian spot. ``d_x``/``d_y`` are 1/e² diameters in pixels, ``angle_rad`` the
    rotation of the x axis (same convention as ``fitting.fit_2d_gaussian``)."""

    peak_percent: float
    x: float
    y: float
    d_x: float
    d_y: float
    angle_rad: float = 0.0


def scenario_beams(t: float, width: int = WIDTH, height: int = HEIGHT) -> list[Beam]:
    """Ground truth: the beams visible at time ``t`` (seconds, wraps around)."""
    t = float(t) % SCENARIO_LENGTH_S
    cx, cy = width / 2.0, height / 2.0
    main = MAIN_BEAM_DIAMETER_PX
    if t < 4.0:
        return [Beam(MAIN_BEAM_PERCENT, cx, cy, main, main)]
    if t < 10.0:
        s = t - 4.0
        x = cx + MOVING_PATH_FRACTION[0] * width * np.sin(2 * np.pi * s / 6.0)
        y = cy + MOVING_PATH_FRACTION[1] * height * np.sin(2 * np.pi * s / 3.0)
        d_min, d_max = MOVING_DIAMETER_RANGE_PX
        d = d_min + (d_max - d_min) * (0.5 + 0.5 * np.sin(2 * np.pi * s / 4.0))
        stretch = 1.0 + (MOVING_MAX_ELLIPTICITY - 1.0) * (
            0.5 - 0.5 * np.cos(np.pi * s / 3)
        )
        angle = np.pi * s / 6.0 - np.pi / 2  # sweeps through 180°
        return [Beam(MAIN_BEAM_PERCENT, x, y, d * stretch, d, angle)]
    if t < 14.0:
        s = (t - 10.0) / 4.0
        power = MAIN_BEAM_PERCENT + (RAMP_PEAK_PERCENT - MAIN_BEAM_PERCENT) * np.sin(
            np.pi * s
        )
        return [Beam(power, cx, cy, main, main)]
    if t < 16.0:
        return []
    if t < 18.0:
        d = SMALL_BEAM_DIAMETER_PX
        return [Beam(SMALL_BEAM_PERCENT, 0.08 * width, 0.1 * height, d, d)]
    if t < 20.0:
        gx, gy = GHOST_OFFSET_PX
        return [
            Beam(MAIN_BEAM_PERCENT, cx, cy, main, 0.85 * main, 0.3),
            Beam(GHOST_PERCENT, cx + gx, cy + gy, 1.25 * main, 1.25 * main),
        ]
    return [Beam(WEAK_BEAM_PERCENT, cx - 60.0, cy + 30.0, 1.1 * main, 1.1 * main)]


@register_camera
class SimulatedBeamCamera(Camera):
    """Renders the scenario live, paced like a real camera."""

    type_name = "simulated beam"
    max_power_allowed_percent = MAX_POWER_ALLOWED_PERCENT
    power_warning_enabled = POWER_WARNING_ENABLED
    power_messages_enabled = POWER_MESSAGES_ENABLED
    is_simulated = True
    pixel_size_um = 12.0
    gain_unit = "x"  # multiplies the beam, to try the gain control
    zero_level = flir_boson.ZERO_LEVEL
    full_scale = flir_boson.FULL_SCALE

    def __init__(
        self,
        fps: float = FPS,
        width: int = WIDTH,
        height: int = HEIGHT,
        seed: int = SEED,
        realtime: bool = True,
    ) -> None:
        self.fps = float(fps)
        self.realtime = realtime
        self._renderer = FrameRenderer(width, height, seed=seed)
        self._frame_idx = 0
        self._next_frame_t = 0.0
        self._open = False

    @classmethod
    def from_key(cls, key: str) -> Camera | None:
        return cls() if key == SIMULATED_KEY else None

    def set_gain(self, value: float) -> None:
        self._renderer.beam_gain = max(0.0, float(value))

    def gain_limits(self) -> tuple[float, float] | None:
        return 0.0, 3.0

    def open(self) -> None:
        self._frame_idx = 0
        self._next_frame_t = time.perf_counter()
        self._open = True

    def read(self) -> np.ndarray | None:
        if not self._open:
            return None
        if self.realtime:
            now = time.perf_counter()
            if self._next_frame_t > now:
                time.sleep(self._next_frame_t - now)
            self._next_frame_t = max(self._next_frame_t, now - 1.0) + 1.0 / self.fps
        frame = self._renderer.render(self._frame_idx / self.fps, self._frame_idx)
        self._frame_idx += 1
        return frame

    def is_connected(self) -> bool:
        return self._open

    def close(self) -> None:
        self._open = False

    @property
    def description(self) -> str:
        return f"SIMULATED beam test video ({self.fps:g} fps)"


class FrameRenderer:
    """Renders scenario frames as uint16 in Boson units."""

    def __init__(self, width: int = WIDTH, height: int = HEIGHT, seed: int = SEED):
        self.width = int(width)
        self.height = int(height)
        rng = np.random.default_rng(seed)
        self.beam_gain = 1.0
        self._span = flir_boson.FULL_SCALE - flir_boson.ZERO_LEVEL
        y, x = np.mgrid[0 : self.height, 0 : self.width]
        cols = rng.normal(0.0, 0.6 * FIXED_NOISE_PERCENT, self.width)[None, :]
        rows = rng.normal(0.0, 0.4 * FIXED_NOISE_PERCENT, self.height)[:, None]
        pixels = rng.normal(0.0, FIXED_NOISE_PERCENT, (self.height, self.width))
        gradient = GRADIENT_PERCENT[0] * (
            x / max(1, self.width - 1) - 0.5
        ) + GRADIENT_PERCENT[1] * (y / max(1, self.height - 1) - 0.5)
        r2 = ((x - self.width / 2) / self.width) ** 2 + (
            (y - self.height / 2) / self.height
        ) ** 2
        vignette = -2.0 * VIGNETTE_PERCENT * r2  # r2 is 0.5 in the corners
        background = cols + rows + pixels + gradient + vignette + self._spots(rng, x, y)
        self._fixed = background / 100.0 * self._span
        hot = rng.integers(0, self.height * self.width, HOT_PIXEL_COUNT)
        self._fixed.flat[hot] += HOT_PIXEL_PERCENT / 100.0 * self._span
        # Temporal noise comes from a small bank of frames, shifted per frame (fast).
        sigma = TEMPORAL_NOISE_PERCENT / 100.0 * self._span
        self._noise_bank = rng.normal(
            0.0, sigma, (_NOISE_BANK_SIZE, self.height, self.width)
        ).astype(np.float32)
        self._y, self._x = y.astype(np.float32), x.astype(np.float32)

    def render(self, t: float, frame_idx: int = 0) -> np.ndarray:
        drift = (
            DRIFT_PERCENT
            / 100.0
            * self._span
            * np.sin(2 * np.pi * t / SCENARIO_LENGTH_S)
        )
        image = self._fixed + (flir_boson.ZERO_LEVEL + drift)
        noise = self._noise_bank[frame_idx % _NOISE_BANK_SIZE]
        shift = (frame_idx * 7919) % (self.height * self.width)
        image = image + np.roll(noise.ravel(), shift).reshape(noise.shape)
        for beam in scenario_beams(t, self.width, self.height):
            image += self.beam_image(beam)
        return np.clip(np.rint(image), 0, 65535).astype(np.uint16)

    def beam_image(self, beam: Beam) -> np.ndarray:
        """The beam alone (float32, Boson units above the background)."""
        # Only evaluate the Gaussian near the beam (beyond 2 diameters it is < 1e-13).
        reach = 2.0 * max(beam.d_x, beam.d_y)
        x1, x2 = int(max(0, beam.x - reach)), int(min(self.width, beam.x + reach + 1))
        y1, y2 = int(max(0, beam.y - reach)), int(min(self.height, beam.y + reach + 1))
        out = np.zeros((self.height, self.width), dtype=np.float32)
        if x2 <= x1 or y2 <= y1:
            return out
        xs = self._x[y1:y2, x1:x2] - beam.x
        ys = self._y[y1:y2, x1:x2] - beam.y
        c, s = np.cos(beam.angle_rad), np.sin(beam.angle_rad)
        xp = c * xs + s * ys
        yp = -s * xs + c * ys
        amplitude = self.beam_gain * beam.peak_percent / 100.0 * self._span
        out[y1:y2, x1:x2] = amplitude * np.exp(
            -8.0 * ((xp / beam.d_x) ** 2 + (yp / beam.d_y) ** 2)
        )
        return out

    def _spots(
        self, rng: np.random.Generator, x: np.ndarray, y: np.ndarray
    ) -> np.ndarray:
        out = np.zeros((self.height, self.width))
        for _ in range(SPOT_COUNT):
            cx, cy = rng.uniform(0, self.width), rng.uniform(0, self.height)
            radius = rng.uniform(0.15, 0.4) * self.width
            amplitude = rng.uniform(-SPOT_MAX_PERCENT, SPOT_MAX_PERCENT)
            out += amplitude * np.exp(-((x - cx) ** 2 + (y - cy) ** 2) / radius**2)
        return out


def write_test_video(
    path: str | Path,
    seconds: float = SCENARIO_LENGTH_S,
    fps: float = 10.0,
    width: int = WIDTH,
    height: int = HEIGHT,
) -> Path:
    """Export the scenario. ``.tif``: 16 bit + calibration; other endings: color video."""
    path = Path(path)
    renderer = FrameRenderer(width, height)
    num_frames = max(1, round(seconds * fps))
    if path.suffix.lower() in (".tif", ".tiff"):
        description = video_description(
            flir_boson.ZERO_LEVEL, flir_boson.FULL_SCALE, fps
        )
        with tifffile.TiffWriter(path) as tif:
            for i in range(num_frames):
                tif.write(
                    renderer.render(i / fps, i),
                    compression="zlib",
                    predictor=True,
                    description=description if i == 0 else None,
                    metadata=None,
                )
        return path

    writer = cv2.VideoWriter(
        str(path), cv2.VideoWriter.fourcc(*"mp4v"), float(fps), (width, height)
    )
    if not writer.isOpened():
        raise OSError(f'Could not open "{path}" for writing')
    try:
        span = flir_boson.FULL_SCALE - flir_boson.ZERO_LEVEL
        for i in range(num_frames):
            frame = renderer.render(i / fps, i).astype(np.float32)
            gray = np.clip(
                (frame - flir_boson.ZERO_LEVEL) / span * 255.0, 0, 255
            ).astype(np.uint8)
            writer.write(cv2.applyColorMap(gray, cv2.COLORMAP_JET))
    finally:
        writer.release()
    return path


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Export the simulated beam test video."
    )
    parser.add_argument("path", nargs="?", default="test_video.tif")
    parser.add_argument("--seconds", type=float, default=SCENARIO_LENGTH_S)
    parser.add_argument("--fps", type=float, default=10.0)
    args = parser.parse_args(argv)
    path = CAPTURES_DIR / args.path  # an absolute path stays as it is
    path.parent.mkdir(parents=True, exist_ok=True)
    path = write_test_video(path, seconds=args.seconds, fps=args.fps)
    print(f'Wrote "{path.resolve()}" ({path.stat().st_size / 1e6:.1f} MB)')


# --- Private helpers ---

_NOISE_BANK_SIZE = 8


if __name__ == "__main__":
    main()
