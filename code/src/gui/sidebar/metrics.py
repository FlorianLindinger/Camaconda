"""Sidebar "Metrics" and "Long-term" sections: plots and recorded quantities."""

from __future__ import annotations  # MainWindow only in annotations: see TYPE_CHECKING

from typing import TYPE_CHECKING

from PySide6.QtWidgets import QHBoxLayout, QWidget
from src import config
from src.analysis import stability
from src.gui.file_naming import FILE_NAMING
from src.gui.panels.metrics import (
    DEFAULT_METRIC_COLUMNS,
    METRIC_HELP,
    METRIC_LABELS,
    MaxOnExposure,
)
from src.gui.panels.stability import LONG_TERM_FOLDER
from src.gui.sidebar.saving import SavePathSelector, file_naming_dropdown
from src.gui.widgets.buttons import Button
from src.gui.widgets.choices import Checkbox, RadioButtons
from src.gui.widgets.live_label import LiveLabel
from src.gui.widgets.number_fields import FloatSelector, IntSelector
from src.gui.widgets.sidebar import CollapsibleSection

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow


class MetricsControls:
    """Metrics plot and long-term run choices; changes go to ``window``."""

    def __init__(self, window: MainWindow) -> None:
        self.normalize_d80 = Checkbox(
            window.drawing.on_normalize_d80, "D80 as 1/e² diameter"
        )
        self.normalize_d80.setObjectName("normalize_d80")
        self.normalize_d80.setToolTip(
            "Show a Gaussian-equivalent 1/e² diameter in Metrics and the bars. Recorded D80 stays the measured diameter."
        )
        # shown in the Metrics panel's settings menu, not in the sidebar
        self.metrics_seconds_selector = IntSelector(
            window.drawing.on_metrics_history_change, label="History [s]",
            start_value=config.METRICS_DEFAULT_HISTORY_S,
            min_int=1, max_int=config.METRICS_MAX_HISTORY_S,
        )  # fmt: skip
        self.metrics_seconds_selector.setObjectName("metrics_history_s")
        self.metrics_seconds_selector.setToolTip("Time span of the Metrics panel")
        self.metrics_avg_selector = IntSelector(
            lambda v: window.camera_manager.set_average("metrics_average_frames", v),
            label="Metrics average frames",
            start_value=1,
            min_int=1,
            max_int=1000,
        )
        self.metrics_avg_selector.setObjectName("metrics_average_frames")
        self.metrics_avg_selector.setToolTip(
            "Additional frame averaging for ROI power, peak position, D4σ and D80"
        )
        self.redraw_rate = FloatSelector(
            start_value=1 / config.METRICS_PLOT_REFRESH_S,
            min_float=0,
            max_float=240,
            decimals=1,
            label="Max redraw FPS",
        )
        self.redraw_rate.widget.setSpecialValueText("Unlimited")
        self.redraw_rate.setObjectName("metrics_redraw_fps")
        self.redraw_rate.setToolTip(
            "Limit how often the Metrics plots are redrawn (0 = unlimited). Lower it "
            "if the window feels slow. The history is sampled separately."
        )
        self.redraw_fps_label = LiveLabel("now: —")
        self.redraw_fps_label.setToolTip(
            "The current redraw rate of the Metrics plots (while the tab is shown)"
        )
        self.max_on_exposure = RadioButtons(
            window.drawing.on_metrics_max_choice,
            ["Reset", "Scale", "Keep"],  # in the order of MaxOnExposure
            columns=3,
            start_value=MaxOnExposure.SCALE,
            label="Max lines on exposure change",
            label_pos="top",
        )
        self.max_on_exposure.setObjectName("metrics_max_on_exposure")
        self.max_on_exposure.setToolTip(
            "Reset starts a new maximum. Scale estimates it for the new exposure when possible, otherwise resets it. Keep preserves the previous maximum."
        )
        self.average_line_checkbox = Checkbox(
            window.drawing.on_metrics_average_line, "Average line", start_value=True
        )
        self.average_line_checkbox.setObjectName("metrics_average_line")
        self.average_line_selector = FloatSelector(
            window.drawing.on_metrics_average_line,
            start_value=config.METRICS_AVERAGE_LINE_S,
            min_float=0.1,
            max_float=3600,
            decimals=1,
            label="Average line window [s]",
        )
        self.average_line_selector.setObjectName("metrics_average_line_s")
        self.average_line_checkbox.setToolTip(
            "Show a centered moving average. The newest part changes as samples arrive. Exposure changes are kept separate."
        )
        self.average_line_selector.setToolTip(
            "Total duration in seconds, split equally before and after each sample."
        )
        default_plots = {key for column in DEFAULT_METRIC_COLUMNS for key in column}
        self.metric_checkboxes: dict[str, Checkbox] = {}
        for key, label in METRIC_LABELS.items():
            checkbox = Checkbox(
                lambda visible, key=key: window.drawing.set_metric_visible(
                    key, visible
                ),
                label,
                start_value=key in default_plots,
            )
            checkbox.setObjectName(f"metric_visible_{key}")
            checkbox.setToolTip(METRIC_HELP[key])
            self.metric_checkboxes[key] = checkbox
        #: in the CSV files; and those also shown in the Long-term tab
        self.record_checkboxes: dict[str, Checkbox] = {}
        self.run_plot_checkboxes: dict[str, Checkbox] = {}
        for checkboxes, name, default, tip in (
            (
                self.record_checkboxes,
                "stability_record",
                stability.LABELS,
                (
                    "Write {} to the run's CSV files. A change during a run applies to "
                    "the next one."
                ),
            ),
            (
                self.run_plot_checkboxes,
                "stability",
                stability.DEFAULT_QUANTITIES,
                "Show plot and statistics of {} in the Long-term tab (if recorded)",
            ),
        ):
            for key, label in stability.LABELS.items():
                checkbox = Checkbox(
                    lambda _v: window.captures.on_stability_quantities(),
                    label,
                    start_value=key in default,
                )
                checkbox.setObjectName(f"{name}_{key}")
                metric = {"fit_d": "width", "fit_error_percent": "fit_error"}.get(
                    key, key.removesuffix("_deg")
                )
                help_text = METRIC_HELP.get(metric) or _RUN_HELP[key]
                checkbox.setToolTip(f"{help_text} {tip.format(label)}")
                checkboxes[key] = checkbox
        self._build_size_rates(window)
        self._build_run_settings()

    def metrics_section(self) -> CollapsibleSection:
        rate_row = QWidget()
        row = QHBoxLayout(rate_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.redraw_rate, 1)
        row.addWidget(self.redraw_fps_label)
        return CollapsibleSection(
            "Metrics",
            rate_row,
            self.metrics_avg_selector,
            self.average_line_checkbox,
            self.average_line_selector,
            self.d4s_rate_selector,
            self.d4s_binning_checkbox,
            self.d80_rate_selector,
            self.size_rate_label,
            self.max_on_exposure,
            CollapsibleSection(
                "Plots", *self.metric_checkboxes.values(), self.normalize_d80
            ),
            expanded=False,
            tooltip="The Metrics tab: which plots it shows and how often it redraws",
        )

    def show_redraw_rate(self, fps: float | None) -> None:
        """The current Metrics redraw rate next to its limit."""
        text = "now: —" if fps is None else f"now: {fps:.0f}"
        if self.redraw_fps_label.text() != text:
            self.redraw_fps_label.setText(text)

    def run_section(self) -> CollapsibleSection:
        """The "Long-term" section: the settings of the Long-term tab."""
        return CollapsibleSection(
            "Long-term",
            CollapsibleSection(
                "Record", *self.record_checkboxes.values(), expanded=False
            ),
            CollapsibleSection(
                "Plot", *self.run_plot_checkboxes.values(), expanded=False
            ),
            self.run_every_selector,
            self.run_record_checkbox,
            self.run_path_selector,
            self.run_naming_dropdown,
            expanded=False,
            tooltip="Measurements over minutes to days (Long-term tab): "
            "samples and statistics (mean, spread, drift) saved as CSV",
        )

    def _build_size_rates(self, window: MainWindow) -> None:
        settings = window.settings
        self.d4s_rate_selector = FloatSelector(
            lambda v: setattr(settings, "d4s_rate_hz", float(v)),
            start_value=config.D4S_MAX_RATE_HZ, min_float=0, max_float=200, step=1,
            decimals=1, label="Max D4σ rate [Hz]", empty_at_minimum=True,
        )  # fmt: skip
        self.d4s_rate_selector.setObjectName("d4s_max_rate_hz")
        self.d4s_binning_checkbox = Checkbox(
            lambda v: setattr(settings, "d4s_binning", v),
            start_value=False,
            label="Fast D4σ (2 × 2 binning)",
        )
        self.d4s_binning_checkbox.setObjectName("d4s_binning")
        self.d4s_binning_checkbox.setToolTip(
            "Measures D4σ on averages of 2 × 2 pixels: about 6 times faster, with widths "
            "up to about 0.5 % different. For readouts, plots and long-term runs; "
            "M² and saved images always use every pixel."
        )
        self.d80_rate_selector = FloatSelector(
            lambda v: setattr(settings, "d80_rate_hz", float(v)),
            start_value=config.D80_MAX_RATE_HZ, min_float=0, max_float=200, step=1,
            decimals=1, label="Max D80 rate [Hz]", empty_at_minimum=True,
        )  # fmt: skip
        self.d80_rate_selector.setObjectName("d80_max_rate_hz")
        self.size_rate_label = LiveLabel("D4σ —   D80 —")
        self.size_rate_label.setToolTip(
            "Measurements per second over the last interval. Only requested quantities are measured."
        )
        self.low_rate_button = Button(self._lower_rates, "Reduce analysis load")
        self.low_rate_button.setToolTip(
            "Cap D4σ at 2 Hz, D80 at 1 Hz and Metrics redraw at 5 Hz. Adjust the fields to change the limits again."
        )
        for selector in (self.d4s_rate_selector, self.d80_rate_selector):
            selector.setToolTip(
                "Measured this often per second at most, for readouts, plots and "
                "long-term runs. Empty: with every metrics sample. Lower it for a "
                "higher frame rate with large images."
            )

    def _lower_rates(self) -> None:
        for selector, cap in (
            (self.d4s_rate_selector, 2),
            (self.d80_rate_selector, 1),
            (self.redraw_rate, 5),
        ):
            selector.set_and_trigger(min(selector.get() or cap, cap))

    def _build_run_settings(self) -> None:
        self.run_every_selector = FloatSelector(
            None, start_value=0.1, min_float=0.0, max_float=3600.0, step=0.1,
            decimals=2, label="Sample every [s]", empty_at_minimum=True,
        )  # fmt: skip
        self.run_every_selector.setObjectName("stability_every_s")
        self.run_every_selector.setToolTip(
            "Keep one sample per this many seconds. Empty: every sample "
            f"(about {1 / config.METRICS_COLLECT_PERIOD_S:.0f} per second)."
        )
        self.run_record_checkbox = Checkbox(label="Also Record Video")
        self.run_record_checkbox.setObjectName("stability_record_video")
        self.run_record_checkbox.setToolTip(
            "Record a video for the length of the run, with the Capture → Recording "
            "settings"
        )
        self.run_path_selector = SavePathSelector(
            LONG_TERM_FOLDER, "long_term", "Long-term file (.csv)"
        )
        self.run_path_selector.setObjectName("stability_path")
        self.run_path_selector.setToolTip(
            "Relative paths are saved in Documents/Camaconda/long-term. The statistics go into "
            "a second file ending in _stats.csv."
        )
        self.run_naming_dropdown = file_naming_dropdown("stability_file_naming")
        self.run_naming_dropdown.set(FILE_NAMING["time"])


