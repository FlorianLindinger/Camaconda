"""Statistics of a stability measurement (pointing, signal and width over time)."""

import csv
import math
import os
from collections.abc import Collection, Iterable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import TypedDict

import numpy as np
from src.outputs import Overwrite, publish_numbered, staged_outputs

LENGTH = "length"  # unit placeholder: µm with a pixel size, else px

#: (key, label, unit) of the quantities a stability run can record
QUANTITIES = (
    ("max", "Peak power", "%"),
    ("frame_max_percent", "Full image peak power", "%"),
    ("mean", "Mean power", "%"),
    ("sum", "Integrated ROI power", "%·px/1000"),
    ("fit_x", "Fit center x", LENGTH),
    ("fit_y", "Fit center y", LENGTH),
    ("fit_d", "Fit diameter", LENGTH),
    ("fit_d_short", "Fit minor diameter", LENGTH),
    ("fit_d_long", "Fit major diameter", LENGTH),
    ("fit_ellipticity", "Fit ellipticity", ""),
    ("fit_angle_deg", "Fit angle", "°"),
    ("fit_error_percent", "Fit error", "%"),
    ("centroid_x", "Centroid x", LENGTH),
    ("centroid_y", "Centroid y", LENGTH),
    ("peak_x", "Peak pixel x", LENGTH),
    ("peak_y", "Peak pixel y", LENGTH),
    ("d4s_average", "D4σ width", LENGTH),
    ("d4s_minor", "D4σ minor width", LENGTH),
    ("d4s_major", "D4σ major width", LENGTH),
    ("d4s_angle_deg", "D4σ angle", "°"),
    ("d80", "D80 width", LENGTH),
    ("fps", "Camera FPS", ""),
    ("sequence", "Frame number", ""),
    ("fit_sequence", "Fit frame", ""),
    ("fit_age", "Fit age", "s"),
    ("d4s_sequence", "D4σ frame", ""),
    ("d80_sequence", "D80 frame", ""),
    ("d4s_age", "D4σ age", "s"),
    ("d80_age", "D80 age", "s"),
    ("clipped", "Clipping flag", ""),
    ("clipped_frames", "Clipped frames", ""),
    ("background_subtracted", "Background subtracted", ""),
    ("background_rejections", "Background rejections", ""),
    ("interruptions", "Acquisition interruptions", ""),
    ("exposure_changes", "Exposure changes", ""),
)
LABELS = {key: label for key, label, _unit in QUANTITIES}
#: plotted unless chosen otherwise: signal and pointing of the fitted beam
DEFAULT_QUANTITIES = ("max", "fit_x", "fit_y", "fit_d")
#: positions: plotted as the change from their mean
RELATIVE = frozenset(("fit_x", "fit_y", "centroid_x", "centroid_y", "peak_x", "peak_y"))


class StabilityStatistics(TypedDict):
    quantity: str
    unit: str
    mean: float
    std: float
    rel_std_percent: float
    peak_to_peak: float
    drift_per_min: float
    samples: int


def sample_key(key: str) -> str:
    """Key of a quantity in a metrics sample (lengths are sampled in pixels)."""
    unit = next(unit for k, _label, unit in QUANTITIES if k == key)
    return f"{key}_px" if unit == LENGTH else key


def memory_text(quantities: int, duration_s: float, every_s: float) -> str:
    """Memory that a run may need, e.g. "300 MB", or "" if it is negligible.

    Parameters
    ----------
    quantities
        Number of recorded quantities.
    duration_s
        Length of the run; 0 (until stopped) gives the memory per day.
    every_s
        Seconds between samples.
    """
    samples = (duration_s or _DAY_S) / every_s
    # three times the samples: growing the array briefly needs the old and a larger one
    megabytes = samples * (quantities + 1) * 8 * 3 / 1e6
    if megabytes < _SHOWN_MEMORY_MB:
        return ""
    return f"{megabytes:,.0f} MB" + ("" if duration_s else " per day")


def convert(
    samples: Mapping[str, np.ndarray], keys: Iterable[str], pixel_size_um: float | None
) -> tuple[dict[str, np.ndarray], dict[str, str]]:
    """Series of the chosen quantities in display units, and their units.

    ``samples`` holds "t" and the sample keys (see ``sample_key``); lengths become µm
    with a pixel size, else stay in px.
    """
    t = np.asarray(samples.get("t", ()), dtype=np.float64)
    series: dict[str, np.ndarray] = {"t": t}
    units: dict[str, str] = {}
    for key, _label, unit in QUANTITIES:
        if key not in keys:
            continue
        values = samples.get(sample_key(key))
        if values is None:
            values = np.full(len(t), np.nan)
        if unit == LENGTH:
            if pixel_size_um:
                values, unit = values * pixel_size_um, "µm"
            else:
                unit = "px"
        series[key] = values.astype(np.float64, copy=False)
        units[key] = unit
    return series, units


