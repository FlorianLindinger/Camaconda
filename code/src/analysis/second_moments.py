"""Beam widths from second moments (ISO 11146), the model-free alternative to the fit.

D4σ = 4 standard deviations of the intensity distribution. For a Gaussian beam it equals
the 1/e² diameter exactly, so it is the "Gaussian-equivalent" diameter of any beam shape
(top-hat, multimode, clipped ...), and it is what M² is defined with. It reacts strongly to
background and noise far from the beam, so (as ISO 11146-3 describes) the background level
is subtracted first and the integration area is adapted iteratively to 3 diameters. Values
below the background stay negative: only then does noise average out in the sums.
"""

from dataclasses import dataclass

import cv2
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
    image: ArrayLike, iterations: int = 30, aperture_factor: float = 3.0
) -> SecondMoments | None:
    """ISO 11146 widths of ``image`` (a crop around the beam).

    ``None`` without a beam that stands out from the noise at the border of ``image``.
    """
    data = _as_numbers(image)
    if min(data.shape) < 3:
        return None
    background, noise = _border_statistics(data)
    signal = np.subtract(data, background, dtype=np.float64)
    beam = _integrate(signal, noise, iterations, aperture_factor)
    return None if beam is None else beam[0]


def binned_second_moment_widths(image: np.ndarray) -> SecondMoments | None:
    """``second_moment_widths`` from 2 × 2 pixel averages, about 6x faster.

    Parameters
    ----------
    image
        A crop around the beam, without NaN. One with a side below 6 px is not binned.

    Notes
    -----
    The result is in pixels of ``image``. Noise moves the integration area slightly, so
    noisy images give widths up to about 0.5 % from those of all pixels. An odd last row
    or column is left out.
    """
    height, width = image.shape
    if min(height, width) < 6:
        return second_moment_widths(image)
    half = (width // 2, height // 2)
    even = image[: 2 * half[1], : 2 * half[0]]
    # float32: averages of whole counts would be rounded
    binned = cv2.resize(even.astype(np.float32), half, interpolation=cv2.INTER_AREA)
    moments = second_moment_widths(binned)
    if moments is None:
        return None
    return SecondMoments(
        center_x=2 * moments.center_x + 0.5,
        center_y=2 * moments.center_y + 0.5,
        d_major=_unbinned_width(moments.d_major),
        d_minor=_unbinned_width(moments.d_minor),
        angle_rad=moments.angle_rad,
        d_x=_unbinned_width(moments.d_x),
        d_y=_unbinned_width(moments.d_y),
    )


def peak_to_noise(image: ArrayLike) -> float | None:
    """Brightest pixel above the background, in units of the noise (1σ).

    Background and noise are those of the border of ``image``. ``None`` without noise.
    """
    data = _as_numbers(image)
    if not np.isfinite(data).any():
        return None
    background, noise = _border_statistics(data)
    return (float(np.nanmax(data)) - background) / noise if noise else None


def encircled_power_d80(image: ArrayLike) -> float | None:
    """Diameter in pixels enclosing 80% of the signal around its centroid.

    The baseline is estimated from the border of ``image``. The signal is the sum over the
    D4σ integration area, without non-finite pixels. Each pixel contributes at its center.
    """
    circle = encircled_power_d80_circle(image)
    return None if circle is None else circle[2]


def encircled_power_d80_circle(image: ArrayLike) -> tuple[float, float, float] | None:
    """(center x, center y, diameter) in pixels of the D80 circle; see ``encircled_power_d80``."""
    data = _as_numbers(image)
    if not data.size:
        return None
    background, noise = _border_statistics(data)
    signal = np.subtract(data, background, dtype=np.float64)
    signal[~np.isfinite(signal)] = 0
    beam = _integrate(signal, noise)
    if beam is None:
        return None
    moments, (y1, y2, x1, x2) = beam
    cx, cy = moments.center_x, moments.center_y
    xs, ys = np.arange(x1, x2), np.arange(y1, y2)
    radius_sq = ((xs - cx) ** 2 + ((ys - cy) ** 2)[:, None]).ravel()
    weights = signal[y1:y2, x1:x2].ravel()
    # sum the signal in rings and sort only the ring that reaches the 80 % limit:
    # sorting every pixel takes several times longer
    rings = (radius_sq * (_D80_RINGS / max(radius_sq.max(), 1.0))).astype(np.intp)
    enclosed = np.cumsum(np.bincount(rings, weights))
    limit = 0.8 * enclosed[-1]
    ring = int(np.argmax(enclosed >= limit))  # the first: noise lets the sum also fall
    inside = enclosed[ring - 1] if ring else 0.0
    members = np.flatnonzero(rings == ring)
    members = members[np.argsort(radius_sq[members])]
    reached = inside + np.cumsum(weights[members]) >= limit
    last = int(np.argmax(reached)) if reached.any() else -1  # rounding of the sums
    return cx, cy, float(2.0 * np.sqrt(radius_sq[members[last]]))


# --- Private helpers ---

_D80_RINGS = 4096


# Pixels this many times the noise above the background mark the beam for the first
# integration area: noise alone almost never reaches it.
_BEAM_THRESHOLD_SIGMA = 5.0
# Reject a result if noise alone can change the squared width by this fraction (1 sigma).
_MAX_NOISE_FRACTION = 0.3
# Reject a sum of the signal below this many times its noise: a weak beam in a large window
# that noise has widened.
_MIN_SIGNAL_TO_NOISE = 20.0


def _unbinned_width(width: float) -> float:
    """D4σ in pixels from that of 2 × 2 averages, in pixels of these.

    The average spreads its 4 pixels' signal by a variance of 1/4 px²: 4 px² of D4σ².
    """
    return float(np.sqrt(max((2 * width) ** 2 - 4, 0)))


def _as_numbers(image: ArrayLike) -> np.ndarray:
    data = np.asarray(image)
    return data if data.dtype.kind in "uif" else data.astype(np.float64)


def _border_statistics(data: np.ndarray) -> tuple[float, float]:
    """Mean and noise (1σ) of the outer 5 % frame of the image (assumed beam-free).

    Outliers such as hot pixels are left out. Not the median: for whole camera counts it is
    up to half a count off, which adds up over the area.
    """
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
    if not finite.size:
        return 0.0, 0.0
    median = np.median(finite)
    deviation = np.abs(finite - median)
    spread = 1.4826 * np.median(deviation)  # = 1σ of normally distributed noise
    if data.dtype.kind in "ui":
        spread = max(spread, 1.0)  # most pixels can have the same count
    typical = finite[deviation <= 3 * spread]
    return float(typical.mean()), float(typical.std())


def _integrate(
    signal: np.ndarray,
    noise: float,
    iterations: int = 30,
    aperture_factor: float = 3.0,
) -> tuple[SecondMoments, tuple[int, int, int, int]] | None:
    """The moments and their integration window (y1, y2, x1, x2) of ``signal``."""
    h, w = signal.shape
    window = (0, h, 0, w)
    start = np.where(signal > _BEAM_THRESHOLD_SIGMA * noise, signal, 0.0)
    result = _window_moments(start, window)
    seen = set()
    for _ in range(iterations):
        if result is None:
            return None
        # next integration window: aperture_factor x the major diameter around the center
        half = 0.5 * aperture_factor * result.d_major
        cy, cx = result.center_y, result.center_x
        new_window = (
            max(0, int(cy - half)),
            min(h, int(np.ceil(cy + half)) + 1),
            max(0, int(cx - half)),
            min(w, int(np.ceil(cx + half)) + 1),
        )
        if min(new_window[1] - new_window[0], new_window[3] - new_window[2]) < 3:
            break
        window = new_window
        result = _window_moments(signal, window)
        if window in seen:  # settled, or alternating between neighboring sizes
            break
        seen.add(window)
    if result is None or _hidden_by_noise(signal, window, result, noise):
        return None
    return result, window


def _window_moments(
    signal: np.ndarray, window: tuple[int, int, int, int]
) -> SecondMoments | None:
    y1, y2, x1, x2 = window
    part = signal[y1:y2, x1:x2]
    # the moments of the row and column sums: far fewer operations than per pixel
    col_sums, row_sums = part.sum(axis=0), part.sum(axis=1)
    total = row_sums.sum()
    if not total > 0:
        return None
    xs, ys = np.arange(x1, x2), np.arange(y1, y2)
    cx = xs @ col_sums / total
    cy = ys @ row_sums / total
    if not (x1 <= cx < x2 and y1 <= cy < y2):  # only noise
        return None
    dx, dy = xs - cx, ys - cy
    sxx = dx**2 @ col_sums / total
    syy = dy**2 @ row_sums / total
    sxy = dy @ (part @ dx) / total
    return _from_moments(cx, cy, sxx, syy, sxy)


def _hidden_by_noise(
    signal: np.ndarray,
    window: tuple[int, int, int, int],
    moments: SecondMoments,
    noise: float,
) -> bool:
    """Whether the noise could give a width like the one in ``moments``."""
    if not noise:
        return False
    y1, y2, x1, x2 = window
    part = signal[y1:y2, x1:x2]
    total = part.sum()
    if total < _MIN_SIGNAL_TO_NOISE * noise * np.sqrt(part.size):
        return True
    dx4 = ((np.arange(x1, x2) - moments.center_x) ** 4).sum() * (y2 - y1)
    dy4 = ((np.arange(y1, y2) - moments.center_y) ** 4).sum() * (x2 - x1)
    variance_noise = noise * np.sqrt(max(dx4, dy4)) / total
    return moments.d_minor <= 0 or bool(
        variance_noise > _MAX_NOISE_FRACTION * moments.d_major**2 / 16
    )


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
