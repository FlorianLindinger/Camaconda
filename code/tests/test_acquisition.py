import os
import signal
import subprocess
import sys
import time
import types
from collections.abc import Iterable
from functools import partial
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from cameras import Camera
from PySide6.QtWidgets import QApplication
from src import config
from src.analysis.processing import (
    ColormapMode,
    PowerScale,
    apply_colormap,
    overlay_thickness,
)
from src.core import (
    acquisition,
    camera_handler,
    fit_loop,
    frame_timing,
    metrics_loop,
    power_watch,
    saved_image,
)
from src.core.acquisition import AcquisitionLoop
from src.core.camera_handler import CameraHandler
from src.core.capture_requests import FrameCaptureResult
from src.core.fit_loop import FitLoop
from src.core.live_status import level_histogram
from src.core.metrics_loop import MetricsLoop
from src.core.saving import read_background
from src.core.stability_run import StabilityRun
from src.core.state import AppSignals, FitJob, FitResult, Settings, SharedData, Status

from tests.helpers import present, records, returns


class FakeCamera(Camera):
    zero_level = 10.0
    full_scale = 20.0
    wait_after_open_s = 0.0
    read_ahead = False  # tests count reads step by step

    def __init__(
        self, frames: Iterable[np.ndarray] = (), connected: bool = True
    ) -> None:
        self.frames = list(frames)
        self.connected = connected
        self.closed = False

    def open(self):
        pass

    def read(self):
        return self.frames.pop(0) if self.frames else None

    def is_connected(self):
        return self.connected

    def close(self):
        self.closed = True


def patch_camera(monkeypatch: pytest.MonkeyPatch, camera: Camera) -> None:
    def create_camera(_key: str) -> Camera:
        return camera

    monkeypatch.setattr(camera_handler, "create_camera", create_camera)


def test_handler_reports_failed_connection_once(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    qapp: QApplication,
):
    camera = FakeCamera(connected=False)
    patch_camera(monkeypatch, camera)
    handler = CameraHandler(AppSignals())
    assert not handler.connect("COM9")
    assert not handler.connect("COM9")
    assert camera.closed
    assert capsys.readouterr().out.count("Can't connect") == 1


@pytest.mark.parametrize("full_scale", [10, 9, float("nan"), float("inf")])
def test_handler_rejects_invalid_camera_power_scale(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    qapp: QApplication,
    full_scale: float,
):
    camera = FakeCamera()
    camera.full_scale = full_scale
    patch_camera(monkeypatch, camera)
    handler = CameraHandler(AppSignals())
    assert not handler.connect("COM9")
    assert camera.closed
    assert "Invalid camera power scale" in capsys.readouterr().out


