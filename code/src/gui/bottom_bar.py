"""The top and bottom bars' readouts: which values they show, text, order, drawing.

`readout_values` turns a `Status` into labeled values, `readout_segments` orders and
colors the enabled ones, and `BottomReadoutLabel` draws them. The main window owns the
widgets and decides what fits.
"""

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from enum import IntEnum
from math import isfinite

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QColor, QContextMenuEvent, QPainter, QPaintEvent
from PySide6.QtWidgets import QApplication, QLabel, QMenu
from src import config
from src.analysis.processing import fit_error_color
from src.analysis.second_moments import D80_TO_GAUSSIAN_DIAMETER
from src.core.state import Status


class BarPlacement(IntEnum):
    """Where a readout, button or the messages show (column in the sidebar)."""

    TOP = 0
    BOTTOM = 1
    OFF = 2


BAR_PLACEMENTS = ("Top", "Bottom", "Off")  # column titles, in BarPlacement order
BOTTOM_READOUTS = {
    "fit_minor": "Fit minor diameter",
    "fit_major": "Fit major diameter",
    "fit_average": "Fit average diameter",
    "fit_error": "Fit error",
    "fit_ellipticity": "Fit ellipticity",
    "fit_angle": "Fit angle",
    "fit_x": "Fit center horizontal",
    "fit_y": "Fit center vertical",
    "d4s_minor": "D4σ minor width",
    "d4s_major": "D4σ major width",
    "d4s_average": "D4σ average width",
    "d4s_angle": "D4σ angle",
    "d80": "D80",
    "frame_max": "Full image peak signal",
    "clipped": "Clipped pixels (full image, at or above 100 %)",
    "roi_max": "ROI peak signal",
    "roi_mean": "ROI mean signal",
    "roi_sum": "Integrated ROI signal",
    "peak_x": "Peak pixel horizontal",
    "peak_y": "Peak pixel vertical",
    "fps": "Camera FPS",
    "fit_fps": "Fit FPS",
    "metrics_fps": "Metrics redraw FPS",
    "x_marker": "X marker position (horizontal, vertical)",
    "circle_marker": "Circle marker position (horizontal, vertical)",
}
_TOP, _BOTTOM = BarPlacement.TOP, BarPlacement.BOTTOM
#: start placements (unlisted readouts start "Off"): the beam's signal and size on top,
#: the update rates at the bottom; none needs the Gaussian fit, which costs CPU
DEFAULT_READOUT_PLACES = {
    "frame_max": _TOP,
    "clipped": _TOP,
    "roi_max": _TOP,
    "d4s_average": _TOP,
    "fps": _BOTTOM,
    "fit_fps": _BOTTOM,
    "metrics_fps": _BOTTOM,
}
#: start placements of the bar buttons: saving and measuring on top, camera and
#: background controls at the bottom
DEFAULT_BUTTON_PLACES = {
    "help": _BOTTOM,
    "background": _BOTTOM,
    "subtract": _BOTTOM,
    "snapshot": _TOP,
    "screenshot": _TOP,
    "exposure": _BOTTOM,
    "visual_gain": _BOTTOM,
    "record": _TOP,
    "measure": _TOP,
    "zoom": _TOP,
}
MODEL_FREE_SIZES = ("d4s_minor", "d4s_major", "d4s_average", "d4s_angle", "d80")
FIT_BOTTOM_VALUES = {
    "fit_minor",
    "fit_major",
    "fit_average",
    "fit_ellipticity",
    "fit_angle",
    "fit_x",
    "fit_y",
}
BOTTOM_BUTTONS = {
    "help": "Help",
    "background": "Take background",
    "subtract": "Subtract background",
    "snapshot": "Snapshot",
    "screenshot": "Annotated screenshot",
    "exposure": "Camera integration time",
    "visual_gain": "Visual gain",
    "record": "Start/stop recording",
    "measure": "Measure distance",
    "zoom": "Zoom ROI or view (+/−; hidden in Full mode)",
}
BOTTOM_RATE_READOUTS = {"fps", "fit_fps", "metrics_fps"}
READOUT_SEPARATOR = "  |  "  # between the bottom bar readouts
DIMMED_COLOR = "#808080"  # readouts without meaning, e.g. the angle of a round fit

