from collections.abc import Sequence
from pathlib import Path

import cv2
import numpy as np
import pytest
from cameras.simulated import FrameRenderer, scenario_beams
from src.analysis import processing
from src.analysis.fitting import ellipticity, fit_2d_gaussian
from src.analysis.processing import (
    ColormapMode,
    FitSummary,
    PowerScale,
    RollingAverage,
    apply_colormap,
    beam_contours,
    colormap_limits,
    downscaled_to_full_px,
    draw_crosshairs,
    draw_fit_guides,
    find_peak,
    full_to_downscaled_px,
    log_color_levels,
    orient,
)
from src.core.utils import com_port_sort_key

from tests.helpers import present


def fit_frame(frame: np.ndarray, *, initial_guess: Sequence[float] | None = None):
    result = fit_2d_gaussian(frame, maxfev=200, initial_guess=initial_guess)
    assert result is not None
    _amp, x, y, d_x, d_y, _angle, _offset, rel_error = result
    return x, y, sorted([d_x, d_y]), rel_error


@pytest.mark.smoke
def test_fit_recovers_known_beam():
    frame = FrameRenderer(seed=3).render(1.0, 0)
    beam = scenario_beams(1.0)[0]
    crop = frame[
        round(beam.y) - 60 : round(beam.y) + 60, round(beam.x) - 60 : round(beam.x) + 60
    ]
    x, y, (d_short, d_long), rel_error = fit_frame(crop)
    assert x + round(beam.x) - 60 == pytest.approx(beam.x, abs=0.3)
    assert y + round(beam.y) - 60 == pytest.approx(beam.y, abs=0.3)
    assert d_short == pytest.approx(beam.d_x, rel=0.04)
    assert d_long == pytest.approx(beam.d_y, rel=0.04)
    assert rel_error < 0.08


def test_stale_initial_guess_is_ignored_when_the_beam_moved():
    frame = FrameRenderer(seed=6).render(1.0, 0)[156:356, 220:420]  # beam at (100, 100)
    x, y, _, _ = fit_frame(
        frame, initial_guess=[5000.0, 20.0, 20.0, 40.0, 40.0, 0.0, 26000.0]
    )
    assert (x, y) == (pytest.approx(100.0, abs=0.5), pytest.approx(100.0, abs=0.5))


def test_hot_pixel_does_not_attract_the_start_guess():
    frame = FrameRenderer(seed=7).render(1.0, 0)[156:356, 220:420].astype(np.float64)
    frame[10, 10] += 20000
    x, y, _, _ = fit_frame(frame)
    assert (x, y) == (pytest.approx(100.0, abs=0.5), pytest.approx(100.0, abs=0.5))


def test_small_beam_is_fitted():
    beam = scenario_beams(17.0)[0]  # 6 px beam near the corner
    x0, y0 = round(beam.x) - 30, round(beam.y) - 30
    frame = FrameRenderer(seed=8).render(17.0, 0)[y0 : y0 + 60, x0 : x0 + 60]
    x, y, (d_short, d_long), _ = fit_frame(frame)
    assert x + x0 == pytest.approx(beam.x, abs=0.3)
    assert y + y0 == pytest.approx(beam.y, abs=0.3)
    assert d_short == pytest.approx(beam.d_x, rel=0.15)  # 6 px beam in 1 % noise
    assert d_long == pytest.approx(beam.d_y, rel=0.15)


def test_flat_image_gives_no_fit():
    assert fit_2d_gaussian(np.full((20, 20), 7.0)) is None


@pytest.mark.parametrize(
    ("minor", "major", "center", "lit", "dark"),
    [
        (True, False, False, (15, 25), (25, 37)),
        (False, True, False, (25, 37), (15, 25)),
        (False, False, True, (18, 25), (25, 25)),
    ],
)
def test_fit_guides_follow_rotated_axes_independently(
    minor: bool, major: bool, center: bool, lit: tuple[int, int], dark: tuple[int, int]
):
    image = np.zeros((51, 51, 3), np.uint8)
    draw_fit_guides(
        image, 25, 25, 20, 24, np.pi / 2, minor=minor, major=major, center=center
    )
    assert np.all(image[lit] == 255)
    assert np.all(image[dark] == 0)


def test_fit_guides_skip_a_diverged_fit_instead_of_crashing():
    image = np.zeros((51, 51, 3), np.uint8)
    for x, d in ((25, 1e30), (25, float("inf")), (1e12, 20), (float("nan"), 20)):
        draw_fit_guides(image, x, 25, d, 20, 0.3, minor=True, major=True, center=True)
    draw_fit_guides(image, 25, 25, 1e30, 20, 0.0, minor=True, major=True, center=False)
    assert image[25, 50].any()  # a huge (capped) axis still reaches the edge


@pytest.mark.parametrize("center", [False, True])
def test_fit_axes_keep_center_circle_clear(center: bool):
    image = np.full((71, 71, 3), 64, np.uint8)
    ring_only = image.copy()
    draw_fit_guides(
        ring_only,
        35,
        35,
        18,
        50,
        0.6,
        minor=False,
        major=False,
        center=center,
        thickness=4,
        center_radius=10,
    )
    draw_fit_guides(
        image,
        35,
        35,
        18,
        50,
        0.6,
        minor=True,
        major=True,
        center=center,
        thickness=4,
        center_radius=10,
    )
    y, x = np.ogrid[:71, :71]
    inside = (x - 35) ** 2 + (y - 35) ** 2 < 100
    np.testing.assert_array_equal(image[inside], ring_only[inside])
    assert np.any(image[~inside] != ring_only[~inside])


def test_symmetric_fit_constrains_an_oval_and_reports_its_residual():
    y, x = np.mgrid[:57, :73]
    image = 4 + 400 * np.exp(-8 * (((x - 35) / 25) ** 2 + ((y - 27) / 15) ** 2))
    ellipse = fit_2d_gaussian(image)
    circle = fit_2d_gaussian(image, symmetric=True)
    assert ellipse is not None and circle is not None
    assert ellipse[3] != pytest.approx(ellipse[4])
    assert circle[3] == circle[4] and circle[5] == 0
    assert circle[1:3] == pytest.approx((35, 27), abs=0.1)
    assert circle[-1] > ellipse[-1] + 0.01


@pytest.mark.parametrize("noise", [0, 10, 50])
def test_fit_error_shows_a_wrong_shape_but_not_noise_or_background(noise: float):
    y, x = np.mgrid[:120, :160]

    def beam(center_x: float) -> np.ndarray:
        return 1000 * np.exp(-8 * ((x - center_x) ** 2 + (y - 60) ** 2) / 30**2)

    background = np.random.default_rng(2).normal(100, noise, x.shape) + x / 3
    one = fit_2d_gaussian(background + beam(80))
    two = fit_2d_gaussian(background + beam(55) + beam(105))
    assert one is not None and two is not None
    assert one[-1] < 0.08
    assert two[-1] > 0.35


