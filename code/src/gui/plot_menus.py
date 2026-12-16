"""Right-click menus of the image and the plots: their settings and actions."""

from __future__ import annotations  # MainWindow only in annotations: see TYPE_CHECKING

from functools import partial
from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QInputDialog, QMenu, QWidget
from src.gui.plots import METRIC_LABELS
from src.gui.qt_helpers import Checkbox, FloatSelector, IntSelector, RadioButtons
from src.gui.sidebar.display import ROI_MODE_LABELS

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow


class PlotMenus:
    """Settings menus that show ``window``'s sidebar controls next to each plot."""

    def __init__(self, window: MainWindow) -> None:
        self._window = window
        self.image_menu: QMenu | None = None  # kept alive while it is open

    def install(self) -> None:
        """Give every plot panel and the 3D height map its settings menu."""
        window = self._window
        groups = {
            "metrics": window.roi_metrics_plot_widget.tracked_plots,
            "stability": window.stability_panel.plots.values(),
            "m2": (window.m2_panel.plot,),
            **{key: (panel.plot,) for key, panel in window.profile_panels.items()},
        }
        for panel, plots in groups.items():
            for plot in plots:
                menu = QMenu("Plot settings", plot)
                menu.aboutToShow.connect(
                    lambda menu=menu, panel=panel: self._populate(menu, panel)
                )
                plot.add_settings_menu(menu)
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
            ("Coordinates on edges", display.edge_numbers_checkbox),
            ("Subtract background", window.camera_controls.bg_checkbox),
        ):
            _add_plot_setting(menu, text, control)
        menu.addSeparator()
        menu.addAction("Measure distance (M)", window._toggle_measure)
        if window.image_view.zoom_enabled:
            menu.addAction("Show whole image", window.image_view.reset_zoom)
        menu.addAction("Save snapshot (Ctrl+S)", window._on_snapshot_click)
        menu.addAction("Save screenshot", window._on_screenshot_click)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.image_menu = menu
        menu.popup(position)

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
        fit_controls = window.fit_controls
        metrics_controls = window.metrics_controls
        menu.clear()
        self._add_region_menu(menu)
        _add_plot_setting(
            menu, "Show ROI outline", window.display_controls.show_roi_checkbox
        )
        _add_plot_setting(
            menu, "Subtract background", window.camera_controls.bg_checkbox
        )
        if panel == "height_map":
            self._add_height_map_settings(menu)
            return
        if panel == "m2":
            m2_panel = window.m2_panel
            _add_plot_setting(menu, "Frames per point", m2_panel.frames_selector)
            _add_plot_setting(menu, "Wavelength [nm]", m2_panel.wavelength_selector)
            _add_plot_setting(
                menu, "Save image per point", m2_panel.save_image_checkbox
            )
            return
        _add_plot_setting(
            menu, "Fit average frames", fit_controls.analysis_avg_selector
        )
        fit = menu.addMenu("Fit")
        for text, control in (
            ("Symmetric Gaussian", fit_controls.symmetric_fit_checkbox),
            ("Allow center outside ROI", fit_controls.fit_center_outside_roi),
            ("Allow widths larger than ROI", fit_controls.fit_width_larger_than_roi),
        ):
            _add_plot_setting(fit, text, control)
        unit = fit_controls.fit_width_unit.get()
        widths = (
            fit_controls.fit_width_um_fields
            if unit == "µm"
            else fit_controls.fit_width_fields
        )
        for text, control in zip(("Min width", "Max width"), widths):
            _add_plot_setting(fit, f"{text} [{unit}] (0 = no limit)", control)
        if panel in window.profile_panels:
            profile = window.profile_panels[panel]
            _add_plot_setting(menu, "Show fit in profile", profile.show_fit)
            _add_plot_setting(menu, "Average profile frames", profile.average_frames)
            _add_plot_setting(
                menu, "Max redraw FPS (0 = unlimited)", profile.redraw_rate
            )
        elif panel == "stability":
            _add_plot_setting(
                menu, "Duration [min]", window.stability_panel.duration_selector
            )
            button = window.stability_panel.start_button.widget
            menu.addAction(button.text(), button.click)
        elif panel == "metrics":
            metrics = window.roi_metrics_plot_widget
            _add_plot_setting(
                menu, "History [s]", metrics_controls.metrics_seconds_selector
            )
            _add_plot_setting(
                menu, "Metrics average frames", metrics_controls.metrics_avg_selector
            )
            _add_plot_setting(
                menu, "Max redraw FPS (0 = unlimited)", metrics_controls.redraw_rate
            )
            _add_plot_setting(menu, "Show X axis", metrics.show_x_axis)
            _add_plot_setting(
                menu, "Record while not shown", metrics.background_history
            )
            _add_plot_setting(
                menu, "D80 as 1/e² diameter", metrics_controls.normalize_d80
            )
            plots = menu.addMenu("Show plots")
            for key, control in metrics_controls.metric_checkboxes.items():
                if not control.isHidden():
                    _add_plot_setting(plots, METRIC_LABELS[key], control)
            thresholds = fit.addMenu("Fit error colors")
            for color, control in zip(
                ("Yellow", "Orange", "Red"), fit_controls.fit_error_fields
            ):
                _add_plot_setting(thresholds, f"{color} at [%]", control)

    def _add_height_map_settings(self, menu: QMenu) -> None:
        window = self._window
        display = window.display_controls
        height_map = window.height_map_panel
        _add_plot_setting(
            menu, "Average frames", window.camera_controls.camera_avg_selector
        )
        _add_plot_setting(
            menu, "Max redraw FPS (0 = unlimited)", height_map.rate_selector
        )
        _add_plot_setting(menu, "Detail (points per side)", height_map.detail_selector)
        for control in (
            height_map.match_full_colors,
            height_map.show_fit,
            height_map.depth_colors,
            height_map.shading,
        ):
            label = control.label
            action = menu.addAction(label.text() if label else control.objectName())
            action.setCheckable(True)
            action.setChecked(control.get())
            action.triggered.connect(control.set_and_trigger)
        colors = menu.addMenu("Colors")
        for name in window._colormap_entries():
            action = colors.addAction(name)
            action.setCheckable(True)
            action.setChecked(name == display.colormap_dropdown.get())
            action.triggered.connect(partial(self._select_colormap, name))
        color_range = menu.addMenu("Color range")
        for value, label in enumerate(("Image", "100%", "Custom")):
            action = color_range.addAction(label)
            action.setCheckable(True)
            action.setChecked(value == display.cmap_radio.get())
            action.triggered.connect(partial(_choose_option, display.cmap_radio, value))
        _add_plot_setting(color_range, "Min [%]", display.cmap_min_selector)
        _add_plot_setting(color_range, "Max [%]", display.cmap_max_selector)
        color_range.addAction(
            "Use current ROI range", lambda: window._use_current_range(roi=True)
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
            _add_plot_setting(heights, f"{label} height [%]", field)

    def _select_colormap(self, name: str, _checked: bool = False) -> None:
        self._window.display_controls.colormap_dropdown.set_and_trigger(name)


# --- Private helpers ---


def _choose_option(options: RadioButtons, index: int, _checked: bool = False) -> None:
    """Select option ``index`` as if clicked (from a menu action)."""
    options.set_and_trigger(index)


def _add_plot_setting(
    menu: QMenu, label: str, control: Checkbox | IntSelector | FloatSelector
) -> None:
    if isinstance(control, Checkbox):
        action = menu.addAction(label)
        action.setCheckable(True)
        action.setChecked(control.get())
        action.triggered.connect(control.set_and_trigger)
    else:
        action = menu.addAction(f"{label}…")

        action.triggered.connect(
            lambda: _edit_numeric_control(menu.parentWidget(), label, control)
        )
    action.setEnabled(control.isEnabled())


def _edit_numeric_control(
    parent: QWidget | None, label: str, control: IntSelector | FloatSelector
) -> None:
    current, low, high = control.get(), control.get_minimum(), control.get_maximum()
    if isinstance(control, IntSelector) or control.widget.decimals() == 0:
        number, ok = QInputDialog.getInt(
            parent, label, label, int(current), int(low), int(high)
        )
        if ok:
            control.set_and_trigger(number)
        return
    value, ok = QInputDialog.getDouble(
        parent, label, label, current, low, high, control.widget.decimals()
    )
    if ok:
        control.set_and_trigger(value)