#: (short label, value or ready text, unit)
Readout = tuple[str, float | str | None, str]
#: (text, color or None, drawn on a dark badge)
Segment = tuple[str, str | None, bool]


@dataclass
class ReadoutSegments:
    """The shown readouts, split the way the bottom bar lays them out."""

    fit: list[Segment] = field(default_factory=list)  # left-aligned
    general: list[Segment] = field(default_factory=list)  # right of the fit group
    rates: list[Segment] = field(default_factory=list)  # dropped first if too long
    details: list[str] = field(default_factory=list)  # hover text lines


def readout_values(
    status: Status,
    *,
    fit_enabled: bool,
    pixel_size_um: float | None,
    normalize_d80: bool,
    marker_positions: dict[str, tuple[float, float]],
    metrics_fps: float | None,
    show_metrics_fps: bool,
) -> dict[str, Readout]:
    """All readouts available for ``status``, keyed as in `BOTTOM_READOUTS`.

    Parameters
    ----------
    status
        The latest numbers from the camera thread.
    fit_enabled
        Include fit readouts and the fit rate.
    pixel_size_um
        Pixel pitch for widths in µm; None shows them in pixels.
    normalize_d80
        Show D80 scaled to the equivalent 1/e² diameter.
    marker_positions
        (x, y) image pixels of the shown markers ("x_marker", "circle_marker").
    metrics_fps
        Redraw rate of the Metrics plots.
    show_metrics_fps
        Include ``metrics_fps`` (only while Metrics is visible).
    """
    fit_values: dict[str, Readout] = {}
    fit = status.fit_summary if fit_enabled else None
    if fit is not None:
        scale = fit.pixel_size_um or 1.0
        unit = "µm" if fit.pixel_size_um is not None else "px"
        short, long = fit.d_short_px * scale, fit.d_long_px * scale
        fit_values = {
            "fit_error": ("Fit err", fit.error_percent, "%"),
            "fit_minor": ("Minor", short, unit),
            "fit_major": ("Major", long, unit),
            "fit_average": ("Avg", (short + long) / 2, unit),
            "fit_ellipticity": ("Fit ellipticity", fit.ellipticity, ""),
            "fit_angle": ("Fit angle", fit.angle_deg, "°"),
            "fit_x": ("Fit H", fit.center_x_px, "px"),
            "fit_y": ("Fit V", fit.center_y_px, "px"),
        }
    scale = pixel_size_um or 1.0
    unit = "µm" if pixel_size_um is not None else "px"
    size_values: dict[str, Readout] = {}
    if status.d4s_px is not None:
        minor, major, angle = status.d4s_px
        size_values["d4s_minor"] = ("D4σ min", minor * scale, unit)
        size_values["d4s_major"] = ("D4σ maj", major * scale, unit)
        size_values["d4s_average"] = ("D4σ avg", (minor + major) / 2 * scale, unit)
        size_values["d4s_angle"] = ("D4σ angle", angle, "°")
    if status.d80_px is not None:
        diameter = status.d80_px * (D80_TO_GAUSSIAN_DIAMETER if normalize_d80 else 1.0)
        size_values["d80"] = (
            "D80 (1/e² eq.)" if normalize_d80 else "D80",
            diameter * scale,
            unit,
        )
    roi_range = status.roi_power_range_percent or status.roi_range_percent
    roi_max = roi_range[1] if roi_range is not None else None
    peak_x, peak_y = status.peak_xy_px or (None, None)
    power_values: dict[str, Readout] = {
        "frame_max": ("Max", status.max_percent, "%"),
        "clipped": ("Clipped", clipped_text(status), ""),
        "roi_max": ("ROI max", roi_max, "%"),
        "roi_mean": ("ROI mean", status.mean_percent, "%"),
        "roi_sum": ("ROI sum", status.roi_sum_percent, "%·px/1000"),
        "peak_x": ("Peak H", peak_x, "px"),
        "peak_y": ("Peak V", peak_y, "px"),
    }
    for key, text in (("x_marker", "X H/V"), ("circle_marker", "O H/V")):
        if key in marker_positions:
            x, y = marker_positions[key]
            power_values[key] = (text, f"{round(x)}/{round(y)}", "px")
    rates: dict[str, Readout] = {"fps": ("FPS", status.fps, "")}
    if show_metrics_fps:
        rates["metrics_fps"] = ("Metrics FPS", metrics_fps, "")
    if fit_enabled:
        rates["fit_fps"] = ("Fit FPS", status.fit_fps, "")
    return {**fit_values, **size_values, **power_values, **rates}


