"""Rotated 2-D Gaussian fit (beam diameter, position, angle).

Model: ``A * exp(-8 * ((x'/D_x)^2 + (y'/D_y)^2)) + offset`` with ``x', y'`` rotated by ``phi``,
so ``D_x`` and ``D_y`` are the 1/e² diameters.

``fit_2d_gaussian`` runs in a separate process (see ``core.fit_loop``); this module keeps
its imports light (no Qt) so the worker process starts quickly.
"""

import warnings
from collections.abc import Sequence
from functools import lru_cache

import numpy as np
from numpy.typing import ArrayLike, NDArray

#: errors of an ill-conditioned fit: try the fallback, then give up
_FIT_ERRORS = (np.linalg.LinAlgError, ValueError, RuntimeError, FloatingPointError)

#: Result of ``fit_2d_gaussian``: (amplitude, x, y, D_x, D_y, angle_rad, offset, rel_error)
FIT_RESULT_FIELDS = (
    "amplitude",
    "x",
    "y",
    "d_x",
    "d_y",
    "angle_rad",
    "offset",
    "relative_error",
)


_OpenBounds = tuple[float | None, float | None]
_FloatArray = NDArray[np.float64]
_FitGuess = Sequence[float] | np.ndarray
_OffsetLimits = tuple[float, float, float, float]


def fit_2d_gaussian(
    image: ArrayLike,
    maxfev: int = 500,
    initial_guess: _FitGuess | None = None,
    center_x_bounds: tuple[float, float] | None = None,
    center_y_bounds: tuple[float, float] | None = None,
    symmetric: bool = False,
    y_diameter_ratio: float = 1.0,
    diameter_bounds: tuple[_OpenBounds, _OpenBounds] | None = None,
    amplitude_bounds: _OpenBounds = (None, None),
    offset_bounds: _OpenBounds = (None, None),
    peak_bounds: _OpenBounds = (None, None),
) -> tuple[float, ...] | None:
    """Fit a rotated Gaussian with optional size and intensity constraints.

    Parameters
    ----------
    image : array-like
        Two-dimensional intensity data.
    maxfev : int
        Maximum evaluations per solver attempt.
    initial_guess : array-like or None
        Seven model parameters, reused if the beam remains near that point.
    center_x_bounds, center_y_bounds : pair or None
        Center limits in input-image pixels.
    symmetric : bool
        Use a shared diameter.
    y_diameter_ratio : float
        Ratio of Y to X diameter in the fit grid for symmetric fits.
    diameter_bounds : pair of pairs or None
        Lower and upper diameter limits for each axis, in input-image pixels.
    amplitude_bounds, offset_bounds, peak_bounds : pair
        Intensity limits in image units. Equal endpoints fix the value and
        None leaves an explicit endpoint open. Peak is amplitude plus offset.

    Returns
    -------
    tuple or None
        ``FIT_RESULT_FIELDS``. The relative error is 0 for a perfect Gaussian and 1
        if it explains nothing of the beam; noise and background hardly count.

    Notes
    -----
    Least squares prefers a broad background with more total signal to a narrow peak.
    After an imperfect fit, the surroundings of the highest peak are therefore fitted alone,
    and the fit with the lower relative error is returned.
    """
    image = np.asarray(image, dtype=np.float64, order="C")
    limits = (
        symmetric,
        y_diameter_ratio,
        diameter_bounds,
        amplitude_bounds,
        offset_bounds,
        peak_bounds,
    )
    fit = _fit_from_guess(
        image, maxfev, initial_guess, center_x_bounds, center_y_bounds, *limits
    )
    if fit is not None and fit[-1] < _POOR_FIT_ERROR:
        return fit
    window = _peak_window(image, center_x_bounds, center_y_bounds)
    if window is None:
        return fit
    x0, y0, x1, y1 = window
    near = _fit_from_guess(
        np.ascontiguousarray(image[y0:y1, x0:x1]),
        maxfev,
        None,
        _shifted(center_x_bounds, x0),
        _shifted(center_y_bounds, y0),
        *limits,
    )
    if near is None:
        return fit
    amplitude, x, y, d_x, d_y, angle, offset, _ = near
    parameters = (amplitude, x + x0, y + y0, d_x, d_y, angle, offset)
    model = _model(*_grids(*image.shape), *parameters)
    error = _relative_error(
        image - offset,
        model.reshape(image.shape) - image,
        _smoothed(image) - offset,
    )
    # only if better by a margin: equal fits should not alternate from frame to frame
    if fit is not None and error > 0.95 * fit[-1]:
        return fit
    return (*parameters, error)


