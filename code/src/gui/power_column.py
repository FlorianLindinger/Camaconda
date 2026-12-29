"""The signal column left of the image: the brightest pixel's signal as bar and number."""

from collections.abc import Callable, Sequence
from math import log1p

import numpy as np
from pyapp.DONT_CHANGE.toolkit.level_bar import ColoredProgressBar
from pyapp.DONT_CHANGE.toolkit.live_label import LiveLabel
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import (
    QColor,
    QContextMenuEvent,
    QFont,
    QImage,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPalette,
    QPolygon,
    QRegion,
)
from PySide6.QtWidgets import (
    QBoxLayout,
    QLabel,
    QMenu,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)
from src import config
from src.analysis.processing import (
    PowerScale,
    colormap_indices,
    colormap_lut,
    linearize_two_photon,
    log_color_levels,
)
from src.core.state import Status
from src.gui.bottom_bar import clipped_text


class PowerColumn(QWidget):
    """Signal bar with its value and statistics marks.

    Double click or right click resets the peak line (``on_reset_peak``).
    """

    def __init__(self, on_reset_peak: Callable[[], object]) -> None:
        super().__init__()
        self._on_reset_peak = on_reset_peak
        self._fill_key: tuple[object, ...] | None = None
        self.bar = ColoredProgressBar(min_val=0.0, max_val=100.0, label=False)
        self.bar.progress.setOrientation(Qt.Orientation.Vertical)
        self.bar.progress.set_tick_overlay(True, tick_count=11)
        self.bar.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        # the value shows the real number, also above 100 %; the bar stops at the top
        self.value_label = LiveLabel("--")
        font = QFont(self.value_label.font())
        font.setBold(True)
        font.setPointSize(15)
        self.value_label.setFont(font)
        self.value_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed
        )
        unit = QLabel("[%]")  # the number above has no unit: it stays large
        # left-aligned where the bar starts; the column is only as wide as it needs
        bar_layout = self.bar.layout()
        assert isinstance(bar_layout, QBoxLayout)  # made by ColoredProgressBar
        bar_margin = 4  # beside the bar: more would only take width from the image
        margins = bar_layout.contentsMargins()
        bar_layout.setContentsMargins(
            bar_margin, margins.top(), bar_margin, margins.bottom()
        )
        # in the bar's own layout: exactly as high as the bar
        self.histogram = _LevelHistogram(
            round(1.5 * self.bar.progress.sizeHint().width()),
            self.bar.progress.paint_colors,
        )
        self.histogram.hide()
        bar_layout.setSpacing(2)
        bar_layout.insertWidget(0, self.histogram)
        for label in (self.value_label, unit):
            label.setAlignment(
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            )
            label.setIndent(bar_margin)
        value_width = bar_margin + self.value_label.fontMetrics().horizontalAdvance(
            "99.9"
        )
        self._minimum_width = value_width + 2
        self._fit_width()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        layout.addWidget(self.value_label)
        layout.addWidget(unit)
        layout.addWidget(self.bar, 1)

    def set_histogram_shown(self, shown: bool) -> None:
        """Show or hide the histogram left of the bar."""
        self.histogram.setVisible(shown)
        self._fit_width()

    def show_value(self, percent: float | None) -> None:
        """The brightest pixel's signal [%]; None clears the bar and shows "--"."""
        self.bar.set(0.0 if percent is None else percent)
        if percent is None:
            text = "--"
        else:  # no decimal from 100 on: it would make the column wider
            text = f"{percent:.1f}" if percent < 99.95 else f"{percent:.0f}"
        self.value_label.setText(text)

    def show_statistics(self, status: Status, notes: list[str]) -> None:
        """Marks for the ROI statistics and the peak hold, and the tooltip.

        Parameters
        ----------
        status
            The latest numbers.
        notes
            Lines about the draggable arrows, shown in the tooltip.
        """
        roi_range = status.roi_power_range_percent or status.roi_range_percent
        markers = (
            (
                roi_range[0] if roi_range is not None else None,
                _MIN_COLOR,
                "Blue · minimum",
            ),
            (status.low_percent, _LOW_COLOR, "Cyan · 5th percentile"),
            (status.median_percent, _MEDIAN_COLOR, "Pink · median"),
            (status.mean_percent, _MEAN_COLOR, "Violet · mean"),
            (status.high_percent, _HIGH_COLOR, "Yellow · 95th percentile"),
            (status.peak_hold_percent, _PEAK_COLOR, "Red “MAX” · highest since reset"),
        )
        bar_markers: list[tuple[float, str] | tuple[float, str, str]] = [
            (value, color) for value, color, _ in markers[:-1] if value is not None
        ]
        if status.peak_hold_percent is not None:
            # labelled, thicker line: the only marker that holds its value over time
            label = f"MAX\n{status.peak_hold_percent:.0f}"
            bar_markers.append((status.peak_hold_percent, _PEAK_COLOR, label))
        contour_colors = dict(config.BEAM_CONTOURS)
        for fraction, value in status.contour_percents:
            color = QColor(*contour_colors[fraction]).name()
            bar_markers.append((value, color, config.CONTOUR_LABELS[fraction]))
        self.bar.set_markers(bar_markers)
        self.histogram.set_counts(status.histogram or ())
        text = [
            "Brightest pixel. Double click, right click or Ctrl+P resets the peak.",
            "Power is a percentage of the configured camera range, not optical power in watts.",
            *notes,
        ]
        if status.max_percent is not None:
            text[0] = (
                f"Brightest pixel in the full camera frame: {status.max_percent:.1f} %"
            )
            clipped = clipped_text(status)
            if clipped is not None:
                text.insert(1, f"Clipped pixels (at or above 100 %): {clipped}")
            text.append(
                "The thick red MAX line holds the highest bar value since the last "
                "reset. The thin lines use averaged ROI pixels "
                "(full image in the Full region mode)."
            )
            text.extend(
                f"{label}: {value:.1f} %"
                for value, _, label in markers
                if value is not None
            )
            text.extend(
                f"Beam contour at {config.CONTOUR_LABELS[fraction]} of the peak, "
                f"in its color in the image: {value:.1f} %"
                for fraction, value in status.contour_percents
            )
            text.append("Double click, right click or Ctrl+P resets the peak.")
        self.setToolTip("\n".join(text))

    def show_fill_colors(self, status: Status, enabled: bool) -> None:
        """Fill the bar with the image's color map (``enabled``) or one color."""
        progress = self.bar.progress
        rows = max(2, progress.height() - 2)
        key = None
        if enabled and status.colormap_limits_percent is not None:
            key = (
                status.colormap_name,
                status.colormap_limits_percent,
                status.colormap_log,
                status.two_photon_corrected,
                rows,
            )
        if key == self._fill_key:
            return
        self._fill_key = key
        self.histogram.update()  # takes the bar's colors
        if key is None or status.colormap_limits_percent is None:
            progress.set_fill_image(None)
            return
        low, high = status.colormap_limits_percent
        signal = np.linspace(100, 0, rows, dtype=np.float32)
        if status.two_photon_corrected:
            signal = linearize_two_photon(signal, PowerScale(0, 100))
        levels = np.clip((signal - low) * (255 / (high - low)), 0, 255)
        if status.colormap_log:
            log_color_levels(levels)
        indices = colormap_indices(levels, status.colormap_name)
        rgb = colormap_lut(status.colormap_name)[indices, 0, :]
        progress.set_fill_image(
            QImage(rgb.tobytes(), 1, rows, 3, QImage.Format.Format_RGB888).copy()
        )

    def _fit_width(self) -> None:
        layout = self.bar.layout()
        if layout is not None:
            layout.activate()  # its size hint with or without the histogram
        self.setFixedWidth(max(self.bar.sizeHint().width(), self._minimum_width))

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        self._on_reset_peak()
        event.accept()

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        menu = QMenu(self)
        reset = menu.addAction("Reset peak line (Ctrl+P)")
        if menu.exec(event.globalPos()) is reset:
            self._on_reset_peak()


