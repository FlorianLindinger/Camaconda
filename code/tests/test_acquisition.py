import numpy as np

import config
from cameras import Camera
from core import acquisition
from core.acquisition import AcquisitionLoop, CameraHandler
from core.state import AppSignals, Settings, SharedData


class FakeCamera(Camera):
    zero_level = 10.0
    full_scale = 20.0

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
    monkeypatch.setattr(config, "WAIT_AFTER_OPEN_S", 0)


def test_handler_reports_failed_connection_once(monkeypatch, capsys, qapp):
    camera = FakeCamera(connected=False)
    patch_camera(monkeypatch, camera)
    handler = CameraHandler(AppSignals())
    assert not handler.connect("COM9")
    assert not handler.connect("COM9")
    assert camera.closed
    assert capsys.readouterr().out.count("Can't connect") == 1


def test_handler_reconnects_when_frames_stop(monkeypatch, qapp):
    patch_camera(monkeypatch, FakeCamera())  # "connected" but never sends a frame
    monkeypatch.setattr(config, "WARN_AFTER_NO_FRAMES_S", 0.0)
    monkeypatch.setattr(config, "RECONNECT_AFTER_NO_FRAMES_S", 0.0)
    handler = CameraHandler(AppSignals())
    assert handler.connect("COM9")
    assert handler.read() is None  # starts the timer
    handler._read_failure_start -= 1.0
    assert handler.read() is None
    assert not handler.connected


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


def test_loop_reports_power_peak(monkeypatch, capsys, qapp):
    values = [15, 21, 25, 22, 15]  # 50 %, 110 %, 150 %, 120 %, 50 %
    loop, _settings, _shared = make_loop(
        monkeypatch, [np.full((4, 4), v, np.uint16) for v in values]
    )
    for _ in range(len(values) + 1):
        loop.step()
    out = capsys.readouterr().out
    assert "Power above 100 %" in out
    assert "highest: 150.0 %" in out
    loop.shutdown()


def test_background_missing_switches_subtraction_off(monkeypatch, tmp_path, qapp):
    monkeypatch.setattr(config, "BACKGROUND_DIR", tmp_path)
    loop, settings, _shared = make_loop(monkeypatch, [np.ones((4, 4), np.uint16)] * 3)
    switched_off = []
    loop.signals.background_switched_off.connect(lambda: switched_off.append(True))
    settings.subtract_background = True
    loop.step()
    loop.step()
    qapp.processEvents()
    assert switched_off == [True]
    loop.shutdown()


def test_snapshot_is_saved_with_info(monkeypatch, tmp_path, qapp):
    from core.saving import SnapshotFormat

    loop, _settings, _shared = make_loop(
        monkeypatch, [np.full((4, 4), 15, np.uint16)] * 4
    )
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
        np.testing.assert_array_equal(tif.pages[1].asarray(), np.full((4, 4), 15))
    loop.shutdown()


def test_dead_pixels_are_corrected(monkeypatch, qapp):
    frame = np.full((6, 6), 15, np.uint16)
    frame[2, 3] = 60000
    loop, settings, shared = make_loop(monkeypatch, [frame.copy()] * 3)
    settings.dead_pixels = ((2, 3),)
    loop.step()
    loop.step()
    assert shared.analysis_frame.get()[2, 3] == 15
    loop.shutdown()


def test_background_duration(monkeypatch, tmp_path, qapp):
    monkeypatch.setattr(config, "BACKGROUND_DIR", tmp_path)
    loop, _settings, _shared = make_loop(
        monkeypatch, [np.full((4, 4), 15, np.uint16)] * 5
    )
    loop.step()
    loop.request_background(0.0)  # 0 s: one frame is enough
    loop.step()
    loop._save_executor.shutdown(wait=True)
    assert (tmp_path / "camera.tiff").exists()  # per camera type (fake type_name)
    loop.shutdown()
