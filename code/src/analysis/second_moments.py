"""Beam widths from second moments (ISO 11146), the model-free alternative to the fit.

D4σ = 4 standard deviations of the intensity distribution. For a Gaussian beam it equals
the 1/e² diameter exactly, so it is the "Gaussian-equivalent" diameter of any beam shape
(top-hat, multimode, clipped ...), and it is what M² is defined with. It reacts strongly to
background and noise far from the beam, so (as ISO 11146-3 describes) the background level
is subtracted first and the integration area is shrunk iteratively to 3 diameters.
"""

from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike

# A circular Gaussian encloses fraction 1 - exp(-2 r²/w²) inside radius r.
D80_TO_GAUSSIAN_DIAMETER = np.sqrt(2.0 / np.log(5.0))


@dataclass(frozen=True)
class SecondMoments:
    center_x: float  # px, in the analyzed image
    center_y: float
    d_major: float  # D4σ along the principal axes, px
    d_minor: float
    angle_rad: (
        float  # major axis, counter-clockwise from horizontal (image y points down)
    )
    d_x: float  # D4σ along the image axes, px
    d_y: float


def second_moment_widths(
    image: ArrayLike, iterations: int = 6, aperture_factor: float = 3.0
) -> SecondMoments | None:
    """ISO 11146 widths of ``image`` (a crop around the beam). ``None`` without signal."""
    data = np.asarray(image)
    if data.dtype.kind not in "uif":
        data = data.astype(np.float64)
    h, w = data.shape
    if h < 3 or w < 3:
        return None
    signal = np.subtract(data, _background_level(data), dtype=np.float64)
    np.maximum(signal, 0, out=signal)
    window = (0, h, 0, w)  # y1, y2, x1, x2
    result = None
    for _ in range(iterations):
        y1, y2, x1, x2 = window
        part = signal[y1:y2, x1:x2]
        # the moments of the row and column sums: far fewer operations than per pixel
        col_sums, row_sums = part.sum(axis=0), part.sum(axis=1)
        total = row_sums.sum()
        if total <= 0:
            return result
        xs, ys = np.arange(x1, x2), np.arange(y1, y2)
        cx = xs @ col_sums / total
        cy = ys @ row_sums / total
        dx, dy = xs - cx, ys - cy
        sxx = dx**2 @ col_sums / total
        syy = dy**2 @ row_sums / total
        sxy = dy @ (part @ dx) / total
        result = _from_moments(cx, cy, sxx, syy, sxy)
        # next integration window: aperture_factor x the major diameter around the center
        half = 0.5 * aperture_factor * result.d_major
        new_window = (
            max(0, int(cy - half)),
            min(h, int(np.ceil(cy + half)) + 1),
            max(0, int(cx - half)),
            min(w, int(np.ceil(cx + half)) + 1),
        )
        if new_window == window or new_window[1] - new_window[0] < 3:
            break
        window = new_window
    return result


def encircled_power_d80(image: ArrayLike) -> float | None:
    """Diameter in pixels enclosing 80% of the signal around its centroid.

    Estimate the baseline from the ROI border and use positive, finite residuals
    as weights. Each pixel contributes at its center.
    """
    circle = encircled_power_d80_circle(image)
    return None if circle is None else circle[2]


def encircled_power_d80_circle(image: ArrayLike) -> tuple[float, float, float] | None:
    """(center x, center y, diameter) in pixels of the D80 circle; see ``encircled_power_d80``."""
    data = np.asarray(image)
    if data.dtype.kind not in "uif":
        data = data.astype(np.float64)
    if not data.size:
        return None
    baseline = _background_level(data)
    weights = np.subtract(data, baseline, dtype=np.float64)
    weights[~(np.isfinite(weights) & (weights > 0))] = 0
    col_sums, row_sums = weights.sum(axis=0), weights.sum(axis=1)
    total = row_sums.sum()
    if total <= 0:
        return None
    xs, ys = np.arange(data.shape[1]), np.arange(data.shape[0])
    cx = xs @ col_sums / total
    cy = ys @ row_sums / total
    radius_sq = ((xs - cx) ** 2 + ((ys - cy) ** 2)[:, None]).ravel()
    weights = weights.ravel()
    # sum the signal in rings and sort only the ring that contains the 80 % limit:
    # sorting every pixel takes several times longer
    rings = (radius_sq * (_D80_RINGS / max(radius_sq.max(), 1.0))).astype(np.intp)
    enclosed = np.cumsum(np.bincount(rings, weights))
    ring = int(np.searchsorted(enclosed, 0.8 * total))
    inside = enclosed[ring - 1] if ring else 0.0
    members = np.flatnonzero((rings == ring) & (weights > 0))
    members = members[np.argsort(radius_sq[members])]
    cutoff = np.searchsorted(inside + np.cumsum(weights[members]), 0.8 * total)
    limit = radius_sq[members[min(cutoff, members.size - 1)]]  # rounding of the sums
    return float(cx), float(cy), float(2.0 * np.sqrt(limit))


# --- Private helpers ---

_D80_RINGS = 4096


def _background_level(data: np.ndarray):
    """Median of the outer 5 % frame of the image (assumed beam-free)."""
    h, w = data.shape
    border = max(1, round(0.05 * min(h, w)))
    edges = np.concatenate(
        [
            data[:border].ravel(),
            data[-border:].ravel(),
            data[:, :border].ravel(),
            data[:, -border:].ravel(),
        ]
    )
    finite = edges[np.isfinite(edges)].astype(np.float64, copy=False)
    return float(np.median(finite)) if finite.size else 0.0


def _from_moments(
    cx: float | np.float64,
    cy: float | np.float64,
    sxx: float | np.float64,
    syy: float | np.float64,
    sxy: float | np.float64,
) -> SecondMoments:
    """ISO 11146-1 principal-axis diameters from the second moments."""
    root = np.sqrt((sxx - syy) ** 2 + 4 * sxy * sxy)
    d_major = 2 * np.sqrt(2) * np.sqrt(max(sxx + syy + root, 0))
    d_minor = 2 * np.sqrt(2) * np.sqrt(max(sxx + syy - root, 0))
    angle = 0.5 * np.arctan2(2 * sxy, sxx - syy)
    return SecondMoments(
        center_x=float(cx),
        center_y=float(cy),
        d_major=float(d_major),
        d_minor=float(d_minor),
        angle_rad=float(-angle),  # image y points down
        d_x=float(4 * np.sqrt(max(sxx, 0))),
        d_y=float(4 * np.sqrt(max(syy, 0))),
    )
