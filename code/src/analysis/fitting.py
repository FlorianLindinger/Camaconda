"""Rotated 2-D Gaussian fit (beam diameter, position, angle).

Model: ``A * exp(-8 * ((x'/D_x)^2 + (y'/D_y)^2)) + offset`` with ``x', y'`` rotated by ``phi``,
so ``D_x`` and ``D_y`` are the 1/e² diameters.

``fit_2d_gaussian`` runs in a separate process (see ``acquisition.FitLoop``); this module keeps
its imports light (no Qt) so the worker process starts quickly.
"""

import warnings
from collections.abc import Sequence

import numpy as np
from numba import njit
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
    "relative_rms_error",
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
        ``FIT_RESULT_FIELDS`` with RMS residual divided by the image range.
    """
    image = np.asarray(image, dtype=np.float64, order="C")
    h, w = image.shape
    vmin = float(image.min())
    vmax = float(image.max())
    vrange = vmax - vmin
    if vrange == 0:
        return None

    # scipy takes about 0.5 s to import: not before the first fit, after start-up
    from scipy.ndimage import uniform_filter
    from scipy.optimize import least_squares

    # Smooth before taking the maximum so single hot pixels don't win.
    smoothed = uniform_filter(image, size=3, mode="nearest")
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
        model, *_ = _model_and_jacobian(x2d, y2d, *parameters(p))
        return model - target

    def jacobian(p: _FloatArray) -> _FloatArray:
        full_params = parameters(p)
        _, *columns = _model_and_jacobian(x2d, y2d, *full_params)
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

    rms = np.sqrt(np.mean(res.fun * res.fun))
    relative_rms = rms / max(vrange, np.finfo(np.float64).eps)
    return (*(float(v) for v in parameters(res.x)), float(relative_rms))


def estimate_gaussian_diameter(image: ArrayLike) -> float:
    """Mean 1/e² diameter from the second moments of the background-subtracted image."""
    d_x, d_y = _estimate_axis_diameters(image)
    return (d_x + d_y) / 2


def ellipticity(d_x: float, d_y: float) -> float:
    """Short diameter / long diameter (1 = round), as in ISO 11146."""
    long_d = max(d_x, d_y)
    return float(min(d_x, d_y) / long_d) if long_d > 0 else float("nan")


# --- Private helpers ---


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


@njit(
    "(float64[:,::1], float64[:,::1], float64, float64, float64, float64, float64, float64, float64)",
    fastmath=True,
    cache=True,
)
def _model_and_jacobian(
    x: _FloatArray,
    y: _FloatArray,
    A: float,
    x0: float,
    y0: float,
    Dx: float,
    Dy: float,
    phi: float,
    offset: float,
) -> tuple[_FloatArray, ...]:
    x_shift = x - x0
    y_shift = y - y0
    c = np.cos(phi)
    s = np.sin(phi)
    xp = c * x_shift + s * y_shift
    yp = -s * x_shift + c * y_shift
    t = xp / Dx
    u = yp / Dy
    g = np.exp(-8.0 * (t * t + u * u))
    inv_dx2 = 1.0 / (Dx * Dx)
    inv_dy2 = 1.0 / (Dy * Dy)
    # derivatives of E = -8 * (t^2 + u^2)
    de_dx0 = 16.0 * (c * xp * inv_dx2 - s * yp * inv_dy2)
    de_dy0 = 16.0 * (s * xp * inv_dx2 + c * yp * inv_dy2)
    de_ddx = 16.0 * ((xp * xp) / (Dx * Dx * Dx))
    de_ddy = 16.0 * ((yp * yp) / (Dy * Dy * Dy))
    dxp_dphi = -s * x_shift + c * y_shift
    dyp_dphi = -c * x_shift - s * y_shift
    de_dphi = -16.0 * (xp * dxp_dphi * inv_dx2 + yp * dyp_dphi * inv_dy2)

    ag = A * g
    return (
        (ag + offset).ravel(),
        g.ravel(),
        (ag * de_dx0).ravel(),
        (ag * de_dy0).ravel(),
        (ag * de_ddx).ravel(),
        (ag * de_ddy).ravel(),
        (ag * de_dphi).ravel(),
        np.ones_like(g).ravel(),
    )


_grid_cache: dict[tuple[int, int], tuple[_FloatArray, _FloatArray]] = {}


def _grids(h: int, w: int) -> tuple[_FloatArray, _FloatArray]:
    grids = _grid_cache.get((h, w))
    if grids is None:
        y2d, x2d = np.mgrid[0:h, 0:w]
        grids = (
            np.ascontiguousarray(x2d, dtype=np.float64),
            np.ascontiguousarray(y2d, dtype=np.float64),
        )
        _grid_cache[(h, w)] = grids
    return grids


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
