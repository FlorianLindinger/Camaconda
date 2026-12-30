"""The Long-term tab: record chosen quantities and summarize their stability."""

import logging
import time
from collections.abc import Callable, Collection, Mapping
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import numpy as np
from pyapp.DONT_CHANGE.toolkit.buttons import Button
from pyapp.DONT_CHANGE.toolkit.live_label import LiveLabel
from pyapp.DONT_CHANGE.toolkit.log import PROBLEM
from pyapp.DONT_CHANGE.toolkit.number_fields import FloatSelector
from pyapp.DONT_CHANGE.toolkit.toolbar import ScrollingRow
from PySide6.QtCore import QTimer, Signal
from PySide6.QtGui import QFont, QShowEvent
from PySide6.QtWidgets import QFrame, QScrollArea, QSizePolicy, QVBoxLayout, QWidget
from src import config
from src.analysis import stability
from src.core.metrics_loop import MetricsLoop
from src.core.saving import notify_saved, unique_path
from src.core.session import captures_folder
from src.gui.panels.empty_hint import EmptyHint
from src.gui.panels.live_plot import LazyPlotPanel
from src.gui.panels.time_plots import MetricTimePlot
from src.outputs import Overwrite

log = logging.getLogger(__name__)

START_RUN_TEXT = "Start Long-term Run"

STOP_RUN_TEXT = "Stop Long-term Run"

LONG_TERM_FOLDER = "long-term"  # in the captures or session folder

BACKUP_PERIOD_S = 5.0  # a crash loses at most this much of a long-term run