@pytest.mark.parametrize("symmetric", [False, True])
def test_fit_prefers_the_peak_to_a_broad_background(symmetric: bool):
    y, x = np.mgrid[:200, :240]

    def spot(center: tuple[float, float], diameter: float) -> np.ndarray:
        x0, y0 = center
        return np.exp(-8 * ((x - x0) ** 2 + (y - y0) ** 2) / diameter**2)

    noise = np.random.default_rng(5).normal(0, 0.5, x.shape)
    image = 2 + 12 * spot((120, 100), 260) + 68 * spot((135, 90), 18) + noise
    bounds = (20.0, 220.0), (20.0, 180.0)
    fit = None
    for _frame in range(3):  # also when the last result is the next start
        fit = fit_2d_gaussian(
            image,
            initial_guess=None if fit is None else fit[:7],
            center_x_bounds=bounds[0],
            center_y_bounds=bounds[1],
            symmetric=symmetric,
        )
        assert fit is not None
        assert fit[1:3] == pytest.approx((135, 90), abs=0.2)
        assert fit[3:5] == pytest.approx((18, 18), rel=0.05)
        assert fit[-1] < 0.1


def test_ellipticity():
    assert ellipticity(50, 100) == 0.5 and ellipticity(100, 50) == 0.5


def test_power_scale_round_trips():
    scale = PowerScale(100.0, 300.0)
    assert scale.to_percent(300.0) == pytest.approx(100.0)
    for subtracted in (False, True):
        values = np.array([-5.0, 0.0, 42.0, 130.0])
        back = scale.to_percent(scale.to_raw(values, subtracted), subtracted)
        np.testing.assert_allclose(back, values)


def test_apply_colormap_matches_opencv():
    image = np.arange(256 * 4, dtype=np.int32).reshape(4, 256) // 4 * 3 + 1000
    limits = colormap_limits(image, ColormapMode.RELATIVE, None, False, None)
    rgb = apply_colormap(image, limits, "Jet")
    gray = ((image - image.min()) / (image.max() - image.min()) * 255).astype(np.uint8)
    expected = cv2.cvtColor(
        cv2.applyColorMap(gray, cv2.COLORMAP_JET), cv2.COLOR_BGR2RGB
    )
    assert np.abs(rgb.astype(int) - expected.astype(int)).max() <= 4


@pytest.mark.parametrize("log_scale", [False, True])
@pytest.mark.parametrize("name", ["Default", "Jet", "Gray 8"])
def test_colors_of_large_16_bit_images_match_small_ones(name: str, log_scale: bool):
    values = np.arange(65536, dtype=np.uint16).reshape(256, 256)  # colored directly
    large = np.tile(values, (2, 3))  # colored with a table
    for limits in ((-3.7, 65535.0), (1000.25, 1817.5), (20000.0, 61234.5)):
        expected = apply_colormap(values, limits, name, log_scale)
        colors = apply_colormap(large, limits, name, log_scale)
        np.testing.assert_array_equal(colors, np.tile(expected, (2, 3, 1)))


def test_log_colors_give_each_decade_an_equal_share_of_the_colors():
    levels = np.array([0.0, 0.255, 2.55, 25.5, 255.0], dtype=np.float32)
    log_color_levels(levels)
    # 0, 1e-3, 1e-2, 1e-1, 1 of the range: log(1 + 999 x) / log(1000)
    expected = 255 * np.log1p(999 * np.array([0, 1e-3, 1e-2, 1e-1, 1])) / np.log1p(999)
    assert levels == pytest.approx(expected, abs=0.01)
    assert levels[3] == pytest.approx(2 * 255 / 3, abs=1)  # a decade ≈ a third
    image = np.array([[0.0, 10.0, 1000.0]])
    linear = apply_colormap(image, (0, 1000), "Gray")
    log = apply_colormap(image, (0, 1000), "Gray", log_scale=True)
    assert linear[0, 1, 0] < log[0, 1, 0]  # faint values brighter
    assert (log[0, 0] == linear[0, 0]).all() and (log[0, 2] == linear[0, 2]).all()


@pytest.mark.parametrize("log_scale", [False, True])
def test_8_bit_images_get_the_same_colors_as_computed_ones(log_scale: bool):
    image = np.arange(256, dtype=np.uint8).reshape(16, 16)
    for name in ("Jet", "Gray 8", "Default"):
        for limits in ((0, 255), (-3.3, 180.5), (25.0, 300.0)):
            np.testing.assert_array_equal(
                apply_colormap(image, limits, name, log_scale),
                apply_colormap(image.astype(np.float32), limits, name, log_scale),
            )


def test_beam_contours_follow_the_fwhm_and_1_over_e2_of_a_gaussian():
    yy, xx = np.mgrid[0:101, 0:121]
    sigma = 10.0
    beam = 100 + 1000 * np.exp(-((xx - 60) ** 2 + (yy - 50) ** 2) / (2 * sigma**2))
    beam[5, 5] = 2000  # a hot pixel far away: smoothed below 50 %, gone
    fwhm, wide = beam_contours(beam, (0.5, 0.135))  # baseline from the border: 100
    radius_fwhm = np.sqrt(cv2.contourArea(max(fwhm, key=cv2.contourArea)) / np.pi)
    radius_wide = np.sqrt(cv2.contourArea(max(wide, key=cv2.contourArea)) / np.pi)
    # FWHM radius = 1.177 σ, 1/e² radius = 2 σ (pixel-boundary outline: about ±1 px)
    assert radius_fwhm == pytest.approx(1.177 * sigma, abs=1.2)
    assert radius_wide == pytest.approx(2 * sigma, abs=1.2)
    assert beam_contours(np.full((10, 10), 5.0), (0.5,)) == ((),)
    # levels from another image: a brighter beam outside this region
    brighter = beam_contours(beam, (0.5,), reference=3 * beam - 200)[0]
    assert brighter == ()  # its half maximum is above this beam's peak
    noise = np.random.default_rng(0).normal(100, 5, (60, 60))
    assert beam_contours(noise, (0.5, 0.135)) == ((), ())  # no beam: no outlines
    shifted = beam_contours(beam + 300, (0.135,))[0]  # a dark level: same outline
    assert np.sqrt(cv2.contourArea(max(shifted, key=cv2.contourArea)) / np.pi) == (
        pytest.approx(radius_wide, abs=0.5)
    )
    with_nan = beam.copy()
    with_nan[0, 0] = np.nan  # a NaN counts as 0, as before the finite shortcut
    zeroed = beam.copy()
    zeroed[0, 0] = 0
    for got, expected in zip(
        beam_contours(with_nan, (0.5,))[0], beam_contours(zeroed, (0.5,))[0]
    ):
        np.testing.assert_array_equal(got, expected)


