"""The samples of a long-term run and of the Metrics history."""

import threading
import time
from collections.abc import Iterable

import numpy as np
from src.analysis.stability import LABELS, sample_key
from src.core.state import MetricSample, MetricSeries

METRIC_KEYS = (
    "t",
    "width_um",
    "max",
    "mean",
    "pixels",
    "centroid_x_um",
    "centroid_y_um",
    "fit_x_um",
    "fit_y_um",
)

POSITION_KEYS = ("fit_x_px", "fit_y_px", "peak_x_px", "peak_y_px")

SIZE_KEYS = (
    "fit_d_short_px",
    "fit_d_long_px",
    "d4s_minor_px",
    "d4s_major_px",
    "d4s_average_px",
    "d80_px",
)

#: long axis angles [°], counter-clockwise from horizontal, 0-180
ANGLE_KEYS = ("fit_angle_deg", "d4s_angle_deg")


class StabilityRun:
    """Records metrics for a set time, then reports statistics (pointing, signal, width)."""

    def __init__(self):
        self.running = False
        self.duration_s = 0.0  # 0: until stopped
        self.every_s = 0.0  # 0: keep every sample
        self.start_time = 0.0  # time.time() at the start
        self._start_clock = 0.0
        self.completed = False  # ended by its duration, not stopped
        self._samples = MetricsHistory(("t", *map(sample_key, LABELS)))
        self._last_t: float | None = None  # of the last kept sample
        # beam sizes are measured less often: kept until the next kept sample
        self._late_sizes: MetricSample = {}
        self._lock = threading.Lock()

    def start(
        self,
        duration_s: float,
        every_s: float = 0.0,
        quantities: Iterable[str] | None = None,
    ) -> None:
        """Record from now on for ``duration_s`` (0: until stopped).

        Parameters
        ----------
        duration_s
            Length of the run in seconds; 0 records until `stop`.
        every_s
            Keep at most one sample per this many seconds; 0 keeps every sample.
        quantities
            Keep only these keys of ``stability.QUANTITIES``; None keeps all.
        """
        if quantities is None:
            quantities = LABELS
        with self._lock:
            self._samples = MetricsHistory(("t", *map(sample_key, quantities)))
            self._last_t = None
            self._late_sizes = {}
            self.duration_s = float(duration_s)
            self.every_s = float(every_s)
            self.start_time = time.time()
            self._start_clock = time.perf_counter()
            self.completed = False
            self.running = True

    def stop(self, *, completed: bool = False) -> None:
        """End the run; ``completed``: its duration is over (not stopped early)."""
        with self._lock:
            if self.running:
                self.completed = completed
            self.running = False

    def add_capture(self, captured_at: float, sample: MetricSample) -> None:
        """Use the monotonic frame clock, anchored to the run's wall time."""
        self.add(self.start_time + max(0.0, captured_at - self._start_clock), sample)

    def add(self, now: float, sample: MetricSample) -> None:
        with self._lock:
            if not self.running:
                return
            t = now - self.start_time
            # Keep each model-free measurement together with its source. Fits
            # already carry their own timestamp and must never be merged piecemeal.
            for group in ("d4s_", "d80_"):
                measured = {k: v for k, v in sample.items() if k.startswith(group)}
                if measured:
                    self._late_sizes = {
                        k: v
                        for k, v in self._late_sizes.items()
                        if not k.startswith(group)
                    }
                    self._late_sizes.update(measured)
            # the first sample at or after each multiple of every_s
            if (
                self._last_t is None
                or self.every_s <= 0
                or t // self.every_s > self._last_t // self.every_s
            ):
                row = {**self._late_sizes, **sample, "t": t}
                for group in ("d4s", "d80"):
                    source = row.get(group + "_captured_at")
                    if source is not None and "captured_at" in row:
                        row[group + "_age"] = row["captured_at"] - source
                self._samples.append(row)
                self._late_sizes = {}
                self._last_t = t
            if 0 < self.duration_s <= t:
                self.running = False
                self.completed = True

    @property
    def elapsed(self) -> float:
        return time.perf_counter() - self._start_clock

    @property
    def progress(self) -> float:
        """Fraction of the duration done; 0 for a run until stopped."""
        if self.duration_s <= 0:
            return 0.0
        elapsed = self.elapsed if self.running else self.duration_s
        return min(1.0, elapsed / self.duration_s)

    def series(self, keys: Iterable[str] = METRIC_KEYS) -> MetricSeries:
        """Arrays of "t" and ``keys`` over the samples (NaN where one was missing)."""
        with self._lock:
            stored = self._samples.series()
        return {
            key: stored[key] if key in stored else np.full(len(stored["t"]), np.nan)
            for key in ("t", *keys)
        }


class MetricsHistory:
    """The newest ``max_points`` samples (None: all), added without copying the others.

    Converting the whole history for each sample holds the GIL for tens of
    milliseconds once it is long, which freezes the GUI.
    """

    def __init__(self, keys: Iterable[str], max_points: int | None = None) -> None:
        self._keys = tuple(dict.fromkeys(keys))
        self._max_points = max_points
        self.clear()

    def clear(self) -> None:
        # always a new array: other threads may still read the one handed out
        self._values = np.empty((len(self._keys), 2 * (self._max_points or 2048)))
        self._end = 0

    def append(self, sample: MetricSample) -> None:
        """Add ``sample``; its missing keys are stored as NaN."""
        if self._end == self._values.shape[1]:
            kept = self._max_points or self._end
            values = np.empty((len(self._keys), 2 * kept))
            values[:, :kept] = self._values[:, -kept:]
            self._values, self._end = values, kept
        self._values[:, self._end] = [sample.get(key, np.nan) for key in self._keys]
        self._end += 1

    def series(self) -> MetricSeries:
        """Views of the stored samples; later samples do not change them."""
        shown = slice(max(0, self._end - (self._max_points or self._end)), self._end)
        return {key: row[shown] for key, row in zip(self._keys, self._values)}
