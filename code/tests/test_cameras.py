import ctypes
import logging
import shutil
import struct
import subprocess
import sys
import time
import types
from collections.abc import Callable, Iterable
from functools import partial
from importlib.machinery import ModuleSpec
from pathlib import Path

import numpy as np
import pytest
from cameras import Camera, create_camera, list_sources
from cameras.base import camera_type_for_device, package_name, to_grayscale
from cameras.flir_boson import BosonCamera
from cameras.flir_boson.control import BosonControl
from cameras.flir_pointgrey import PointGreyCamera
from cameras.generic import GenericCamera
from cameras.simulated import SIMULATED_KEY, SimulatedBeamCamera

from tests.helpers import present, returns


@pytest.mark.skipif(sys.platform != "win32", reason="Bundled Windows runtime")
def test_aravis_runtime_streams_through_camera_registry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from src import config

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv("CAMACONDA_ARAVIS_DIR", raising=False)
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            """
from cameras import create_camera, list_network_sources, list_sources
from cameras.aravis import AravisCamera
from cameras.aravis.native import runtime

api = runtime()
api.lib.arv_enable_interface(b'Fake')
device = next(item for item in api.discover() if item.protocol == 'Fake')
key = 'aravis:' + device.id
assert any(source.key == key for source in AravisCamera.list_sources())
assert sum(source.key == key for source in list_sources()) == 1
network = list_network_sources()
assert sum(source.key == key for source in list_sources(network=network)) == 1
for depth, dtype in ((8, 'uint8'), (16, 'uint16')):
    camera = create_camera(key)
    camera.requested_bit_depth = depth
    try:
        camera.open()
        assert camera.serial_number == device.serial
        first = camera.read()
        assert first is not None and first.shape == (512, 512) and first.dtype.name == dtype
        assert first.min() < first.max()
        assert camera.full_scale == 2**depth - 1
        assert camera.exposure_limits() is not None and camera.actual_exposure() is not None
        assert camera.gain_limits() is not None and camera.actual_gain() is not None
    finally:
        camera.close()
    assert not camera.is_connected()
""",
        ],
        cwd=config.CODE_DIR,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_camera_calibration_uses_backend_folders_and_template_is_disabled():
    from cameras import camera_types
    from cameras.template_company_series.camera import YourCompanyYourSeriesCamera
    from src.core.saving import camera_data_path

    expected = {
        "FLIR Boson": "flir_boson",
        "DataRay WinCam": "dataray_wincam",
        "FLIR / Point Grey": "flir_pointgrey",
        "HIKMICRO Mini2": "hikmicro_mini2",
        "Seek Thermal CompactPRO": "seek_thermal_compactpro",
        "Aravis": "aravis",
        "Basler": "basler",
        "Allied Vision": "allied_vision",
        "IDS peak": "ids_industrial",
        "Thorlabs scientific": "thorlabs_scientific",
        "GenICam": "genicam_gentl",
        "Hamamatsu (DCAM)": "pylablib_scientific",
    }
    registered = {camera.type_name: camera for camera in camera_types()}
    assert YourCompanyYourSeriesCamera not in registered.values()
    for name, folder in expected.items():
        assert camera_data_path(registered[name]()).parent.name == folder