def estimate_gaussian_diameter(image: ArrayLike) -> float:
    """Mean 1/e² diameter from the second moments of the background-subtracted image."""
    d_x, d_y = _estimate_axis_diameters(image)
    return (d_x + d_y) / 2


def ellipticity(d_x: float, d_y: float) -> float:
    """Short diameter / long diameter (1 = round), as in ISO 11146."""
    long_d = max(d_x, d_y)
    return float(min(d_x, d_y) / long_d) if long_d > 0 else float("nan")


# --- Private helpers ---


#: from this relative error on, the surroundings of the peak are also fitted alone
_POOR_FIT_ERROR = 0.05


def _fit_from_guess(
    image: _FloatArray,
    maxfev: int,
    initial_guess: _FitGuess | None,
    center_x_bounds: tuple[float, float] | None,
    center_y_bounds: tuple[float, float] | None,
    symmetric: bool,
    y_diameter_ratio: float,
    diameter_bounds: tuple[_OpenBounds, _OpenBounds] | None,
    amplitude_bounds: _OpenBounds,
    offset_bounds: _OpenBounds,
    peak_bounds: _OpenBounds,
) -> tuple[float, ...] | None:
    """One least-squares fit of the whole ``image``, see ``fit_2d_gaussian``."""
    h, w = image.shape
    vmin = float(image.min())
    vmax = float(image.max())
    vrange = vmax - vmin
    if vrange == 0:
        return None

    # scipy takes about 0.5 s to import: not before the first fit, after start-up
    from scipy.optimize import least_squares

    # Smooth before taking the maximum so single hot pixels don't win.
    smoothed = _smoothed(image)
    if initial_guess is not None and not _guess_is_on_peak(initial_guess, smoothed):
        initial_guess = None  # the beam moved away from the last fit: start fresh

    if initial_guess is None:
        peak_y, peak_x = np.unravel_index(np.argmax(smoothed), smoothed.shape)
        d_x, d_y = _estimate_axis_diameters(image)
        if diameter_bounds is None:
            d_x = d_y = (d_x + d_y) / 2
        initial_guess = [vrange, int(peak_x), int(peak_y), d_x, d_y, 0.0, vmin]

    lb = np.array(
        [0.0, 0.01 * w, 0.01 * h, 3.0, 3.0, -np.pi / 2, vmin - vrange / 10],
        dtype=np.float64,
    )
    ub = np.array(
        [1.1 * vrange, 0.99 * w, 0.99 * h, w, h, np.pi / 2, vmin + 0.9 * vrange],
        dtype=np.float64,
    )
    if center_x_bounds is not None:
        lb[1], ub[1] = center_x_bounds
    if center_y_bounds is not None:
        lb[2], ub[2] = center_y_bounds
    if lb[1] < -0.5 or lb[2] < -0.5 or ub[1] > w - 0.5 or ub[2] > h - 0.5:
        # A spot centered outside the crop can have a peak higher than any sampled pixel.
        ub[0] = np.inf
    if diameter_bounds is not None:
        for axis, (minimum, maximum) in enumerate(diameter_bounds, start=3):
            lb[axis] = max(minimum or 0.0, np.finfo(float).eps)
            ub[axis] = np.inf if maximum is None else maximum
    for index, (low, high) in ((0, amplitude_bounds), (6, offset_bounds)):
        if low is not None or high is not None:
            lb[index] = low if low is not None else (0 if index == 0 else -np.inf)
            ub[index] = high if high is not None else np.inf
    peak_low, peak_high = peak_bounds
    limits: _OffsetLimits | None = None
    if peak_low is not None or peak_high is not None:
        # Eliminate the coupled peak inequality by fitting inside the offset
        # interval permitted by the current amplitude.
        peak_low = -np.inf if peak_low is None else peak_low
        peak_high = np.inf if peak_high is None else peak_high
        if peak_low > peak_high:
            return None
        offset_low, offset_high = (
            (-np.inf if offset_bounds[0] is None else offset_bounds[0]),
            (np.inf if offset_bounds[1] is None else offset_bounds[1]),
        )
        if offset_low > offset_high:
            return None
        limits = (offset_low, offset_high, peak_low, peak_high)
        lb[0] = max(lb[0], peak_low - offset_high)
        ub[0] = min(
            ub[0] if amplitude_bounds != (None, None) else np.inf,
            peak_high - offset_low,
        )
        both_finite = (np.isfinite(offset_low) or np.isfinite(peak_low)) and (
            np.isfinite(offset_high) or np.isfinite(peak_high)
        )
        fixed = offset_low == offset_high or peak_low == peak_high
        lb[6], ub[6] = 0.0, 0.0 if fixed else (1.0 if both_finite else np.inf)
    if np.any(np.isnan(lb)) or np.any(np.isnan(ub)) or np.any(lb > ub):
        return None

    try:
        p0 = np.array(initial_guess, dtype=np.float64, copy=True).reshape(-1)
    except (TypeError, ValueError):
        p0 = np.asarray([], dtype=np.float64)
    if p0.shape != (7,) or np.any(~np.isfinite(p0)):
        p0 = np.array(
            [vrange, w / 2.0, h / 2.0, max(3.0, w / 4.0), max(3.0, h / 4.0), 0.0, vmin],
            dtype=np.float64,
        )
    if limits is not None:
        p0[0] = np.clip(p0[0], lb[0], ub[0])
        base, scale, _ = _peak_offset(p0[0], 0.0, limits)
        p0[6] = (p0[6] - base) / scale if scale else 0.0
    if symmetric:
        diameter = (p0[3] + p0[4] / y_diameter_ratio) / 2
        lb[3] = max(lb[3], lb[4] / y_diameter_ratio)
        ub[3] = min(ub[3], ub[4] / y_diameter_ratio)
        keep = [0, 1, 2, 3, 6]
        p0, lb, ub = p0[keep], lb[keep], ub[keep]
        p0[3] = diameter
    if np.any(lb > ub):
        return None
    margin = np.zeros_like(lb)
    finite = np.isfinite(lb) & np.isfinite(ub)
    margin[finite] = 0.01 * (ub[finite] - lb[finite])
    p0 = np.clip(p0, lb + margin, ub - margin)
    free = lb < ub
    has_fixed_parameters = not free.all()

    x2d, y2d = _grids(h, w)
    target = image.ravel()

    def parameters(p: _FloatArray) -> _FloatArray | tuple[float, ...]:
        if has_fixed_parameters:
            full = p0.copy()
            full[free] = p
            p = full
        expanded: _FloatArray | tuple[float, ...] = p
        if symmetric:
            amp, x, y, diameter, offset = p
            expanded = (amp, x, y, diameter, diameter * y_diameter_ratio, 0.0, offset)
        if limits is not None:
            offset, _, _ = _peak_offset(expanded[0], expanded[-1], limits)
            return (*expanded[:-1], offset)
        return expanded

    def residuals(p: _FloatArray) -> _FloatArray:
        return _model(x2d, y2d, *parameters(p)) - target

    def jacobian(p: _FloatArray) -> _FloatArray:
        full_params = parameters(p)
        columns = _derivatives(x2d, y2d, *full_params[:6])
        if limits is not None:
            fraction = p[-1] if free[-1] else p0[-1]
            _, scale, slope = _peak_offset(full_params[0], fraction, limits)
            columns[0] = columns[0] + slope * columns[6]
            columns[6] = scale * columns[6]
        if symmetric:
            columns = [
                *columns[:3],
                columns[3] + y_diameter_ratio * columns[4],
                columns[6],
            ]
        if has_fixed_parameters:
            columns = [column for column, varies in zip(columns, free) if varies]
        return np.column_stack(columns)

    # far from the optimum SciPy's trust-region steps can overflow; the result is
    # still checked below, so its RuntimeWarnings would only clutter the messages
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        try:
            res = least_squares(
                residuals,
                x0=p0[free],
                bounds=(lb[free], ub[free]),
                jac=jacobian,
                method="trf",
                x_scale="jac",
                ftol=1e-6,
                gtol=1e-6,
                xtol=1e-6,
                max_nfev=maxfev,
            )
        except _FIT_ERRORS:
            # Fallback for occasional singular/ill-conditioned Jacobians.
            try:
                res = least_squares(
                    residuals,
                    x0=p0[free],
                    bounds=(lb[free], ub[free]),
                    jac="2-point",
                    method="trf",
                    x_scale=1.0,
                    ftol=1e-6,
                    gtol=1e-6,
                    xtol=1e-6,
                    max_nfev=maxfev,
                )
            except _FIT_ERRORS:
                return None
    if not res.success:
        return None

    fitted = tuple(float(v) for v in parameters(res.x))
    offset = fitted[-1]
    error = _relative_error(image - offset, res.fun.reshape(h, w), smoothed - offset)
    return (*fitted, error)


