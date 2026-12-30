"""The top and bottom bars' readouts: which values they show, text, order, drawing.

`readout_values` turns a `Status` into labeled values, `readout_segments` orders and
colors the enabled ones, and `BottomReadoutLabel` draws them. The main window owns the
widgets and decides what fits.
"""

import re
import time
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from enum import IntEnum
from itertools import takewhile
from math import isfinite

from pyapp.DONT_CHANGE.toolkit.live_label import HOLD_SELECTION_S
from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QContextMenuEvent,
    QFocusEvent,
    QHelpEvent,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPainterPath,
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
    "d4s_peak_noise": "Peak/noise in the ROI",
    "d80": "D80",
    # first of the right-aligned ones: it comes and goes without moving the others
    "quality": "Measurement quality problems",
    "frame_max": "Full image peak power",
    "clipped": "Clipped pixels (full image, at or above 100 %)",
    "roi_max": "ROI peak power",
    "roi_mean": "ROI mean power",
    "roi_sum": "ROI sum",
    "peak_x": "Peak pixel horizontal",
    "peak_y": "Peak pixel vertical",
    "fit_fps": "Fit FPS",
    "fps": "Camera FPS",
    "missing_frames": "Missed camera frames since connecting (estimate)",
    "x_marker": "X marker position (horizontal, vertical)",
    "circle_marker": "Circle marker position (horizontal, vertical)",
}
_TOP, _BOTTOM = BarPlacement.TOP, BarPlacement.BOTTOM
#: Start placements (unlisted readouts start "Off"). Fit values sit on the
#: left, followed by the measurement quality, with ROI signal and rates on the right.
DEFAULT_READOUT_PLACES = {
    "fit_x": _BOTTOM,
    "fit_y": _BOTTOM,
    "fit_average": _BOTTOM,
    "quality": _BOTTOM,
    "roi_max": _BOTTOM,
    "roi_mean": _BOTTOM,
    "roi_sum": _BOTTOM,
    "fps": _BOTTOM,
}
#: start placements of the bar buttons: the camera, averaging, background, saving,
#: centering and zoom controls on top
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
    "center_peak": _TOP,
    "zoom": _TOP,
}
MODEL_FREE_SIZES = (
    "d4s_minor",
    "d4s_major",
    "d4s_average",
    "d4s_angle",
    "d4s_peak_noise",
    "d80",
)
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
    "center_peak": "Center ROI or view on the peak (hidden in Full mode)",
    "zoom": "Zoom ROI or view (+/−; hidden in Full mode)",
    "performance": "Performance preset (click for the next one)",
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
#: combined into one readout ("ROI: max: ... · mean: ...") when more than one is shown
ROI_SIGNAL_READOUTS = ("roi_max", "roi_mean", "roi_sum")
LIMITED_FPS_COLOR = "#e5484d"  # a frame rate held back by the processing
MISSING_FRAMES_HELP = (
    "Counted from gaps between the frames. A busy computer, the cable or USB port, or "
    "the camera can cause them."
)
QUALITY_ISSUE_COLOR = "#e5484d"
QUALITY_TITLE = "Measurement quality"  # starts the hover text of that readout
QUALITY_NAME = "Quality problems"
READOUT_SEPARATOR = "  |  "  # between the bottom bar readouts
KEEP_WIDTH_S = 10.0  # a readout keeps the width of its longest text for this long
DIMMED_COLOR = "#808080"  # readouts without meaning, e.g. the angle of a round fit

#: (short label, value or ready text, unit)
Readout = tuple[str, float | str | None, str]
#: (text, color or None, drawn on a dark badge, hover text); a text that starts with a
#: space belongs to the one before it: no separator between them
Segment = tuple[str, str | None, bool, str]


