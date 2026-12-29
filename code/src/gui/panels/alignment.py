"""Alignment tab: how far the beam is from a target position, readable from afar."""

import math
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from pyapp.DONT_CHANGE.toolkit.buttons import Button
from pyapp.DONT_CHANGE.toolkit.choices import Dropdown
from pyapp.DONT_CHANGE.toolkit.number_fields import FloatSelector
from pyapp.DONT_CHANGE.toolkit.toolbar import ScrollingRow
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QContextMenuEvent,
    QFont,
    QFontMetricsF,
    QHideEvent,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPolygonF,
    QShowEvent,
)
from PySide6.QtWidgets import QApplication, QMenu, QVBoxLayout, QWidget
from src.core.state import MetricSample, Settings, SharedData
from src.gui.panels.empty_hint import EmptyHint

#: x, y in image pixels, counted from the left and from the bottom row
Position = tuple[float, float]
#: name of a beam position: start of its keys in a metrics sample
POSITIONS = {
    "Power centroid": "centroid",
    "Gaussian fit center": "fit",
    "Brightest pixel": "peak",
}
TRAIL_POINTS = 200  # about 10 s
STALE_AFTER_S = 2.0  # older positions are not shown: the camera stopped


@dataclass(frozen=True)
class AlignmentState:
    """What an `AlignmentView` draws."""

    beam: Position | None = None
    target: Position | None = None
    tolerance_px: float = 0.0
    trail: tuple[Position, ...] = ()
    scale: float = 1.0  # shown units per pixel
    unit: str = "px"

    @property
    def offset(self) -> Position | None:
        """Beam minus target [px]."""
        if self.beam is None or self.target is None:
            return None
        return self.beam[0] - self.target[0], self.beam[1] - self.target[1]

    @property
    def aligned(self) -> bool:
        offset = self.offset
        return offset is not None and math.hypot(*offset) <= self.tolerance_px


class AlignmentView(QWidget):
    """Target, tolerance circle, beam, its recent path and the distance in numbers.

    Parameters
    ----------
    on_close
        For a full screen copy: called by Esc or a double click.
    """

    def __init__(self, on_close: Callable[[], object] | None = None) -> None:
        super().__init__()
        self.state = AlignmentState()
        self._on_close = on_close
        self._radius_px = 0.0  # shown around the target
        self.setMinimumSize(160, 160)

    def show_state(self, state: AlignmentState) -> None:
        if state != self.state:
            self.state = state
            self.update()

    def lines(self) -> list[str]:
        """The numbers as shown."""
        state = self.state
        offset = state.offset
        if state.beam is None:
            return ["No beam position"]
        if offset is None:
            return ["No target"]
        dx, dy = (value * state.scale for value in offset)
        return [
            f"Δx {_signed(dx)} {state.unit}",
            f"Δy {_signed(dy)} {state.unit}",
            f"r {_number(math.hypot(dx, dy))} {state.unit}",
        ]

    def paintEvent(self, event: QPaintEvent) -> None:
        state = self.state
        color = QColor("#30a46c" if state.aligned else "#f5a524")
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.fillRect(self.rect(), QColor("#101418"))
            area, text_area = self._areas()
            if state.target is None:  # no map: the text gets its place too
                text_area = QRectF(self.rect()).adjusted(12, 8, -12, -8)
            else:
                painter.save()
                painter.setClipRect(area)
                self._draw_map(painter, area, state.target, color)
                painter.restore()
            self._draw_text(painter, text_area, color)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self._on_close is not None and event.key() == Qt.Key.Key_Escape:
            self._on_close()
            return
        super().keyPressEvent(event)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        text = "\n".join(self.lines())  # as they were at the click
        menu = QMenu(self)
        menu.addAction("Copy values", lambda: QApplication.clipboard().setText(text))
        menu.exec(event.globalPos())

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if self._on_close is not None:
            self._on_close()

    def _areas(self) -> tuple[QRectF, QRectF]:
        """Rectangles of the map and of the numbers (beside or below it)."""
        width, height = float(self.width()), float(self.height())
        if width > 1.2 * height:
            split = min(height, 0.55 * width)
            text = QRectF(split, 0, width - split, height)
            return QRectF(0, 0, split, height), text.adjusted(12, 8, -12, -8)
        split = 0.7 * height
        text = QRectF(0, split, width, height - split)
        return QRectF(0, 0, width, split), text.adjusted(12, 4, -12, -8)

    def _draw_map(
        self, painter: QPainter, area: QRectF, target: Position, color: QColor
    ) -> None:
        state = self.state
        offset = state.offset
        distance = math.hypot(*offset) if offset is not None else 0.0
        needed = max(1.25 * distance, 2 * state.tolerance_px, 1.0)
        # zooms only when needed: a scale that follows every move hides the movement
        if not needed <= self._radius_px <= 6 * needed:
            self._radius_px = _round_up(needed * state.scale) / state.scale
        zoom = 0.46 * min(area.width(), area.height()) / self._radius_px
        center = area.center()

        def on_screen(position: Position) -> QPointF:
            x, y = position[0] - target[0], position[1] - target[1]
            return center + QPointF(zoom * x, -zoom * y)

        painter.setPen(QPen(QColor(255, 255, 255, 60), 1))
        painter.drawLine(
            QPointF(area.left(), center.y()), QPointF(area.right(), center.y())
        )
        painter.drawLine(
            QPointF(center.x(), area.top()), QPointF(center.x(), area.bottom())
        )
        ring = zoom * self._radius_px
        painter.drawEllipse(center, ring, ring)
        painter.setPen(QColor(255, 255, 255, 150))
        painter.drawText(
            QPointF(center.x() + 4, center.y() - ring + 16),
            f"{self._radius_px * state.scale:g} {state.unit}",
        )
        tolerance = zoom * state.tolerance_px
        painter.setPen(QPen(QColor("#30a46c"), 2))
        painter.setBrush(QColor(48, 164, 108, 50))
        painter.drawEllipse(center, tolerance, tolerance)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if len(state.trail) > 1:
            painter.setPen(QPen(QColor(120, 190, 255, 150), 1.5))
            painter.drawPolyline(QPolygonF([on_screen(p) for p in state.trail]))
        if state.beam is None:
            return
        beam = on_screen(state.beam)
        size = max(5.0, 0.018 * min(area.width(), area.height()))
        if not state.aligned:
            _draw_arrow(painter, beam, center, size, color)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#ffffff"))
        painter.drawEllipse(beam, size, size)

    def _draw_text(self, painter: QPainter, area: QRectF, color: QColor) -> None:
        lines = self.lines()
        font = QFont(self.font())
        font.setBold(True)
        font.setPixelSize(100)
        metrics = QFontMetricsF(font)
        # a fixed sample: the size must not change with the digits
        widest = max(
            metrics.horizontalAdvance(text)
            for text in (f"Δx −0000 {self.state.unit}", *lines)
        )
        size = min(area.width() / widest, area.height() / (3 * metrics.height()))
        font.setPixelSize(max(8, int(100 * size)))
        painter.setFont(font)
        painter.setPen(color)
        painter.drawText(
            area,
            Qt.AlignmentFlag.AlignVCenter
            | (
                Qt.AlignmentFlag.AlignHCenter
                if self.state.target is None
                else Qt.AlignmentFlag.AlignLeft
            ),
            "\n".join(lines),
        )


