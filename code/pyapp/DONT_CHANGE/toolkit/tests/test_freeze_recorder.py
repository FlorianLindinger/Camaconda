"""The record of what the program does while its window does not respond."""

from __future__ import annotations

import time
from typing import Callable

import pytest
from PySide6.QtWidgets import QApplication

from .. import freeze_recorder
from ..freeze_recorder import FreezeRecorder
from ..testing import run_events_for, run_events_until


def _busy_with_a_slow_calculation(until: Callable[[], bool]) -> None:
    """Blocks the event loop; a fixed time can end before a busy PC has recorded it."""
    deadline = time.monotonic() + 20
    while not until() and time.monotonic() < deadline:
        time.sleep(0.05)


def test_freeze_is_recorded_once_with_its_function(
    qapp: QApplication, capsys: pytest.CaptureFixture[str]
):
    recorder = FreezeRecorder(limit_s=1, start_limit_s=1)
    recorder.start()
    run_events_for(1.2)  # responds: nothing to record
    assert "not responded" not in capsys.readouterr().out
    printed: list[str] = []

    def has_printed(text: str) -> bool:
        printed.append(capsys.readouterr().out)
        return text in "".join(printed)

    _busy_with_a_slow_calculation(lambda: has_printed("not responded"))
    run_events_until(lambda: has_printed("responds again"))
    recorder.stop()
    output = "".join(printed) + capsys.readouterr().out
    assert output.count("The window has not responded for 1 s") == 1
    assert output.count("The window responds again after") == 1
    main_thread = output.split("MainThread", 1)[1].split("\n\n")[0]
    assert "_busy_with_a_slow_calculation" in main_thread


def test_titles_are_set_again_once_after_a_freeze(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
):
    calls: list[str] = []
    monkeypatch.setattr(freeze_recorder, "_TITLE_DELAY_MS", 0)
    monkeypatch.setattr(
        freeze_recorder, "_set_titles_again", lambda: calls.append("set")
    )
    recorder = FreezeRecorder(limit_s=1, start_limit_s=1)
    recorder.start()
    run_events_for(0.8)
    assert not calls
    _busy_with_a_slow_calculation(lambda: recorder._frozen)
    run_events_until(lambda: bool(calls))
    run_events_for(0.3)
    recorder.stop()
    assert calls == ["set"]


def test_sleep_of_the_computer_is_no_freeze(
    qapp: QApplication,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(freeze_recorder, "_SLEEP_MARGIN_S", -1.0)  # every wait
    recorder = FreezeRecorder(limit_s=0.2, start_limit_s=0.2)
    recorder.start()
    time.sleep(1.2)
    recorder.stop()
    assert "not responded" not in capsys.readouterr().out


def test_stop_ends_the_thread_during_a_freeze(qapp: QApplication):
    recorder = FreezeRecorder(limit_s=0.1, start_limit_s=0.1)
    recorder.start()
    time.sleep(1.0)  # frozen: no event loop
    recorder.stop()
    recorder._thread.join(timeout=30)  # stop() waits only 1 s, too short on a busy PC
    assert not recorder._thread.is_alive()
