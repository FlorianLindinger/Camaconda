"""Rotated 2-D Gaussian fit (beam diameter, position, angle).

Model: ``A * exp(-8 * ((x'/D_x)^2 + (y'/D_y)^2)) + offset`` with ``x', y'`` rotated by ``phi``,
so ``D_x`` and ``D_y`` are the 1/e² diameters.

``fit_2d_gaussian`` runs in a separate process (see ``acquisition.FitLoop``); this module keeps
its imports light (no Qt) so the worker process starts quickly.
"""

import numpy as np
from numba import njit
from scipy.ndimage import uniform_filter
from scipy.optimize import least_squares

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


def fit_2d_gaussian(
    image,
    maxfev=500,
    initial_guess=None,
    center_x_bounds=None,
    center_y_bounds=None,
    symmetric=False,
    y_diameter_ratio=1.0,
    diameter_bounds=None,
):
    """Fit the model to ``image``. Returns the ``FIT_RESULT_FIELDS`` tuple or ``None``.

    ``initial_guess`` (e.g. the previous fit) is only used while the beam is still there.
    ``center_x_bounds`` / ``center_y_bounds`` limit where the center may end up.
    ``diameter_bounds`` supplies an (optional minimum, optional maximum) pair
    for each fitted diameter in input-image pixels.
    A symmetric fit shares one diameter. ``y_diameter_ratio`` compensates for
    unequal x and y downsampling before the fit.
    The relative error is the RMS residual divided by the image's value range.
    """
    image = np.asarray(image, dtype=np.float64, order="C")
    h, w = image.shape
    vmin = float(image.min())
    vmax = float(image.max())
    vrange = vmax - vmin
    if vrange == 0:
        return None

    # Smooth before taking the maximum so single hot pixels don't win.
    smoothed = uniform_filter(image, size=3, mode="nearest")
    if initial_guess is not None and not _guess_is_on_peak(initial_guess, smoothed):
        initial_guess = None  # the beam moved away from the last fit: start fresh

    if initial_guess is None:
        peak_y, peak_x = np.unravel_index(np.argmax(smoothed), smoothed.shape)
        d_x, d_y = _estimate_axis_diameters(image)
        if diameter_bounds is None:
            d_x = d_y = (d_x + d_y) / 2
        initial_guess = [vrange, peak_x, peak_y, d_x, d_y, 0.0, vmin]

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
    if np.any(~np.isfinite(lb)) or np.any(np.isnan(ub)) or np.any(lb > ub):
        return None

    try:
        p0 = np.asarray(initial_guess, dtype=np.float64).reshape(-1)
    except (TypeError, ValueError):
        p0 = np.asarray([], dtype=np.float64)
    if p0.shape != (7,) or np.any(~np.isfinite(p0)):
        p0 = np.array(
            [vrange, w / 2.0, h / 2.0, max(3.0, w / 4.0), max(3.0, h / 4.0), 0.0, vmin],
            dtype=np.float64,
        )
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
    finite = np.isfinite(ub)
    margin[finite] = 0.01 * (ub[finite] - lb[finite])
    p0 = np.clip(p0, lb + margin, ub - margin)
    free = lb < ub
    has_fixed_parameters = not free.all()

    x2d, y2d = _grids(h, w)
    target = image.ravel()

    def parameters(p):
        if has_fixed_parameters:
            full = p0.copy()
            full[free] = p
            p = full
        if symmetric:
            amp, x, y, diameter, offset = p
            return (amp, x, y, diameter, diameter * y_diameter_ratio, 0.0, offset)
        return p

    def residuals(p):
        model, *_ = _model_and_jacobian(x2d, y2d, *parameters(p))
        return model - target

    def jacobian(p):
        _, *columns = _model_and_jacobian(x2d, y2d, *parameters(p))
        if symmetric:
            columns = [
                *columns[:3],
                columns[3] + y_diameter_ratio * columns[4],
                columns[6],
            ]
        if has_fixed_parameters:
            columns = [column for column, varies in zip(columns, free) if varies]
        return np.column_stack(columns)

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
    except (np.linalg.LinAlgError, ValueError, RuntimeError, FloatingPointError):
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
        except (np.linalg.LinAlgError, ValueError, RuntimeError, FloatingPointError):
            return None
    if not res.success:
        return None

    rms = np.sqrt(np.mean(res.fun * res.fun))
    relative_rms = rms / max(vrange, np.finfo(np.float64).eps)
    return (*(float(v) for v in parameters(res.x)), float(relative_rms))


def estimate_gaussian_diameter(image) -> float:
    """Mean 1/e² diameter from the second moments of the background-subtracted image."""
    d_x, d_y = _estimate_axis_diameters(image)
    return (d_x + d_y) / 2


def ellipticity(d_x: float, d_y: float) -> float:
    """Short diameter / long diameter (1 = round), as in ISO 11146."""
    long_d = max(d_x, d_y)
    return float(min(d_x, d_y) / long_d) if long_d > 0 else float("nan")


# --- Private helpers ---


def _estimate_axis_diameters(image) -> tuple[float, float]:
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
def _model_and_jacobian(x, y, A, x0, y0, Dx, Dy, phi, offset):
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


_grid_cache: dict = {}


def _grids(h, w):
    grids = _grid_cache.get((h, w))
    if grids is None:
        y2d, x2d = np.mgrid[0:h, 0:w]
        grids = (
            np.ascontiguousarray(x2d, dtype=np.float64),
            np.ascontiguousarray(y2d, dtype=np.float64),
        )
        _grid_cache[(h, w)] = grids
    return grids


def _guess_is_on_peak(initial_guess, smoothed_image, min_fraction=0.5):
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
