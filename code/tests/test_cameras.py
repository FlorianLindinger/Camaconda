import importlib.util

import cv2
import numpy as np
import pytest
import tifffile

from cameras import Camera, create_camera, list_sources
from cameras.base import camera_type_for_device, to_grayscale
from cameras.boson import BosonCamera
from cameras.generic import GenericCamera
from cameras.pointgrey import PointGreyCamera
from cameras.simulated import SIMULATED_KEY, SimulatedBeamCamera
from cameras.video_file import VideoFileCamera, video_description
from core.saving import SnapshotFormat, save_snapshot


def test_to_grayscale_handles_common_layouts():
    gray = np.arange(12, dtype=np.uint8).reshape(3, 4)
    assert to_grayscale(gray) is gray
    assert to_grayscale(gray[:, :, None]).shape == (3, 4)
    np.testing.assert_array_equal(to_grayscale(np.dstack([gray] * 3)), gray)
    with pytest.raises(ValueError, match="Unsupported"):
        to_grayscale(np.zeros((2, 2, 2), dtype=np.uint8))


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("FLIR Video", BosonCamera),
        ("Boson 640", BosonCamera),
        ("Point Grey Camera", PointGreyCamera),
        ("Integrated Camera", None),
    ],
)
def test_camera_type_detected_from_device_name(name, expected):
    assert camera_type_for_device(name) is expected


def test_create_camera_from_keys(monkeypatch):
    monkeypatch.setattr(
        "cameras.base.list_video_devices", lambda: ["Webcam", "FLIR Video"]
    )
    assert isinstance(create_camera("COM7"), BosonCamera)
    assert isinstance(create_camera("video:0"), GenericCamera)
    boson = create_camera("video:1")
    assert isinstance(boson, BosonCamera) and boson.device_idx == 1
    assert isinstance(create_camera(SIMULATED_KEY), SimulatedBeamCamera)
    assert isinstance(create_camera("file"), VideoFileCamera)
    with pytest.raises(ValueError, match="Unknown"):
        create_camera("nonsense")


def test_list_sources_offers_test_video(monkeypatch):
    monkeypatch.setattr("cameras.base.list_video_devices", lambda: ["Webcam"])
    keys = [source.key for source in list_sources()]
    assert "video:0" in keys and SIMULATED_KEY in keys


def test_video_file_reads_calibration_and_loops(tmp_path):
    frames = np.arange(3 * 4 * 5, dtype=np.uint16).reshape(3, 4, 5)
    path = tmp_path / "video.tif"
    with tifffile.TiffWriter(path) as tif:
        for i, frame in enumerate(frames):
            description = video_description(100.0, 200.0, 1000.0) if i == 0 else None
            tif.write(frame, description=description, metadata=None)
    camera = VideoFileCamera(path)
    camera.open()
    assert (camera.zero_level, camera.full_scale, camera.fps) == (100.0, 200.0, 1000.0)
    played = [camera.read() for _ in range(4)]
    np.testing.assert_array_equal(played[3], frames[0])  # looped
    camera.close()
    assert not camera.is_connected()


def test_video_file_plays_raw_page_of_a_snapshot(tmp_path):
    raw = np.full((4, 6), 30000, dtype=np.uint16)
    path = save_snapshot(
        tmp_path / "snap",
        SnapshotFormat.TIFF,
        np.zeros((4, 6, 3), np.uint8),
        raw,
        raw.astype(np.int32) - 29000,
        {"note": "test"},
    )
    camera = VideoFileCamera(path, fps=500)
    camera.open()
    assert camera.num_frames == 1
    np.testing.assert_array_equal(camera.read(), raw)


def test_video_file_avi_is_converted_to_grayscale(tmp_path):
    path = tmp_path / "clip.avi"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter.fourcc(*"MJPG"), 50.0, (32, 24))
    for value in (0, 128, 255):
        writer.write(np.full((24, 32, 3), value, dtype=np.uint8))
    writer.release()
    camera = VideoFileCamera(path)
    camera.open()
    frame = camera.read()
    assert camera.full_scale == 255.0 and frame.shape == (24, 32)


