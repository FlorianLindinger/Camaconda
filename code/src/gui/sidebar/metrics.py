"""Sidebar "Metrics" and "Stability" sections: which plots and quantities to show."""

from __future__ import annotations  # MainWindow only in annotations: see TYPE_CHECKING

from typing import TYPE_CHECKING

from src import config
from src.analysis import stability
from src.gui.plots import ANGLE_PLOT_LABELS, METRIC_LABELS, SIZE_PLOT_LABELS
from src.gui.qt_helpers import Checkbox, CollapsibleSection, IntSelector

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow


class MetricsControls:
    """Metrics plot and stability run choices; changes go to ``window``."""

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
            window._on_metrics_history_change, label="History [s]", start_value=60,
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
            "Additional frame averaging for ROI signal, peak position, D4σ and D80"
        )
        self.metric_checkboxes: dict[str, Checkbox] = {}
        for key, label in METRIC_LABELS.items():
            checkbox = Checkbox(
                lambda visible, key=key: window._set_metric_visible(key, visible),
                label,
                start_value=key not in {*SIZE_PLOT_LABELS, *ANGLE_PLOT_LABELS}
                and key != "fit_error",
            )
            checkbox.setObjectName(f"metric_visible_{key}")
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

    def metrics_section(self) -> CollapsibleSection:
        return CollapsibleSection(
            "Metrics",
            self.metrics_avg_selector,
            *self.metric_checkboxes.values(),
            self.normalize_d80,
            expanded=False,
        )

    def stability_section(self) -> CollapsibleSection:
        return CollapsibleSection(
            "Stability",
            *self.stability_checkboxes.values(),
            expanded=False,
            tooltip="What a stability run records, plots and summarizes",
        )