def test_beam_contours_keep_only_the_largest_of_many():
    image = np.zeros((300, 300))
    blocks = np.arange(300) % 20 < 8
    image[np.ix_(blocks, blocks)] = 1000.0  # 225 islands of 8 x 8 px
    image[100:140, 100:140] = 1000.0  # and a large one
    levels = beam_contours(image, (0.5, 0.135))
    assert [len(contours) for contours in levels] == [50, 50]
    for contours in levels:
        areas = [cv2.contourArea(contour) for contour in contours]
        assert areas[0] == max(areas) > 1000


def test_beam_contours_leave_out_islands_of_a_few_pixels(
    monkeypatch: pytest.MonkeyPatch,
):
    def unchanged(image: np.ndarray) -> tuple[np.ndarray, int]:
        return np.asarray(image, np.float32), 1

    # smoothing would change the size of small islands
    monkeypatch.setattr(processing, "_smoothed", unchanged)
    image = np.zeros((60, 60))
    image[30:40, 30:40] = 1000.0
    for column, pixels in ((5, 3), (10, 4), (20, 11), (40, 12)):
        image[10, column : column + pixels] = 1000.0
    levels = beam_contours(image, (0.5, 0.135))
    assert [len(contours) for contours in levels] == [4, 2]


def test_beam_contours_keep_a_beam_of_one_pixel():
    image = np.zeros((60, 60))
    image[30, 30] = 1000.0
    assert [len(contours) for contours in beam_contours(image, (0.5, 0.135))] == [1, 1]


def test_beam_contours_of_large_images_stay_in_place(monkeypatch: pytest.MonkeyPatch):
    from src import config

    y, x = np.mgrid[:301, :401]
    beam = 200 * np.exp(-8 * ((x - 180) ** 2 + (y - 120) ** 2) / 100**2)
    noise = np.random.default_rng(0).normal(10, 25, beam.shape)
    for image in (beam + 10, beam + noise):
        boxes = []
        for limit in (10**9, 1):  # full and half resolution
            monkeypatch.setattr(config, "CONTOUR_HALF_RESOLUTION_PIXELS", limit)
            levels = beam_contours(image, (0.5, 0.135))
            boxes.append([cv2.boundingRect(level[0]) for level in levels])
        np.testing.assert_allclose(boxes[0], boxes[1], atol=12)
        x0, y0, width, height = boxes[1][0]
        assert (x0 + width / 2, y0 + height / 2) == pytest.approx((180, 120), abs=6)


def test_find_peak_skips_nan_and_infinite_values():
    image = np.zeros((10, 10), np.float32)
    image[5, 4] = 7
    assert find_peak(image) == (4, 5)
    image[0, 0] = np.nan  # ignored, not the "largest" value
    assert find_peak(image) == (4, 5)
    assert find_peak(np.full((3, 3), np.nan)) == (0, 0)
    image[1, 1] = np.inf
    assert find_peak(image) == (1, 1)
    assert find_peak(np.full((3, 3), -np.inf)) == (0, 0)  # nothing finite
    image[1, 1] = 0
    assert find_peak(image, 1.0) == (4, 5)  # blurred: the NaN counts as 0


@pytest.mark.parametrize("dtype", [np.uint8, np.uint16])
def test_find_peak_of_camera_values_is_the_first_brightest_pixel(dtype: type):
    image = np.zeros((30, 40), dtype=dtype)
    image[12, 7] = image[12, 9] = image[20, 3] = np.iinfo(dtype).max
    assert find_peak(image) == (7, 12)
    assert find_peak(image[5:, 8:]) == (1, 7)
    assert find_peak(image.astype(np.float32)) == (7, 12)


def test_find_peak_with_a_wide_blur_matches_blurring_the_whole_image():
    rng = np.random.default_rng(0)
    rows, columns = np.ogrid[:300, :400]
    for x, y in ((150, 120), (0, 299), (397, 3)):  # also at the edges
        beam = 100 * np.exp(-((columns - x) ** 2 + (rows - y) ** 2) / 800)
        image = (beam + rng.normal(0, 5, beam.shape)).astype(np.float32)
        image[200, 300] = 1000  # a hot pixel
        for sigma in (5.0, 12.0, 30.0):
            blurred = cv2.GaussianBlur(image, (0, 0), sigma)
            expected = np.unravel_index(np.argmax(blurred), blurred.shape)
            assert find_peak(image, sigma) == (expected[1], expected[0])


def test_crosshairs_span_the_image_with_their_own_dash_pattern():
    image = np.zeros((40, 50, 3), dtype=np.uint8)
    styles = {"peak": ((255, 0, 0), 0), "fit": ((0, 0, 255), 3)}
    draw_crosshairs(image, {"peak": (10, 20), "fit": (30, 5)}, styles)
    # solid row, except where the other crosshair's outlined column crosses it
    assert (image[20, :, 0] == 255).sum() >= 46
    fit_row = image[5, :, 2] == 255
    assert 15 < fit_row.sum() < 35  # dotted: about half the width
    assert (image[:, 10, 0] == 255).sum() >= 39  # solid column


def test_colormap_limits_custom_mode():
    scale = PowerScale(0.0, 200.0)
    limits = colormap_limits(None, ColormapMode.CUSTOM, scale, False, (10.0, 50.0))
    assert limits == (20.0, 100.0)


def test_downscale_mapping_keeps_the_centroid():
    yy, xx = np.mgrid[0:40, 0:40]
    blob = np.exp(-((xx - 17.3) ** 2 + (yy - 22.6) ** 2) / 20.0).astype(np.float32)
    small = cv2.resize(blob, (10, 10), interpolation=cv2.INTER_AREA)
    sx = np.mgrid[0:10, 0:10][1]
    cx = (small * sx).sum() / small.sum()
    assert downscaled_to_full_px(cx, 4) == pytest.approx(17.3, abs=0.05)
    assert downscaled_to_full_px(full_to_downscaled_px(3.7, 4), 4) == pytest.approx(3.7)


def test_rolling_average():
    average = RollingAverage()
    frames = [np.full((2, 2), v, np.uint16) for v in (10, 20, 30)]
    results = [average.add(f, 2) for f in frames]
    assert results[-1][0, 0] == 25
    assert average.add(frames[0], 1) is frames[0]