def test_missing_video_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        VideoFileCamera(tmp_path / "missing.tif").open()


@pytest.mark.parametrize(
    ("dtype", "bit_depth", "expected"),
    [(np.uint8, None, 255.0), (np.uint16, None, 65535.0), (np.uint16, 12, 4095.0)],
)
def test_generic_camera_full_scale(dtype, bit_depth, expected):
    camera = GenericCamera(device_idx=0, bit_depth=bit_depth)
    camera._set_scale(np.dtype(dtype))
    assert camera.full_scale == expected


@pytest.mark.skipif(
    importlib.util.find_spec("PySpin") is not None, reason="PySpin installed"
)
def test_pointgrey_without_pyspin_explains_what_to_install():
    camera = PointGreyCamera()
    with pytest.raises(ImportError, match="Spinnaker"):
        camera.open()
    camera.close()  # safe after a failed open


def test_every_registered_camera_is_a_camera():
    from cameras import camera_types

    assert all(issubclass(cls, Camera) for cls in camera_types())
    assert camera_types()[-1] is GenericCamera  # the fallback stays last


def test_seek_frames_are_flat_field_corrected():
    import struct

    from cameras.seek import camera as seek

    class FakeDevice:
        def __init__(self, frame_ids):
            self.frames = []
            for i, frame_id in enumerate(frame_ids):
                raw = np.full((260, 342), 0x4100 + 100 * i, dtype="<u2")
                raw.flat[2] = frame_id
                self.frames.append(raw.tobytes())
            self.pending = b""

        def ctrl_transfer(self, request_type, request, value, index, data, timeout):
            if request == seek._START_GET_IMAGE_TRANSFER:
                assert struct.unpack("<I", data)[0] == 342 * 260
                self.pending = self.frames.pop(0)
            return data

        def read(self, endpoint, size, timeout):
            chunk, self.pending = self.pending[:size], self.pending[size:]
            return bytearray(chunk)

    camera = seek.SeekCamera()
    camera._device = FakeDevice([seek._FRAME_SHUTTER, seek._FRAME_IMAGE])  # noqa: SLF001
    image = camera.read()
    assert image.shape == (240, 320)
    # image (0x4100 + 100) + zero level (0x4000) - flat field (0x4100)
    assert int(np.median(image)) == 0x4000 + 100


def test_seek_dead_pixels_are_filled_from_neighbors():
    from cameras.seek.camera import _fix_pixels

    image = np.full((5, 5), 100, np.uint16)
    image[2, 2] = 0
    mask = image == 0
    assert _fix_pixels(image, mask)[2, 2] == 100


def test_hikmicro_reads_the_raw_rows(monkeypatch):
    from cameras.hikmicro import camera as hik
    from cameras.hikmicro import settings

    raw = np.arange(256 * 192, dtype="<u2").reshape(192, 256)
    frame = np.zeros(256 * settings.FRAME_HEIGHT * 2, np.uint8)
    frame[: raw.nbytes] = np.frombuffer(raw.tobytes(), np.uint8)

    class FakeCapture:
        def isOpened(self):
            return True

        def set(self, *_args):
            return True

        def read(self):
            return True, frame.reshape(1, -1)

        def release(self):
            pass

    monkeypatch.setattr(hik.cv2, "VideoCapture", lambda *_args: FakeCapture())
    camera = hik.HikmicroCamera(0)
    camera.open()
    np.testing.assert_array_equal(camera.read(), raw)


def test_dataray_is_only_offered_when_installed():
    from cameras.dataray import DataRayCamera
    from cameras.dataray.camera import _control_installed

    assert (DataRayCamera.list_sources() != []) == _control_installed()