class StabilityPanel(LazyPlotPanel):
    """Long-term run: records pointing, signal and width and shows statistics."""

    activity_changed = Signal(bool)
    files_finished = Signal()

    #: plot colors, one per quantity in stability.QUANTITIES order
    COLORS = (
        "#1f77b4", "#4c9be8", "#2ca02c", "#8c564b", "#d627cf", "#17becf", "#ff7f0e",
        "#bcbd22", "#7f7f7f", "#9467bd", "#c77f3a", "#d45087", "#e377c2", "#1a9e77",
        "#d62728", "#3b6fd6", "#a05195", "#7a8b2f", "#b5651d", "#665191", "#5f9ea0",
    )  # fmt: skip

    def __init__(self, metrics_loop: MetricsLoop) -> None:
        super().__init__()
        self.run = metrics_loop.stability
        self._settings = metrics_loop.settings
        self._pixel_size_um: float | None = None  # at the start of the run
        self.quantities: tuple[str, ...] = stability.DEFAULT_QUANTITIES  # recorded
        self._plotted: frozenset[str] = frozenset(stability.DEFAULT_QUANTITIES)
        self._statistics = stability.RunningStatistics()
        self._statistics_samples = 0  # of the run's samples, those included in it
        self._scaled: dict[str, np.ndarray] = {}
        self._statistics_run: float | None = None  # start time of that run
        self._was_running = False
        self._next_update = 0.0  # time.perf_counter() of the next plots and statistics
        #: seconds between kept samples (0: all); set by the main window
        self.sample_every: Callable[[], float] = lambda: 0.0
        #: (path without ending, overwrite) for a new run; None cancels the start
        self.output_target: Callable[[], tuple[Path, Overwrite] | None] = (
            _default_target
        )
        self._target: tuple[Path, Overwrite] | None = None
        # writing hours of samples takes seconds; one thread: runs never share a name
        self._save_executor = ThreadPoolExecutor(1, thread_name_prefix="save-run")
        self._save_job: Future[None] | None = None
        self._backup: _RunBackup | None = None
        self._backup_job: Future[None] | None = None
        self._next_backup = 0.0  # time.perf_counter()
        self._refresh_timer = QTimer(self, interval=500)
        self._refresh_timer.timeout.connect(self.refresh)
        self.duration_selector = FloatSelector(
            None, start_value=5.0, min_float=0.0, max_float=7 * 24 * 60, step=1,
            decimals=2, label="Duration [min]", empty_at_minimum=True,
        )  # fmt: skip
        self.duration_selector.setObjectName("stability_duration_min")
        self.duration_selector.setToolTip(
            "How long to record (fractions of a minute work too). Empty: until stopped."
        )
        self.start_button = Button(self.toggle, START_RUN_TEXT)
        self.start_button.setToolTip(
            "Save samples and statistics at the end. During the run an unfinished CSV is updated about every five seconds."
        )
        self.progress_label = LiveLabel()
        self.stats_label = LiveLabel()
        self.stats_label.setFont(QFont("Consolas", 8))
        self.stats_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.stats_label.setToolTip(
            "std% = standard deviation relative to the mean; p-p = peak to peak; "
            "drift = slope of a straight line fit. Pointing = RMS distance of the fit "
            "center from its mean."
        )
        # empty until the plots are made: loops over it then do nothing
        self._plots: dict[str, MetricTimePlot] = {}
        controls = ScrollingRow()
        controls.addWidget(self.duration_selector, optional=True)
        controls.addWidget(self.start_button)
        controls.addWidget(self.progress_label)
        # the plots scroll instead of setting a large minimum height for all tabs
        plot_area = QWidget()
        self._plot_layout = QVBoxLayout(plot_area)
        self._plot_layout.setContentsMargins(0, 0, 0, 0)
        self.plot_scroll = QScrollArea()
        self.plot_scroll.setWidgetResizable(True)
        self.plot_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.plot_scroll.setWidget(plot_area)
        self.hint = EmptyHint(
            "Record power, position and size over time.",
            Button(self.toggle, START_RUN_TEXT, tooltip=self.start_button.toolTip()),
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(controls)
        layout.addWidget(self.stats_label)
        layout.addWidget(self.plot_scroll, 1)
        layout.addWidget(self.hint, 1)
        self._show_hint(True)
        self.set_quantities(self.quantities)

    @property
    def plots(self) -> dict[str, MetricTimePlot]:
        """The plot of each quantity in stability.QUANTITIES, also of hidden ones."""
        self.build_plots()
        return self._plots

    def _make_plots(self) -> None:
        for index, (key, label, _unit) in enumerate(stability.QUANTITIES):
            color = self.COLORS[index % len(self.COLORS)]
            plot = MetricTimePlot(
                label, color=color, show_xlabel=True, preserve_gaps=True
            )
            plot.show_values_right()
            self._plot_layout.addWidget(plot, 1)
            self._plots[key] = plot
        self._show_plots()
        # a run that was started or finished before the plots were needed
        samples = self.run.series(stability.sample_key(k) for k in self.quantities)
        if len(samples["t"]):
            self._show(samples)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if self._plots_built:
            self._next_update = 0
            samples = self.run.series(stability.sample_key(k) for k in self.quantities)
            if len(samples["t"]):
                self._show(samples)

    def set_quantities(self, keys: Collection[str]) -> None:
        """Record these quantities (keys of stability.QUANTITIES)."""
        self.quantities = tuple(key for key in stability.LABELS if key in keys)
        self._statistics_run = None
        self._show_plots()

    def set_plotted(self, keys: Collection[str]) -> None:
        """Show plots and statistics of these quantities, if they are recorded."""
        self._plotted = frozenset(keys)
        self._scaled.clear()
        self._show_plots()
        self._next_update = 0.0

    def refresh(self) -> None:
        """Refresh progress and finish the run even when no camera frames arrive."""
        if self.run.running and self.run.progress >= 1:
            self.run.stop(completed=True)
        running = self.run.running
        if running:
            elapsed = self.run.elapsed
            if self.run.duration_s > 0:
                remaining = (1 - self.run.progress) * self.run.duration_s
                text = f"{self.run.progress * 100:.0f} %, {remaining:.0f} s left"
            else:
                text = f"{elapsed:.0f} s, until stopped"
            self.progress_label.setText(text)
        started = time.perf_counter()
        if running and started >= self._next_backup:
            self._back_up()
        if running and started < self._next_update:
            return
        samples = self.run.series(stability.sample_key(k) for k in self.quantities)
        if len(samples["t"]):
            self._show(samples)
        # the plots use every sample: update less often once that takes long
        finished = time.perf_counter()
        self._next_update = finished + 10 * (finished - started)
        if self._was_running and not running:
            self._was_running = False
            self._refresh_timer.stop()
            try:
                self._finish(
                    *stability.convert(samples, self.quantities, self._pixel_size_um)
                )
            finally:
                self.activity_changed.emit(False)

    def stop(self):
        if self._was_running:
            self.run.stop()
            self.refresh()

    def wait_until_saved(self) -> None:
        """Return once the last run's files are written."""
        if self._save_job is not None:
            self._save_job.result()

    def toggle(self) -> None:
        """Start a run, or stop and save the running one."""
        if self._was_running:
            self.stop()
            return
        if not self.quantities:
            log.log(PROBLEM, "Tick at least one quantity under Long-term → Record")
            return
        self._target = self.output_target()
        if self._target is None:
            return
        self._pixel_size_um = self._settings.pixel_size_um
        self._update_titles()
        duration_s, every_s = self.duration_selector.get() * 60, self.sample_every()
        memory = stability.memory_text(
            len(self.quantities),
            duration_s,
            max(every_s, config.METRICS_COLLECT_PERIOD_S),
        )
        if memory:
            log.info(
                f"This long-term run can need up to {memory} of memory. Fewer quantities "
                "or a longer time between samples need less."
            )
        self.run.start(duration_s, every_s, self.quantities)
        self._backup = _RunBackup(
            self._target[0], self.quantities, self._pixel_size_um, self.run.start_time
        )
        self._backup_job = None
        self._next_backup = time.perf_counter() + BACKUP_PERIOD_S
        self._was_running = True
        self._next_update = 0.0
        self.activity_changed.emit(True)
        self._refresh_timer.start()
        self.start_button.widget.setText(STOP_RUN_TEXT)
        for plot in self._plots.values():
            plot.reset_history()
        self._show_hint(False)

    def _show_hint(self, shown: bool) -> None:
        """The hint in place of empty plots, before the first run."""
        self.hint.setVisible(shown)
        self.stats_label.setVisible(not shown)
        self.plot_scroll.setVisible(not shown)

    def _show_plots(self) -> None:
        for key, plot in self._plots.items():
            plot.setVisible(key in self._plotted and key in self.quantities)
        self._update_titles()

    def _show(self, samples: Mapping[str, np.ndarray]) -> None:
        """Plots and statistics of all ``samples`` of the run so far."""
        self._show_hint(False)
        count = len(samples["t"])
        if (
            self._statistics_run != self.run.start_time
            or count < self._statistics_samples
        ):
            self._statistics = stability.RunningStatistics()
            self._statistics_run = self.run.start_time
            self._statistics_samples = 0
            self._scaled.clear()
        start = self._statistics_samples
        new = {key: values[start:] for key, values in samples.items()}
        converted, units = stability.convert(new, self.quantities, self._pixel_size_um)
        self._statistics.add(converted)
        self._statistics_samples = count
        shown = [key for key in self.quantities if key in self._plotted]
        if self._plots_built and self.isVisible():
            for key in shown:
                values = samples[stability.sample_key(key)]
                if units[key] == "µm" and self._pixel_size_um is not None:
                    # Grow geometrically, as for the raw run history. The pitch
                    # stays fixed throughout the run.
                    buffer = self._scaled.get(key)
                    if buffer is None or buffer.size < count:
                        larger = np.empty(max(2048, 2 * count))
                        if buffer is not None:
                            larger[:start] = buffer[:start]
                        else:
                            larger[:start] = values[:start] * self._pixel_size_um
                        self._scaled[key] = buffer = larger
                    buffer[start:count] = converted[key]
                    values = buffer[:count]
                if key in stability.RELATIVE:
                    values = values - self._statistics.mean(key)
                self._plots[key].update_plot(samples["t"], values)
        else:
            self._scaled.clear()
        self.stats_label.setText(
            stability.statistics_text(self._statistics.rows(units, shown))
        )

    def _back_up(self) -> None:
        if self._backup is None or (
            self._backup_job is not None and not self._backup_job.done()
        ):
            return  # a slow disk: the next one writes all samples since the last
        self._next_backup = time.perf_counter() + BACKUP_PERIOD_S
        samples = self.run.series(stability.sample_key(k) for k in self.quantities)
        self._backup_job = self._save_executor.submit(self._backup.write, samples)

    def _finish(self, series: dict[str, np.ndarray], units: dict[str, str]) -> None:
        self.start_button.widget.setText(START_RUN_TEXT)
        self.progress_label.setText("finished" if self.run.completed else "stopped")
        self._show_hint(not len(series["t"]))
        if not len(series["t"]) or self._target is None:
            return
        self._save_job = self._save_executor.submit(
            _save_run,
            self._target,
            series,
            units,
            self.run.start_time,
            self._backup,
            notify=self.run.completed,  # stopped by hand: the user is there already
        )
        self._save_job.add_done_callback(lambda _: self.files_finished.emit())
        missing = [
            stability.LABELS[key]
            for key in self.quantities
            if not np.isfinite(series[key]).any()
        ]
        if missing:
            log.warning(
                f"No values for {', '.join(missing)} "
                "(fit quantities need the Gaussian fit to succeed)"
            )

    def _update_titles(self):
        if not self._plots_built:
            return
        pixel = self._settings.pixel_size_um
        if self._was_running:
            pixel = self._pixel_size_um  # the run keeps the size it started with
        for key, label, unit in stability.QUANTITIES:
            if unit == stability.LENGTH:
                unit = "µm" if pixel else "px"
            change = " − mean" if key in stability.RELATIVE else ""
            title = f"{label}{change}" + (f" [{unit}]" if unit else "")
            self._plots[key].plot_item.setTitle(title, size="9pt")


# --- Private helpers ---


def _default_target() -> tuple[Path, Overwrite]:
    stamp = f"{datetime.now():%Y-%m-%d_%H-%M-%S}"
    return captures_folder() / LONG_TERM_FOLDER / f"long_term_{stamp}", False


class _RunBackup:
    """Samples of a running long-term run on disk, in case the app never finishes it.

    Used only from the thread that saves runs.
    """

    def __init__(
        self,
        base: Path,
        quantities: tuple[str, ...],
        pixel_size_um: float | None,
        start_time: float,
    ) -> None:
        self._base = base.with_name(base.name + "_unfinished")
        self._quantities = quantities
        self._pixel_size_um = pixel_size_um
        self._start_time = start_time
        self._path: Path | None = None
        self._written = 0  # samples
        self._warned = False

    def write(self, samples: Mapping[str, np.ndarray]) -> None:
        """Append those of all ``samples`` so far that are not in the file yet."""
        new = {key: values[self._written :] for key, values in samples.items()}
        self._append(*stability.convert(new, self._quantities, self._pixel_size_um))

    def write_converted(
        self, series: Mapping[str, np.ndarray], units: Mapping[str, str]
    ) -> None:
        """Like `write` with the results of ``stability.convert``."""
        self._append(
            {key: values[self._written :] for key, values in series.items()}, units
        )

    def _append(
        self, series: Mapping[str, np.ndarray], units: Mapping[str, str]
    ) -> None:
        if not len(series["t"]):
            return
        try:
            if self._path is None:  # never replaces the file of an earlier crash
                self._path = unique_path(self._base, ".csv", False, ())
            stability.append_csv(self._path, series, units, self._start_time)
        except OSError as error:  # tried again with the next samples
            if not self._warned:
                log.warning(f"Could not write the unfinished long-term run: {error}")
            self._warned = True
            return
        self._written += len(series["t"])

    def remove(self) -> None:
        """Delete the file, once the run is saved."""
        if self._path is None:
            return
        try:
            self._path.unlink(missing_ok=True)
        except OSError as error:
            log.warning(f"Could not delete {self._path}: {error}")


def _save_run(
    target: tuple[Path, Overwrite],
    series: dict[str, np.ndarray],
    units: dict[str, str],
    start_time: float,
    backup: _RunBackup | None,
    *,
    notify: bool,
) -> None:
    """Write a finished run to ``target`` (path without ending, overwrite).

    ``backup`` is deleted, or gets the remaining samples if writing fails.
    """
    base, overwrite = target
    try:
        path = stability.save_csv(
            unique_path(base, ".csv", overwrite, ("_stats.csv",)),
            series,
            units,
            stability.statistics(series, units),
            start_time,
            overwrite,
        )
    except OSError as error:
        log.error(f"Could not save the long-term run: {error}")
        if backup is not None:
            backup.write_converted(series, units)
        return
    except Exception:
        log.exception("Could not save the long-term run")
        return
    if backup is not None:
        backup.remove()
    log.info(f"Saved long-term run {path} (+ _stats.csv)")
    if notify:
        samples = len(series["t"])
        notify_saved(
            "Long-term run finished",
            "1 sample saved" if samples == 1 else f"{samples:,} samples saved",
            path,
        )