def test_orient():
    image = np.arange(6).reshape(2, 3)
    assert orient(image, 90, False).shape == (3, 2)
    np.testing.assert_array_equal(orient(image, 0, True), image[:, ::-1])
    assert orient(image, 0, False) is image


def test_fit_summary_texts():
    summary = FitSummary.from_fit(
        (1, 12.5, 7.0, 10.0, 20.0, 0.0, 0, 0.03), pixel_size_um=10
    )
    full, medium, compact = summary.texts()
    assert summary.d_short_um == 100 and summary.ellipticity == 0.5
    assert "12.5 | 7.0" in full and "Ellipticity: 0.50" in full and "3% error" in full
    assert "150" in medium and "150" in compact


def test_com_ports_are_sorted_by_number():
    assert sorted(["COM10", "COM2", "/dev/ttyUSB0"], key=com_port_sort_key) == [
        "/dev/ttyUSB0",
        "COM2",
        "COM10",
    ]


def test_gaussian_image_peaks_at_center():
    from src.analysis.processing import gaussian_image

    image = gaussian_image((10.0, 5.0, 3.0, 4.0, 4.0, 0.0, 1.0, 0.0), 0, 0, 11, 7)
    assert image.shape == (7, 11)
    assert np.unravel_index(np.argmax(image), image.shape) == (3, 5)
    assert image.max() == pytest.approx(11.0)


def test_running_statistics_match_those_of_the_whole_series():
    from src.analysis.stability import RunningStatistics, statistics

    rng = np.random.default_rng(2)
    t = np.arange(500) / 10
    series = {"t": t, "max": 1e4 + rng.normal(size=500) + 0.02 * t}
    series |= {key: rng.normal(50, 2, 500) for key in ("fit_x", "fit_y")}
    series["fit_x"][100:140] = np.nan
    series["fit_y"][:60] = np.nan
    running = RunningStatistics()
    for start, end in ((0, 1), (1, 1), (1, 50), (50, 330), (330, 500)):
        running.add({key: values[start:end] for key, values in series.items()})
    rows, expected = running.rows({}), statistics(series, {})
    assert [row["quantity"] for row in rows] == [row["quantity"] for row in expected]
    power = rows[0]
    assert power["mean"] == pytest.approx(series["max"].mean())
    assert power["std"] == pytest.approx(series["max"].std(ddof=1))
    assert power["drift_per_min"] == pytest.approx(
        60 * np.polyfit(t, series["max"], 1)[0]
    )
    for row, whole in zip(rows, expected):
        numbers = {k: v for k, v in whole.items() if not isinstance(v, str)}
        assert {k: v for k, v in row.items() if k in numbers} == pytest.approx(
            numbers, nan_ok=True
        )
    assert [r["quantity"] for r in running.rows({}, ["max"])] == ["Peak power"]


def test_stability_statistics(tmp_path: Path):
    from src.analysis.stability import (
        append_csv,
        convert,
        save_csv,
        statistics,
        statistics_text,
    )

    t = np.arange(100) * 0.1
    samples = {
        "t": t,
        "max": 50 + 0.5 * np.sin(t),
        "fit_x_px": 100 + np.cos(t),
        "fit_y_px": 200 + np.sin(t),
    }
    series, units = convert(samples, ("max", "fit_x", "fit_y"), 2.0)
    assert units == {"max": "%", "fit_x": "µm", "fit_y": "µm"}
    assert series["fit_x"][0] == pytest.approx(2 * (100 + np.cos(0)))
    rows = {r["quantity"]: r for r in statistics(series, units)}
    assert rows["Peak power"]["mean"] == pytest.approx(50, abs=0.2)
    assert rows["Pointing (radial RMS)"]["unit"] == "µm"
    assert "Peak power [%]" in statistics_text(list(rows.values()))
    save_csv(tmp_path / "run.csv", series, units, list(rows.values()))
    assert "Max power" in (tmp_path / "run_stats.csv").read_text(encoding="utf-8")
    append_csv(tmp_path / "parts.csv", {k: v[:30] for k, v in series.items()}, units, 0)
    append_csv(tmp_path / "parts.csv", {k: v[30:] for k, v in series.items()}, units, 0)
    save_csv(tmp_path / "dated.csv", series, units, [], 0)
    parts = (tmp_path / "parts.csv").read_bytes()
    assert parts == (tmp_path / "dated.csv").read_bytes()
    # without a pixel size the lengths stay in pixels (the fit plots used to stay empty)
    series, units = convert(samples, ("fit_x",), None)
    assert units == {"fit_x": "px"} and np.isfinite(series["fit_x"]).all()


def test_outlier_pixels_found():
    from src.analysis.dead_pixels import (
        displayed_to_raw_pixel,
        find_outlier_pixels,
        raw_to_displayed_pixels,
    )

    image = np.random.default_rng(0).normal(1000, 5, (50, 60)).astype(np.uint16)
    image[10, 20] = 5000
    assert find_outlier_pixels(image, 8) == [(10, 20)]
    assert displayed_to_raw_pixel((0, 0), (60, 50), 90, False) == (0, 59)
    for rotation in (0, 90, 180, 270):
        for mirror in (False, True):
            shown = raw_to_displayed_pixels(
                [(10, 20), (0, 59)], (50, 60), rotation, mirror
            )
            shape = (60, 50) if rotation in (90, 270) else (50, 60)
            assert [
                displayed_to_raw_pixel(pixel, shape, rotation, mirror)
                for pixel in shown
            ] == [(10, 20), (0, 59)]


def test_second_moments_of_a_gaussian_equal_its_1_over_e2_diameter():
    from src.analysis.second_moments import second_moment_widths

    yy, xx = np.mgrid[0:200, 0:240].astype(np.float64)
    angle = 0.4
    c, s = np.cos(angle), np.sin(angle)
    xp, yp = c * (xx - 120) + s * (yy - 100), -s * (xx - 120) + c * (yy - 100)
    image = 1000 * np.exp(-8 * ((xp / 60) ** 2 + (yp / 30) ** 2)) + 50  # + background
    moments = second_moment_widths(image)
    assert moments is not None
    assert moments.d_major == pytest.approx(60, rel=0.02)
    assert moments.d_minor == pytest.approx(30, rel=0.02)
    assert (moments.center_x, moments.center_y) == (
        pytest.approx(120),
        pytest.approx(100),
    )