def test_handler_reconnects_when_frames_stop(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    camera = FakeCamera()  # "connected" but never sends a frame
    monkeypatch.setattr(camera, "warn_after_no_frames_s", 0.0)
    monkeypatch.setattr(camera, "reconnect_after_no_frames_s", 0.0)
    patch_camera(monkeypatch, camera)
    signals = AppSignals()
    lost: list[str] = []
    signals.connection_lost.connect(lost.append)
    handler = CameraHandler(signals)
    assert handler.connect("COM9")
    handler.disconnect()
    assert lost == []
    assert handler.connect("COM9")
    assert handler.read() is None  # starts the timer
    handler._read_failure_start = present(handler._read_failure_start) - 1.0
    assert handler.read() is None
    assert not handler.connected
    assert lost == ["COM9"]


def test_handler_reads_the_next_frame_ahead_on_a_helper_thread(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    import threading

    class AheadCamera(FakeCamera):
        read_ahead = True

        def __init__(self, frames: Iterable[np.ndarray]) -> None:
            super().__init__(frames)
            self.threads: list[str] = []

        def read(self):
            self.threads.append(threading.current_thread().name)
            return super().read()

    frames = [np.full((2, 2), value, np.uint16) for value in range(5)]
    camera = AheadCamera(frames)
    patch_camera(monkeypatch, camera)
    handler = CameraHandler(AppSignals())
    assert handler.connect("COM9")
    assert present(handler.read())[0, 0] == 0  # read here, then 1 starts ahead
    assert present(handler.read())[0, 0] == 1  # the frame read ahead
    handler.stop_read_ahead()  # e.g. before an exposure write: frame 2 is dropped
    assert present(handler.read())[0, 0] == 3
    handler.disconnect()  # waits for the read ahead and ends the helper thread
    assert handler._reader is None and handler._read_ahead is None
    here = threading.current_thread().name
    helper = [name.startswith("camera-read") for name in camera.threads]
    assert helper == [False, True, True, False, True]  # read here after a stop
    assert camera.threads[0] == here


def test_handler_reconnects_soon_when_reads_keep_failing(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    class FailingCamera(FakeCamera):
        def read(self):
            raise RuntimeError("Invalid generation")

    camera = FailingCamera()
    patch_camera(monkeypatch, camera)
    handler = CameraHandler(AppSignals())
    assert handler.connect("COM9")
    assert handler.read() is None
    assert handler.connected  # one error is no reason to reconnect
    start = present(handler._read_error_start)
    handler._read_failure_start = handler._read_error_start = start - (
        config.CAMERA_RECONNECT_AFTER_READ_ERRORS_S + 0.1
    )
    assert handler.read() is None
    assert not handler.connected  # well before reconnect_after_no_frames_s


def test_loop_retries_slow_down_and_minimized_loop_notices_lost_camera(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    camera = FakeCamera(connected=False)
    tries: list[float] = []

    def create_camera(_key: str) -> Camera:
        tries.append(time.monotonic())
        return camera

    monkeypatch.setattr(camera_handler, "create_camera", create_camera)
    loop = AcquisitionLoop(Settings(source="COM9"), SharedData(), AppSignals())
    for _ in range(3):
        loop.step()
        loop._next_connect_try = 0.0  # don't wait in the test
    loop.step()
    assert len(tries) == 4
    assert loop._next_connect_try - tries[-1] == pytest.approx(0.8, abs=0.05)
    loop.step()
    assert len(tries) == 4  # waits for the next try
    loop._connect_failures = 5000  # hours without a camera
    loop._next_connect_try = 0.0
    loop.step()
    assert loop._next_connect_try - tries[-1] == pytest.approx(2.0, abs=0.05)

    loop._next_connect_try = 0.0
    camera.connected = True
    loop.step()
    assert loop.camera.connected and loop._connect_failures == 0
    loop.settings.window_minimized = True
    camera.connected = False
    loop.step()
    assert not loop.camera.connected  # checked while minimized
    loop.shutdown()


def test_fit_average_covers_only_the_fitted_region(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    frames = [np.full((40, 50), value, np.uint16) for value in (10, 20, 20)]
    loop, settings, shared = make_loop(monkeypatch, frames)
    settings.fit_enabled = True
    settings.fit_rate_hz = 0  # submit every frame
    settings.analysis_average_frames = 2
    settings.roi_rect = (10, 5, 20, 10)
    loop.step()  # connects, first frame
    shared.fit_job.set(None)  # taken by the fit worker
    loop.step()
    job = present(shared.fit_job.get())
    assert (job.x0, job.y0, job.image.shape) == (6, 3, (14, 28))  # ROI + 20 %
    assert job.image.mean() == pytest.approx(15)  # averaged over both frames
    assert present(shared.analysis_frame.get()).shape == (40, 50)  # whole, unaveraged
    loop.shutdown()


def test_loop_colors_the_image_only_while_it_is_shown(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    frames = [np.full((8, 10), 15, np.uint16) for _ in range(3)]
    loop, settings, shared = make_loop(monkeypatch, frames)
    settings.image_shown = False
    loop.step()  # connects: shows the no-camera image until frames are colored
    waiting = shared.display_rgb.get()
    loop.step()
    assert shared.display_rgb.get() is waiting
    assert shared.display_frame.get() is not None  # measurements go on
    settings.image_shown = True
    loop.step()
    assert present(shared.display_rgb.get()).shape == (16, 20, 3)  # doubled: small
    loop.shutdown()


def test_loop_colors_no_new_image_until_the_last_one_was_taken(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    frames = [np.full((8, 10), 15 + i, np.uint16) for i in range(5)]
    loop, _settings, shared = make_loop(monkeypatch, frames)
    colored: list[np.ndarray] = []
    original = acquisition.apply_colormap

    def counting(*args: Any, **kwargs: Any) -> np.ndarray:
        colored.append(original(*args, **kwargs))
        return colored[-1]

    monkeypatch.setattr(acquisition, "apply_colormap", counting)
    loop.step()  # connects
    loop.step()
    count = len(colored)
    assert count >= 1
    loop.step()  # the screen has not taken the last image: no coloring
    assert len(colored) == count
    taken = shared.display_rgb.get()
    loop.step()
    assert len(colored) == count + 1
    assert shared.display_rgb.get() is not taken
    loop.shutdown()


def make_loop(
    monkeypatch: pytest.MonkeyPatch, frames: Iterable[np.ndarray]
) -> tuple[AcquisitionLoop, Settings, SharedData]:
    patch_camera(monkeypatch, FakeCamera(frames))
    settings = Settings(source="COM9")
    shared = SharedData()
    loop = AcquisitionLoop(settings, shared, AppSignals())
    return loop, settings, shared


@pytest.mark.smoke
def test_loop_produces_display_and_analysis_frames(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    frames = [np.full((8, 10), 15 + i, np.uint16) for i in range(3)]
    loop, settings, shared = make_loop(monkeypatch, frames)
    settings.rotation_deg = 90
    loop.step()  # connects
    loop.step()
    assert present(shared.display_rgb.get()).shape == (20, 16, 3)  # rotated, doubled
    assert present(shared.analysis_frame.get()).shape == (10, 8)
    assert shared.power_scale.get().full_scale == 20.0
    loop.shutdown()


def test_small_images_get_half_pixel_lines(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    for size, visible, limit, scale in (
        (60, None, 100, 2),
        (120, None, 100, 1),
        (120, (50, 70), 100, 2),  # zoomed in
        (120, None, 150, 2),
        (60, None, 0, 1),
    ):
        rows, columns = np.ogrid[:size, :size]
        beam = 10 + 5 * np.exp(-((rows - 20) ** 2 + (columns - 30) ** 2) / 50)
        loop, settings, shared = make_loop(monkeypatch, [beam.astype(np.float32)] * 3)
        settings.crosshair_peak = True
        settings.half_pixel_lines_below_px = limit
        settings.visible_shape = visible
        loop.step()  # connects
        loop.step()
        rgb = present(shared.display_rgb.get())
        assert rgb.shape == (scale * size, scale * size, 3)
        color, _dash = config.CROSSHAIR_STYLES["peak"]
        colored = (rgb[:, :4] == color).all(axis=2).any(axis=1)
        assert colored.sum() == 1  # one drawn pixel
        assert np.flatnonzero(colored)[0] // scale == 20
        loop.shutdown()


def test_metrics_median_matches_numpy():
    rng = np.random.default_rng(0)
    for dtype, shape in (
        (np.uint8, (7, 9)),
        (np.uint16, (8, 10)),
        (np.float32, (4, 4)),
    ):
        image = rng.integers(0, 255, shape).astype(dtype)[:, 1:]
        assert metrics_loop._median(image) == np.median(image)


def test_line_width_follows_the_chosen_image_sizes():
    assert [overlay_thickness((s, 5000), 360) for s in (359, 360, 601)] == [1, 2, 3]
    assert overlay_thickness((5000, 5000), 0) == 1  # never wider


def test_overlay_lines_get_thinner_when_zoomed_in(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    rows, columns = np.ogrid[:2400, :2400]  # large enough for outlines over 1 px
    beam = 10 + 9 * np.exp(-((rows - 1200) ** 2 + (columns - 1200) ** 2) / 5000)
    loop, settings, shared = make_loop(monkeypatch, [beam.astype(np.float32)] * 3)
    loop.step()  # connects

    def line_pixels() -> int:
        loop.step()
        rgb = present(shared.display_rgb.get())
        colors = [color for _fraction, color in config.BEAM_CONTOURS]
        return sum(int((rgb == color).all(axis=2).sum()) for color in colors)

    whole = line_pixels()
    settings.visible_shape = (200, 160)
    assert 0 < line_pixels() < 0.7 * whole
    loop.shutdown()


@pytest.mark.parametrize(
    ("mode", "gained_colors"),
    [
        (ColormapMode.ABSOLUTE, [0, 102, 204, 255]),
        (ColormapMode.RELATIVE, [0, 170, 255, 255]),
    ],
)
def test_digital_gain_changes_colors_but_not_measurements(
    monkeypatch: pytest.MonkeyPatch,
    qapp: QApplication,
    mode: ColormapMode,
    gained_colors: list[int],
):
    from dataclasses import replace

    frame = np.array([[10, 12, 14, 16]], dtype=np.uint16)
    loop, settings, shared = make_loop(monkeypatch, [frame, frame])
    settings.colormap_mode = mode
    settings.colormap = "Gray"
    settings.half_pixel_lines_below_px = 0  # one color per camera pixel
    loop.step()
    original_colors = present(shared.display_rgb.get()).copy()
    original_status = loop._last_status
    assert original_status is not None

    settings.digital_gain = 2.0
    loop._last_status_time = float("-inf")
    loop.step()
    colors = present(shared.display_rgb.get())
    assert not np.array_equal(colors, original_colors)
    assert colors is not None
    np.testing.assert_array_equal(colors[0, :, 0], gained_colors)
    np.testing.assert_array_equal(shared.analysis_frame.get(), frame)
    status = loop._last_status
    assert status is not None
    changed_limits = status.colormap_limits_percent
    assert changed_limits != original_status.colormap_limits_percent
    assert status == replace(
        original_status,
        colormap_limits_percent=changed_limits,
        fps_limit=status.fps_limit,  # timing
    )
    loop.shutdown()


def test_loop_reports_power_peak(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    qapp: QApplication,
):
    monkeypatch.setattr(config, "BANNER_HOLD_S", 0.0)
    values = [15, 21, 25, 22, 15]  # 50 %, 110 %, 150 %, 120 %, 50 %
    loop, _settings, _shared = make_loop(
        monkeypatch, [np.full((4, 4), v, np.uint16) for v in values]
    )
    for _ in range(len(values) + 1):
        loop.step()
    out = capsys.readouterr().out
    assert "Power above 99 %" in out
    assert "highest: 150.0 %" in out
    loop.shutdown()


def test_fit_intensity_limits_in_percent_become_counts():
    counts = fit_loop._fit_intensity_bounds_counts
    scale = PowerScale(100.0, 1100.0)  # span 1000 counts
    settings = Settings(fit_intensity_bounds=((10.0, None), (None, 5.0), (50.0, 60.0)))
    assert settings.fit_intensity_unit == "%"
    settings.fit_intensity_unit = "counts"
    # a blank maximum amplitude is 100 % of the camera range
    assert counts(settings, scale, False, 0.0) == (
        (10.0, 1000.0),
        (None, 5.0),
        (50.0, 60.0),
    )
    settings.fit_intensity_unit = "%"
    amplitude, offset, peak = counts(settings, scale, False, 0.0)
    assert amplitude == (100.0, 1000.0)  # a height: only the span
    assert offset == (None, 150.0) and peak == (600.0, 700.0)  # levels: + zero level
    # with the background subtracted, the zero is already removed
    assert counts(settings, scale, True, 0.0)[2] == (500.0, 600.0)


def test_power_episodes_merge_short_dips_and_keep_their_limit(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    qapp: QApplication,
):
    loop, _settings, _shared = make_loop(monkeypatch, [])
    clock = [0.0]
    monkeypatch.setattr(
        power_watch, "time", types.SimpleNamespace(monotonic=lambda: clock[0])
    )

    def frame(percent: float, limit: float, at: float) -> None:
        clock[0] = at
        loop.power.track(percent, limit)

    frame(60, 56, 0.0)
    frame(55, 56, 0.1)  # brief dip
    frame(58, 56, 0.2)
    frame(50, 56, 1.0)
    frame(50, 56, 1.0 + config.BANNER_HOLD_S)
    out = capsys.readouterr().out
    assert out.count("Power above 56 %") == 1
    assert "above 56 % for 1.0 s, highest: 60.0 %" in out
    frame(70, 56, 10.0)
    frame(70, 88, 11.0)  # the limit moved above the signal: report with the old one
    out = capsys.readouterr().out
    assert "above 56 % for 1.0 s, highest: 70.0 %" in out and "88" not in out
    loop.shutdown()


def test_power_banner_and_power_messages_are_disabled_separately(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    qapp: QApplication,
):
    loop, _settings, _shared = make_loop(monkeypatch, [])
    alerts: list[float] = []
    loop.signals.power_saturated.connect(alerts.append)
    loop.power.track(101, 99, enabled=False)  # banner off: the message stays
    assert not alerts
    assert "Power above 99 %" in capsys.readouterr().out

    loop.power._episode = None
    loop.power.track(101, 99, enabled=True, messages=False)  # the alert stays
    assert alerts == [101]
    assert "Power above" not in capsys.readouterr().out
    loop.shutdown()


def test_background_missing_switches_subtraction_off(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, qapp: QApplication
):
    monkeypatch.setattr(config, "CAMERA_DATA_DIR", tmp_path)
    loop, settings, _shared = make_loop(monkeypatch, [np.ones((4, 4), np.uint16)] * 3)
    switched_off = []
    loop.signals.background_switched_off.connect(lambda: switched_off.append(True))
    settings.subtract_background = True
    loop.step()
    loop.step()
    qapp.processEvents()
    assert switched_off == [True]
    loop.shutdown()


@pytest.mark.parametrize("two_photon, expected_preview", [(False, 63), (True, 255)])
def test_snapshot_is_saved_with_info(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    qapp: QApplication,
    two_photon: bool,
    expected_preview: int,
):
    from src.core.saving import SnapshotFormat

    loop, settings, _shared = make_loop(
        monkeypatch, [np.full((4, 4), 10.625, np.float32)] * 4
    )
    settings.colormap = "Gray"
    settings.colormap_mode = ColormapMode.ABSOLUTE
    settings.digital_gain = 4.0
    settings.two_photon_correction = two_photon
    settings.annotate_color_image = False
    loop.step()
    loop.request_snapshot(
        tmp_path / "snap", SnapshotFormat.TIFF, frames=2, overwrite=False
    )
    loop.step()
    loop.step()
    loop._save_executor.shutdown(wait=True)
    import tifffile

    with tifffile.TiffFile(tmp_path / "snap.tif") as tif:
        assert "camera" in tif.pages.first.description
        assert '"quality_flags"' in tif.pages.first.description
        assert '"digital_gain": 4.0' in tif.pages.first.description
        assert (
            f'"two_photon_correction": {str(two_photon).lower()}'
            in tif.pages.first.description
        )
        assert np.all(tif.pages[0].asarray() == expected_preview)
        np.testing.assert_array_equal(tif.pages[1].asarray(), np.full((4, 4), 10.625))
    loop.shutdown()


@pytest.mark.parametrize("size", [60, 700])
def test_saved_color_image_shows_the_overlays_of_the_live_image(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication, size: int
):
    y, x = np.mgrid[:size, :size]
    beam = 1000 * np.exp(-8 * ((x - size / 2) ** 2 + (y - size / 2) ** 2) / 30**2)
    beam = beam.astype(np.float32)
    loop, settings, _shared = make_loop(monkeypatch, [])
    settings.colormap = "Gray"
    settings.shown_contours = frozenset()
    settings.highlight_saturated = False

    def colored_pixels() -> int:  # beside the color bar and above the text
        info: dict[str, object] = {"quality_flags": {}}
        scale = PowerScale(0.0, 2000.0)
        draw = loop._saved_image_function(settings, scale, info)
        side = size * (11 if size == 60 else 1)
        image = draw(beam, False, beam)[:side, :side].astype(int)
        return int(np.count_nonzero(np.ptp(image, axis=2) > 30))

    assert colored_pixels() == 0
    settings.shown_contours = frozenset({0.135})
    contour = colored_pixels()
    assert contour > 50
    settings.crosshair_peak = settings.show_d4s_ellipse = True
    settings.visible_shape = (10, 10)  # the live zoom does not matter
    assert colored_pixels() > contour + size
    settings.hidden_annotations = frozenset({"overlays"})
    assert colored_pixels() == 0
    loop.shutdown()


def test_snapshot_measurements_belong_to_the_saved_average(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, qapp: QApplication
):
    import json

    from src.core.saving import SnapshotFormat

    y, x = np.mgrid[:60, :90]

    def beam(center: float, width: float) -> np.ndarray:
        r2 = (x - center) ** 2 + (y - 30) ** 2
        return (10 + 8 * np.exp(-8 * r2 / width**2)).astype(np.float32)

    loop, settings, shared = make_loop(
        monkeypatch, [beam(20, 12), beam(44, 16), beam(46, 16)]
    )
    settings.fit_enabled = settings.show_d80_circle = True
    settings.roi_rect = (5, 2, 80, 56)
    fitter = FitLoop(settings, shared)
    monkeypatch.setattr(fitter, "_run", _fit_in_process)
    loop._fit_saved_image = fitter.fit
    texts: list[str] = []
    detail_lines = saved_image.detail_lines

    def record_lines(*args: Any) -> list[str]:
        lines = detail_lines(*args)
        texts.extend(lines)
        return lines

    monkeypatch.setattr(saved_image, "detail_lines", record_lines)
    loop.step()
    # live results of an earlier beam, as after it moved
    old = (8.0, 20.0, 30.0, 12.0, 12.0, 0.0, 10.0, 0.5)
    shared.fit_result.set(old)
    shared.fit_result_time.set(time.time())
    shared.beam_sizes.set({"d80_px": 1234.0, "d80_truncated": 1.0})
    loop.request_snapshot(tmp_path / "snap", SnapshotFormat.PNG, 2, overwrite=False)
    loop.step()
    loop.step()
    settings.fit_enabled = False  # later changes do not affect the snapshot
    loop.shutdown()
    info = json.loads((tmp_path / "snap.png.json").read_text(encoding="utf-8"))
    info = info["camaconda_snapshot"]
    assert info["averaged_frames"] == 2
    assert info["fit"]["center_x_px"] == pytest.approx(45, abs=0.1)
    assert info["fit"]["d_short_px"] == pytest.approx(16, abs=0.5)
    assert info["fit"]["error_percent"] < 5
    assert "D80" not in info["quality_flags"]
    assert "Gaussian" not in info["quality_flags"]
    text = "\n".join(texts).replace("\u00a0", " ")
    assert "Center x 45.0" in text and "D80" in text and "1234" not in text
    assert shared.fit_result.get() is old  # the live result is left alone


def test_snapshot_is_saved_even_if_its_fit_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, qapp: QApplication
):
    import json

    from src.core.saving import SnapshotFormat

    loop, settings, _shared = make_loop(
        monkeypatch, [np.full((20, 20), 15, np.uint16)] * 2
    )
    settings.fit_enabled = True

    def broken(_job: FitJob) -> FitResult | None:
        raise RuntimeError("no fit")

    loop._fit_saved_image = broken
    loop.step()
    loop.request_snapshot(tmp_path / "snap", SnapshotFormat.PNG, 1, overwrite=False)
    loop.step()
    loop.shutdown()
    info = json.loads((tmp_path / "snap.png.json").read_text(encoding="utf-8"))
    info = info["camaconda_snapshot"]
    assert "fit" not in info and "No fit" in str(info["quality_flags"]["Gaussian"])


@pytest.mark.parametrize("two_photon, expected", [(False, 12.5), (True, 15.0)])
def test_csv_snapshot_holds_the_analyzed_values(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    qapp: QApplication,
    two_photon: bool,
    expected: float,
):
    from src.core.saving import SnapshotFormat

    # 25 % of the camera's 10 to 20: the square root gives 50 %
    loop, settings, shared = make_loop(
        monkeypatch, [np.full((4, 4), 12.5, np.float32)] * 2
    )
    settings.two_photon_correction = two_photon
    loop.step()
    loop.request_snapshot(tmp_path / "snap", SnapshotFormat.CSV, 1, overwrite=False)
    loop.step()
    loop.shutdown()
    saved = np.loadtxt(tmp_path / "snap.csv", delimiter=",")
    np.testing.assert_allclose(saved, expected)
    np.testing.assert_allclose(saved, present(shared.analysis_frame.get()))


def test_saved_color_image_gets_a_color_bar_and_details(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, qapp: QApplication
):
    import tifffile
    from src.core.saving import SnapshotFormat

    ramp = np.linspace(10, 20, 700 * 800, dtype=np.float32).reshape(700, 800)
    loop, settings, _shared = make_loop(monkeypatch, [ramp] * 3)
    settings.pixel_size_um = 5.0
    settings.highlight_saturated = False
    loop.step()
    loop.request_snapshot(
        tmp_path / "snap", SnapshotFormat.TIFF, frames=1, overwrite=False
    )
    loop.step()
    loop._save_executor.shutdown(wait=True)
    with tifffile.TiffFile(tmp_path / "snap.tif") as tif:
        color, raw = (page.asarray() for page in tif.pages)
    np.testing.assert_array_equal(raw, ramp)  # the data stays as it was
    assert color.shape[0] > 700 and color.shape[1] > 800
    limits = float(ramp.min()), float(ramp.max())
    if settings.colormap_mode != ColormapMode.RELATIVE:
        limits = (10.0, 20.0)
    top = apply_colormap(ramp, limits, settings.colormap)
    np.testing.assert_array_equal(color[:700, :800], top)
    loop.shutdown()


def test_annotation_text_tells_size_settings_and_missing_pixel_size():
    from src.core.annotation import detail_lines

    info = {"time": "now", "exposure": 394.0, "exposure_unit": "µs", "gain": None}
    text = "\n".join(detail_lines(info, "", {"d80_px": 12.0}, (100, 200)))
    assert "200 × 100 px" in text and "Pixel size unset" in text
    assert "Exposure 0.394 ms" in text and "Gain" not in text
    assert "D80 12 px" in text
    info["pixel_size_um"] = 2.0
    assert "D80 24 µm" in "\n".join(detail_lines(info, "", {"d80_px": 12.0}, (1, 1)))


def test_annotation_tells_all_fit_results():
    from src.core.annotation import detail_lines, fit_line

    fit = (50.0, 30.0, 20.0, 10.0, 20.0, 0.0, 12.0, 0.034)
    scale = PowerScale(zero_level=10.0, full_scale=210.0)
    text = fit_line(fit, 2.0, scale, subtracted=False, image_height=100)
    text = text.replace("\u00a0", " ")
    assert "Short 20 / Long 40 / Avg 30 µm" in text and "Ellipticity 0.500" in text
    assert "Angle 90.0°" in text and "Fit error 3.4 %" in text
    assert "Center x 60.0, y 158.0 µm" in text  # counted from the bottom row
    assert "Amplitude 25.0 %" in text and "Offset 1.0 %" in text
    text = fit_line(fit, None, scale, subtracted=True, image_height=100)
    text = text.replace("\u00a0", " ")
    assert "Center x 30.0, y 79.0 px" in text and "Offset 6.0 %" in text
    roi = "\n".join(detail_lines({"roi_rect": (5, 10, 40, 30)}, "", None, (100, 200)))
    assert "ROI 40 × 30 px at 5, 60" in roi


def test_parts_of_the_annotations_can_be_left_out(qapp: QApplication):
    from src.core.annotation import ANNOTATIONS, annotate_image, detail_lines, fit_line

    fit = (50.0, 30.0, 20.0, 10.0, 20.0, 0.0, 12.0, 0.034)
    scale = PowerScale(0.0, 200.0)
    text = fit_line(fit, None, scale, False, 100, {"fit_center", "fit_levels"})
    assert "Short" in text and "Angle" in text
    assert "Center" not in text and "Amplitude" not in text
    assert fit_line(fit, None, scale, False, 100, ANNOTATIONS) == ""
    info = {"time": "now", "exposure": 1.0, "roi_rect": (0, 0, 5, 5)}
    sizes = {"d80_px": 12.0}
    text = "\n".join(detail_lines(info, "", sizes, (9, 9), {"roi", "beam_sizes"}))
    assert "now" in text and "Exposure" in text
    assert "ROI" not in text and "D80" not in text
    assert detail_lines(info, "", sizes, (9, 9), ANNOTATIONS) == []

    rgb = np.zeros((700, 800, 3), np.uint8)
    percent = np.linspace(0, 100, 700 * 800).reshape(700, 800)

    def annotated(hidden: set[str], lines: list[str]) -> np.ndarray:
        return annotate_image(rgb, percent, (0, 100), "gray", False, lines, hidden)

    full = annotated(set(), ["text"])
    bare = annotated({"color_bar"}, ["text"])
    assert bare.shape[1] == 800 < full.shape[1] and bare.shape[0] > 700
    assert annotated({"min_max", "percentiles", "mean_median"}, []).shape[1] > 800


@pytest.mark.parametrize("two_photon", [False, True])
def test_contour_levels_are_marked_in_percent_of_the_camera_signal(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication, two_photon: bool
):
    monkeypatch.setattr(config, "STATUS_UPDATE_PERIOD_S", 0)
    y, x = np.mgrid[:120, :160]
    beam = np.exp(-((x - 80) ** 2 + (y - 60) ** 2) / 400)
    loop, settings, _shared = make_loop(monkeypatch, [10 + 8 * beam] * 2)  # 80 % peak
    settings.two_photon_correction = two_photon
    loop.step()
    loop.step()
    levels = dict(present(loop._last_status).contour_percents)
    # of the peak; the correction takes the root, so its half is a quarter of the signal
    expected = {0.5: 20, 0.135: 1.458} if two_photon else {0.5: 40, 0.135: 10.8}
    assert levels == pytest.approx(expected, rel=0.03)
    settings.shown_contours = frozenset()
    loop.shutdown()


def test_contour_marks_beside_the_color_bar_of_a_saved_image(qapp: QApplication):
    from src.core.annotation import annotate_image

    rgb = np.zeros((700, 800, 3), np.uint8)
    percent = np.full((70, 80), 90.0)
    image = annotate_image(
        rgb, percent, (0, 100), "gray", False, [], contour_percents=[(0.135, 20.0)]
    )
    orange = dict(config.BEAM_CONTOURS)[0.135]
    # a line across the bar; single pixels are the smoothed edges of letters
    rows = np.flatnonzero((image == orange).all(axis=2).sum(axis=1) > 10)
    assert rows.max() > 500  # low on the bar, below the same color of the color map


def test_diff_reference_averages_raw_and_signed_background_subtracted_frames(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, qapp: QApplication
):
    from src.core.diff_reference import DiffFrame
    from src.core.saving import save_background_image

    monkeypatch.setattr(config, "CAMERA_DATA_DIR", tmp_path)
    frames = [np.full((4, 4), value, np.uint16) for value in (10, 11, 12, 14)]
    loop, settings, shared = make_loop(monkeypatch, frames)
    captured: list[DiffFrame] = []

    def record_frame(frame: DiffFrame | None, error: str) -> None:
        assert not error
        captured.append(present(frame))

    loop.signals.diff_reference_finished.connect(record_frame)
    try:
        loop.step()
        save_background_image(np.full((4, 4), 13.25), present(loop.camera.camera))
        settings.subtract_background = True
        settings.two_photon_correction = True
        assert loop.request_diff_reference(3)
        loop.step()
        loop.step()
        assert not captured
        loop.step()
        (reference,) = captured
        assert reference.info["averaged_frames"] == 3
        np.testing.assert_allclose(present(reference.raw), 37 / 3)
        np.testing.assert_allclose(present(reference.corrected), 37 / 3 - 13.25)
        np.testing.assert_array_equal(present(shared.diff_frame.get()).corrected, 0.75)
    finally:
        loop.shutdown()


def test_dead_pixels_are_corrected(monkeypatch: pytest.MonkeyPatch, qapp: QApplication):
    monkeypatch.setattr(config, "STATUS_UPDATE_PERIOD_S", 0)
    frame = np.full((6, 6), 15, np.uint16)
    hot_frame = frame.copy()
    hot_frame[2, 3] = 30
    loop, _settings, shared = make_loop(monkeypatch, [frame, hot_frame])
    alerts: list[float] = []
    loop.signals.power_saturated.connect(alerts.append)
    loop.step()
    present(loop.camera.camera).dead_pixels = ((2, 3),)
    loop.step()
    assert present(shared.analysis_frame.get())[2, 3] == 15
    assert alerts == [200]
    assert present(loop._last_status).max_percent == 200
    loop.shutdown()


def test_background_duration(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, qapp: QApplication
):
    monkeypatch.setattr(config, "CAMERA_DATA_DIR", tmp_path)
    loop, _settings, _shared = make_loop(
        monkeypatch, [np.full((4, 4), 15, np.uint16)] * 5
    )
    loop.step()
    results: list[tuple[object, bool]] = []

    def finished(request: object, saved: bool) -> None:
        results.append((request, saved))

    loop.signals.background_finished.connect(finished)
    request = loop.request_background(0.0)  # 0 s: one frame is enough
    assert request is not None
    loop.step()
    loop._save_executor.shutdown(wait=True)
    qapp.processEvents()
    assert results == [(request, True)]
    assert acquisition.background_path(request.camera).exists()
    loop.shutdown()


class ExposureCamera(FakeCamera):
    exposure_unit = "us"

    def __init__(
        self,
        frames: Iterable[np.ndarray] = (),
        connected: bool = True,
        failures: int = 0,
    ) -> None:
        super().__init__(frames, connected)
        self.exposures: list[float] = []
        self.failures = failures

    def set_exposure(self, value: float) -> None:
        self.exposures.append(value)
        if self.failures:
            self.failures -= 1
            raise OSError("camera busy")


def test_exposure_read_back_from_the_camera_is_stored(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    class RoundingCamera(ExposureCamera):
        def actual_exposure(self) -> float:
            return round(self.exposures[-1] / 10) * 10

    frames = [np.full((4, 5), 15, np.uint16) for _ in range(6)]
    camera = RoundingCamera(frames)
    patch_camera(monkeypatch, camera)
    settings = Settings(source="COM9", exposure=52.0)
    loop = AcquisitionLoop(settings, SharedData(), AppSignals())
    for _ in range(4):
        loop.step()
    assert camera.exposures == [52.0]  # the rounding is no reason to send it again
    info = loop.snapshot_info()
    assert (info["exposure"], info["requested_exposure"]) == (50, 52.0)
    settings.subtract_background = True
    for stored, accepted in ((50.0, True), (52.0, True), (60.0, False)):
        loop.background.image = np.zeros((4, 5), np.float32)
        loop.background.conditions = {"exposure": stored, "exposure_unit": "us"}
        loop.background.rejected = False
        valid = loop.background.valid_for(
            np.zeros((4, 5), np.uint16),
            loop.controls.conditions(camera),
            loop.controls.requested,
        )
        assert (valid is not None) == accepted
    loop.shutdown()


def test_status_counts_clipped_pixels_in_the_raw_frame(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    monkeypatch.setattr(config, "STATUS_UPDATE_PERIOD_S", 0)
    frame = np.full((4, 5), 15, np.uint16)
    frame[0, :3] = 20  # full_scale = 20: at 100 %
    frame[1, 0] = 25
    loop, _settings, _shared = make_loop(monkeypatch, [frame, frame])
    loop.step()
    loop.step()
    assert present(loop._last_status).clipped_pixels == (4, 20)
    assert present(loop._last_status).clipped_percent == 20.0
    loop.shutdown()


def test_background_averages_frames_as_before(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, qapp: QApplication
):
    monkeypatch.setattr(config, "CAMERA_DATA_DIR", tmp_path)
    frames = [np.full((4, 4), value, np.uint16) for value in (15, 16, 18, 15, 20)]
    loop, _settings, _shared = make_loop(monkeypatch, frames)
    loop.step()  # connects
    request = loop.request_background(0.0)
    assert request is not None
    request.until = float("inf")
    for _ in range(3):
        loop.step()
    request.until = 0.0
    loop.step()
    loop._save_executor.shutdown(wait=True)
    # the earlier calculation: mean over the stacked frames in float64
    expected = np.mean(np.stack(frames[1:]).astype(np.float64), axis=0)
    saved = read_background(request.camera)
    assert saved is not None
    np.testing.assert_array_equal(saved[0], expected.astype(np.float32))
    loop.shutdown()


def test_unreadable_background_switches_subtraction_off(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, qapp: QApplication
):
    monkeypatch.setattr(config, "CAMERA_DATA_DIR", tmp_path)
    loop, settings, shared = make_loop(
        monkeypatch, [np.full((4, 4), 15, np.uint16)] * 4
    )
    loop.step()
    path = acquisition.background_path(present(loop.camera.camera))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"not a TIFF")
    switched_off = []
    loop.signals.background_switched_off.connect(lambda: switched_off.append(True))
    settings.subtract_background = True
    loop.step()
    loop.step()
    qapp.processEvents()
    assert switched_off == [True]
    assert shared.analysis_frame.get() is not None  # frames keep coming
    loop.shutdown()


def test_background_from_another_exposure_is_not_subtracted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, qapp: QApplication
):
    from src.core.saving import save_background_image

    monkeypatch.setattr(config, "CAMERA_DATA_DIR", tmp_path)
    camera = ExposureCamera([np.full((4, 4), 15, np.uint16)] * 6)
    patch_camera(monkeypatch, camera)
    settings = Settings(source="COM9", exposure=100.0)
    shared = SharedData()
    loop = AcquisitionLoop(settings, shared, AppSignals())
    loop.step()
    save_background_image(
        np.full((4, 4), 12.0), camera, {"exposure": 100.0, "exposure_unit": "us"}
    )
    switched_off = []
    loop.signals.background_switched_off.connect(lambda: switched_off.append(True))
    settings.subtract_background = True
    loop.step()
    assert shared.background_subtracted.get()
    settings.exposure = 200.0
    loop.step()
    qapp.processEvents()
    assert switched_off == [True]
    assert not shared.background_subtracted.get()
    loop.shutdown()


def test_background_compares_units_and_reports_missing_conditions(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    camera = ExposureCamera([np.full((4, 4), 15, np.uint16)] * 4)
    patch_camera(monkeypatch, camera)
    settings = Settings(source="COM9", exposure=100.0, stability_enabled=True)
    loop = AcquisitionLoop(settings, SharedData(), AppSignals())
    try:
        loop.step()
        settings.subtract_background = True
        loop.background.image = np.zeros((4, 4), np.float32)
        loop.background.conditions = {"exposure": 100.0, "exposure_unit": "ms"}
        loop.step()
        assert not loop.shared.background_subtracted.get()
        assert "ms" in loop.background.problem and "us" in loop.background.problem
        sample = loop.shared.metrics_frame.get()
        assert sample is not None and sample[2]["background_subtracted"] == 0
        loop.background.rejected = False
        loop.background.conditions["exposure_unit"] = "µs"
        loop.step()
        sample = loop.shared.metrics_frame.get()
        assert sample is not None and sample[2]["background_subtracted"] == 1
        assert not loop.background_status()[1]
        loop.background.conditions = {}
        loop.step()
        assert loop.shared.background_subtracted.get()
        _, warnings = loop.background_status()
        assert "exposure" in warnings[0] and "retake" in warnings[0]
    finally:
        loop.shutdown()


def test_long_term_quality_survives_skipped_frames(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication, tmp_path: Path
):
    from src.analysis import stability

    monkeypatch.setattr(config, "CAMERA_DATA_DIR", tmp_path)
    camera = FakeCamera([np.full((4, 4), v, np.uint16) for v in (15, 20, 20, 15, 15)])
    patch_camera(monkeypatch, camera)
    settings = Settings(source="COM9", stability_enabled=True)
    shared = SharedData()
    loop = AcquisitionLoop(settings, shared, AppSignals())
    metrics = MetricsLoop(settings, shared)
    run = metrics.stability
    keys = (
        "clipped",
        "clipped_frames",
        "background_subtracted",
        "background_rejections",
        "interruptions",
    )
    run.start(0)
    try:
        loop.step()
        metrics.step()
        settings.subtract_background = True
        loop.step()
        loop.step()
        settings.subtract_background = False
        loop.timing.last_read = time.perf_counter() - camera.warn_after_no_frames_s - 1
        loop.step()
        metrics.step()
        loop.request_reconnect()
        loop.step()
        metrics.step()
        data, units = stability.convert(run.series(keys), keys, None)
        assert data["clipped"].tolist() == [0, 0, 0]
        assert data["clipped_frames"].tolist() == [0, 2, 2]
        assert data["background_rejections"].tolist() == [0, 1, 1]
        assert data["background_subtracted"].tolist() == [0, 0, 0]
        assert data["interruptions"].tolist() == [0, 1, 2]
        path = stability.save_csv(tmp_path / "run.csv", data, units, [])
        assert (
            "background_rejections" in path.read_text(encoding="utf-8").splitlines()[0]
        )
    finally:
        loop.shutdown()


def test_saved_details_belong_to_the_frame_not_to_later_settings(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    camera = ExposureCamera([np.full((4, 6), 15, np.uint16)] * 4)
    patch_camera(monkeypatch, camera)
    settings = Settings(source="COM9", exposure=100.0)
    loop = AcquisitionLoop(settings, SharedData(), AppSignals())
    read = camera.read
    loop.step()  # connects
    before = camera.full_scale

    def changed_during_read() -> np.ndarray | None:
        camera.full_scale = 4000.0  # typed by the user while the frame arrives
        return read()

    monkeypatch.setattr(camera, "read", changed_during_read)
    monkeypatch.setattr(config, "CAMERA_READ_AHEAD", False)
    loop.step()
    settings.rotation_deg, settings.mirror = 90, True
    loop.controls.applied["exposure"] = 200.0  # for the next frame
    info = loop.snapshot_info()
    assert info["exposure"] == 100
    assert info["power_full_scale"] == before != camera.full_scale
    assert (info["rotation_deg"], info["mirror"]) == (0, False)
    loop.shutdown()


def test_failed_exposure_is_retried_and_resent_after_reconnect(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    monkeypatch.setattr(config, "CAMERA_CONTROL_RETRY_S", 0.0)
    camera = ExposureCamera([np.full((4, 4), 15, np.uint16)] * 8, failures=1)
    patch_camera(monkeypatch, camera)
    settings = Settings(source="COM9", exposure=100.0)
    loop = AcquisitionLoop(settings, SharedData(), AppSignals())
    loop.step()  # connects; the first write fails
    assert camera.exposures == [100.0]
    assert "exposure" not in loop.controls.applied
    info = loop.snapshot_info()
    assert info["exposure"] is None and info["requested_exposure"] == 100
    loop.step()  # retried
    loop.step()  # applied: not sent again
    assert camera.exposures == [100.0, 100.0]
    for reset in (True, False):
        settings.reset_peak_on_exposure = reset
        with loop.power._peak_lock:
            loop.power.peak = 99.0
        changes = loop.controls.exposure_changes
        settings.exposure = float(present(settings.exposure)) + 1
        loop.controls.apply(present(loop.camera.camera))
        assert loop.power.peak == (None if reset else 99)
        assert loop.controls.exposure_changes == changes + 1
        assert loop.controls.conditions(camera).exposure_time == settings.exposure
    camera.exposure_unit = "OpenCV units"  # no time
    assert np.isnan(loop.controls.conditions(camera).exposure_time)
    camera.exposure_unit = "us"
    settings.exposure = 100.0
    loop.controls.apply(present(loop.camera.camera))
    camera.exposures = [100.0, 100.0]
    loop.camera.disconnect()  # e.g. an automatic reconnect after lost frames
    loop.step()  # reconnects and sends it again
    loop.step()
    assert camera.exposures == [100.0, 100.0, 100.0]
    loop.shutdown()


def test_metrics_positions_use_full_image_coordinates_with_roi():
    settings = Settings(use_roi=True, roi_rect=(2, 3, 5, 5), fit_enabled=True)
    shared = SharedData()
    frame = np.zeros((9, 10), dtype=np.float32)
    frame[0, 0], frame[6, 3] = 200, 100
    shared.fit_result.set((100, 3.25, 6.5, 3, 4, 0, 0, 0.01))
    shared.fit_result_time.set(time.time())
    loop = MetricsLoop(settings, shared)

    sample = loop._sample(frame)
    assert sample is not None
    # y counts up from the bottom row: 9 rows, so row 6 is y = 2
    assert (sample["peak_x_px"], sample["peak_y_px"]) == (3, 2)
    assert (sample["fit_x_px"], sample["fit_y_px"]) == (3.25, 1.5)
    assert (sample["fit_d_short_px"], sample["fit_d_long_px"]) == (3, 4)
    assert sample["fit_error_percent"] == 1.0
    assert np.isnan(sample["fit_x_um"])
    shared.fit_result_time.set(time.time() - config.METRICS_FIT_FRESHNESS_S - 1)
    sample = present(loop._sample(frame))
    assert "fit_x_px" not in sample and "fit_y_px" not in sample
    assert (sample["peak_x_px"], sample["peak_y_px"]) == (3, 2)

    # the image overlays request D4σ and D80, with centers in frame pixels
    settings.show_d4s_ellipse = settings.show_d80_circle = True
    assert settings.visible_size_readouts == {"d4s_minor", "d80"}
    frame[:] = 0
    frame[5, 4] = 100  # the only signal in the ROI
    sample = present(loop._sample(frame))
    assert (sample["d4s_cx"], sample["d4s_cy"]) == (4, 5)
    assert (sample["d80_cx"], sample["d80_cy"]) == (4, 5)
    settings.window_minimized = True
    assert not settings.visible_size_readouts


def test_symmetric_worker_fit_stays_circular_with_uneven_downsampling(
    monkeypatch: pytest.MonkeyPatch,
):

    monkeypatch.setattr(config, "FIT_MAX_DIMENSION_PX", 50)
    y, x = np.mgrid[:107, :181]
    image = 3 + 80 * np.exp(-8 * ((x - 93) ** 2 + (y - 48) ** 2) / 52**2)
    loop = FitLoop(Settings(), SharedData())
    monkeypatch.setattr(loop, "_run", _fit_in_process)
    result = loop.fit(FitJob(0, image, symmetric=True))
    assert result is not None
    assert result[1:3] == pytest.approx((93, 48), abs=0.2)
    assert result[3] == result[4] == pytest.approx(52, rel=0.02)
    assert result[5] == 0


@pytest.mark.parametrize(
    ("shape", "diameters", "angle"),
    [
        ((1200, 1920), (20, 20), 0),
        ((3000, 4096), (20, 20), 0),  # below one pixel of the shrunk image
        ((1200, 1920), (60, 30), 40),
        ((64, 1600), (38.4, 19.2), 30),  # a long, thin region
        ((40, 1600), (24, 12), 30),
    ],
)
def test_small_beams_in_large_images_keep_their_size_and_angle(
    monkeypatch: pytest.MonkeyPatch,
    shape: tuple[int, int],
    diameters: tuple[float, float],
    angle: float,
):
    center = (shape[1] * 0.43, shape[0] * 0.52)
    image = _beam(shape, center, diameters, angle)
    image += np.random.default_rng(1).normal(0, 3, shape).astype(np.float32)
    settings, shared = Settings(), SharedData()
    loop = FitLoop(settings, shared)
    monkeypatch.setattr(loop, "_run", _fit_in_process)
    region = (image, 100, 50)
    full = (shape[0] + 100, shape[1] + 200)
    job = present(
        fit_loop.make_fit_job(full, region, settings, PowerScale(0, 4095), False)
    )
    fit = present(loop.fit(job))
    assert fit[1:3] == pytest.approx((center[0] + 100, center[1] + 50), abs=0.1)
    assert sorted(fit[3:5], reverse=True) == pytest.approx(diameters, rel=0.01)
    if angle:
        from src.analysis.processing import FitSummary

        summary = FitSummary.from_fit(fit, None)
        assert summary.angle_deg == pytest.approx(180 - angle, abs=0.5)


def test_a_second_beam_outside_the_refined_crop_still_counts_as_an_error(
    monkeypatch: pytest.MonkeyPatch,
):
    shape = (1200, 1920)
    image = _beam(shape, (500, 600), (40, 40)) + _beam(shape, (1200, 600), (40, 40))
    loop = FitLoop(Settings(), SharedData())
    monkeypatch.setattr(loop, "_run", _fit_in_process)
    fit = present(loop.fit(FitJob(0, image)))
    assert fit[3] == pytest.approx(40, rel=0.01) and fit[7] > 0.4


def test_the_fit_process_is_started_again_after_a_pause(
    monkeypatch: pytest.MonkeyPatch,
):
    from concurrent.futures import Future
    from concurrent.futures.process import BrokenProcessPool

    clock = types.SimpleNamespace(now=100.0)
    monkeypatch.setattr(fit_loop.time, "monotonic", lambda: clock.now)
    pools: list[object] = []
    outcome: BaseException | str = BrokenProcessPool("ended")

    class Pool:
        def __init__(self, **_options: object) -> None:
            pools.append(self)

        def submit(self, *_args: object) -> Future[object]:
            future: Future[object] = Future()
            if isinstance(outcome, BaseException):
                future.set_exception(outcome)
            else:
                future.set_result(outcome)
            return future

        def shutdown(self, **_options: object) -> None:
            pass

    monkeypatch.setattr(fit_loop, "ProcessPoolExecutor", Pool)
    monkeypatch.setattr(fit_loop, "call_by_name", returns("in this process"))
    loop = FitLoop(Settings(), SharedData())
    assert loop._run(()) == loop._run(()) == "in this process"
    assert len(pools) == 1  # no new process during the pause
    clock.now += config.FIT_WORKER_RESTART_S
    outcome = "in the worker"
    assert loop._run(()) == "in the worker" and len(pools) == 2
    outcome = ValueError("an error of one fit")
    with pytest.raises(ValueError, match="one fit"):
        loop._run(())
    outcome = "in the worker"
    assert loop._run(()) == "in the worker" and len(pools) == 2

    outcome = BrokenProcessPool("ended")
    for _ in range(config.FIT_WORKER_MAX_FAILURES + 3):
        assert loop._run(()) == "in this process"
        clock.now += config.FIT_WORKER_RESTART_S
    assert len(pools) == 1 + config.FIT_WORKER_MAX_FAILURES


def test_contours_are_reused_up_to_the_chosen_rate(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    now = 100.0
    monkeypatch.setattr(acquisition.time, "perf_counter", lambda: now)
    settings = Settings(contour_rate_hz=10)
    loop = AcquisitionLoop(settings, SharedData(), AppSignals())
    y, x = np.mgrid[:60, :80]

    def left_edge(center: int, bounds: tuple[int, int, int, int] | None = None) -> int:
        beam = 100 * np.exp(-((x - center) ** 2 + (y - 30) ** 2) / 50)
        return int(loop.contours.measure(beam, bounds, None)[0][0][:, 0, 0].min())

    first = left_edge(30)
    now += 0.04
    assert left_edge(40) == first  # too early: the last outline
    assert left_edge(40, (1, 0, 80, 60)) == first + 10  # another region: at once
    now += 0.11
    assert left_edge(45, (1, 0, 80, 60)) == first + 15
    settings.contour_rate_hz = 0
    assert left_edge(50, (1, 0, 80, 60)) == first + 20  # every frame
    loop.shutdown()


@pytest.mark.parametrize("roi", [None, (60, 40, 20, 20)])
def test_fit_is_limited_to_the_image_size_and_the_camera_range(
    monkeypatch: pytest.MonkeyPatch, roi: tuple[int, int, int, int] | None
):
    # a saturated piece of a brighter beam that is larger than the image
    y, x = np.mgrid[:100, :160]
    frame = 4000 * np.exp(-8 * ((x - 190) ** 2 + (y - 50) ** 2) / 200**2)
    settings = Settings(fit_enabled=True, roi_rect=roi)
    shared = SharedData()
    shared.power_scale.set(PowerScale(0, 1000))
    frame = np.minimum(frame, 1000)
    acquisition = AcquisitionLoop(settings, shared, AppSignals())
    loop = FitLoop(settings, shared)
    monkeypatch.setattr(loop, "_run", _fit_in_process)
    acquisition._submit_fit_job(frame)
    job = present(shared.fit_job.get())
    assert job.diameter_bounds_px == ((None, 160), (None, 160))
    loop.step()
    result, reasons = present(shared.fit_limit_result.get())
    assert max(result[3:5]) <= 160 and result[0] <= 1000
    assert "image size" in reasons

    settings.fit_width_limits_px = (None, 500)  # a typed maximum replaces the default
    settings.fit_intensity_unit = "counts"
    settings.fit_intensity_bounds = ((None, 9000), (None, None), (None, None))
    acquisition._last_fit_submit = float("-inf")
    acquisition._submit_fit_job(frame)
    job = present(shared.fit_job.get())
    assert job.diameter_bounds_px == ((None, 500), (None, 500))
    assert job.intensity_bounds[0] == (None, 9000)
    acquisition.shutdown()


def test_fit_limits_follow_the_job_that_produced_the_result(
    monkeypatch: pytest.MonkeyPatch,
):
    settings = Settings(fit_enabled=True)
    shared = SharedData()
    loop = FitLoop(settings, shared)
    job = FitJob(
        0,
        np.zeros((20, 20)),
        x0=10,
        y0=20,
        center_bounds=(3.5, 15.5, 0, 19),
        center_limited_to_roi=True,
        diameter_bounds_px=((4, 20), (4, 20)),
    )
    for result, reasons in (
        (
            (1, 13.8, 24, 4.03, 19.9, 0, 0, 0.1),
            ("ROI edge", "min width [px]", "max width [px]"),
        ),
        ((1, 17, 24, 12, 14, 0, 0, 0.1), ()),
    ):
        shared.fit_job.set(job)
        monkeypatch.setattr(loop, "fit", partial(_fixed_result, result))
        loop.step()
        assert shared.fit_result.get() is result
        assert shared.fit_limit_result.get() == (result, reasons)
        # the image is small enough to be fitted as it is
        assert shared.fitted_beam_px.get() == (result, result[3:5])
    shared.invalidate_fit()
    assert shared.fitted_beam_px.get() is None


def test_fit_width_job_distinguishes_roi_and_micrometer_caps(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
):
    settings = Settings(
        fit_enabled=True,
        roi_rect=(15, 15, 40, 70),
        fit_width_larger_than_roi=False,
        pixel_size_um=2,
        fit_width_limit_unit="µm",
        fit_width_limits_um=(20, 110),
    )
    shared = SharedData()
    shared.power_scale.set(PowerScale(0, 1000))
    acquisition = AcquisitionLoop(settings, shared, AppSignals())
    loop = FitLoop(settings, shared)
    acquisition._submit_fit_job(np.zeros((100, 100)))
    job = shared.fit_job.get()
    assert job is not None
    assert job.diameter_bounds_px == ((10, 40), (10, 55))

    def fit_in_bounds(_job: FitJob) -> tuple[float, ...]:
        return (1, 33, 35, 39.8, 54.9, 0, 0, 0)

    monkeypatch.setattr(loop, "fit", fit_in_bounds)
    loop.step()
    assert present(shared.fit_limit_result.get())[1] == ("ROI width", "max width [µm]")
    settings.pixel_size_um = None
    acquisition._last_fit_submit = float("-inf")
    acquisition._submit_fit_job(np.zeros((100, 100)))
    assert present(shared.fit_job.get()).diameter_bounds_px == ((None, 40), (None, 70))
    acquisition.shutdown()


def test_roi_and_custom_constraints_reach_the_fitter(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):

    y, x = np.mgrid[:147, :211]
    frame = 4 + 400 * np.exp(-8 * (((x - 136) / 74) ** 2 + ((y - 74) / 48) ** 2))
    settings = Settings(fit_enabled=True, roi_rect=(63, 38, 56, 70))
    shared = SharedData()
    shared.power_scale.set(PowerScale(0, 1000))
    acquisition = AcquisitionLoop(settings, shared, AppSignals())
    fitter = FitLoop(settings, shared)
    monkeypatch.setattr(fitter, "_run", _fit_in_process)

    def fit():
        acquisition._last_fit_submit = float("-inf")
        acquisition._submit_fit_job(frame)
        return fitter.fit(present(shared.fit_job.swap(None)))

    assert present(fit())[1:5] == pytest.approx((136, 74, 74, 48), abs=0.02)
    settings.fit_center_outside_roi = False
    assert present(fit())[1] <= 118.5
    settings.fit_center_outside_roi = True
    settings.fit_width_larger_than_roi = False
    assert present(fit())[3] <= 56

    monkeypatch.setattr(config, "FIT_MAX_DIMENSION_PX", 70)
    settings.use_roi = False
    settings.fit_width_limits_px = (52, 60)
    assert sorted(present(fit())[3:5]) == pytest.approx((52, 60), abs=0.02)
    settings.fit_width_limits_px = (60, 60)
    assert present(fit())[3:5] == pytest.approx((60, 60))
    settings.fit_width_limits_px = (60, 52)
    assert fit() is None
    acquisition.shutdown()


def test_model_free_sizes_are_sampled_from_roi_without_fit(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(config, "METRICS_COLLECT_PERIOD_S", 0)
    settings = Settings(
        use_roi=True,
        roi_rect=(2, 2, 81, 81),
        metrics_enabled=True,
        size_plots=frozenset(("d4s_average", "d80")),
        pixel_size_um=2,
        metrics_history_s=0,  # store every sample (they come within milliseconds)
        d4s_rate_hz=0,
        d80_rate_hz=0,
    )
    rows, columns = np.ogrid[-42:43, -42:43]
    frame = np.exp(-(rows**2 + columns**2) / 128) + 12
    frame[0, 0] = 1e6
    shared = SharedData()
    shared.metrics_frame.set((time.perf_counter(), frame, {}))
    loop = MetricsLoop(settings, shared)
    loop.step()
    values = shared.latest_metrics.get()
    assert values is not None
    assert values["d80_px"] == pytest.approx(16 * np.sqrt(2 * np.log(5)), abs=0.35)
    assert values["d80_um"] == pytest.approx(2 * values["d80_px"])
    assert values["d4s_major_px"] == pytest.approx(32, abs=0.1)
    assert "fit_d_short_px" not in values
    assert present(shared.metrics_series.get())["d80_px"][-1] == values["d80_px"]

    elliptical = np.exp(-(rows**2 / 72 + columns**2 / 128)) + 12
    shared.metrics_frame.set((time.perf_counter(), elliptical, {}))
    loop.step()
    values = present(shared.latest_metrics.get())
    assert values["d4s_average_px"] == pytest.approx(28, abs=0.1)
    assert values["d4s_average_um"] == pytest.approx(56, abs=0.2)
    assert (
        present(shared.metrics_series.get())["d4s_average_px"][-1]
        == values["d4s_average_px"]
    )


def test_beam_sizes_have_their_own_rates(monkeypatch: pytest.MonkeyPatch):
    now = 100.0
    monkeypatch.setattr(acquisition.time, "perf_counter", lambda: now)
    monkeypatch.setattr(acquisition.time, "sleep", _no_sleep)
    settings = Settings(
        d4s_rate_hz=10,
        d80_rate_hz=5,
        stability_quantities=frozenset(("max", "d4s_average", "d80")),
    )
    shared = SharedData()
    loop = MetricsLoop(settings, shared)
    loop.stability.start(0)
    measured = {"d4s": 0, "d80": 0}
    measure = metrics_loop.measure_beam_sizes

    def count(
        roi: np.ndarray,
        wanted: set[str],
        um: float | None,
        origin: tuple[int, int],
        *,
        binned_d4s: bool,
    ) -> dict[str, float]:
        for key in wanted:
            measured[key.split("_")[0]] += 1
        return measure(roi, wanted, um, origin, binned_d4s=binned_d4s)

    monkeypatch.setattr(metrics_loop, "measure_beam_sizes", count)
    rows, columns = np.ogrid[-20:21, -20:21]
    frame = np.exp(-(rows**2 + columns**2) / 32)
    for _ in range(20):  # one second with 20 samples
        shared.metrics_frame.set((now, frame, {}))
        loop.step()
        assert "d80_px" in present(shared.beam_sizes.get())  # held for the readouts
        now += 0.05
    assert 9 <= measured["d4s"] <= 11 and 5 <= measured["d80"] <= 6
    recorded = loop.stability.series(("max", "d4s_average_px", "d80_px"))
    counts = [np.isfinite(recorded[key]).sum() for key in ("max", "d80_px")]
    assert counts == [20, measured["d80"]]  # a run repeats no values
    settings.d4s_rate_hz = settings.d80_rate_hz = 0
    before = dict(measured)
    for _ in range(3):
        shared.metrics_frame.set((now, frame, {}))
        loop.step()
        now += 0.05
    assert measured["d80"] == before["d80"] + 3


def test_fast_d4s_applies_to_the_next_sample():
    settings = Settings(
        d4s_rate_hz=0.1, stability_quantities=frozenset(["d4s_average"])
    )
    shared = SharedData()
    loop = MetricsLoop(settings, shared)
    loop.stability.start(0)
    rows, columns = np.ogrid[-40:41, -40:41]
    frame = np.exp(-(rows**2 + columns**2) / 50)
    frame += np.random.default_rng(0).normal(0, 0.005, frame.shape)
    widths = []
    for index, settings.d4s_binning in enumerate((False, True)):
        shared.metrics_frame.set((float(index), frame, {}))
        loop.step()
        widths.append(present(shared.beam_sizes.get())["d4s_average_px"])
    assert widths[0] != widths[1]
    assert widths[1] == pytest.approx(widths[0], rel=0.03)


def test_run_keeps_beam_sizes_measured_between_its_samples():
    run = StabilityRun()
    run.start(0, every_s=1.0)
    for t, sample in (
        (0.0, {"max": 1.0}),
        (
            0.5,
            {"max": 2.0, "d80_px": 7.0, "d80_sequence": 5.0, "d80_captured_at": 10.5},
        ),
        (1.0, {"max": 3.0, "captured_at": 11.0}),
        (2.0, {"max": 4.0}),
    ):
        run.add(run.start_time + t, sample)
    series = run.series(("max", "d80_px", "d80_sequence", "d80_age"))
    np.testing.assert_array_equal(series["d80_sequence"], [np.nan, 5, np.nan])
    np.testing.assert_array_equal(series["d80_age"], [np.nan, 0.5, np.nan])
    np.testing.assert_array_equal(series["max"], [1, 3, 4])
    np.testing.assert_array_equal(series["d80_px"], [np.nan, 7, np.nan])


def test_metrics_history_keeps_samples_and_breaks_line_after_minimized_pause(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(acquisition.time, "sleep", _no_sleep)
    settings = Settings(metrics_enabled=True)
    shared = SharedData()
    loop = MetricsLoop(settings, shared)
    frame = np.ones((4, 4))
    shared.metrics_frame.set((10.0, frame, {}))
    loop.step()
    before = shared.metrics_series.get()
    assert before is not None
    assert before["max"].tolist() == [100]
    loop.step()  # camera still has the same frame
    assert shared.metrics_series.get() is before

    settings.window_minimized = True
    loop.stability.start(0)
    shared.metrics_frame.set((10.2, frame * 0.5, {}))
    loop.step()
    assert present(shared.latest_metrics.get())["max"] == 50
    assert shared.metrics_series.get() is before

    settings.window_minimized = False
    loop.stability.stop()
    shared.metrics_frame.set((10.4, frame * 0.75, {}))
    loop.step()
    after = shared.metrics_series.get()
    assert after is not None
    assert after["t"] == pytest.approx([0, 0.2, 0.4])
    np.testing.assert_allclose(after["max"], [100, np.nan, 75])

    # The window can pause and resume without the loop seeing a disabled tick.
    loop.pause_history()
    shared.metrics_frame.set((10.5, frame, {}))
    loop.step()
    np.testing.assert_allclose(
        present(shared.metrics_series.get())["max"], [100, np.nan, 75, np.nan, 100]
    )


def test_metrics_history_keeps_the_newest_samples_and_published_series(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(acquisition.time, "sleep", _no_sleep)
    monkeypatch.setattr(config, "METRICS_HISTORY_POINTS", 3)
    shared = SharedData()
    # history 0: store every sample
    loop = MetricsLoop(Settings(metrics_enabled=True, metrics_history_s=0), shared)
    published = []
    for i in range(14):
        shared.metrics_frame.set((10 + 0.1 * i, np.full((4, 4), i / 100), {}))
        loop.step()
        series = present(shared.metrics_series.get())
        published.append((series, {key: v.copy() for key, v in series.items()}))
        expected = range(max(0, i - 2), i + 1)
        np.testing.assert_allclose(series["max"], expected)
        np.testing.assert_allclose(series["t"], [0.1 * j for j in expected], atol=1e-9)
    loop.request_reset()
    shared.metrics_frame.set((20.0, np.ones((4, 4)), {}))
    loop.step()
    assert present(shared.metrics_series.get())["max"].tolist() == [100]
    # adding a sample must not copy the history: that froze the GUI once it was long
    assert np.shares_memory(published[0][0]["max"], published[1][0]["max"])
    # the GUI thread reads a series while the loop goes on
    for series, snapshot in published:
        for key, values in series.items():
            np.testing.assert_array_equal(values, snapshot[key])


def test_long_run_keeps_every_sample_without_copying_them():
    run = StabilityRun()
    run.start(0)
    count = 5000
    for i in range(count):
        run.add(run.start_time + i, {"max": float(i)})
    before = run.series(("max", "fit_x_px"))
    np.testing.assert_allclose(before["t"], np.arange(count), atol=1e-5)
    assert before["max"].tolist() == list(range(count))
    assert np.isnan(before["fit_x_px"]).all()
    run.add(run.start_time + count, {"max": -1.0})
    after = run.series(("max",))["max"]
    assert len(after) == count + 1 and np.shares_memory(before["max"], after)

    run.start(0, every_s=1.0)
    for i in range(30):
        run.add(run.start_time + i / 10 + 0.01, {"max": float(i)})
    assert run.series(("max",))["max"].tolist() == [0, 10, 20]
    assert len(before["max"]) == count  # a new run leaves handed out series alone


def test_fit_worker_ends_when_the_app_is_killed(tmp_path: Path):
    app = tmp_path / "app.py"
    app.write_text(
        "import os, sys, time\n"
        f"sys.path.insert(0, {str(Path(__file__).parents[1])!r})\n"
        "if __name__ == '__main__':\n"
        "    from src.core.fit_loop import FitLoop\n"
        "    from src.core.state import Settings, SharedData\n"
        "    pool = FitLoop(Settings(), SharedData())._get_executor()\n"
        "    print(pool.submit(os.getpid).result(), flush=True)\n"
        "    time.sleep(60)\n",
        encoding="utf-8",
    )
    # the worker inherits stdout, so the pipe ends only once the worker has ended too
    process = subprocess.Popen(
        [sys.executable, str(app)], stdout=subprocess.PIPE, text=True
    )
    assert process.stdout is not None
    worker_pid = int(process.stdout.readline())
    assert worker_pid != process.pid
    process.kill()
    try:
        process.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        os.kill(worker_pid, signal.SIGTERM)
        raise


def test_two_photon_changes_analysis_but_preserves_raw_power_and_alerts(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    monkeypatch.setattr(config, "STATUS_UPDATE_PERIOD_S", 0)
    frame = np.tile(np.array([9, 10, 12.5, 20], dtype=np.float32), (4, 1))
    loop, settings, shared = make_loop(monkeypatch, [frame, frame, frame - 2, frame])
    settings.two_photon_correction = True
    statuses: list[Status] = []
    alerts: list[float] = []
    loop.signals.status.connect(statuses.append)
    loop.signals.power_saturated.connect(alerts.append)
    loop.step()
    np.testing.assert_allclose(present(shared.display_frame.get())[0], [10, 10, 15, 20])
    np.testing.assert_allclose(
        present(shared.analysis_frame.get()), present(shared.display_frame.get())
    )
    np.testing.assert_allclose(frame[0], [9, 10, 12.5, 20])
    assert statuses[-1].max_percent == 100
    assert statuses[-1].two_photon_corrected
    assert statuses[-1].colormap_limits_percent == (0, 100)
    assert statuses[-1].roi_power_range_percent == (-10, 100)
    assert statuses[-1].mean_percent == pytest.approx(28.75)
    loop.step()
    loop.step()
    loop.step()
    assert alerts == [100, 100]
    loop.shutdown()


def test_power_status_reports_high_percentile_and_full_frame_mean(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    frame = np.full((8, 8), 11, dtype=np.uint16)
    frame[::4, ::4] = [[10, 12], [14, 18]]
    loop, _, _ = make_loop(monkeypatch, [frame])
    statuses: list[Status] = []
    loop.signals.status.connect(statuses.append)
    loop.step()
    loop.step()
    assert statuses[-1].high_percent == pytest.approx(74)
    assert statuses[-1].mean_percent == pytest.approx((frame.mean() - 10) * 10)
    assert statuses[-1].roi_sum_percent == pytest.approx(
        ((frame.astype(float) - 10) * 10).sum()
    )
    loop.shutdown()


@pytest.mark.parametrize("mode", list(ColormapMode))
def test_actual_image_range_and_roi_power_markers_with_camera_average(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication, mode: ColormapMode
):
    monkeypatch.setattr(config, "STATUS_UPDATE_PERIOD_S", 0)
    first = np.full((8, 8), 11, dtype=np.uint16)
    second = np.full((8, 8), 13, dtype=np.uint16)
    first[3:5, 2:4] = [[11, 13], [15, 17]]
    second[3:5, 2:4] = [[14, 16], [18, 20]]
    first[0, 0], second[0, 0] = 29, 31
    loop, settings, shared = make_loop(monkeypatch, [first, second, second])
    settings.camera_average_frames = 2
    settings.analysis_average_frames = 2
    settings.metrics_average_frames = 1
    settings.metrics_enabled = True
    settings.roi_rect = (2, 3, 2, 2)
    settings.colormap_mode = mode
    settings.colormap_custom_percent = (40, 60)
    statuses: list[Status] = []
    loop.signals.status.connect(statuses.append)

    loop.step()
    loop.step()
    status = statuses[-1]
    assert status.max_percent == pytest.approx(210)
    assert status.image_range_percent == pytest.approx((20, 200))
    assert status.roi_range_percent == pytest.approx((25, 85))
    assert status.peak_hold_percent == pytest.approx(210)
    assert status.mean_percent == pytest.approx(55)
    assert status.median_percent == pytest.approx(55)
    assert status.low_percent == pytest.approx(28)
    assert status.high_percent == pytest.approx(82)
    assert present(shared.display_frame.get())[3, 2] == pytest.approx(12.5)
    assert present(shared.metrics_frame.get())[1][3, 2] == pytest.approx(12.5)
    settings.metrics_average_frames = 2

    settings.roi_rect = (6, 6, 2, 2)
    loop.step()
    assert statuses[-1].peak_hold_percent == pytest.approx(210)
    assert present(shared.metrics_frame.get())[1][3, 2] == pytest.approx(14)
    loop.shutdown()


def test_camera_average_applies_to_snapshot_and_recorded_raw_tiff(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, qapp: QApplication
):
    import tifffile
    from src.core.saving import RecordingFormat, SnapshotFormat

    first = np.full((8, 8), 11, dtype=np.uint16)
    second = np.full_like(first, 14)
    loop, settings, shared = make_loop(monkeypatch, [first, second])
    settings.camera_average_frames = 2
    loop.step()
    loop.request_snapshot(
        tmp_path / "snap", SnapshotFormat.TIFF, frames=1, overwrite=False
    )
    notices: list[tuple[object, ...]] = []
    monkeypatch.setattr(acquisition, "notify_saved", records(notices))
    video = loop.recorder.start(
        tmp_path / "video", RecordingFormat.RAW_TIFF, shared.power_scale.get(), 30
    )
    loop.step()
    loop.shutdown()

    assert notices == []  # stopped (here by the shutdown): no notification
    loop.recorder.completed = True  # as if it reached its maximum length
    loop._on_recording_finished(video)
    assert notices == [("Recording finished", "1 frame saved", video)]
    np.testing.assert_array_equal(
        tifffile.imread(video), np.full_like(first, 12.5, dtype=np.float32)
    )
    with tifffile.TiffFile(tmp_path / "snap.tif") as tif:
        assert '"camera_average_frames": 2' in tif.pages.first.description
        np.testing.assert_array_equal(
            tif.pages[1].asarray(), np.full_like(first, 12.5, dtype=np.float32)
        )


def test_recording_notification_skips_empty_missing_and_failed_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, qapp: QApplication
):
    loop, _, _ = make_loop(monkeypatch, [])
    notices: list[tuple[object, ...]] = []
    monkeypatch.setattr(acquisition, "notify_saved", records(notices))
    path = tmp_path / "partial.tif"
    loop.recorder.frames_written = 1
    loop._on_recording_finished(path)
    path.touch()
    loop.recorder.error = "could not finalize"
    loop._on_recording_finished(path)
    loop.recorder.error = None
    loop.recorder.frames_written = 0
    loop._on_recording_finished(path)
    loop.shutdown()
    assert not notices


def test_continuous_camera_reminder_fires_once_and_restarts_after_pause(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    from types import SimpleNamespace

    clock = SimpleNamespace(now=100.0)
    monkeypatch.setattr(acquisition.time, "monotonic", lambda: clock.now)
    signals = AppSignals()
    notifications: list[str] = []
    signals.camera_run_reminder.connect(notifications.append)
    handler = CameraHandler(signals)
    handler.camera = FakeCamera()
    handler.track_run_reminder()
    clock.now += config.CAMERA_RUN_REMINDER_S - 1
    handler.track_run_reminder()
    assert notifications == []
    clock.now += 1
    handler.track_run_reminder()
    handler.track_run_reminder()
    assert notifications == [handler.camera.description]
    handler.reset_run_reminder()
    handler.track_run_reminder()
    clock.now += config.CAMERA_RUN_REMINDER_S
    handler.track_run_reminder()
    assert len(notifications) == 2


def test_profile_averaging_uses_acquired_frames_and_resets_on_roi_change():
    settings = Settings(profile_averages={"profile": 2, "profile_max": 1})
    shared = SharedData()
    loop = AcquisitionLoop(settings, shared, AppSignals())
    try:
        first = np.array([[0, 2], [4, 6]], dtype=np.float32)
        loop._collect_profiles(first, None)
        loop._collect_profiles(first + 4, None)
        _, profiles = present(shared.profiles.get())
        np.testing.assert_array_equal(profiles["profile"][0], [4, 6])
        np.testing.assert_array_equal(profiles["profile_max"][0], [8, 10])
        settings.roi_rect = (0, 0, 2, 1)
        loop._collect_profiles(first, None)
        _, profiles = present(shared.profiles.get())
        np.testing.assert_array_equal(profiles["profile"][0], [0, 2])
    finally:
        loop.shutdown()


def test_power_peak_uses_unaveraged_full_frame_even_with_roi(
    monkeypatch: pytest.MonkeyPatch,
):
    baseline = np.full((5, 5), 12, np.uint16)
    transient = baseline.copy()
    transient[0, 0] = 19
    loop, settings, _shared = make_loop(monkeypatch, [baseline, transient, baseline])
    settings.roi_rect = (1, 1, 3, 3)
    settings.camera_average_frames = 3
    try:
        for _ in range(3):
            loop.step()
        assert loop.power.peak == 90
        loop.reset_peak_hold()
        assert loop.power.peak is None
    finally:
        loop.shutdown()


def test_frame_capture_saves_the_measured_frames_without_touching_snapshots(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, qapp: QApplication
):
    from src.core.saving import SnapshotFormat

    frames = [np.full((4, 4), value, np.uint16) for value in (12, 14, 16, 18, 20)]
    loop, _settings, _shared = make_loop(monkeypatch, frames)
    results: list[FrameCaptureResult] = []
    loop.signals.frame_capture_finished.connect(results.append)
    loop.step()  # connects, frame 12
    loop.request_snapshot(tmp_path / "snap", SnapshotFormat.TIFF, 2, overwrite=False)
    request = loop.request_frame_capture(2, tmp_path / "point")
    loop.step()  # 14
    loop.step()  # 16
    loop._save_executor.shutdown(wait=True)
    qapp.processEvents()
    (result,) = results
    assert result.request is request and not result.error
    np.testing.assert_array_equal(result.frame, np.full((4, 4), 15.0))
    np.testing.assert_array_equal(result.raw_peak, np.full((4, 4), 16))
    assert result.path == tmp_path / "point.tif"
    import tifffile

    with tifffile.TiffFile(present(result.path)) as tif:
        np.testing.assert_array_equal(tif.pages[1].asarray(), np.full((4, 4), 15.0))
    assert (tmp_path / "snap.tif").exists()  # the snapshot was not replaced

    # the other order: a snapshot started during a capture leaves the capture alone
    loop._save_executor = type(loop._save_executor)(max_workers=1)
    request = loop.request_frame_capture(2, tmp_path / "second")
    loop.request_snapshot(tmp_path / "snap2", SnapshotFormat.TIFF, 1, overwrite=False)
    loop.step()  # 18
    loop.step()  # 20
    loop._save_executor.shutdown(wait=True)
    qapp.processEvents()
    assert (tmp_path / "snap2.tif").exists() and (tmp_path / "second.tif").exists()
    assert results[-1].request is request and not results[-1].error
    np.testing.assert_array_equal(results[-1].frame, np.full((4, 4), 19.0))
    loop.shutdown()


def test_no_camera_image_says_why_there_are_no_frames(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    loop, settings, shared = make_loop(monkeypatch, [np.zeros((4, 4), np.uint16)])
    settings.source = ""
    loop.step()
    assert present(loop._shown_message)[0] == "No Camera Selected"
    selected_image = present(shared.display_rgb.get())

    def unplugged(_key):
        raise ConnectionError("unplugged")

    settings.source = "COM9"
    monkeypatch.setattr(camera_handler, "create_camera", unplugged)
    loop.request_reconnect()
    loop.step()
    title, detail = present(loop._shown_message)
    assert title == "Can't Open Camera"  # never worked yet
    assert detail.startswith("unplugged\n")  # says why
    assert not np.array_equal(present(shared.display_rgb.get()), selected_image)

    patch_camera(monkeypatch, FakeCamera([np.zeros((4, 4), np.uint16)]))
    loop._next_connect_try = 0.0  # skip the retry pause
    loop.step()  # connects
    loop.camera.disconnect(quiet=True)  # e.g. the cable was pulled
    monkeypatch.setattr(camera_handler, "create_camera", unplugged)
    loop.step()
    assert present(loop._shown_message)[0] == "Camera Disconnected"
    loop.shutdown()


def test_frame_capture_is_cancelled_when_the_camera_changes(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    loop, _settings, _shared = make_loop(monkeypatch, [np.zeros((4, 4), np.uint16)])
    results: list[FrameCaptureResult] = []
    loop.signals.frame_capture_finished.connect(results.append)
    loop.request_frame_capture(5)
    loop.reset_display()
    qapp.processEvents()
    assert results[0].frame is None and "camera changed" in results[0].error
    loop.shutdown()


def test_untested_camera_types_warn_on_connect(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    qapp: QApplication,
):
    class UntestedCamera(FakeCamera):
        type_name = "untested test camera"
        tested_on_hardware = False

    patch_camera(monkeypatch, UntestedCamera([np.zeros((4, 4), np.uint16)]))
    handler = CameraHandler(AppSignals())
    assert handler.connect("COM9")
    assert "untested test camera support is untested" in capsys.readouterr().out
    handler.disconnect(quiet=True)


# --- Private helpers ---


def _beam(
    shape: tuple[int, int],
    center: tuple[float, float],
    diameters: tuple[float, float],
    angle_deg: float = 0,
) -> np.ndarray:
    y, x = np.mgrid[: shape[0], : shape[1]]
    c, s = np.cos(np.radians(angle_deg)), np.sin(np.radians(angle_deg))
    x, y = x - center[0], y - center[1]
    along, across = (x * c + y * s) / diameters[0], (y * c - x * s) / diameters[1]
    return (1000 * np.exp(-8 * (along**2 + across**2))).astype(np.float32)


def _fit_in_process(args: tuple[Any, ...]) -> FitResult | None:  # fit arguments
    """FitLoop._run without the worker process."""
    from src.analysis.fitting import fit_2d_gaussian

    return fit_2d_gaussian(*args)


def _fixed_result(result: FitResult, _job: FitJob) -> FitResult:
    return result


def _no_sleep(_seconds: float) -> None:
    return None


def test_control_changes_isolate_frames_and_cancel_averages(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication, tmp_path: Path
):
    from src.core.saving import SnapshotFormat

    class ControlledCamera(ExposureCamera):
        gain_unit = "dB"
        control_settling_frames = 1
        gain = 0.0

        def set_gain(self, value: float) -> None:
            self.gain = value

        def read(self):
            return np.full((6, 8), self.exposures[-1] + self.gain, np.uint16)

    camera = ControlledCamera()
    patch_camera(monkeypatch, camera)
    settings = Settings(
        source="COM9",
        exposure=12,
        gain=1,
        camera_average_frames=4,
        analysis_average_frames=3,
        metrics_average_frames=3,
        stability_enabled=True,
    )
    shared = SharedData()
    loop = AcquisitionLoop(settings, shared, AppSignals())
    results: list[FrameCaptureResult] = []
    loop.signals.frame_capture_finished.connect(results.append)
    loop.step()
    assert shared.analysis_frame.get() is None
    loop.step()
    np.testing.assert_array_equal(shared.analysis_frame.get(), 13)
    for name, value, expected in (("exposure", 15, 16), ("gain", 3, 18)):
        loop.request_snapshot(tmp_path / "mixed", SnapshotFormat.TIFF, 2, False)
        loop.request_frame_capture(2)
        loop.step()
        assert loop.averaging_capture
        setattr(settings, name, value)
        loop.step()
        assert shared.metrics_frame.get() is None
        loop.step()
        assert not loop.averaging_capture
        assert results.pop().error and loop.snapshot_info()[name] == value
        np.testing.assert_array_equal(shared.analysis_frame.get(), expected)
        np.testing.assert_array_equal(present(shared.metrics_frame.get())[1], expected)
    loop.shutdown()
    assert not (tmp_path / "mixed.tif").exists()


def test_a_new_connection_is_measured_with_the_restored_exposure(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    class ReconnectedCamera(ExposureCamera):
        control_settling_frames = 2

        def read(self):
            return np.full((6, 8), self.exposures[-1] if self.exposures else 99)

    camera = ReconnectedCamera()
    patch_camera(monkeypatch, camera)
    settings = Settings(source="COM9", wait_for_controls=True)
    shared = SharedData()
    loop = AcquisitionLoop(settings, shared, AppSignals())
    for _ in range(3):
        loop.step()  # its own exposure: the saved one is not restored yet
    assert shared.analysis_frame.get() is None and loop.power.peak is None
    settings.exposure = 12
    loop.controls_restored(camera)
    loop.step()
    loop.step()
    assert shared.analysis_frame.get() is None
    loop.step()
    np.testing.assert_array_equal(shared.analysis_frame.get(), 12)
    loop.shutdown()


def test_sizes_from_before_an_exposure_change_are_measured_again(qapp: QApplication):
    """Also if a sample taken before the change was still being measured then."""
    y, x = np.mgrid[:60, :80]
    small, large = (
        (1000 * np.exp(-8 * ((x - 40) ** 2 + (y - 30) ** 2) / d**2)).astype(np.float32)
        for d in (10, 20)
    )
    settings = Settings(show_d80_circle=True, d80_rate_hz=0.001)
    loop = MetricsLoop(settings, SharedData())
    before = present(loop._sample(small, state=1))["d80_px"]
    assert present(loop._sample(large, state=1))["d80_px"] == before  # not due yet
    assert present(loop._sample(large, state=2))["d80_px"] > 1.5 * before


def test_cameras_with_an_exposure_control_skip_the_frames_from_before():
    """Drivers queue frames: some with the old exposure arrive after a change."""
    from cameras.aravis.camera import AravisCamera
    from cameras.flir_pointgrey.camera import PointGreyCamera
    from cameras.generic.camera import GenericCamera
    from cameras.sdk_camera import SdkCamera

    for kind in (AravisCamera, PointGreyCamera, GenericCamera, SdkCamera):
        assert kind.control_settling_frames == 3


@pytest.mark.parametrize("hold_s", [60.0, 0.0])
def test_dragged_exposure_never_labels_frames_of_an_earlier_one(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication, hold_s: float
):
    class DelayedCamera(ExposureCamera):
        """Applies each exposure three frames late, like FLIR/Point Grey."""

        control_settling_frames = 3

        def __init__(self) -> None:
            super().__init__()
            self.pipeline = [0.0, 0.0, 0.0]

        def read(self):
            self.pipeline.append(self.exposures[-1])
            return np.full((6, 8), self.pipeline.pop(0), np.uint16)

    monkeypatch.setattr(config, "CAMERA_CONTROL_HOLD_S", hold_s)
    monkeypatch.setattr(config, "CAMERA_READ_AHEAD", False)
    patch_camera(monkeypatch, DelayedCamera())
    settings = Settings(source="COM9", exposure=10)
    shared = SharedData()
    loop = AcquisitionLoop(settings, shared, AppSignals())

    def measured_frames(steps: int, *, dragged: bool) -> int:
        count = 0
        for _ in range(steps):
            if dragged:
                settings.exposure = present(settings.exposure) + 1
            shared.analysis_frame.set(None)
            loop.step()
            frame = shared.analysis_frame.get()
            if frame is not None:
                count += 1
                np.testing.assert_array_equal(frame, loop.snapshot_info()["exposure"])
        return count

    # the image still updates while dragging, unless a camera is slower than the hold
    assert measured_frames(20, dragged=True) == (5 if hold_s else 0)
    assert measured_frames(8, dragged=False)
    np.testing.assert_array_equal(shared.analysis_frame.get(), settings.exposure)
    loop.shutdown()


def test_a_connection_is_measured_when_no_controls_are_restored(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    monkeypatch.setattr(config, "CAMERA_RESTORE_TIMEOUT_S", 0.0)
    patch_camera(monkeypatch, ExposureCamera([np.full((6, 8), 15, np.uint16)]))
    shared = SharedData()
    loop = AcquisitionLoop(
        Settings(source="COM9", wait_for_controls=True), shared, AppSignals()
    )
    loop.step()
    assert shared.analysis_frame.get() is not None
    loop.shutdown()


def test_capture_peak_includes_first_rolling_window_and_later_frames(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    frames = [np.full((6, 8), 14, np.uint16) for _ in range(5)]
    frames[0][2, 1] = 20
    frames[-1][3, 5] = 19
    loop, settings, _shared = make_loop(monkeypatch, frames)
    settings.rotation_deg = 90
    settings.camera_average_frames = 4
    results: list[FrameCaptureResult] = []
    loop.signals.frame_capture_finished.connect(results.append)
    for _ in range(3):
        loop.step()
    loop.request_frame_capture(2)
    loop.step()
    loop.step()
    loop.shutdown()
    qapp.processEvents()
    (result,) = results
    np.testing.assert_array_equal(result.raw_peak, np.rot90(np.max(frames, axis=0)))
    expected = (np.mean(frames[:4], axis=0) + np.mean(frames[1:], axis=0)) / 2
    np.testing.assert_array_equal(result.frame, np.rot90(expected))
    assert np.max(present(result.frame)) < 16


def test_fit_overlay_contains_drawing_errors(
    monkeypatch: pytest.MonkeyPatch,
    qapp: QApplication,
    caplog: pytest.LogCaptureFixture,
):
    import cv2

    loop, settings, shared = make_loop(monkeypatch, [])
    settings.fit_enabled = settings.show_fit = True
    image = np.zeros((64, 64, 3), np.uint8)
    fit: FitResult = (1, 32, 32, 20, 30, 0, 0, 0)
    shared.fit_result.set(fit)

    def fail(*args: object, **kwargs: object):
        raise cv2.error("drawing failed")

    with monkeypatch.context() as patch:
        patch.setattr(cv2, "polylines", fail)
        loop._overlays.draw_fit(image, fit, settings)
        loop._overlays.draw_fit(image, fit, settings)
    assert caplog.text.count("Couldn't draw the fit overlay") == 1
    assert shared.fit_result.get() == fit
    loop._overlays.draw_fit(image, fit, settings)
    assert image.any()
    # Without a clear beam the fit is implausible: no overlay and no warning.
    caplog.clear()
    blank = np.zeros_like(image)
    for implausible in (
        (1, 32, 32, 1e9, 30, 0, 0, 0),
        (1, float("nan"), 32, 20, 30, 0, 0, 0),
        (1, 32, 32, 0.1, 30, 0, 0, 0),
    ):
        loop._overlays.draw_fit(blank, implausible, settings)
    assert not blank.any()
    assert "fit overlay" not in caplog.text
    loop.shutdown()


def test_capture_average_preserves_dtype_and_signed_background():
    raw = np.arange(20, dtype=np.uint16).reshape(4, 5)
    for count in (1, 1000):
        average = acquisition.FrameAccumulator(count)
        for i in range(count):
            frame = raw + i
            assert average.add(frame, (), corrected=frame.astype(np.float32) - 510.25)
        result, corrected = average.finish()
        expected = raw.astype(np.float64) + (count - 1) / 2
        np.testing.assert_array_equal(result, expected)
        np.testing.assert_array_equal(corrected, expected - 510.25)
        assert result.dtype == (np.uint16 if count == 1 else np.float32)
        assert present(corrected).dtype == np.float32


@pytest.mark.parametrize("change", ["mirror", "disconnect", "scale", "rotation"])
@pytest.mark.smoke
def test_recording_stops_at_camera_boundary(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication, tmp_path: Path, change: str
):
    from src.core.saving import RecordingFormat

    monkeypatch.setattr(acquisition, "notify_saved", records([]))
    loop, settings, shared = make_loop(
        monkeypatch, [np.full((6, 6), 13, np.uint16)] * 3
    )
    loop.step()
    loop.recorder.start(
        tmp_path / "rec",
        RecordingFormat.RAW_TIFF,
        shared.power_scale.get(),
        30,
        signature=loop.recording_signature,
    )
    loop.step()
    if change == "mirror":
        settings.mirror = not settings.mirror
    elif change == "disconnect":
        loop.request_reconnect()
    elif change == "rotation":
        settings.rotation_deg = 180
    else:
        present(loop.camera.camera).full_scale = 21
    loop.step()
    assert not loop.recorder.is_recording
    loop.shutdown()
    assert loop.recorder.frames_written == 1


def test_reconnect_refuses_a_replacement_unit(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    handler = CameraHandler(AppSignals())
    first, other = FakeCamera(), FakeCamera()
    first.serial_number = "A"
    other.serial_number = "B"
    patch_camera(monkeypatch, first)
    assert handler.connect("COM9")
    handler.disconnect(unexpected=True)
    patch_camera(monkeypatch, other)
    assert not handler.connect("COM9")
    assert other.closed and not handler.connected


def test_noise_that_hides_the_beam_size_asks_for_a_smaller_roi(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    from src.core.metrics_loop import measure_beam_sizes

    y, x = np.mgrid[:400, :400] - 200
    noise = np.random.default_rng(1).normal(20, 1, x.shape)
    beam = (15 * np.exp(-8 * (x * x + y * y) / 20**2) + noise).astype(np.float32)
    wanted = frozenset(("d4s_average", "d80"))
    sizes = measure_beam_sizes(beam, wanted, None, (0, 0))
    assert sizes["d4s_peak_noise"] == pytest.approx(15, abs=3)
    assert sizes["d4s_hidden"] and sizes["d80_hidden"]
    assert "d4s_average_px" not in sizes and "d80_px" not in sizes
    # following the advice gives a value, and no advice to enlarge the ROI again
    small = measure_beam_sizes(beam[180:220, 180:220], wanted, None, (180, 180))
    assert small["d4s_average_px"] == pytest.approx(20, rel=0.25)
    empty = measure_beam_sizes(noise.astype(np.float32), wanted, None, (0, 0))
    assert not {"d4s_hidden", "d80_hidden"} & empty.keys()  # no beam: no advice

    loop, _, shared = make_loop(monkeypatch, [np.full((8, 10), 20, np.uint16)] * 2)
    try:
        loop.step()
        loop.step()
        shared.beam_sizes.set(sizes)
        flags = loop.quality_flags()
        assert "smaller ROI" in str(flags["D4σ"]) and "smaller ROI" in str(flags["D80"])
        shared.beam_sizes.set({"d4s_truncated": 1.0, "d4s_peak_noise": 12.0})
        assert "average frames" in str(loop.quality_flags()["D4σ"])
        shared.beam_sizes.set({"d4s_truncated": 1.0, "d4s_peak_noise": 90.0})
        assert "— enlarge ROI" in str(loop.quality_flags()["D4σ"])
    finally:
        loop.shutdown()


def test_quality_flags_are_method_specific(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    import time

    loop, settings, shared = make_loop(
        monkeypatch, [np.full((8, 10), 20, np.uint16)] * 2
    )
    try:
        loop.step()
        loop.step()
        settings.fit_enabled = True
        settings.pixel_size_um = None
        assert "No recent fit" in str(loop.quality_flags()["Gaussian"])
        fit = (1.0, 3.0, 4.0, 10.0, 20.0, 0.0, 0.0, 0.9)
        shared.fit_result.set(fit)
        shared.fit_result_time.set(time.time())
        shared.fit_limit_result.set((fit, ("diameter",)))
        shared.beam_sizes.set({"d4s_truncated": 1.0})
        flags = loop.quality_flags()
        assert "100%" in str(flags["General"])
        assert "Pixel size" not in str(flags)  # pixels are a valid unit
        assert "Fit error" in str(flags["Gaussian"]) and "limits" in str(
            flags["Gaussian"]
        )
        assert "ROI edge" in str(flags["Gaussian"])
        assert "D4σ" in flags and "D80" not in flags
        assert loop.snapshot_info()["quality_flags"] == flags
        settings.fit_enabled = False
        assert "Gaussian" not in loop.quality_flags()
    finally:
        loop.shutdown()


def test_level_histogram_counts_pixels_between_0_and_100_percent():
    scale = PowerScale(0, 255)
    counts = level_histogram(np.arange(256, dtype=np.uint8), scale, False)
    assert len(counts) == config.POWER_HISTOGRAM_BINS
    assert set(counts) == {2}  # 8 bit: no gaps or spikes between the levels
    pixels = np.array([-20, 0, 127, 300, np.nan], np.float32)
    counts = level_histogram(pixels, scale, True)
    assert (counts[0], counts[63], counts[-1], sum(counts)) == (2, 1, 1, 4)


def test_peak_blur_moves_the_peak_position_but_not_the_maximum():
    settings = Settings(peak_blur_px=2.0)
    frame = np.zeros((40, 50), np.float32)
    frame[10:17, 20:27] = 50  # the beam, centered on (23, 13)
    frame[30, 5] = 80  # a hot pixel
    sample = present(MetricsLoop(settings, SharedData())._sample(frame))
    assert (sample["peak_x_px"], sample["peak_y_px"]) == (23, 39 - 13)
    settings.peak_blur_px = 0.0
    unblurred = present(MetricsLoop(settings, SharedData())._sample(frame))
    assert (unblurred["peak_x_px"], unblurred["peak_y_px"]) == (5, 39 - 30)
    assert sample["max"] == unblurred["max"]


def test_centroid_projections_preserve_offset_and_noise():
    metrics = MetricsLoop(Settings(use_roi=True, roi_rect=(7, 5, 64, 43)), SharedData())
    y, x = np.indices((55, 78))
    beam = 100 * np.exp(-((x - 29.1) ** 2 + (y - 23.4) ** 2) / 75)
    for noise in (0, 5):
        frame = (beam + np.random.default_rng(42).normal(0, noise, beam.shape)).astype(
            np.float32
        )
        sample = present(metrics._sample(frame))
        roi = frame[5:48, 7:71]
        weights = np.maximum(roi - np.median(roi), 0)
        for key, grid in (("centroid_x_px", x), ("centroid_y_px", y)):
            offset = grid[5, 7]
            expected = (
                weights * (grid[5:48, 7:71] - offset)
            ).sum() / weights.sum() + offset
            if key == "centroid_y_px":  # y counts up from the bottom row
                expected = beam.shape[0] - 1 - expected
            assert sample[key] == pytest.approx(expected, abs=1e-10)


def test_snapshot_quality_keeps_early_clipping(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, qapp: QApplication
):
    import json

    import tifffile
    from src.core.saving import SnapshotFormat

    frames = [np.full((8, 8), value, np.uint16) for value in (12, 20, 12, 12)]
    loop, settings, _ = make_loop(monkeypatch, frames)
    settings.camera_average_frames = 2
    try:
        loop.step()
        loop.request_snapshot(
            tmp_path / "clip", SnapshotFormat.TIFF, frames=3, overwrite=False
        )
        loop.step()
        loop.step()
        assert "100%" in str(loop.quality_flags())
        loop.step()
        assert "100%" not in str(loop.quality_flags())
    finally:
        loop.shutdown()
    with tifffile.TiffFile(tmp_path / "clip.tif") as tif:
        info = json.loads(tif.pages.first.description)["camaconda_snapshot"]
        assert "100%" in str(info["quality_flags"]["General"])
        assert tif.pages[1].asarray().max() < 20


@pytest.mark.parametrize("change", ["shape", "state", "correction", "peak"])
def test_capture_cancels_without_partial_results(change: str):
    raw = np.ones((3, 4), np.uint16)
    average = acquisition.FrameAccumulator(2)
    assert average.add(raw, (1,), corrected=raw, peak_input=raw)
    assert not average.complete
    assert not average.add(
        raw[:1] if change == "shape" else raw,
        (2,) if change == "state" else (1,),
        corrected=None if change == "correction" else raw,
        peak_input=raw[:1] if change == "peak" else raw,
    )
    assert average.cancelled and average.peak is None and average.corrected is None
    with pytest.raises(ValueError):
        average.finish()


def test_background_starts_its_own_rolling_mean(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, qapp: QApplication
):
    monkeypatch.setattr(config, "CAMERA_DATA_DIR", tmp_path)
    loop, settings, _ = make_loop(
        monkeypatch, [np.full((4, 4), value, np.uint16) for value in (20, 10, 13)]
    )
    settings.camera_average_frames = 2
    loop.step()
    request = present(loop.request_background(float("inf")))
    loop.step()
    request.until = 0
    loop.step()
    loop.shutdown()
    saved = present(read_background(request.camera))
    # Only the two post-request means (10 and 11.5) contribute.
    np.testing.assert_array_equal(saved[0], np.full((4, 4), 10.75, np.float32))


@pytest.mark.parametrize("change", ["shape", "averaging", "pixels", "correction"])
def test_incompatible_capture_cancels_all_outputs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, qapp: QApplication, change: str
):
    from src.core.saving import SnapshotFormat

    monkeypatch.setattr(config, "CAMERA_DATA_DIR", tmp_path)
    frames = [np.full((8, 8), 12, np.uint16)] * 2
    frames.append(np.full((8, 9 if change == "shape" else 8), 14, np.uint16))
    loop, settings, _ = make_loop(monkeypatch, frames)
    loop.step()
    backgrounds: list[tuple[object, ...]] = []
    differences: list[tuple[object, ...]] = []
    measurements: list[tuple[object, ...]] = []
    finished: list[tuple[object, ...]] = []
    loop.signals.background_finished.connect(records(backgrounds))
    loop.signals.diff_reference_finished.connect(records(differences))
    loop.signals.frame_capture_finished.connect(records(measurements))
    loop.signals.action_finished.connect(records(finished))
    if change == "correction":
        present(loop.camera.camera).dead_pixels = ((2, 2),)
    request = present(loop.request_background(float("inf")))
    loop.request_snapshot(tmp_path / "snap", SnapshotFormat.TIFF, 2, False)
    loop.request_frame_capture(2, tmp_path / "point")
    assert loop.request_diff_reference(2)
    loop.step()
    if change == "averaging":
        settings.camera_average_frames = 2
    elif change == "pixels":
        present(loop.camera.camera).dead_pixels = ((3, 3),)
    elif change == "correction":
        settings.correct_dead_pixels = False
    request.until = 0
    loop.step()
    loop.shutdown()
    assert backgrounds == [(request, False)]
    assert differences[0][0] is None and differences[0][1]
    result = measurements[0][0]
    assert (
        isinstance(result, acquisition.FrameCaptureResult)
        and result.error
        and result.frame is None
    )
    assert ("snapshot",) in finished
    assert not list(tmp_path.rglob("*.tif*"))


def test_roi_change_discards_queued_completed_and_inflight_fits(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication, tmp_path: Path
):
    import json

    import tifffile
    from src.core.saving import SnapshotFormat

    loop, settings, shared = make_loop(
        monkeypatch, [np.full((80, 120), 12, np.uint16)] * 4
    )
    settings.fit_enabled = True
    settings.roi_rect = (10, 20, 40, 40)
    loop.step()
    old = present(shared.fit_job.get())
    result = (10.0, 30.0, 40.0, 12.0, 16.0, 0.0, 1.0, 0.01)
    shared.fit_result.set(result)
    shared.fit_result_time.set(time.time() - config.METRICS_FIT_FRESHNESS_S - 1)
    assert "fit" not in loop.snapshot_info()
    shared.fit_result_time.set(time.time())
    assert "fit" in loop.snapshot_info()
    loop.request_snapshot(tmp_path / "new", SnapshotFormat.RAW_TIFF, 1, False)
    settings.roi_rect = (70, 20, 40, 40)
    loop.step()
    assert shared.fit_result.get() is None
    assert present(shared.fit_job.get()).x0 != old.x0
    worker = FitLoop(settings, shared)

    def change_during_fit(_job: FitJob) -> FitResult:
        settings.roi_rect = (1, 1, 3, 3)
        loop.step()
        return result

    monkeypatch.setattr(worker, "fit", change_during_fit)
    worker.step()
    assert shared.fit_result.get() is None and shared.fit_job.get() is None
    loop.shutdown()
    with tifffile.TiffFile(tmp_path / "new.tif") as tif:
        info = json.loads(tif.pages.first.description)["camaconda_snapshot"]
        assert info["roi_rect"] == [70, 20, 40, 40] and "fit" not in info


def test_an_error_of_every_fit_is_logged_once(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    settings, shared = Settings(), SharedData()
    settings.fit_enabled = True
    fitter = FitLoop(settings, shared)
    errors = [ValueError("a"), ValueError("a"), KeyError("b"), None, KeyError("b")]
    remaining = iter(errors)

    def fit(_job: object) -> None:
        error = next(remaining)
        if error is not None:
            raise error

    monkeypatch.setattr(fitter, "fit", fit)
    monkeypatch.setattr(
        shared.fit_job, "swap", returns(types.SimpleNamespace(epoch=-1))
    )
    for _ in errors:
        fitter.step()
    assert [record.exc_info[1] for record in caplog.records if record.exc_info] == [
        errors[0],
        errors[2],
        errors[4],  # again after a fit that worked
    ]


def test_hidden_raw_recording_skips_coloring_and_overlays(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication, tmp_path: Path
):
    from unittest.mock import Mock

    from src.core.saving import RecordingFormat

    loop, settings, shared = make_loop(
        monkeypatch, [np.full((8, 8), 15, np.uint16)] * 3
    )
    settings.image_shown = False
    loop.step()
    color = Mock(side_effect=AssertionError("unexpected coloring"))
    monkeypatch.setattr(acquisition, "apply_colormap", color)
    loop.recorder.start(
        tmp_path / "raw", RecordingFormat.RAW_TIFF, shared.power_scale.get(), 30
    )
    loop.step()
    loop.shutdown()
    assert loop.recorder.frames_written == 1
    color.assert_not_called()


def test_dead_pixel_change_clears_rolling_history(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    raw = np.full((16, 16), 10, np.uint16)
    raw[4, 4] = 18
    loop, settings, shared = make_loop(monkeypatch, [raw] * 3)
    settings.camera_average_frames = 3
    loop.step()
    present(loop.camera.camera).dead_pixels = ((4, 4),)
    loop.step()
    assert present(shared.analysis_frame.get())[4, 4] == 10
    settings.correct_dead_pixels = False
    loop.step()
    assert present(shared.analysis_frame.get())[4, 4] == 18
    loop.shutdown()


def test_max_framerate_limits_live_frames_and_can_be_changed(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    from unittest.mock import Mock

    frames = [np.full((8, 8), value, np.uint16) for value in (12, 13, 14, 15)]
    loop, settings, shared = make_loop(monkeypatch, frames)
    monkeypatch.setattr(FakeCamera, "read_ahead", True)
    settings.camera_max_fps = 1
    clock = Mock(wraps=time)
    clock.sleep = Mock()
    for module in (acquisition, frame_timing):
        monkeypatch.setattr(module, "time", clock)
    try:
        clock.perf_counter.return_value = 10.0
        loop.step()
        assert present(shared.analysis_frame.get())[0, 0] == 12

        assert loop.camera._read_ahead is None
        clock.sleep.reset_mock()
        clock.perf_counter.return_value = 10.5
        loop.step()
        clock.sleep.assert_called_once()
        assert 0 < clock.sleep.call_args.args[0] < 0.5
        assert present(shared.analysis_frame.get())[0, 0] == 12

        # A normal read can finish slightly after the scheduled one-second wait.
        clock.perf_counter.return_value = 11.01
        assert "No recent frame" not in str(loop.quality_flags())
        loop.step()
        assert present(shared.analysis_frame.get())[0, 0] == 13
        assert loop.fps == pytest.approx(1 / 1.01)
        assert "Max framerate (1 FPS)" in loop.fps_limit
        assert loop.camera.read_failures == loop._interruptions == 0

        settings.camera_max_fps = 10
        clock.perf_counter.return_value = 11.12
        loop.step()
        assert present(shared.analysis_frame.get())[0, 0] == 14

        settings.camera_max_fps = 0
        loop.step()
        assert present(shared.analysis_frame.get())[0, 0] == 15
        assert "Max framerate" not in loop.fps_limit
        clock.perf_counter.return_value = 12.2
        assert "No recent frame" in str(loop.quality_flags())
    finally:
        loop.shutdown()


def test_resumed_fps_excludes_minimized_pause(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    from unittest.mock import Mock

    loop, settings, _ = make_loop(monkeypatch, [np.full((8, 8), 12, np.uint16)] * 6)
    clock = Mock(wraps=time)
    for module in (acquisition, frame_timing):
        monkeypatch.setattr(module, "time", clock)
    monkeypatch.setattr(config, "FPS_AVERAGING_FRAMES", 3)
    for offset in (0, 60):
        for i in range(3):
            clock.perf_counter.return_value = offset + i / 30
            loop.step()
        assert loop.fps == pytest.approx(30)
        settings.window_minimized = True
        loop.step()
        settings.window_minimized = False
    loop.shutdown()


@pytest.mark.parametrize(
    "bad", [np.zeros((2, 2, 3)), np.empty((0, 3)), np.zeros((2, 2), complex)]
)
def test_bad_format_counts_as_read_failure(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication, bad: np.ndarray
):
    valid = np.ones((3, 4), np.uint16)
    patch_camera(monkeypatch, FakeCamera([bad, valid]))
    handler = CameraHandler(AppSignals())
    assert handler.connect("test")
    try:
        assert handler.read() is None
        assert handler.read_failures == 1
        assert handler.read() is valid
    finally:
        handler.disconnect()


def test_run_never_partially_reuses_an_older_fit():
    run = StabilityRun()
    run.start(0, every_s=1)
    run.add(run.start_time, {"max": 1})
    run.add(
        run.start_time + 0.5, {"fit_d_short_px": 5, "fit_d_long_px": 9, "fit_d_px": 7}
    )
    run.add(run.start_time + 1, {"max": 2})
    for key in ("fit_d_short_px", "fit_d_long_px", "fit_d_px"):
        assert np.isnan(run.series([key])[key][-1])


def test_live_average_budget_includes_camera_and_float_histories():
    assert acquisition.averaging_bytes(
        100, np.dtype("uint16"), (10, 5, 2), corrected=False
    ) == 100 * (20 + 4 + 20 + 8 + 8 + 8)


def test_metrics_use_fit_frame_time_instead_of_completion_time(
    monkeypatch: pytest.MonkeyPatch,
):
    from unittest.mock import Mock

    clock = Mock(wraps=time)
    clock.time.return_value = 100.0
    clock.sleep = Mock()
    monkeypatch.setattr(metrics_loop, "time", clock)
    settings = Settings(metrics_enabled=True, fit_enabled=True)
    shared = SharedData()
    metrics = MetricsLoop(settings, shared)
    frame = np.ones((20, 20))
    shared.fit_result.set((1, 9.5, 9.5, 10, 5, 0, 0, 0))
    shared.fit_result_time.set(100.0)
    shared.fit_source.set((7, 9.8))
    shared.metrics_frame.set((9.9, frame, {"sequence": 7}))
    metrics.step()
    assert "fit_sequence" not in present(shared.latest_metrics.get())  # warm-up
    clock.time.return_value = 101.0
    shared.fit_result_time.set(101.0)
    shared.metrics_frame.set((10, frame, {"sequence": 8}))
    metrics.step()
    sample = present(shared.latest_metrics.get())
    assert sample["fit_sequence"] == 7 and sample["fit_age"] == pytest.approx(0.2)
    shared.metrics_frame.set((12, frame, {"sequence": 10}))
    metrics.step()
    assert "fit_d_px" not in present(shared.latest_metrics.get())


def test_recording_warns_about_lost_frames(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    qapp: QApplication,
    caplog: pytest.LogCaptureFixture,
):
    from src.core.saving import RecordingFormat

    frames = [np.full((8, 8), i, dtype=np.uint16) for i in range(8)]
    loop, _, shared = make_loop(monkeypatch, frames)
    count = 3
    timing = type(loop.timing)
    monkeypatch.setattr(timing, "missing_frames", property(lambda _self: count))

    def record(name: str, lost: int) -> list[str]:
        nonlocal count
        caplog.clear()
        path = loop.recorder.start(
            tmp_path / name, RecordingFormat.RAW_TIFF, shared.power_scale.get(), 30
        )
        loop.step()
        count += lost
        loop.step()
        loop.recorder.stop()
        assert path.is_file()
        return [r.message for r in caplog.records if r.levelname == "WARNING"]

    loop.step()  # connects
    assert record("complete", 0) == []  # the 3 before it do not count
    (message,) = record("gap", 2)
    assert "about 2 from the camera did not arrive" in message
    assert record("complete again", 0) == []

    loop.recorder.frames_dropped = 4
    loop._on_recording_finished(tmp_path / "gone.tif")
    assert "4 were not saved" in caplog.records[-1].message
    loop.shutdown()


def test_failed_replacement_does_not_link_to_the_old_recording(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, qapp: QApplication
):
    loop, _, _ = make_loop(monkeypatch, [])
    links: list[str] = []
    loop.signals.print_html.connect(links.append)
    path = tmp_path / "old.tif"
    path.write_bytes(b"old")
    loop.recorder.frames_written = 2
    loop.recorder.error = "could not finalize"
    loop._on_recording_finished(path)
    loop.shutdown()
    assert links == []