def _peak_window(
    image: _FloatArray,
    center_x_bounds: tuple[float, float] | None,
    center_y_bounds: tuple[float, float] | None,
) -> tuple[int, int, int, int] | None:
    """(x0, y0, x1, y1) around the highest peak; None: nothing narrower than the image.

    About 2.5 times as wide as the peak's 1/e² diameter, estimated at half its height.
    """
    from scipy.ndimage import label

    smoothed = _smoothed(image)
    y, x = (int(i) for i in np.unravel_index(np.argmax(smoothed), smoothed.shape))
    for position, bounds in ((x, center_x_bounds), (y, center_y_bounds)):
        if bounds is not None and not bounds[0] <= position <= bounds[1]:
            return None
    base = float(np.median(smoothed))
    islands, _count = label(smoothed >= base + 0.5 * (float(smoothed[y, x]) - base))
    rows, columns = np.nonzero(islands == islands[y, x])
    ends = []
    for indices, length in ((columns, image.shape[1]), (rows, image.shape[0])):
        first, last = int(indices.min()), int(indices.max())
        margin = max(5, round(1.6 * (last - first + 1)))
        ends.append((max(0, first - margin), min(length, last + margin + 1)))
    (x0, x1), (y0, y1) = ends
    if (x1 - x0) * (y1 - y0) > 0.7 * image.size:
        return None
    return x0, y0, x1, y1


