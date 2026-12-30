"""The pin, max and min lines of the Metrics plots, with their buttons and menus."""

from collections.abc import Callable, Collection, Mapping
from functools import partial

from PySide6.QtCore import QSignalBlocker
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QPushButton
from src.gui.icons import draw_pin, set_symbol
from src.gui.panels.time_plots import MetricTimePlot


class MetricLines:
    """Switches the lines of ``plots``: in all of them by button, in one by its menu.

    Parameters
    ----------
    plots
        The plots by metric. Empty until they are made: restored lines wait for them.
    build_plots
        Makes the plots, called when a button is clicked before they exist.
    """

    def __init__(
        self,
        plots: Mapping[str, MetricTimePlot],
        build_plots: Callable[[], object],
    ) -> None:
        self._plots = plots
        self._build_plots = build_plots
        self._waiting: dict[str, object] | None = (
            None  # state restored before the plots
        )
        self._pinned: set[MetricTimePlot] = set()  # plots with a pin line
        # restored lines, until the first values arrive: unit of the lengths and the
        # levels of each line by plot
        self._saved_unit: str | None = None
        self._saved_levels: dict[str, dict[str, float]] = {}
        one_plot = " in every plot (right-click a plot for only that one)"
        pin = _toggle("", f"Pin the current value{one_plot}")
        pin.setAccessibleName("Pin")
        set_symbol(pin, draw_pin)
        #: the button of each line above the plots, from left to right
        self.buttons = {
            "pin": pin,
            "max": _toggle(
                "Max", f"Track the highest value since switching on{one_plot}"
            ),
            "min": _toggle(
                "Min", f"Track the lowest value since switching on{one_plot}"
            ),
        }
        for line, button in self.buttons.items():
            button.toggled.connect(partial(self._set_everywhere, line))

    def has(self, plot: MetricTimePlot, line: str) -> bool:
        """Whether ``line`` ("max", "min" or "pin") is on in ``plot``."""
        return plot in self._pinned if line == "pin" else plot.tracks_extreme(line)

    def set(self, plot: MetricTimePlot, line: str, enabled: bool = True) -> None:
        """Switch one plot's line; switching on again restarts it at the newest value."""
        for key, other in self._plots.items():
            if other is plot:  # a level not yet restored is outdated
                self._saved_levels.get(line, {}).pop(key, None)
        if line != "pin":
            plot.set_extreme_tracking_enabled(line, enabled)
        elif enabled:
            self._pinned.add(plot)
            plot.set_pin_value(plot.get_current_value())
        else:
            self._pinned.discard(plot)
            plot.clear_pin()
        # the button for every plot is on, so it switches off, while any plot has one
        button = self.buttons[line]
        with QSignalBlocker(button):
            button.setChecked(any(self.has(p, line) for p in self._plots.values()))

    def get_state(self, unit: str | None) -> dict[str, object]:
        """Which plots have a max, min or pin line, and the levels of the lines.

        ``unit`` is that of the shown lengths.
        """
        if not self._plots and self._waiting is not None:
            return dict(self._waiting)
        levels = self._saved_levels
        if levels:  # no values arrived since they were restored
            unit = self._saved_unit
        else:
            levels = {
                line: {
                    key: level
                    for key, plot in self._plots.items()
                    if (level := _level(plot, line)) is not None
                }
                for line in _LINE_LEVEL_KEYS
            }
        state: dict[str, object] = {
            line: [key for key, plot in self._plots.items() if self.has(plot, line)]
            for line in _LINE_LEVEL_KEYS
        }
        state["pin_unit"] = unit
        for line, name in _LINE_LEVEL_KEYS.items():
            state[name] = levels.get(line, {})
        return state

    def restore_state(self, state: Mapping[str, object]) -> None:
        """Set the lines from ``get_state``; levels follow with the first values."""
        if not self._plots:
            names = {*_LINE_LEVEL_KEYS, *_LINE_LEVEL_KEYS.values(), "pin_unit"}
            self._waiting = {k: v for k, v in state.items() if k in names}
            for line, button in self.buttons.items():
                with QSignalBlocker(button):
                    button.setChecked(bool(state.get(line)))
            return
        # states of older versions lack some entries
        for line in _LINE_LEVEL_KEYS:
            keys = state.get(line, ())
            for key, plot in self._plots.items():
                # True: every plot
                self.set(
                    plot, line, keys is True or (isinstance(keys, list) and key in keys)
                )
        unit = state.get("pin_unit")
        self._saved_unit = unit if isinstance(unit, str) else None
        self._saved_levels = {
            line: dict(levels)
            for line, name in _LINE_LEVEL_KEYS.items()
            if isinstance(levels := state.get(name), dict) and levels
        }

    def on_plots_built(self) -> None:
        """Apply the state that was restored before the plots existed."""
        if self._waiting is not None:
            self.restore_state(self._waiting)

    def on_new_values(self, unit: str, unitless: Collection[MetricTimePlot]) -> None:
        """Put restored lines at their levels, and new pins at the newest value.

        Levels of lengths, those of the plots not in ``unitless``, need the same ``unit``.
        """
        saved = self._saved_levels
        self._saved_levels = {}
        for key, plot in self._plots.items():
            if not saved or (plot not in unitless and self._saved_unit != unit):
                continue
            for line, levels in saved.items():
                if key not in levels or not self.has(plot, line):
                    continue
                if line == "pin":
                    plot.set_pin_value(levels[key])
                else:
                    plot.include_in_extreme(line, levels[key])
                    plot._sync_marker_bounds()
        for plot in self._pinned:
            if not plot.has_pin():
                plot.set_pin_value(plot.get_current_value())

    def add_menu_entries(
        self, plot: MetricTimePlot, reset_plot: Callable[[MetricTimePlot], object]
    ) -> None:
        """Right-click menu entries for the lines and data of only this plot."""
        menu = plot.getViewBox().getMenu(None)
        before = next(iter(menu.actions()), None)
        toggles: list[tuple[str, QAction, QAction]] = []
        for line, name, reset_text in (
            ("pin", "Pin line", "Pin to current value"),
            ("max", "Max line", "Reset max"),
            ("min", "Min line", "Reset min"),
        ):
            toggle = QAction(name, menu)
            toggle.setCheckable(True)
            toggle.triggered.connect(partial(self.set, plot, line))
            reset = QAction(reset_text, menu)
            reset.triggered.connect(partial(self._restart, plot, line))
            toggles.append((line, toggle, reset))
            menu.insertActions(before, [toggle, reset])
        reset_data = QAction("Reset this plot's data", menu)
        reset_data.triggered.connect(lambda: reset_plot(plot))
        menu.insertAction(before, reset_data)
        menu.insertSeparator(before)

        def sync() -> None:
            for line, toggle, reset in toggles:
                toggle.setChecked(self.has(plot, line))
                reset.setEnabled(toggle.isChecked())

        menu.aboutToShow.connect(sync)

    def _set_everywhere(self, line: str, enabled: bool) -> None:
        self._build_plots()
        for plot in self._plots.values():
            self.set(plot, line, enabled)

    def _restart(self, plot: MetricTimePlot, line: str, _checked: bool = False) -> None:
        self.set(plot, line, True)


# --- Private helpers ---


#: lines of the metrics plots and the names of their levels in the saved state
_LINE_LEVEL_KEYS = {"max": "max_levels", "min": "min_levels", "pin": "pins"}


def _level(plot: MetricTimePlot, line: str) -> float | None:
    return plot.pin_value if line == "pin" else plot.extreme_value(line)


def _toggle(text: str, tooltip: str) -> QPushButton:
    button = QPushButton(text)
    button.setCheckable(True)
    button.setToolTip(tooltip)
    button.setFixedWidth(44)
    return button