_RUN_HELP = {
    "frame_max_percent": "Brightest pixel in the full frame, including outside the selected region.",
    "fit_ellipticity": "Ratio of the two fitted Gaussian diameters.",
    "centroid_x": "Horizontal signal-weighted center above the region median.",
    "centroid_y": "Vertical signal-weighted center above the region median.",
    "fps": "Camera acquisition rate in frames per second.",
    "sequence": "Camera frame used for the current sample.",
    "fit_sequence": "Source frame of the fitted Gaussian. A recent fit can be shared across samples.",
    "fit_age": "Seconds between the fitted frame and the sample frame.",
    "d4s_sequence": "Source frame of the most recent D4σ measurement since the previous row.",
    "d80_sequence": "Source frame of the most recent D80 measurement since the previous row.",
    "d4s_age": "Seconds since the source frame of the D4σ measurement.",
    "d80_age": "Seconds since the source frame of the D80 measurement.",
    "clipped": "1 if the camera averaging window included clipped pixels, otherwise 0.",
    "clipped_frames": "Total live frames reaching 100%, including frames between saved rows.",
    "background_subtracted": "1 when Camaconda used a background-corrected image for this sample, otherwise 0.",
    "background_rejections": "Total failed attempts to use a missing, unreadable or incompatible background.",
    "interruptions": "Total live camera reconnects and gaps longer than the camera's no-frame warning interval. Increases when acquisition resumes.",
    "exposure_changes": "Cumulative count of exposure adjustments.",
}
