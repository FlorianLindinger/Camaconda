# Copyright (c) 2001-2002 Enthought, Inc. 2003, SciPy Developers.
# SPDX-License-Identifier: BSD-3-Clause (full text: src/licenses/SciPy.txt)
"""Nonlinear least squares with bounds, without SciPy, whose size it saves.

A shortened version of ``scipy.optimize.least_squares`` (SciPy 1.18) for the case the
beam fit needs: dense Jacobian, linear loss, exact trust-region steps (method "trf").
It takes the same steps, so keep its order of operations when changing it.
"""

from collections.abc import Callable
from math import copysign
from typing import NamedTuple

import numpy as np
from numpy.linalg import norm, svd
from numpy.typing import NDArray

_Array = NDArray[np.float64]
_EPS = float(np.finfo(np.float64).eps)
_MAX_ALPHA_STEPS = 10  # per trust-region step


class LeastSquaresResult(NamedTuple):
    x: _Array
    residuals: _Array
    success: bool  # False: stopped by ``max_evaluations``
    evaluations: int  # of the residuals, without those for a numerical Jacobian


def least_squares(
    residuals: Callable[[_Array], _Array],
    start: _Array,
    bounds: tuple[_Array, _Array],
    jacobian: Callable[[_Array], _Array] | None = None,
    *,
    tolerance: float = 1e-6,
    max_evaluations: int,
) -> LeastSquaresResult:
    """Minimize the sum of the squared ``residuals`` within ``bounds``.

    Parameters
    ----------
    residuals
        Returns the residuals at given parameters, always the same number.
    start
        First parameters, within ``bounds``.
    bounds
        Lower and upper limits; infinite ones are allowed. Each lower one must be below
        its upper one.
    jacobian
        Derivatives of the residuals (rows) by the parameters (columns). Parameters are
        then scaled by them. None: numerical derivatives without scaling.
    tolerance
        Relative change of the cost or parameters, and size of the gradient, at which
        the search ends.
    max_evaluations
        The search gives up after this many calls of ``residuals``.

    Raises
    ------
    ValueError
        For values that are not finite or a start outside the bounds.
    numpy.linalg.LinAlgError
        If a step cannot be computed.
    """
    low, high = bounds
    if not start.size or not np.all((start >= low) & (start <= high)):
        raise ValueError("The start is empty or outside the bounds")
    x = _inside(start, low, high, 1e-10)
    f = residuals(x)
    if not np.isfinite(f).all():
        raise ValueError("The residuals are not finite at the start")

    def derivatives(x: _Array, f: _Array) -> _Array:
        if jacobian is not None:
            return jacobian(x)
        return _numerical_jacobian(residuals, x, f, low, high)

    jac = derivatives(x, f)
    evaluations = 1
    m, n = jac.shape
    cost = 0.5 * np.dot(f, f)
    gradient = jac.T.dot(f)
    scale_inv = np.ones(n)
    if jacobian is not None:
        scale_inv = np.sum(jac**2, axis=0) ** 0.5
        scale_inv[scale_inv == 0] = 1
    v, dv = _bound_scaling(x, gradient, low, high)
    v[dv != 0] *= scale_inv[dv != 0]
    radius = norm(x * scale_inv / v**0.5) or 1.0
    f_augmented = np.zeros(m + n)
    jac_augmented = np.empty((m + n, n))
    alpha = 0.0  # Levenberg-Marquardt parameter
    done = False
    while True:
        v, dv = _bound_scaling(x, gradient, low, high)
        gradient_norm = norm(gradient * v, ord=np.inf)
        done = done or bool(gradient_norm < tolerance)
        if done or evaluations >= max_evaluations:
            return LeastSquaresResult(x, f, done, evaluations)

        # "_h": variables scaled by the Jacobian and by the distance to the bounds
        scale = 1 / scale_inv
        v[dv != 0] *= scale_inv[dv != 0]
        d = v**0.5 * scale
        diag_h = gradient * dv * scale
        gradient_h = d * gradient
        f_augmented[:m] = f
        jac_augmented[:m] = jac * d
        jac_h = jac_augmented[:m]
        jac_augmented[m:] = np.diag(diag_h**0.5)
        if not np.isfinite(jac_augmented).all():
            raise ValueError("The derivatives are not finite")
        u, s, vt = svd(jac_augmented, full_matrices=False)
        uf = u.T.dot(f_augmented)
        quadratic = _Quadratic(jac_h, gradient_h, diag_h)
        theta = max(0.995, 1 - gradient_norm)  # how far to step back from a bound

        x_new, f_new, cost_new = x, f, cost
        reduction = -1.0
        while reduction <= 0 and evaluations < max_evaluations:
            step_h, alpha = _trust_region_step(m, uf, s, vt.T, radius, alpha)
            step, step_h, predicted = _best_step(
                x, quadratic, step_h, d, radius, low, high, theta
            )
            x_new = _inside(x + step, low, high, 0)
            f_new = residuals(x_new)
            evaluations += 1
            step_h_norm = norm(step_h)
            if not np.isfinite(f_new).all():
                radius = 0.25 * step_h_norm
                continue
            cost_new = 0.5 * np.dot(f_new, f_new)
            reduction = cost - cost_new
            if predicted > 0:
                ratio = reduction / predicted
            else:
                ratio = 1.0 if predicted == reduction == 0 else 0.0
            done = bool(
                (reduction < tolerance * cost and ratio > 0.25)
                or norm(step) < tolerance * (tolerance + norm(x))
            )
            if done:
                break
            new_radius = radius
            if ratio < 0.25:
                new_radius = 0.25 * step_h_norm
            elif ratio > 0.75 and step_h_norm > 0.95 * radius:
                new_radius = 2.0 * radius
            alpha *= radius / new_radius
            radius = new_radius

        if reduction > 0:
            x, f, cost = x_new, f_new, cost_new
            jac = derivatives(x, f)
            gradient = jac.T.dot(f)
            if jacobian is not None:
                scale_inv = np.maximum(np.sum(jac**2, axis=0) ** 0.5, scale_inv)


