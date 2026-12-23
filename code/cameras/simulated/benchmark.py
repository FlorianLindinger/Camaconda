"""A camera that only costs time where Camaconda does: for the performance test."""

import time

import numpy as np

from cameras.base import Camera, register_camera

BENCHMARK_PREFIX = "benchmark:"  # source key; the camera is never in the dropdown


def benchmark_key(width: int, height: int, bits: int) -> str:
    """Source key of a camera with this image size and bit depth (8 to 16)."""
    return f"{BENCHMARK_PREFIX}{width}x{height}:{bits}"


@register_camera
class BenchmarkCamera(Camera):
    """Sends a few prepared images of a noisy beam over and over.

    ``fps`` can change at any time; 0 sends the next frame whenever one is read.
    ``frames`` counts the frames that were read.
    """

    type_name = "performance test"
    is_simulated = True

    def __init__(self, width: int, height: int, bits: int) -> None:
        self.fps = 0.0
        self.frames = 0
        self.full_scale = float(2**bits - 1)
        self._images: list[np.ndarray] = []
        self._size = width, height
        self._next = 0.0
        self._open = False

    @classmethod
    def from_key(cls, key: str) -> Camera | None:
        if not key.startswith(BENCHMARK_PREFIX):
            return None
        size, bits = key.removeprefix(BENCHMARK_PREFIX).split(":")
        width, height = size.split("x")
        return cls(int(width), int(height), int(bits))

    def open(self) -> None:
        if not self._images:
            self._images = self._prepare()
        self._next = time.perf_counter()
        self._open = True

    def read(self) -> np.ndarray | None:
        if not self._open:
            return None
        fps = self.fps
        if fps > 0:
            now = time.perf_counter()
            if self._next > now:
                time.sleep(self._next - now)
            # a late program gets the newest frame: the ones before are lost
            self._next = max(self._next, now - 1 / fps) + 1 / fps
        self.frames += 1
        return self._images[self.frames % len(self._images)].copy()

    def is_connected(self) -> bool:
        return self._open

    def close(self) -> None:
        self._open = False

    def _prepare(self) -> list[np.ndarray]:
        width, height = self._size
        y, x = np.mgrid[0:height, 0:width].astype(np.float32)
        radius = 0.12 * min(width, height)
        beam = np.exp(
            -2
            * (
                ((x - width / 2) / (1.3 * radius)) ** 2
                + ((y - height / 2) / radius) ** 2
            )
        )
        rng = np.random.default_rng(0)
        dtype = np.uint8 if self.full_scale <= 255 else np.uint16
        return [
            np.clip(
                (0.7 * beam + 0.02 + rng.normal(0, 0.005, beam.shape))
                * self.full_scale,
                0,
                self.full_scale,
            ).astype(dtype)
            for _ in range(_IMAGES)
        ]


# --- Private helpers ---

_IMAGES = 4
