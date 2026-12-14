"""Statistics of a stability measurement (pointing, signal and width over time)."""

import csv
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import TypedDict

import numpy as np

LENGTH = "length"  # unit placeholder: µm with a pixel size, else px

#: (key, label, unit) of the quantities a stability run can record
QUANTITIES = (
    ("max", "Peak power", "%"),
    ("mean", "Mean power", "%"),
    ("sum", "Integrated ROI power", "%·px/1000"),
    ("fit_x", "Fit center x", LENGTH),
    ("fit_y", "Fit center y", LENGTH),
    ("fit_d", "Fit diameter", LENGTH),
    ("fit_d_short", "Fit minor diameter", LENGTH),
    ("fit_d_long", "Fit major diameter", LENGTH),
    ("fit_ellipticity", "Fit ellipticity", ""),
    ("centroid_x", "Centroid x", LENGTH),
    ("centroid_y", "Centroid y", LENGTH),
    ("peak_x", "Peak pixel x", LENGTH),
    ("peak_y", "Peak pixel y", LENGTH),
    ("d4s_average", "D4σ width", LENGTH),
    ("d80", "D80 width", LENGTH),
)
LABELS = {key: label for key, label, _unit in QUANTITIES}
#: recorded unless chosen otherwise: signal and pointing of the fitted beam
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
        values = np.asarray(samples.get(sample_key(key), np.full(len(t), np.nan)))
        if unit == LENGTH:
            if pixel_size_um:
                values, unit = values * pixel_size_um, "µm"
            else:
                unit = "px"
        series[key] = values.astype(np.float64)
        units[key] = unit
    return series, units


def statistics(
    series: Mapping[str, np.ndarray], units: Mapping[str, str]
) -> list[StabilityStatistics]:
    """Per quantity: mean, std, relative std, peak-to-peak and linear drift per minute."""
    t = series.get("t", np.asarray([]))
    rows: list[StabilityStatistics] = []
    for key, label, _unit in QUANTITIES:
        values = series.get(key)
        if values is None:
            continue
        valid = np.isfinite(values)
        if valid.sum() < 2:
            continue
        v, tv = values[valid], t[valid]
        mean = float(np.mean(v))
        std = float(np.std(v, ddof=1))
        drift = float(np.polyfit(tv, v, 1)[0] * 60) if np.ptp(tv) > 0 else float("nan")
        rows.append(
            {
                "quantity": label,
                "unit": units.get(key, ""),
                "mean": mean,
                "std": std,
                "rel_std_percent": abs(std / mean) * 100 if mean else float("nan"),
                "peak_to_peak": float(np.ptp(v)),
                "drift_per_min": drift,
                "samples": int(valid.sum()),
            }
        )
    pointing = _radial_pointing_std(series)
    if pointing is not None:
        rows.append(
            {
                "quantity": "Pointing (radial RMS)",
                "unit": units.get("fit_x", ""),
                "mean": float("nan"),
                "std": pointing,
                "rel_std_percent": float("nan"),
                "peak_to_peak": float("nan"),
                "drift_per_min": float("nan"),
                "samples": int(np.isfinite(series["fit_x"]).sum()),
            }
        )
    return rows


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
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    keys = [k for k in series if len(series[k])]
    header = ["t [s]" if k == "t" else _column(k, units.get(k, "")) for k in keys]
    columns: list[Iterable[object]] = [series[k] for k in keys]
    if start_time is not None and len(series.get("t", ())):
        header.insert(0, "date and time")
        columns.insert(0, [_local_time(start_time + t) for t in series["t"]])
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(zip(*columns))
    stats_path = path.with_name(path.stem + "_stats.csv")
    if rows:
        with stats_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            # Preserve quantity names consumed by existing CSV readers.
            legacy = {
                "Peak power": "Max power",
                "Mean power": "Mean power",
                "Integrated ROI power": "Sum power",
            }
            for row in rows:
                writer.writerow(
                    {**row, "quantity": legacy.get(row["quantity"], row["quantity"])}
                )
    return path


# --- Private helpers ---


def _local_time(unix_time: float) -> str:
    return datetime.fromtimestamp(unix_time).isoformat(sep=" ", timespec="milliseconds")


def _column(key: str, unit: str) -> str:
    return f"{key} [{unit}]" if unit else key


def _radial_pointing_std(series: Mapping[str, np.ndarray]) -> float | None:
    x, y = series.get("fit_x"), series.get("fit_y")
    if x is None or y is None:
        return None
    valid = np.isfinite(x) & np.isfinite(y)
    if valid.sum() < 2:
        return None
    dx, dy = x[valid] - x[valid].mean(), y[valid] - y[valid].mean()
    return float(np.sqrt(np.mean(dx * dx + dy * dy)))


def _fmt(value: float | None) -> str:
    if value is None or not np.isfinite(value):
        return "-"
    return f"{value:.3g}"
