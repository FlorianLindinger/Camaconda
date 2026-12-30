"""Self-contained HTML reports for two saved TIFF measurements."""

import base64
import hashlib
import json
from html import escape
from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import (
    QBuffer,
    QByteArray,
    QIODevice,
    QPoint,
    QPointF,
    QRect,
    QSize,
    Qt,
)
from PySide6.QtGui import QColor, QFont, QImage, QImageWriter, QPainter, QPen
from src.analysis.comparison import Comparison, compare_measurements
from src.analysis.processing import colormap_lut, round_ticks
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
    mode = "Peak-normalized power" if normalized else "Absolute camera counts"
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
D4σ uses the Camaconda second-moment algorithm on every pixel. It subtracts the mean of the image border without outliers, keeps negative values and repeats the integration in a window of three major diameters until it settles, at most 30 times.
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
    """The images, their difference and the mean profiles as a PNG (base64)."""
    a, b, d = result.reference, result.current, result.difference
    low = float(min(np.nanmin(a), np.nanmin(b)))
    high = float(max(np.nanmax(a), np.nanmax(b)))
    span = float(np.nanmax(np.abs(d)))
    figure = QImage(1320, 740, QImage.Format.Format_RGB888)
    figure.fill(QColor("white"))
    painter = QPainter(figure)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    font = QFont("Segoe UI")
    font.setPixelSize(15)
    painter.setFont(font)
    shared = (low, high if high > low else low + 1.0, colormap_lut("Viridis"))
    title = "Current − reference" if span else "Identical · zero difference"
    difference = (-(span or 1.0), span or 1.0, _difference_lut())
    _draw_image(painter, QRect(20, 10, 410, 390), a, "Reference", *shared)
    _draw_image(painter, QRect(455, 10, 410, 390), b, "Current", *shared)
    _draw_image(painter, QRect(890, 10, 410, 390), d, title, *difference)
    unit = "fraction of peak" if result.normalized else "counts"
    for axis, label in enumerate(("X", "Y")):
        area = QRect(85 + axis * 660, 425, 560, 255)
        _draw_profiles(painter, area, (a, b), axis, label, f"Mean [{unit}]")
    painter.end()
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not QImageWriter(buffer, QByteArray(b"png")).write(figure):
        raise RuntimeError("Could not draw the plots.")
    return base64.b64encode(data.data()).decode("ascii")


def _draw_image(
    painter: QPainter,
    area: QRect,
    data: np.ndarray,
    title: str,
    low: float,
    high: float,
    lut: np.ndarray,
) -> None:
    """``data`` in colors with its title above and the color scale below."""
    levels = np.nan_to_num((data - low) * (255 / (high - low)))
    rgb = lut[np.clip(np.rint(levels), 0, 255).astype(np.uint8), 0]
    rgb[~np.isfinite(data)] = 255
    rows, columns = data.shape
    image = QImage(
        rgb.tobytes(), columns, rows, 3 * columns, QImage.Format.Format_RGB888
    )
    center = Qt.AlignmentFlag.AlignCenter
    painter.setPen(_TEXT_COLOR)
    painter.drawText(QRect(area.left(), area.top(), area.width(), 22), center, title)
    space = area.adjusted(0, 28, 0, -55)
    size = QSize(columns, rows).scaled(space.size(), Qt.AspectRatioMode.KeepAspectRatio)
    shown = QRect(QPoint(0, 0), size.expandedTo(QSize(1, 1)))
    shown.moveCenter(space.center())
    painter.drawImage(shown, image)
    scale = QRect(area.left() + 25, area.bottom() - 42, area.width() - 50, 14)
    ramp = lut[:, 0].astype(np.uint8)
    painter.drawImage(
        scale, QImage(ramp.tobytes(), 256, 1, 768, QImage.Format.Format_RGB888)
    )
    painter.drawRect(scale)
    for tick in round_ticks(low, high):
        x = scale.left() + round((tick - low) / (high - low) * scale.width())
        painter.drawLine(x, scale.bottom(), x, scale.bottom() + 5)
        painter.drawText(
            QRect(x - 50, scale.bottom() + 6, 100, 20), center, _text(tick)
        )


