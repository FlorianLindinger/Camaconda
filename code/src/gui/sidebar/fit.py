"""Sidebar "Fit" section: Gaussian fit limits, rate and overlays."""

from __future__ import annotations  # MainWindow only in annotations: see TYPE_CHECKING

from typing import TYPE_CHECKING

from pyapp.DONT_CHANGE.toolkit.choices import Checkbox, Dropdown
from pyapp.DONT_CHANGE.toolkit.number_fields import FloatSelector, IntSelector
from pyapp.DONT_CHANGE.toolkit.sidebar import CollapsibleSection
from PySide6.QtGui import QStandardItemModel
from PySide6.QtWidgets import QLabel
from src import config

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow


class FitControls:
    """Fit settings: they update ``window.settings`` and restart the fit."""

    def __init__(self, window: MainWindow) -> None:
        self._window = window
        #: fit error colors: yellow, orange and red thresholds in percent
        self.error_thresholds = config.FIT_ERROR_THRESHOLDS
        s = window.settings
        self.analysis_avg_selector = IntSelector(
            None, label="Fit average frames", start_value=1, min_int=1, max_int=1000,
        )  # fmt: skip
        # set after construction: setting its limits would report 1 frame first
        self.analysis_avg_selector.trigger_function = lambda v: (
            window.camera_manager.set_average("analysis_average_frames", v)
        )
        self.analysis_avg_selector.setObjectName("fit_average_frames")
        self.analysis_avg_selector.setToolTip(
            "Additional frame averaging of the fitted region (ROI and margin)"
        )
        self.symmetric_fit_checkbox = Checkbox(
            self._toggle_symmetric_fit, "Symmetric Gaussian"
        )
        self.symmetric_fit_checkbox.setObjectName("symmetric_gaussian")
        self.symmetric_fit_checkbox.setToolTip(
            "Fit a circular spot with one shared diameter and no rotation."
        )
        self.fit_center_outside_roi = Checkbox(
            lambda value: self._change_constraint("fit_center_outside_roi", value),
            "Allow center outside ROI",
            start_value=True,
        )
        self.fit_center_outside_roi.setObjectName("fit_center_outside_roi")
        self.fit_center_outside_roi.setToolTip(
            "Allow the Gaussian center anywhere in the camera image while fitting "
            "around the ROI."
        )
        self.fit_width_larger_than_roi = Checkbox(
            lambda value: self._change_constraint("fit_width_larger_than_roi", value),
            "Allow widths larger than ROI",
            start_value=True,
        )
        self.fit_width_larger_than_roi.setObjectName("fit_width_larger_than_roi")
        self.fit_width_larger_than_roi.setToolTip(
            "When off, cap the fit's horizontal and vertical diameters at the ROI "
            "width and height."
        )
        self.fit_width_unit = Dropdown(
            ("px", "µm"), self._on_width_unit_change, "Width limit units"
        )
        self.fit_width_unit.setObjectName("fit_width_limit_unit")
        self.fit_width_unit.setToolTip(
            "Set Camera → Pixel size to enable micrometer limits."
        )
        self.fit_width_fields = self._make_width_fields("px", "px")
        self.fit_width_um_fields = self._make_width_fields("µm", "um")
        self.fit_width_message = QLabel("Min width is greater than max width.")
        self.fit_width_message.setWordWrap(True)
        self.fit_width_message.hide()
        self.fit_intensity_unit = Dropdown(
            ("%", "counts"), self._on_intensity_unit_change, "Limit units"
        )
        self.fit_intensity_unit.setObjectName("fit_intensity_limit_unit")
        self.fit_intensity_unit.setToolTip(
            "%: the power scale of the bar (0 % at the camera's zero level, or at the "
            "background when it is subtracted). counts: raw camera values."
        )
        self.fit_rate_selector = FloatSelector(
            lambda v: setattr(s, "fit_rate_hz", float(v)),
            start_value=config.FIT_MAX_RATE_HZ, min_float=0, max_float=200, step=1,
            decimals=1, label="Max fit rate [Hz]",
        )  # fmt: skip
        self.fit_rate_selector.widget.setSpecialValueText("Unlimited")
        self.fit_rate_selector.setObjectName("fit_max_rate_hz")
        self.fit_rate_selector.setToolTip(
            "Fits started per second at most (0 = as fast as the computer can). "
            "Lower it to save CPU; the Fit FPS bar readout (off by default) shows the actual rate."
        )
        self.fit_intensity_fields: dict[str, list[FloatSelector]] = {}
        for name in ("amplitude", "offset", "peak"):
            floor = -0.01 if name == "amplitude" else -1e12
            fields = []
            for edge in ("Min", "Max"):
                field = FloatSelector(
                    self._on_intensity_change,
                    start_value=floor,
                    min_float=floor,
                    max_float=1e12,
                    step=1,
                    decimals=2,
                    label=f"{edge} {name} [%]",
                    empty_at_minimum=True,
                )
                field.setObjectName(f"fit_{edge.lower()}_{name}_limit")
                blank = (
                    "Blank limits it to 100 % of the camera range, "
                    "or to the range of the image if that is larger."
                    if (edge, name) == ("Max", "amplitude")
                    else "Blank leaves this endpoint open."
                )
                field.setToolTip(
                    f"{blank} Set equal endpoints to fix the "
                    "value. Offset is the Gaussian baseline. Peak is offset plus "
                    "amplitude."
                )
                fields.append(field)
            self.fit_intensity_fields[name] = fields
        self.fit_intensity_message = QLabel()
        self.fit_intensity_message.setWordWrap(True)
        self.fit_intensity_message.hide()
        self.fit_error_fields: list[FloatSelector] = []
        for color, default in zip(
            ("Yellow", "Orange", "Red"), config.FIT_ERROR_THRESHOLDS
        ):
            field = FloatSelector(
                None, start_value=default, min_float=0, max_float=100,
                decimals=1, step=1, label=f"{color} at [%]",
            )  # fmt: skip
            field.setObjectName(f"fit_error_{color.lower()}_percent")
            field.trigger_function = self._on_error_threshold_change
            field.setToolTip(
                "The fit error has this color from this value on; from yellow on,\n"
                "the quality note warns as well. 0 % is a perfect Gaussian. Two separate\n"
                "beams give 40 % or more, a flat-top beam about 25 %."
            )
            self.fit_error_fields.append(field)
        self.fit_error_threshold_message = QLabel("Use ascending thresholds.")
        self.fit_error_threshold_message.hide()
        self.show_fit_checkbox = Checkbox(
            lambda v: self._set_overlay("show_fit", v),
            "Show fit ellipse",
            start_value=True,
        )
        self.show_fit_checkbox.setObjectName("show_fit_ellipse")
        self.show_fit_checkbox.setToolTip("Draw the fitted 1/e² ellipse")
        self.fit_guides: list[Checkbox] = []
        for key, label in (
            ("show_fit_minor", "Show minor axis"),
            ("show_fit_major", "Show major axis"),
            ("show_fit_center", "Show fit center"),
        ):
            checkbox = Checkbox(
                lambda value, key=key: self._set_overlay(key, value), label
            )
            checkbox.setObjectName(key)
            checkbox.setToolTip(
                {
                    "show_fit_minor": "Draw the shorter 1/e² diameter of the fitted Gaussian.",
                    "show_fit_major": "Draw the longer 1/e² diameter of the fitted Gaussian.",
                    "show_fit_center": "Mark the center estimated by the Gaussian fit, which may differ from the brightest pixel.",
                }[key]
            )
            self.fit_guides.append(checkbox)

    def section(self) -> CollapsibleSection:
        intensity_limits = CollapsibleSection(
            "Gaussian intensity limits (saved per camera)",
            self.fit_intensity_unit,
            *(
                field
                for fields in self.fit_intensity_fields.values()
                for field in fields
            ),
            self.fit_intensity_message,
        )
        # saved layout key
        intensity_limits.setObjectName("section_Gaussian intensity limits")
        return CollapsibleSection(
            "Fit",
            self.analysis_avg_selector,
            self.fit_rate_selector,
            self.symmetric_fit_checkbox,
            self.fit_center_outside_roi,
            self.fit_width_larger_than_roi,
            self.fit_width_unit,
            *self.fit_width_fields,
            *self.fit_width_um_fields,
            self.fit_width_message,
            intensity_limits,
            CollapsibleSection(
                "Fit error colors",
                *self.fit_error_fields,
                self.fit_error_threshold_message,
            ),
            self.show_fit_checkbox,
            *self.fit_guides,
            expanded=False,
        )

    def sync_width_controls(self) -> None:
        """Show the width limits of the chosen unit; say why they don't apply."""
        settings = self._window.settings
        calibrated = settings.pixel_size_um is not None
        physical = settings.fit_width_limit_unit == "µm"
        model = self.fit_width_unit.widget.model()
        micrometers = model.item(1) if isinstance(model, QStandardItemModel) else None
        if micrometers is not None:
            micrometers.setEnabled(calibrated)
        for field in self.fit_width_fields:
            field.setVisible(not physical)
        for field in self.fit_width_um_fields:
            field.setVisible(physical)
            field.setEnabled(calibrated)
        minimum, maximum = (
            settings.fit_width_limits_um if physical else settings.fit_width_limits_px
        )
        message = ""
        if physical and not calibrated:
            message = "µm limits paused. Set Camera → Pixel size."
        elif minimum is not None and maximum is not None and minimum > maximum:
            message = "Min width is greater than max width."
        self.fit_width_message.setText(message)
        self.fit_width_message.setVisible(bool(message))

    def _set_overlay(self, key: str, visible: bool) -> None:
        setattr(self._window.settings, key, visible)
        self._window.drawing.sync_fit_demand()

    def _toggle_symmetric_fit(self, state: bool) -> None:
        window = self._window
        if window.settings.symmetric_fit != state:
            window.settings.symmetric_fit = state
            window.drawing.invalidate_fit()
            if window.state.ui_built:
                window.bars.refresh_bottom_bar()

    def _change_constraint(self, name: str, value: object) -> None:
        settings = self._window.settings
        if getattr(settings, name) != value:
            setattr(settings, name, value)
            self._window.drawing.invalidate_fit()

    def _make_width_fields(self, unit: str, key: str) -> list[FloatSelector]:
        fields = []
        for name in ("min", "max"):
            field = FloatSelector(
                None, start_value=0, min_float=0, max_float=1e9, step=1,
                decimals=0 if key == "px" else 2,
                label=f"{name.title()} width [{unit}]", empty_at_minimum=True,
            )  # fmt: skip
            field.trigger_function = lambda _value, key=key: self._on_width_change(key)
            field.setObjectName(f"fit_{name}_width_{key}")
            field.setToolTip(
                "Applies to both Gaussian 1/e² diameters. "
                + (
                    "Leave blank for no limit."
                    if name == "min"
                    else "Blank limits them to the longer side of the camera image."
                )
            )
            fields.append(field)
        return fields

    def _on_intensity_change(self, _value: float) -> None:
        bounds = tuple(
            tuple(
                field.get() if field.get() != field.get_minimum() else None
                for field in fields
            )
            for fields in self.fit_intensity_fields.values()
        )
        invalid = any(
            low is not None and high is not None and low > high for low, high in bounds
        )
        if not invalid:
            (a_min, a_max), (o_min, o_max), (p_min, p_max) = bounds
            lowest_peak = (a_min or 0) + o_min if o_min is not None else None
            highest_peak = (
                a_max + o_max if a_max is not None and o_max is not None else None
            )
            invalid = (
                p_min is not None and highest_peak is not None and p_min > highest_peak
            ) or (p_max is not None and lowest_peak is not None and p_max < lowest_peak)
        self.fit_intensity_message.setText(
            "These intensity limits have no common solution."
        )
        self.fit_intensity_message.setVisible(invalid)
        self._change_constraint("fit_intensity_bounds", bounds)

    def _on_intensity_unit_change(self, unit: str) -> None:
        for name, fields in self.fit_intensity_fields.items():
            for edge, field in zip(("Min", "Max"), fields):
                if field.label is not None:  # made with a label
                    field.label.setText(f"{edge} {name} [{unit}]")
        self._change_constraint("fit_intensity_unit", unit)

    def _on_width_unit_change(self, unit: str) -> None:
        self._change_constraint("fit_width_limit_unit", unit)
        self.sync_width_controls()

    def _on_width_change(self, key: str) -> None:
        fields = self.fit_width_fields if key == "px" else self.fit_width_um_fields
        minimum, maximum = (field.get() or None for field in fields)
        self._change_constraint(f"fit_width_limits_{key}", (minimum, maximum))
        self.sync_width_controls()

    def _on_error_threshold_change(self, _value: float) -> None:
        yellow, orange, red = (field.get() for field in self.fit_error_fields)
        valid = yellow <= orange <= red
        self.fit_error_threshold_message.setVisible(not valid)
        if valid:
            self.error_thresholds = (yellow, orange, red)
            window = self._window
            window.settings.fit_warning_percent = yellow
            window.roi_metrics_plot_widget.set_fit_error_thresholds(
                self.error_thresholds
            )
            window.bars.refresh_bottom_bar()
