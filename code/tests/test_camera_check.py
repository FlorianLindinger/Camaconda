"""The camera test (``cameras/check.py``) with a camera that has known faults."""

import time
from collections import deque
from collections.abc import Callable
from typing import ClassVar

import numpy as np
import pytest
from cameras import Camera, Source, check
from cameras.check import FAILED, OK, SKIPPED, WARNING, CameraTest, Cancelled, Finding

from tests.helpers import returns

FPS = 250.0


class FakeCamera(Camera):
    """Sends frames at a fixed rate; exposure changes arrive ``late`` frames later."""

    type_name = "fake"
    exposure_unit = "µs"
    serial_number = "12345678"
    wait_after_open_s = 0.0
    reconnect_after_no_frames_s = 0.3
    late = 2
    reuse = False
    dark = 0
    light = 0.05  # counts per µs
    unplugged = False
    instances: "ClassVar[list[FakeCamera]]"

    def __init__(self) -> None:
        self.instances.append(self)
        self.exposure = 1000.0
        self.closed = 0
        self._pending: deque[float] = deque([self.exposure] * self.late)
        self._number = 0
        self._start = 0.0
        self._buffer = np.zeros((40, 60), np.uint8)

    def open(self) -> None:
        if self.unplugged:
            raise ConnectionError(f"camera {self.serial_number} is gone")
        self._start = time.perf_counter()

    def read(self) -> np.ndarray | None:
        if self.unplugged:
            raise OSError("no device")
        due = self._start + self._number / FPS
        while time.perf_counter() < due:
            time.sleep(0.0005)
        self._number += 1
        self._pending.append(self.exposure)
        level = self.dark + self.light * self._pending.popleft()
        frame = self._buffer if self.reuse else self._buffer.copy()
        frame[:] = np.clip(level, 0, 255)
        frame[0, 0] = self._number % 7  # no frame equals the one before
        return frame

    def set_exposure(self, value: float) -> None:
        self.exposure = value

    def actual_exposure(self) -> float | None:
        return self.exposure

    def exposure_limits(self) -> tuple[float, float] | None:
        return 10.0, 100_000.0

    def close(self) -> None:
        self.closed += 1


@pytest.fixture
def camera_type(monkeypatch: pytest.MonkeyPatch) -> type[FakeCamera]:
    class Fake(FakeCamera):
        instances: ClassVar[list[FakeCamera]] = []

    def create(_key: str) -> Camera:
        return Fake()

    source = Source("fake:12345678", "Fake")
    monkeypatch.setattr(check, "create_camera", create)
    monkeypatch.setattr(check, "list_sources", returns([source]))
    monkeypatch.setattr(check, "list_network_sources", dict)
    return Fake


def _test(ask: Callable[[str], bool] | None = None) -> dict[str, Finding]:
    test = CameraTest("fake:12345678", report=lambda _f: None, ask=ask, stream_s=0.3)
    findings = test.run()
    assert not any("12345678" in finding.text for finding in findings)
    return {finding.title: finding for finding in findings}


def test_working_camera_passes_and_keeps_its_exposure(camera_type: type[FakeCamera]):
    camera_type.control_settling_frames = 2
    findings = _test()
    # a busy test computer can delay frames
    statuses = {
        title: f.status for title, f in findings.items() if "Missing" not in title
    }
    assert set(statuses.values()) == {OK, SKIPPED}, findings
    assert statuses["Gain"] == SKIPPED  # this camera has none
    assert "60 × 40 pixels, uint8" in findings["Image format"].text
    assert "at most 2 old frames" in findings["Exposure delay"].text
    first, second = [c for c in camera_type.instances if c.closed]
    assert first.exposure == 1000.0
    assert first.closed == 2 and second.closed == 1


def test_old_frames_after_a_change_give_the_needed_setting(
    camera_type: type[FakeCamera],
):
    camera_type.late = 4
    camera_type.control_settling_frames = 1
    finding = _test()["Exposure delay"]
    assert finding.status == FAILED
    assert finding.text.endswith("Set control_settling_frames = 4")


def test_small_beam_shows_the_effect_of_the_exposure(
    camera_type: type[FakeCamera], monkeypatch: pytest.MonkeyPatch
):
    read = FakeCamera.read

    def read_spot(self: FakeCamera) -> np.ndarray | None:
        frame = read(self)
        if frame is not None:
            frame[5:, :] = 0  # the light only reaches a corner
            frame[:, 5:] = 0
        return frame

    monkeypatch.setattr(camera_type, "read", read_spot)
    camera_type.control_settling_frames = 2
    findings = _test()
    assert findings["Exposure effect"].status == OK
    assert findings["Exposure delay"].status == OK


