"""The signal column left of the image: the brightest pixel's signal as bar and number."""

from collections.abc import Callable

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QContextMenuEvent, QFont, QImage, QMouseEvent
from PySide6.QtWidgets import QLabel, QMenu, QSizePolicy, QVBoxLayout, QWidget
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
from src.gui.qt_helpers import ColoredProgressBar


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
        self.value_label = QLabel("--")
        font = QFont(self.value_label.font())
        font.setBold(True)
        font.setPointSize(15)
        self.value_label.setFont(font)
        self.value_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed
        )
        unit = QLabel("[%]")  # the number above has no unit: it stays large
        # left-aligned where the bar starts; the column is only as wide as it needs
        bar_margin = self.bar.contentsMargins().left()
        bar_layout = self.bar.layout()
        if bar_layout is not None:
            bar_margin += bar_layout.contentsMargins().left()
        for label in (self.value_label, unit):
            label.setAlignment(
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            )
            label.setIndent(bar_margin)
        value_width = bar_margin + self.value_label.fontMetrics().horizontalAdvance(
            "100.0"
        )
        self.setFixedWidth(max(self.bar.sizeHint().width(), value_width + 2))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        layout.addWidget(self.value_label)
        layout.addWidget(unit)
        layout.addWidget(self.bar, 1)

    def show_value(self, percent: float | None) -> None:
        """The brightest pixel's signal [%]; None clears the bar and shows "--"."""
        self.bar.set(0.0 if percent is None else percent)
        self.value_label.setText("--" if percent is None else f"{percent:.1f}")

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
            (status.median_percent, _MEDIAN_COLOR, "White · median"),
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
        self.bar.set_markers(bar_markers)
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

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        self._on_reset_peak()
        event.accept()

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        menu = QMenu(self)
        reset = menu.addAction("Reset peak line (Ctrl+P)")
        if menu.exec(event.globalPos()) is reset:
            self._on_reset_peak()


# --- Private helpers ---

_MEDIAN_COLOR = config.STATISTIC_COLORS["median"]
_MIN_COLOR = config.STATISTIC_COLORS["min"]
_LOW_COLOR = config.STATISTIC_COLORS["low"]
_MEAN_COLOR = config.STATISTIC_COLORS["mean"]
_HIGH_COLOR = config.STATISTIC_COLORS["high"]
_PEAK_COLOR = config.STATISTIC_COLORS["peak"]