class AlignmentPanel(QWidget):
    """The tab: an `AlignmentView` with the choice of target and beam position.

    Parameters
    ----------
    settings, shared
        Source of the pixel size and of the measured beam positions.
    load_target, save_target
        The target remembered for the present camera and image orientation.
    target_scope
        Its result changes when another remembered target applies.
    marker_position
        Position of the X marker.
    on_source_change
        Called when another beam position is chosen (the fit may have to run).
    """

    def __init__(
        self,
        settings: Settings,
        shared: SharedData,
        *,
        load_target: Callable[[], Position | None],
        save_target: Callable[[Position], object],
        target_scope: Callable[[], object],
        marker_position: Callable[[], Position],
        on_source_change: Callable[[], object],
    ) -> None:
        super().__init__()
        self._settings = settings
        self._shared = shared
        self._load_target = load_target
        self._save_target = save_target
        self._target_scope = target_scope
        self._on_source_change = on_source_change
        self._scope: object = None
        self._target: Position | None = None
        self._trail: deque[Position] = deque(maxlen=TRAIL_POINTS)
        self._last_measured: float | None = None
        self.view = AlignmentView()
        self.full_screen_view: AlignmentView | None = None
        self.source_dropdown = Dropdown(list(POSITIONS), self._change_source)
        self.source_dropdown.widget.setMinimumContentsLength(18)
        self.source_dropdown.setObjectName("alignment_position")
        self.source_dropdown.setToolTip("The beam position to align")
        self.beam_button = Button(
            self._set_to_beam,
            "Target = Beam",
            tooltip="Make the present beam position the target. It is remembered for "
            "this camera and image orientation.",
        )
        self.marker_button = Button(
            lambda: self.set_target(marker_position()),
            "Target = X",
            tooltip="Make the position of the X marker the target",
        )
        self.tolerance_selector = FloatSelector(
            None, start_value=10.0, min_float=0.0, max_float=1e6, step=1, decimals=2,
            label="Tolerance [µm]", compact=True,
        )  # fmt: skip
        self.tolerance_selector.setObjectName("alignment_tolerance")
        self.tolerance_selector.setToolTip(
            "Radius around the target where the display turns green"
        )
        self.full_screen_button = Button(
            self.show_full_screen,
            "Full Screen",
            tooltip="Show it on the whole screen; Esc or a double click ends it",
        )
        self.use_beam_button = Button(
            self._set_to_beam,
            "Use current beam position",
            tooltip="The same as Target = Beam. Needs a measured beam position.",
        )
        self.hint = EmptyHint(
            "Set the position the beam should reach.", self.use_beam_button
        )
        controls = ScrollingRow()
        controls.addWidget(self.source_dropdown)
        controls.addWidget(self.beam_button)
        for control in (
            self.marker_button,
            self.tolerance_selector,
            self.full_screen_button,
        ):
            controls.addWidget(control, optional=True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(controls)
        layout.addWidget(self.view, 1)
        layout.addWidget(self.hint, 1)
        self.view.hide()  # until there is a target
        self._timer = QTimer(self, interval=50)
        self._timer.timeout.connect(self.refresh)

    @property
    def uses_fit(self) -> bool:
        return POSITIONS[self.source_dropdown.get()] == "fit"

    def set_target(self, target: Position) -> None:
        """Align to ``target`` from now on and remember it."""
        self._scope = self._target_scope()
        self._target = target
        self._save_target(target)
        self.refresh()

    def refresh(self) -> None:
        """Show the latest measured position."""
        scope = self._target_scope()
        if scope != self._scope:
            self._scope = scope
            self._target = self._load_target()
            self._trail.clear()
        beam = self._beam_position()
        pixel = self._settings.pixel_size_um
        unit = "µm" if pixel else "px"
        label = self.tolerance_selector.label
        if label is not None and label.text() != f"Tolerance [{unit}]":
            label.setText(f"Tolerance [{unit}]")
        scale = pixel or 1.0
        state = AlignmentState(
            beam,
            self._target,
            self.tolerance_selector.get() / scale,
            tuple(self._trail),
            scale,
            unit,
        )
        self.beam_button.setEnabled(beam is not None)
        self.use_beam_button.setEnabled(beam is not None)
        self.hint.setVisible(self._target is None)
        self.view.setVisible(self._target is not None)
        self.view.show_state(state)
        if self.full_screen_view is not None:
            self.full_screen_view.show_state(state)

    def show_full_screen(self) -> None:
        """Show a second view on the whole screen of this window."""
        self.close_full_screen()
        view = self.full_screen_view = AlignmentView(self.close_full_screen)
        view.setWindowTitle("Alignment")
        view.setScreen(self.screen())
        view.show_state(self.view.state)
        view.showFullScreen()

    def close_full_screen(self) -> None:
        if self.full_screen_view is not None:
            self.full_screen_view.close()
            self.full_screen_view.deleteLater()
            self.full_screen_view = None

    def showEvent(self, event: QShowEvent) -> None:
        self._trail.clear()  # the time before is missing
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event: QHideEvent) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def _change_source(self, _name: str) -> None:
        self._trail.clear()
        self._on_source_change()

    def _set_to_beam(self) -> None:
        beam = self._beam_position()
        if beam is not None:
            self.set_target(beam)

    def _beam_position(self) -> Position | None:
        sample = self._shared.latest_metrics.get()
        if sample is None:
            self._trail.clear()
            return None
        measured = sample.get("measured_at", 0.0)
        # a still image from a file is measured only once
        if "file_frame" not in sample and time.time() - measured > STALE_AFTER_S:
            return None
        position = _position(sample, POSITIONS[self.source_dropdown.get()])
        if position is not None and measured != self._last_measured:
            self._last_measured = measured
            self._trail.append(position)
        return position


