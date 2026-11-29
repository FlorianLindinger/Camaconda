"""Hot/dead pixels: finding them in a background and mapping shown to raw pixels.

Dead pixels are stored in raw camera coordinates; the image is shown rotated and
mirrored (see `orient`).
"""

from collections.abc import Iterable

import cv2
import numpy as np
from numpy.typing import ArrayLike
from src.analysis.processing import orient


def displayed_to_raw_pixel(
    row_col: tuple[int, int],
    displayed_shape: tuple[int, ...],
    rotation_deg: float | str,
    mirror: bool,
) -> tuple[int, int]:
    """(row, col) in the rotated/mirrored image -> (row, col) in the raw camera image."""
    rotated = (int(rotation_deg) // 90) % 2 == 1
    raw_shape = displayed_shape[::-1] if rotated else displayed_shape
    index = np.arange(raw_shape[0] * raw_shape[1]).reshape(raw_shape)
    raw_index = int(orient(index, rotation_deg, mirror)[row_col])
    return divmod(raw_index, raw_shape[1])


def raw_to_displayed_pixels(
    pixels: Iterable[tuple[int, int]],
    raw_shape: tuple[int, ...],
    rotation_deg: float | str,
    mirror: bool,
) -> list[tuple[int, int]]:
    """(row, col) pixels of the raw camera image -> (row, col) in the shown image."""
    index = np.arange(raw_shape[0] * raw_shape[1]).reshape(raw_shape)
    shown = orient(index, rotation_deg, mirror)
    where = np.empty(index.size, dtype=np.int64)
    where[shown.ravel()] = np.arange(index.size)
    width = shown.shape[1]
    return [divmod(int(where[row * raw_shape[1] + col]), width) for row, col in pixels]


def find_outlier_pixels(image: ArrayLike, sigma: float) -> list[tuple[int, int]]:
    """Pixels that differ from the median of their neighbors by > sigma robust std devs."""
    image = np.asarray(image)
    source = image if image.dtype in (np.uint8, np.uint16) else image.astype(np.float32)
    diff = image.astype(np.float64) - cv2.medianBlur(source, 3).astype(np.float64)
    spread = 1.4826 * np.median(np.abs(diff - np.median(diff)))
    rows, cols = np.nonzero(np.abs(diff) > sigma * max(spread, 1e-12))
    return list(zip(rows.tolist(), cols.tolist()))
