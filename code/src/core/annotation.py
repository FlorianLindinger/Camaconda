"""The color image of a snapshot with a color bar, statistics and measurement details."""

from collections.abc import Container, Mapping, Sequence

import numpy as np
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPen
from src import config
from src.analysis.processing import FitSummary, PowerScale, apply_colormap

#: what can be left out of a saved color image: key -> name in the sidebar
ANNOTATIONS = {
    "overlays": "Overlays of the live image",
    "color_bar": "Color bar",
    "min_max": "Min and max",
    "mean_median": "Mean and median",
    "percentiles": "5 % and 95 %",
    "time_camera": "Time, camera and label",
    "image_size": "Image and pixel size",
    "roi": "ROI size and position",
    "camera_settings": "Exposure, gain, averaging, background",
    "fit_width": "Fit widths",
    "fit_shape": "Fit ellipticity and angle",
    "fit_center": "Fit center",
    "fit_levels": "Fit amplitude, offset and error",
    "beam_sizes": "D4σ and D80",
}


def enlarged(rgb: np.ndarray) -> tuple[np.ndarray, int]:
    """``rgb`` large enough for readable text and thin lines, and the factor used."""
    zoom = max(1, -(-_MIN_LONG_SIDE // max(rgb.shape[:2])))
    return rgb.repeat(zoom, axis=0).repeat(zoom, axis=1), zoom


def annotate_image(
    rgb: np.ndarray,
    percent: np.ndarray,
    limits_percent: tuple[float, float],
    colormap: str,
    log_scale: bool,
    lines: Sequence[str],
    hidden: Container[str] = (),
    contour_percents: Sequence[tuple[float, float]] = (),
) -> np.ndarray:
    """``rgb`` with a color bar at its right and ``lines`` of text below it.

    Parameters
    ----------
    rgb
        The colored image (uint8). A small one is enlarged to keep the text readable.
    percent
        Signal [%] of the analyzed pixels, for the marks beside the color bar.
    limits_percent
        Signal [%] at the ends of the color bar.
    colormap, log_scale
        How the image was colored.
    lines
        Text for below the image; long lines are wrapped.
    hidden
        Keys of ``ANNOTATIONS`` to leave out. Without the color bar there are no marks.
    contour_percents
        (fraction in ``config.BEAM_CONTOURS``, signal [%]) of the drawn beam contours,
        marked beside the color bar too.
    """
    rgb = np.ascontiguousarray(enlarged(rgb)[0])
    height, width = rgb.shape[:2]
    font = QFont("Segoe UI")
    font.setPixelSize(int(np.clip(min(height, width) // 40, 12, 48)))
    metrics = QFontMetrics(font)
    line = metrics.lineSpacing()
    pad = line // 2

    low, high = limits_percent
    marks = _statistics(percent, hidden)
    contour_colors = dict(config.BEAM_CONTOURS)
    marks += [
        (
            value,
            f"{config.CONTOUR_LABELS[fraction]} contour: {value:.1f}",
            QColor(*contour_colors[fraction]).name(),
        )
        for fraction, value in contour_percents
    ]
    ticks = [(value, f"{value:.4g}") for value in np.linspace(low, high, 6)]
    tick_width = max(metrics.horizontalAdvance(text) for _, text in ticks)
    mark_width = max((metrics.horizontalAdvance(m[1]) for m in marks), default=0)
    bar_width = line
    bar_left = width + pad + tick_width + pad
    marks_left = bar_left + bar_width + line
    total_width = marks_left + mark_width + pad
    body_height = max(height, (len(_STATISTICS) + len(contour_percents) + 3) * line)
    if "color_bar" in hidden:
        total_width, body_height = width, height
    wrap = Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft
    text_width = total_width - 2 * pad
    heights = [
        metrics.boundingRect(QRect(0, 0, text_width, 10**6), wrap, text).height()
        for text in lines
    ]
    text_height = sum(heights) + 2 * pad if lines else 0
    image = QImage(total_width, body_height + text_height, QImage.Format.Format_RGB888)
    image.fill(QColor("#101418"))
    painter = QPainter(image)
    painter.setFont(font)
    painter.setPen(QColor("white"))
    painter.drawImage(
        0, 0, QImage(rgb.data, width, height, 3 * width, QImage.Format.Format_RGB888)
    )

    if "color_bar" not in hidden:
        bar = QRect(bar_left, 2 * line, bar_width, body_height - 3 * line)
        painter.drawText(bar_left, line + metrics.ascent() // 2, "[%]")
        colors = np.ascontiguousarray(
            apply_colormap(
                np.linspace(high, low, bar.height(), dtype=np.float32)[:, None],
                (low, high),
                colormap,
                log_scale,
            )
        )
        painter.drawImage(
            bar,
            QImage(colors.data, 1, bar.height(), 3, QImage.Format.Format_RGB888).copy(),
        )

        def y_of(value: float) -> int:
            fraction = float(np.clip((value - low) / (high - low), 0, 1))
            return round(bar.bottom() - fraction * (bar.height() - 1))

        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        for value, text in ticks:
            y = y_of(value)
            painter.drawLine(bar_left - pad // 2, y, bar_left, y)
            area = QRect(width + pad, y - line // 2, tick_width, line)
            painter.drawText(area, right, text)
        stroke = max(1, line // 12)
        places = _spread([y_of(m[0]) for m in marks], line, line // 2, body_height)
        for (value, text, color), place in zip(marks, places):
            y = y_of(value)
            for pen, size in ((QColor("black"), 3 * stroke), (QColor(color), stroke)):
                painter.setPen(QPen(pen, size))
                painter.drawLine(bar_left, y, bar.right(), y)
            painter.drawLine(bar.right(), y, marks_left - pad // 2, place)
            painter.setPen(QColor("white"))  # some mark colors are hard to read as text
            area = QRect(marks_left, place - line // 2, mark_width + pad, line)
            painter.drawText(area, Qt.AlignmentFlag.AlignVCenter, text)

    painter.setPen(QColor("white"))
    y = body_height + pad
    for text, height in zip(lines, heights):
        painter.drawText(QRect(pad, y, text_width, height), wrap, text)
        y += height
    painter.end()
    data = np.frombuffer(image.constBits(), np.uint8)
    rows = data.reshape(image.height(), image.bytesPerLine())
    return rows[:, : 3 * total_width].reshape(image.height(), total_width, 3).copy()


def detail_lines(
    info: Mapping[str, object],
    fit_text: str,
    sizes: Mapping[str, float] | None,
    shape: tuple[int, int],
    hidden: Container[str] = (),
) -> list[str]:
    """Text below a saved image: time, camera, pixels, settings, fit and beam sizes.

    The ROI position is that of its bottom-left corner, with y counted upward as in the app.

    Parameters
    ----------
    info
        From ``AcquisitionLoop.snapshot_info``.
    fit_text
        From ``fit_line``; empty without a fit.
    sizes
        Measured D4σ and D80 values in pixels, if any.
    shape
        Rows and columns of the image.
    hidden
        Keys of ``ANNOTATIONS`` to leave out.
    """
    rows, columns = shape
    pitch = info.get("pixel_size_um")
    pixels = [f"{columns} × {rows} px"]
    if isinstance(pitch, (int, float)):
        pixels += [
            f"Pixel size {pitch:g} µm",
            f"Image {columns * pitch / 1000:.4g} × {rows * pitch / 1000:.4g} mm",
        ]
        scale, unit = float(pitch), "µm"
    else:
        pixels.append("Pixel size unset")
        scale, unit = 1.0, "px"
    if "image_size" in hidden:
        pixels.clear()
    roi = info.get("roi_rect")
    if "roi" not in hidden and isinstance(roi, (list, tuple)):
        x, y, w, h = roi
        pixels.append(f"ROI {w} × {h} px at {x}, {rows - y - h} (statistics)")

    used = []
    exposure, exposure_unit = info.get("exposure"), info.get("exposure_unit")
    if isinstance(exposure, (int, float)):
        if exposure_unit == "µs":
            exposure, exposure_unit = exposure / 1000, "ms"
        used.append(f"Exposure {exposure:.4g} {exposure_unit}")
    gain = info.get("gain")
    if isinstance(gain, (int, float)):
        used.append(f"Gain {gain:.3g} {info.get('gain_unit')}")
    used.append(f"Averaged frames {info.get('averaged_frames', 1)}")
    subtracted = info.get("background_subtracted")
    used.append(f"Background {'' if subtracted else 'not '}subtracted")
    if info.get("two_photon_correction"):
        used.append("Two-photon correction")

    measured = []
    if sizes:
        if {"d4s_minor_px", "d4s_major_px"} <= sizes.keys():
            minor, major = sizes["d4s_minor_px"], sizes["d4s_major_px"]
            measured.append(f"D4σ {minor * scale:.4g} × {major * scale:.4g} {unit}")
        if "d80_px" in sizes:
            measured.append(f"D80 {sizes['d80_px'] * scale:.4g} {unit}")
    lines = [
        ""
        if "time_camera" in hidden
        else "   ".join(
            str(info[key]) for key in ("time", "camera", "label") if info.get(key)
        ),
        "   ".join(pixels),
        "" if "camera_settings" in hidden else "   ".join(used),
        fit_text,
        "" if "beam_sizes" in hidden else "   ".join(measured),
    ]
    return [text for text in lines if text]


def fit_line(
    fit: Sequence[float],
    pixel_size_um: float | None,
    scale: PowerScale,
    subtracted: bool,
    image_height: int,
    hidden: Container[str] = (),
) -> str:
    """The results of a Gaussian fit as one line, with y counted upward as in the app.

    Parameters
    ----------
    fit
        Amplitude, x, y, two diameters, angle, offset and relative error of the fit.
    pixel_size_um
        Gives lengths in µm; None gives pixels.
    scale, subtracted
        Convert amplitude and offset to % of the camera range.
    image_height
        Rows of the whole image.
    hidden
        Keys of ``ANNOTATIONS`` to leave out; the text is empty without any result.
    """
    summary = FitSummary.from_fit(fit, pixel_size_um)
    pitch, unit = (1.0, "px") if pixel_size_um is None else (pixel_size_um, "µm")
    short, long = summary.d_short_px * pitch, summary.d_long_px * pitch
    x = summary.center_x_px * pitch
    y = (image_height - 1 - summary.center_y_px) * pitch
    amplitude = fit[0] / scale.span * 100  # a height above the offset
    offset = float(scale.to_percent(fit[6], subtracted))
    average = (short + long) / 2
    results = [
        text
        for key, text in (
            (
                "fit_width",
                f"Short {short:.4g} / Long {long:.4g} / Avg {average:.4g} {unit}",
            ),
            ("fit_shape", f"Ellipticity {summary.ellipticity:.3f}"),
            ("fit_shape", f"Angle {summary.angle_deg:.1f}°"),
            ("fit_center", f"Center x {x:.1f}, y {y:.1f} {unit}"),
            ("fit_levels", f"Amplitude {amplitude:.1f} %"),
            ("fit_levels", f"Offset {offset:.1f} %"),
            ("fit_levels", f"Fit error {summary.error_percent:.1f} %"),
        )
        if key not in hidden
    ]
    if not results:
        return ""
    return "   ".join(
        text.replace(" ", "\u00a0")  # wrapped lines break only between results
        for text in ("Gaussian fit (1/e²)", *results)
    )


# --- Private helpers ---

_MIN_LONG_SIDE = 640  # [px] smaller images are enlarged by a whole factor
#: (label, color in config.STATISTIC_COLORS, percentile, key), from bottom to top
_STATISTICS = (
    ("Min", "min", 0, "min_max"),
    ("5 %", "low", 5, "percentiles"),
    ("Median", "median", 50, "mean_median"),
    ("Mean", "mean", None, "mean_median"),
    ("95 %", "high", 95, "percentiles"),
    ("Max", "peak", 100, "min_max"),
)


def _statistics(
    percent: np.ndarray, hidden: Container[str]
) -> list[tuple[float, str, str]]:
    """(value [%], text, color) of each shown statistic of the finite pixels."""
    values = percent[np.isfinite(percent)]
    if not values.size:
        return []
    percentiles = dict(
        zip((0, 5, 50, 95, 100), np.percentile(values, (0, 5, 50, 95, 100)))
    )
    result = []
    for label, color, percentile, key in _STATISTICS:
        if key in hidden:
            continue
        value = values.mean() if percentile is None else percentiles[percentile]
        text = f"{label}: {value:.1f}"
        result.append((float(value), text, config.STATISTIC_COLORS[color]))
    return result


def _spread(places: Sequence[int], gap: int, low: int, high: int) -> list[int]:
    """Move ``places`` apart to ``gap``, within ``low``..``high``, keeping their order."""
    # at the same place, the later (larger) statistic goes on top
    order = sorted(range(len(places)), key=lambda i: (places[i], -i))
    result = list(places)
    previous = low - gap
    for index in order:
        previous = result[index] = max(result[index], previous + gap)
    following = high
    for index in reversed(order):
        following = result[index] = min(result[index], following - gap)
    return result
