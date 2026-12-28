"""Presets of the update rates, the battery option and the screen rate limit."""

from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING

import numpy as np
import pyapp_api
import pytest
from PySide6.QtWidgets import QApplication
from src.gui.bottom_bar import BarPlacement
from src.gui.sidebar.performance import (
    BALANCED,
    CUSTOM,
    LOW_POWER,
    MAXIMUM_FPS,
    PRESETS,
    SHORT_NAMES,
)

from tests.helpers import records, returns, run_events_for, saved_in

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow


def test_presets_set_every_rate_and_follow_manual_changes(window: "MainWindow"):
    controls, settings = window.performance, window.settings
    assert controls._values() == pytest.approx(PRESETS[BALANCED], abs=0.05)
    controls.refresh()
    assert controls.preset_dropdown.get() == BALANCED
    controls.preset_dropdown.set_and_trigger(LOW_POWER)
    assert controls._values() == PRESETS[LOW_POWER]
    assert (settings.display_max_fps, settings.fit_rate_hz) == (10, 2)
    assert (settings.d4s_rate_hz, settings.contour_rate_hz) == (2, 5)
    window.fit_controls.fit_rate_selector.set_and_trigger(7)
    controls.refresh()
    assert controls.preset_dropdown.get() == CUSTOM
    controls.preset_dropdown.set_and_trigger(BALANCED)
    assert controls.preset_dropdown.widget.findText(CUSTOM) == -1


def test_bar_button_cycles_through_the_presets(window: "MainWindow"):
    place = window.bar_controls.button_places["performance"]
    button = window.bars.status_performance_button.widget
    assert place.get() == BarPlacement.OFF
    place.set_and_trigger(BarPlacement.BOTTOM)
    run_events_for(0.1)
    assert not button.isHidden() and "Bal" in button.text()
    seen: list[str] = []
    for _ in range(3):
        button.click()
        seen.append(window.performance.preset_dropdown.get())
        assert SHORT_NAMES[seen[-1]] in button.text() and seen[-1] in button.toolTip()
    assert seen == [MAXIMUM_FPS, LOW_POWER, BALANCED]
    window.fit_controls.fit_rate_selector.set_and_trigger(7)
    button.click()  # from custom values
    assert window.performance.preset_dropdown.get() == BALANCED


def test_low_power_on_battery_ends_when_plugged_in(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    controls = window.performance
    fit = window.fit_controls.fit_rate_selector

    def supply(*, battery: bool) -> None:
        monkeypatch.setattr(pyapp_api, "on_battery", returns(battery))
        controls.refresh()

    supply(battery=True)
    assert controls.preset_dropdown.get() == BALANCED  # not chosen: off by default
    fit.set_and_trigger(8)
    before = controls._values()
    controls.battery_checkbox.set_and_trigger(True)  # applies at once
    assert controls.preset_dropdown.get() == LOW_POWER
    supply(battery=False)
    assert controls._values() == before

    supply(battery=True)
    fit.set_and_trigger(4)  # by hand: stays, the others go back
    supply(battery=False)
    assert fit.get() == 4
    assert controls.display_fps_selector.get() == 0

    supply(battery=True)
    controls.preset_dropdown.set_and_trigger(MAXIMUM_FPS)  # a preset by hand stays
    supply(battery=False)
    assert controls.preset_dropdown.get() == MAXIMUM_FPS


def test_low_power_on_battery_is_not_saved_as_the_users_rates(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from src.gui.main_window import MainWindow

    monkeypatch.setattr(pyapp_api, "on_battery", returns(True))
    window = MainWindow(open_profile=saved_in(tmp_path / "state"))
    run_events_for(0.1)  # the start restores the saved values
    window.fit_controls.fit_rate_selector.set_and_trigger(8)
    window.performance.battery_checkbox.set_and_trigger(True)
    window.performance.refresh()
    assert window.settings.fit_rate_hz == 2
    window.close()

    monkeypatch.setattr(pyapp_api, "on_battery", returns(False))
    window = MainWindow(open_profile=saved_in(tmp_path / "state"))
    try:
        run_events_for(0.1)
        assert window.performance.battery_checkbox.get()
        assert window.settings.fit_rate_hz == 8
    finally:
        window.close()


def test_image_is_drawn_once_per_frame_and_up_to_the_screen_limit(
    window: "MainWindow", monkeypatch: pytest.MonkeyPatch
):
    from src.gui import main_window

    window._image_update_timer.stop()
    window.settings.image_shown = True
    drawn: list[tuple[object, ...]] = []
    monkeypatch.setattr(window, "_repaint_image", records(drawn))
    now = 100.0
    clock = SimpleNamespace(perf_counter=lambda: now)  # not that of the other threads
    monkeypatch.setattr(main_window, "time", clock)
    shared = window.shared

    def new_frame() -> None:
        window.update_image()  # before its colors are ready: nothing to draw yet
        shared.display_frame.set(np.zeros((4, 4)))
        window.update_image()
        shared.display_rgb.set(np.zeros((4, 4, 3), np.uint8))
        window.update_image()

    new_frame()
    drawn.clear()
    for _ in range(10):
        now += 0.02
        new_frame()
    assert len(drawn) == 10
    window.settings.display_max_fps = 10
    drawn.clear()
    for _ in range(50):  # 1 s
        now += 0.02
        new_frame()
    assert 9 <= len(drawn) <= 12
    window.settings.image_shown = False  # side panels follow the analyzed frames
    window.settings.display_max_fps = 0
    drawn.clear()
    now += 1
    new_frame()
    assert drawn