@pytest.mark.parametrize("diameter", [4, 12, 60])
def test_binned_second_moments_match_those_of_all_pixels(diameter: float):
    from src.analysis.second_moments import (
        binned_second_moment_widths,
        second_moment_widths,
    )

    rows, columns = np.mgrid[0:201, 0:243].astype(np.float64)
    x, y = columns - 118.3, rows - 97.6
    along, across = 0.8 * x + 0.6 * y, 0.8 * y - 0.6 * x
    image = 1000 * np.exp(
        -8 * (along**2 / (1.5 * diameter) ** 2 + across**2 / diameter**2)
    )
    full = second_moment_widths(image)
    binned = binned_second_moment_widths(image)
    assert full is not None and binned is not None
    for name in ("center_x", "center_y"):
        assert getattr(binned, name) == pytest.approx(getattr(full, name), abs=0.01)
    for name in ("d_major", "d_minor", "d_x", "d_y"):
        assert getattr(binned, name) == pytest.approx(getattr(full, name), rel=0.005)
    assert binned.angle_rad == pytest.approx(full.angle_rad, abs=0.01)
    small = image[95:100, 110:126]  # too small for 2 x 2 averages
    assert binned_second_moment_widths(small) == second_moment_widths(small)


@pytest.mark.parametrize(
    ("diameter", "peak", "noise", "dtype"),
    [
        (40, 300, 1, np.float32),
        (100, 100, 1, np.float32),
        (200, 30, 1, np.float32),
        (100, 200, 0.4, np.uint8),  # less than one count of noise
        (100, 200, 1, np.uint16),
    ],
)
def test_noise_does_not_widen_d4s_and_d80(
    diameter: float, peak: float, noise: float, dtype: type
):
    from src.analysis.second_moments import (
        D80_TO_GAUSSIAN_DIAMETER,
        encircled_power_d80,
        second_moment_widths,
    )

    rng = np.random.default_rng(0)
    rows, columns = np.ogrid[:400, :400]
    radius_sq = (columns - 210) ** 2 + (rows - 190) ** 2
    beam = peak * np.exp(-8 * radius_sq / diameter**2) + 8.3
    image = beam + rng.normal(0, noise, beam.shape)
    if np.issubdtype(dtype, np.integer):
        image = np.round(image)
    image = image.astype(dtype)
    moments = second_moment_widths(image)
    assert moments is not None
    assert moments.d_major == pytest.approx(diameter, rel=0.05)
    assert moments.d_minor == pytest.approx(diameter, rel=0.05)
    d80 = encircled_power_d80(image)
    assert d80 is not None
    assert d80 * D80_TO_GAUSSIAN_DIAMETER == pytest.approx(diameter, rel=0.02)


@pytest.mark.parametrize("peak", [0, 10])
def test_a_beam_hidden_by_noise_has_no_width(peak: float):
    from src.analysis.second_moments import encircled_power_d80, second_moment_widths

    rng = np.random.default_rng(0)
    rows, columns = np.ogrid[:400, :400]
    beam = peak * np.exp(-8 * ((columns - 210) ** 2 + (rows - 190) ** 2) / 10**2)
    for _ in range(5):
        image = beam + rng.normal(0, 1, beam.shape)
        assert second_moment_widths(image) is None
        assert encircled_power_d80(image) is None


def test_d80_encloses_80_percent_of_the_signal():
    from src.analysis.second_moments import encircled_power_d80_circle

    rows, columns = np.ogrid[:120, :160]
    image = 100 * np.exp(-((columns - 90) ** 2 + (rows - 50) ** 2) / 300)
    image[0, 0] = np.nan  # ignored
    x, y, diameter = encircled_power_d80_circle(image) or (0, 0, 0)
    assert (x, y) == (pytest.approx(90, abs=0.01), pytest.approx(50, abs=0.01))
    distance = np.hypot(columns - x, rows - y)
    limit = 0.8 * np.nansum(image)
    assert np.nansum(image[distance <= diameter / 2 + 0.05]) >= limit
    assert np.nansum(image[distance < diameter / 2 - 0.05]) < limit
    assert encircled_power_d80_circle(np.ones((20, 20))) is None  # no signal


def test_size_overlays_draw_d4s_ellipse_centroid_and_d80_circle():
    from src import config
    from src.analysis.processing import draw_size_overlays

    sizes = {
        "d4s_cx": 50.0, "d4s_cy": 40.0, "d4s_minor_px": 20.0,
        "d4s_major_px": 60.0, "d4s_angle_deg": 0.0,
        "d80_cx": 50.0, "d80_cy": 40.0, "d80_px": 40.0,
    }  # fmt: skip
    image = np.zeros((80, 100, 3), np.uint8)
    draw_size_overlays(image, sizes, d4s=True, d80=False)
    d4s = tuple(config.D4S_OVERLAY_COLOR)
    assert tuple(image[40, 80]) == d4s  # end of the horizontal major axis
    assert tuple(image[30, 50]) == d4s  # end of the minor axis
    assert tuple(image[40, 50]) == d4s  # centroid cross
    assert not image[40, 70].any()  # inside, off the cross
    draw_size_overlays(image, sizes, d4s=False, d80=True)
    assert tuple(image[20, 50]) == tuple(config.D80_OVERLAY_COLOR)
    blank = np.zeros_like(image)
    draw_size_overlays(blank, {}, d4s=True, d80=True)  # nothing measured yet
    assert not blank.any()
    draw_size_overlays(blank, sizes, d4s=True, d80=False, origin=(30, 20), scale=(2, 2))
    assert tuple(blank[40, 40]) == d4s  # centroid at (50 - 30, 40 - 20) x 2


def test_default_colormap_colors():
    raw = np.array([[0, 64, 128, 192, 255]], dtype=np.uint8)

    rgb = apply_colormap(raw, (0, 255))

    np.testing.assert_array_equal(
        rgb, [[[1, 1, 3], [0, 217, 252], [48, 194, 35], [255, 145, 3], [255, 243, 247]]]
    )


def test_default_colormap_full_range_matches_native_pixel_lookup():
    from src.analysis.processing import colormap_lut

    palette = colormap_lut("Default")[:, 0]
    mono8 = np.arange(256, dtype=np.uint8).reshape(1, -1)
    mono16 = np.arange(65536, dtype=np.uint16).reshape(256, 256)

    np.testing.assert_array_equal(apply_colormap(mono8, (0, 255)), palette[mono8])
    np.testing.assert_array_equal(
        apply_colormap(mono16, (0, 65535), "Default"), palette[mono16 >> 8]
    )


def test_colormap_luts():
    from src.analysis.processing import COLORMAPS, colormap_lut

    for name in COLORMAPS:
        lut = colormap_lut(name)
        assert lut.shape == (256, 1, 3) and lut.dtype == np.uint8
    assert (colormap_lut("Gray")[:, 0, 0] == np.arange(256)).all()
    assert next(iter(COLORMAPS)) == "Default"

    for name, levels in (("Gray 8", 8), ("Gray 64", 64)):
        gray = colormap_lut(name)[:, 0]
        assert np.unique(gray[:, 0]).size == levels
        assert np.all(gray == gray[:, :1])
        np.testing.assert_array_equal(gray[[0, -1], 0], [0, 255])

    green = colormap_lut("Green Scale")[:, 0]
    assert np.unique(green[:, 1]).size == 128
    assert not green[:, (0, 2)].any()
    np.testing.assert_array_equal(colormap_lut("White Hot"), colormap_lut("Gray"))
    np.testing.assert_array_equal(colormap_lut("Black Hot"), colormap_lut("Gray")[::-1])


