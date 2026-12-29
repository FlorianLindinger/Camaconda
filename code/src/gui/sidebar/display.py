"""Sidebar "Color map" and "Display" sections: colormap, analyzed region, overlays."""

from __future__ import annotations  # MainWindow only in annotations: see TYPE_CHECKING

from enum import IntEnum
from typing import TYPE_CHECKING

from pyapp.DONT_CHANGE.toolkit.buttons import Button
from pyapp.DONT_CHANGE.toolkit.choices import Checkbox, Dropdown, RadioButtons
from pyapp.DONT_CHANGE.toolkit.live_label import LiveLabel
from pyapp.DONT_CHANGE.toolkit.number_fields import FloatSelector, IntSelector
from pyapp.DONT_CHANGE.toolkit.sidebar import CollapsibleSection
from src import config

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow


class RoiMode(IntEnum):
    """Region the fit, profiles and measurements use (index in the radio buttons)."""

    ROI = 0
    FULL = 1
    ZOOMED = 2  # the visible part of the zoomable full image


class StartZoom(IntEnum):
    """What to do when a camera starts zoomed in (saved per camera)."""

    ZOOM_OUT = 1
    KEEP = 2


START_ZOOM_CHOICES = {
    StartZoom.KEEP: "Keep the zoom",
    StartZoom.ZOOM_OUT: "Zoom out",
}
#: "Signal bar colors" choices; the first follows the image's color map
POWER_BAR_FILLS = ("Image color map", "Single color by level")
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
            "Color map",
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
            self.power_histogram_checkbox,
            self.reset_peak_checkbox,
            expanded=False,
        )

    def display_section(self) -> CollapsibleSection:
        return CollapsibleSection(
            "Display",
            self.roi_mode_radio,
            self.start_zoom_dropdown,
            self.grid_lines_selector,
            self.show_roi_checkbox,
            self.show_x_checkbox,
            self.show_circle_checkbox,
            self.highlight_saturated_checkbox,
            self.saturation_percent_selector,
            *self.beam_contour_checkboxes.values(),
            self.contours_of_region_checkbox,
            self.contour_rate_selector,
            *self.line_width_selectors.values(),
            self.crosshair_checkboxes["peak"],
            self.peak_blur_selector,
            self.crosshair_checkboxes["centroid"],
            self.crosshair_checkboxes["fit"],
            self.d4s_ellipse_checkbox,
            self.d80_circle_checkbox,
            self.ruler_checkbox,
            self.edge_numbers_checkbox,
            expanded=False,
        )

    def _build_colors(self, window: MainWindow) -> None:
        self.digital_gain_selector = window.camera_manager.make_digital_gain_selector()
        self.digital_gain_selector.setObjectName("digital_gain")
        self.colormap_dropdown = Dropdown(
            window.drawing.colormap_entries(),
            on_change=window.drawing.on_colormap_change,
            label="Color map",
        )
        combo = self.colormap_dropdown.widget
        combo.textActivated.connect(window.drawing.on_colormap_change)
        self.colormap_dropdown.preview_on_highlight(window.drawing.preview_colormap)
        # the window ends a preview when the popup closes
        self.colormap_popup_view = combo.view()
        self.colormap_popup_view.installEventFilter(window)
        self.colormap_dropdown.refresh_values_on_open(window.drawing.colormap_entries)
        self.colormap_dropdown.setObjectName("colormap")
        self.colormap_dropdown.set(config.DEFAULT_COLORMAP)
        self.colormap_dropdown.setToolTip(
            "Colors of the image, the ROI view and the 3D map"
        )
        self.cmap_radio = RadioButtons(
            on_change=window.drawing.on_colormap_mode_change,
            button_labels=["Image", "100%", "Custom"],
            columns=3,
            start_value=window.settings.colormap_mode,
            label="Color Range",
            label_pos="top",
        )
        self.cmap_radio.setObjectName("colormap_mode")
        self.cmap_radio.setToolTip(
            "100% maps colors to 0–100% power: the same color is always the same level. "
            "Image maps them to the current image minimum and maximum, for weak "
            "beams. Custom uses your limits."
        )
        self.log_colors_checkbox = Checkbox(
            window.drawing.on_log_colors_change, "Logarithmic colors"
        )
        self.log_colors_checkbox.setObjectName("colormap_log")
        self.log_colors_checkbox.setToolTip(
            "Spread the colors over three decades below the color maximum (1000:1), "
            "to see faint wings and side lobes. Image, ROI view, power bar and saved "
            "color images; measurements and raw data are unaffected."
        )
        self.cmap_min_selector = FloatSelector(
            lambda _v: window.drawing.on_custom_range_change(), start_value=0.0,
            min_float=-1e6, max_float=1e6, step=0.5, decimals=1, label="Min [%]",
            select_all_on_focus=True,
        )  # fmt: skip
        self.cmap_min_selector.setObjectName("colormap_min")
        self.cmap_min_selector.setToolTip(
            "In Custom mode, signals at or below this level share the lowest color. Measurements stay unchanged."
        )
        self.cmap_max_selector = FloatSelector(
            lambda _v: window.drawing.on_custom_range_change(), start_value=100.0,
            min_float=-1e6, max_float=1e6, step=0.5, decimals=1, label="Max [%]",
            select_all_on_focus=True,
        )  # fmt: skip
        self.cmap_max_selector.setObjectName("colormap_max")
        self.cmap_max_selector.setToolTip(
            "In Custom mode, signals at or above this level share the highest color. Measurements stay unchanged."
        )
        self.power_bar_colormap = Dropdown(
            POWER_BAR_FILLS,
            lambda _: window.status_reports.update_power_palette(),
            label="Power bar colors",
            label_pos="top",
        )
        self.power_bar_colormap.setObjectName("power_bar_fill")
        self.power_bar_colormap.setToolTip(
            f"{POWER_BAR_FILLS[0]}: the bar shows the image's color map, so the "
            "color at the peak level is the color of the brightest image pixel.\n"
            f"{POWER_BAR_FILLS[1]}: the whole bar takes one color from blue (low) "
            "to red (high) by the peak power, independent of the color map."
        )

        def show_histogram(shown: bool) -> None:
            window.settings.power_histogram = shown
            window.power_column.set_histogram_shown(shown)

        self.power_histogram_checkbox = Checkbox(show_histogram, "Power bar histogram")
        self.power_histogram_checkbox.setObjectName("power_bar_histogram")
        self.power_histogram_checkbox.setToolTip(
            "Number of pixels at each level, left of the power bar (logarithmic, in the "
            "analyzed region)"
        )
        self.reset_peak_checkbox = Checkbox(
            lambda v: setattr(window.settings, "reset_peak_on_exposure", v),
            "Reset power bar max on exposure change",
            start_value=window.settings.reset_peak_on_exposure,
        )
        self.reset_peak_checkbox.setObjectName("reset_peak_on_exposure")
        self.reset_peak_checkbox.setToolTip(
            "The red line at the highest reading starts again when the exposure changes"
        )
        self.cmap_range_label = LiveLabel("Current full range: —")
        self.cmap_roi_range_label = LiveLabel("Current ROI range: —")
        self.cmap_use_current_button = Button(
            window.drawing.use_current_range, "Use current full range"
        )
        self.cmap_use_current_button.setToolTip(
            "Copy the current image range and switch to Custom"
        )
        self.cmap_use_roi_range_button = Button(
            lambda: window.drawing.use_current_range(roi=True), "Use current ROI range"
        )
        self.cmap_use_roi_range_button.setToolTip(
            "Copy the active ROI's range and switch to Custom"
        )

    def _build_region(self, window: MainWindow) -> None:
        self.roi_mode_radio = RadioButtons(
            window.camera_views.set_roi_mode,
            button_labels=[label for _mode, label in ROI_MODE_LABELS],
            columns=len(ROI_MODE_LABELS),
            start_value=RoiMode.ZOOMED,
            label="Analyzed region",
            label_pos="top",
        )
        self.roi_mode_radio.setObjectName("roi_mode")
        self.roi_mode_radio.setToolTip(
            "What the fit, profiles and measurements use. ROI: the red rectangle. "
            "Full: the whole image. Zoomed: the visible part of the full image (wheel "
            "or pinch: zoom, drag or two-finger scroll: move, double-click: whole image). "
            "The rectangle and the zoom are saved for each camera."
        )
        self.start_zoom_dropdown = Dropdown(
            list(START_ZOOM_CHOICES.values()),
            lambda text: window.camera_views.set_start_zoom_choice(
                next(key for key, name in START_ZOOM_CHOICES.items() if name == text)
            ),
            label="Zoomed in at start",
            restore_closed_state=False,  # remembered per camera
        )
        self.start_zoom_dropdown.setToolTip(
            "When this camera starts and only a part of its image is shown: keep "
            "that zoom or show the whole image."
        )
        self.start_zoom_dropdown.setEnabled(False)
        self.show_roi_checkbox = Checkbox(
            lambda _value: window.camera_views.set_roi_mode(self.roi_mode_radio.get()),
            "Show ROI outline",
            start_value=True,
        )
        self.show_roi_checkbox.setObjectName("show_roi_outline")
        self.show_roi_checkbox.setToolTip(
            "Show the boundary of the analyzed region. Hiding it keeps the same analysis region."
        )
        self.roi_same_cmap_checkbox = Checkbox()
        # short: it sits in the ROI View title bar (the tooltip says more)
        self.roi_same_cmap_checkbox.widget.setText("Full colors")
        self.roi_same_cmap_checkbox.setObjectName("roi_same_cmap")
        self.roi_same_cmap_checkbox.setToolTip(
            "Color the ROI view like the full image (else its own min..max)"
        )

    def _build_annotations(self, window: MainWindow) -> None:
        """Saturation highlight, measured contours and the three crosshairs."""
        show = window.drawing.set_image_overlay
        self.highlight_saturated_checkbox = Checkbox(
            lambda v: show("highlight_saturated", v),
            "Highlight saturated pixels",
            start_value=True,
        )
        self.highlight_saturated_checkbox.setObjectName("highlight_saturated")
        self.highlight_saturated_checkbox.setToolTip(
            "Pixels at or above the 'Saturated at' level in white (the camera frame as "
            "the power bar sees it). Saved images are unaffected."
        )
        self.saturation_percent_selector = FloatSelector(
            lambda v: setattr(window.settings, "saturation_percent", float(v)),
            start_value=99.0, min_float=1.0, max_float=100.0, step=0.5, decimals=1,
            label="Saturated at [%]",
        )  # fmt: skip
        self.saturation_percent_selector.setObjectName("saturation_percent")
        self.saturation_percent_selector.setToolTip(
            "Power (% of the camera's full scale, as in the power bar) from which "
            "'Highlight saturated pixels' colors a pixel. 100 % = only clipped pixels."
        )
        settings = window.settings

        def show_contour(fraction: float, visible: bool) -> None:
            shown = settings.shown_contours
            settings.shown_contours = (
                shown | {fraction} if visible else shown - {fraction}
            )

        self.beam_contour_checkboxes: dict[float, Checkbox] = {}
        for fraction, label, color in (
            (0.5, "Beam contour 50 % (FWHM)", "white"),
            (0.135, "Beam contour 13.5 % (1/e²)", "orange"),
        ):
            checkbox = Checkbox(
                lambda v, f=fraction: show_contour(f, v), label, start_value=True
            )
            checkbox.setObjectName(f"show_beam_contour_{round(fraction * 1000)}")
            checkbox.setToolTip(
                f"Outline ({color}) of the measured beam in the analyzed region where "
                f"it falls to {fraction * 100:g} % of the image's peak above the "
                "baseline (the median of the image's edge). Drawn from the image "
                "itself, not from the fit. 'Contours relative to ROI peak' uses the "
                "analyzed region's peak and edge."
            )
            self.beam_contour_checkboxes[fraction] = checkbox
        self.contours_of_region_checkbox = Checkbox(
            lambda v: show("contours_of_region", v), "Contours relative to ROI peak"
        )
        self.contours_of_region_checkbox.setObjectName("contours_of_region")
        self.contours_of_region_checkbox.setToolTip(
            "On: 50 % and 13.5 % refer to the brightest pixel of the analyzed region "
            "(the ROI or the visible part); keep it larger than the beam. Off: to the "
            "brightest pixel of the whole image, so zooming doesn't change the outlines."
        )
        self.contour_rate_selector = FloatSelector(
            lambda v: setattr(settings, "contour_rate_hz", float(v)),
            start_value=config.CONTOUR_MAX_RATE_HZ, min_float=0, max_float=200, step=1,
            decimals=1, label="Max contour rate [Hz]", empty_at_minimum=True,
        )  # fmt: skip
        self.contour_rate_selector.setObjectName("contour_max_rate_hz")
        self.contour_rate_selector.setToolTip(
            "Beam contours measured per second at most. Empty: no limit. Frames in "
            "between show the last ones. Lower it for a higher frame rate with large "
            "images."
        )
        self._build_line_widths(window)
        self.crosshair_checkboxes: dict[str, Checkbox] = {}
        tips = {
            "peak": "Red solid lines through the brightest pixel of the analyzed "
            "region (after the peak blur).",
            "centroid": "Cyan dashed lines through the D4σ power centroid.",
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

    def _build_line_widths(self, window: MainWindow) -> None:
        settings = window.settings
        side = "shorter side of the image (its part on screen)"
        wider = "Larger images get wider lines in proportion. Empty: always 1 pixel."
        self.line_width_selectors: dict[str, FloatSelector] = {}
        for key, label, start_value, tip in (
            (
                "half_pixel_lines_below_px",
                "½ px lines below [px]",
                config.HALF_PIXEL_LINES_BELOW_PX,
                (
                    "Contours, crosshairs, fit and size lines are half a camera pixel wide "
                    f"below this {side}. Empty: never. High values make large images "
                    "slower."
                ),
            ),
            (
                "double_lines_from_px",
                "2 px lines from [px]",
                config.DOUBLE_LINES_FROM_PX,
                (
                    "Crosshairs, fit axes, D4σ and D80 are 2 pixels wide from this "
                    f"{side}. {wider}"
                ),
            ),
            (
                "double_outlines_from_px",
                "2 px outlines from [px]",
                config.DOUBLE_OUTLINES_FROM_PX,
                (
                    "Beam contours and the fit outline are 2 pixels wide from this "
                    f"{side}. {wider}"
                ),
            ),
        ):
            selector = FloatSelector(
                lambda v, key=key: setattr(settings, key, int(v)),
                start_value=start_value, min_float=0, max_float=10_000, step=10,
                decimals=0, label=label, empty_at_minimum=True,
            )  # fmt: skip
            selector.setObjectName(key)
            selector.setToolTip(tip)
            self.line_width_selectors[key] = selector

    def _build_overlays(self, window: MainWindow) -> None:
        s = window.settings
        image_view = window.image_view
        self.grid_lines_selector = IntSelector(
            window.drawing.set_grid_lines,
            label="Grid Lines",
            start_value=9,
            min_int=0,
            max_int=200,
        )
        self.grid_lines_selector.setObjectName("grid_lines")
        self.grid_lines_selector.setToolTip(
            "Number of grid lines over the longer side of the image (0 = off). One runs "
            "through the center, so an even number gets one more."
        )
        self.show_x_checkbox = Checkbox(window.drawing.toggle_x_marker, "Show X")
        self.show_x_checkbox.setObjectName("show_x")
        self.show_x_checkbox.setToolTip(
            "Drag the X or move it with the arrow keys. Its position is saved for each camera."
        )
        self.show_circle_checkbox = Checkbox(
            image_view.set_circle_marker_visible, "Show Circle"
        )
        self.show_circle_checkbox.setObjectName("show_circle")
        self.show_circle_checkbox.setToolTip(
            "Drag the inside to move the circle (or use the arrow keys) and its edge to "
            "resize it around its center. The X takes priority where they overlap. "
            "Its position and size are saved for each camera."
        )
        self._build_annotations(window)
        self.ruler_checkbox = Checkbox(
            window.drawing.toggle_ruler, "Show Ruler", start_value=True
        )
        self.ruler_checkbox.setObjectName("show_ruler")
        self.ruler_checkbox.setToolTip(
            "The scale bar measures between the centers of the end ticks, using "
            "Camera → Pixel size."
        )
        self.edge_numbers_checkbox = Checkbox(
            image_view.set_edge_numbers, "Coordinates on edges", start_value=True
        )
        self.edge_numbers_checkbox.setObjectName("show_edge_numbers")
        self.edge_numbers_checkbox.setToolTip(
            "Coordinates along the bottom and left edges of the image: µm or mm from "
            "the bottom-left corner when the pixel size is set, else image pixels. "
            "Vertical positions everywhere grow upward from the bottom edge."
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
            "pixel: for the peak crosshair and the peak position. The maximum power "
            "stays that of the brightest single pixel. 0 = no smoothing."
        )
