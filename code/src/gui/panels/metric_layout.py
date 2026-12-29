"""Arranging the plots of the Metrics tab in columns."""

from collections.abc import Sequence
from itertools import combinations, pairwise

import numpy as np
from pyapp.DONT_CHANGE.toolkit.layouts import DockArea
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QPainter, QPaintEvent, QPalette
from PySide6.QtWidgets import QDockWidget, QWidget
from src.gui.panels.metric_names import METRIC_GROUPS


class ClippedTitle(QWidget):
    """Title bar that cuts a long title off at the right instead of shortening it.

    Its size hint doesn't depend on the title: a new title never moves the plots.
    """

    def __init__(self, dock: QDockWidget) -> None:
        super().__init__(dock)
        self._dock = dock
        dock.windowTitleChanged.connect(self.update)

    def sizeHint(self) -> QSize:
        return QSize(0, self.fontMetrics().height() + 4)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setPen(self.palette().color(QPalette.ColorRole.WindowText))
        painter.drawText(
            self.rect().adjusted(4, 0, 0, 0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            self._dock.windowTitle(),
        )


def plot_columns(count: int, aspect: float) -> int:
    """Columns for ``count`` plots in an area ``aspect`` (width / height) wide.

    Wide time traces get more room than tall plots. Columns of equal length win
    (three plots: one column of three, not two plus one tall plot) unless that is
    more than twice off the ideal number.
    """
    ideal = max(1.0, (count * aspect / 2.2) ** 0.5)
    even = [n for n in range(1, count + 1) if count % n == 0]
    best = min(even, key=lambda n: (abs(np.log(n / ideal)), n))
    if max(best / ideal, ideal / best) <= 2:
        return best
    return min(count, max(1, round(ideal)))


def column_breaks(keys: Sequence[str], columns: int) -> tuple[int, ...]:
    """Where to start the 2nd, 3rd, ... column: equal lengths, few groups torn apart."""
    group_of = {key: group for group in METRIC_GROUPS for key in group}

    def cost(breaks: tuple[int, ...]) -> tuple[int, int]:
        lengths = [b - a for a, b in pairwise((0, *breaks, len(keys)))]
        torn = sum(group_of[keys[i - 1]] == group_of[keys[i]] for i in breaks)
        return max(lengths) - min(lengths), torn

    return min(combinations(range(1, len(keys)), columns - 1), key=cost)


def tile_columns(area: DockArea, columns: list[list[QDockWidget]]) -> None:
    """Put the docks of each column below each other and the columns side by side."""
    for column in columns:
        for dock in column:
            area.removeDockWidget(dock)
    area.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, columns[0][0])
    for previous, current in pairwise(columns):
        area.splitDockWidget(previous[0], current[0], Qt.Orientation.Horizontal)
    for column in columns:
        for previous, current in pairwise(column):
            area.splitDockWidget(previous, current, Qt.Orientation.Vertical)
    for column in columns:
        for dock in column:
            dock.show()


def size_columns(
    area: DockArea, columns: list[list[QDockWidget]], *, first_tall: bool
) -> None:
    """Share the space evenly; ``first_tall``: one column, half of it for the first plot."""
    width, height = area.width(), area.height()
    tops = [group[0] for group in columns]
    if first_tall:
        area.resizeDocks(
            columns[0],
            [height // 2, height // 4, height // 4],
            Qt.Orientation.Vertical,
        )
    else:
        area.resizeDocks(
            tops, [width // len(tops)] * len(tops), Qt.Orientation.Horizontal
        )
        for group in columns:
            area.resizeDocks(
                group, [height // len(group)] * len(group), Qt.Orientation.Vertical
            )
