from collections.abc import Sequence
from pathlib import Path

import cv2
import numpy as np
import pytest
from cameras.simulated import FrameRenderer, scenario_beams
from src.analysis.fitting import ellipticity, fit_2d_gaussian
from src.analysis.processing import (
    ColormapMode,
    FitSummary,
    PowerScale,
    RollingAverage,
    apply_colormap,
    colormap_limits,
    downscaled_to_full_px,
    draw_fit_guides,
    full_to_downscaled_px,
    orient,
)
from src.core.utils import LockedValue, com_port_sort_key, suppress_print


def fit_frame(frame: np.ndarray, *, initial_guess: Sequence[float] | None = None):
    result = fit_2d_gaussian(frame, maxfev=200, initial_guess=initial_guess)
    assert result is not None
    _amp, x, y, d_x, d_y, _angle, _offset, rel_error = result
    return x, y, sorted([d_x, d_y]), rel_error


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
    rgb = apply_colormap(image, limits)
    gray = ((image - image.min()) / (image.max() - image.min()) * 255).astype(np.uint8)
    expected = cv2.cvtColor(
        cv2.applyColorMap(gray, cv2.COLORMAP_JET), cv2.COLOR_BGR2RGB
    )
    assert np.abs(rgb.astype(int) - expected.astype(int)).max() <= 4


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


def test_utils():
    box = LockedValue(1)
    assert box.swap(2) == 1 and box.get() == 2
    assert sorted(["COM10", "COM2", "/dev/ttyUSB0"], key=com_port_sort_key) == [
        "/dev/ttyUSB0",
        "COM2",
        "COM10",
    ]


def test_suppress_print_only_affects_this_thread(capsys: pytest.CaptureFixture[str]):
    import threading

    with suppress_print():
        print("hidden")
        thread = threading.Thread(target=lambda: print("visible"))
        thread.start()
        thread.join()
    print("after")
    out = capsys.readouterr().out
    assert "hidden" not in out and "visible" in out and "after" in out


def test_gaussian_image_peaks_at_center():
    from src.analysis.processing import gaussian_image

    image = gaussian_image((10.0, 5.0, 3.0, 4.0, 4.0, 0.0, 1.0, 0.0), 0, 0, 11, 7)
    assert image.shape == (7, 11)
    assert np.unravel_index(np.argmax(image), image.shape) == (3, 5)
    assert image.max() == pytest.approx(11.0)


def test_stability_statistics():
    from src.analysis.stability import statistics, statistics_text

    t = np.arange(100) * 0.1
    series = {
        "t": t,
        "max": 50 + 0.5 * np.sin(t),
        "fit_x_um": 100 + np.cos(t),
        "fit_y_um": 200 + np.sin(t),
    }
    rows = {r["quantity"]: r for r in statistics(series)}
    assert rows["Max power"]["mean"] == pytest.approx(50, abs=0.2)
    assert "Pointing (radial RMS)" in rows
    assert "Max power" in statistics_text(list(rows.values()))


def test_outlier_pixels_found():
    from src.gui.main_window import displayed_to_raw_pixel, find_outlier_pixels

    image = np.random.default_rng(0).normal(1000, 5, (50, 60)).astype(np.uint16)
    image[10, 20] = 5000
    assert find_outlier_pixels(image, 8) == [(10, 20)]
    assert displayed_to_raw_pixel((0, 0), (60, 50), 90, False) == (0, 59)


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


def test_colormap_luts():
    from src.analysis.processing import COLORMAPS, colormap_lut

    for name in COLORMAPS:
        lut = colormap_lut(name)
        assert lut.shape == (256, 1, 3) and lut.dtype == np.uint8
    assert (colormap_lut("Gray")[:, 0, 0] == np.arange(256)).all()
    default = colormap_lut("Default")[:, 0, :]
    assert next(iter(COLORMAPS)) == "Default"
    np.testing.assert_array_equal(default[0], [0, 0, 0])
    np.testing.assert_array_equal(default[-1], [255, 255, 255])
    assert np.all(default[:9] == default[:9, :1])
    assert default[23, 2] > default[23, 0]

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


def test_data_logger(tmp_path: Path):
    from src.core.data_log import DataLogger

    logger = DataLogger()
    logger.start(tmp_path / "log.csv", ["max", "fps"], interval_s=0.01)
    import time

    for value in range(3):
        logger.add({"max": value, "fps": 30})
        time.sleep(0.02)
    logger.stop()
    lines = (tmp_path / "log.csv").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "time,elapsed [s],ROI max power [%],camera fps"
    assert len(lines) == 4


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


def test_fit_caustic_rejects_too_few_points_and_curves_without_waist(tmp_path):
    from src.analysis.m2 import M2Point, fit_caustic, load_csv, save_csv

    assert fit_caustic([0, 1], [100, 110], 1030) is None
    assert fit_caustic([0, 0, 0, 1], [100, 101, 99, 110], 1030) is None
    assert fit_caustic([0, 1, 2, 3], [100, 100, 100, 100], 1030) is None
    points = [
        M2Point(1.0, 50.0, 60.0, 2.0, "z_+1.000mm.tif", 90, True, "a; b"),
        M2Point(2.0, 55.0, 65.0, None),
    ]
    path = save_csv(tmp_path / "m2.csv", points, {"Horizontal": None}, 1030)
    assert "1.0,100.0,120.0" in path.read_text(encoding="utf-8")
    assert (tmp_path / "m2_fit.csv").read_text(encoding="utf-8").startswith("axis,")
    assert load_csv(path) == (points, 1030.0)


def test_m2_results_flag_impossible_values_and_iso_coverage():
    from src.analysis.m2 import aperture_notes, fit_caustic, results_text
    from src.analysis.second_moments import SecondMoments

    z = np.linspace(-1, 1, 10)  # all near a waist with zR = 5.9 mm
    d = 100 * np.sqrt(1 + (z / 5.866) ** 2)
    fit = fit_caustic(z, d, 2000)  # wrong wavelength -> M² < 1
    assert fit is not None and fit.m2 < 1
    assert fit.coverage(z) == (10, 0)
    text = results_text({"Horizontal": fit}, z, len(z))
    assert "M² < 1" in text and "half beyond 2 zR" in text
    moments = SecondMoments(50, 50, 40, 20, 0, 40, 20)
    assert aperture_notes(moments, (101, 101)) == [
        "ROI/image narrower than 3 beam diameters (horizontal)"
    ]
    centered = SecondMoments(100, 50, 40, 20, 0, 40, 20)
    assert aperture_notes(centered, (100, 200)) == []
