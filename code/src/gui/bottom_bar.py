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

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QContextMenuEvent,
    QHelpEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
)
from PySide6.QtWidgets import QApplication, QLabel, QMenu, QToolTip
from src import config
from src.analysis.processing import fit_error_color
from src.analysis.second_moments import D80_TO_GAUSSIAN_DIAMETER
from src.core.state import Status
from src.core.utils import flip_y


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
    "frame_max": "Full image peak power",
    "clipped": "Clipped pixels (full image, at or above 100 %)",
    "roi_max": "ROI peak power",
    "roi_mean": "ROI mean power",
    "roi_sum": "ROI sum",
    "peak_x": "Peak pixel horizontal",
    "peak_y": "Peak pixel vertical",
    "fps": "Camera FPS",
    "fit_fps": "Fit FPS",
    "x_marker": "X marker position (horizontal, vertical)",
    "circle_marker": "Circle marker position (horizontal, vertical)",
    "quality": "Measurement quality problems",
}
_TOP, _BOTTOM = BarPlacement.TOP, BarPlacement.BOTTOM
#: Start placements (unlisted readouts start "Off"). Fit values sit on the
#: left, with the ROI signal, rates and measurement quality on the right.
DEFAULT_READOUT_PLACES = {
    "fit_x": _BOTTOM,
    "fit_y": _BOTTOM,
    "fit_average": _BOTTOM,
    "quality": _BOTTOM,
    "roi_max": _BOTTOM,
    "roi_mean": _BOTTOM,
    "roi_sum": _BOTTOM,
    "fps": _BOTTOM,
    "fit_fps": _BOTTOM,
}
#: start placements of the bar buttons: the camera, averaging, background and saving
#: controls on top
DEFAULT_BUTTON_PLACES = {
    "help": _BOTTOM,
    "report": _BOTTOM,
    "averaging": _TOP,
    "background": _TOP,
    "subtract": _TOP,
    "label": _TOP,
    "snapshot": _TOP,
    "screenshot": _TOP,
    "record": _TOP,
    "captures": _TOP,
    "exposure": _TOP,
    "visual_gain": _TOP,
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
    "report": "Report a problem or request a feature",
    "averaging": "Average frames",
    "auto_exposure": "Auto-lower exposure",
    "background": "Take background",
    "subtract": "Subtract background",
    "label": "Label for saved files",
    "snapshot": "Snapshot",
    "screenshot": "Annotated screenshot",
    "record": "Start/stop recording",
    "captures": "Open the captures folder",
    "exposure": "Camera integration time",
    "visual_gain": "Visual gain",
    "conditions": "Check conditions",
    "measure": "Measure distance",
    "zoom": "Zoom ROI or view (+/−; hidden in Full mode)",
}
#: object names of the sidebar settings the bar buttons stand for: the Important
#: section leaves out those shown on a bar
BAR_BUTTON_SETTINGS = {
    "background": "take_background",
    "subtract": "subtract_background",
    "exposure": "camera_exposure",
    "visual_gain": "digital_gain",
    "averaging": "camera_average_frames",
    "auto_exposure": "auto_lower_exposure",
}
BOTTOM_RATE_READOUTS = {"fps", "fit_fps"}
#: combined into one readout ("ROI max/mean/sum: ...") when more than one is shown
ROI_SIGNAL_READOUTS = ("roi_max", "roi_mean", "roi_sum")
LIMITED_FPS_COLOR = "#e5484d"  # a frame rate held back by the processing
QUALITY_ISSUE_COLOR = "#e5484d"
QUALITY_TITLE = "Measurement quality"  # starts the hover text of that readout
READOUT_SEPARATOR = "  |  "  # between the bottom bar readouts
DIMMED_COLOR = "#808080"  # readouts without meaning, e.g. the angle of a round fit

#: (short label, value or ready text, unit)
Readout = tuple[str, float | str | None, str]
#: (text, color or None, drawn on a dark badge, hover text)
Segment = tuple[str, str | None, bool, str]


@dataclass
class ReadoutSegments:
    """The shown readouts, split the way the bottom bar lays them out."""

    fit: list[Segment] = field(default_factory=list)  # left-aligned
    general: list[Segment] = field(default_factory=list)  # right of the fit group
    rates: list[Segment] = field(default_factory=list)  # dropped first if too long
    details: list[str] = field(default_factory=list)  # all hover text lines


