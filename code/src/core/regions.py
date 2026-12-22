"""Pixel bounds of the analyzed region."""

import numpy as np

RoiBounds = tuple[int, int, int, int]


def roi_bounds(frame: np.ndarray, rect: RoiBounds | None) -> RoiBounds | None:
    return roi_bounds_from_shape(frame.shape, rect)


def roi_bounds_from_shape(
    shape: tuple[int, ...], rect: RoiBounds | None
) -> RoiBounds | None:
    height, width = shape[:2]
    if rect is None:
        return (0, 0, width, height)
    x, y, w, h = rect
    x1, y1, x2, y2 = max(0, x), max(0, y), min(width, x + w), min(height, y + h)
    return (x1, y1, x2, y2) if x2 > x1 and y2 > y1 else None