def test_fit_summary_without_pixel_size():
    summary = FitSummary.from_fit((1, 12.5, 7.0, 10.0, 20.0, 0.0, 0, 0.03), None)
    assert summary.d_short_um is None
    assert summary.ellipticity == 0.5
    assert "Short|Long|Avg [px]: 10 | 20 | 15" in summary.plain_text()


def test_gaussian_intensity_supports_fixed_and_one_sided_bounds():
    y, x = np.indices((49, 51))
    image = 35 * np.exp(-8 * (((x - 25) / 17) ** 2 + ((y - 24) / 21) ** 2)) - 4
    fixed = fit_2d_gaussian(image, amplitude_bounds=(35, 35), offset_bounds=(-4, -4))
    assert fixed is not None
    assert fixed[0] == 35 and fixed[6] == -4
    assert fixed[-1] < 1e-6
    bounded = fit_2d_gaussian(
        image, amplitude_bounds=(None, 30), offset_bounds=(None, -4)
    )
    assert bounded is not None
    assert bounded[0] == pytest.approx(30, abs=1e-4)
    assert bounded[6] <= -4


def test_gaussian_peak_constraint_combines_with_amplitude_and_offset_bounds():
    y, x = np.indices((49, 51))
    image = 35 * np.exp(-8 * (((x - 25) / 17) ** 2 + ((y - 24) / 21) ** 2)) - 4
    fixed_peak = fit_2d_gaussian(image, peak_bounds=(31, 31))
    assert fixed_peak is not None
    assert fixed_peak[0] + fixed_peak[6] == pytest.approx(31)
    assert fixed_peak[-1] < 1e-6
    limited_peak = fit_2d_gaussian(
        image, amplitude_bounds=(20, 40), offset_bounds=(-5, -3), peak_bounds=(15, 25)
    )
    assert limited_peak is not None
    assert 20 <= limited_peak[0] <= 40
    assert -5 <= limited_peak[6] <= -3
    assert limited_peak[0] + limited_peak[6] == pytest.approx(25, abs=1e-4)
    assert (
        fit_2d_gaussian(
            image,
            amplitude_bounds=(35, 35),
            offset_bounds=(-4, -4),
            peak_bounds=(None, 30),
        )
        is None
    )


def test_fit_caustic_recovers_m2_waist_and_rayleigh_length():
    from src.analysis.m2 import fit_caustic

    d0, z0, m2, wavelength_um = 100.0, 3.0, 1.3, 1.03
    z_r = np.pi * d0**2 / (4 * m2 * wavelength_um) / 1000  # mm
    z = np.linspace(-20, 25, 12)
    d = d0 * np.sqrt(1 + ((z - z0) / z_r) ** 2)
    fit = fit_caustic(z, d, wavelength_um * 1000)
    assert fit is not None
    assert fit.m2 == pytest.approx(m2, rel=1e-6)
    assert fit.waist_diameter_um == pytest.approx(d0, rel=1e-6)
    assert fit.waist_position_mm == pytest.approx(z0, rel=1e-6)
    assert fit.rayleigh_length_mm == pytest.approx(z_r, rel=1e-6)
    assert fit.diameter_um([z0])[0] == pytest.approx(d0, rel=1e-6)


@pytest.mark.parametrize("offset", [1000.0, 5000.0, -5000.0])
@pytest.mark.parametrize("half_range", [1.0, 30.0])
def test_fit_caustic_does_not_depend_on_where_z_is_zero(
    offset: float, half_range: float
):
    from src.analysis.m2 import fit_caustic

    z = np.linspace(-half_range, half_range, 13)
    z_r = half_range / 3
    noise = 1 + 0.01 * np.random.default_rng(5).standard_normal(z.size)
    d = 100 * np.sqrt(1 + ((z - 0.1 * half_range) / z_r) ** 2) * noise
    near, far = fit_caustic(z, d, 1030), fit_caustic(z + offset, d, 1030)
    assert near is not None and far is not None
    assert far.waist_position_mm - offset == pytest.approx(
        near.waist_position_mm, abs=1e-8
    )
    for name in (
        "m2",
        "waist_diameter_um",
        "rayleigh_length_mm",
        "divergence_mrad",
        "m2_sigma",
        "waist_diameter_sigma_um",
        "waist_position_sigma_mm",
    ):
        assert getattr(far, name) == pytest.approx(getattr(near, name), rel=1e-7)
    np.testing.assert_allclose(far.diameter_um(z + offset), near.diameter_um(z))
    a, b, c = near.coefficients
    np.testing.assert_allclose(np.sqrt(a + b * z + c * z * z), near.diameter_um(z))


def test_fit_caustic_rejects_too_few_points_and_curves_without_waist(tmp_path: Path):
    from src.analysis.m2 import M2Point, fit_caustic, load_csv, save_csv

    assert fit_caustic([0, 1], [100, 110], 1030) is None
    assert fit_caustic([0, 0, 0, 1], [100, 101, 99, 110], 1030) is None
    for z in (np.arange(4), np.linspace(-3, 7, 12), np.arange(5) + 5000):
        assert fit_caustic(z, np.full(len(z), 137.3), 1030) is None
    points = [
        M2Point(1.0, 50.0, 60.0, 2.0, "z_+1.000mm.tif", 90, True, "a; b"),
        M2Point(2.0, 55.0, 65.0, None),
        M2Point(
            3.0, 50.0, 60.0, 2.5, d_major_px=61.0, d_minor_px=49.0, angle_deg=-30.5,
            exposure=1.5, exposure_unit="ms", gain=3.0, gain_unit="dB",
            roi="10 20 300 200", background_subtracted=False,
        ),
    ]  # fmt: skip
    path = save_csv(tmp_path / "m2.csv", points, {"Horizontal": None}, 1030)
    assert "1.0,100.0,120.0" in path.read_text(encoding="utf-8")
    assert (tmp_path / "m2_fit.csv").read_text(encoding="utf-8").startswith("axis,")
    assert load_csv(path) == (points, 1030.0)


