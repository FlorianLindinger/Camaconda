"""Sidebar "Colors" and "Display" sections: colormap, analyzed region, overlays."""

from __future__ import annotations  # MainWindow only in annotations: see TYPE_CHECKING

from enum import IntEnum
from typing import TYPE_CHECKING

from PySide6.QtWidgets import QLabel
from src import config
from src.gui.qt_helpers import (
    Button,
    Checkbox,
    CollapsibleSection,
    Dropdown,
    FloatSelector,
    IntSelector,
    RadioButtons,
)

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow


class RoiMode(IntEnum):
    """Region the fit, profiles and measurements use (index in the radio buttons)."""

    ROI = 0
    FULL = 1
    ZOOMED = 2  # the visible part of the zoomable full image


ROI_MODE_LABELS = (
    (RoiMode.ROI, "ROI"),
    (RoiMode.FULL, "Full"),
    (RoiMode.ZOOMED, "Zoomed"),
)


class DisplayControls:
    """Image colors, analyzed region and overlays; changes go to ``window``."""

    def __init__(self, window: MainWindow) -> None:
        self._build_colors(window)
        self._build_region(window)
        self._build_overlays(window)

    def colors_section(self) -> CollapsibleSection:
        return CollapsibleSection(
            "Colors",
            self.digital_gain_selector,
            self.colormap_dropdown,
            self.cmap_radio,
            self.log_colors_checkbox,
            self.cmap_min_selector,
            self.cmap_max_selector,
            self.cmap_range_label,
            self.cmap_roi_range_label,
            self.cmap_use_current_button,
            self.cmap_use_roi_range_button,
            self.power_bar_colormap,
            expanded=False,
        )

    def display_section(self) -> CollapsibleSection:
        return CollapsibleSection(
            "Display",
            self.roi_mode_radio,
            self.grid_lines_selector,
            self.show_roi_checkbox,
            self.show_x_checkbox,
            self.show_circle_checkbox,
            self.highlight_saturated_checkbox,
            self.beam_contours_checkbox,
            *self.crosshair_checkboxes.values(),
            self.d4s_ellipse_checkbox,
            self.d80_circle_checkbox,
            self.peak_blur_selector,
            self.ruler_checkbox,
            self.edge_numbers_checkbox,
            expanded=False,
        )

    def _build_colors(self, window: MainWindow) -> None:
        self.digital_gain_selector = window._make_digital_gain_selector()
        self.digital_gain_selector.setObjectName("digital_gain")
        self.colormap_dropdown = Dropdown(
            window._colormap_entries(),
            on_select_function=window._on_colormap_change,
            label="Colors",
        )
        combo = self.colormap_dropdown.widget
        combo.textActivated.connect(window._on_colormap_change)
        self.colormap_dropdown.preview_on_highlight(window._preview_colormap)
        # the window ends a preview when the popup closes
        self.colormap_popup_view = combo.view()
        self.colormap_popup_view.installEventFilter(window)
        self.colormap_dropdown.refresh_values_on_open(window._colormap_entries)
        self.colormap_dropdown.setObjectName("colormap")
        self.colormap_dropdown.set(config.DEFAULT_COLORMAP)
        self.colormap_dropdown.setToolTip(
            "Colors of the image, the ROI view and the 3D map"
        )
        self.cmap_radio = RadioButtons(
            on_change=window._on_colormap_mode_change,
            button_labels=["Image", "100%", "Custom"],
            columns=3,
            start_value=0,
            label="Color Range",
            label_pos="top",
        )
        self.cmap_radio.setObjectName("colormap_mode")
        self.cmap_radio.setToolTip(
            "Image maps colors to the current image minimum and maximum. "
            "100% maps to 0–100% power. Custom uses your limits."
        )
        self.log_colors_checkbox = Checkbox(
            window._on_log_colors_change, "Logarithmic colors"
        )
        self.log_colors_checkbox.setObjectName("colormap_log")
        self.log_colors_checkbox.setToolTip(
            "Spread the colors over three decades below the color maximum (1000:1), "
            "to see faint wings and side lobes. Image, ROI view, power bar and saved "
            "color images; measurements and raw data are unaffected."
        )
        self.cmap_min_selector = FloatSelector(
            lambda _v: window._on_custom_range_change(), start_value=0.0,
            min_float=-1e6, max_float=1e6, step=0.5, decimals=1, label="Min [%]",
            select_all_on_focus=True,
        )  # fmt: skip
        self.cmap_min_selector.setObjectName("colormap_min")
        self.cmap_max_selector = FloatSelector(
            lambda _v: window._on_custom_range_change(), start_value=100.0,
            min_float=-1e6, max_float=1e6, step=0.5, decimals=1, label="Max [%]",
            select_all_on_focus=True,
        )  # fmt: skip
        self.cmap_max_selector.setObjectName("colormap_max")
        self.power_bar_colormap = Checkbox(
            lambda _: window._update_power_palette(),
            "Match power bar to image colors",
            start_value=True,
        )
        self.power_bar_colormap.setObjectName("power_bar_image_colors")
        self.cmap_range_label = QLabel("Current full range: —")
        self.cmap_roi_range_label = QLabel("Current ROI range: —")
        self.cmap_use_current_button = Button(
            window._use_current_range, "Use current full range"
        )
        self.cmap_use_current_button.setToolTip(
            "Copy the current image range and switch to Custom"
        )
        self.cmap_use_roi_range_button = Button(
            lambda: window._use_current_range(roi=True), "Use current ROI range"
        )
        self.cmap_use_roi_range_button.setToolTip(
            "Copy the active ROI's range and switch to Custom"
        )

    def _build_region(self, window: MainWindow) -> None:
        self.roi_mode_radio = RadioButtons(
            window._set_roi_mode,
            button_labels=[label for _mode, label in ROI_MODE_LABELS],
            columns=len(ROI_MODE_LABELS),
            start_value=RoiMode.ROI,
            label="Analyzed region (for all)",
            label_pos="top",
        )
        self.roi_mode_radio.setObjectName("roi_mode")
        self.roi_mode_radio.setToolTip(
            "What the fit, profiles and measurements use. ROI: the red rectangle. "
            "Full: the whole image. Zoomed: the visible part of the full image (wheel "
            "or pinch: zoom, drag or two-finger scroll: move, double-click: whole image)."
        )
        self.show_roi_checkbox = Checkbox(
            lambda _value: window._set_roi_mode(self.roi_mode_radio.get()),
            "Show ROI outline",
            start_value=True,
        )
        self.show_roi_checkbox.setObjectName("show_roi_outline")
        self.roi_same_cmap_checkbox = Checkbox()
        # short: it sits in the ROI View title bar (the tooltip says more)
        self.roi_same_cmap_checkbox.widget.setText("Full colors")
        self.roi_same_cmap_checkbox.setObjectName("roi_same_cmap")
        self.roi_same_cmap_checkbox.setToolTip(
            "Color the ROI view like the full image (else its own min..max)"
        )

    def _build_annotations(self, window: MainWindow) -> None:
        """Saturation highlight, measured contours and the three crosshairs."""
        show = window._set_image_overlay
        self.highlight_saturated_checkbox = Checkbox(
            lambda v: show("highlight_saturated", v),
            "Highlight saturated pixels",
            start_value=True,
        )
        self.highlight_saturated_checkbox.setObjectName("highlight_saturated")
        self.highlight_saturated_checkbox.setToolTip(
            "Pixels at or above 100 % of the camera's full scale in pink (the camera "
            "frame as the power bar sees it). Saved images are unaffected."
        )
        self.beam_contours_checkbox = Checkbox(
            lambda v: show("show_beam_contours", v),
            "Beam contours (50 % and 13.5 %)",
        )
        self.beam_contours_checkbox.setObjectName("show_beam_contours")
        self.beam_contours_checkbox.setToolTip(
            "Outlines of the measured beam in the analyzed region where it falls to "
            "50 % (FWHM, white) and 13.5 % (1/e², orange) of its peak above the "
            "baseline (the median of the region's edge). Drawn from the image "
            "itself, not from the fit; keep the region larger than the beam."
        )
        self.crosshair_checkboxes: dict[str, Checkbox] = {}
        tips = {
            "peak": "Red solid lines through the brightest pixel of the analyzed "
            "region (after the peak blur).",
            "centroid": "Cyan dashed lines through the D4σ centroid (the beam's "
            "center of power).",
            "fit": "White dotted lines through the Gaussian fit's center (runs the fit).",
        }
        for key, label in (
            ("peak", "Crosshair at peak"),
            ("centroid", "Crosshair at centroid"),
            ("fit", "Crosshair at fit center"),
        ):
            tip = tips[key]
            checkbox = Checkbox(lambda v, key=key: show(f"crosshair_{key}", v), label)
            checkbox.setObjectName(f"crosshair_{key}")
            checkbox.setToolTip(tip)
            self.crosshair_checkboxes[key] = checkbox

    def _build_overlays(self, window: MainWindow) -> None:
        s = window.settings
        image_view = window.image_view
        self.grid_lines_selector = IntSelector(
            window._set_grid_lines,
            label="Grid Lines",
            start_value=10,
            min_int=0,
            max_int=200,
        )
        self.grid_lines_selector.setObjectName("grid_lines")
        self.grid_lines_selector.setToolTip(
            "Number of grid lines over the image (0 = off)"
        )
        self.show_x_checkbox = Checkbox(window._toggle_x_marker, "Show X")
        self.show_x_checkbox.setObjectName("show_x")
        self.show_x_checkbox.setToolTip("Drag the X or move it with the arrow keys")
        self.show_circle_checkbox = Checkbox(
            image_view.set_circle_marker_visible, "Show Circle"
        )
        self.show_circle_checkbox.setObjectName("show_circle")
        self.show_circle_checkbox.setToolTip(
            "Drag from inside the circle or move it with the arrow keys. The X takes "
            "priority where they overlap."
        )
        self._build_annotations(window)
        self.ruler_checkbox = Checkbox(
            window._toggle_ruler, "Show Ruler", start_value=True
        )
        self.ruler_checkbox.setObjectName("show_ruler")
        self.ruler_checkbox.setToolTip(
            "The scale bar measures between the centers of the end ticks, using "
            "Camera → Pixel size."
        )
        self.edge_numbers_checkbox = Checkbox(
            image_view.set_edge_numbers, "Pixel numbers on edges"
        )
        self.edge_numbers_checkbox.setObjectName("show_edge_numbers")
        self.edge_numbers_checkbox.setToolTip(
            "Pixel coordinates along the top and left edges of the image"
        )
        self.d4s_ellipse_checkbox = Checkbox(
            lambda v: setattr(s, "show_d4s_ellipse", v),
            "Show D4σ ellipse and centroid",
        )
        self.d4s_ellipse_checkbox.setObjectName("show_d4s_ellipse")
        self.d4s_ellipse_checkbox.setToolTip(
            "Second-moment (ISO 11146) beam ellipse, cyan, with a cross at the centroid"
        )
        self.d80_circle_checkbox = Checkbox(
            lambda v: setattr(s, "show_d80_circle", v), "Show D80 circle"
        )
        self.d80_circle_checkbox.setObjectName("show_d80_circle")
        self.d80_circle_checkbox.setToolTip(
            "Circle around the centroid holding 80 % of the power, magenta"
        )
        self.peak_blur_selector = FloatSelector(
            lambda v: setattr(s, "peak_blur_px", float(v)), start_value=0.0,
            min_float=0.0, max_float=50.0, step=0.5, decimals=1, label="Peak blur [px]",
        )  # fmt: skip
        self.peak_blur_selector.setObjectName("peak_blur_px")
        self.peak_blur_selector.setToolTip(
            "Smooth the image (Gaussian σ in pixels) before looking for the brightest "
            "pixel: for the peak markers and the peak position and power metrics. "
            "0 = the brightest single pixel."
        )