# --- Private helpers ---


class _Quadratic:
    """Model of the cost around the present point: ``0.5 s'(J'J + diag)s + g's``."""

    def __init__(self, jac: _Array, gradient: _Array, diag: _Array) -> None:
        self.jac = jac
        self.gradient = gradient
        self.diag = diag

    def value(self, s: _Array) -> float:
        js = self.jac.dot(s)
        return 0.5 * (np.dot(js, js) + np.dot(s * self.diag, s)) + np.dot(
            s, self.gradient
        )

    def lowest(
        self, s: _Array, shortest: float, longest: float, origin: _Array | None = None
    ) -> tuple[float, float]:
        """``t`` between the limits where ``origin + t * s`` is lowest; the value there."""
        js = self.jac.dot(s)
        a = 0.5 * (np.dot(js, js) + np.dot(s * self.diag, s))
        b = np.dot(self.gradient, s)
        c = 0.0
        if origin is not None:
            jo = self.jac.dot(origin)
            b += np.dot(jo, js)
            b += np.dot(origin * self.diag, s)
            c = 0.5 * np.dot(jo, jo) + np.dot(self.gradient, origin)
            c += 0.5 * np.dot(origin * self.diag, origin)
        t = [shortest, longest]
        if a != 0:
            extremum = -0.5 * b / a
            if shortest < extremum < longest:
                t.append(extremum)
        values = [ti * (a * ti + b) + c for ti in t]
        best = int(np.argmin(values))
        return t[best], values[best]


def _trust_region_step(
    m: int, uf: _Array, s: _Array, v: _Array, radius: float, alpha: float
) -> tuple[_Array, float]:
    """The best step of at most ``radius``, from the SVD; and its ``alpha``."""
    suf = s * uf

    def excess(alpha: float) -> tuple[float, float]:
        """How much longer than ``radius`` the step is, and the derivative of that."""
        denominator = s**2 + alpha
        length = norm(suf / denominator)
        return length - radius, -np.sum(suf**2 / denominator**3) / length

    full_rank = s[-1] > _EPS * m * s[0]
    lower = 0.0
    if full_rank:
        step = -v.dot(uf / s)
        if norm(step) <= radius:
            return step, 0.0
        phi, slope = excess(0.0)
        lower = -phi / slope
    upper = norm(suf) / radius
    if not full_rank and alpha == 0:
        alpha = max(0.001 * upper, (lower * upper) ** 0.5)
    for _ in range(_MAX_ALPHA_STEPS):
        if alpha < lower or alpha > upper:
            alpha = max(0.001 * upper, (lower * upper) ** 0.5)
        phi, slope = excess(alpha)
        if phi < 0:
            upper = alpha
        ratio = phi / slope
        lower = max(lower, alpha - ratio)
        alpha -= (phi + radius) * ratio / radius
        if abs(phi) < 0.01 * radius:
            break
    step = -v.dot(suf / (s**2 + alpha))
    return step * (radius / norm(step)), alpha


