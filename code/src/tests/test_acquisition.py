import time
import types

import config
import numpy as np
import pytest
from cameras import Camera
from src.analysis.processing import ColormapMode
from src.core import acquisition
from src.core.acquisition import AcquisitionLoop, CameraHandler, FitLoop, MetricsLoop
from src.core.state import AppSignals, FitJob, Settings, SharedData


class FakeCamera(Camera):
    zero_level = 10.0
    full_scale = 20.0
    wait_after_open_s = 0.0

    def __init__(self, frames=(), connected=True):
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


def patch_camera(monkeypatch, camera):
    monkeypatch.setattr(acquisition, "create_camera", lambda key: camera)


def test_handler_reports_failed_connection_once(monkeypatch, capsys, qapp):
    camera = FakeCamera(connected=False)
    patch_camera(monkeypatch, camera)
    handler = CameraHandler(AppSignals())
    assert not handler.connect("COM9")
    assert not handler.connect("COM9")
    assert camera.closed
    assert capsys.readouterr().out.count("Can't connect") == 1


@pytest.mark.parametrize("full_scale", [10, 9, float("nan"), float("inf")])
def test_handler_rejects_invalid_camera_power_scale(
    monkeypatch, capsys, qapp, full_scale
):
    camera = FakeCamera()
    camera.full_scale = full_scale
    patch_camera(monkeypatch, camera)
    handler = CameraHandler(AppSignals())
    assert not handler.connect("COM9")
    assert camera.closed
    assert "Invalid camera power scale" in capsys.readouterr().out


def test_handler_reconnects_when_frames_stop(monkeypatch, qapp):
    camera = FakeCamera()  # "connected" but never sends a frame
    camera.warn_after_no_frames_s = camera.reconnect_after_no_frames_s = 0.0
    patch_camera(monkeypatch, camera)
    signals = AppSignals()
    lost = []
    signals.connection_lost.connect(lost.append)
    handler = CameraHandler(signals)
    assert handler.connect("COM9")
    handler.disconnect()
    assert lost == []
    assert handler.connect("COM9")
    assert handler.read() is None  # starts the timer
    handler._read_failure_start -= 1.0
    assert handler.read() is None
    assert not handler.connected
    assert lost == ["COM9"]


def make_loop(monkeypatch, frames):
    patch_camera(monkeypatch, FakeCamera(frames))
    settings = Settings(source="COM9")
    shared = SharedData()
    loop = AcquisitionLoop(settings, shared, AppSignals())
    return loop, settings, shared


def test_loop_produces_display_and_analysis_frames(monkeypatch, qapp):
    frames = [np.full((8, 10), 15 + i, np.uint16) for i in range(3)]
    loop, settings, shared = make_loop(monkeypatch, frames)
    settings.rotation_deg = 90
    loop.step()  # connects
    loop.step()
    assert shared.display_rgb.get().shape == (10, 8, 3)  # rotated
    assert shared.analysis_frame.get().shape == (10, 8)
    assert shared.power_scale.get().full_scale == 20.0
    loop.shutdown()


@pytest.mark.parametrize(
    ("mode", "gained_colors"),
    [
        (ColormapMode.ABSOLUTE, [0, 102, 204, 255]),
        (ColormapMode.RELATIVE, [0, 170, 255, 255]),
    ],
)
def test_digital_gain_changes_colors_but_not_measurements(
    monkeypatch, qapp, mode, gained_colors
):
    from dataclasses import replace

    frame = np.array([[10, 12, 14, 16]], dtype=np.uint16)
    loop, settings, shared = make_loop(monkeypatch, [frame, frame])
    settings.colormap_mode = mode
    settings.colormap = "Gray"
    loop.step()
    original_colors = shared.display_rgb.get().copy()
    original_status = loop._last_status
    assert original_status is not None

    settings.digital_gain = 2.0
    loop._last_status_time = float("-inf")
    loop.step()
    colors = shared.display_rgb.get()
    assert not np.array_equal(colors, original_colors)
    np.testing.assert_array_equal(colors[0, :, 0], gained_colors)
    np.testing.assert_array_equal(shared.analysis_frame.get(), frame)
    status = loop._last_status
    assert status is not None
    changed_limits = status.colormap_limits_percent
    assert changed_limits != original_status.colormap_limits_percent
    assert status == replace(original_status, colormap_limits_percent=changed_limits)
    loop.shutdown()


