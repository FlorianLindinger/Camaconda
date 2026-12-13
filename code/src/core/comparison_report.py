"""Self-contained HTML reports for two saved TIFF measurements."""

import base64
import hashlib
import io
import json
from html import escape
from pathlib import Path

import cv2
import numpy as np
from src.analysis.comparison import Comparison, compare_measurements
from src.core.diff_reference import DiffFrame, read_diff_tiff, tiff_signature


def comparison_report(
    reference: Path, current: Path, *, normalized: bool, register: bool
) -> str:
    """Render a standalone report from two files without using the live camera.

    Parameters
    ----------
    reference
        Reference snapshot or grayscale TIFF.
    current
        Second measurement.
    normalized
        Scale each image to its own peak for plotting.
    register
        Translate the current image for visual comparison.
    """
    a, first = _load(reference)
    b, second = _load(current)
    result = compare_measurements(a, b, normalized=normalized, register=register)
    mode = "Peak-normalized signal" if normalized else "Absolute camera counts"
    method = (
        "Each plane is divided by its own positive peak after subtracting the configured raw zero "
        "(zero assumed for missing calibration or corrected planes)."
        if normalized
        else "Unscaled counts. Only compare levels for matched cameras and acquisition settings."
    )
    alignment = "No translation."
    if result.translation is not None:
        x, y = result.translation
        alignment = f"Centroid registration for plots only. Current shift ({x:+.5g}, {y:+.5g}) px, bilinear interpolation, common overlap only."
    rows = "".join(
        f"<tr><td>{label}</td><td>{x:.6g}</td><td>{y:.6g}</td><td>{delta:+.5g} {unit}</td></tr>"
        for label, x, y, delta, unit in result.rows
    )
    warnings = "".join(f"<li>{escape(note)}</li>" for note in result.warnings)
    if warnings:
        warnings = f"<h3>Check compatibility</h3><ul>{warnings}</ul>"
    figure = _plots(result)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Camaconda beam comparison</title>
<style>body{{font:15px sans-serif;max-width:1080px;margin:2em auto;padding:0 1em;color:#172d42;background:white}}
table{{border-collapse:collapse;width:100%}}td,th{{text-align:right;padding:6px;border-bottom:1px solid #c8d6e0}}
td:first-child,th:first-child{{text-align:left}}th{{background:#e2eef7}}li{{color:#92400e}}
img{{width:100%;height:auto}}pre{{white-space:pre-wrap;overflow-wrap:anywhere}}tr,img{{break-inside:avoid}}</style>
</head><body><h2>Beam comparison</h2>
<p>Reference <b>{escape(reference.name)}</b> &nbsp; → &nbsp; Current <b>{escape(current.name)}</b></p>
<p>{result.basis} · {mode} · {result.reference.shape[1]} × {result.reference.shape[0]} px</p>
<table cellpadding="5"><tr><th>Measurement</th><th>Reference</th><th>Current</th><th>Change</th></tr>{rows}</table>
{warnings}<p>{method} {alignment}</p>
<img width="850" alt="Shared-scale images, current minus reference and overlaid mean profiles" src="data:image/png;base64,{figure}">
<h3>Analysis method</h3>
<p>Full stored planes in current orientation. Saved ROIs, display gain and two-photon transforms are not applied.
D4σ uses the Camaconda second-moment algorithm with edge median subtraction, positive residuals and up to six iterations of a three-major-diameter window.
Ellipticity is minor / major. Diameters show relative change. Other changes are current minus reference.
Centers are measured before translation from the top-left pixel center, X right and Y down.
Lengths use the shared saved pixel size when available. Magnification is not corrected.</p>
<p>Images use a common scale in {("fractions of peak" if normalized else "camera counts")}. Difference is signed current minus reference. Profiles average the orthogonal axis.
Camera counts do not measure optical power. Plain TIFFs are treated as raw grayscale data.</p>
<p>Camaconda comparison v1 · NumPy {np.__version__} · OpenCV {cv2.__version__}</p>
<h3>Reference metadata</h3><pre>{first}</pre><h3>Current metadata</h3><pre>{second}</pre></body></html>"""


# --- Private helpers ---


def _load(path: Path) -> tuple[DiffFrame, str]:
    signature = tiff_signature(path)
    frame = read_diff_tiff(path).frame
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    if signature != tiff_signature(path):
        raise ValueError(f"{path.name} changed during analysis. Try again.")
    metadata = json.dumps(frame.info, sort_keys=True, ensure_ascii=False, indent=2)
    return frame, f"SHA-256 {digest.hexdigest()}\n{escape(metadata)}"


def _plots(result: Comparison) -> str:
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    fig = Figure(figsize=(11, 6.1), dpi=120, layout="constrained")
    canvas = FigureCanvasAgg(fig)
    grid = fig.add_gridspec(2, 6, height_ratios=[1.25, 1])
    a, b, d = result.reference, result.current, result.difference
    low = min(np.nanmin(a), np.nanmin(b))
    high = max(np.nanmax(a), np.nanmax(b))
    span = max(abs(np.nanmin(d)), abs(np.nanmax(d)))
    unit = "fraction of peak" if result.normalized else "counts"
    for i, (data, title) in enumerate(
        ((a, "Reference"), (b, "Current"), (d, "Current − reference"))
    ):
        axes = fig.add_subplot(grid[0, 2 * i : 2 * i + 2])
        limits = (-span, span) if i == 2 else (low, high)
        image = axes.imshow(
            data,
            cmap="RdBu_r" if i == 2 else "viridis",
            vmin=limits[0],
            vmax=limits[1],
            interpolation="nearest",
        )
        axes.set_title(title)
        if i == 2 and span == 0:
            image.set_clim(-1, 1)
            axes.set_title("Identical · zero difference")
        fig.colorbar(image, ax=axes, orientation="horizontal", fraction=0.07, pad=0.1)
    for axis, label in enumerate(("X", "Y")):
        ax = fig.add_subplot(grid[1, axis * 3 : axis * 3 + 3])
        for data, name, color in (
            (a, "Reference", "#12618b"),
            (b, "Current", "#c45013"),
        ):
            count = np.isfinite(data).sum(axis=axis)
            valid = count > 0
            values = np.nansum(data, axis=axis)[valid] / count[valid]
            ax.plot(
                np.flatnonzero(valid),
                values,
                label=name,
                color=color,
                linestyle="--" if name == "Current" else "-",
            )
        ax.set_xlabel(f"{label} [px]")
        ax.set_ylabel(f"Mean [{unit}]")
        ax.legend(fontsize=8)
        ax.grid(alpha=0.2)
    stream = io.BytesIO()
    canvas.print_png(stream)
    fig.clear()
    return base64.b64encode(stream.getvalue()).decode("ascii")
