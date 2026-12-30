"""The base of all line plots, and panels that build their plots when first shown."""

from collections.abc import Callable, Iterable, Sequence

import numpy as np
import pyqtgraph as pg
from pyqtgraph.GraphicsScene.mouseEvents import MouseClickEvent
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QPainter, QPalette, QPen, QTransform, QWheelEvent
from PySide6.QtWidgets import QApplication, QMenu, QWidget

PLOT_HELP = (
    "Drag: move | right-click or double-click: plot menu with exact axis limits | "
    "the 'A' button: automatic limits"
)

#: dash patterns of the plots' lines, in line widths: a dash and the gap after it. The round
#: numbers of Qt's own styles leave half as much gap, because a dash's ends add one width.
DASHED = (5, 7)
DOTTED = (1, 3)

pg.setConfigOptions(antialias=False)


class LivePlot(pg.PlotWidget):
    """PlotWidget with theme colors and a menu accessible across the plot."""

    def __init__(self, title: str = "", x_label: str = "", y_label: str = "") -> None:
        # set first: PlotWidget.__init__ already applies the theme
        self._curve_colors: str | tuple[str, str] | None = None
        self._metric_curve: pg.PlotDataItem | None = None
        super().__init__(viewBox=_ManualRangeViewBox())
        self._metrics_controls = False
        item = self.plot_item
        # Keep axis ranges and export, omit pyqtgraph's extra data transforms.
        item.setMenuEnabled(False, enableViewBoxMenu=True)
        item.showGrid(x=True, y=True, alpha=0.3)
        if title:
            item.setTitle(title, size="9pt")
        if x_label:
            item.setLabel("bottom", x_label)
        if y_label:
            item.setLabel("left", y_label)
        scene = self.scene()
        assert isinstance(scene, pg.GraphicsScene)  # PlotWidget always uses one
        scene.sigMouseClicked.connect(self._on_click)
        self.apply_theme()

    @property
    def plot_item(self) -> pg.PlotItem:
        """The plot item made in ``__init__`` (pyqtgraph declares it optional)."""
        item = self.plotItem
        assert item is not None
        return item

    def apply_theme(self) -> None:
        palette = QApplication.palette()
        text = palette.color(QPalette.ColorRole.WindowText)
        self.setBackground(palette.color(QPalette.ColorRole.Base))
        item = self.plot_item
        for name in ("left", "right", "bottom"):
            axis = item.getAxis(name)
            axis.setPen(pg.mkPen(text))
            axis.setTextPen(pg.mkPen(text))
        item.titleLabel.setAttr("color", text.name())
        if self._metric_curve is not None:
            self._metric_curve.setPen(self._metric_pen())

    def set_curve_colors(self, colors: str | tuple[str, str]) -> None:
        """Recolor the metric curve (one color, or light and dark theme colors)."""
        self._curve_colors = colors
        if self._metric_curve is not None:
            self._metric_curve.setPen(self._metric_pen())

    def _add_metric_curve(self, colors: str | tuple[str, str]) -> pg.PlotDataItem:
        self._curve_colors = colors
        self._metric_curve = self._add_line(pen=self._metric_pen())
        return self._metric_curve

    def _add_line(self, **options: object) -> pg.PlotDataItem:
        """An empty curve, like ``plot`` makes one, that paints a wide pen fast."""
        item = self.plot([], [], **options)
        item.scene().removeItem(item.curve)
        item.curve = _FastCurve()
        item.curve.setParentItem(item)
        item.curve.sigClicked.connect(item.sigClicked)
        return item

    def _metric_pen(self) -> QPen:
        colors = self._curve_colors
        if colors is None or isinstance(colors, str):
            return pg.mkPen(colors, width=1.5)
        base = QApplication.palette().color(QPalette.ColorRole.Base)
        return pg.mkPen(colors[int(base.lightness() < 128)], width=2)

    def _on_click(self, event: MouseClickEvent) -> None:
        right_click = (
            event.button() == Qt.MouseButton.RightButton and not event.isAccepted()
        )
        double_click = event.button() == Qt.MouseButton.LeftButton and event.double()
        if right_click or double_click:
            event.accept()
            self.getViewBox().raiseContextMenu(event)

    def add_settings_menu(self, menu: QMenu) -> None:
        native_menu = self.getViewBox().getMenu(None)
        native_menu.insertMenu(native_menu.actions()[0], menu)

    def use_metrics_controls(self) -> None:
        self._metrics_controls = True
        view_box = self.getViewBox()
        if isinstance(view_box, _ManualRangeViewBox):
            view_box.steady_auto_y = True

    def set_signal_limits(
        self, x_bounds: tuple[float, float] | None, signals: Iterable[np.ndarray]
    ) -> None:
        limits: dict[str, float | None] = {}
        if x_bounds is not None:
            low, high = x_bounds
            if low == high:
                low, high = low - 0.5, high + 0.5
            limits.update(xMin=low, xMax=high, maxXRange=high - low)
        ranges = []
        for signal in signals:
            finite = signal[np.isfinite(signal)]
            if finite.size:
                ranges.append((float(finite.min()), float(finite.max())))
        if ranges:
            low = min(bounds[0] for bounds in ranges)
            high = max(bounds[1] for bounds in ranges)
            padding = max(0.05 * (high - low), 1e-6)
            if low == high:
                padding = max(padding, abs(low) * 0.05)
            low, high = low - padding, high + padding
            view_box = self.getViewBox()
            steady = getattr(view_box, "steady_auto_y", False)
            if view_box.autoRangeEnabled()[1]:
                view_box.typed_y_range = False
                if steady:  # room for the y range `_steady_range` keeps or picks
                    low, high = _steady_range(view_box.viewRange()[1], (low, high))
            elif not self._metrics_controls or getattr(
                view_box, "typed_y_range", False
            ):
                # a manual y range stays as set: the limits only grow to include it
                view_low, view_high = view_box.viewRange()[1]
                low, high = min(low, view_low), max(high, view_high)
            limits.update(yMin=low, yMax=high, maxYRange=high - low)
        elif self._metrics_controls:
            limits.update(yMin=None, yMax=None, maxYRange=None)
        self.setLimits(**limits)

    def show_values_right(self) -> None:
        """The y axis values on the right, beside the newest values of time plots."""
        item = self.plot_item
        item.showAxis("left", False)
        item.showAxis("right", True)
        item.getAxis("right").setStyle(showValues=True)

    def wheelEvent(self, ev: QWheelEvent) -> None:
        # no zoom: the wheel scrolls the page around the plot (touchpads look like
        # wheels on some laptops); the axis limits are in the plot menu
        ev.ignore()