def _best_step(
    x: _Array,
    quadratic: _Quadratic,
    p_h: _Array,
    d: _Array,
    radius: float,
    low: _Array,
    high: _Array,
    theta: float,
) -> tuple[_Array, _Array, float]:
    """(step, scaled step, predicted reduction of the cost), staying within the bounds.

    The best of the shortened trust-region step, its reflection at the first bound and
    the steepest descent.
    """
    p = d * p_h
    if np.all((x + p >= low) & (x + p <= high)):
        return p, p_h, -quadratic.value(p_h)
    p_stride, hits = _stride_to_bound(x, p, low, high)
    r_h = np.where(hits, -p_h, p_h)
    r = d * r_h
    p = p * p_stride
    p_h = p_h * p_stride
    to_region = _stride_to_radius(p_h, r_h, radius)
    to_bound, _ = _stride_to_bound(x + p, r, low, high)
    stride = min(to_bound, to_region)
    shortest, longest = 0.0, -1.0
    if stride > 0:
        shortest = (1 - theta) * p_stride / stride
        longest = theta * to_bound if stride == to_bound else to_region
    r_value = np.inf
    if shortest <= longest:
        stride, r_value = quadratic.lowest(r_h, shortest, longest, p_h)
        r_h = r_h * stride + p_h
        r = r_h * d

    p = p * theta  # strictly inside
    p_h = p_h * theta
    p_value = quadratic.value(p_h)

    descent_h = -quadratic.gradient
    descent = d * descent_h
    to_region = radius / norm(descent_h)
    to_bound, _ = _stride_to_bound(x, descent, low, high)
    longest = theta * to_bound if to_bound < to_region else to_region
    stride, descent_value = quadratic.lowest(descent_h, 0.0, longest)

    if p_value < r_value and p_value < descent_value:
        return p, p_h, -p_value
    if r_value < p_value and r_value < descent_value:
        return r, r_h, -r_value
    return descent * stride, descent_h * stride, -descent_value


def _stride_to_radius(x: _Array, s: _Array, radius: float) -> float:
    """Largest ``t`` with ``x + t * s`` within ``radius``."""
    a = np.dot(s, s)
    c = np.dot(x, x) - radius**2
    if a == 0 or c > 0:
        raise ValueError("No step within the trust region")
    b = np.dot(x, s)
    # this order avoids the loss of significance of the usual formula
    q = -(b + copysign(np.sqrt(b * b - a * c), b))
    return max(q / a, c / q)


def _stride_to_bound(
    x: _Array, s: _Array, low: _Array, high: _Array
) -> tuple[float, NDArray[np.bool_]]:
    """Largest ``t`` with ``x + t * s`` within the bounds, and the bounds it reaches."""
    moves = s != 0
    strides = np.full_like(x, np.inf)
    with np.errstate(over="ignore"):
        strides[moves] = np.maximum(
            (low - x)[moves] / s[moves], (high - x)[moves] / s[moves]
        )
    shortest = np.min(strides)
    return shortest, (strides == shortest) & moves


def _bound_scaling(
    x: _Array, gradient: _Array, low: _Array, high: _Array
) -> tuple[_Array, _Array]:
    """Distance to the bound that the descent approaches (1: none) and its derivative."""
    v = np.ones_like(x)
    dv = np.zeros_like(x)
    up = (gradient < 0) & np.isfinite(high)
    v[up] = high[up] - x[up]
    dv[up] = -1
    down = (gradient > 0) & np.isfinite(low)
    v[down] = x[down] - low[down]
    dv[down] = 1
    return v, dv


def _inside(x: _Array, low: _Array, high: _Array, margin: float) -> _Array:
    """``x`` moved off the bounds by the relative ``margin``; 0: the least possible."""
    to_low, to_high = x - low, high - x
    if margin == 0:
        at_low, at_high = x <= low, x >= high
        lowest, highest = np.nextafter(low, high), np.nextafter(high, low)
    else:
        low_margin = margin * np.maximum(1, np.abs(low))
        high_margin = margin * np.maximum(1, np.abs(high))
        at_low = np.isfinite(low) & (to_low <= np.minimum(to_high, low_margin))
        at_high = np.isfinite(high) & (to_high <= np.minimum(to_low, high_margin))
        lowest, highest = low + low_margin, high - high_margin
    x = np.where(at_high, highest, np.where(at_low, lowest, x))
    outside = (x < low) | (x > high)  # nearly equal bounds
    x[outside] = 0.5 * (low[outside] + high[outside])
    return x


def _numerical_jacobian(
    residuals: Callable[[_Array], _Array],
    x: _Array,
    f: _Array,
    low: _Array,
    high: _Array,
) -> _Array:
    """Forward differences, or backward ones where a bound is too close."""
    steps = _EPS**0.5 * np.where(x >= 0, 1.0, -1.0) * np.maximum(1.0, np.abs(x))
    room_low, room_high = x - low, high - x
    crosses = (x + steps < low) | (x + steps > high)
    fits = np.abs(steps) <= np.maximum(room_low, room_high)
    steps[crosses & fits] *= -1
    steps[~fits] = np.where(room_high >= room_low, room_high, -room_low)[~fits]
    columns = []
    for index, step in enumerate(steps):
        moved = x.copy()
        moved[index] += step
        columns.append((residuals(moved) - f) / (moved[index] - x[index]))
    return np.array(columns).T
