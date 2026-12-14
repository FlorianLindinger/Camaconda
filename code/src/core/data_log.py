"""Logs chosen metrics to a CSV file at a set interval for a set time."""

import csv
import time
from collections.abc import Collection, Iterable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Protocol, TextIO

#: key -> column label (with unit). Values come from ``MetricsLoop`` samples and the status.
LOG_METRICS = {
    "frame_max_percent": "brightest pixel [%]",
    "max": "ROI max power [%]",
    "mean": "ROI mean power [%]",
    "sum": "ROI sum power [%·px/1000]",
    "fit_d_short_um": "fit diameter short [µm]",
    "fit_d_long_um": "fit diameter long [µm]",
    "fit_d_short_px": "fit diameter short [px]",
    "fit_d_long_px": "fit diameter long [px]",
    "width_um": "fit diameter average [µm]",
    "fit_ellipticity": "fit ellipticity",
    "fit_angle_deg": "fit angle [°]",
    "fit_error_percent": "fit error [%]",
    "fit_x_um": "fit center x [µm]",
    "fit_y_um": "fit center y [µm]",
    "centroid_x_um": "centroid x [µm]",
    "centroid_y_um": "centroid y [µm]",
    "d4s_major_um": "D4σ major [µm]",
    "d4s_minor_um": "D4σ minor [µm]",
    "d4s_major_px": "D4σ major [px]",
    "d4s_minor_px": "D4σ minor [px]",
    "d80_px": "D80 [px]",
    "d80_um": "D80 [µm]",
    "fps": "camera fps",
}


class DataLogger:
    """``start`` opens the file, ``add`` writes a row (if the interval passed), ``stop``
    closes it. Stops by itself after ``duration_s`` (0 = until stopped)."""

    def __init__(self):
        self.path: Path | None = None
        self._file: TextIO | None = None
        self._writer: _RowWriter | None = None
        self._keys = []
        self._interval_s = 1.0
        self._duration_s = 0.0
        self._start = 0.0
        self._next = 0.0
        self.rows = 0
        self._frame_based = False
        self._last_sequence = -1
        self._first_capture = 0.0

    @property
    def running(self) -> bool:
        return self._file is not None

    @property
    def progress(self) -> float | None:
        """Fraction of the duration logged; None when logging until stopped."""
        if not self.running or not self._duration_s:
            return None
        return min(1.0, (time.monotonic() - self._start) / self._duration_s)

    def start(
        self,
        path: Path,
        keys: Collection[str],
        interval_s: float,
        duration_s: float = 0.0,
        *,
        frame_based: bool = False,
    ) -> Path:
        self.stop()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._keys = [k for k in LOG_METRICS if k in set(keys)]
        self._interval_s = max(0.01, float(interval_s))
        self._duration_s = max(0.0, float(duration_s))
        self._file = path.open("w", newline="", encoding="utf-8")
        self._writer = csv.writer(self._file)
        self._frame_based = frame_based
        self._last_sequence = -1
        self._first_capture = time.perf_counter()
        columns = ["time", "elapsed [s]"] + [LOG_METRICS[k] for k in self._keys]
        if frame_based:
            columns.extend(
                [
                    "frame sequence",
                    "measured at",
                    "measurement state",
                    "fit completed at",
                ]
            )
        self._writer.writerow(columns)
        self._start = self._next = time.monotonic()
        self.rows = 0
        return path

    def add(self, values: Mapping[str, float | str | None]) -> bool:
        """Write a row if one is due. Returns False once the logger has stopped."""
        if not self.running:
            return False
        now = time.monotonic()
        if self._duration_s and now - self._start >= self._duration_s:
            self.stop()
            return False
        if now < self._next:
            return True
        extra: list[str] = []
        if self._frame_based:
            # Skip gaps, including the cached sample from before Start. Only
            # consume a sequence when a row is due, so slow frames are retained.
            sequence = values.get("sequence")
            captured = values.get("captured_at")
            acquired = values.get("acquired_at")
            measured = values.get("measured_at")
            if (
                sequence is None
                or int(sequence) <= self._last_sequence
                or captured is None
                or float(captured) < self._first_capture
                or acquired is None
                or measured is None
            ):
                return True
            self._last_sequence = int(sequence)
            stamp = datetime.fromtimestamp(float(acquired))
            extra = [
                str(self._last_sequence),
                datetime.fromtimestamp(float(measured)).isoformat(
                    timespec="milliseconds"
                ),
                _format(values.get("measurement_state")),
            ]
            fit_time = values.get("fit_time")
            extra.append(
                datetime.fromtimestamp(float(fit_time)).isoformat(
                    timespec="milliseconds"
                )
                if fit_time is not None
                else ""
            )
        else:
            stamp = datetime.now()
        self._next += self._interval_s
        if self._next < now:  # fell behind (e.g. window minimized): don't catch up
            self._next = now + self._interval_s
        row = [
            stamp.isoformat(timespec="milliseconds"),
            f"{now - self._start:.3f}",
        ]
        row += [_format(values.get(k)) for k in self._keys] + extra
        if self._writer is None or self._file is None:
            return False
        self._writer.writerow(row)
        self._file.flush()
        self.rows += 1
        return True

    def stop(self) -> None:
        file = self._file
        self._file = None
        self._writer = None
        if file is not None:
            file.close()


# --- Private helpers ---


class _RowWriter(Protocol):
    def writerow(self, row: Iterable[str], /) -> object: ...


def _format(value: float | str | None) -> str:
    if value is None:
        return ""
    try:
        return f"{float(value):.6g}"
    except (TypeError, ValueError):
        return str(value)
