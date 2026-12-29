"""Right-click menus of the image and the plots: their settings and actions."""

from __future__ import annotations  # MainWindow only in annotations: see TYPE_CHECKING

from collections.abc import Iterable
from functools import partial
from typing import TYPE_CHECKING

from pyapp.DONT_CHANGE.toolkit.choices import RadioButtons
from pyapp.DONT_CHANGE.toolkit.toolbar import add_control_to_menu
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QMenu
from src.gui.panels.live_plot import LivePlot
from src.gui.panels.metric_names import METRIC_LABELS
from src.gui.sidebar.display import ROI_MODE_LABELS

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow


class PlotMenus:
    """Settings menus that show ``window``'s sidebar controls next to each plot."""

    def __init__(self, window: MainWindow) -> None:
        self._window = window
        self.image_menu: QMenu | None = None  # kept alive while it is open

    def install(self) -> None:
        """Attach settings menus to plots with panel-specific shortcuts."""
        window = self._window
        metrics, stability = window.roi_metrics_plot_widget, window.stability_panel
        # these panels make their plots later
        metrics.on_plots_built = lambda: self._attach("metrics", metrics.tracked_plots)
        stability.on_plots_built = lambda: self._attach(
            "stability", stability.plots.values()
        )
        for key, panel in window.profile_panels.items():
            panel.on_plots_built = lambda key=key, panel=panel: self._attach(
                key, (panel.plot,)
            )
        menu = QMenu(window.height_map_panel)  # its canvas is replaced on first show
        menu.aboutToShow.connect(lambda: self._populate(menu, "height_map"))
        window.height_map_panel.set_plot_popup(menu)

    def show_image_menu(self, position: QPoint) -> None:
        """Right-click menu of the full image: display options and actions."""
        window = self._window
        display = window.display_controls
        menu = QMenu(window.image_view)
        self._add_region_menu(menu)
        for text, control in (
            ("Show ROI outline", display.show_roi_checkbox),
            ("Show X", display.show_x_checkbox),
            ("Show Circle", display.show_circle_checkbox),
            ("Show Ruler", display.ruler_checkbox),
        ):
            add_control_to_menu(menu, text, control)
        menu.addSeparator()
        menu.addAction("Measure distance (M)", window.bars.toggle_measure)
        if window.image_view.zoom_enabled:
            menu.addAction("Show whole image", window.image_view.reset_zoom)
        menu.addAction("Save snapshot (Ctrl+S)", window.captures.on_snapshot_click)
        menu.addAction("Save screenshot", window.captures.on_screenshot_click)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.image_menu = menu
        menu.popup(position)

    def _attach(self, panel: str, plots: Iterable[LivePlot]) -> None:
        for plot in plots:
            menu = QMenu("Plot settings", plot)
            menu.aboutToShow.connect(lambda menu=menu: self._populate(menu, panel))
            plot.add_settings_menu(menu)

    def _add_region_menu(self, menu: QMenu) -> None:
        radio = self._window.display_controls.roi_mode_radio
        region = menu.addMenu("Analyzed region")
        for mode, label in ROI_MODE_LABELS:
            action = region.addAction(label)
            action.setCheckable(True)
            action.setChecked(radio.get() == mode)
            action.triggered.connect(partial(_choose_option, radio, mode))

    def _populate(self, menu: QMenu, panel: str) -> None:
        window = self._window
        menu.clear()
        if panel == "height_map":
            self._add_height_map_settings(menu)
        elif panel in window.profile_panels:
            profile = window.profile_panels[panel]
            add_control_to_menu(menu, "Show fit in profile", profile.show_fit)
            add_control_to_menu(menu, "Average profile frames", profile.average_frames)
            add_control_to_menu(
                menu, "Max redraw FPS (0 = unlimited)", profile.redraw_rate
            )
        elif panel == "stability":
            add_control_to_menu(
                menu, "Duration [min]", window.stability_panel.duration_selector
            )
            button = window.stability_panel.start_button.widget
            menu.addAction(button.text(), button.click)
        elif panel == "metrics":
            metrics = window.roi_metrics_plot_widget
            metrics_controls = window.metrics_controls
            add_control_to_menu(
                menu, "History [s]", metrics_controls.metrics_seconds_selector
            )
            add_control_to_menu(
                menu, "Metrics average frames", metrics_controls.metrics_avg_selector
            )
            add_control_to_menu(menu, "Show X axis", metrics.show_x_axis)
            plots = menu.addMenu("Show plots")
            for key, control in metrics_controls.metric_checkboxes.items():
                if not control.isHidden():
                    add_control_to_menu(plots, METRIC_LABELS[key], control)

    def _add_height_map_settings(self, menu: QMenu) -> None:
        # Also used by the Options button. These controls have no sidebar rows.
        height_map = self._window.height_map_panel
        add_control_to_menu(
            menu, "Max redraw FPS (0 = unlimited)", height_map.rate_selector
        )
        add_control_to_menu(
            menu, "Detail (points per side)", height_map.detail_selector
        )
        for control in (
            height_map.match_full_colors,
            height_map.show_fit,
            height_map.show_contours,
            height_map.depth_colors,
            height_map.shading,
        ):
            label = control.label
            add_control_to_menu(
                menu, label.text() if label else control.objectName(), control
            )
        views = menu.addMenu("View")
        for name, button in height_map.view_buttons.items():
            views.addAction(name, button.click)
        heights = menu.addMenu("Height limits")
        for label, lock, field in zip(
            ("Min", "Max"), height_map.height_locks, height_map.height_fields
        ):
            action = heights.addAction(lock.text())
            action.setCheckable(True)
            action.setChecked(lock.isChecked())
            action.triggered.connect(lock.setChecked)
            add_control_to_menu(heights, f"{label} height [%]", field)


# --- Private helpers ---


def _choose_option(options: RadioButtons, index: int, _checked: bool = False) -> None:
    """Select option ``index`` as if clicked (from a menu action)."""
    options.set_and_trigger(index)