def _draw_profiles(
    painter: QPainter,
    area: QRect,
    images: tuple[np.ndarray, np.ndarray],
    axis: int,
    label: str,
    value_label: str,
) -> None:
    """The mean of both ``images`` over ``axis``, without pixels that have no data."""
    profiles = []
    for data in images:
        count = np.isfinite(data).sum(axis=axis)
        positions = np.flatnonzero(count)
        profiles.append(
            (positions, np.nansum(data, axis=axis)[positions] / count[positions])
        )
    left = float(min(positions[0] for positions, _ in profiles))
    right = max(left + 1, float(max(positions[-1] for positions, _ in profiles)))
    low = float(min(values.min() for _, values in profiles))
    high = float(max(values.max() for _, values in profiles))
    margin = 0.05 * (high - low) or 0.5
    low, high = low - margin, high + margin

    def x_of(value: float) -> float:
        return area.left() + (value - left) / (right - left) * area.width()

    def y_of(value: float) -> float:
        return area.bottom() - (value - low) / (high - low) * area.height()

    center = Qt.AlignmentFlag.AlignCenter
    beside = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
    grid = QColor(225, 229, 233)
    for tick in round_ticks(left, right, 8):
        x = round(x_of(tick))
        painter.setPen(grid)
        painter.drawLine(x, area.top(), x, area.bottom())
        painter.setPen(_TEXT_COLOR)
        painter.drawText(QRect(x - 50, area.bottom() + 5, 100, 20), center, _text(tick))
    for tick in round_ticks(low, high):
        y = round(y_of(tick))
        painter.setPen(grid)
        painter.drawLine(area.left(), y, area.right(), y)
        painter.setPen(_TEXT_COLOR)
        painter.drawText(QRect(area.left() - 66, y - 10, 60, 20), beside, _text(tick))
    painter.drawRect(area)
    painter.drawText(
        QRect(area.left(), area.bottom() + 25, area.width(), 22),
        center,
        f"{label} [px]",
    )
    painter.save()
    painter.translate(area.left() - 72, area.center().y())
    painter.rotate(-90)
    painter.drawText(QRect(-120, -11, 240, 22), center, value_label)
    painter.restore()
    dashes = (None, [5, 7])  # line widths; the gaps of Qt's own style are too small
    names = ("Reference", "Current")
    for row, (dash, color, name) in enumerate(zip(dashes, _LINE_COLORS, names)):
        pen = QPen(QColor(color), 2)
        if dash is not None:
            pen.setDashPattern(dash)
        painter.setPen(pen)
        positions, values = profiles[row]
        painter.drawPolyline(
            [
                QPointF(x_of(x), y_of(y))
                for x, y in zip(positions.tolist(), values.tolist())
            ]
        )
        y = area.top() + 16 + 20 * row
        painter.drawLine(area.right() - 120, y, area.right() - 85, y)
        painter.setPen(_TEXT_COLOR)
        painter.drawText(area.right() - 78, y + 5, name)


def _difference_lut() -> np.ndarray:
    """256 x 1 x 3 RGB lookup table from blue over white (no difference) to red."""
    stops = np.array([list(bytes.fromhex(color)) for color in _DIFFERENCE_COLORS])
    places = np.linspace(0, 255, len(stops))
    channels = [np.interp(np.arange(256), places, channel) for channel in stops.T]
    return np.rint(np.stack(channels, axis=-1)[:, None, :]).astype(np.uint8)


def _text(value: float) -> str:
    return f"{value:.4g}"


_TEXT_COLOR = QColor("#172d42")
_LINE_COLORS = ("#12618b", "#c45013")
#: ColorBrewer's RdBu, reversed
_DIFFERENCE_COLORS = (
    *("053061", "2166ac", "4393c3", "92c5de", "d1e5f0", "f7f7f7"),
    *("fddbc7", "f4a582", "d6604d", "b2182b", "67001f"),
)
