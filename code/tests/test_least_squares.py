"""The solver of the beam fit, against results recorded with SciPy 1.18.1."""

from typing import Any

import numpy as np
import pytest
from src.analysis.fitting import fit_2d_gaussian
from src.analysis.least_squares import least_squares

T = np.linspace(0, 4, 41)
DECAY = 3 * np.exp(-1.3 * T) + 0.5 + 0.02 * np.sin(37 * T)


def rosenbrock(p: np.ndarray) -> np.ndarray:
    return np.array([10 * (p[1] - p[0] ** 2), 1 - p[0]])


def decay(p: np.ndarray) -> np.ndarray:
    return p[0] * np.exp(-p[1] * T) + p[2] - DECAY


INF = np.inf
#: residuals, start, lower bounds, upper bounds, most evaluations
PROBLEMS = {
    "inside": (rosenbrock, [-1.2, 1.0], [-3.0, -3.0], [3.0, 3.0], 500),
    "at a bound": (rosenbrock, [-1.2, 1.0], [-3.0, -3.0], [0.7, 3.0], 500),
    "start at a bound": (rosenbrock, [-2.0, 1.5], [-2.0, 1.5], [INF, INF], 500),
    "stopped": (rosenbrock, [-1.2, 1.0], [-3.0, -INF], [3.0, INF], 6),
    "decay": (decay, [1.0, 0.2, 0.0], [0.0, 0.0, -INF], [INF, 9.0, INF], 500),
    "decay at bounds": (decay, [1.0, 0.2, 0.0], [0.0, 0.0, -1.0], [2.5, 9.0, 0.4], 500),
}


def beams() -> dict[str, tuple[np.ndarray, dict[str, Any]]]:
    y, x = np.mgrid[:60, :80].astype(float)

    def beam(
        cx: float, cy: float, dx: float, dy: float, phi: float, height: float
    ) -> np.ndarray:
        u = (np.cos(phi) * (x - cx) + np.sin(phi) * (y - cy)) / dx
        v = (np.cos(phi) * (y - cy) - np.sin(phi) * (x - cx)) / dy
        return height * np.exp(-8 * (u**2 + v**2))

    ripple = 8 * np.sin(1.7 * x) * np.cos(2.3 * y)
    tilted = beam(37.3, 28.6, 30, 18, 0.4, 900) + ripple + 40
    cut = beam(2, 30, 40, 25, -0.3, 500) + ripple
    two = beam(25, 30, 14, 14, 0, 800) + beam(58, 25, 30, 20, 0.7, 500) + ripple
    return {
        "tilted": (tilted, {}),
        "cut off": (cut, {}),
        "two": (two, {}),
        "round": (tilted, {"symmetric": True, "y_diameter_ratio": 0.5}),
        "fixed size": (tilted, {"diameter_bounds": ((25, 25), (None, 15))}),
        "fixed peak": (tilted, {"peak_bounds": (800, 800), "offset_bounds": (0, None)}),
        "limited center": (
            cut,
            {"center_x_bounds": (5, 9), "center_y_bounds": (30, 30)},
        ),
    }


PROBLEM_RESULTS = {
    "inside": ([0.9999999996440851, 0.9999999990428728], True, 19),
    "at a bound": ([0.6999999999999998, 0.4899999998898037], True, 20),
    "start at a bound": ([-1.2210262473880105, 1.5000000000000122], True, 9),
    "stopped": ([-0.6916739563981049, 0.39927900995569754], False, 6),
    "decay": ([2.9990979125635415, 1.2986240160874964, 0.49938534664007594], True, 10),
    "decay at bounds": ([2.499999999999534, 0.9487213750909618, 0.4], True, 9),
}

BEAM_RESULTS = {
    "tilted": (900.0, 37.3, 28.6, 30.00000564, 18.00000338, 0.4, 39.99991544, 0.0),
    "cut off": (500.0000503, 1.999996484, 30.00000049, 40.00002182, 25.00000764,
                -0.2999998684, -8.504982434e-05, 0.0),
    "two": (796.9717933, 25.00006058, 29.99997204, 13.16620382, 13.16557257,
            -0.423852981, 26.05605799, 0.6152950473),
    "round": (870.6796048, 37.30011986, 28.60009569, 32.73544533, 16.36772267, 0.0,
              41.59418222, 0.1704053474),
    "fixed size": (992.4855663, 37.30000309, 28.60000403, 25.0, 15.0, 0.3999999989,
                   49.31163412, 0.1072005515),
    "fixed peak": (761.8220382, 37.30000557, 28.60000243, 32.64775777, 19.58860101,
                   0.3999957099, 38.17796175, 0.1198688095),
    "limited center": (481.649673, 5.0, 30.0, 33.29173485, 24.38582505,
                       -0.4899304571, 0.3713172595, 0.1072937459),
}  # fmt: skip


@pytest.mark.smoke
@pytest.mark.parametrize("name", PROBLEMS)
def test_solver_takes_the_same_steps_as_scipy(name: str):
    residuals, start, low, high, most = PROBLEMS[name]
    result = least_squares(
        residuals,
        np.array(start),
        (np.array(low), np.array(high)),
        max_evaluations=most,
    )
    expected, success, evaluations = PROBLEM_RESULTS[name]
    np.testing.assert_allclose(result.x, expected, rtol=1e-8)
    np.testing.assert_array_equal(result.residuals, residuals(result.x))
    assert (result.success, result.evaluations) == (success, evaluations)


@pytest.mark.smoke
@pytest.mark.parametrize("name", BEAM_RESULTS)
def test_beam_fits_match_those_with_scipy(name: str):
    image, options = beams()[name]
    fit = fit_2d_gaussian(image, **options)
    assert fit is not None
    np.testing.assert_allclose(fit, BEAM_RESULTS[name], rtol=1e-6, atol=1e-6)


@pytest.mark.filterwarnings("ignore::RuntimeWarning")
def test_solver_refuses_values_it_cannot_use():
    start, bounds = np.array([1.0]), (np.array([0.0]), np.array([2.0]))
    with pytest.raises(ValueError, match="outside the bounds"):
        least_squares(lambda p: p, start + 5, bounds, max_evaluations=9)
    with pytest.raises(ValueError, match="not finite at the start"):
        least_squares(lambda p: p * np.nan, start, bounds, max_evaluations=9)
    with pytest.raises(ValueError, match="derivatives are not finite"):
        least_squares(
            lambda p: p,
            start,
            bounds,
            lambda p: np.array([[np.inf]]),
            max_evaluations=9,
        )


def test_solver_steps_back_from_overflowing_residuals():
    def residuals(p: np.ndarray) -> np.ndarray:
        return np.array([np.inf if p[0] > 3 else (p[0] - 2.9) * 5, p[0] * 1e-3])

    bounds = np.array([-np.inf]), np.array([np.inf])
    slope = np.array(
        [[1.0], [1e-3]]
    )  # too small on purpose: the first step is too long
    result = least_squares(
        residuals, np.array([0.0]), bounds, lambda p: slope, max_evaluations=200
    )
    assert result.x[0] == pytest.approx(2.9, abs=0.01)
