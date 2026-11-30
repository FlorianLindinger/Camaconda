"""Sidebar "Bottom bar" section: which buttons and readouts the status bar shows."""

from __future__ import annotations  # MainWindow only in annotations: see TYPE_CHECKING

from typing import TYPE_CHECKING

from PySide6.QtWidgets import QApplication
from src.gui.bottom_bar import BOTTOM_BUTTONS, BOTTOM_READOUTS, DEFAULT_BOTTOM_READOUTS
from src.gui.qt_helpers import (
    Button,
    Checkbox,
    CollapsibleSection,
    FloatSelector,
    IntSelector,
)

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow


class BottomBarControls:
    """Bottom bar options; every change calls ``window._on_bottom_settings_change``."""

    def __init__(self, window: MainWindow) -> None:
        self._window = window
        on_change = window._on_bottom_settings_change
        self.bottom_rate = FloatSelector(
            None, start_value=2.0, min_float=0.1,
            max_float=20.0, step=0.5, decimals=1, label="Max updates [Hz]",
        )  # fmt: skip
        self.bottom_rate.trigger_function = on_change
        self.bottom_rate.setObjectName("bottom_bar_rate")
        self.bottom_messages = Checkbox(on_change, "Messages", start_value=True)
        self.bottom_messages.setObjectName("bottom_bar_messages")
        self.bottom_messages.setToolTip(
            "Show the latest message in the bottom bar while the sidebar is closed."
        )
        self.bottom_font_size = IntSelector(
            on_change,
            start_value=QApplication.font().pointSize(),
            min_int=7,
            max_int=24,
            label="Font size [pt]",
        )
        self.bottom_font_size.setObjectName("bottom_bar_font_size")
        self.bottom_button_options: dict[str, Checkbox] = {}
        for key, title in BOTTOM_BUTTONS.items():
            control = Checkbox(on_change, title, start_value=key != "record")
            control.setObjectName(f"bottom_button_{key}")
            self.bottom_button_options[key] = control
        self.bottom_readouts: dict[str, Checkbox] = {}
        for key, label in BOTTOM_READOUTS.items():
            checkbox = Checkbox(
                on_change, label, start_value=key in DEFAULT_BOTTOM_READOUTS
            )
            checkbox.setObjectName(f"bottom_bar_{key}")
            self.bottom_readouts[key] = checkbox

    def section(self) -> CollapsibleSection:
        return CollapsibleSection(
            "Bottom bar",
            self.bottom_rate,
            self.bottom_messages,
            self.bottom_font_size,
            CollapsibleSection("Buttons", *self.bottom_button_options.values()),
            Button(self._window._edit_bottom_order, "Readout order…"),
            *self.bottom_readouts.values(),
            expanded=False,
        )