class RunningStatistics:
    """Statistics of a growing series without going through all of it again."""

    def __init__(self) -> None:
        self._moments: dict[str, _Moments] = {}
        # of x and y where both are finite, for the radial pointing
        self._pointing = _Moments(), _Moments()

    def add(self, series: Mapping[str, np.ndarray]) -> None:
        """Include the new samples in ``series`` ("t" and the quantities)."""
        t = series["t"]
        for key, values in series.items():
            if key != "t":
                self._moments.setdefault(key, _Moments()).add(
                    t, values, axial=key.endswith("_angle_deg")
                )
        x, y = series.get("fit_x"), series.get("fit_y")
        if x is not None and y is not None:
            both = np.isfinite(x) & np.isfinite(y)
            for moments, values in zip(self._pointing, (x, y)):
                moments.add(t[both], values[both])

    def mean(self, key: str) -> float:
        """Mean of the finite values so far; 0 without any."""
        return self._moments[key].reported_mean if key in self._moments else 0.0

    def rows(
        self, units: Mapping[str, str], keys: Collection[str] | None = None
    ) -> list[StabilityStatistics]:
        """Mean, std, relative std, peak-to-peak and drift per minute of ``keys``.

        ``keys`` None: of every quantity. The pointing needs both fit centers.
        """
        rows: list[StabilityStatistics] = []
        for key, label, _unit in QUANTITIES:
            m = self._moments.get(key)
            if m is None or m.count < 2 or (keys is not None and key not in keys):
                continue
            std = math.sqrt(m.squares / (m.count - 1))
            rows.append(
                {
                    "quantity": label,
                    "unit": units.get(key, ""),
                    "mean": m.reported_mean,
                    "std": std,
                    "rel_std_percent": abs(std / m.mean) * 100
                    if m.mean and m.vector is None
                    else float("nan"),
                    "peak_to_peak": m.high - m.low,
                    "drift_per_min": m.products / m.t_squares * 60
                    if m.t_squares > 0
                    else float("nan"),
                    "samples": m.count,
                }
            )
        x, y = self._pointing
        if x.count >= 2 and (keys is None or {"fit_x", "fit_y"} <= set(keys)):
            rows.append(
                {
                    "quantity": "Pointing (radial RMS)",
                    "unit": units.get("fit_x", ""),
                    "mean": float("nan"),
                    "std": math.sqrt((x.squares + y.squares) / x.count),
                    "rel_std_percent": float("nan"),
                    "peak_to_peak": float("nan"),
                    "drift_per_min": float("nan"),
                    "samples": x.count,
                }
            )
        return rows


def statistics(
    series: Mapping[str, np.ndarray], units: Mapping[str, str]
) -> list[StabilityStatistics]:
    """`RunningStatistics` of a whole series at once."""
    running = RunningStatistics()
    if "t" in series:
        running.add(series)
    return running.rows(units)


def statistics_text(rows: Sequence[StabilityStatistics]) -> str:
    """Fixed-width table for the GUI."""
    lines = [f"{'':24} {'mean':>9} {'std':>8} {'std%':>6} {'p-p':>8} {'drift/min':>9}"]
    for r in rows:
        name = r["quantity"] + (f" [{r['unit']}]" if r["unit"] else "")
        lines.append(
            f"{name:24} {_fmt(r['mean']):>9} "
            f"{_fmt(r['std']):>8} {_fmt(r['rel_std_percent']):>6} "
            f"{_fmt(r['peak_to_peak']):>8} {_fmt(r['drift_per_min']):>9}"
        )
    return "\n".join(lines)