def _shifted(
    bounds: tuple[float, float] | None, origin: int
) -> tuple[float, float] | None:
    return None if bounds is None else (bounds[0] - origin, bounds[1] - origin)


def _smoothed(image: _FloatArray) -> _FloatArray:
    from scipy.ndimage import uniform_filter  # slow import: not while starting

    return uniform_filter(image, size=3, mode="nearest")


def _peak_offset(
    amplitude: float, fraction: float, limits: _OffsetLimits
) -> tuple[float, float, float]:
    """Map a solver variable into the feasible offset interval for this amplitude."""
    offset_low, offset_high, peak_low, peak_high = limits
    if offset_low == offset_high:
        return offset_low, 0.0, 0.0
    if peak_low == peak_high:
        return peak_low - amplitude, 0.0, -1.0
    minimum = max(offset_low, peak_low - amplitude)
    maximum = min(offset_high, peak_high - amplitude)
    min_slope = -1.0 if peak_low - amplitude > offset_low else 0.0
    max_slope = -1.0 if peak_high - amplitude < offset_high else 0.0
    if not np.isfinite(minimum):
        return maximum - fraction, -1.0, max_slope
    if not np.isfinite(maximum):
        return minimum + fraction, 1.0, min_slope
    scale = max(0.0, maximum - minimum)
    slope = min_slope + fraction * (max_slope - min_slope)
    return minimum + fraction * scale, scale, slope


def _estimate_axis_diameters(image: ArrayLike) -> tuple[float, float]:
    # Subtract the baseline before finding the second moments. D = 4σ.
    values = np.asarray(image, dtype=np.float64)
    weights = np.maximum(values - np.median(values), 0.0)
    total = weights.sum()
    if total <= 0 or not np.isfinite(total):
        return 1.0, 1.0
    rows, cols = np.indices(weights.shape)
    widths = []
    for coords in (cols, rows):
        center = (coords * weights).sum() / total
        variance = ((coords - center) ** 2 * weights).sum() / total
        widths.append(float(4 * np.sqrt(max(0.0, variance))))
    return widths[0], widths[1]


def _model(
    x: _FloatArray,
    y: _FloatArray,
    A: float,
    x0: float,
    y0: float,
    Dx: float,
    Dy: float,
    phi: float,
    offset: float,
) -> _FloatArray:
    """The Gaussian at the pixels of ``_grids``, flattened."""
    _t, _u, gaussian = _exponential(x, y, x0, y0, Dx, Dy, phi)
    gaussian *= A
    gaussian += offset
    return gaussian.ravel()


