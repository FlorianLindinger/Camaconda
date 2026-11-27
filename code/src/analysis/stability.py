"""Statistics of a stability measurement (pointing, power and width over time)."""

import csv
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TypedDict

import numpy as np

#: (key in the series, label, unit) of the quantities that get statistics
QUANTITIES = (
    ("max", "Max power", "%"),
    ("mean", "Mean power", "%"),
    ("width_um", "Fit diameter", "µm"),
    ("fit_x_um", "Fit center x", "µm"),
    ("fit_y_um", "Fit center y", "µm"),
    ("centroid_x_um", "Centroid x", "µm"),
    ("centroid_y_um", "Centroid y", "µm"),
)


class StabilityStatistics(TypedDict):
    quantity: str
    unit: str
    mean: float
    std: float
    rel_std_percent: float
    peak_to_peak: float
    drift_per_min: float
    samples: int


def statistics(series: Mapping[str, np.ndarray]) -> list[StabilityStatistics]:
    """Per quantity: mean, std, relative std, peak-to-peak and linear drift per minute."""
    t = series.get("t", np.asarray([]))
    rows: list[StabilityStatistics] = []
    for key, label, unit in QUANTITIES:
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
                "unit": unit,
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
                "unit": "µm",
                "mean": float("nan"),
                "std": pointing,
                "rel_std_percent": float("nan"),
                "peak_to_peak": float("nan"),
                "drift_per_min": float("nan"),
                "samples": int(np.isfinite(series["fit_x_um"]).sum()),
            }
        )
    return rows


def statistics_text(rows: Sequence[StabilityStatistics]) -> str:
    """Fixed-width table for the GUI."""
    lines = [f"{'':22} {'mean':>9} {'std':>8} {'std%':>6} {'p-p':>8} {'drift/min':>9}"]
    for r in rows:
        lines.append(
            f"{r['quantity'] + ' [' + r['unit'] + ']':22} {_fmt(r['mean']):>9} "
            f"{_fmt(r['std']):>8} {_fmt(r['rel_std_percent']):>6} "
            f"{_fmt(r['peak_to_peak']):>8} {_fmt(r['drift_per_min']):>9}"
        )
    return "\n".join(lines)


def save_csv(
    path: Path, series: Mapping[str, np.ndarray], rows: Sequence[StabilityStatistics]
) -> Path:
    """Samples and statistics as two CSV files (``path`` and ``path``_stats.csv)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    keys = [k for k in series if len(series[k])]
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(keys)
        writer.writerows(zip(*(series[k] for k in keys)))
    stats_path = path.with_name(path.stem + "_stats.csv")
    if rows:
        with stats_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    return path


# --- Private helpers ---


def _radial_pointing_std(series: Mapping[str, np.ndarray]) -> float | None:
    x, y = series.get("fit_x_um"), series.get("fit_y_um")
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