@pytest.mark.parametrize("german", [False, True])
def test_m2_files_saved_again_by_excel_open(tmp_path: Path, german: bool):
    import csv

    from src.analysis.m2 import M2Point, load_csv, save_csv, saved_beam_axes

    points = [M2Point(1.5, 50.25, 60.0, 2.0, "z.tif", 90, True, "a; b")]
    path = save_csv(
        tmp_path / "m2.csv", points, {"Horizontal": None}, 1030.5, beam_axes=True
    )
    for file in (path, tmp_path / "m2_fit.csv"):
        with file.open(newline="", encoding="utf-8") as stream:
            rows = list(csv.reader(stream))
        if german:
            rows = [
                [
                    "WAHR"
                    if c == "True"
                    else c
                    if "z.tif" in c
                    else c.replace(".", ",")
                    for c in row
                ]
                for row in rows
            ]
        else:
            rows = [[c.upper() if c == "True" else c for c in row] for row in rows]
        with file.open("w", newline="", encoding="utf-8-sig") as stream:
            csv.writer(stream, delimiter=";" if german else ",").writerows(rows)
    assert load_csv(path) == (points, 1030.5)
    assert saved_beam_axes(path) is True


def test_m2_results_flag_impossible_values_and_iso_coverage():
    from src.analysis.m2 import aperture_notes, fit_caustic, results_text
    from src.analysis.second_moments import SecondMoments

    z = np.linspace(-1, 1, 10)  # all near a waist with zR = 5.9 mm
    d = 100 * np.sqrt(1 + (z / 5.866) ** 2)
    fit = fit_caustic(z, d, 2000)  # wrong wavelength -> M² < 1
    assert fit is not None and fit.m2 < 1
    assert fit.coverage(z) == (10, 0)
    text = results_text({"Horizontal": fit}, z, len(z))
    assert "M² < 1" in text and "need 5 more beyond 2 zR" in text
    assert "within zR" not in text  # all 10 points are near the waist
    moments = SecondMoments(50, 50, 40, 20, 0, 40, 20)
    assert aperture_notes(moments, (101, 101)) == [
        "ROI/image narrower than 3 beam diameters (horizontal)"
    ]
    centered = SecondMoments(100, 50, 40, 20, 0, 40, 20)
    assert aperture_notes(centered, (100, 200)) == []


def test_fit_caustic_error_bars_cover_the_true_values():
    from src.analysis.m2 import fit_caustic

    d0, z0, m2, wavelength_um = 100.0, 3.0, 1.3, 1.03
    z_r = np.pi * d0**2 / (4 * m2 * wavelength_um) / 1000
    z = np.linspace(-30, 35, 15)
    exact = d0 * np.sqrt(1 + ((z - z0) / z_r) ** 2)
    rng = np.random.default_rng(3)
    fits = [
        fit_caustic(z, exact * (1 + 0.01 * rng.standard_normal(z.size)), 1030)
        for _ in range(200)
    ]
    m2s = np.array([present(f).m2 for f in fits])
    sigmas = np.array([present(f).m2_sigma for f in fits])
    # the reported σ matches the scatter of repeated measurements
    assert np.median(sigmas) == pytest.approx(m2s.std(), rel=0.3)
    assert np.mean(np.abs(m2s - m2) < 2 * sigmas) > 0.85
    assert (
        present(fits[0]).waist_diameter_sigma_um > 0
        and present(fits[0]).waist_position_sigma_mm > 0
    )
    three = fit_caustic(z[[0, 7, 14]], exact[[0, 7, 14]], 1030)
    assert three is not None and np.isnan(three.m2_sigma)


def test_m2_outliers_astigmatism_and_coverage_advice():
    from src.analysis.m2 import fit_caustic, outlier_notes, results_text

    z = np.linspace(-40, 40, 11)
    x = 100 * np.sqrt(1 + (z / 6.0) ** 2)
    y = 120 * np.sqrt(1 + ((z - 2.0) / 9.0) ** 2)
    x_bad = x.copy()
    x_bad[3] *= 1.15
    diameters = {"Horizontal": x_bad, "Vertical": y}
    fits = {axis: fit_caustic(z, d, 1030) for axis, d in diameters.items()}
    (note,) = outlier_notes(fits, z, diameters, 1030)
    assert note.startswith(f"Horizontal: point at {z[3]:g} mm")
    clean = {"Horizontal": x, "Vertical": y}
    fits = {axis: fit_caustic(z, d, 1030) for axis, d in clean.items()}
    assert outlier_notes(fits, z, clean, 1030) == []
    text = results_text(fits, z, len(z))
    assert "Astigmatism: Δz0 = -2" in text
    advice = present(fits["Horizontal"]).coverage_advice(z)
    assert advice is not None and advice.startswith("need 4 more within zR")


def test_beam_axes_follow_a_tilted_ellipse():
    from src.analysis.m2 import (
        M2Point,
        axis_twist_deg,
        beam_axis_angle,
        diameters_along,
    )

    def point(major: float, minor: float, angle: float) -> M2Point:
        return M2Point(0.0, 0.0, 0.0, 1.0, d_major_px=major, d_minor_px=minor,
                       angle_deg=angle)  # fmt: skip

    # the major axis swaps sides through an astigmatic waist: angle +30 and -60
    points = [point(80, 40, 30.0), point(60, 50, -60.0), point(100, 50, 29.0)]
    angle = beam_axis_angle(points)
    assert angle == pytest.approx(30, abs=1.5)
    assert diameters_along(points[0], 30.0) == pytest.approx((80, 40))
    assert diameters_along(points[1], 30.0) == pytest.approx((50, 60))  # swapped
    assert diameters_along(points[0], 120.0) == pytest.approx((40, 80))
    assert angle is not None
    assert axis_twist_deg(points, angle) < 2
    assert axis_twist_deg([*points, point(80, 40, 60.0)], angle) > 25
    assert beam_axis_angle([point(50, 50, 10.0)]) is None  # round
    assert np.isnan(diameters_along(M2Point(0.0, 1.0, 1.0, 1.0), 0.0)[0])


@pytest.mark.parametrize("value", [np.nan, np.inf, -1e40, 1e40])
def test_invalid_fit_ellipse_is_skipped(value: float):
    from src.analysis.processing import draw_fit_ellipse

    colors = ((0, 0, 0), (255, 255, 255))
    for index in range(5):
        geometry = [12.0, 10.0, 5.0, 4.0, 0.0]
        geometry[index] = value
        image = np.full((20, 24, 3), 7, dtype=np.uint8)
        x, y, ax, ay, angle = geometry
        draw_fit_ellipse(image, x, y, ax, ay, angle, colors)
        assert (image == 7).all()  # nothing drawn