def _derivatives(
    x: _FloatArray,
    y: _FloatArray,
    A: float,
    x0: float,
    y0: float,
    Dx: float,
    Dy: float,
    phi: float,
) -> list[_FloatArray]:
    """The derivatives of ``_model`` by its seven parameters, each flattened.

    The offset is no argument, because none of them depends on it.
    """
    c, s = np.cos(phi), np.sin(phi)
    t, u, gaussian = _exponential(x, y, x0, y0, Dx, Dy, phi)
    by_t = (16.0 * A) * gaussian
    by_u = by_t * u
    by_t *= t
    return [
        gaussian.ravel(),
        ((c / Dx) * by_t - (s / Dy) * by_u).ravel(),
        ((s / Dx) * by_t + (c / Dy) * by_u).ravel(),
        (by_t * t / Dx).ravel(),
        (by_u * u / Dy).ravel(),
        ((Dx / Dy - Dy / Dx) * by_t * u).ravel(),
        np.ones(gaussian.size),
    ]


def _exponential(
    x: _FloatArray,
    y: _FloatArray,
    x0: float,
    y0: float,
    Dx: float,
    Dy: float,
    phi: float,
) -> tuple[_FloatArray, _FloatArray, _FloatArray]:
    """``t = x'/D_x``, ``u = y'/D_y`` and ``exp(-8 * (t^2 + u^2))``."""
    # one row and one column are enough: NumPy combines them faster than two full grids
    dx = x[:1] - x0
    dy = y[:, :1] - y0
    c, s = np.cos(phi), np.sin(phi)
    t = (c / Dx) * dx + (s / Dx) * dy
    u = (-s / Dy) * dx + (c / Dy) * dy
    exponent = t * t
    exponent += u * u
    exponent *= -8.0
    return t, u, np.exp(exponent, out=exponent)


def _relative_error(
    beam: _FloatArray, residual: _FloatArray, smoothed: _FloatArray
) -> float:
    """RMS of ``residual`` relative to ``beam``, weighted by the brightness.

    ``beam`` is the image and ``smoothed`` the smoothed image, both minus the fitted
    offset. Products of neighboring pixels replace the squares: noise and hot pixels
    differ from pixel to pixel and cancel, but the shape of the beam does not. Pixels
    below 10 % of the peak have no weight: a sloping background would add up there.
    """
    # bright in the image or in the fit: a beam without a fit counts, and vice versa
    level = np.maximum(beam + residual, smoothed)
    weight = np.maximum(level - 0.1 * float(smoothed.max()), 0.0)

    def power(values: _FloatArray) -> float:
        rows = (weight[1:] + weight[:-1]) * values[1:] * values[:-1]
        columns = (weight[:, 1:] + weight[:, :-1]) * values[:, 1:] * values[:, :-1]
        return float(rows.sum() + columns.sum())

    total = power(beam)
    if total <= 0:
        return 1.0
    return float(np.sqrt(np.clip(power(residual) / total, 0.0, 1.0)))


@lru_cache(maxsize=8)  # a steady beam needs few sizes, a changing one always new ones
def _grids(h: int, w: int) -> tuple[_FloatArray, _FloatArray]:
    y2d, x2d = np.mgrid[0:h, 0:w]
    return (
        np.ascontiguousarray(x2d, dtype=np.float64),
        np.ascontiguousarray(y2d, dtype=np.float64),
    )


def _guess_is_on_peak(
    initial_guess: _FitGuess, smoothed_image: _FloatArray, min_fraction: float = 0.5
) -> bool:
    """True if the guessed center still sits on a bright part of the (smoothed) image.

    A previous fit is a good start for the next frame only while the beam stays there. If the
    image at the guessed center is below ``min_fraction`` of the peak height (above the
    background), the fit would get stuck on noise, so a fresh guess is better.
    """
    try:
        x0 = round(float(initial_guess[1]))
        y0 = round(float(initial_guess[2]))
    except (TypeError, ValueError, IndexError):
        return False
    h, w = smoothed_image.shape
    if not (0 <= x0 < w and 0 <= y0 < h):
        return False
    background = float(np.median(smoothed_image))
    peak = float(smoothed_image.max()) - background
    if peak <= 0:
        return True
    return float(smoothed_image[y0, x0]) - background >= min_fraction * peak
