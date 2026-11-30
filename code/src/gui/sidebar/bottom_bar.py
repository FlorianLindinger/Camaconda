"""Sidebar "Top & bottom bars" section: what each bar shows, its font and rate."""

from __future__ import annotations  # MainWindow only in annotations: see TYPE_CHECKING

from typing import TYPE_CHECKING

from PySide6.QtWidgets import QApplication
from src.gui.bottom_bar import (
    BAR_PLACEMENTS,
    BOTTOM_BUTTONS,
    BOTTOM_READOUTS,
    DEFAULT_BUTTON_PLACES,
    DEFAULT_READOUT_PLACES,
    BarPlacement,
)
from src.gui.qt_helpers import (
    Button,
    ChoiceHeader,
    ChoiceRow,
    CollapsibleSection,
    FloatSelector,
    GuiStateStore,
    IntSelector,
)

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow

SECTION_TITLE = "Top & bottom bars"


class BarControls:
    """Where each button, readout and the messages show: top bar, bottom bar or off.

    Every change calls ``window._on_bottom_settings_change``.
    """

    def __init__(self, window: MainWindow) -> None:
        self._window = window
        on_change = window._on_bottom_settings_change
        gui_state = window.gui_state
        self.rate = FloatSelector(
            None, start_value=2.0, min_float=0.1,
            max_float=20.0, step=0.5, decimals=1, label="Max updates [Hz]",
        )  # fmt: skip
        self.rate.trigger_function = on_change
        self.rate.setObjectName("bottom_bar_rate")
        self.top_font_size = self._font_size_selector("Top", "top_bar_font_size")
        self.bottom_font_size = self._font_size_selector(
            "Bottom", "bottom_bar_font_size"
        )
        self.messages = ChoiceRow(
            on_change,
            BAR_PLACEMENTS,
            "Messages",
            _saved_placement(gui_state, "bottom_bar_messages", BarPlacement.BOTTOM),
        )
        self.messages.setObjectName("bar_messages")
        self.messages.setToolTip(
            "Show the latest message in a bar while the sidebar is closed."
        )
        self.button_places: dict[str, ChoiceRow] = {}
        for key, title in BOTTOM_BUTTONS.items():
            default = DEFAULT_BUTTON_PLACES.get(key, BarPlacement.OFF)
            row = ChoiceRow(
                on_change,
                BAR_PLACEMENTS,
                title,
                _saved_placement(gui_state, f"bottom_button_{key}", default),
            )
            row.setObjectName(f"bar_button_{key}")
            self.button_places[key] = row
        self.readout_places: dict[str, ChoiceRow] = {}
        for key, label in BOTTOM_READOUTS.items():
            default = DEFAULT_READOUT_PLACES.get(key, BarPlacement.OFF)
            row = ChoiceRow(
                on_change,
                BAR_PLACEMENTS,
                label,
                _saved_placement(gui_state, f"bottom_bar_{key}", default),
            )
            row.setObjectName(f"bar_readout_{key}")
            self.readout_places[key] = row

    def section(self) -> CollapsibleSection:
        return CollapsibleSection(
            SECTION_TITLE,
            self.rate,
            self.top_font_size,
            self.bottom_font_size,
            ChoiceHeader(BAR_PLACEMENTS),
            self.messages,
            CollapsibleSection(
                "Buttons",
                ChoiceHeader(BAR_PLACEMENTS),
                *self.button_places.values(),
            ),
            Button(self._window._edit_bottom_order, "Readout order…"),
            ChoiceHeader(BAR_PLACEMENTS),
            *self.readout_places.values(),
            expanded=False,
            tooltip="Values and buttons above the panels (top) or in the status bar "
            "(bottom). The top bar hides while it has nothing to show.",
        )

    @staticmethod
    def placement(row: ChoiceRow) -> BarPlacement:
        """The bar ``row`` (one of this section's rows) chooses."""
        return BarPlacement(row.get())

    def _font_size_selector(self, bar: str, name: str) -> IntSelector:
        selector = IntSelector(
            self._window._on_bottom_settings_change,
            start_value=QApplication.font().pointSize(),
            min_int=7,
            max_int=32,
            label=f"{bar} font size [pt]",
        )
        selector.setObjectName(name)
        selector.setToolTip(
            "Text size of this bar; its buttons and fields grow with it."
        )
        return selector


# --- Private helpers ---


def _saved_placement(
    gui_state: GuiStateStore, old_name: str, default: BarPlacement
) -> int:
    """Start placement, following the on/off checkbox of earlier versions if saved.

    An item that was on goes to its default bar (the bottom one if it is off by
    default); an item that was off stays off.
    """
    value = gui_state.value(f"value/{old_name}")
    if value is None:
        return default
    if str(value).lower() not in ("true", "1"):
        return BarPlacement.OFF
    return BarPlacement.BOTTOM if default == BarPlacement.OFF else default