def test_fit_ellipse_is_a_dashed_rim_around_the_fit():
    from src.analysis.processing import draw_fit_ellipse

    image = np.full((60, 80, 3), 100, dtype=np.uint8)
    draw_fit_ellipse(image, 40.0, 30.0, 20.0, 10.0, 30.0, ((0, 0, 0), (255, 255, 255)))
    changed = (image != 100).any(axis=2)
    ys, xs = np.nonzero(changed)
    # on the outline only: the center and the far corners stay untouched
    assert not changed[30, 40] and not changed[0, 0]
    assert (np.hypot(xs - 40, ys - 30) <= 22).all()  # semi-major axis plus antialiasing
    assert (image < 35).all(axis=2).any() and (image > 200).all(axis=2).any()


def test_beam_contour_stays_thin_on_a_small_camera_frame():
    from src import config
    from src.analysis.processing import draw_beam_contours, overlay_thickness

    image = np.full((512, 640, 3), 100, dtype=np.uint8)
    contour = np.array([[[100, 100]], [[300, 100]], [[300, 300]], [[100, 300]]])
    draw_beam_contours(
        image,
        [[contour]],
        [(255, 160, 0)],
        thickness=overlay_thickness(image.shape, config.DOUBLE_OUTLINES_FROM_PX),
    )
    changed_rows = np.flatnonzero(np.any(image[:, 200] != 100, axis=1))
    np.testing.assert_array_equal(changed_rows, [99, 100, 101, 299, 300, 301])


def test_repeated_positions_do_not_inflate_caustic_coverage():
    from src.analysis.m2 import fit_caustic, results_text

    z = np.repeat([-50.0, 0.0, 50.0], [4, 5, 4])
    d = 100 * np.sqrt(1 + (z / 5) ** 2)
    fit = fit_caustic(z, d, 1030)
    assert fit is not None
    assert fit.coverage(np.append(z, [np.inf, np.nan, 1e-10])) == (1, 2)
    text = results_text({"X": fit}, z, len(z))
    assert "13 measurements at 3 positions" in text
    assert "4 more within" in text and "3 more beyond" in text
    assert "at least 10" in text
    d[z == 50] = np.nan
    assert "2 positions" in results_text({"X": fit}, z, len(z), {"X": d})


def test_stability_angles_wrap_and_radial_uses_pairs():
    from src.analysis import stability

    stats = stability.RunningStatistics()
    for t, angle in enumerate((179.0, 1.0)):
        stats.add(
            {
                "t": np.array([t]),
                "fit_angle_deg": np.array([angle]),
                "d4s_angle_deg": np.array([angle]),
            }
        )
    for row in stats.rows({}):
        assert row["mean"] == pytest.approx(0)
        assert row["peak_to_peak"] == pytest.approx(2)
        assert row["std"] == pytest.approx(np.sqrt(2))
        assert row["drift_per_min"] == pytest.approx(120)
    rows = stability.statistics(
        {
            "t": np.arange(3),
            "fit_x": np.arange(3),
            "fit_y": np.array([0, np.nan, 2]),
            "fit_angle_deg": np.array([0, 90, np.nan]),
        },
        {},
    )
    assert rows[-1]["samples"] == 2
    assert np.isnan(rows[-2]["mean"])


def test_replace_statistics_and_retry_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from unittest.mock import Mock

    from src.analysis import stability

    path = tmp_path / "run.csv"
    old = {"t": np.arange(2), "max": np.array([1, 3])}
    stability.save_csv(path, old, {}, stability.statistics(old, {}))
    new = {"t": np.array([0]), "max": np.array([77])}
    stability.save_csv(path, new, {}, [])
    assert len((tmp_path / "run_stats.csv").read_text().splitlines()) == 1
    backup = tmp_path / "backup.csv"
    stability.append_csv(backup, old, {}, 0)
    monkeypatch.setattr(
        "src.analysis.stability.os.fsync", Mock(side_effect=[OSError("disk"), None])
    )
    with pytest.raises(OSError):
        stability.append_csv(backup, new, {}, 0)
    stability.append_csv(backup, new, {}, 0)
    assert len(backup.read_text().splitlines()) == 4


def test_partial_backup_batch_is_rolled_back_before_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from src.analysis import stability

    path = tmp_path / "partial.csv"
    series = {"t": np.arange(2), "max": np.array([3, 5])}
    stability.append_csv(path, series, {}, 0)
    before = path.read_bytes()
    with monkeypatch.context() as patch:

        def interrupted(_start: float):
            yield "one row"
            raise OSError("interrupted")

        def partial(*_args: object):
            return ["time"], [interrupted(0)]

        patch.setattr(stability, "_table", partial)
        with pytest.raises(OSError):
            stability.append_csv(path, series, {}, 0)
    assert path.read_bytes() == before
    stability.append_csv(path, series, {}, 0)
    assert len(path.read_bytes().splitlines()) == 5


def test_fit_derivatives_match_numeric_ones():
    """A wrong derivative only slows the fit down or stops it early: check it directly."""
    from src.analysis.fitting import _derivatives, _model

    rows, cols = np.mgrid[0:24, 0:30].astype(np.float64)
    point = np.array([40.0, 14.2, 11.7, 13.0, 8.0, 0.4, 3.0])
    for index, derivative in enumerate(_derivatives(cols, rows, *point[:6])):
        step = np.zeros(7)
        step[index] = 1e-5
        above, below = (_model(cols, rows, *(point + sign * step)) for sign in (1, -1))
        assert derivative == pytest.approx((above - below) / 2e-5, abs=1e-5)


@pytest.mark.parametrize(
    ("low", "high", "expected"),
    [
        (0, 640, [0, 150, 300, 450, 600]),
        (0, 512, [0, 150, 300, 450]),
        (-0.3, 0.31, [-0.3, -0.15, 0, 0.15, 0.3]),
        (99.2, 103.9, [100, 101, 102, 103]),
        (7, 7, [7]),
    ],
)
def test_round_ticks(low: float, high: float, expected: list[float]):
    assert processing.round_ticks(low, high) == pytest.approx(expected)


@pytest.mark.parametrize("factor", [1, 3])
def test_marker_inverts_the_image_so_it_is_visible_on_any_color(factor: int):
    size = 21 * factor
    for circle, on, off in (
        (False, (10, 10), (10, 15)),  # the X: its center, not beside it
        (True, (10, 15), (10, 10)),  # the circle: its edge, not its center
    ):
        image = np.full((size, size, 3), 40, dtype=np.uint8)
        processing.invert_marker_inplace(
            image, 10, 10, 5, supersample_factor=factor, circle=circle
        )
        center = factor // 2
        row, column = (value * factor + center for value in on)
        assert image[row, column].tolist() == [215] * 3
        row, column = (value * factor + center for value in off)
        assert image[row, column].tolist() == [40] * 3
