"""Sidebar "Metrics" and "Long-term → Run" sections: plots and recorded quantities."""

from __future__ import annotations  # MainWindow only in annotations: see TYPE_CHECKING

from typing import TYPE_CHECKING

from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget
from src import config
from src.analysis import stability
from src.gui.file_naming import FILE_NAMING
from src.gui.panels import LONG_TERM_FOLDER
from src.gui.plots import ANGLE_PLOT_LABELS, METRIC_LABELS, SIZE_PLOT_LABELS
from src.gui.qt_helpers import (
    Checkbox,
    CollapsibleSection,
    FloatSelector,
    IntSelector,
)
from src.gui.sidebar.saving import SavePathSelector, file_naming_dropdown

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow


class MetricsControls:
    """Metrics plot and long-term run choices; changes go to ``window``."""

    def __init__(self, window: MainWindow) -> None:
        s = window.settings
        self.normalize_d80 = Checkbox(window._on_normalize_d80, "D80 as 1/e² diameter")
        self.normalize_d80.setObjectName("normalize_d80")
        self.normalize_d80.setToolTip(
            "Multiply D80 by √(2 / ln 5). D4σ and fitted widths already use the "
            "Gaussian 1/e² convention."
        )
        # shown in the Metrics panel's settings menu, not in the sidebar
        self.metrics_seconds_selector = IntSelector(
            window._on_metrics_history_change, label="History [s]", start_value=30,
            min_int=1, max_int=config.METRICS_MAX_HISTORY_S,
        )  # fmt: skip
        self.metrics_seconds_selector.setObjectName("metrics_history_s")
        self.metrics_seconds_selector.setToolTip("Time span of the Metrics panel")
        self.metrics_avg_selector = IntSelector(
            lambda v: setattr(s, "metrics_average_frames", v),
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
        self.redraw_fps_label = QLabel("now: —")
        self.redraw_fps_label.setToolTip(
            "The current redraw rate of the Metrics plots (while the tab is shown)"
        )
        # off at the start: plots that rarely matter and cost space or CPU
        hidden_at_start = {
            *SIZE_PLOT_LABELS,
            *ANGLE_PLOT_LABELS,
            "fit_error",
            "peak_x",
            "peak_y",
        }
        self.metric_checkboxes: dict[str, Checkbox] = {}
        for key, label in METRIC_LABELS.items():
            checkbox = Checkbox(
                lambda visible, key=key: window._set_metric_visible(key, visible),
                label,
                start_value=key not in hidden_at_start,
            )
            checkbox.setObjectName(f"metric_visible_{key}")
            if key == "sum":
                checkbox.setToolTip(config.ROI_SUM_UNIT_TOOLTIP)
            self.metric_checkboxes[key] = checkbox
        self.stability_checkboxes: dict[str, Checkbox] = {}
        for key, label, _unit in stability.QUANTITIES:
            checkbox = Checkbox(
                lambda _v: window._on_stability_quantities(),
                label,
                start_value=key in stability.DEFAULT_QUANTITIES,
            )
            checkbox.setObjectName(f"stability_{key}")
            self.stability_checkboxes[key] = checkbox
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
        """The "Run" part of the Long-term section (the Long-term tab's settings)."""
        return CollapsibleSection(
            "Run",
            CollapsibleSection("Quantities", *self.stability_checkboxes.values()),
            self.run_every_selector,
            self.run_record_checkbox,
            self.run_path_selector,
            self.run_naming_dropdown,
            tooltip="A run in the Long-term tab: plots and statistics (mean, spread, "
            "drift) of the chosen quantities, saved as CSV at its end",
        )

    def _build_run_settings(self) -> None:
        self.run_every_selector = FloatSelector(
            None, start_value=0.0, min_float=0.0, max_float=3600.0, step=0.1,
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
            LONG_TERM_FOLDER, "run", "Run file (.csv)"
        )
        self.run_path_selector.setObjectName("stability_path")
        self.run_path_selector.setToolTip(
            "Relative paths are saved in captures/long-term. The statistics go into "
            "a second file ending in _stats.csv."
        )
        self.run_naming_dropdown = file_naming_dropdown("stability_file_naming")
        self.run_naming_dropdown.set(FILE_NAMING["time"])