class LazyPlotPanel(QWidget):
    """Panel that makes its plots once they are needed, so the app starts faster.

    A plot takes about 10 ms to make. Subclasses make theirs in ``_make_plots``, with the
    settings chosen until then; anything that returns a plot calls ``build_plots`` first.
    """

    def __init__(self) -> None:
        super().__init__()
        self._plots_built = False
        #: called once the plots exist, e.g. to add entries to their menus
        self.on_plots_built: Callable[[], object] | None = None

    def build_plots(self) -> None:
        """Make the plots, unless they exist already."""
        if self._plots_built:
            return
        self._plots_built = True  # first: `_make_plots` uses what calls this method
        self._make_plots()
        if self.on_plots_built is not None:
            self.on_plots_built()

    def _make_plots(self) -> None:
        raise NotImplementedError


# --- Private helpers ---


class _FastCurve(pg.PlotCurveItem):
    """Curve that paints a two-pixel pen as three strokes of one pixel.

    Qt has a fast path only for lines of one pixel: with noisy data, wider ones took
    most of the time of the window's thread.
    """

    def paint(self, *args: object, **kwds: object) -> None:
        p = args[0]
        assert isinstance(p, QPainter)
        pen = self.opts["pen"]
        fast = (
            isinstance(pen, QPen)
            and 1 < pen.widthF() <= 2
            and pen.isCosmetic()
            and pen.style() == Qt.PenStyle.SolidLine
            and pen.color().alpha() == 255
            and not self.opts["antialias"]
            and self._exportOpts is False
        )
        if not fast:
            super().paint(*args, **kwds)
            return
        thin = QPen(pen)
        thin.setWidth(1)
        transform = p.transform()
        half = 0.5 / p.device().devicePixelRatioF()  # of a pixel of the screen
        self.opts["pen"] = thin
        try:
            # two strokes would leave gaps or thin parts along one of the diagonals
            for dx, dy in ((-half, -half), (half, -half), (-half, half)):
                p.setTransform(transform * QTransform.fromTranslate(dx, dy))
                super().paint(*args, **kwds)
        finally:
            self.opts["pen"] = pen
            p.setTransform(transform)


class _ManualRangeViewBox(pg.ViewBox):
    """ViewBox that keeps a y range typed into its menu (*Y axis → Manual*).

    The signal-based zoom limits would otherwise squeeze it to the data range.
    """

    def __init__(self) -> None:
        super().__init__()
        self.typed_y_range = False  # until y auto range is switched on again
        #: automatic y range changes only when the data needs it (see `_steady_range`)
        self.steady_auto_y = False
        menu = self.menu
        assert menu is not None  # made in __init__ (enableMenu is on by default)
        for field in (menu.ctrl[1].minText, menu.ctrl[1].maxText):
            field.editingFinished.disconnect(menu.yRangeTextChanged)
            field.editingFinished.connect(self._set_typed_y_range)

    def setRange(
        self,
        rect: QRectF | None = None,
        xRange: Sequence[float] | None = None,
        yRange: Sequence[float] | None = None,
        padding: float | None = None,
        update: bool = True,
        disableAutoRange: bool = True,
    ) -> None:
        # pyqtgraph's auto range calls with disableAutoRange=False
        if self.steady_auto_y and not disableAutoRange and yRange is not None:
            yRange = _steady_range(self.viewRange()[1], yRange)
        super().setRange(rect, xRange, yRange, padding, update, disableAutoRange)

    def _set_typed_y_range(self) -> None:
        self.typed_y_range = True
        self.setLimits(yMin=None, yMax=None, maxYRange=None)
        if self.menu is not None:
            self.menu.yRangeTextChanged()


def _steady_range(
    current: Sequence[float], wanted: Sequence[float]
) -> tuple[float, float]:
    """A y range that does not follow every small change of ``wanted``.

    Redrawing the axis ticks and grid lines on each small change makes them flicker:
    keep ``current`` while it holds ``wanted`` and is at most twice as tall, else
    take ``wanted`` with a 10 % margin on both sides.
    """
    low, high = float(wanted[0]), float(wanted[1])
    span = high - low
    if not span > 0:
        return low, high
    old_low, old_high = float(current[0]), float(current[1])
    if old_low <= low and high <= old_high and old_high - old_low <= 2 * span:
        return old_low, old_high
    return low - 0.1 * span, high + 0.1 * span