@dataclass
class ReadoutSegments:
    """The shown readouts, split the way the bottom bar lays them out."""

    #: left-aligned, with the quality problems after the fit values
    fit: list[Segment] = field(default_factory=list)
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
            "fit_error": ("Err", fit.error_percent, "%"),
            "fit_minor": ("Minor", short, unit),
            "fit_major": ("Major", long, unit),
            "fit_average": ("Diam", (short + long) / 2, unit),
            "fit_ellipticity": ("Ellip", fit.ellipticity, ""),
            "fit_angle": ("Angle", fit.angle_deg, "°"),
            "fit_x": ("H-pos", fit.center_x_px * scale, unit),
            "fit_y": ("V-pos", _scaled(flip_y(fit.center_y_px, height), scale), unit),
        }
    elif fit_enabled and status.max_percent is not None:
        # no fit of this image: "--" keeps their places, so the bar doesn't jump
        unit = "µm" if pixel_size_um is not None else "px"
        fit_values = {
            "fit_error": ("Err", None, "%"),
            "fit_minor": ("Minor", None, unit),
            "fit_major": ("Major", None, unit),
            "fit_average": ("Diam", None, unit),
            "fit_ellipticity": ("Ellip", None, ""),
            "fit_angle": ("Angle", None, "°"),
            "fit_x": ("H-pos", None, unit),
            "fit_y": ("V-pos", None, unit),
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
    if status.d4s_peak_noise is not None:
        size_values["d4s_peak_noise"] = ("Peak/noise", status.d4s_peak_noise, "")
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
        power_values["quality"] = (QUALITY_NAME, quality[0], "")
    if status.missing_frames is not None:
        power_values["missing_frames"] = ("Missed", str(status.missing_frames), "")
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
    fitted_beam_px: tuple[float, float] | None = None,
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
    fitted_beam_px
        `Status.fitted_beam_px`, for the hover text of the fit error.

    Notes
    -----
    Two or more of the ROI signal readouts merge into one, e.g. "ROI: max: ... · mean: ...".
    Fit values in a row form one group, e.g. "Fit: Err: 5 % · Diam: 61 · H-pos: 7 [px]".
    The quality problems follow the left-aligned fit values, whatever the ``order``.
    """
    dimmed = dimmed or {}
    thresholds = tuple(fit_error_thresholds)
    result = ReadoutSegments()
    quality: list[Segment] = []
    fit_keys = FIT_BOTTOM_VALUES | {"fit_error"}
    roi_shown = [
        key
        for key in ROI_SIGNAL_READOUTS
        if key in enabled and key in values and _displayed(key, values[key][1])
    ]
    merge_roi = len(roi_shown) > 1
    shown = [
        key
        for key in order
        if key in values
        and (key in enabled or (key == "fit_error" and force_fit_error))
        and (
            _displayed(key, values[key][1])
            or key in BOTTOM_RATE_READOUTS
            or key in fit_keys
        )
    ]
    for before, key, after in zip(["", *shown], shown, [*shown[1:], ""]):
        if merge_roi and key in ROI_SIGNAL_READOUTS:
            if key == roi_shown[0]:
                heading, *signals = _roi_signal_segments(values, roi_shown)
                result.details.extend(tooltip for *_, tooltip in signals)
                for segment in (heading, *signals):
                    _add_segment(result, segment, is_fit=False, is_rate=False)
            continue
        short, value, unit = values[key]
        displayed = _displayed(key, value, unit)
        reading = " ".join(filter(None, (displayed or "--", unit)))
        note = f" ({dimmed[key]})" if key in dimmed else ""
        tooltip = f"{BOTTOM_READOUTS[key]}: {reading}{note}"
        if key == "roi_sum":
            tooltip += f"\n{config.ROI_SUM_UNIT_TOOLTIP}"
        if key == "missing_frames":
            tooltip += f"\n{MISSING_FRAMES_HELP}"
            if fps_limit.startswith("processing"):
                tooltip += (
                    "\nCamaconda is slower than the camera now: more are left out."
                )
        if key == "d4s_peak_noise":
            tooltip += (
                "\nBrightest pixel above the background, divided by the noise (1σ). "
                "If low, D4σ needs a smaller ROI or averaged frames."
            )
        elif key.startswith("d4s_") and "d4s_peak_noise" in values:
            contrast = _displayed(key, values["d4s_peak_noise"][1])
            tooltip += f"\nPeak/noise: {contrast}"
        if key == "fit_error" and fitted_beam_px is not None:
            d_x, d_y = fitted_beam_px
            tooltip += (
                f"\nBeam in the fitted image: about {d_x:.0f} × {d_y:.0f} pixels. "
                "Large images are shrunk for the fit."
            )
        color = None
        if key == "fit_error" and isinstance(value, (int, float)):
            color = fit_error_color(value, thresholds)
            if color == config.FIT_ERROR_COLORS[0]:  # a good fit: like the others
                color = None
        badge = bool(color)
        if key == "fps" and fps_limit:
            tooltip += f"\nLimited by {fps_limit}"
            if fps_limit.startswith("processing"):
                color, badge = LIMITED_FPS_COLOR, False
        if key == "quality":
            tooltip = quality_details or tooltip
            result.details.append(tooltip)
            quality.append((f"{short}: {value}", QUALITY_ISSUE_COLOR, False, tooltip))
            continue
        if key in dimmed:
            color, badge = DIMMED_COLOR, False
        # the summary hover text is about the beam: no frame rates
        if key not in BOTTOM_RATE_READOUTS:
            result.details.append(tooltip)
        is_fit = key in fit_keys
        text = f"{short}: {reading}"
        if is_fit:
            if before not in fit_keys:
                heading = ("Fit:", None, False, "Gaussian fit")
                _add_segment(result, heading, is_fit=True, is_rate=False)
            shared = after in fit_keys and values[after][2] == unit
            text = _fit_text(short, displayed or "--", "" if shared else unit)
            text = (" · " if before in fit_keys else " ") + text
        _add_segment(
            result,
            (text, color, badge, tooltip),
            is_fit=is_fit,
            is_rate=key in BOTTOM_RATE_READOUTS,
        )
    result.fit += quality
    return result


class BottomReadoutLabel(QLabel):
    """The readout text: fit and quality on the left, the others right-aligned.

    Hovering a readout shows its own hover text. Dragging selects text and a double
    click selects a number; the readouts stand still while something is selected.
    """

    quality_clicked = Signal()

    def __init__(self):
        super().__init__()
        self.fit_segments: list[Segment] = []
        self.general_segments: list[Segment] = []
        self._hover_areas: list[tuple[QRect, str]] = []  # filled while painting
        #: (left, shown text, its start in ``text()``) of each readout, likewise
        self._text_areas: list[tuple[int, str, int]] = []
        self._slots: dict[str, _Slot] = {}
        self._selection = (0, 0)  # where it began and its end, in ``text()``
        self._pressed_at: QPoint | None = None
        self._waiting: tuple[list[Segment], list[Segment]] | None = None
        self._release_timer = QTimer(self)
        self._release_timer.setSingleShot(True)
        self._release_timer.timeout.connect(self.clear_selection)
        self.setCursor(Qt.CursorShape.IBeamCursor)
        self.setContentsMargins(_GROUP_PAD, 0, _GROUP_PAD, 0)  # for the boxes

    def set_segments(self, fit: list[Segment], general: list[Segment]) -> None:
        """Show these readouts, or once the selection is gone."""
        if self._pressed_at is not None or self.selected_text():
            self._waiting = fit, general
            return
        self._waiting = None
        self.fit_segments, self.general_segments = fit, general
        self._update_slots()
        self.setText(_joined(fit + general))
        self.update()

    def selected_text(self) -> str:
        start, end = sorted(self._selection)
        return self.text()[start:end]

    def clear_selection(self) -> None:
        """Deselect and show the latest values."""
        self._release_timer.stop()
        self._pressed_at = None
        self._selection = (0, 0)
        if self._waiting is not None:
            self.set_segments(*self._waiting)
        self.update()

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        menu = QMenu(self)
        if selected := self.selected_text():
            menu.addAction("Copy", lambda: QApplication.clipboard().setText(selected))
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

    def changeEvent(self, event: QEvent) -> None:
        if event.type() == QEvent.Type.FontChange:
            self._slots.clear()
        super().changeEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        self.clear_selection()
        self._pressed_at = event.position().toPoint()
        index = self._index_at(self._pressed_at.x())
        self._selection = (index, index)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._pressed_at is None:
            super().mouseMoveEvent(event)
            return
        position = event.position().toPoint()
        moved = (position - self._pressed_at).manhattanLength()
        if self.selected_text() or moved >= QApplication.startDragDistance():
            self._select(self._selection[0], self._index_at(position.x()))

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        index = self._index_at(event.position().toPoint().x())
        for match in _NUMBER_OR_WORD.finditer(self.text()):
            if match.start() <= index <= match.end():
                self._select(*match.span())
                break

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            super().mouseReleaseEvent(event)
            return
        self._pressed_at = None
        if self.selected_text():
            self._release_timer.start(round(HOLD_SELECTION_S * 1000))
            return
        self.clear_selection()
        if self.tooltip_at(event.position().toPoint()).startswith(QUALITY_TITLE):
            self.quality_clicked.emit()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.matches(QKeySequence.StandardKey.Copy) and self.selected_text():
            QApplication.clipboard().setText(self.selected_text())
        elif event.key() == Qt.Key.Key_Escape and self.selected_text():
            self.clear_selection()
        else:
            super().keyPressEvent(event)

    def focusOutEvent(self, event: QFocusEvent) -> None:
        if event.reason() != Qt.FocusReason.PopupFocusReason:  # its own menu
            self.clear_selection()
        super().focusOutEvent(event)

    def tooltip_at(self, position: QPoint) -> str:
        """Hover text of the readout at ``position``; '' between readouts."""
        return next(
            (text for rect, text in self._hover_areas if rect.contains(position)), ""
        )

    def segment_width(self, segments: list[Segment]) -> int:
        advance = self.fontMetrics().horizontalAdvance
        return sum(
            advance(text) + 4 * badge for text, _, badge, _ in segments
        ) + _separators(segments) * advance(READOUT_SEPARATOR)

    def shorten_quality(self, segments: list[Segment], excess: int) -> list[Segment]:
        """``segments`` with the quality readout about ``excess`` px shorter.

        Its name always stays; the hover text has everything.
        """
        metrics = self.fontMetrics()
        result = []
        for text, color, badge, tooltip in segments:
            if _segment_name(text) == QUALITY_NAME:
                shortest = metrics.horizontalAdvance(f"{QUALITY_NAME}: …")
                width = max(shortest, metrics.horizontalAdvance(text) - excess)
                text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, width)
            result.append((text, color, badge, tooltip))
        return result

    def paintEvent(self, event: QPaintEvent) -> None:
        rect = self.contentsRect()
        self._hover_areas = []
        self._text_areas = []
        fit_total = self._slots_width(self.fit_segments)
        general_total = self._slots_width(self.general_segments)
        if fit_total + 8 + general_total > rect.width():  # no room to spare
            self._slots.clear()
            fit_total = self.segment_width(self.fit_segments)
            general_total = self.segment_width(self.general_segments)
        with QPainter(self) as painter:
            fit_width = min(rect.width(), fit_total)
            fit_rect = QRectF(
                rect.left(), rect.top(), fit_width, rect.height()
            ).toRect()
            self._paint_segments(painter, self.fit_segments, fit_rect, 0)
            left = rect.left() + fit_width + (8 if fit_width else 0)
            width = min(
                max(0, rect.right() + 1 - left),
                general_total,
            )
            general_rect = QRectF(
                rect.right() + 1 - width, rect.top(), width, rect.height()
            ).toRect()
            start = len(_joined(self.fit_segments))
            start += len(READOUT_SEPARATOR) if start else 0
            self._paint_segments(painter, self.general_segments, general_rect, start)

    def _paint_segments(
        self, painter: QPainter, segments: list[Segment], rect: QRect, start: int
    ) -> None:
        """Draw ``segments``; the first one begins at ``start`` in ``text()``."""
        metrics = self.fontMetrics()
        normal = self.palette().windowText().color()
        divider = QColor(normal)
        divider.setAlphaF(0.45)  # the bars group the readouts without competing
        x = rect.left()
        for index, (text, color, badge, tooltip) in enumerate(segments):
            if index and not text.startswith(" "):
                start += len(READOUT_SEPARATOR)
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
            if (count := _group_length(segments, index)) > 1:
                self._paint_group_box(painter, segments[index : index + count], x, rect)
            slot = self._slots.get(_segment_name(text))
            full_length = len(text)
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
            text_left = x + (2 if badge else 0)
            self._text_areas.append((text_left, text, start))
            self._paint_selection(painter, text, text_left, rect, start)
            start += full_length
            full_width = width + (4 if badge else 0)
            self._hover_areas.append(
                (QRect(x, rect.top(), full_width, rect.height()), tooltip)
            )
            x += max(full_width, slot.width if slot is not None else 0)

    def _paint_group_box(
        self, painter: QPainter, group: list[Segment], x: int, rect: QRect
    ) -> None:
        """A box behind the values of "Fit:" or "ROI:", darker behind that heading."""
        width = min(self._slots_width(group), rect.right() + 1 - x)
        box = QRectF(
            x - _GROUP_PAD, rect.top() + 1, width + 2 * _GROUP_PAD, rect.height() - 2
        )
        heading = QRectF(box)
        heading.setWidth(
            _GROUP_PAD + self.fontMetrics().horizontalAdvance(group[0][0] + " ") - 1
        )
        fill = self.palette().windowText().color()
        outline = QPainterPath()
        outline.addRoundedRect(box, 4, 4)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill.setAlphaF(0.1)
        painter.fillPath(outline, fill)
        fill.setAlphaF(0.2)
        painter.setClipPath(outline)
        painter.fillRect(heading, fill)
        painter.restore()

    def _paint_selection(
        self, painter: QPainter, text: str, left: int, rect: QRect, start: int
    ) -> None:
        """Draw the selected part of one readout again, highlighted."""
        first, last = (
            min(max(index - start, 0), len(text)) for index in sorted(self._selection)
        )
        if first == last:
            return
        advance = self.fontMetrics().horizontalAdvance
        begin, end = left + advance(text[:first]), left + advance(text[:last])
        area = QRect(begin, rect.top(), end - begin, rect.height())
        palette = self.palette()
        painter.save()
        painter.setClipRect(area)
        painter.fillRect(area, palette.highlight())
        painter.setPen(palette.highlightedText().color())
        # the whole text again: each letter stays exactly where it was
        painter.drawText(
            QRect(left, rect.top(), advance(text) + 1, rect.height()),
            Qt.AlignmentFlag.AlignVCenter,
            text,
        )
        painter.restore()

    def _select(self, start: int, end: int) -> None:
        self._selection = (start, end)
        self.setFocus(Qt.FocusReason.MouseFocusReason)  # for Ctrl+C
        self.update()

    def _index_at(self, x: int) -> int:
        """The position in ``text()`` nearest to ``x``."""
        advance = self.fontMetrics().horizontalAdvance
        positions = (
            (abs(left + advance(text[:index]) - x), start + index)
            for left, text, start in self._text_areas
            for index in range(len(text) + 1)
        )
        return min(positions, default=(0, 0))[1]

    def _update_slots(self) -> None:
        now = time.monotonic()
        segments = self.fit_segments + self.general_segments
        self._slots = {
            _segment_name(segment[0]): self._slots.get(
                _segment_name(segment[0]), _Slot(since=now)
            )
            for segment in segments
        }
        for segment in segments:
            slot = self._slots[_segment_name(segment[0])]
            slot.update(self.segment_width([segment]), now)

    def _slots_width(self, segments: list[Segment]) -> int:
        """Like `segment_width` with the widths that the readouts keep."""
        if not self._slots:
            return self.segment_width(segments)
        separator = self.fontMetrics().horizontalAdvance(READOUT_SEPARATOR)
        widths = [
            max(self.segment_width([s]), slot.width if slot is not None else 0)
            for s in segments
            for slot in [self._slots.get(_segment_name(s[0]))]
        ]
        return sum(widths) + _separators(segments) * separator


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

_NUMBER_OR_WORD = re.compile(r"[-−+]?\d+(?:\.\d+)?(?:e[-+]?\d+)?|[^\W\d]+")


@dataclass
class _Slot:
    """Room for one readout: changing digits must not move its neighbors."""

    since: float  # time.monotonic() of the last shrinking
    width: int = 0
    widest: int = 0  # since then

    def update(self, width: int, now: float) -> None:
        self.widest = max(self.widest, width)
        self.width = max(self.width, width)
        if now - self.since >= KEEP_WIDTH_S:
            self.width, self.widest, self.since = self.widest, width, now


#: room left and right of the text in the box of a group [px]
_GROUP_PAD = 4


def _group_length(segments: list[Segment], index: int) -> int:
    """How many segments the group that starts at ``index`` has; 1: no group."""
    if segments[index][0].startswith(" "):
        return 1  # inside a group
    followers = takewhile(lambda s: s[0].startswith(" "), segments[index + 1 :])
    return 1 + sum(1 for _ in followers)


def _joined(segments: list[Segment]) -> str:
    text = ""
    for part, *_ in segments:
        text += part if not text or part.startswith(" ") else READOUT_SEPARATOR + part
    return text


def _separators(segments: list[Segment]) -> int:
    """How many `READOUT_SEPARATOR` stand between ``segments``."""
    return sum(not text.startswith(" ") for text, *_ in segments[1:])


def _segment_name(text: str) -> str:
    return text.partition(":")[0]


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


def _roi_signal_segments(values: dict[str, Readout], keys: list[str]) -> list[Segment]:
    """Several ROI signals: "ROI: max: 80.1 · mean: 20.3 [%] · sum: 3 k%"."""
    result: list[Segment] = [("ROI:", None, False, "Signal in the ROI")]
    for key, after in zip(keys, [*keys[1:], ""]):
        short, value, unit = values[key]
        displayed = _displayed(key, value)
        text = f"{short.removeprefix('ROI ')}: {displayed}"
        tooltip = f"{BOTTOM_READOUTS[key]}: {displayed} {unit}"
        if key == "roi_sum":
            text += f" {unit}"
            tooltip += f"\n{config.ROI_SUM_UNIT_TOOLTIP}"
        elif not after or values[after][2] != unit:
            text += f" [{unit}]"
        lead = " " if key == keys[0] else " · "
        result.append((lead + text, None, False, tooltip))
    return result


def _fit_text(name: str, value: str, unit: str) -> str:
    """A fit value with its unit; ``unit`` "" for one that the next value shows."""
    if unit in ("px", "µm"):
        unit = f" [{unit}]"
    elif unit == "%":
        unit = " %"
    return f"{name}: {value}{unit}"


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