def test_exposure_without_effect_and_reused_memory_are_reported(
    camera_type: type[FakeCamera],
):
    camera_type.light = 0.0
    camera_type.reuse = True
    findings = _test()
    assert findings["Exposure effect"].status == WARNING
    assert "Exposure delay" not in findings
    assert findings["Frame memory"].status == FAILED


def test_error_in_one_step_does_not_end_the_test(
    camera_type: type[FakeCamera], monkeypatch: pytest.MonkeyPatch
):
    def fail(_self: FakeCamera, _value: float) -> None:
        raise RuntimeError("write to 12345678 refused")

    monkeypatch.setattr(camera_type, "set_exposure", fail)
    findings = _test()
    assert findings["Exposure"].status == FAILED
    assert "RuntimeError: write to (serial number) refused" in findings["Exposure"].text
    assert findings["Reopening"].status == OK


def test_guided_steps_suggest_the_signal_scale(camera_type: type[FakeCamera]):
    camera_type.dark = 20

    def follow(instruction: str) -> bool:
        if "Block" in instruction:
            camera_type.light = 0.0
        elif "Saturate" in instruction:
            camera_type.light = 0.0
            camera_type.dark = 240  # the sensor ends below 255
        elif "Unplug" in instruction:
            camera_type.unplugged = True
        else:
            camera_type.unplugged = False
        return True

    findings = _test(follow)
    assert findings["Dark image"].status == WARNING
    assert findings["Dark image"].text.endswith("set zero_level = 20")
    assert findings["Saturation"].text.endswith("Set full_scale = 240")
    assert findings["Unplugging"].text == "read() raised OSError"
    assert findings["Plugging in"].status == OK


def test_missing_camera_and_cancel_close_everything(camera_type: type[FakeCamera]):
    camera_type.unplugged = True
    findings = _test()
    assert findings["Connection"].status == FAILED
    assert "Frames" not in findings and camera_type.instances[-1].closed
    camera_type.unplugged = False
    test = CameraTest("fake:12345678", report=lambda _f: test.cancel())
    with pytest.raises(Cancelled):
        test.run()
    assert all(c.closed for c in camera_type.instances)


def test_late_frames_are_not_counted_as_missing():
    late = np.array([1, 1, 3, 0.1, 0.1, 1, 1])  # two waited in the queue
    assert check._missing_frames(late, 1.0) == 0
    lost = np.array([1, 1, 3, 1, 1, 2, 1, 4])
    assert check._missing_frames(lost, 1.0) == 2 + 1 + 3


def test_command_tests_the_simulated_beam(capsys: pytest.CaptureFixture[str]):
    assert check.main(["--simulate", "--seconds", "0.5"]) == 0
    output = capsys.readouterr().out
    assert "Camera type: simulated beam" in output
    assert "[ok] Reopening" in output and "Result: 0 failed" in output


def _answers(monkeypatch: pytest.MonkeyPatch, *answers: str) -> None:
    left = iter(answers)

    def answer(_prompt: str) -> str:
        return next(left)

    monkeypatch.setattr("builtins.input", answer)


def test_command_asks_for_the_camera(
    camera_type: type[FakeCamera],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    monkeypatch.setattr(camera_type, "control_settling_frames", 2)
    _answers(monkeypatch, "7", "", "1", "n")  # not in the list, search again, camera
    assert check.main(["--choose", "--seconds", "0.5"]) == 0
    output = capsys.readouterr().out
    assert '"7" is not in the list' in output
    assert output.count("[1] Fake") == 3
    assert "[ok] Reopening" in output and "Dark image" not in output

    _answers(monkeypatch, "q")
    tested = len(camera_type.instances)
    assert check.main(["--choose"]) == 2
    assert len(camera_type.instances) == tested


def test_command_finds_cameras_of_a_folder_that_is_not_registered(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    from cameras import base
    from cameras.template_company_series.camera import YourCompanyYourSeriesCamera

    monkeypatch.setattr(base, "_camera_types", list(base._camera_types))
    devices = [("Webcam", "path a"), ("New Beam Camera", "path b")]
    monkeypatch.setattr(base, "list_video_device_paths", returns(devices))
    monkeypatch.setattr(base, "list_video_devices", returns([n for n, _ in devices]))
    monkeypatch.setattr(check, "list_network_sources", dict)

    folder = "template_company_series"
    _answers(monkeypatch, "q")
    assert check.main(["--type", folder]) == 2
    output = capsys.readouterr().out
    assert "No camera found" in output and "DEVICE_NAME_HINTS" in output

    monkeypatch.setattr(YourCompanyYourSeriesCamera, "device_name_hints", ("beam",))
    assert check.main(["--type", folder, "--list"]) == 0
    output = capsys.readouterr().out
    assert "New Beam Camera" in output and "Webcam" not in output

    assert check.main(["--type", "no_such_folder"]) == 2