# --- Private helpers ---


class _LevelHistogram(QWidget):
    """Pixels per signal level, growing to the left from the power bar beside it."""

    def __init__(
        self, width: int, paint_colors: Callable[[QPainter, QRect], None]
    ) -> None:
        super().__init__()
        self._counts: tuple[int, ...] = ()
        self._paint_colors = paint_colors
        self.setFixedWidth(width)
        self.setToolTip(
            "Number of pixels at each level of the power bar, in the analyzed region "
            "(a sample of large images). Logarithmic: the background would otherwise "
            "hide the beam."
        )

    def set_counts(self, counts: Sequence[int]) -> None:
        counts = tuple(counts)
        if counts != self._counts:
            self._counts = counts
            self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        most = max(self._counts, default=0)
        if not most:
            return
        area = self.rect().adjusted(0, 1, 0, -1)  # inside the bar's frame
        per_level = area.height() / len(self._counts)
        right, bottom = area.right() + 1, area.bottom() + 1
        outline = [QPoint(right, bottom)]  # steps from the lowest level up
        for level, count in enumerate(self._counts):
            length = round(area.width() * log1p(count) / log1p(most))
            if count:
                length = max(1, length)
            outline += [
                QPoint(right - length, bottom - round(edge * per_level))
                for edge in (level, level + 1)
            ]
        outline.append(QPoint(right, area.top()))
        shape = QRegion(QPolygon(outline))
        # a gray edge, as the lowest colors can be as dark as the window
        edge = self.palette().color(QPalette.ColorRole.WindowText)
        edge.setAlpha(130)
        painter = QPainter(self)
        painter.setClipRegion(shape)
        painter.fillRect(area, edge)
        painter.setClipRegion(shape.translated(1, 0))
        self._paint_colors(painter, area)


_MEDIAN_COLOR = config.STATISTIC_COLORS["median"]
_MIN_COLOR = config.STATISTIC_COLORS["min"]
_LOW_COLOR = config.STATISTIC_COLORS["low"]
_MEAN_COLOR = config.STATISTIC_COLORS["mean"]
_HIGH_COLOR = config.STATISTIC_COLORS["high"]
_PEAK_COLOR = config.STATISTIC_COLORS["peak"]