# --- Private helpers ---


def _position(sample: MetricSample, name: str) -> Position | None:
    x, y = sample.get(f"{name}_x_px"), sample.get(f"{name}_y_px")
    if x is None or y is None or not (math.isfinite(x) and math.isfinite(y)):
        return None
    return float(x), float(y)


def _round_up(value: float) -> float:
    """The next 1, 2 or 5 times a power of ten."""
    power = 10 ** math.floor(math.log10(value))
    return next(f * power for f in (1, 2, 5, 10) if f * power >= value * 0.999)


def _number(value: float) -> str:
    """Size of ``value`` with three digits, e.g. 0.12, 12.3 or 1234."""
    value = abs(value)
    return f"{value:.{0 if value >= 100 else 1 if value >= 10 else 2}f}"


def _signed(value: float) -> str:
    number = _number(value)
    return number if float(number) == 0 else f"{'−' if value < 0 else '+'}{number}"


def _draw_arrow(
    painter: QPainter, start: QPointF, end: QPointF, width: float, color: QColor
) -> None:
    """From the beam to the target: the way to move it."""
    along = end - start
    length = math.hypot(along.x(), along.y())
    if length < 1:
        return
    along /= length
    across = QPointF(-along.y(), along.x()) * width / 2
    head = min(4 * width, 0.6 * length)
    wide = across * head / width
    neck = end - along * head
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    painter.drawPolygon(
        QPolygonF(
            [
                start + across,
                neck + across,
                neck + wide,
                end,
                neck - wide,
                neck - across,
                start - across,
            ]
        )
    )
