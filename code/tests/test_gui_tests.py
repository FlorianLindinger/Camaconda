"""The camera test and performance test dialogs."""

import time
from collections.abc import Callable
from typing import TYPE_CHECKING

import pytest
from cameras.check import OK, Cancelled, Finding
from cameras.simulated import SIMULATED_KEY
from src.gui.performance_test import (
    Measurement,
    PerformanceTest,
    PerformanceTestDialog,
    StepTimes,
    conclusion,
)
from src.gui.sidebar.performance import LOW_POWER, PRESETS

from tests.helpers import returns, run_events_for

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow


def _wait_for(condition: Callable[[], bool], seconds: float = 20.0) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline
        run_events_for(0.05)


def _measured(
    name: str, fps: float, reply_ms: float, steps: dict[str, float] | None = None
) -> Measurement:
    return Measurement(name, fps, 40.0, reply_ms, 2 * reply_ms, 10.0, steps or {})


def test_conclusion_names_the_bottleneck_and_the_first_preset_that_helps():
    fast = _measured("Low power", 300, 10)
    assert "no change needed" in conclusion([_measured("Now", 100, 20), fast], 40)
    slow = _measured("Now", 45, 20, {"beam contours": 12.5, "colors": 3.0})
    text = conclusion([slow, _measured("Balanced", 44, 20), fast], 40)
    assert "processing the camera frames" in text
    assert "beam contours, 12.5 ms" in text
    assert "Suggestion: Low power." in text and "drawing" not in text
    text = conclusion([_measured("Now", 100, 280), _measured("A", 100, 150)], 40)
    assert "drawing the window" in text and "560 ms" in text
    assert "Suggestion: A. It helps, but is not enough alone." in text
    text = conclusion([_measured("Now", 30, 20), _measured("A", 25, 20)], 40)
    assert "No preset is better." in text


def test_step_times_leave_out_watched_calls_inside():
    class Work:
        def outer(self) -> int:
            time.sleep(0.02)
            self.inner()
            return 7

        def inner(self) -> None:
            time.sleep(0.1)

    work = Work()
    steps = StepTimes()
    steps.watch(work, "outer", "outer")
    steps.watch(work, "inner", "inner")
    assert work.outer() == 7
    totals = steps.take()
    assert totals["outer"][0] == totals["inner"][0] == 1
    assert totals["outer"][1] < 0.09 <= totals["inner"][1]
    steps.stop()
    assert work.outer() == 7 and not steps.take() and not vars(work)


def test_performance_test_measures_and_restores_everything(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    window.camera_manager._apply_camera_selection(SIMULATED_KEY)
    window.performance.display_fps_selector.set_and_trigger(17)
    rates = window.performance._values()
    candidates = [("Now", rates), (LOW_POWER, PRESETS[LOW_POWER])]
    monkeypatch.setattr(PerformanceTest, "_candidates", returns(candidates))
    _wait_for(lambda: window.acquisition.fps is not None)
    window.open_performance_test()
    dialog = window._report_dialog
    assert isinstance(dialog, PerformanceTestDialog)
    dialog.start_button.click()
    test = dialog._test
    assert test is not None and test.size == (640, 512) and test.bits == 16
    _wait_for(lambda: not dialog.running, 45)
    now, low = test.measurements
    assert now.processing_fps > 0 and now.reply_ms > 0
    assert "colors and readings" in now.step_ms
    assert 5 < low.screen_fps < 13  # this preset draws 10 per second
    text = dialog.report.toPlainText()
    assert "Low power" in text and "no change needed" in text or "Bottleneck" in text
    assert dialog.copy_button.isEnabled()
    assert window.settings.source == SIMULATED_KEY
    assert window.performance._values() == rates
    assert "_show" not in vars(window.acquisition)
    dialog.close()


def test_closing_the_performance_test_restores_the_source_and_rates(
    window: "MainWindow",
):
    rates = window.performance._values()
    window.open_performance_test()
    dialog = window._report_dialog
    assert isinstance(dialog, PerformanceTestDialog)
    dialog.start_button.click()
    _wait_for(lambda: window.settings.source.startswith("benchmark:"))
    window.performance.apply(LOW_POWER)
    dialog.close()
    assert not dialog.running and window.settings.source == ""
    assert window.performance._values() == rates


def test_camera_test_disconnects_asks_and_connects_again(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    from src.gui import camera_test

    answers: list[bool] = []

    class Stub(camera_test.CameraTest):
        def run(self) -> list[Finding]:
            assert not window.acquisition.camera.connected
            assert self._ask is not None
            while not self.cancelled:
                answers.append(self._ask("Cover the camera"))
                if answers[-1]:
                    self._add(OK, "Dark image", "dark")
                    return self.findings
            raise Cancelled

    monkeypatch.setattr(camera_test, "CameraTest", Stub)
    window.open_camera_test()
    dialog = window._report_dialog
    assert isinstance(dialog, camera_test.CameraTestDialog)
    dialog.start_button.click()
    assert dialog.report.toPlainText() == "Select a camera first."
    window.camera_manager._apply_camera_selection(SIMULATED_KEY)
    _wait_for(lambda: window.acquisition.camera.connected)
    window.state.active_operations.add("recording")
    dialog.start_button.click()
    assert "Stop the running capture" in dialog.report.toPlainText()
    window.state.active_operations.clear()

    dialog.guided_checkbox.setChecked(True)
    dialog.start_button.click()
    assert window.settings.source == ""
    _wait_for(dialog.instruction_row.isVisible)
    assert dialog.instruction.text() == "Cover the camera"
    dialog._give_answer(True)
    _wait_for(lambda: not dialog.running)
    text = dialog.report.toPlainText()
    assert "[ok] Dark image: dark" in text and "Result: 0 failed" in text
    assert "simulated beam" in text
    assert window.settings.source == SIMULATED_KEY

    dialog.start_button.click()
    _wait_for(dialog.instruction_row.isVisible)
    dialog.close()  # cancels
    _wait_for(lambda: not dialog.running)
    assert answers == [True, False]
    assert window.settings.source == SIMULATED_KEY


def test_performance_command_rejects_unusable_sizes(
    capsys: pytest.CaptureFixture[str],
):
    from src.performance_test import main

    for size, message in (("large", "1920x1200"), ("8x8", "too small")):
        with pytest.raises(SystemExit):
            main(["--size", size])
        assert message in capsys.readouterr().err
