"""Camaconda TIFF file source, timeline, and live-analysis integration."""

import time
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
import pytest
import tifffile
from cameras import create_camera
from cameras.file_source import FILE_PREFIX, FileCamera
from PySide6.QtWidgets import QApplication
from src.core.acquisition import AcquisitionLoop
from src.core.metrics_loop import MetricsLoop
from src.core.saving import SnapshotFormat, save_snapshot, video_description
from src.core.state import AppSignals, Settings, SharedData

from tests.helpers import present


@pytest.fixture
def recording(tmp_path: Path) -> Path:
    path = tmp_path / "video.tif"
    with tifffile.TiffWriter(path) as output:
        for index in range(5):
            output.write(
                np.full((32, 48), 100 + index, np.uint16),
                description=video_description(10, 500, 10, {"pixel_size_um": 3.45})
                if index == 0
                else None,
                metadata=None,
                compression="zlib",
            )
    return path


def test_lazy_recording_seek_pause_and_replay(
    recording: Path, monkeypatch: pytest.MonkeyPatch
):
    from cameras.file_source import camera as source

    decode = Mock(wraps=source.read_plane)
    monkeypatch.setattr(source, "read_plane", decode)
    now = 100.0
    monkeypatch.setattr(source, "time", Mock(monotonic=lambda: now))
    camera = create_camera(FILE_PREFIX + str(recording))
    assert isinstance(camera, FileCamera)
    camera.open()
    try:
        assert decode.call_count == 0
        assert (camera.count, camera.fps, camera.pixel_size_um) == (5, 10, 3.45)
        assert (camera.zero_level, camera.full_scale) == (10, 500)
        camera.seek(3)
        np.testing.assert_array_equal(camera.read(), 103)
        np.testing.assert_array_equal(camera.read(), 103)
        assert decode.call_count == 1
        camera.speed = 2
        camera.toggle()
        now += 0.04
        np.testing.assert_array_equal(camera.read(), 103)
        now += 0.02
        np.testing.assert_array_equal(camera.read(), 104)
        assert not camera.playing
        camera.toggle()
        np.testing.assert_array_equal(camera.read(), 100)
        camera.toggle()
        now += 5
        np.testing.assert_array_equal(camera.read(), 100)
        assert decode.call_count == 3
    finally:
        camera.close()
    assert not camera.is_connected()


def test_max_framerate_does_not_limit_tiff_playback(
    recording: Path, monkeypatch: pytest.MonkeyPatch, qapp: QApplication
):
    from cameras.file_source import camera as source

    now = 100.0
    monkeypatch.setattr(source, "time", Mock(monotonic=lambda: now))
    settings = Settings(source=FILE_PREFIX + str(recording), camera_max_fps=1)
    loop = AcquisitionLoop(settings, SharedData(), AppSignals())
    try:
        loop.step()
        camera = loop.camera.camera
        assert isinstance(camera, FileCamera)
        camera.toggle()
        now += 0.11
        loop.step()
        assert camera.index == 1
        assert loop.fps == 10
    finally:
        loop.shutdown()


def test_snapshot_planes_are_used_once(tmp_path: Path, qapp: QApplication):
    raw = np.arange(48 * 32, dtype=np.uint16).reshape(32, 48)
    corrected = raw.astype(np.float32) - 200.5
    info: dict[str, object] = {
        "rotation_deg": 90,
        "mirror": True,
        "power_zero_level": 10,
        "power_full_scale": 1000,
        "pixel_size_um": 5.86,
        "exposure": 12.5,
        "gain": 4,
        "averaged_frames": 12,
        "camera": "Original camera",
    }
    path = save_snapshot(
        tmp_path / "beam",
        SnapshotFormat.TIFF,
        np.zeros((32, 48, 3), np.uint8),
        raw,
        corrected,
        info,
    )
    settings = Settings(
        source=FILE_PREFIX + str(path),
        rotation_deg=90,
        mirror=True,
        camera_average_frames=5,
        subtract_background=True,
        stability_enabled=True,
        highlight_saturated=True,
    )
    shared = SharedData()
    loop = AcquisitionLoop(settings, shared, AppSignals())
    metrics = MetricsLoop(settings, shared)
    metrics.stability.start(0)
    try:
        loop.step()
        camera = loop.camera.camera
        assert isinstance(camera, FileCamera)
        exported = loop.snapshot_info()
        assert exported["original_capture"] == info
        assert exported["camera"] == "Original camera"
        assert exported["exposure"] == 12.5 and exported["gain"] == 4
        assert exported["averaged_frames"] == 12
        assert loop.request_background(1) is None
        np.testing.assert_array_equal(shared.analysis_frame.get(), corrected)
        assert shared.background_subtracted.get()
        saturation_raw = 10 + 0.99 * (1000 - 10)  # the default 99 % threshold
        np.testing.assert_array_equal(
            shared.annotations.get().saturated, raw >= saturation_raw
        )
        assert present(shared.diff_frame.get()).info["rotation_deg"] == 90
        metrics.step()
        first = present(shared.latest_metrics.get())
        loop.step()
        metrics.step()
        assert shared.latest_metrics.get() is first
        settings.fit_enabled = True
        loop._last_fit_submit = float("-inf")
        loop.step()
        assert shared.fit_job.swap(None) is not None
        shared.fit_result.set((1.0, 5.0, 5.0, 4.0, 4.0, 0.0, 0.0, 0.1))
        loop._last_fit_submit = float("-inf")
        loop.step()  # the same image and settings: nothing to fit again
        assert shared.fit_job.get() is None
        assert time.time() - shared.fit_result_time.get() < 5  # kept up to date
        with patch.object(metrics, "_sample", wraps=metrics._sample) as measure:
            metrics.step()  # a new fit belongs to the sample
            loop.step()
            metrics.step()
            assert measure.call_count == 1
        settings.fit_rate_hz = 0
        loop.step()
        assert shared.fit_job.swap(None) is not None  # a setting of the fit changed
        camera.use_corrected = False
        loop.step()
        assert not shared.background_subtracted.get()
        np.testing.assert_array_equal(shared.analysis_frame.get(), raw)
    finally:
        loop.shutdown()


def test_reject_plain_tiff(tmp_path: Path):
    path = tmp_path / "other.tif"
    tifffile.imwrite(path, np.ones((8, 8), np.uint16))
    camera = FileCamera(path)
    with pytest.raises(ValueError, match="Camaconda"):
        camera.open()
    assert not camera.is_connected()
    path.rename(tmp_path / "closed.tif")