def readout_segments(
    values: dict[str, Readout],
    order: Iterable[str],
    enabled: Collection[str],
    *,
    force_fit_error: bool = False,
    limit_reasons: Iterable[str] = (),
    fit_error_thresholds: Iterable[float] = config.FIT_ERROR_THRESHOLDS,
    dimmed: Mapping[str, str] | None = None,
) -> ReadoutSegments:
    """Text, color and group of each enabled readout, in ``order``.

    Parameters
    ----------
    values
        From `readout_values`.
    order
        Readout keys in the user's order.
    enabled
        Keys switched on in the bottom bar settings.
    force_fit_error
        Show the fit error even if not enabled (fit readouts need it).
    limit_reasons
        Why the fit is near a limit; adds a warning and colors the fit readouts.
    fit_error_thresholds
        Where the fit error color changes.
    dimmed
        Keys shown in gray -> why, added to the hover text (e.g. the fit angle of
        a symmetric fit).
    """
    dimmed = dimmed or {}
    limit_reasons = tuple(limit_reasons)
    thresholds = tuple(fit_error_thresholds)
    result = ReadoutSegments()
    limit_color = config.FIT_ERROR_COLORS[-1] if limit_reasons else None
    if limit_reasons:
        warning = "Near fit limit"
        result.details.append(warning)
        result.details.extend(_fit_limit_help(reason) for reason in limit_reasons)
        result.fit.append((warning, limit_color, True))
    for key in order:
        if key not in values:
            continue
        short, value, unit = values[key]
        displayed = (
            value
            if isinstance(value, str)
            else format_bottom_value(value, 2 if key == "fit_error" else 3)
        )
        if (
            unit == "px"
            and "." in displayed
            and key in ("fit_minor", "fit_major", "fit_average", *MODEL_FREE_SIZES)
        ):
            displayed = displayed.rstrip("0").rstrip(".")
        if not (displayed or key in BOTTOM_RATE_READOUTS):
            continue
        if key not in enabled and not (key == "fit_error" and force_fit_error):
            continue
        reading = " ".join(filter(None, (displayed or "--", unit)))
        # the hover text is about the beam: no frame rates
        if key not in BOTTOM_RATE_READOUTS:
            note = f" ({dimmed[key]})" if key in dimmed else ""
            result.details.append(f"{BOTTOM_READOUTS[key]}: {reading}{note}")
        text = f"{short}: {reading}"
        is_fit = key in FIT_BOTTOM_VALUES or key == "fit_error"
        color = limit_color if key in FIT_BOTTOM_VALUES else None
        if key == "fit_error" and isinstance(value, (int, float)):
            color = fit_error_color(value, thresholds)
        segment: Segment = (text, color, bool(color))
        if key in dimmed:
            segment = (text, DIMMED_COLOR, False)
        # Keep leading fit readouts left-aligned while honoring custom order.
        if is_fit and not result.general:
            result.fit.append(segment)
        else:
            result.general.append(segment)
        if key in BOTTOM_RATE_READOUTS:
            result.rates.append(segment)
    return result


