"""Sidebar "Long-term → Log" part: write chosen metrics to a CSV file at intervals."""

from __future__ import annotations  # MainWindow only in annotations: see TYPE_CHECKING

import logging
from collections.abc import Iterable
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QListWidget, QListWidgetItem
from src.core.data_log import LOG_METRICS, DataLogger
from src.core.log import PROBLEM
from src.core.saving import (
    notify_saved,
    resolve_save_path,
    saved_path_html,
    strip_ending,
    unique_path,
)
from src.gui.bottom_bar import MODEL_FREE_SIZES
from src.gui.qt_helpers import (
    Button,
    CollapsibleSection,
    FilePathSelector,
    FloatSelector,
)
from src.gui.sidebar.saving import SNAPSHOT_ENDINGS, file_naming_dropdown

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow

log = logging.getLogger(__name__)

DEFAULT_LOG_METRICS = ("frame_max_percent", "max", "width_um", "fit_x_um", "fit_y_um")


class DataLogControls:
    """Data log button and settings; the log runs on a timer of ``window``."""

    def __init__(self, window: MainWindow) -> None:
        self._window = window
        self.logger = DataLogger()
        #: a logged value comes from the fit, so the fit must keep running
        self.needs_fit = False
        self._timer = QTimer(window)
        self._timer.timeout.connect(self.tick)
        self.log_button = Button(self.toggle, _START_TEXT)
        self.log_button.setToolTip(
            "Write the ticked values to a CSV file every 'Every' seconds, row by row "
            "while it runs (Ctrl+L)"
        )
        self.log_metrics_list = _LogMetricsList()
        self.log_metrics_list.setObjectName("log_metrics")
        # Keep the exported CSV schema stable while using signal units in the UI.
        signal_labels = {
            "frame_max_percent": "Full image peak power [%]",
            "max": "ROI peak power [%]",
            "mean": "ROI mean power [%]",
            "sum": "Integrated ROI power [%·px/1000]",
        }
        for key, label in LOG_METRICS.items():
            item = QListWidgetItem(signal_labels.get(key, label))
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            checked = key in DEFAULT_LOG_METRICS
            item.setCheckState(
                Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
            )
            self.log_metrics_list.addItem(item)
        self.log_metrics_list.setMinimumHeight(140)
        self.log_metrics_list.setToolTip("Tick the values to log")
        self.log_interval_selector = FloatSelector(
            None, start_value=0.1, min_float=0.01, max_float=3600.0, step=0.1,
            decimals=2, label="Every [s]",
        )  # fmt: skip
        self.log_interval_selector.setObjectName("log_every_s")
        self.log_duration_selector = FloatSelector(
            None, start_value=0.0, min_float=0.0, max_float=7 * 24 * 60.0, step=1,
            decimals=2, label="For [min]", empty_at_minimum=True,
        )  # fmt: skip
        self.log_duration_selector.setObjectName("log_duration_min")
        self.log_duration_selector.setToolTip("Empty: until stopped")
        self.log_path_selector = FilePathSelector(
            start_value="log", label="Select Path", placeholder_text="Log file (.csv)"
        )
        self.log_path_selector.setObjectName("log_path")
        self.log_path_selector.setToolTip("Relative paths are saved in captures/logs")
        self.log_naming_dropdown = file_naming_dropdown("log_file_naming")

    def section(self) -> CollapsibleSection:
        return CollapsibleSection(
            "Log",
            self.log_button,
            self.log_metrics_list,
            self.log_interval_selector,
            self.log_duration_selector,
            self.log_path_selector,
            self.log_naming_dropdown,
            tooltip="Values written to a CSV file while it runs: for any length",
        )

    def toggle(self) -> None:
        """Start a data log with the ticked values, or stop the running one."""
        if self.logger.running:
            self.stop()
            return
        window = self._window
        keys = self.log_metrics_list.get_saved_state()
        if not keys:
            log.log(PROBLEM, "Tick at least one value to log")
            return
        base = strip_ending(
            resolve_save_path(self.log_path_selector.get(), "logs"),
            SNAPSHOT_ENDINGS,
        )
        target = window._output_target(
            base, ".csv", "Log file", self.log_naming_dropdown.get()
        )
        if target is None:
            return
        path = unique_path(target[0], ".csv", target[1])
        self.logger.start(
            path,
            keys,
            self.log_interval_selector.get(),
            self.log_duration_selector.get() * 60,
            frame_based=True,
        )
        window.settings.logged_sizes = frozenset(
            key
            for column in keys
            if (key := column.rsplit("_", 1)[0]) in MODEL_FREE_SIZES
        )
        window.settings.logging_enabled = True
        self.needs_fit = any(k.startswith("fit_") or k == "width_um" for k in keys)
        window._sync_fit_demand()
        window._set_operation_active("data log", True)
        self._timer.start(
            min(50, max(10, round(500 * self.log_interval_selector.get())))
        )
        self.log_button.widget.setText("Stop Log (Ctrl+L)")
        window._update_activity()
        log.info(f"Logging to {path.name} ...")

    def tick(self) -> None:
        """Add the latest values; stop when the log is complete or fails."""
        window = self._window
        values = window.shared.latest_metrics.get() or {}
        try:
            if self.logger.add(values):
                return
        except OSError as error:
            log.error(f"Could not write the data log: {error}")
        else:
            # A timed log closes its file before add() returns False.
            if self._timer.isActive() and self.logger.path and self.logger.rows:
                notify_saved(
                    "Long-term log finished",
                    "1 row saved"
                    if self.logger.rows == 1
                    else f"{self.logger.rows:,} rows saved",
                    self.logger.path,
                )
        self.stop()

    def stop(self) -> None:
        window = self._window
        was_running = self._timer.isActive()
        try:
            self.logger.stop()
        except OSError as error:
            log.error(f"Could not close the data log: {error}")
        self._timer.stop()
        window.settings.logging_enabled = False
        window.settings.logged_sizes = frozenset()
        self.needs_fit = False
        window._sync_fit_demand()
        window._set_operation_active("data log", False)
        self.log_button.widget.setText(_START_TEXT)
        window._update_activity()
        if was_running and self.logger.path is not None:
            log.info(f"Logged {self.logger.rows} rows")
            window._print_html(saved_path_html(self.logger.path))


# --- Private helpers ---

_START_TEXT = "Start Log (Ctrl+L)"


class _LogMetricsList(QListWidget):
    def get_saved_state(self) -> list[str]:
        return [
            item.data(Qt.ItemDataRole.UserRole)
            for index in range(self.count())
            if (item := self.item(index)).checkState() == Qt.CheckState.Checked
        ]

    def restore_saved_state(self, keys: Iterable[str]) -> None:
        selected = set(keys)
        for index in range(self.count()):
            item = self.item(index)
            checked = item.data(Qt.ItemDataRole.UserRole) in selected
            item.setCheckState(
                Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
            )