def save_csv(
    path: Path,
    series: Mapping[str, np.ndarray],
    units: Mapping[str, str],
    rows: Sequence[StabilityStatistics],
    start_time: float | None = None,
    overwrite: Overwrite = True,
) -> Path:
    """Samples and statistics as two CSV files (``path`` and ``path``_stats.csv).

    Parameters
    ----------
    path
        The samples file; the statistics go beside it, ending in _stats.csv.
    series
        "t" [s since the start] and the quantities, as from `convert`.
    units
        Unit of each quantity, for the column titles.
    rows
        The statistics, as from `statistics`.
    start_time
        Unix time of t = 0; adds a first column with the local date and time.
    overwrite
        Replace existing files by default. Otherwise keep unconfirmed files.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    header, columns = _table(series, units, start_time)
    stats_path = path.with_name(path.stem + "_stats.csv")
    outputs = [path, stats_path] if rows or stats_path.exists() else [path]

    def publish(drafts: list[Path]) -> None:
        nonlocal path
        path = publish_numbered(
            drafts, path.with_suffix(""), (".csv", "_stats.csv"), overwrite
        )

    with staged_outputs(
        *outputs, publish=None if overwrite is True else publish
    ) as drafts:
        samples = drafts[0]
        with samples.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(header)
            writer.writerows(zip(*columns))
        if len(drafts) == 2:
            with drafts[1].open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(
                    f, fieldnames=list(StabilityStatistics.__annotations__)
                )
                writer.writeheader()
                # Preserve quantity names consumed by existing CSV readers.
                legacy = {
                    "Peak power": "Max power",
                    "Mean power": "Mean power",
                    "Integrated ROI power": "Sum power",
                }
                for row in rows:
                    writer.writerow(
                        {
                            **row,
                            "quantity": legacy.get(row["quantity"], row["quantity"]),
                        }
                    )
    return path


def append_csv(
    path: Path,
    series: Mapping[str, np.ndarray],
    units: Mapping[str, str],
    start_time: float,
) -> None:
    """Add samples to a file like that of `save_csv` and wait until they are on disk.

    Parameters
    ----------
    path
        Created with its header if missing.
    series, units, start_time
        As for `save_csv`; always the same quantities for one file.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    header, columns = _table(series, units, start_time)
    start = path.stat().st_size if path.exists() else 0
    try:
        with path.open("a", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            if not start:
                writer.writerow(header)
            writer.writerows(zip(*columns))
            f.flush()
            os.fsync(f.fileno())
    except OSError:
        # Close the buffered stream before truncating, including on flush errors.
        if path.exists() and path.stat().st_size > start:
            with path.open("r+b") as rollback:
                rollback.truncate(start)
        raise


# --- Private helpers ---

_DAY_S = 24 * 60 * 60
_SHOWN_MEMORY_MB = 100


def _table(
    series: Mapping[str, np.ndarray],
    units: Mapping[str, str],
    start_time: float | None,
) -> tuple[list[str], list[Iterable[object]]]:
    """Titles and columns of the samples file."""
    keys = [k for k in series if len(series[k])]
    header = ["t [s]" if k == "t" else _column(k, units.get(k, "")) for k in keys]
    columns: list[Iterable[object]] = [series[k] for k in keys]
    if start_time is not None and len(series.get("t", ())):
        header.insert(0, "date and time")
        # one at a time: the texts of a long run need more memory than its samples
        columns.insert(0, (_local_time(start_time + t) for t in series["t"]))
    return header, columns


def _local_time(unix_time: float) -> str:
    return datetime.fromtimestamp(unix_time).isoformat(sep=" ", timespec="milliseconds")


def _column(key: str, unit: str) -> str:
    return f"{key} [{unit}]" if unit else key


class _Moments:
    """Sums over finite values and their times, relative to the means (Chan et al.)."""

    def __init__(self) -> None:
        self.count = 0
        self.mean = self.t_mean = 0.0
        self.squares = self.t_squares = self.products = 0.0  # Σdv², Σdt², Σdt·dv
        self.low, self.high = math.inf, -math.inf

        self.vector: complex | None = None
        self.last_angle: float | None = None

    @property
    def reported_mean(self) -> float:
        if self.vector is None:
            return self.mean
        if abs(self.vector) <= 1e-12 * self.count:
            return math.nan
        angle = math.degrees(math.atan2(self.vector.imag, self.vector.real)) / 2 % 180
        return 0.0 if math.isclose(angle, 180) else angle

    def add(self, t: np.ndarray, values: np.ndarray, *, axial: bool = False) -> None:
        finite = np.isfinite(values)
        t, values = t[finite], values[finite]
        new = values.size
        if not new:
            return
        if axial:
            self.vector = (self.vector or 0j) + complex(
                np.exp(2j * np.deg2rad(values)).sum()
            )
            # Follow the shortest axial step across batch boundaries for spread and drift.
            previous = values[0] if self.last_angle is None else self.last_angle
            values = np.unwrap(np.r_[previous, values], period=180)[1:]
            self.last_angle = float(values[-1])
        mean, t_mean = float(values.mean()), float(t.mean())
        dv, dt = values - mean, t - t_mean
        step, t_step = mean - self.mean, t_mean - self.t_mean
        total = self.count + new
        shared = self.count * new / total
        self.squares += float(dv @ dv) + step * step * shared
        self.t_squares += float(dt @ dt) + t_step * t_step * shared
        self.products += float(dt @ dv) + step * t_step * shared
        self.mean += step * new / total
        self.t_mean += t_step * new / total
        self.low = min(self.low, float(values.min()))
        self.high = max(self.high, float(values.max()))
        self.count = total


def _fmt(value: float | None) -> str:
    if value is None or not np.isfinite(value):
        return "-"
    return f"{value:.3g}"
