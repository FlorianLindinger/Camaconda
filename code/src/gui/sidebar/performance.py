"""Sidebar "Performance" settings: presets of the update rates, and those on battery."""

from __future__ import annotations  # MainWindow only in annotations: see TYPE_CHECKING

import logging
from typing import TYPE_CHECKING

from pyapp.DONT_CHANGE.toolkit.buttons import Button
from pyapp.DONT_CHANGE.toolkit.choices import Checkbox, Dropdown
from pyapp.DONT_CHANGE.toolkit.number_fields import FloatSelector, IntSelector
from pyapp.DONT_CHANGE.toolkit.sidebar import CollapsibleSection
from PySide6.QtCore import QTimer
from src import config
from src.core import power

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow

log = logging.getLogger(__name__)

BALANCED = "Balanced"
MAXIMUM_FPS = "Maximum FPS"
LOW_POWER = "Low power"
CUSTOM = "Custom"  # shown while the values fit no preset

#: on the bar button
SHORT_NAMES = {BALANCED: "Bal", MAXIMUM_FPS: "FPS", LOW_POWER: "Low", CUSTOM: "Cust"}

#: per second at most, 0: unlimited. In the order of `PerformanceControls.fields`
PRESETS: dict[str, tuple[float, ...]] = {
    BALANCED: (
        0,
        config.CONTOUR_MAX_RATE_HZ,
        config.FIT_MAX_RATE_HZ,
        config.D4S_MAX_RATE_HZ,
        config.D80_MAX_RATE_HZ,
        1 / config.METRICS_PLOT_REFRESH_S,
        1 / config.PROFILE_PLOT_REFRESH_S,
        1 / config.PROFILE_PLOT_REFRESH_S,
        1 / config.HEIGHT_MAP_REFRESH_S,
    ),
    MAXIMUM_FPS: (30, 5, 5, 2, 1, 5, 10, 10, 10),
    LOW_POWER: (10, 5, 2, 2, 1, 3, 5, 5, 5),
}


class PerformanceControls:
    """Sets the update rates together. The camera's own frame rate stays free."""

    def __init__(self, window: MainWindow) -> None:
        self._window = window
        self._on_battery = False
        self._before: tuple[float, ...] | None = None  # while saving power on battery
        self.preset_dropdown = Dropdown(PRESETS, self.apply, label="Preset")
        self.preset_dropdown.restore_closed_state = False  # the rates are saved
        self.preset_dropdown.setToolTip(
            "Sets how often the image, contours, fit, D4σ, D80 and plots update. "
            "Balanced: the defaults. Maximum FPS: leaves more time for camera frames "
            "and recording. Low power: the least work, for a cool or slow computer. "
            "Captures and the camera's frame rate are not limited."
        )
        self.battery_checkbox = Checkbox(
            self._on_battery_choice, "Low power on battery", start_value=False
        )
        self.battery_checkbox.setObjectName("low_power_on_battery")
        self.battery_checkbox.setToolTip(
            "Use the Low power preset while the computer runs on battery, and the "
            "values from before again when it is plugged in. Rates or presets that "
            "you change meanwhile stay as you set them."
        )
        self.display_fps_selector = IntSelector(
            lambda v: setattr(window.settings, "display_max_fps", v),
            label="Max screen FPS",
            start_value=0,
            min_int=0,
            max_int=240,
        )
        self.display_fps_selector.widget.setSpecialValueText("Unlimited")
        self.display_fps_selector.setObjectName("display_max_fps")
        self.display_fps_selector.setToolTip(
            "Limit how often the shown image is colored and drawn (0 = unlimited). "
            "Measurements and recordings still use every frame."
        )
        self.test_button = Button(window.open_performance_test, "Performance Test…")
        self.test_button.setToolTip(
            "Sends artificial camera frames through Camaconda, shows what limits the "
            "frame rate on this computer and suggests a preset"
        )
        self._timer = QTimer(self.preset_dropdown, interval=1000)
        self._timer.timeout.connect(self.refresh)
        self._timer.start()

    def section(self) -> CollapsibleSection:
        return CollapsibleSection(
            "Performance",
            self.preset_dropdown,
            self.battery_checkbox,
            self.display_fps_selector,
            self._window.metrics_controls.low_rate_button,
            self.test_button,
            tooltip="For slow computers and laptops on battery",
        )

    @property
    def fields(self) -> tuple[FloatSelector | IntSelector, ...]:
        """The limits that a preset sets, in the order of the values in ``PRESETS``."""
        window = self._window
        return (
            self.display_fps_selector,
            window.display_controls.contour_rate_selector,
            window.fit_controls.fit_rate_selector,
            window.metrics_controls.d4s_rate_selector,
            window.metrics_controls.d80_rate_selector,
            window.metrics_controls.redraw_rate,
            window.profile_panels["profile"].redraw_rate,
            window.profile_panels["profile_max"].redraw_rate,
            window.height_map_panel.rate_selector,
        )

    def apply(self, name: str) -> None:
        """Set the rates of a preset. A choice of the user: nothing takes it back."""
        if name in PRESETS:
            self._before = None
            self._set(PRESETS[name])
        self._show_preset()

    @property
    def next_preset(self) -> str:
        """The one after the shown preset; after custom values, the first."""
        names = list(PRESETS)
        shown = self.preset_dropdown.get()
        return (
            names[(names.index(shown) + 1) % len(names)] if shown in names else names[0]
        )

    def cycle(self) -> None:
        """Switch to the next preset (bar button)."""
        self._show_preset()  # rates may have changed since the last look
        self.apply(self.next_preset)

    def refresh(self) -> None:
        """Follow the power supply and show which preset the values fit."""
        on_battery = power.on_battery()
        if on_battery != self._on_battery:
            self._on_battery = on_battery
            self._on_battery_choice()
        self._show_preset()

    def restore(self) -> None:
        """Back to the values from before the battery, except those changed by hand."""
        before, self._before = self._before, None
        if before is None:
            return
        self._set(
            tuple(
                old if value == low else value
                for old, value, low in zip(
                    before, self._values(), PRESETS[LOW_POWER], strict=True
                )
            )
        )

    def _on_battery_choice(self, _checked: object = None) -> None:
        if not (self._on_battery and self.battery_checkbox.get()):
            if self._before is not None:
                self.restore()
                log.info("Update rates from before the battery restored")
        elif self._before is None:
            self._before = self._values()
            self._set(PRESETS[LOW_POWER])
            log.info("Running on battery: Low power preset on")
        self._show_preset()

    def _values(self) -> tuple[float, ...]:
        return tuple(float(field.get()) for field in self.fields)

    def _set(self, values: tuple[float, ...]) -> None:
        for field, value in zip(self.fields, values, strict=True):
            if float(field.get()) != value:
                if isinstance(field, IntSelector):
                    field.set_and_trigger(int(value))
                else:
                    field.set_and_trigger(value)

    def _show_preset(self) -> None:
        values = self._values()
        name = next(
            (
                name
                for name, preset in PRESETS.items()
                if all(abs(a - b) < 0.06 for a, b in zip(values, preset, strict=True))
            ),
            CUSTOM,
        )
        dropdown = self.preset_dropdown
        entries = [*PRESETS, *([CUSTOM] if name == CUSTOM else [])]
        if dropdown.get() == name and dropdown.widget.count() == len(entries):
            return
        if not dropdown.widget.view().isVisible():
            dropdown.set_values(entries)
            dropdown.set(name)