def test_loop_reports_power_peak(monkeypatch, capsys, qapp):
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


def test_fit_intensity_limits_in_percent_become_counts(monkeypatch, qapp):
    from src.analysis.processing import PowerScale

    loop, settings, shared = make_loop(monkeypatch, [])
    shared.power_scale.set(PowerScale(100.0, 1100.0))  # span 1000 counts
    settings.fit_intensity_bounds = ((10.0, None), (None, 5.0), (50.0, 60.0))
    assert loop._fit_intensity_bounds_counts() == settings.fit_intensity_bounds
    settings.fit_intensity_unit = "%"
    amplitude, offset, peak = loop._fit_intensity_bounds_counts()
    assert amplitude == (100.0, None)  # a height: only the span
    assert offset == (None, 150.0) and peak == (600.0, 700.0)  # levels: + zero level
    shared.background_subtracted.set(True)  # the zero is already removed
    assert loop._fit_intensity_bounds_counts()[2] == (500.0, 600.0)
    loop.shutdown()


def test_power_episodes_merge_short_dips_and_keep_their_limit(
    monkeypatch, capsys, qapp
):
    loop, _settings, _shared = make_loop(monkeypatch, [])
    clock = [0.0]
    monkeypatch.setattr(
        acquisition,
        "time",
        types.SimpleNamespace(
            time=lambda: clock[0], perf_counter=time.perf_counter,
            monotonic=time.monotonic, sleep=time.sleep,
        ),
    )  # fmt: skip

    def frame(percent, limit, at):
        clock[0] = at
        loop._track_power(percent, limit)

    frame(60, 56, 0.0)
    frame(55, 56, 0.1)  # brief dip
    frame(58, 56, 0.2)
    frame(50, 56, 1.0)
    frame(50, 56, 1.0 + config.BANNER_HOLD_S)
    out = capsys.readouterr().out
    assert out.count("Power above 56 %") == 1
    assert "above 56 % for 1.0 s, highest: 60.0 %" in out
    frame(70, 56, 10.0)
    frame(70, 88, 11.0)  # the limit moved above the power: report with the old one
    out = capsys.readouterr().out
    assert "above 56 % for 1.0 s, highest: 70.0 %" in out and "88" not in out
    loop.shutdown()


def test_background_missing_switches_subtraction_off(monkeypatch, tmp_path, qapp):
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
    monkeypatch, tmp_path, qapp, two_photon, expected_preview
):
    from src.core.saving import SnapshotFormat

    loop, settings, _shared = make_loop(
        monkeypatch, [np.full((4, 4), 10.625, np.float32)] * 4
    )
    settings.colormap = "Gray"
    settings.colormap_mode = ColormapMode.ABSOLUTE
    settings.digital_gain = 4.0
    settings.two_photon_correction = two_photon
    loop.step()
    loop.request_snapshot(
        tmp_path / "snap", SnapshotFormat.TIFF, frames=2, overwrite=False
    )
    loop.step()
    loop.step()
    loop._save_executor.shutdown(wait=True)
    import tifffile

    with tifffile.TiffFile(tmp_path / "snap.tif") as tif:
        assert "camera" in tif.pages[0].description
        assert '"digital_gain": 4.0' in tif.pages[0].description
        assert (
            f'"two_photon_correction": {str(two_photon).lower()}'
            in tif.pages[0].description
        )
        assert np.all(tif.pages[0].asarray() == expected_preview)
        np.testing.assert_array_equal(tif.pages[1].asarray(), np.full((4, 4), 10.625))
    loop.shutdown()