def readout_values(
    status: Status,
    *,
    fit_enabled: bool,
    pixel_size_um: float | None,
    normalize_d80: bool,
    marker_positions: dict[str, tuple[float, float]],
    quality: tuple[str, str] | None = None,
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
        (x, y) of the shown markers ("x_marker", "circle_marker"), y from the bottom.
    quality
        (short text, details) of the measurement quality checks; None (no
        problem) leaves it out.

    Notes
    -----
    Vertical positions count upward from the bottom edge of the image
    (``status.frame_height_px``), like the image's edge coordinates.
    """
    height = status.frame_height_px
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
            "fit_x": ("Fit H", fit.center_x_px * scale, unit),
            "fit_y": ("Fit V", _scaled(flip_y(fit.center_y_px, height), scale), unit),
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
    roi_sum = status.roi_sum_percent
    power_values: dict[str, Readout] = {
        "frame_max": ("Max", status.max_percent, "%"),
        "clipped": ("Clipped", clipped_text(status), ""),
        "roi_max": ("ROI max", roi_max, "%"),
        "roi_mean": ("ROI mean", status.mean_percent, "%"),
        "roi_sum": (
            "ROI sum",
            roi_sum / config.PERCENT_PER_KILOPERCENT if roi_sum is not None else None,
            "k%",
        ),
        "peak_x": ("Peak H", _scaled(peak_x, scale), unit),
        "peak_y": ("Peak V", _scaled(flip_y(peak_y, height), scale), unit),
    }
    for key, text in (("x_marker", "X H/V"), ("circle_marker", "O H/V")):
        if key in marker_positions:
            x, y = marker_positions[key]
            power_values[key] = (text, f"{x * scale:.0f}/{y * scale:.0f}", unit)
    if quality is not None:
        power_values["quality"] = ("Quality problems", quality[0], "")
    rates: dict[str, Readout] = {"fps": ("FPS", status.fps, "")}
    if fit_enabled:
        rates["fit_fps"] = ("Fit FPS", status.fit_fps, "")
    return {**fit_values, **size_values, **power_values, **rates}


def readout_segments(
    values: dict[str, Readout],
    order: Iterable[str],
    enabled: Collection[str],
    *,
    force_fit_error: bool = False,
    fit_error_thresholds: Iterable[float] = config.FIT_ERROR_THRESHOLDS,
    dimmed: Mapping[str, str] | None = None,
    fps_limit: str = "",
    quality_details: str = "",
) -> ReadoutSegments:
    """Text, color, hover text and group of each enabled readout, in ``order``.

    Parameters
    ----------
    values
        From `readout_values`.
    order
        Readout keys in the user's order.
    enabled
        Keys switched on for this bar.
    force_fit_error
        Show the fit error even if not enabled (fit readouts need it).
    fit_error_thresholds
        Where the fit error color changes.
    dimmed
        Keys shown in gray -> why, added to the hover text.
    fps_limit
        What limits the camera frame rate; "processing ..." colors the FPS red.
    quality_details
        Hover text of the measurement quality readout.

    Notes
    -----
    Two or more of the ROI signal readouts merge into one, e.g. "ROI max/mean: ...".
    """
    dimmed = dimmed or {}
    thresholds = tuple(fit_error_thresholds)
    result = ReadoutSegments()
    fit_keys = FIT_BOTTOM_VALUES | {"fit_error"}
    roi_shown = [
        key
        for key in ROI_SIGNAL_READOUTS
        if key in enabled and key in values and _displayed(key, values[key][1])
    ]
    merge_roi = len(roi_shown) > 1
    for key in order:
        if key not in values:
            continue
        if key not in enabled and not (key == "fit_error" and force_fit_error):
            continue
        if merge_roi and key in ROI_SIGNAL_READOUTS:
            if key == roi_shown[0]:
                segment = _roi_signal_segment(values, roi_shown)
                result.details.append(segment[3])
                _add_segment(result, segment, is_fit=False, is_rate=False)
            continue
        short, value, unit = values[key]
        displayed = _displayed(key, value, unit)
        if not (displayed or key in BOTTOM_RATE_READOUTS):
            continue
        reading = " ".join(filter(None, (displayed or "--", unit)))
        note = f" ({dimmed[key]})" if key in dimmed else ""
        tooltip = f"{BOTTOM_READOUTS[key]}: {reading}{note}"
        if key == "roi_sum":
            tooltip += f"\n{config.ROI_SUM_UNIT_TOOLTIP}"
        color = None
        if key == "fit_error" and isinstance(value, (int, float)):
            color = fit_error_color(value, thresholds)
        badge = bool(color)
        if key == "fps" and fps_limit:
            tooltip += f"\nLimited by {fps_limit}"
            if fps_limit.startswith("processing"):
                color, badge = LIMITED_FPS_COLOR, False
        if key == "quality":
            tooltip = quality_details or tooltip
            color, badge = QUALITY_ISSUE_COLOR, False
        if key in dimmed:
            color, badge = DIMMED_COLOR, False
        # the summary hover text is about the beam: no frame rates
        if key not in BOTTOM_RATE_READOUTS:
            result.details.append(tooltip)
        _add_segment(
            result,
            (f"{short}: {reading}", color, badge, tooltip),
            is_fit=key in fit_keys,
            is_rate=key in BOTTOM_RATE_READOUTS,
        )
    return result


class BottomReadoutLabel(QLabel):
    """The readout text: fit readouts on the left, the others right-aligned.

    Hovering a readout shows its own hover text.
    """

    quality_clicked = Signal()

    def __init__(self):
        super().__init__()
        self.fit_segments: list[Segment] = []
        self.general_segments: list[Segment] = []
        self._hover_areas: list[tuple[QRect, str]] = []  # filled while painting

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        menu = QMenu(self)
        menu.addAction(
            "Copy readouts", lambda: QApplication.clipboard().setText(self.text())
        )
        menu.exec(event.globalPos())

    def event(self, event: QEvent) -> bool:
        if isinstance(event, QHelpEvent) and event.type() == QEvent.Type.ToolTip:
            text = self.tooltip_at(event.pos())
            if text:
                QToolTip.showText(event.globalPos(), text, self)
            else:
                QToolTip.hideText()
            return True
        return super().event(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        text = self.tooltip_at(event.position().toPoint())
        if event.button() == Qt.MouseButton.LeftButton and text.startswith(
            QUALITY_TITLE
        ):
            self.quality_clicked.emit()
        super().mouseReleaseEvent(event)

    def tooltip_at(self, position: QPoint) -> str:
        """Hover text of the readout at ``position``; '' between readouts."""
        return next(
            (text for rect, text in self._hover_areas if rect.contains(position)), ""
        )

    def segment_width(self, segments: list[Segment]) -> int:
        advance = self.fontMetrics().horizontalAdvance
        return sum(advance(text) + 4 * badge for text, _, badge, _ in segments) + (
            max(0, len(segments) - 1) * advance(READOUT_SEPARATOR)
        )

    def paintEvent(self, event: QPaintEvent) -> None:
        rect = self.contentsRect()
        self._hover_areas = []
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
        for index, (text, color, badge, tooltip) in enumerate(segments):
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
            full_width = width + (4 if badge else 0)
            self._hover_areas.append(
                (QRect(x, rect.top(), full_width, rect.height()), tooltip)
            )
            x += full_width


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


def fit_limit_help(reason: str) -> str:
    """What to change when the fit is near ``reason``, a reason of ``Status.fit_limits``."""
    if reason == "ROI edge":
        return "Center near ROI edge. Enable Fit → Allow center outside ROI, or resize the ROI."
    if reason == "ROI width":
        return "Width near ROI size. Enable Fit → Allow widths larger than ROI, or resize the ROI."
    if reason == "image size":
        return "Width near the camera image's size. Set Fit → Max width to change the limit."
    if reason == "frame edge":
        return "Center near camera frame edge. Move the beam farther inside the frame."
    if reason.endswith(("amplitude", "offset", "peak")):
        return f"Fit is near {reason}. Change Fit → Gaussian intensity limits."
    setting = reason[0].upper() + reason[1:]
    return f"Width near the numeric limit. Change Fit → {setting}."


# --- Private helpers ---


def _scaled(value: float | None, scale: float) -> float | None:
    return None if value is None else value * scale


def _displayed(key: str, value: float | str | None, unit: str = "") -> str:
    """The value as shown: 3 significant digits (fit error 2); px widths drop zeros."""
    if isinstance(value, str):
        return value
    if key in BOTTOM_RATE_READOUTS:  # whole frames per second
        return "" if value is None or not isfinite(value) else f"{value:.0f}"
    displayed = format_bottom_value(value, 2 if key == "fit_error" else 3)
    if (
        unit == "px"
        and "." in displayed
        and key in ("fit_minor", "fit_major", "fit_average", *MODEL_FREE_SIZES)
    ):
        displayed = displayed.rstrip("0").rstrip(".")
    return displayed


def _roi_signal_segment(values: dict[str, Readout], keys: list[str]) -> Segment:
    """One readout for several ROI signals, e.g. "ROI max/mean: 80.1/20.3 %"."""
    names = "/".join(values[key][0].removeprefix("ROI ") for key in keys)
    groups: list[tuple[str, list[str]]] = []  # neighbors with the same unit share it
    for key in keys:
        unit = values[key][2]
        if groups and groups[-1][0] == unit:
            groups[-1][1].append(_displayed(key, values[key][1]))
        else:
            groups.append((unit, [_displayed(key, values[key][1])]))
    reading = " · ".join(f"{'/'.join(shown)} {unit}" for unit, shown in groups)
    tooltip = "\n".join(
        f"{BOTTOM_READOUTS[key]}: {_displayed(key, values[key][1])} {values[key][2]}"
        for key in keys
    )
    if "roi_sum" in keys:
        tooltip += f"\n{config.ROI_SUM_UNIT_TOOLTIP}"
    return (f"ROI {names}: {reading}", None, False, tooltip)


def _add_segment(
    result: ReadoutSegments, segment: Segment, *, is_fit: bool, is_rate: bool
) -> None:
    # leading fit readouts stay left-aligned, whatever the custom order
    if is_fit and not result.general:
        result.fit.append(segment)
    else:
        result.general.append(segment)
    if is_rate:
        result.rates.append(segment)
