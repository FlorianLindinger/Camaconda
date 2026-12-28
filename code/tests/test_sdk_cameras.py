"""Cameras of manufacturers whose hardware is not at hand, with imitated SDK modules.

They check the calls that Camaconda makes, and what happens without a frame, camera or
driver. Whether the real SDK behaves like this only shows a real camera.
"""

import sys
import types
from collections.abc import Callable, Generator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pytest
from cameras import create_camera
from cameras.sdk_camera import SdkCamera

from tests.helpers import returns

if TYPE_CHECKING:
    from typing_extensions import Self

SERIAL = "4711"
FRAME = np.arange(12, dtype=np.uint16).reshape(3, 4) + 300


class _Log:
    """What the imitated camera was told to do; ``unplugged`` makes its frames fail."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.unplugged = False

    def note(self, name: str) -> Callable[..., None]:
        def call(*_arguments: object) -> None:
            self.calls.append(name)

        return call

    def frame(self, value: object) -> object:
        if self.unplugged:
            raise TimeoutError("no frame")
        return value


class _Node:
    """One camera setting, as vmbpy and IDS peak offer it (get/set) and harvesters (value)."""

    def __init__(self, value: object, low: float = 0.0, high: float = 0.0) -> None:
        self.value, self.min, self.max = value, low, high
        self.symbolics = ("Mono8", "Mono12", "Mono12p")

    def get(self) -> object:
        return self.value

    def set(self, value: object) -> None:
        self.value = value

    def get_range(self) -> tuple[float, float]:
        return self.min, self.max

    # the names of IDS peak
    Value = get
    SetValue = set
    SetCurrentEntry = set

    def Minimum(self) -> float:
        return self.min

    def Maximum(self) -> float:
        return self.max

    def Entries(self) -> list[types.SimpleNamespace]:
        entries = {"Mono8": "ok", "Mono12": "ok", "Mono16": "missing"}
        return [
            types.SimpleNamespace(
                SymbolicValue=returns(name), AccessStatus=returns(status)
            )
            for name, status in entries.items()
        ]


def _nodes() -> dict[str, _Node]:
    return {
        "PixelFormat": _Node("Mono8"),
        "ExposureAuto": _Node("Continuous"),
        "GainAuto": _Node("Continuous"),
        "ExposureTime": _Node(1000.0, 20.0, 1e6),
        "Gain": _Node(0.0, 0.0, 24.0),
        "SensorPixelWidth": _Node(3.45),
        "BinningHorizontal": _Node(2),
    }


@pytest.fixture
def log() -> _Log:
    return _Log()


def _install(monkeypatch: pytest.MonkeyPatch, name: str, **contents: object) -> None:
    """Make ``name`` importable, with these attributes."""
    module = types.ModuleType(name)
    vars(module).update(contents)
    monkeypatch.setitem(sys.modules, name, module)


@contextmanager
def _logged(log: _Log, name: str, value: object) -> Generator[object, None, None]:
    log.calls.append(f"{name} open")
    yield value
    log.calls.append(f"{name} closed")


def _allied(
    monkeypatch: pytest.MonkeyPatch, log: _Log, tmp_path: Path
) -> dict[str, _Node]:
    nodes = _nodes()

    class FakeCamera(types.SimpleNamespace):
        def __enter__(self) -> None:
            log.calls.append("camera open")

        def __exit__(self, *_error: object) -> None:
            log.calls.append("camera closed")

    class FakeSystem(types.SimpleNamespace):
        def get_all_cameras(self) -> list[FakeCamera]:
            return [camera]

        def __enter__(self) -> "Self":
            log.calls.append("SDK open")
            return self

        def __exit__(self, *_error: object) -> None:
            log.calls.append("SDK closed")

    def set_format(name: str) -> None:
        nodes["PixelFormat"].set(name.split(".")[-1])

    def get_frame(timeout_ms: int) -> object:  # vmbpy adds a channel axis
        return log.frame(
            types.SimpleNamespace(as_numpy_ndarray=returns(FRAME[:, :, None]))
        )

    camera = FakeCamera(
        get_serial=returns(SERIAL),
        get_id=returns("DEV_1"),
        get_model=returns("Model X"),
        get_pixel_formats=returns(("PixelFormat.Mono8", "PixelFormat.Mono12")),
        set_pixel_format=set_format,
        get_frame=get_frame,
        **{name: node for name, node in nodes.items() if name != "PixelFormat"},
    )
    system = FakeSystem()
    _install(
        monkeypatch,
        "vmbpy",
        VmbSystem=types.SimpleNamespace(get_instance=returns(system)),
    )
    return nodes


def _genicam(
    monkeypatch: pytest.MonkeyPatch, log: _Log, tmp_path: Path
) -> dict[str, _Node]:
    nodes = _nodes()
    component = types.SimpleNamespace(data=FRAME.ravel(), height=3, width=4)
    payload = types.SimpleNamespace(components=[component])
    node_map = types.SimpleNamespace(DeviceModelName=_Node("Model X"), **nodes)

    def fetch(timeout: float) -> AbstractContextManager[object]:
        buffer = log.frame(types.SimpleNamespace(payload=payload))
        return _logged(log, "buffer", buffer)

    acquirer = types.SimpleNamespace(
        remote_device=types.SimpleNamespace(node_map=node_map),
        start=log.note("camera open"),
        stop=log.note("stop"),
        destroy=log.note("camera closed"),
        fetch=fetch,
    )

    def create(search: dict[str, str]) -> types.SimpleNamespace:
        if search != {"serial_number": SERIAL}:
            raise ValueError("no such camera")
        return acquirer

    def harvester() -> types.SimpleNamespace:
        log.calls.append("SDK open")
        info = types.SimpleNamespace(serial_number=SERIAL, vendor="", model="Model X")
        return types.SimpleNamespace(
            add_file=log.note("producer"),
            update=log.note("update"),
            device_info_list=[info],
            create=create,
            reset=log.note("SDK closed"),
        )

    _install(monkeypatch, "harvesters")
    _install(monkeypatch, "harvesters.core", Harvester=harvester)
    (tmp_path / "producer.cti").touch()
    monkeypatch.setenv("GENICAM_GENTL64_PATH", str(tmp_path))
    return nodes


def _ids(
    monkeypatch: pytest.MonkeyPatch, log: _Log, tmp_path: Path
) -> dict[str, _Node]:
    nodes = _nodes()
    commands = {
        "PayloadSize": _Node(24),
        "TLParamsLocked": _Node(0),
        "AcquisitionStart": types.SimpleNamespace(Execute=log.note("camera open")),
        "AcquisitionStop": types.SimpleNamespace(Execute=log.note("camera closed")),
    }

    def wait_for_buffer(_timeout_ms: int) -> object:
        return log.frame("buffer")

    stream = types.SimpleNamespace(
        NumBuffersAnnouncedMinRequired=returns(1),
        AllocAndAnnounceBuffer=returns("buffer"),
        QueueBuffer=log.note("queue"),
        StartAcquisition=log.note("start"),
        WaitForFinishedBuffer=wait_for_buffer,
        KillWait=log.note("kill wait"),
        StopAcquisition=log.note("stop"),
        Flush=log.note("flush"),
        AnnouncedBuffers=returns(["buffer"] * 3),
        RevokeBuffer=log.note("revoke"),
    )
    remote = types.SimpleNamespace(
        NodeMaps=returns([types.SimpleNamespace(FindNode={**nodes, **commands}.get)])
    )
    device = types.SimpleNamespace(
        RemoteDevice=returns(remote),
        DataStreams=returns([types.SimpleNamespace(OpenDataStream=returns(stream))]),
    )
    found = types.SimpleNamespace(
        SerialNumber=returns(SERIAL),
        ModelName=returns("Model X"),
        OpenDevice=returns(device),
    )
    manager = types.SimpleNamespace(Update=log.note("update"), Devices=returns([found]))
    image = types.SimpleNamespace(
        Height=returns(3),
        Width=returns(4),
        get_numpy_1D=lambda: FRAME.view(np.uint8).ravel(),
    )
    _install(
        monkeypatch,
        "ids_peak",
        ids_peak=types.SimpleNamespace(
            Library=types.SimpleNamespace(
                Initialize=log.note("SDK open"), Close=log.note("SDK closed")
            ),
            DeviceManager=types.SimpleNamespace(Instance=returns(manager)),
            DeviceAccessType_Control=1,
            NodeAccessStatus_NotAvailable="missing",
            NodeAccessStatus_NotImplemented="missing",
            AcquisitionStopMode_Default=0,
            DataStreamFlushMode_DiscardAll=0,
        ),
        ids_peak_ipl_extension=types.SimpleNamespace(BufferToImage=returns(image)),
    )
    return nodes


SDKS = {
    "alliedvision:": _allied,
    "genicam:": _genicam,
    "idspeak:": _ids,
}


@pytest.fixture(params=SDKS)
def sdk(
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
    log: _Log,
    tmp_path: Path,
) -> tuple[str, dict[str, _Node]]:
    """Each imitated SDK: the start of its keys, and the settings of its camera."""
    return request.param, SDKS[request.param](monkeypatch, log, tmp_path)


def _camera(key: str) -> SdkCamera:
    camera = create_camera(key)
    assert isinstance(camera, SdkCamera)
    return camera


def test_a_genicam_style_camera_from_the_list_to_a_frame(
    sdk: tuple[str, dict[str, _Node]], log: _Log
):
    prefix, nodes = sdk
    camera = _camera(prefix + SERIAL)
    assert camera.missing_software() is None
    assert [source.key for source in camera.list_sources()] == [prefix + SERIAL]
    assert log.calls.count("SDK open") == log.calls.count("SDK closed") == 1

    assert camera.read() is None  # not open yet
    camera.requested_bit_depth = 12
    camera.open()
    assert nodes["PixelFormat"].value == "Mono12" and camera.full_scale == 4095.0
    assert camera.bit_depths == (8, 12)
    assert nodes["ExposureAuto"].value == nodes["GainAuto"].value == "Off"
    assert camera.exposure_limits() == (20.0, 1e6)
    assert camera.gain_limits() == (0.0, 24.0)
    assert camera.pixel_size_um == 6.9  # two sensor pixels per image pixel
    assert "Model X" in camera.description
    np.testing.assert_array_equal(camera.read(), FRAME)
    camera.set_exposure(250)
    camera.set_gain(3)
    assert (nodes["ExposureTime"].value, nodes["Gain"].value) == (250.0, 3.0)

    camera.close()
    assert camera.read() is None
    assert log.calls.count("camera open") == log.calls.count("camera closed") == 1
    assert log.calls.count("SDK open") == log.calls.count("SDK closed") == 2
    camera.close()  # harmless
    camera.set_exposure(1)
    assert nodes["ExposureTime"].value == 250.0


def test_a_lost_connection_gives_no_frame_and_can_be_closed(
    sdk: tuple[str, dict[str, _Node]], log: _Log
):
    camera = _camera(sdk[0] + SERIAL)
    camera.open()
    log.unplugged = True
    assert camera.read() is None
    log.unplugged = False
    np.testing.assert_array_equal(camera.read(), FRAME)  # plugged in again
    camera.close()
    assert log.calls.count("SDK open") == log.calls.count("SDK closed")


def test_a_camera_that_is_gone_leaves_the_sdk_closed(
    sdk: tuple[str, dict[str, _Node]], log: _Log
):
    camera = _camera(sdk[0] + "1")
    with pytest.raises((ConnectionError, ValueError), match=r"serial 1|no such"):
        camera.open()
    camera.close()  # the app does this after every failed start
    assert log.calls.count("SDK open") == log.calls.count("SDK closed") == 1


def test_genicam_without_a_producer_says_so(
    monkeypatch: pytest.MonkeyPatch, log: _Log, tmp_path: Path
):
    _genicam(monkeypatch, log, tmp_path)
    monkeypatch.setenv("GENICAM_GENTL64_PATH", str(tmp_path / "missing"))
    camera = _camera("genicam:" + SERIAL)
    assert "GenTL producer" in str(camera.missing_software())
    with pytest.raises(ConnectionError, match="producer"):
        camera.open()
    assert log.calls == []


def test_ids_reads_one_byte_per_pixel_too(
    monkeypatch: pytest.MonkeyPatch, log: _Log, tmp_path: Path
):
    _ids(monkeypatch, log, tmp_path)
    monkeypatch.setattr(sys.modules[__name__], "FRAME", FRAME.astype(np.uint8))
    camera = _camera("idspeak:" + SERIAL)
    camera.open()
    image = camera.read()
    assert image is not None and image.dtype == np.uint8
    np.testing.assert_array_equal(image, FRAME)


def test_thorlabs_from_the_list_to_a_frame(monkeypatch: pytest.MonkeyPatch, log: _Log):
    from cameras.thorlabs_scientific import camera as module

    def to_decibels(gain: float) -> float:
        return gain / 10

    def from_decibels(gain: float) -> int:
        return round(gain * 10)

    sdk_camera = types.SimpleNamespace(
        model="CS165MU",
        bit_depth=10,
        sensor_pixel_width_um=3.45,
        exposure_time_range_us=(40, 26_843_432),
        gain_range=(0, 480),
        convert_gain_to_decibels=to_decibels,
        convert_decibels_to_gain=from_decibels,
        image_height_pixels=3,
        image_width_pixels=4,
        arm=log.note("arm"),
        issue_software_trigger=log.note("trigger"),
        get_pending_frame_or_null=lambda: (
            None if log.unplugged else types.SimpleNamespace(image_buffer=FRAME.ravel())
        ),
        disarm=log.note("disarm"),
        dispose=log.note("dispose"),
    )

    def make_sdk() -> types.SimpleNamespace:
        log.calls.append("SDK open")
        return types.SimpleNamespace(
            discover_available_cameras=returns([SERIAL]),
            open_camera=returns(sdk_camera),
        )

    _install(monkeypatch, "thorlabs_tsi_sdk")
    _install(monkeypatch, "thorlabs_tsi_sdk.tl_camera", TLCameraSDK=make_sdk)
    monkeypatch.setattr(module, "_SDK_INSTANCE", [])
    camera = _camera("thorlabs:" + SERIAL)
    assert [source.key for source in camera.list_sources()] == ["thorlabs:" + SERIAL]
    camera.open()
    assert log.calls == ["SDK open", "arm", "trigger"]  # it may only be opened once
    assert camera.full_scale == 1023.0 and camera.pixel_size_um == 3.45
    assert camera.exposure_limits() == (40.0, 26_843_432.0)
    assert camera.gain_limits() == (0.0, 48.0)
    np.testing.assert_array_equal(camera.read(), FRAME)
    camera.set_exposure(99.6)
    camera.set_gain(12)
    assert (sdk_camera.exposure_time_us, sdk_camera.gain) == (100, 120)
    log.unplugged = True
    assert camera.read() is None
    camera.close()
    assert log.calls[-2:] == ["disarm", "dispose"] and camera.read() is None


def test_thorlabs_without_gain_leaves_it_alone():
    from cameras.thorlabs_scientific import ThorlabsScientificCamera

    camera = ThorlabsScientificCamera(SERIAL)
    sdk_camera = types.SimpleNamespace()
    camera._camera = sdk_camera
    camera.set_gain(3)
    assert not hasattr(sdk_camera, "gain")