def test_dead_pixels_are_corrected(monkeypatch, qapp):
    monkeypatch.setattr(config, "STATUS_UPDATE_PERIOD_S", 0)
    frame = np.full((6, 6), 15, np.uint16)
    hot_frame = frame.copy()
    hot_frame[2, 3] = 30
    loop, _settings, shared = make_loop(monkeypatch, [frame, hot_frame])
    alerts = []
    loop.signals.power_saturated.connect(alerts.append)
    loop.step()
    loop.camera.camera.dead_pixels = ((2, 3),)
    loop.step()
    assert shared.analysis_frame.get()[2, 3] == 15
    assert alerts == [200]
    assert loop._last_status.max_percent == 200
    loop.shutdown()


def test_background_duration(monkeypatch, tmp_path, qapp):
    monkeypatch.setattr(config, "CAMERA_DATA_DIR", tmp_path)
    loop, _settings, _shared = make_loop(
        monkeypatch, [np.full((4, 4), 15, np.uint16)] * 5
    )
    loop.step()
    results = []
    loop.signals.background_finished.connect(
        lambda request, saved: results.append((request, saved))
    )
    request = loop.request_background(0.0)  # 0 s: one frame is enough
    assert request is not None
    loop.step()
    loop._save_executor.shutdown(wait=True)
    qapp.processEvents()
    assert results == [(request, True)]
    assert acquisition.background_path(request.camera).exists()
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
    assert (sample["peak_x_px"], sample["peak_y_px"]) == (3, 6)
    assert (sample["fit_x_px"], sample["fit_y_px"]) == (3.25, 6.5)
    assert (sample["fit_d_short_px"], sample["fit_d_long_px"]) == (3, 4)
    assert sample["fit_error_percent"] == 1.0
    assert np.isnan(sample["fit_x_um"])
    shared.fit_result_time.set(time.time() - config.METRICS_FIT_FRESHNESS_S - 1)
    sample = loop._sample(frame)
    assert "fit_x_px" not in sample and "fit_y_px" not in sample
    assert (sample["peak_x_px"], sample["peak_y_px"]) == (3, 6)


def test_symmetric_worker_fit_stays_circular_with_uneven_downsampling(monkeypatch):
    from src.analysis.fitting import fit_2d_gaussian

    monkeypatch.setattr(config, "FIT_MAX_DIMENSION_PX", 50)
    y, x = np.mgrid[:107, :181]
    image = 3 + 80 * np.exp(-8 * ((x - 93) ** 2 + (y - 48) ** 2) / 52**2)
    loop = FitLoop(Settings(), SharedData())
    monkeypatch.setattr(loop, "_run", lambda args: fit_2d_gaussian(*args))
    result = loop._fit(FitJob(0, image, symmetric=True))
    assert result[1:3] == pytest.approx((93, 48), abs=0.2)
    assert result[3] == result[4] == pytest.approx(52, rel=0.02)
    assert result[5] == 0


def test_fit_limits_follow_the_job_that_produced_the_result(monkeypatch):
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
        monkeypatch.setattr(loop, "_fit", lambda _, result=result: result)
        loop.step()
        assert shared.fit_result.get() is result
        assert shared.fit_limit_result.get() == (result, reasons)