class BottomReadoutLabel(QLabel):
    """The readout text: fit readouts on the left, the others right-aligned."""

    def __init__(self):
        super().__init__()
        self.fit_segments: list[Segment] = []
        self.general_segments: list[Segment] = []

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        menu = QMenu(self)
        menu.addAction(
            "Copy readouts", lambda: QApplication.clipboard().setText(self.text())
        )
        menu.exec(event.globalPos())

    def segment_width(self, segments: list[Segment]) -> int:
        advance = self.fontMetrics().horizontalAdvance
        return sum(advance(text) + 4 * badge for text, _, badge in segments) + (
            max(0, len(segments) - 1) * advance(READOUT_SEPARATOR)
        )

    def paintEvent(self, event: QPaintEvent) -> None:
        rect = self.contentsRect()
        with QPainter(self) as painter:
            fit_width = min(rect.width(), self.segment_width(self.fit_segments))
            fit_rect = QRectF(
                rect.left(), rect.top(), fit_width, rect.height()
            ).toRect()
            self._paint_segments(painter, self.fit_segments, fit_rect)
            left = rect.left() + fit_width + (8 if fit_width else 0)
            width = min(
                max(0, rect.right() + 1 - left),
                self.segment_width(self.general_segments),
            )
            general_rect = QRectF(
                rect.right() + 1 - width, rect.top(), width, rect.height()
            ).toRect()
            self._paint_segments(painter, self.general_segments, general_rect)

    def _paint_segments(
        self, painter: QPainter, segments: list[Segment], rect: QRect
    ) -> None:
        metrics = self.fontMetrics()
        normal = self.palette().windowText().color()
        divider = QColor(normal)
        divider.setAlphaF(0.45)  # the bars group the readouts without competing
        x = rect.left()
        for index, (text, color, badge) in enumerate(segments):
            if index:
                painter.setPen(divider)
                painter.drawText(
                    x,
                    rect.top(),
                    rect.right() - x + 1,
                    rect.height(),
                    Qt.AlignmentFlag.AlignVCenter,
                    READOUT_SEPARATOR,
                )
                x += metrics.horizontalAdvance(READOUT_SEPARATOR)
            remaining = rect.right() - x + 1
            if remaining <= (4 if badge else 0):
                break
            text = metrics.elidedText(
                text, Qt.TextElideMode.ElideRight, remaining - (4 if badge else 0)
            )
            width = metrics.horizontalAdvance(text)
            if badge:
                painter.fillRect(
                    x, rect.top(), width + 4, rect.height(), QColor("#252525")
                )
            painter.setPen(QColor(color) if color else normal)
            painter.drawText(
                x + (2 if badge else 0),
                rect.top(),
                width + 1,
                rect.height(),
                Qt.AlignmentFlag.AlignVCenter,
                text,
            )
            x += width + (4 if badge else 0)


def clipped_text(status: Status) -> str | None:
    """'0', or '12 px (0.0058 %)': pixels at or above 100 % in the full frame."""
    if status.clipped_pixels is None:
        return None
    count = status.clipped_pixels[0]
    percent = status.clipped_percent or 0.0
    return f"{count} px ({percent:.2g} %)" if count else "0"


def format_bottom_value(value: float | None, digits: int = 3) -> str:
    if value is None or not isfinite(value):
        return ""
    if value == 0:
        return "0"
    number = Decimal(str(value))
    if digits == 2:
        number = round(number, digits - 1 - number.adjusted())
    decimals = max(0, digits - 1 - number.adjusted())
    rounded = Decimal(format(number, f".{decimals}f"))
    return format(rounded, f".{max(0, digits - 1 - rounded.adjusted())}f")


# --- Private helpers ---


def _fit_limit_help(reason: str) -> str:
    if reason == "ROI edge":
        return "Center near ROI edge. Enable Fit → Allow center outside ROI, or resize the ROI."
    if reason == "ROI width":
        return "Width near ROI size. Enable Fit → Allow widths larger than ROI, or resize the ROI."
    if reason == "frame edge":
        return "Center near camera frame edge. Move the beam farther inside the frame."
    if reason.endswith(("amplitude", "offset", "peak")):
        return f"Fit is near {reason}. Change Fit → Gaussian intensity limits."
    setting = reason[0].upper() + reason[1:]
    return f"Width near the numeric limit. Change Fit → {setting}."
