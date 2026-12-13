"""Camaconda TIFF file source, timeline, and live-analysis integration."""

import time
from pathlib import Path
from unittest.mock import Mock

import numpy as np
import pytest
import tifffile
from cameras import create_camera
from cameras.file_source import FILE_PREFIX, FileCamera
from PySide6.QtWidgets import QApplication
from src.core.acquisition import AcquisitionLoop, MetricsLoop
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


def test_snapshot_planes_are_used_once(tmp_path: Path, qapp: QApplication):
    raw = np.arange(48 * 32, dtype=np.uint16).reshape(32, 48)
    corrected = raw.astype(np.float32) - 200.5
    info: dict[str, object] = {
        "rotation_deg": 90,
        "mirror": True,
        "power_zero_level": 10,
        "power_full_scale": 1000,
        "pixel_size_um": 5.86,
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
        logging_enabled=True,
        highlight_saturated=True,
    )
    shared = SharedData()
    loop = AcquisitionLoop(settings, shared, AppSignals())
    metrics = MetricsLoop(settings, shared)
    try:
        loop.step()
        camera = loop.camera.camera
        assert isinstance(camera, FileCamera)
        assert loop.request_background(1) is None
        np.testing.assert_array_equal(shared.analysis_frame.get(), corrected)
        assert shared.background_subtracted.get()
        np.testing.assert_array_equal(shared.annotations.get().saturated, raw >= 1000)
        assert present(shared.diff_frame.get()).info["rotation_deg"] == 90
        metrics.step()
        first = present(shared.latest_metrics.get())
        loop.step()
        metrics.step()
        assert shared.latest_metrics.get() is first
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


def test_offline_tab(
    recording: Path, tmp_path: Path, qapp: QApplication, monkeypatch: pytest.MonkeyPatch
):
    from PySide6.QtTest import QTest
    from src.gui.main_window import MainWindow

    window = MainWindow(state_file_path=tmp_path / "state.ini")
    window.show()
    panel = window.offline_panel
    try:
        window.docks["offline"].raise_()
        monkeypatch.setattr(
            "src.gui.offline.QFileDialog.getOpenFileName",
            Mock(return_value=(str(recording), "")),
        )
        panel.open_button.click()
        deadline = time.monotonic() + 6
        while panel.camera is None and time.monotonic() < deadline:
            QTest.qWait(50)
        assert panel.camera is not None
        assert "OFFLINE" in window.windowTitle()
        assert window.settings.pixel_size_um == 3.45
        assert not window.camera_controls.take_bg_button.isEnabled()
        assert not window.camera_controls.camera_avg_selector.isEnabled()
        assert not window.save_controls.record_button.isEnabled()
        panel.slider.setValue(4)
        QTest.qWait(400)
        assert panel.camera.index == 3 and "4 / 5" in panel.position.text()
        assert (
            panel.preview.isVisible()
            and panel.preview.scene() is window.image_view.scene()
        )
        assert panel.preview.sceneRect().width() == 48
        assert window.image_view.get_roi_rect() == (0, 0, 48, 32)
        assert not panel.preview.grab().isNull()
        np.testing.assert_array_equal(window.shared.analysis_frame.get(), 103)
        panel.prev.click()
        QTest.qWait(250)
        assert panel.camera.index == 2
        panel.play.click()
        QTest.qWait(650)
        assert panel.camera.index == 4 and not panel.camera.playing
        panel.close_button.click()
        QTest.qWait(400)
        assert panel.camera is None and window.settings.source == ""
        assert window.camera_controls.camera_avg_selector.isEnabled()
    finally:
        window.close()


def test_snapshot_comparison_and_return_to_simulation(
    tmp_path: Path, qapp: QApplication
):
    from cameras.simulated import SIMULATED_KEY
    from PySide6.QtTest import QTest
    from src.gui.main_window import MainWindow

    y, x = np.indices((96, 128))
    beam = 1000 * np.exp(-2 * (((x - 64) / 12) ** 2 + ((y - 48) / 8) ** 2))
    snapshot = save_snapshot(
        tmp_path / "spot",
        SnapshotFormat.TIFF,
        np.zeros((96, 128, 3), np.uint8),
        beam + 25,
        beam,
        {
            "pixel_size_um": 2,
            "power_zero_level": 0,
            "power_full_scale": 2000,
            "roi_rect": [8, 8, 112, 80],
        },
    )
    window = MainWindow(state_file_path=tmp_path / "state.ini")
    window.show()
    try:
        window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)
        window.docks["offline"].raise_()
        panel = window.offline_panel
        panel.open_requested.emit(str(snapshot))
        deadline = time.monotonic() + 12
        while (
            "µm" not in panel.measurements.text() or "—" in panel.measurements.text()
        ) and time.monotonic() < deadline:
            QTest.qWait(100)
        assert "D4σ" in panel.measurements.text()
        assert "—" not in panel.measurements.text()
        assert window.image_view.get_roi_rect() == (8, 8, 112, 80)
        assert panel.corrected.isChecked()
        np.testing.assert_allclose(present(window.shared.analysis_frame.get()), beam)
        panel.corrected.click()
        QTest.qWait(300)
        np.testing.assert_allclose(
            present(window.shared.analysis_frame.get()), beam + 25
        )
        panel.close_button.click()
        deadline = time.monotonic() + 5
        while (
            window.acquisition.camera.source != SIMULATED_KEY
            and time.monotonic() < deadline
        ):
            QTest.qWait(50)
        assert window.acquisition.camera.source == SIMULATED_KEY
    finally:
        window.close()