def test_a_copy_of_the_template_works_once_registered(tmp_path: Path):
    """The steps in the template's README, on a copy of the cameras package."""
    code = Path(__file__).resolve().parents[1]
    cameras = tmp_path / "cameras"
    ignored = shutil.ignore_patterns("not_synced_sdk", "__pycache__")
    shutil.copytree(code / "cameras", cameras, ignore=ignored)
    folder = cameras / "acme_one"
    shutil.copytree(cameras / "template_company_series", folder)

    def replace(path: Path, old: str, new: str) -> None:
        text = path.read_text(encoding="utf-8")
        assert old in text
        path.write_text(text.replace(old, new, 1), encoding="utf-8")

    replace(folder / "camera.py", "import Camera ", "import Camera, register_camera ")
    replace(folder / "camera.py", "class Your", "@register_camera\nclass Your")
    replace(
        folder / "settings.py", "tuple[str, ...] = ()", 'tuple[str, ...] = ("acme",)'
    )
    (folder / "__init__.py").write_text(
        "from .camera import YourCompanyYourSeriesCamera\n", encoding="utf-8"
    )
    # first in the list, so nothing of the package is loaded before it
    replace(
        cameras / "__init__.py",
        "    allied_vision,",
        "    acme_one,\n    allied_vision,",
    )
    script = """
import sys
sys.path[:0] = sys.argv[1:]
from cameras import base, create_camera, list_sources
base.list_video_device_paths = lambda: [("Acme Cam", "")]
base.list_video_devices = lambda: ["Acme Cam"]
print(list_sources()[0].description)
print(type(create_camera("video:0")).__name__)
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path), str(code)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "0: Acme Cam (Your Company Your Series, untested)",
        "YourCompanyYourSeriesCamera",
    ]


@pytest.mark.parametrize(
    "method", ["list_sources", "has_camera", "missing_software", "missing_packages"]
)
def test_an_error_in_one_camera_type_keeps_the_other_cameras(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, method: str
):
    from cameras import base

    def fail() -> None:
        raise RuntimeError(f"SDK bug in {method}")

    devices = [("Boson", ""), ("USB Webcam", "")]
    monkeypatch.setattr(base, "list_video_device_paths", returns(devices))
    monkeypatch.setattr(BosonCamera, "list_sources", returns([]))
    monkeypatch.setattr(BosonCamera, method, fail)
    monkeypatch.setattr(base, "_logged_errors", set())
    with caplog.at_level(logging.ERROR, logger="cameras.base"):
        for _ in range(2):  # the dropdown lists them again whenever it opens
            keys = {source.key for source in list_sources()}
            assert {"video:0", "video:1"} <= keys
    assert [r.getMessage() for r in caplog.records] == [
        "Could not look for FLIR Boson cameras"
    ]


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
def test_camera_type_detected_from_device_name(
    name: str, expected: type[Camera] | None
):
    assert camera_type_for_device(name) is expected


@pytest.mark.smoke
def test_create_camera_from_keys(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        "cameras.base.list_video_devices", lambda: ["Webcam", "FLIR Video"]
    )
    assert isinstance(create_camera("COM7"), BosonCamera)
    assert isinstance(create_camera("video:0"), GenericCamera)
    boson = create_camera("video:1")
    assert isinstance(boson, BosonCamera) and boson.device_idx == 1
    assert isinstance(create_camera(SIMULATED_KEY), SimulatedBeamCamera)
    with pytest.raises(ValueError, match="Unknown"):
        create_camera("nonsense")


def test_list_sources_filters_serial_ports_and_reports_usb_metadata(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(
        "cameras.base.list_video_device_paths",
        lambda: [("Integrated Camera", "built-in"), ("External Camera", "external")],
    )
    monkeypatch.setattr("cameras.base.usb_arrival_order", returns({"external": 100}))
    monkeypatch.setattr(
        "cameras.flir_boson.camera.list_com_ports",
        lambda: [("COM3", "Newport", False), ("COM7", "Boson", True)],
    )
    sources = {source.key: source for source in list_sources()}
    assert sources["video:0"].integrated
    assert sources["video:1"].usb_arrival == 100
    assert "COM7" in sources
    assert "COM3" not in sources
    assert SIMULATED_KEY not in sources


def test_list_sources_leaves_out_a_drivers_video_device(
    monkeypatch: pytest.MonkeyPatch,
):
    from cameras.flir_pointgrey import camera as pointgrey

    phone = r"\\?\root#devgen#{bc157e86}"
    monkeypatch.setattr(
        "cameras.base.list_video_device_paths",
        lambda: [("Point Grey Camera", ""), ("Iriun Webcam", phone)],
    )
    names: list[str] = []

    class Backend:
        camera_names = staticmethod(lambda: names)

    def videos() -> list[str]:
        return [s.description for s in list_sources() if s.key.startswith("video:")]

    monkeypatch.setattr(pointgrey, "backend_class", lambda: Backend)
    assert videos() == ["1: Iriun Webcam (virtual)"]  # its index stays
    names.append("Blackfly SN 1")  # one connected camera: one entry
    assert videos() == ["1: Iriun Webcam (virtual)"]
    assert [s.key for s in list_sources() if s.key.startswith("pointgrey:")] == [
        "pointgrey:sn:1"
    ]

    def no_sdk() -> None:
        raise ImportError

    monkeypatch.setattr(pointgrey, "backend_class", no_sdk)
    assert "needs" in videos()[0]  # can't tell: says what to install


@pytest.mark.parametrize(
    ("dtype", "bit_depth", "expected"),
    [(np.uint8, None, 255.0), (np.uint16, None, 65535.0), (np.uint16, 12, 4095.0)],
)
def test_generic_camera_full_scale(
    dtype: type[np.generic], bit_depth: int | None, expected: float
):
    camera = GenericCamera(device_idx=0, bit_depth=bit_depth)
    camera._set_scale(np.dtype(dtype))
    assert camera.full_scale == expected


def test_generic_camera_takes_milliseconds_in_directshow_steps():
    import cv2

    camera = GenericCamera(backend=cv2.CAP_DSHOW)
    sent = []

    class Capture:
        def set(self, prop: int, value: float) -> bool:
            if prop == cv2.CAP_PROP_EXPOSURE:
                sent.append(value)
            return True

    camera.__dict__["_capture"] = Capture()
    assert camera.exposure_unit == "ms"
    assert camera.exposure_limits() == (1000 / 8192, 1000.0)
    for milliseconds in (1000 / 8192, 3.5, 1000.0):
        camera.set_exposure(milliseconds)
    assert sent == [-13, -8, 0]
    assert camera.nearest_exposure(3.5) == 1000 / 256
    # settings saved as DirectShow's own value
    assert camera.nearest_exposure(-7.62) == 1000 / 256
    other = GenericCamera(backend=cv2.CAP_V4L2)
    assert other.exposure_unit == "OpenCV units" and other.exposure_limits() is None
    assert other.nearest_exposure(-7.62) == -7.62


def test_pointgrey_without_sdk_explains_what_to_install(
    monkeypatch: pytest.MonkeyPatch,
):
    from cameras.flir_pointgrey import backends, flycapture

    monkeypatch.setattr(
        backends.PySpinBackend, "available", classmethod(returns(False))
    )
    monkeypatch.setattr(flycapture, "find_library", lambda: None)
    camera = PointGreyCamera()
    with pytest.raises(ImportError, match="Spinnaker"):
        camera.open()
    camera.close()  # safe after a failed open
    assert PointGreyCamera.missing_software() == "Spinnaker + PySpin or FlyCapture2"


def test_every_registered_camera_is_a_camera():
    from cameras import camera_types

    assert all(issubclass(cls, Camera) for cls in camera_types())
    assert camera_types()[-1] is GenericCamera  # the fallback stays last


def test_seek_frames_are_flat_field_corrected():
    import struct

    from cameras.seek_thermal_compactpro import camera as seek

    class FakeDevice:
        def __init__(self, frame_ids: list[int]) -> None:
            self.frames: list[bytes] = []
            for i, frame_id in enumerate(frame_ids):
                raw = np.full((260, 342), 0x4100 + 100 * i, dtype="<u2")
                raw.flat[2] = frame_id
                self.frames.append(raw.tobytes())
            self.pending = b""

        def ctrl_transfer(
            self,
            request_type: int,
            request: int,
            value: int,
            index: int,
            data: bytes,
            timeout: int,
        ) -> bytes:
            if request == seek._START_GET_IMAGE_TRANSFER:
                assert struct.unpack("<I", data)[0] == 342 * 260
                self.pending = self.frames.pop(0)
            return data

        def read(self, endpoint: int, size: int, timeout: int) -> bytearray:
            chunk, self.pending = self.pending[:size], self.pending[size:]
            return bytearray(chunk)

    camera = seek.SeekCamera()
    camera._device = FakeDevice([seek._FRAME_SHUTTER, seek._FRAME_IMAGE])
    image = camera.read()
    assert image is not None
    assert image.shape == (240, 320)
    # image (0x4100 + 100) + zero level (0x4000) - flat field (0x4100)
    assert int(np.median(present(image))) == 0x4000 + 100


def test_seek_dead_pixels_are_filled_from_neighbors():
    from cameras.seek_thermal_compactpro.camera import _fix_pixels

    image = np.full((5, 5), 100, np.uint16)
    image[2, 2] = 0
    mask = image == 0
    assert _fix_pixels(image, mask)[2, 2] == 100


def test_hikmicro_reads_the_raw_rows(monkeypatch: pytest.MonkeyPatch):
    from cameras.hikmicro_mini2 import camera as hik
    from cameras.hikmicro_mini2 import settings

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

    monkeypatch.setattr(hik.cv2, "VideoCapture", returns(FakeCapture()))
    camera = hik.HikmicroCamera(0)
    camera.open()
    np.testing.assert_array_equal(camera.read(), raw)
    frame = np.zeros((settings.FRAME_HEIGHT, settings.SENSOR_WIDTH, 3), np.uint8)
    assert camera.read() is None
    with pytest.raises(ConnectionError, match="raw"):
        camera.open()
    camera.close()


def test_dataray_is_only_offered_when_installed_and_present(
    monkeypatch: pytest.MonkeyPatch,
):
    from cameras.dataray_wincam import DataRayCamera
    from cameras.dataray_wincam import camera as backend

    monkeypatch.setattr(backend, "control_bitness", lambda: {64})
    monkeypatch.setattr(backend, "has_present_usb_device", returns(False))
    assert DataRayCamera.list_sources() == []
    monkeypatch.setattr(backend, "has_present_usb_device", returns(True))
    assert DataRayCamera.list_sources()
    monkeypatch.setattr(backend, "control_bitness", lambda: set())
    assert DataRayCamera.list_sources() == []


@pytest.mark.parametrize("events", [True, False])
def test_dataray_accepts_identical_frames_the_control_announced(
    monkeypatch: pytest.MonkeyPatch, events: bool
):
    from cameras.dataray_wincam import DataRayCamera, settings
    from cameras.dataray_wincam import camera as backend

    camera = DataRayCamera()
    ready = [1, 0, 1]  # frames announced during each wait

    def wait(_seconds: float) -> None:
        for _ in range(ready.pop(0) if events and ready else 0):
            camera._events.DataReady()
        time.sleep(0.001)

    monkeypatch.setattr(backend, "_wait_for_events", wait)
    data = iter([None])  # the first frame is not there yet
    camera._control = types.SimpleNamespace(
        GetWinCamDataAsVariant=lambda: next(data, (1.0, 2.0, 3.0, 4.0)),
        GetVerticalPixels=lambda: 2,
        GetHorizontalPixels=lambda: 2,
        CaptureIsFullResolution=returns(True),
    )
    assert camera.read() is not None
    if events:
        assert camera.read() is not None  # the same counts again
    # short only where no frame may come: a busy PC can pause the test for longer
    monkeypatch.setattr(settings, "FRAME_TIMEOUT_S", 0.05)
    assert camera.read() is None  # nothing announced


# --- FLIR Boson serial commands ---


class _FakeBosonPort:
    """Answers each command frame like a Boson: same sequence/id, return code 0."""

    def __init__(self, answers: dict[int, bytes]) -> None:
        self.answers = answers  # function id -> payload
        self.sent: list[tuple[int, bytes]] = []
        self._out = b""

    def reset_input_buffer(self):
        self._out = b""

    def write(self, frame: bytes) -> None:
        from cameras.flir_boson import control

        sequence, function_id, _, payload = control.decode_frame(frame)
        self.sent.append((function_id, payload))
        body = struct.pack(">BIII", 0, sequence, function_id, 0)
        body += self.answers.get(function_id, b"")
        body += struct.pack(">H", control._crc(body))
        self._out = b"\x00\x01" + bytes([control.START]) + control._escape(body)
        self._out += bytes([control.END])

    def read(self, n: int = 1) -> bytes:
        data, self._out = self._out[:n], self._out[n:]
        return data

    def close(self):
        pass


def test_boson_frames_round_trip_with_escaping():
    from cameras.flir_boson.control import decode_frame, encode_frame

    payload = bytes([0x8E, 0x9E, 0xAE, 0x00])
    frame = encode_frame(0x8E, 0x00050012, payload)
    assert frame.count(0x8E) == 1 and frame.count(0xAE) == 1  # only the markers
    assert decode_frame(frame) == (0x8E, 0x00050012, 0xFFFFFFFF, payload)
    broken = bytearray(frame)
    broken[-3] ^= 0x01  # damage the checksum
    from cameras.flir_boson.control import BosonError

    with pytest.raises(BosonError):
        decode_frame(bytes(broken))


def test_boson_commands_over_fake_port(monkeypatch: pytest.MonkeyPatch):
    from cameras.flir_boson import control

    port = _FakeBosonPort(
        {
            control.GET_CAMERA_SERIAL: struct.pack(">I", 123456),
            control.GET_FFC_MODE: struct.pack(">I", control.FFC_AUTO),
            control.GET_FPA_TEMPERATURE: struct.pack(">H", 315),
        }
    )
    boson = control.BosonControl("COM9")
    monkeypatch.setattr(boson, "_serial", port)
    assert boson.camera_serial() == 123456
    assert boson.ffc_is_auto()
    assert boson.fpa_temperature_c() == pytest.approx(31.5)
    boson.run_ffc()
    boson.set_ffc_auto(False)
    assert port.sent[-2] == (control.RUN_FFC, b"")
    assert port.sent[-1] == (
        control.SET_FFC_MODE,
        struct.pack(">I", control.FFC_MANUAL),
    )


def test_boson_camera_uses_serial_control(monkeypatch: pytest.MonkeyPatch):
    from cameras.flir_boson import camera as boson_camera
    from cameras.flir_boson import control

    port = _FakeBosonPort({control.GET_CAMERA_SERIAL: struct.pack(">I", 42)})
    monkeypatch.setattr(control.serial, "Serial", returns(port))
    monkeypatch.setattr(boson_camera.settings, "MANUAL_FFC", True)
    camera = BosonCamera(com_port="COM9", device_idx=0)
    camera._open_control()
    assert camera.serial_number == 42 and camera.supports_self_correction
    camera.run_self_correction()
    camera.close()
    sent = [function_id for function_id, _ in port.sent]
    assert sent == [
        control.GET_CAMERA_SERIAL,
        control.SET_FFC_MODE,  # manual
        control.RUN_FFC,
        control.SET_FFC_MODE,  # back to automatic on close
    ]


def test_boson_without_answer_keeps_image_only(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    from cameras.flir_boson import control

    class SilentPort(_FakeBosonPort):
        def write(self, frame: bytes) -> None:
            self._out = b""

    monkeypatch.setattr(control.serial, "Serial", returns(SilentPort({})))
    camera = BosonCamera(com_port="COM9", device_idx=0)
    monkeypatch.setattr(control.BosonControl, "__init__", _fast_timeout_init)
    camera._open_control()
    assert not camera.supports_self_correction
    assert "No Boson answered on COM9" in capsys.readouterr().out


def test_silent_boson_keeps_its_serial_number(monkeypatch: pytest.MonkeyPatch):
    from cameras.flir_boson import camera as boson_camera
    from cameras.flir_boson import control

    class SilentPort(_FakeBosonPort):
        def write(self, frame: bytes) -> None:
            self._out = b""

    monkeypatch.setattr(control.BosonControl, "__init__", _fast_timeout_init)
    ids = {"COM9": "usb-a"}
    monkeypatch.setattr(boson_camera, "_port_ids", lambda: ids)

    def serial_number(answers: bool) -> int | str | None:
        port = _FakeBosonPort({control.GET_CAMERA_SERIAL: struct.pack(">I", 42)})
        monkeypatch.setattr(
            control.serial, "Serial", returns(port if answers else SilentPort({}))
        )
        camera = BosonCamera(com_port="COM9", device_idx=0)
        camera._open_control()
        number = camera.serial_number
        camera.close()
        return number

    assert serial_number(answers=False) is None
    assert serial_number(answers=True) == 42
    assert serial_number(answers=False) == 42
    ids["COM9"] = "usb-b"  # another camera at the same port
    assert serial_number(answers=False) is None
    ids.clear()  # the USB device has no serial number
    assert serial_number(answers=True) == 42
    assert serial_number(answers=False) is None


def test_aravis_accepts_a_usb_serial_number_in_hex():
    from cameras.aravis.native import _same_serial

    assert _same_serial("00E849FA", "15223290")  # Blackfly BFLY-U3-23S6M
    assert _same_serial("ABC-1", "ABC-1")
    assert not _same_serial("00E849FB", "15223290")
    assert not _same_serial("ABC-1", "15223290")


def test_damaged_aravis_files_are_unpacked_again(tmp_path: Path):
    from zipfile import ZipFile

    from cameras.aravis.native import _unpack

    files = {"a.dll": b"library", "b.dll": b"other"}
    with ZipFile(tmp_path / "runtime.zip", "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    target = tmp_path / "aravis" / "version"

    def unpacked() -> dict[str, bytes]:
        with ZipFile(tmp_path / "runtime.zip") as archive:
            _unpack(archive, target)
        assert list(target.parent.iterdir()) == [target]  # no temporary folder
        return {path.name: path.read_bytes() for path in target.iterdir()}

    assert unpacked() == files
    (target / "a.dll").unlink()
    (target / "b.dll").write_bytes(b"oth")
    assert unpacked() == files
    (target / "a.dll").write_bytes(b"changed")  # the same size
    assert unpacked() == files


def _fast_timeout_init(self: BosonControl, port: str, timeout_s: float = 1.0) -> None:
    self.port, self.timeout_s, self._serial, self._sequence = port, 0.05, None, 0


# --- PointGrey through PySpin (fake PySpin module) ---


class _FakeSpinNode:
    def __init__(
        self,
        value: object = None,
        minimum: float | None = None,
        maximum: float | None = None,
    ) -> None:
        self.value, self.minimum, self.maximum = value, minimum, maximum

    def GetValue(self):
        return self.value

    def SetValue(self, value: object) -> None:
        self.value = value

    def GetMin(self):
        return self.minimum

    def GetMax(self):
        return self.maximum


class _FakeSpinImage:
    def __init__(self, frame: np.ndarray) -> None:
        self.frame = frame

    def IsIncomplete(self):
        return False

    def GetNDArray(self):
        return self.frame

    def Release(self):
        pass


class _FakeSpinCamera:
    def __init__(self):
        self.PixelFormat = _FakeSpinNode()
        self.AcquisitionMode = _FakeSpinNode()
        self.ExposureAuto = _FakeSpinNode()
        self.GainAuto = _FakeSpinNode()
        self.GammaEnable = _FakeSpinNode(True)
        self.DeviceModelName = _FakeSpinNode("Blackfly S")
        self.ExposureTime = _FakeSpinNode(1000.0, minimum=12.0, maximum=30e6)
        self.Gain = _FakeSpinNode(0.0, minimum=0.0, maximum=24.0)
        self.frame = (np.arange(12, dtype=np.uint16) * 1000).reshape(3, 4)
        self.streaming = False

    def Init(self):
        pass

    def DeInit(self):
        pass

    def GetTLStreamNodeMap(self):
        return types.SimpleNamespace(GetNode=returns(None))

    def GetTLDeviceNodeMap(self):
        def get_node(name: str):
            return getattr(self, name, None)

        return types.SimpleNamespace(GetNode=get_node)

    def BeginAcquisition(self):
        self.streaming = True

    def EndAcquisition(self):
        self.streaming = False

    def GetNextImage(self, timeout_ms: int) -> _FakeSpinImage:
        return _FakeSpinImage(self.frame)

    def IsValid(self):
        return True

    def IsStreaming(self):
        return self.streaming


@pytest.fixture
def fake_pyspin(monkeypatch: pytest.MonkeyPatch) -> _FakeSpinCamera:
    from cameras.flir_pointgrey import backends

    camera = _FakeSpinCamera()
    cam_list = types.SimpleNamespace(
        GetSize=lambda: 1, GetByIndex=returns(camera), Clear=lambda: None
    )
    system = types.SimpleNamespace(
        GetCameras=lambda: cam_list, ReleaseInstance=lambda: None
    )
    pyspin = types.ModuleType("PySpin")
    names = {
        "System": types.SimpleNamespace(GetInstance=lambda: system),
        "CEnumerationPtr": _same_node,
        "CStringPtr": _same_node,
        "IsAvailable": _node_exists,
        "IsWritable": _node_exists,
        "IsReadable": _node_exists,
        "AcquisitionMode_Continuous": "Continuous",
        "PixelFormat_Mono16": "Mono16",
        "PixelFormat_Mono8": "Mono8",
        "ExposureAuto_Off": "Off",
        "GainAuto_Off": "Off",
    }
    for name, value in names.items():
        setattr(pyspin, name, value)
    monkeypatch.setitem(sys.modules, "PySpin", pyspin)
    monkeypatch.setattr(backends.PySpinBackend, "available", classmethod(returns(True)))
    return camera


def test_pointgrey_defaults_to_mono8(fake_pyspin: _FakeSpinCamera):
    camera = PointGreyCamera()
    camera.open()
    try:
        assert fake_pyspin.PixelFormat.value == "Mono8"
        assert camera.full_scale == 255.0
        assert camera.raw_calibration_suffix == "mono8"
    finally:
        camera.close()


def test_pointgrey_through_pyspin(fake_pyspin: _FakeSpinCamera):
    from cameras.flir_pointgrey.camera import list_spinnaker_cameras

    assert list_spinnaker_cameras() == ["Blackfly S"]
    camera = PointGreyCamera()
    camera.requested_bit_depth = 16
    camera.open()
    assert camera.bit_depths == (8, 16)
    assert fake_pyspin.PixelFormat.value == "Mono16" and camera.full_scale == 65535.0
    assert fake_pyspin.ExposureAuto.value == "Off"
    assert fake_pyspin.GammaEnable.value is False  # linear response
    assert camera.minimum_exposure() == 12.0
    assert camera.exposure_limits() == (12.0, 30e6)
    assert camera.gain_limits() == (0.0, 24.0)
    frame = camera.read()
    assert frame is not None
    np.testing.assert_array_equal(frame, fake_pyspin.frame)
    camera.set_exposure(50.0)
    assert fake_pyspin.ExposureTime.value == 50.0
    fake_pyspin.ExposureTime.value = 49.7  # the camera's nearest step
    assert (camera.actual_exposure(), camera.actual_gain()) == (49.7, 0.0)
    assert camera.is_connected() and "Blackfly S" in camera.description
    assert camera.pixel_size_um is None  # unknown model: set it in the GUI
    camera.close()
    assert not camera.is_connected()
    for model, pitch in (
        ("Blackfly BFLY-U3-23S6M", 5.86),
        ("Grasshopper3 GS3-U3-123S6M", 3.45),  # distinct from 23S6
        ("Grasshopper3 GS3-U3-41C6M", 5.5),
        ("Flea3 FL3-U3-32S2M-CS", 2.5),
        ("Flea3 FL3-U3-13E4M-C", 5.3),
    ):
        fake_pyspin.DeviceModelName = _FakeSpinNode(model)
        camera.open()
        assert camera.pixel_size_um == pitch, model
        camera.close()


def _attributes(values: dict[str, float]) -> types.SimpleNamespace:
    """Fake pylablib camera that knows these attributes."""
    return types.SimpleNamespace(get_attribute_value=values.__getitem__)


class _PylonNode:
    def __init__(
        self,
        value: object = None,
        minimum: float | None = None,
        maximum: float | None = None,
        symbolics: Iterable[str] = (),
    ) -> None:
        self.Value, self.Min, self.Max = value, minimum, maximum
        self.Symbolics = list(symbolics)


class _FakeBaslerCamera:
    def __init__(self):
        self.PixelFormat = _PylonNode(
            "Mono8", symbolics=("Mono8", "Mono12", "BayerRG8")
        )
        self.ExposureAuto = _PylonNode("Continuous")
        self.GainAuto = _PylonNode("Continuous")
        self.ExposureTime = _PylonNode(1000.0, 19.0, 1e6)
        self.Gain = _PylonNode(0.0, 0.0, 24.0)
        self.DeviceModelName = _PylonNode("acA1300-200um")
        self.frame = np.arange(12, dtype=np.uint16).reshape(3, 4)
        self.grabbing = self.opened = False

    def Open(self):
        self.opened = True

    def StartGrabbing(self, _strategy):
        self.grabbing = True

    def IsGrabbing(self):
        return self.grabbing

    def RetrieveResult(self, _timeout, _handling):
        return types.SimpleNamespace(
            GrabSucceeded=lambda: True, Array=self.frame, Release=lambda: None
        )

    def IsCameraDeviceRemoved(self):
        return False

    def StopGrabbing(self):
        self.grabbing = False

    def Close(self):
        self.opened = False


@pytest.fixture
def fake_pylon(monkeypatch: pytest.MonkeyPatch) -> _FakeBaslerCamera:
    camera = _FakeBaslerCamera()
    info = types.SimpleNamespace(
        GetSerialNumber=lambda: "40012345", GetModelName=lambda: "acA1300-200um"
    )
    factory = types.SimpleNamespace(
        EnumerateDevices=lambda: [info], CreateDevice=returns("device")
    )
    pylon = types.SimpleNamespace(
        TlFactory=types.SimpleNamespace(GetInstance=lambda: factory),
        InstantCamera=returns(camera),
        GrabStrategy_LatestImageOnly=1,
        TimeoutHandling_Return=0,
    )
    module = types.ModuleType("pypylon")
    vars(module)["pylon"] = pylon  # a module attribute, like the real pypylon
    monkeypatch.setitem(sys.modules, "pypylon", module)
    return camera


def test_sdk_cameras_are_listed_by_serial_and_marked_untested(
    fake_pylon: _FakeBaslerCamera, monkeypatch: pytest.MonkeyPatch
):
    from cameras.basler import BaslerCamera

    monkeypatch.setattr("cameras.base.list_video_device_paths", list)
    sources = {source.key: source for source in list_sources()}
    assert "basler:40012345" in sources
    assert sources["basler:40012345"].description.endswith("(Basler) [untested]")
    camera = create_camera("basler:40012345")
    assert isinstance(camera, BaslerCamera) and not camera.tested_on_hardware
    assert BaslerCamera.missing_software() is None


def test_basler_uses_the_requested_bit_depth_without_automatics(
    fake_pylon: _FakeBaslerCamera,
):
    from cameras.basler import BaslerCamera

    camera = BaslerCamera("40012345")
    camera.open()
    assert fake_pylon.PixelFormat.Value == "Mono8" and camera.full_scale == 255.0
    assert camera.bit_depths == (8, 12) and camera.raw_calibration_suffix == "mono8"
    camera.close()
    camera.requested_bit_depth = 16  # chosen on another camera: the deepest here
    camera.open()
    assert fake_pylon.PixelFormat.Value == "Mono12" and camera.full_scale == 4095.0
    assert camera.raw_calibration_suffix == ""
    assert fake_pylon.ExposureAuto.Value == "Off" and fake_pylon.GainAuto.Value == "Off"
    assert camera.exposure_limits() == (19.0, 1e6)
    assert camera.gain_limits() == (0.0, 24.0)
    np.testing.assert_array_equal(camera.read(), fake_pylon.frame)
    camera.set_exposure(250.0)
    assert fake_pylon.ExposureTime.Value == 250.0
    assert camera.is_connected() and "acA1300-200um" in camera.description
    camera.close()
    assert not fake_pylon.opened and not camera.is_connected()
    with pytest.raises(ConnectionError, match="serial 1"):
        BaslerCamera("1").open()


def test_basler_pixel_size_comes_from_the_camera_if_it_reports_one(
    fake_pylon: _FakeBaslerCamera,
):
    from cameras.basler import BaslerCamera

    camera = BaslerCamera("40012345")
    camera.open()
    assert camera.pixel_size_um is None  # not reported: set it in the GUI
    camera.close()
    vars(fake_pylon)["SensorPixelWidth"] = _PylonNode(4.8)
    vars(fake_pylon)["BinningHorizontal"] = _PylonNode(2)
    camera.open()
    assert camera.pixel_size_um == 9.6  # two sensor pixels per image pixel
    camera.close()


@pytest.mark.parametrize(
    ("family", "sdk_camera", "expected"),
    [
        (
            "Uc480Camera",
            types.SimpleNamespace(
                hcam=1,
                lib=types.SimpleNamespace(
                    is_GetSensorInfo=returns(types.SimpleNamespace(wPixelSize=465))
                ),
            ),
            4.65,
        ),
        ("HamamatsuCamera", _attributes({"IMAGE DETECTOR PIXEL WIDTH": 6.5}), 6.5),
        ("AndorCamera", _attributes({"PixelWidth": 6.5}), 6.5),
        ("AndorCamera", _attributes({}), None),
        ("PcoCamera", _attributes({}), None),
    ],
)
def test_pylablib_pixel_size_comes_from_the_camera_if_it_reports_one(
    monkeypatch: pytest.MonkeyPatch,
    family: str,
    sdk_camera: types.SimpleNamespace,
    expected: float | None,
):
    from cameras.pylablib_scientific import camera as module

    vars(sdk_camera).update(
        get_device_info=returns(None),
        start_acquisition=returns(None),
        wait_for_frame=returns(True),
        read_newest_image=returns(np.zeros((2, 3), np.uint16)),
    )
    camera_class = getattr(module, family)
    monkeypatch.setattr(camera_class, "_require_sdk", returns(None))
    monkeypatch.setattr(camera_class, "_open_camera", returns(sdk_camera))
    camera = camera_class("0")
    camera.open()
    assert camera.pixel_size_um == expected


def test_sdk_cameras_without_their_sdk_explain_what_to_install(
    monkeypatch: pytest.MonkeyPatch,
):
    from cameras.allied_vision import AlliedVisionCamera
    from cameras.sdk_camera import SdkCamera

    monkeypatch.setattr(SdkCamera, "sdk_installed", classmethod(returns(False)))
    assert AlliedVisionCamera.list_sources() == []
    assert "vmbpy" in present(AlliedVisionCamera.missing_software())
    with pytest.raises(ConnectionError, match="vmbpy"):
        AlliedVisionCamera("1").open()


def test_pylablib_families_keep_separate_calibrations():
    from cameras.pylablib_scientific import HamamatsuCamera, PcoCamera
    from cameras.sdk_camera import mono_full_scale

    assert HamamatsuCamera("0").calibration_key != PcoCamera("0").calibration_key
    assert mono_full_scale("Mono14") == 16383.0


def test_missing_camera_packages_get_one_install_entry_per_package_set(
    monkeypatch: pytest.MonkeyPatch,
):
    from cameras import base

    monkeypatch.setattr("cameras.base.list_video_device_paths", list)
    installed = {"pypylon"}
    monkeypatch.setattr(base, "module_available", installed.__contains__)
    monkeypatch.setattr(base, "connected_usb_vendor_ids", set)
    installs = {s.key: s for s in list_sources(all_installs=True) if s.install_packages}
    assert "install:pypylon" not in installs
    pylablib = installs["install:pylablib"]
    assert [package_name(p) for p in pylablib.install_packages] == ["pylablib"]
    assert "Hamamatsu (DCAM), PCO" in pylablib.description  # merged into one entry
    assert pylablib.description.endswith("[untested]")
    seek = installs["install:pyusb+libusb"].install_packages
    assert [package_name(p) for p in seek] == ["pyusb", "libusb"]
    for source in installs.values():  # a new release does not reach users untested
        for package in source.install_packages:
            assert "==" in package or package.endswith(".whl")


def test_installs_and_setup_steps_are_offered_for_connected_cameras_only(
    monkeypatch: pytest.MonkeyPatch,
):
    from cameras import base
    from cameras.sdk_camera import SdkCamera

    monkeypatch.setattr("cameras.base.list_video_device_paths", list)
    monkeypatch.setattr(base, "module_available", returns(False))
    monkeypatch.setattr(SdkCamera, "sdk_installed", classmethod(returns(False)))
    monkeypatch.setattr(base, "connected_usb_vendor_ids", set)
    assert not [s for s in list_sources() if s.install_packages or s.setup_for]
    monkeypatch.setattr(base, "connected_usb_vendor_ids", lambda: {0x2676, 0x1313})
    monkeypatch.setattr("cameras.dataray_wincam.camera.control_bitness", set)
    monkeypatch.setattr("cameras.dataray_wincam.camera.sys.platform", "win32")
    sources = {s.key: s for s in list_sources()}
    basler = sources["install:pypylon"]  # pip can install it
    assert "matching USB device found" in basler.description
    thorlabs = sources["setup:Thorlabs scientific"]  # pip can't: show the steps
    assert thorlabs.setup_for == "Thorlabs scientific"
    assert "ThorCam" in thorlabs.description
    assert "install:pylablib" not in sources
    # offered for every type on request, also without a camera
    dataray = {s.key: s for s in list_sources(all_installs=True)}[
        "setup:DataRay WinCam"
    ]
    assert "DataRay's software" in dataray.description
    assert "USB device found" not in dataray.description


def test_a_wheel_in_not_synced_sdk_turns_the_setup_entry_into_an_install(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    from cameras import base

    monkeypatch.setattr("cameras.base.list_video_device_paths", list)
    monkeypatch.setattr(base, "module_available", returns(False))
    monkeypatch.setattr(PointGreyCamera, "missing_software", classmethod(returns("x")))
    monkeypatch.setattr(
        PointGreyCamera, "not_synced_sdk_folder", classmethod(returns(tmp_path))
    )
    monkeypatch.setattr(base, "connected_usb_vendor_ids", lambda: {0x1E10})
    assert "setup:FLIR / Point Grey" in {s.key for s in list_sources()}

    python = f"cp{sys.version_info.major}{sys.version_info.minor}"
    (tmp_path / "unzipped").mkdir()
    wheel = (
        tmp_path
        / "unzipped"
        / f"spinnaker_python-4.2.0.88-{python}-{python}-win_amd64.whl"
    )
    for path in (wheel, tmp_path / "spinnaker_python-4.2.0.88-cp38-cp38-win_amd64.whl"):
        path.touch()  # the other Python version's wheel is not offered
    install = next(s for s in list_sources() if s.install_packages)
    assert install.install_packages == (str(wheel),)
    assert (
        wheel.name in install.description and str(tmp_path) not in install.description
    )
    assert "setup:FLIR / Point Grey" not in {s.key for s in list_sources()}


def test_install_command_uses_uv_when_the_environment_has_no_pip(
    monkeypatch: pytest.MonkeyPatch,
):
    from src.core import packages

    real_find_spec = packages.importlib.util.find_spec
    monkeypatch.setattr(
        packages.importlib.util,
        "find_spec",
        partial(_find_spec_without_pip, real_find_spec),
    )
    monkeypatch.setattr(packages.shutil, "which", _which_in_bin)
    command = packages.install_command(("pypylon",))
    assert command[:3] == ["/bin/uv", "pip", "install"]
    assert command[-1] == "pypylon" and sys.executable in command


# --- Private helpers ---


def _same_node(node: object) -> object:
    return node


def _node_exists(node: object) -> bool:
    return node is not None


def _find_spec_without_pip(
    find_spec: Callable[[str], ModuleSpec | None], name: str
) -> ModuleSpec | None:
    return None if name == "pip" else find_spec(name)


def _which_in_bin(name: str) -> str:
    return f"/bin/{name}"


def test_boson_pairing_tracks_path_and_never_uses_port_order(
    monkeypatch: pytest.MonkeyPatch,
):
    from unittest.mock import Mock

    from cameras.flir_boson import camera as boson

    videos = [("FLIR Video", "usb-a"), ("FLIR Video", "usb-b")]
    ids = {"COM5": "A", "COM7": "B"}
    monkeypatch.setattr(boson, "_port_ids", lambda: ids)
    monkeypatch.setattr(boson, "list_video_device_paths", lambda: videos)
    monkeypatch.setattr(boson, "list_video_devices", lambda: [n for n, _ in videos])
    monkeypatch.setattr(
        boson, "list_com_ports", lambda: [("COM5", "A", True), ("COM7", "B", True)]
    )
    monkeypatch.setattr(boson.cv2, "VideoCapture", Mock())
    commands = Mock()
    monkeypatch.setattr(BosonCamera, "_open_control", commands)
    assert boson.find_video_index("COM5") is None
    source = next(
        s
        for s in BosonCamera.list_sources()
        if s.device_path == "usb-b" and "COM5" in s.key
    )
    assert source.confirm_pairing
    videos.reverse()
    camera = create_camera(source.key)
    assert isinstance(camera, BosonCamera)
    camera.open()
    assert camera.device_idx == 0 and camera.com_port == "COM5"
    camera.close()
    ids["COM5"] = "replacement"
    with pytest.raises(ConnectionError):
        create_camera(source.key).open()
    ids["COM5"] = "A"
    videos.pop(0)
    with pytest.raises(ConnectionError):
        create_camera(source.key).open()
    commands.assert_called_once()


def test_one_boson_has_one_entry(monkeypatch: pytest.MonkeyPatch):
    from cameras.flir_boson import camera as boson

    videos = [("FLIR Video", "usb-a")]
    ports = [("COM5", "A", True)]
    monkeypatch.setattr("cameras.base.list_video_device_paths", lambda: videos)
    monkeypatch.setattr(boson, "list_video_device_paths", lambda: videos)
    monkeypatch.setattr(boson, "list_com_ports", lambda: ports)

    def keys() -> list[str]:
        return [s.key for s in list_sources() if "Boson" in s.description]

    (key,) = keys()
    camera = create_camera(key)
    assert isinstance(camera, BosonCamera) and camera.device_idx == 0
    videos.append(("FLIR Video", "usb-b"))
    ports.append(("COM7", "B", True))
    assert sum(key.startswith("boson:") for key in keys()) == 4  # to pair them
    videos.clear()
    assert keys() == ["COM5", "COM7"]


def test_sdk_errors_are_logged_once_and_reported_until_the_search_works(
    fake_pylon: _FakeBaslerCamera,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    from cameras import base, discovery_errors
    from cameras.basler import BaslerCamera

    def fail() -> None:
        raise OSError("driver DLL missing")

    monkeypatch.setattr(base, "list_video_device_paths", list)
    monkeypatch.setattr(base, "_logged_errors", set())
    monkeypatch.setattr(base, "_discovery_errors", {})
    find = BaslerCamera._find_cameras
    monkeypatch.setattr(BaslerCamera, "_find_cameras", fail)
    with caplog.at_level(logging.WARNING, logger="cameras.base"):
        for _ in range(2):
            assert not any(s.key.startswith("basler:") for s in list_sources())
    name = BaslerCamera.type_name
    assert [(r.getMessage(), r.exc_info) for r in caplog.records] == [
        (f"Could not look for {name} cameras: driver DLL missing", None)
    ]
    assert discovery_errors() == {name: "OSError: driver DLL missing"}
    monkeypatch.setattr(BaslerCamera, "_find_cameras", find)
    assert any(s.key.startswith("basler:") for s in list_sources())
    assert discovery_errors() == {}


def test_genicam_leaves_out_cameras_of_other_types(
    fake_pylon: _FakeBaslerCamera, monkeypatch: pytest.MonkeyPatch
):
    from cameras.genicam_gentl.camera import GenICamCamera

    monkeypatch.setattr("cameras.base.list_video_device_paths", list)
    monkeypatch.setattr(GenICamCamera, "sdk_installed", returns(True))
    monkeypatch.setattr(
        GenICamCamera,
        "_find_cameras",
        returns([("40012345", "Basler acA1300"), ("777", "Other")]),
    )
    keys = [source.key for source in list_sources()]
    assert "basler:40012345" in keys and "genicam:777" in keys
    assert "genicam:40012345" not in keys


def test_video_source_follows_device_path(monkeypatch: pytest.MonkeyPatch):
    videos = [("FLIR Video", "usb-a"), ("FLIR Video", "usb-b")]
    monkeypatch.setattr("cameras.base.list_video_device_paths", lambda: videos)
    key = next(s.key for s in list_sources() if s.device_path == "usb-a")
    videos.reverse()
    camera = create_camera(key)
    assert isinstance(camera, BosonCamera) and camera.device_idx == 1
    videos.pop()
    with pytest.raises(ConnectionError):
        create_camera(key)


def test_pointgrey_serial_selection_survives_reordering(
    monkeypatch: pytest.MonkeyPatch,
):
    from cameras.flir_pointgrey import camera as pg
    from cameras.flir_pointgrey.backends import SpinnakerBackend

    names = ["Blackfly SN 101", "Blackfly SN 202"]

    class Backend(SpinnakerBackend):
        @classmethod
        def camera_names(cls) -> list[str]:
            return names

        def open(self, index: int, disable_auto: bool, prefer_16_bit: bool) -> None:
            self.serial_number = names[index].split()[-1]
            self.verify_serial()

        def close(self) -> None:
            pass

    monkeypatch.setattr(pg, "backend_class", lambda: Backend)
    source = PointGreyCamera.list_sources()[1]
    names.reverse()
    camera = create_camera(source.key)
    camera.open()
    assert isinstance(camera, PointGreyCamera) and camera.device_idx == 0
    assert camera.serial_number == "202"
    camera.close()
    with pytest.raises(ConnectionError, match="serial"):
        PointGreyCamera.from_video_device(0, "Blackfly")
    names.pop(0)
    with pytest.raises(ConnectionError):
        create_camera(source.key).open()


class _FakeFlyCaptureLib(ctypes.CDLL):
    """Only the two calls that count cameras; no DLL is loaded."""

    def __init__(self, counts: list[int]) -> None:
        self.counts = counts
        self.rescans = 0

    def fc2GetNumOfCameras(self, _context: object, count: "ctypes._CArgObject") -> int:
        pointer = ctypes.cast(count, ctypes.POINTER(ctypes.c_uint))  # byref(c_uint)
        pointer.contents.value = self.counts.pop(0)
        return 0

    def fc2RescanBus(self, _context: object) -> int:
        self.rescans += 1
        return 0


def test_flycapture_diagnostics_distinguish_driver_and_sdk(
    monkeypatch: pytest.MonkeyPatch,
):
    from cameras.discovery import UsbDriver
    from cameras.flir_pointgrey import camera, flycapture

    device = r"USB\VID_1E10&PID_3000\123"
    devices = [UsbDriver(device, None, 28)]
    monkeypatch.setattr(camera, "windows_usb_drivers", returns(devices))
    monkeypatch.setattr(flycapture, "find_library", returns(None))
    monkeypatch.setattr(flycapture, "_registry_install_dir", returns(None))
    report = camera.flycapture_diagnostics()
    assert device in report and "Code 28" in report and "SDK not found" in report

    devices[0] = UsbDriver(device, "WinUSB", 0)
    monkeypatch.setattr(flycapture, "_registry_install_dir", returns(Path("SDK")))
    report = camera.flycapture_diagnostics()
    assert "WinUSB" in report and "DriverControlGUI" in report
    assert "SDK registered" in report and "Code 28" not in report

    def broken_library() -> None:
        raise OSError("DLL dependency missing")

    devices.clear()
    monkeypatch.setattr(flycapture, "find_library", returns(Path(flycapture.DLL_NAME)))
    monkeypatch.setattr(flycapture, "load_library", broken_library)
    report = camera.flycapture_diagnostics()
    assert "No Point Grey USB" in report and "cannot load" in report
    assert "2010" in report and "DLL dependency missing" in report


def test_flycapture_diagnostics_enumerate_without_connecting(
    monkeypatch: pytest.MonkeyPatch,
):
    from cameras.discovery import UsbDriver
    from cameras.flir_pointgrey import camera, flycapture

    class Probe(_FakeFlyCaptureLib):
        destroyed = 0

        def fc2CreateContext(self, _context: object) -> int:
            return 0

        def fc2DestroyContext(self, _context: object) -> int:
            self.destroyed += 1
            return 0

        def fc2GetCameraSerialNumberFromIndex(
            self, _context: object, index: int, serial: "ctypes._CArgObject"
        ) -> int:
            pointer = ctypes.cast(serial, ctypes.POINTER(ctypes.c_uint))
            pointer.contents.value = 123 + index
            return 0

    lib = Probe([0, 2])
    devices = [UsbDriver("camera", "PGRUSBCam", 0)]
    monkeypatch.setattr(camera, "windows_usb_drivers", returns(devices))
    monkeypatch.setattr(flycapture, "find_library", returns(Path(flycapture.DLL_NAME)))
    monkeypatch.setattr(flycapture, "load_library", returns(lib))
    report = camera.flycapture_diagnostics()
    assert "PGRUSBCam" in report and "No cameras detected" in report
    assert "123, 124" in camera.flycapture_diagnostics()
    assert lib.destroyed == 2 and lib.rescans == 0


def test_flycapture_registers_its_dll_directory_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from cameras.flir_pointgrey import flycapture

    dll_path = tmp_path / flycapture.DLL_NAME
    directories: list[str] = []
    lib = _FakeFlyCaptureLib([])
    monkeypatch.setattr(flycapture.sys, "platform", "win32")
    monkeypatch.setattr(
        flycapture.os, "add_dll_directory", directories.append, raising=False
    )
    monkeypatch.setattr(flycapture, "_registered_dll_directories", set())
    monkeypatch.setattr(flycapture, "find_library", lambda: dll_path)
    monkeypatch.setattr(flycapture.ctypes, "CDLL", returns(lib))
    monkeypatch.setattr(flycapture, "_declare", returns(None))

    assert flycapture.load_library() is lib
    assert flycapture.load_library() is lib
    assert directories == [str(tmp_path)]


def test_flycapture_frame_validates_buffer_size_and_format():
    from cameras.flir_pointgrey import flycapture

    # Two padded Mono16 rows. The allocation includes unused trailing bytes.
    words = (ctypes.c_uint16 * 6)(1, 257, 99, 513, 769, 99)
    image = flycapture.Image(
        rows=2,
        cols=2,
        stride=6,
        pData=ctypes.cast(words, ctypes.POINTER(ctypes.c_ubyte)),
        dataSize=10,
        format=flycapture.PIXEL_FORMAT_MONO16,
    )
    np.testing.assert_array_equal(
        flycapture.image_to_array(image), [[1, 257], [513, 769]]
    )

    image.dataSize = 9
    with pytest.raises(flycapture.FlyCaptureError, match="buffer has 9 bytes; need 10"):
        flycapture.image_to_array(image)

    image.dataSize = 12
    image.format = 0x00100000
    with pytest.raises(flycapture.FlyCaptureError, match="unsupported pixel format"):
        flycapture.image_to_array(image)


def test_flycapture_rescans_the_bus_when_no_camera_is_listed():
    from cameras.flir_pointgrey import flycapture

    lib = _FakeFlyCaptureLib([0, 1])
    assert flycapture._camera_count(lib, ctypes.c_void_p()) == 1
    assert lib.rescans == 1
    lib = _FakeFlyCaptureLib([2])
    assert flycapture._camera_count(lib, ctypes.c_void_p()) == 2
    assert lib.rescans == 0  # cameras found: no rescan


def test_boson_requires_configured_monochrome_y16(monkeypatch: pytest.MonkeyPatch):
    from unittest.mock import Mock

    camera = BosonCamera(device_idx=0)
    capture = Mock()
    monkeypatch.setattr(camera, "_capture", capture)
    shape = (camera.height, camera.width)
    for bad in (
        np.zeros(shape, np.uint8),
        np.zeros((*shape, 3), np.uint8),
        np.zeros((1, 1), np.uint16),
    ):
        capture.read.return_value = True, bad
        with pytest.raises(ValueError, match="Y16"):
            camera.read()
    valid = np.zeros(shape, np.uint16)
    capture.read.return_value = True, valid
    assert camera.read() is valid


def test_pointgrey_rejects_unexpected_depth(fake_pyspin: _FakeSpinCamera):
    camera = PointGreyCamera()
    camera.open()
    try:
        with pytest.raises(ValueError, match="uint8"):
            camera.read()
    finally:
        camera.close()


def test_generic_controls_check_writes_and_report_readback():
    from unittest.mock import Mock

    import cv2

    camera = GenericCamera(backend=cv2.CAP_DSHOW)
    capture = Mock()
    camera.__dict__["_capture"] = capture
    capture.set.side_effect = [False, True, False, False]
    with pytest.raises(OSError, match="manual"):
        camera.set_exposure(10)
    with pytest.raises(OSError, match="rejected exposure"):
        camera.set_exposure(10)
    with pytest.raises(OSError, match="gain"):
        camera.set_gain(5)
    capture.get.side_effect = [-7.0, 4.5, 0.0, float("nan")]
    assert camera.actual_exposure() == 1000 / 128
    assert camera.actual_gain() == 4.5
    assert camera.actual_exposure() is None
    assert camera.actual_gain() is None


_U3V = ("USB\\COMPAT_VID_1e10&Class_ef&SubClass_05", "USB\\Class_ef&SubClass_05")


def test_driver_entries_only_for_supported_cameras_without_any_driver(
    monkeypatch: pytest.MonkeyPatch,
):
    from cameras import usb_driver
    from cameras.discovery import UsbDriver

    monkeypatch.setattr("cameras.base.list_video_device_paths", list)
    monkeypatch.setattr(usb_driver.sys, "platform", "win32")
    blackfly = r"USB\VID_1E10&PID_3300&MI_00\8&1"
    other = r"USB\VID_1234&PID_0001&MI_00\8&1"
    seek = r"USB\VID_289D&PID_0011&MI_00\7&1"
    devices = [
        UsbDriver(blackfly, None, 28, 0x1E10, _U3V),
        UsbDriver(other, None, 28, 0x1234, _U3V),
        UsbDriver(seek, None, 28, 0x289D),
        UsbDriver(r"USB\VID_289D&PID_0011&MI_01\7&1", None, 28, 0x289D),
        UsbDriver(r"USB\VID_1234&PID_0002\printer", None, 28, 0x1234),
        UsbDriver(r"USB\VID_1E10&PID_3300&MI_00\sdk", "PGRUSBCam", 0, 0x1E10, _U3V),
        UsbDriver(r"USB\VID_1E10&PID_3300&MI_00\bad", "PGRUSBCam", 10, 0x1E10, _U3V),
        UsbDriver(r"USB\VID_1E10&PID_3300&MI_00\off", None, 22, 0x1E10, _U3V),
    ]
    monkeypatch.setattr(usb_driver, "windows_usb_drivers", returns(devices))
    entries = {
        s.driver_for: s.description
        for s in list_sources()
        if s.driver_for and not s.replaces_driver
    }
    assert set(entries) == {blackfly, other, seek}
    assert entries[blackfly] == "Install USB driver: FLIR / Point Grey"
    assert entries[other].endswith("USB3 Vision camera [untested]")
    assert "Seek" in entries[seek] and entries[seek].endswith("[untested]")

    # the elevated part checks again and never replaces an existing driver
    installed: list[str] = []
    monkeypatch.setattr(usb_driver, "_install_winusb", installed.append)
    run = usb_driver.run_as_administrator_part
    assert run(usb_driver.INSTALL, devices[5].instance) != 0
    assert run(usb_driver.INSTALL, devices[4].instance) != 0
    assert run(usb_driver.UNDO, devices[5].instance) != 0
    assert not installed
    assert run(usb_driver.INSTALL, blackfly) == 0
    assert installed == [blackfly]


def test_a_camera_on_winusb_needs_no_vendor_setup(monkeypatch: pytest.MonkeyPatch):
    from cameras import base, usb_driver
    from cameras.discovery import UsbDriver

    monkeypatch.setattr("cameras.base.list_video_device_paths", list)
    monkeypatch.setattr(usb_driver.sys, "platform", "win32")
    monkeypatch.setattr(base, "connected_usb_vendor_ids", lambda: {0x1E10})
    monkeypatch.setattr(PointGreyCamera, "missing_packages", classmethod(returns(())))
    monkeypatch.setattr(PointGreyCamera, "missing_software", classmethod(returns("x")))
    key = "setup:" + PointGreyCamera.type_name
    assert key in {s.key for s in list_sources()}
    camera = UsbDriver(r"USB\VID_1E10&PID_3300&MI_00\8&1", "WINUSB", 0, 0x1E10, _U3V)
    monkeypatch.setattr(usb_driver, "windows_usb_drivers", returns([camera]))
    assert key not in {s.key for s in list_sources()}
    assert key in {s.key for s in list_sources(all_installs=True)}


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (1223, "ask whoever manages this computer"),  # "No" in the Windows prompt
        (0xE0000248, "ask whoever manages this computer"),  # blocked by a policy
        (3010, "Restart Windows"),
        (1168, "0x490"),
        (0, ""),
    ],
)
def test_driver_change_says_what_went_wrong(
    monkeypatch: pytest.MonkeyPatch, code: int, expected: str
):
    from cameras import usb_driver
    from cameras.discovery import UsbDriver

    monkeypatch.setattr(usb_driver.sys, "platform", "win32")
    camera = UsbDriver(r"USB\VID_1E10&PID_3300&MI_00\8&1", "WINUSB", 0, 0x1E10, _U3V)
    monkeypatch.setattr(usb_driver, "windows_usb_drivers", returns([camera]))
    monkeypatch.setattr(usb_driver, "_run_as_administrator", returns(code))
    if code == 1168:
        monkeypatch.setattr(usb_driver, "_error_text", returns("0x490"))
    problem = usb_driver.change_driver(usb_driver.INSTALL, camera.instance)
    assert expected in problem and bool(problem) == bool(expected)


def test_only_switching_replaces_the_driver_of_the_manufacturer(
    monkeypatch: pytest.MonkeyPatch,
):
    from cameras import usb_driver
    from cameras.discovery import UsbDriver

    monkeypatch.setattr(usb_driver.sys, "platform", "win32")
    name = r"USB\VID_1E10&PID_3300&MI_00"
    vendors = UsbDriver(name + r"\1", "PGRUSBCam", 0, 0x1E10, _U3V)
    empty = UsbDriver(name + r"\2", None, 28, 0x1E10, _U3V)
    winusb = UsbDriver(name + r"\3", "WINUSB", 0, 0x1E10, _U3V)
    webcam = UsbDriver(r"USB\VID_1234&PID_0001\4", "usbvideo", 0, 0x1234)
    devices = [vendors, empty, winusb, webcam]
    monkeypatch.setattr(usb_driver, "windows_usb_drivers", returns(devices))
    assert usb_driver.cameras_to_switch() == [vendors]
    installed: list[str] = []
    monkeypatch.setattr(usb_driver, "_install_winusb", installed.append)
    for device in devices:
        usb_driver.run_as_administrator_part(usb_driver.SWITCH, device.instance)
    assert installed == [vendors.instance]


@pytest.mark.parametrize(
    ("packages", "software", "offered"),
    [
        ((), "FlyCapture2", True),
        ((), None, False),  # works with the manufacturer's software
        (("some-package",), "FlyCapture2", False),  # Camaconda can install it
    ],
)
def test_the_list_offers_to_do_without_missing_vendor_software(
    monkeypatch: pytest.MonkeyPatch,
    packages: tuple[str, ...],
    software: str | None,
    offered: bool,
):
    from cameras import usb_driver
    from cameras.discovery import UsbDriver

    monkeypatch.setattr("cameras.base.list_video_device_paths", list)
    monkeypatch.setattr(usb_driver.sys, "platform", "win32")
    monkeypatch.setattr(
        PointGreyCamera, "missing_packages", classmethod(returns(packages))
    )
    monkeypatch.setattr(
        PointGreyCamera, "missing_software", classmethod(returns(software))
    )
    blackfly = UsbDriver(r"USB\VID_1E10&PID_3300&MI_00\1", "PGRUSBCam", 0, 0x1E10, _U3V)
    unknown = UsbDriver(r"USB\VID_1234&PID_0001&MI_00\2", "vendor", 0, 0x1234, _U3V)
    monkeypatch.setattr(usb_driver, "windows_usb_drivers", returns([blackfly, unknown]))
    entries = {s.driver_for: s.description for s in list_sources() if s.replaces_driver}
    assert (blackfly.instance in entries) == offered
    assert unknown.instance in entries  # no camera type could use it otherwise
    assert all("Use without" in text for text in entries.values())


def test_seek_gets_one_entry_for_its_driver_and_packages(
    monkeypatch: pytest.MonkeyPatch,
):
    from cameras import base, usb_driver
    from cameras.discovery import UsbDriver

    monkeypatch.setattr("cameras.base.list_video_device_paths", list)
    monkeypatch.setattr(usb_driver.sys, "platform", "win32")
    monkeypatch.setattr(base, "connected_usb_vendor_ids", lambda: {0x289D})
    monkeypatch.setattr(base, "module_available", returns(False))
    seek = UsbDriver(r"USB\VID_289D&PID_0011&MI_00\1", None, 28, 0x289D)
    monkeypatch.setattr(usb_driver, "windows_usb_drivers", returns([seek]))
    entries = [s for s in list_sources() if s.install_packages or s.driver_for]
    assert len(entries) == 1
    assert entries[0].driver_for == seek.instance
    names = [base.package_name(p) for p in entries[0].install_packages]
    assert names == ["pyusb", "libusb"]
    monkeypatch.setattr(base, "module_available", returns(True))
    entries = [s for s in list_sources() if s.install_packages or s.driver_for]
    assert [s.install_packages for s in entries] == [()]


def test_network_cameras_join_the_list(monkeypatch: pytest.MonkeyPatch):
    from cameras import AravisCamera, base, list_network_sources
    from cameras.base import Source

    monkeypatch.setattr("cameras.base.list_video_device_paths", list)
    monkeypatch.setattr(base, "connected_usb_vendor_ids", set)
    camera = Source("aravis:net", "GigE camera")
    monkeypatch.setattr(AravisCamera, "list_sources", classmethod(returns([])))
    monkeypatch.setattr(
        AravisCamera, "list_network_sources", classmethod(returns([camera]))
    )
    assert camera not in list_sources()
    assert camera in list_sources(network=list_network_sources())