def test_fit_width_job_distinguishes_roi_and_micrometer_caps(
    qapp, monkeypatch: pytest.MonkeyPatch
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
    acquisition = AcquisitionLoop(settings, shared, AppSignals())
    loop = FitLoop(settings, shared)
    acquisition._submit_fit_job(np.zeros((100, 100)))
    job = shared.fit_job.get()
    assert job.diameter_bounds_px == ((10, 40), (10, 55))

    def fit_in_bounds(_job: FitJob) -> tuple[float, ...]:
        return (1, 33, 35, 39.8, 54.9, 0, 0, 0)

    monkeypatch.setattr(loop, "_fit", fit_in_bounds)
    loop.step()
    assert shared.fit_limit_result.get()[1] == ("ROI width", "max width [µm]")
    settings.pixel_size_um = None
    acquisition._last_fit_submit = float("-inf")
    acquisition._submit_fit_job(np.zeros((100, 100)))
    assert shared.fit_job.get().diameter_bounds_px == ((None, 40), (None, 70))
    acquisition.shutdown()


def test_roi_and_custom_constraints_reach_the_fitter(monkeypatch, qapp):
    from src.analysis.fitting import fit_2d_gaussian

    y, x = np.mgrid[:147, :211]
    frame = 4 + 400 * np.exp(-8 * (((x - 136) / 74) ** 2 + ((y - 74) / 48) ** 2))
    settings = Settings(fit_enabled=True, roi_rect=(63, 38, 56, 70))
    shared = SharedData()
    acquisition = AcquisitionLoop(settings, shared, AppSignals())
    fitter = FitLoop(settings, shared)
    monkeypatch.setattr(fitter, "_run", lambda args: fit_2d_gaussian(*args))

    def fit():
        acquisition._last_fit_submit = float("-inf")
        acquisition._submit_fit_job(frame)
        return fitter._fit(shared.fit_job.swap(None))

    assert fit()[1:5] == pytest.approx((136, 74, 74, 48), abs=0.02)
    settings.fit_center_outside_roi = False
    assert fit()[1] <= 118.5
    settings.fit_center_outside_roi = True
    settings.fit_width_larger_than_roi = False
    assert fit()[3] <= 56

    monkeypatch.setattr(config, "FIT_MAX_DIMENSION_PX", 70)
    settings.use_roi = False
    settings.fit_width_limits_px = (52, 60)
    assert sorted(fit()[3:5]) == pytest.approx((52, 60), abs=0.02)
    settings.fit_width_limits_px = (60, 60)
    assert fit()[3:5] == pytest.approx((60, 60))
    settings.fit_width_limits_px = (60, 52)
    assert fit() is None
    acquisition.shutdown()


def test_model_free_sizes_are_sampled_from_roi_without_fit(monkeypatch):
    monkeypatch.setattr(config, "METRICS_COLLECT_PERIOD_S", 0)
    settings = Settings(
        use_roi=True,
        roi_rect=(2, 2, 81, 81),
        metrics_enabled=True,
        size_plots=frozenset(("d4s_average", "d80")),
        pixel_size_um=2,
        metrics_history_s=0,  # store every sample (they come within milliseconds)
    )
    rows, columns = np.ogrid[-42:43, -42:43]
    frame = np.exp(-(rows**2 + columns**2) / 128) + 12
    frame[0, 0] = 1e6
    shared = SharedData()
    shared.metrics_frame.set((time.perf_counter(), frame))
    loop = MetricsLoop(settings, shared)
    loop.step()
    values = shared.latest_metrics.get()
    assert values["d80_px"] == pytest.approx(16 * np.sqrt(2 * np.log(5)), abs=0.35)
    assert values["d80_um"] == pytest.approx(2 * values["d80_px"])
    assert values["d4s_major_px"] == pytest.approx(32, abs=0.1)
    assert "fit_d_short_px" not in values
    assert shared.metrics_series.get()["d80_px"][-1] == values["d80_px"]

    elliptical = np.exp(-(rows**2 / 72 + columns**2 / 128)) + 12
    shared.metrics_frame.set((time.perf_counter(), elliptical))
    loop.step()
    values = shared.latest_metrics.get()
    assert values["d4s_average_px"] == pytest.approx(28, abs=0.1)
    assert values["d4s_average_um"] == pytest.approx(56, abs=0.2)
    assert shared.metrics_series.get()["d4s_average_px"][-1] == values["d4s_average_px"]


def test_metrics_history_keeps_samples_and_breaks_line_after_minimized_pause(
    monkeypatch,
):
    monkeypatch.setattr(acquisition.time, "sleep", lambda _: None)
    settings = Settings(metrics_enabled=True)
    shared = SharedData()
    loop = MetricsLoop(settings, shared)
    frame = np.ones((4, 4))
    shared.metrics_frame.set((10.0, frame))
    loop.step()
    before = shared.metrics_series.get()
    assert before["max"].tolist() == [100]
    loop.step()  # camera still has the same frame
    assert shared.metrics_series.get() is before

    settings.window_minimized = True
    settings.logging_enabled = True
    shared.metrics_frame.set((10.2, frame * 0.5))
    loop.step()
    assert shared.latest_metrics.get()["max"] == 50
    assert shared.metrics_series.get() is before

    settings.window_minimized = False
    settings.logging_enabled = False
    shared.metrics_frame.set((10.4, frame * 0.75))
    loop.step()
    after = shared.metrics_series.get()
    assert after["t"] == pytest.approx([0, 0.2, 0.4])
    np.testing.assert_allclose(after["max"], [100, np.nan, 75])

    # The window can pause and resume without the loop seeing a disabled tick.
    loop.pause_history()
    shared.metrics_frame.set((10.5, frame))
    loop.step()
    np.testing.assert_allclose(
        shared.metrics_series.get()["max"], [100, np.nan, 75, np.nan, 100]
    )


def test_two_photon_changes_analysis_but_preserves_raw_power_and_alerts(
    monkeypatch, qapp
):
    monkeypatch.setattr(config, "STATUS_UPDATE_PERIOD_S", 0)
    frame = np.tile(np.array([9, 10, 12.5, 20], dtype=np.float32), (4, 1))
    loop, settings, shared = make_loop(monkeypatch, [frame, frame, frame - 2, frame])
    settings.two_photon_correction = True
    statuses, alerts = [], []
    loop.signals.status.connect(statuses.append)
    loop.signals.power_saturated.connect(alerts.append)
    loop.step()
    np.testing.assert_allclose(shared.display_frame.get()[0], [10, 10, 15, 20])
    np.testing.assert_allclose(shared.analysis_frame.get(), shared.display_frame.get())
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


def test_power_status_reports_high_percentile_and_full_frame_mean(monkeypatch, qapp):
    frame = np.full((8, 8), 11, dtype=np.uint16)
    frame[::4, ::4] = [[10, 12], [14, 18]]
    loop, _, _ = make_loop(monkeypatch, [frame])
    statuses = []
    loop.signals.status.connect(statuses.append)
    loop.step()
    loop.step()
    assert statuses[-1].high_percent == pytest.approx(74)
    assert statuses[-1].mean_percent == pytest.approx((frame.mean() - 10) * 10)
    loop.shutdown()


@pytest.mark.parametrize("mode", list(ColormapMode))
def test_actual_image_range_and_roi_power_markers_with_camera_average(
    monkeypatch, qapp, mode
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
    statuses = []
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
    assert shared.display_frame.get()[3, 2] == pytest.approx(12.5)
    assert shared.analysis_frame.get()[3, 2] == pytest.approx(11.75)
    assert shared.metrics_frame.get()[1][3, 2] == pytest.approx(12.5)
    settings.metrics_average_frames = 2

    settings.roi_rect = (6, 6, 2, 2)
    loop.step()
    assert statuses[-1].peak_hold_percent == pytest.approx(210)
    assert shared.metrics_frame.get()[1][3, 2] == pytest.approx(14)
    loop.shutdown()


def test_camera_average_applies_to_snapshot_and_recorded_raw_tiff(
    monkeypatch, tmp_path, qapp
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
    video = loop.recorder.start(
        tmp_path / "video", RecordingFormat.RAW_TIFF, shared.power_scale.get(), 30
    )
    loop.step()
    loop.shutdown()

    np.testing.assert_array_equal(
        tifffile.imread(video), np.full_like(first, 12.5, dtype=np.float32)
    )
    with tifffile.TiffFile(tmp_path / "snap.tif") as tif:
        assert '"camera_average_frames": 2' in tif.pages[0].description
        np.testing.assert_array_equal(
            tif.pages[1].asarray(), np.full_like(first, 12.5, dtype=np.float32)
        )


def test_continuous_camera_reminder_fires_once_and_restarts_after_pause(
    monkeypatch, qapp
):
    from types import SimpleNamespace

    clock = SimpleNamespace(now=100.0)
    monkeypatch.setattr(acquisition.time, "monotonic", lambda: clock.now)
    signals = AppSignals()
    notifications = []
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
        _, profiles = shared.profiles.get()
        np.testing.assert_array_equal(profiles["profile"][0], [4, 6])
        np.testing.assert_array_equal(profiles["profile_max"][0], [8, 10])
        settings.roi_rect = (0, 0, 2, 1)
        loop._collect_profiles(first, None)
        _, profiles = shared.profiles.get()
        np.testing.assert_array_equal(profiles["profile"][0], [0, 2])
    finally:
        loop.shutdown()


def test_power_peak_uses_unaveraged_full_frame_even_with_roi(monkeypatch):
    baseline = np.full((5, 5), 12, np.uint16)
    transient = baseline.copy()
    transient[0, 0] = 19
    loop, settings, _shared = make_loop(monkeypatch, [baseline, transient, baseline])
    settings.roi_rect = (1, 1, 3, 3)
    settings.camera_average_frames = 3
    try:
        for _ in range(3):
            loop.step()
        assert loop._peak_hold == 90
        loop.reset_peak_hold()
        assert loop._peak_hold is None
    finally:
        loop.shutdown()


def test_frame_capture_saves_the_measured_frames_without_touching_snapshots(
    monkeypatch, tmp_path, qapp
):
    from src.core.saving import SnapshotFormat

    frames = [np.full((4, 4), value, np.uint16) for value in (12, 14, 16, 18, 20)]
    loop, _settings, _shared = make_loop(monkeypatch, frames)
    results = []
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

    with tifffile.TiffFile(result.path) as tif:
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


def test_no_camera_image_says_why_there_are_no_frames(monkeypatch, qapp):
    loop, settings, shared = make_loop(monkeypatch, [np.zeros((4, 4), np.uint16)])
    settings.source = ""
    loop.step()
    assert loop._shown_message[0] == "No Camera Selected"
    selected_image = shared.display_rgb.get()

    def unplugged(_key):
        raise ConnectionError("unplugged")

    settings.source = "COM9"
    monkeypatch.setattr(acquisition, "create_camera", unplugged)
    loop.request_reconnect()
    loop.step()
    assert loop._shown_message[0] == "Camera Not Found"  # never worked yet
    assert not np.array_equal(shared.display_rgb.get(), selected_image)

    patch_camera(monkeypatch, FakeCamera([np.zeros((4, 4), np.uint16)]))
    loop.step()  # connects
    loop.camera.disconnect(quiet=True)  # e.g. the cable was pulled
    monkeypatch.setattr(acquisition, "create_camera", unplugged)
    loop.step()
    assert loop._shown_message[0] == "Camera Disconnected"
    loop.shutdown()


def test_frame_capture_is_cancelled_when_the_camera_changes(monkeypatch, qapp):
    loop, _settings, _shared = make_loop(monkeypatch, [np.zeros((4, 4), np.uint16)])
    results = []
    loop.signals.frame_capture_finished.connect(results.append)
    loop.request_frame_capture(5)
    loop.reset_display()
    qapp.processEvents()
    assert results[0].frame is None and "camera changed" in results[0].error
    loop.shutdown()


def test_untested_camera_types_warn_on_connect(monkeypatch, capsys, qapp):
    class UntestedCamera(FakeCamera):
        type_name = "untested test camera"
        tested_on_hardware = False

    patch_camera(monkeypatch, UntestedCamera([np.zeros((4, 4), np.uint16)]))
    handler = CameraHandler(AppSignals())
    assert handler.connect("COM9")
    assert "untested test camera support is untested" in capsys.readouterr().out
    handler.disconnect(quiet=True)
