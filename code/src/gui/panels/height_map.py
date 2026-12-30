"""The 3D tab: the analyzed region as a surface."""

import time
from collections.abc import Callable, Sequence
from functools import partial
from types import ModuleType
from typing import TYPE_CHECKING

import numpy as np
from numpy.typing import ArrayLike
from pyapp.DONT_CHANGE.toolkit.buttons import Button
from pyapp.DONT_CHANGE.toolkit.choices import Checkbox
from pyapp.DONT_CHANGE.toolkit.live_label import LiveLabel
from pyapp.DONT_CHANGE.toolkit.number_fields import FloatSelector, IntSelector
from pyapp.DONT_CHANGE.toolkit.toolbar import ButtonsOrMenu, ScrollingRow
from PySide6.QtCore import (
    QEvent,
    QObject,
    QPoint,
    QPointF,
    QRectF,
    QSizeF,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QHideEvent,
    QImage,
    QMouseEvent,
    QOpenGLContext,
    QPainter,
    QPalette,
    QShowEvent,
    QWindow,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)
from src import config
from src.analysis.processing import colormap_indices, colormap_lut, round_ticks
from src.core.state import FitResult

if TYPE_CHECKING:
    from src.gui.panels.height_map_gl import GLItems, HeightMapView

#: a point of the 3D view (scene units) and an axis label at one
_Point3 = tuple[ArrayLike, ArrayLike, ArrayLike]

_Label = tuple[_Point3, str]


class HeightMapPanel(QWidget):
    """Rotatable 3-D height map of the ROI in the same colors as the image.

    Drawn on the graphics card with ``pyqtgraph.opengl`` (needs PyOpenGL; without it the
    panel says so). Left drag rotates, right drag or the wheel zooms, middle drag (or
    Ctrl+left drag) moves. Updates pause while you drag. ``rate_selector`` limits the
    redraw rate, and the surface uses at most ``detail_selector`` points per side.
    """

    install_requested = Signal()

    DEFAULT_GRID = 500  # points per side; about 30 ms of GUI time per redraw
    BOX_HEIGHT = 0.75  # z axis length relative to the longer image side
    DEFAULT_VIEW = (30.0, -60.0)  # elevation, azimuth [°]
    CANVAS_TIP = (
        "Left drag: rotate | right drag or wheel: zoom | middle or Ctrl+left drag: "
        "move | right-click or double-click: plot settings"
    )

    def __init__(self, on_fit_change: Callable[[bool], object] | None = None) -> None:
        super().__init__()
        self.setObjectName("height_map_limits")
        self._dragging = False
        self._plot_popup: QMenu | None = None
        self._right_click_origin: QPointF | None = None
        self._shape: tuple[int, int] | None = None
        self._columns = np.arange(2)
        self._rows = np.arange(2)
        self._heights: np.ndarray | None = None  # percent, rows x columns
        self._colors: np.ndarray | None = None  # RGBA per grid point
        self._fixed_height_limits: list[float | None] = [None, None]
        self._auto_height_limits = (0.0, 1.0)
        self.height_limits = (0.0, 1.0)
        self._palette_name = ""
        self._lut = np.zeros((256, 4), dtype=np.float32)  # RGBA
        self._fit_segments = np.empty((0, 2, 3))  # image pixels, percent
        self._fit_above = np.empty(0, dtype=bool)
        self._fit_central = np.empty(0, dtype=bool)  # segments through the fit center
        self._contour_segments = np.empty((0, 2, 3))  # image pixels, percent
        self._contour_colors = np.empty((0, 4))  # RGBA (0..1) per segment
        self._axes_key: tuple[int, int, float, float, str] | None = None
        self._text: QColor | None = None  # axis text color, from apply_theme
        self.view_angles = self.DEFAULT_VIEW
        self.axis_visible = {"x": True, "y": True, "z": True}

        # The 3D view itself is built when the panel is first shown (load_3d_view):
        # OpenGL costs start-up time and memory that most sessions never need.
        self._gl: ModuleType | None = None  # src.gui.panels.height_map_gl, once loaded
        self._gl_view: HeightMapView | None = None
        self._items: GLItems | None = None
        self._3d_view_loaded = False
        self.canvas = QWidget()
        self._prepare_canvas(self.canvas)
        self._input: QWidget | QWindow = self.canvas
        self._input.installEventFilter(self)
        # Some drivers (e.g. laptops on battery) cap OpenGL at 30 FPS and block the GUI
        # while they wait: never queue a new surface before the last one is on screen.
        self._frame_pending_since: float | None = None
        self.rate_selector = FloatSelector(
            start_value=round(1 / config.HEIGHT_MAP_REFRESH_S, 1),
            min_float=0,
            max_float=240,
            decimals=1,
            label="Max FPS",
        )
        self.rate_selector.widget.setSpecialValueText("Unlimited")
        self.redraw_fps_label = LiveLabel("FPS: —")
        self.redraw_fps_label.setToolTip("New surfaces drawn per second")
        self._redraws = 0  # since the shown rate was measured
        self._redraws_since = time.monotonic()
        self._redraw_rate_timer = QTimer(self, interval=1000)
        self._redraw_rate_timer.timeout.connect(self._show_redraw_rate)
        self.rate_selector.setObjectName("height_map_redraw_fps")
        self.rate_selector.setToolTip(
            "Redraw limit for the live surface (0 = unlimited). Lower it if the window "
            "feels slow."
        )
        self.detail_selector = IntSelector(
            self._on_detail_change, self.DEFAULT_GRID, 30, 500, 10, "Detail"
        )
        self.detail_selector.setObjectName("height_map_detail")
        self.detail_selector.setToolTip(
            "Most surface points per side. A smaller region is drawn pixel by pixel."
        )

        # separate view buttons when the row has room, else one "View" menu
        view_selector = ButtonsOrMenu(
            "View",
            (
                (name, partial(self._set_view, elev, azim), direction)
                for name, elev, azim, direction in (
                    ("Front", 0, -90, "Look from negative y at the x–power plane"),
                    ("Back", 0, 90, "Look from positive y at the x–power plane"),
                    ("Left", 0, 180, "Look from negative x at the y–power plane"),
                    ("Right", 0, 0, "Look from positive x at the y–power plane"),
                    ("Top", 90, -90, "Look straight down at the x–y image plane"),
                )
            ),
        )
        self.view_buttons = view_selector.buttons
        views = ScrollingRow(more_menu=False)  # Options has the optional ones
        views.addWidget(view_selector)
        self.match_full_colors = Checkbox(
            label="Match Full Image colors", start_value=True
        )
        self.match_full_colors.setObjectName("height_map_match_full_colors")
        self.match_full_colors.setToolTip(
            "Use the full image color limits so the same signal has the same color in both views."
        )
        self.show_fit = Checkbox(on_fit_change, "Gaussian fit", start_value=True)
        self.show_fit.setObjectName("height_map_show_gaussian")
        self.show_fit.setToolTip(
            "Draw the fitted Gaussian over the measured surface to compare their shapes."
        )
        self.show_contours = Checkbox(
            lambda _value: self._draw_contours(), "Beam contours", start_value=True
        )
        self.show_contours.setObjectName("height_map_show_contours")
        self.show_contours.setToolTip(
            "Draw the measured beam contours that are on in the image on the surface, "
            "in the same colors."
        )
        self.depth_colors = Checkbox(
            lambda _value: self._draw_fit_wire(),
            label="Distinguish below surface",
            start_value=True,
        )
        self.depth_colors.setObjectName("height_map_depth_colors")
        self.depth_colors.setToolTip(
            "White above the measured surface. Black below it, drawn through the surface. "
            "The lines through the center are magenta, darker below."
        )
        self.shading = Checkbox(
            lambda _value: self._draw_surface(), label="Shading", start_value=True
        )
        self.shading.setObjectName("height_map_shading")
        self.shading.setToolTip(
            "Light the surface from the upper left so slopes and small bumps stand out."
        )
        for control in (
            self.match_full_colors, self.show_fit, self.show_contours,
            self.depth_colors, self.shading,
        ):  # fmt: skip
            control.setParent(self)
            control.hide()
        self.options_button = QPushButton("Options")
        self.options_button.setToolTip(
            "Colors, fit, shading, height limits, detail and redraw rate of the 3D view.\n"
            + self.CANVAS_TIP
        )
        views.addWidget(self.options_button)
        views.row.addStretch()  # a wider rate moves nothing else
        views.addWidget(self.redraw_fps_label)
        for selector in (self.rate_selector, self.detail_selector):
            selector.setSizePolicy(
                QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred
            )
            views.addWidget(selector, optional=True)
        self.height_locks = []
        self.height_fields = []
        for index, name in enumerate(("min", "max")):
            lock = QCheckBox(f"Fix {name} [%]", self)
            lock.hide()
            lock.setToolTip(
                f"Keep the current height {name}; then edit its value if needed."
            )
            lock.toggled.connect(partial(self._toggle_height_limit, index))
            field = FloatSelector(
                partial(self._edit_height_limit, index),
                start_value=self._auto_height_limits[index],
                min_float=-1e6,
                max_float=1e6,
            )
            field.widget.setAccessibleName(f"Height {name} [%]")
            field.setToolTip(
                "Enter a height in percent. The minimum must be below the maximum. "
                "Higher or lower parts of the surface are cut flat."
            )
            field.setEnabled(False)
            field.setParent(self)
            field.hide()
            self.height_locks.append(lock)
            self.height_fields.append(field)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(views)
        layout.addWidget(self.canvas, 1)
        self._set_view(*self.DEFAULT_VIEW)
        self.apply_theme()

    @property
    def native_window(self) -> QWindow | None:
        """The 3D view's own system window; None before it is loaded or without OpenGL."""
        return self._gl_view

    def load_3d_view(self) -> None:
        """Build the 3D view in place of the empty canvas; later calls do nothing.

        Imports OpenGL (about 0.6 s). Without PyOpenGL or a usable OpenGL display, the
        canvas explains that instead.
        """
        if self._3d_view_loaded:
            return
        self._3d_view_loaded = True
        module = _gl_module()
        if module is not None and _opengl_works():
            view = module.make_view(self.BOX_HEIGHT)
            canvas = QWidget.createWindowContainer(view, self)
        else:  # no driver: e.g. Remote Desktop without a graphics driver, offscreen
            view = None
            canvas = _missing_gl_widget(
                self.install_requested.emit if module is None else None
            )
        self._prepare_canvas(canvas)
        layout = self.layout()
        if layout is not None:
            layout.replaceWidget(self.canvas, canvas)
        self._input.removeEventFilter(self)
        self.canvas.deleteLater()
        self.canvas = canvas
        # mouse events go to the GL window itself, not to its container widget
        self._input = view if view is not None else canvas
        self._input.installEventFilter(self)
        if module is not None and view is not None:
            self._gl = module
            self._gl_view = view
            self._items = module.GLItems(view)
            view.frameSwapped.connect(self._on_frame_swapped)
        self._set_view(*self.view_angles)
        self.apply_theme()
        self._draw_surface()
        self._draw_contours()
        self._draw_fit_wire()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._redraws, self._redraws_since = 0, time.monotonic()
        self._redraw_rate_timer.start()

    def hideEvent(self, event: QHideEvent) -> None:
        super().hideEvent(event)
        self._redraw_rate_timer.stop()
        self.redraw_fps_label.setText("FPS: —")

    def set_plot_popup(self, menu: QMenu) -> None:
        self._plot_popup = menu
        self.options_button.setMenu(menu)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self._input:
            kind = event.type()
            if kind == QEvent.Type.MouseButtonPress:
                self._set_dragging(True)
            elif kind == QEvent.Type.MouseButtonRelease:
                self._set_dragging(False)
        popup = self._plot_popup
        if (
            watched is self._input
            and popup is not None
            and isinstance(event, QMouseEvent)
        ):
            kind = event.type()
            if (
                kind == QEvent.Type.MouseButtonPress
                and event.button() == Qt.MouseButton.RightButton
            ):
                self._right_click_origin = event.position()
            elif kind == QEvent.Type.MouseMove and self._right_click_origin is not None:
                if (
                    event.position() - self._right_click_origin
                ).manhattanLength() >= QApplication.startDragDistance():
                    self._right_click_origin = None
            elif (
                kind == QEvent.Type.MouseButtonRelease
                and event.button() == Qt.MouseButton.RightButton
            ):
                origin, self._right_click_origin = self._right_click_origin, None
                if (
                    origin is not None
                    and (event.position() - origin).manhattanLength()
                    < QApplication.startDragDistance()
                ):
                    point = event.globalPosition().toPoint()
                    QTimer.singleShot(0, lambda: popup.popup(point))
            elif (
                kind == QEvent.Type.MouseButtonDblClick
                and event.button() == Qt.MouseButton.LeftButton
            ):
                popup.popup(event.globalPosition().toPoint())
                return True
        return super().eventFilter(watched, event)

    def update_map(
        self,
        frame: np.ndarray | None,
        limits: tuple[float, float],
        colormap: str,
        to_percent: Callable[[np.ndarray], ArrayLike],
        *,
        fit: FitResult | None = None,
        origin: tuple[int, int] = (0, 0),
        contours: Sequence[tuple[tuple[int, int, int], np.ndarray]] = (),
    ) -> None:
        """Show a new surface; does nothing while the view is dragged.

        Parameters
        ----------
        frame
            The ROI (raw values).
        limits
            The image's color map limits.
        colormap
            Name of the color map.
        to_percent
            Converts raw values to signal [%].
        fit
            Gaussian fit in pixels of the whole image; None hides its lines.
        origin
            Column and row of the ROI in the whole image, for ``fit``.
        contours
            (RGB color, OpenCV contour in ROI pixels) of each beam contour.
        """
        if self._dragging or frame is None or min(np.shape(frame)[:2], default=0) < 2:
            return
        if frame.shape != self._shape:
            height, width = frame.shape
            self._columns = np.linspace(
                0, width - 1, min(width, self.detail_selector.get()), dtype=int
            )
            self._rows = np.linspace(
                0, height - 1, min(height, self.detail_selector.get()), dtype=int
            )
            self._shape = frame.shape
        z = np.asarray(frame[np.ix_(self._rows, self._columns)], dtype=np.float64)
        self._heights = np.asarray(to_percent(z), dtype=np.float64)
        if colormap != self._palette_name:
            self._lut = np.ones((256, 4), dtype=np.float32)
            self._lut[:, :3] = colormap_lut(colormap)[:, 0] / 255.0
            self._palette_name = colormap
        low, high = limits
        normalized = np.clip((z - low) / max(high - low, 1e-12), 0, 1)
        normalized = np.nan_to_num(normalized)
        levels = normalized * (len(self._lut) - 1)
        if colormap != "Default":
            levels = np.round(levels)
        self._colors = self._lut.take(colormap_indices(levels, colormap), axis=0)

        width, height = int(self._columns[-1]), int(self._rows[-1])
        self._fit_segments, self._fit_above, self._fit_central = _gaussian_fit_wire(
            fit, origin, z, self._columns, self._rows, to_percent,
            (0, width), (0, height),
        )  # fmt: skip
        self._contour_segments, self._contour_colors = _contours_on_surface(
            contours, self._heights, self._columns, self._rows
        )
        finite = self._heights[np.isfinite(self._heights)]
        values = [finite] if finite.size else [np.zeros(1)]
        if self._fit_segments.size:
            values.append(self._fit_segments[:, :, 2].ravel())
        low_height = float(min(v.min() for v in values))
        high_height = float(max(v.max() for v in values))
        if high_height <= low_height:
            low_height, high_height = low_height - 1, high_height + 1
        self._auto_height_limits = (low_height, high_height)
        self._apply_height_limits()
        self._redraws += 1

    @property
    def dragging(self) -> bool:
        """A mouse button is held on the 3D view (rotating, zooming or moving)."""
        return self._dragging

    @property
    def ready_for_frame(self) -> bool:
        """False while the previous surface still waits to be shown (at most 1 s)."""
        since = self._frame_pending_since
        return (
            since is None
            or not self.canvas.isVisible()
            or time.monotonic() - since > 1.0  # no frame came: don't stall for good
        )

    def paint_3d_into(self, image: QImage, ancestor: QWidget) -> None:
        """Draw the 3D view into ``image``, a grab of ``ancestor``.

        Widget grabs leave the separate OpenGL window of the 3D view empty.
        """
        if (
            self._gl_view is None
            or not self.canvas.isVisible()
            or not ancestor.isAncestorOf(self.canvas)
        ):
            return
        target = QRectF(
            self.canvas.mapTo(ancestor, QPoint(0, 0)), QSizeF(self.canvas.size())
        )
        painter = QPainter(image)
        painter.drawImage(target, self._gl_view.grabFramebuffer())
        painter.end()

    def get_saved_state(self):
        return self._fixed_height_limits.copy()

    def restore_saved_state(self, limits: Sequence[float | None]) -> None:
        low, high = limits
        if low is not None and high is not None and low >= high:
            return
        self._fixed_height_limits[:] = (low, high)
        for index, lock in enumerate(self.height_locks):
            fixed = self._fixed_height_limits[index] is not None
            lock.blockSignals(True)
            lock.setChecked(fixed)
            lock.blockSignals(False)
            self.height_fields[index].setEnabled(fixed)
        self._apply_height_limits()

    def apply_theme(self):
        palette = QApplication.palette()
        self._background = palette.color(QPalette.ColorRole.Base)
        self._text = palette.color(QPalette.ColorRole.WindowText)
        if self._gl_view is not None:
            self._gl_view.setBackgroundColor(self._background)
        self._axes_key = None
        self._draw_axes()

    def _show_redraw_rate(self) -> None:
        now = time.monotonic()
        rate = self._redraws / max(now - self._redraws_since, 1e-3)
        self._redraws, self._redraws_since = 0, now
        self.redraw_fps_label.setText(f"FPS: {rate:.0f}")

    # --- height limits ---

    def _on_detail_change(self, _points: int) -> None:
        self._shape = None  # new grid with the next frame

    def _toggle_height_limit(self, index: int, fixed: bool) -> None:
        self._fixed_height_limits[index] = self.height_limits[index] if fixed else None
        self.height_fields[index].setEnabled(fixed)
        self._apply_height_limits()

    def _edit_height_limit(self, index: int, value: float) -> None:
        other = self._fixed_height_limits[1 - index]
        if other is None or (value < other if index == 0 else value > other):
            self._fixed_height_limits[index] = value
        self._apply_height_limits()

    def _apply_height_limits(self):
        auto_low, auto_high = self._auto_height_limits
        fixed_low, fixed_high = self._fixed_height_limits
        low = auto_low if fixed_low is None else fixed_low
        high = auto_high if fixed_high is None else fixed_high
        if low >= high:
            span = auto_high - auto_low
            if fixed_low is None:
                low = high - span
            else:
                high = low + span
        self.height_limits = (float(low), float(high))
        for field, value in zip(self.height_fields, (low, high)):
            shown = round(value, 2)
            if field.get() != shown:
                field.set(shown)
        self._draw_surface()
        self._draw_contours()
        self._draw_fit_wire()
        self._draw_axes()

    # --- drawing ---

    def _to_world(
        self, x: ArrayLike, y: ArrayLike, height: ArrayLike
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Image pixels and percent -> scene units (longer side 1, image top at +y)."""
        width, rows = self._columns[-1], self._rows[-1]
        side = max(width, rows, 1)
        low, high = self.height_limits
        z = (np.clip(height, low, high) - low) / (high - low) * self.BOX_HEIGHT
        return (
            np.asarray(x, dtype=np.float64) / side - width / side / 2,
            rows / side / 2 - np.asarray(y, dtype=np.float64) / side,
            z,
        )

    def _draw_surface(self):
        if self._items is None or self._heights is None or self._colors is None:
            return
        # single precision from here on, like the graphics card: half the time
        x, y, z = (
            values.astype(np.float32)
            for values in self._to_world(
                self._columns, self._rows, np.nan_to_num(self._heights)
            )
        )
        colors = self._colors
        if self.shading.get():
            colors = colors.copy()
            light = _camera_light(*self.view_angles)
            colors[..., :3] *= _hillshade(x, y, z, light)[..., None]
        self._items.surface.setData(
            x=x, y=y, z=z.T, colors=colors.transpose(1, 0, 2).reshape(-1, 4)
        )
        self._items.surface.setVisible(True)
        self._frame_pending_since = time.monotonic()

    def _draw_contours(self) -> None:
        if self._items is None:
            return
        shown = self.show_contours.get() and len(self._contour_segments)
        self._items.contours.setVisible(bool(shown))
        if shown:
            points = np.column_stack(
                self._to_world(*self._contour_segments.reshape(-1, 3).T)
            )
            points[:, 2] += _CONTOUR_LIFT * self.BOX_HEIGHT  # clear of the surface
            self._items.contours.setData(
                pos=points, color=self._contour_colors.repeat(2, axis=0)
            )

    def _draw_fit_wire(self):
        if self._items is None:
            return
        low, high = self.height_limits
        segments, visible = _clip_wire_heights(self._fit_segments, low, high)
        above = (
            self._fit_above[visible]
            if self.depth_colors.get()
            else np.ones(len(segments), dtype=bool)
        )
        central = self._fit_central[visible]
        center_color = np.array((*config.FIT_CENTER_COLOR_3D, 255)) / 255
        for item, part, color, center in (
            (self._items.wire, above, (1, 1, 1, 1), center_color),
            (self._items.hidden_wire, ~above, (0, 0, 0, 1), center_color * _BELOW),
        ):
            points = segments[part].reshape(-1, 3)
            if not len(points):
                item.setData(pos=np.zeros((0, 3)))
                continue
            colors = np.where(central[part][:, None], center, color).repeat(2, axis=0)
            item.setData(pos=np.column_stack(self._to_world(*points.T)), color=colors)
        # without the distinction, every line stays visible through the surface
        self._items.wire.setGLOptions(
            "opaque"
            if self.depth_colors.get() or self._gl is None
            else self._gl.ALWAYS_ON_TOP
        )

    def _draw_axes(self):
        """Floor grid, axis lines, tick labels and titles (rebuilt only on changes)."""
        if self._items is None or self._text is None:  # no theme colors yet
            return
        width, height = int(self._columns[-1]), int(self._rows[-1])
        low, high = self.height_limits
        key = (width, height, round(low, 6), round(high, 6), self._text.name())
        if key == self._axes_key:
            self._update_axis_visibility()
            return
        self._axes_key = key
        x_ticks = round_ticks(0, width)
        y_ticks = round_ticks(0, height)
        z_ticks = round_ticks(low, high)
        x0, y0, _ = self._to_world(0, height, low)  # front left floor corner
        x1, y1, _ = self._to_world(width, 0, low)  # back right
        _, _, z1 = self._to_world(0, 0, high)
        lines = [((x0, y0, 0), (x1, y0, 0)), ((x1, y0, 0), (x1, y1, 0)),
                 ((x0, y1, 0), (x0, y1, z1)), ((x0, y0, 0), (x0, y1, 0)),
                 ((x0, y1, 0), (x1, y1, 0))]  # fmt: skip
        grid: list[tuple[_Point3, _Point3]] = []
        for value in x_ticks:
            x, _, _ = self._to_world(value, 0, low)
            grid.append(((x, y0, 0), (x, y1, 0)))
        for value in y_ticks:
            _, y, _ = self._to_world(0, value, low)
            grid.append(((x0, y, 0), (x1, y, 0)))
        for value in z_ticks:
            _, _, z = self._to_world(0, 0, value)
            grid.append(((x0, y1, z), (x1, y1, z)))
        text = self._text
        items = self._items
        items.axis_lines.setData(
            pos=np.asarray(lines, dtype=np.float64).reshape(-1, 3),
            color=text.getRgbF(),
        )
        faint = QColor(text)
        faint.setAlphaF(0.2)
        items.grid_lines.setData(
            pos=np.asarray(grid, dtype=np.float64).reshape(-1, 3),
            color=faint.getRgbF(),
        )
        margin = 0.06
        labels: dict[str, list[_Label]] = {
            "x": [],
            "y": [],
            "z": [],
        }
        for value in x_ticks:
            x, _, _ = self._to_world(value, 0, low)
            labels["x"].append(((x, y0 - margin, 0), _format_tick(value)))
        for value in y_ticks:
            _, y, _ = self._to_world(0, value, low)
            labels["y"].append(((x1 + margin, y, 0), _format_tick(value)))
        for value in z_ticks:
            _, _, z = self._to_world(0, 0, value)
            labels["z"].append(((x0 - margin, y1, z), _format_tick(value)))
        labels["x"].append((((x0 + x1) / 2, y0 - 3 * margin, 0), "Horizontal [px]"))
        labels["y"].append(((x1 + 3 * margin, (y0 + y1) / 2, 0), "Vertical [px]"))
        labels["z"].append(((x0, y1, z1 + 2 * margin), "Power [%]"))
        items.set_labels(labels, text)
        self._update_axis_visibility()

    def _set_view(self, elev: float, azim: float) -> None:
        self.view_angles = (float(elev), float(azim))
        if self._gl_view is not None:
            self._gl_view.setCameraPosition(elevation=elev, azimuth=azim)
        self._update_axis_visibility()
        if self.shading.get():
            self._draw_surface()

    def _update_axis_visibility(self):
        """Hide the labels of an axis that points at the viewer (they would pile up)."""
        if self._gl_view is not None:
            opts = self._gl_view.opts
            self.view_angles = (float(opts["elevation"]), float(opts["azimuth"]))
        elev, azim = np.deg2rad(self.view_angles)
        level = np.isclose(np.sin(elev), 0)
        collapsed = {
            "x": level and np.isclose(np.sin(azim), 0),
            "y": level and np.isclose(np.cos(azim), 0),
            "z": np.isclose(np.cos(elev), 0),
        }
        self.axis_visible = {
            axis: self._dragging or not edge_on for axis, edge_on in collapsed.items()
        }
        if self._items is not None:
            self._items.show_labels(self.axis_visible)

    def _on_frame_swapped(self):
        self._frame_pending_since = None

    def _prepare_canvas(self, canvas: QWidget) -> None:
        canvas.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        canvas.setMinimumSize(100, 100)

    def _set_dragging(self, dragging: bool) -> None:
        self._dragging = dragging
        self._update_axis_visibility()
        if not dragging and self.shading.get():
            self._draw_surface()  # the light follows the camera


# --- Private helpers ---


def _gaussian_fit_wire(
    fit: FitResult | None,
    origin: tuple[int, int],
    surface: np.ndarray,
    columns: np.ndarray,
    rows: np.ndarray,
    to_percent: Callable[[np.ndarray], ArrayLike],
    xlim: tuple[float, float],
    ylim: tuple[float, float],
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Line segments of the fit; which are above the surface, and which central."""
    if fit is None or not np.isfinite(fit[:7]).all() or min(fit[3:5]) <= 0:
        return np.empty((0, 2, 3)), np.empty(0, dtype=bool), np.empty(0, dtype=bool)
    amplitude, center_x, center_y, width_x, width_y, angle, offset = fit[:7]
    center_x -= origin[0]
    center_y -= origin[1]
    (x_low, x_high), (y_low, y_high) = xlim, ylim
    x = np.unique(np.append(np.linspace(x_low, x_high, 71), np.clip(center_x, *xlim)))
    y = np.unique(np.append(np.linspace(y_low, y_high, 71), np.clip(center_y, *ylim)))
    x_lines = np.unique(
        np.append(np.linspace(x_low, x_high, 13), np.clip(center_x, *xlim))
    )
    y_lines = np.unique(
        np.append(np.linspace(y_low, y_high, 13), np.clip(center_y, *ylim))
    )
    cos, sin = np.cos(angle), np.sin(angle)

    def grid_segments(horizontal: np.ndarray, vertical: np.ndarray) -> np.ndarray:
        dx, dy = horizontal - center_x, vertical - center_y
        u = (cos * dx + sin * dy) / (width_x / 2)
        v = (cos * dy - sin * dx) / (width_y / 2)
        height = amplitude * np.exp(-2 * (u**2 + v**2)) + offset
        points = np.stack((horizontal, vertical, height), axis=-1)
        return np.stack((points[:, :-1], points[:, 1:]), axis=-2).reshape(-1, 2, 3)

    segments = np.concatenate(
        (
            grid_segments(*np.meshgrid(x, y_lines)),
            grid_segments(*np.meshgrid(x_lines, y, indexing="ij")),
        )
    )
    central = (segments[:, :, 0] == center_x).all(axis=1) | (
        segments[:, :, 1] == center_y
    ).all(axis=1)
    x, y, height = segments.mean(axis=1).T
    within_surface = (
        (x >= columns[0]) & (x <= columns[-1]) & (y >= rows[0]) & (y <= rows[-1])
    )
    measured = _heights_at(surface, columns, rows, x, y)
    segments[:, :, 2] = to_percent(segments[:, :, 2])
    return segments, ~within_surface | (height >= measured), central


def _heights_at(
    surface: np.ndarray,
    columns: np.ndarray,
    rows: np.ndarray,
    x: np.ndarray,
    y: np.ndarray,
) -> np.ndarray:
    """Height of the surface at each ``x``, ``y``, linear between its points."""
    column = np.interp(x, columns, np.arange(len(columns)))
    row = np.interp(y, rows, np.arange(len(rows)))
    left = np.minimum(column.astype(np.intp), max(0, len(columns) - 2))
    top = np.minimum(row.astype(np.intp), max(0, len(rows) - 2))
    right = np.minimum(left + 1, len(columns) - 1)
    bottom = np.minimum(top + 1, len(rows) - 1)
    across, down = column - left, row - top
    upper = (1 - across) * surface[top, left] + across * surface[top, right]
    lower = (1 - across) * surface[bottom, left] + across * surface[bottom, right]
    return (1 - down) * upper + down * lower


def _contours_on_surface(
    contours: Sequence[tuple[tuple[int, int, int], np.ndarray]],
    heights: np.ndarray,
    columns: np.ndarray,
    rows: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Closed outlines as segments at the height of the surface, and their colors."""
    if not contours:
        return np.empty((0, 2, 3)), np.empty((0, 4))
    outlines = [outline.reshape(-1, 2) for _color, outline in contours]
    points = np.concatenate(outlines).astype(np.float64)
    height = _heights_at(np.nan_to_num(heights), columns, rows, *points.T)
    start = np.column_stack((points, height))
    lengths = [len(outline) for outline in outlines]
    end = np.concatenate(
        [np.roll(part, -1, axis=0) for part in np.split(start, np.cumsum(lengths)[:-1])]
    )
    colors = np.array([(*color, 255) for color, _outline in contours]) / 255
    return np.stack((start, end), axis=1), colors.repeat(lengths, axis=0)


def _clip_wire_heights(
    segments: np.ndarray, low: float, high: float
) -> tuple[np.ndarray, np.ndarray]:
    heights = segments[:, :, 2]
    start, end = heights.T
    visible = (np.maximum(start, end) >= low) & (np.minimum(start, end) <= high)
    clipped = segments[visible].copy()
    delta = clipped[:, 1] - clipped[:, 0]
    z = clipped[:, :, 2].copy()
    capped = np.clip(z, low, high)
    fraction = np.divide(
        capped - z,
        delta[:, 2, None],
        out=np.zeros_like(z),
        where=delta[:, 2, None] != 0,
    )
    clipped += fraction[:, :, None] * delta[:, None, :]
    clipped[:, :, 2] = capped
    return clipped, visible


_CONTOUR_LIFT = 0.015  # of the box height

_BELOW = np.array((0.5, 0.5, 0.5, 1))  # dims a color below the surface

_AMBIENT = 0.4  # brightness of surfaces facing away from the light


def _camera_light(elevation: float, azimuth: float) -> np.ndarray:
    """Unit vector towards a light above and left of the camera (degrees, as GL view)."""
    # azimuth - 90° points to the camera's left; the light sits 35° that way, 30° higher
    elev = np.deg2rad(min(elevation + 30.0, 85.0))
    azim = np.deg2rad(azimuth - 35.0)
    return np.array(
        [np.cos(elev) * np.cos(azim), np.cos(elev) * np.sin(azim), np.sin(elev)]
    )


def _hillshade(
    x: np.ndarray, y: np.ndarray, z: np.ndarray, light: np.ndarray
) -> np.ndarray:
    """Brightness factor (rows, columns): 1 facing ``light``, ``_AMBIENT`` facing away."""
    if len(x) < 2 or len(y) < 2:
        return np.ones_like(z)
    dz_dy, dz_dx = np.gradient(z, y, x)
    # the unit normal (-dz_dx, -dz_dy, 1) / length times the direction of the light
    light_x, light_y, light_z = map(float, light)
    length = np.sqrt(dz_dx * dz_dx + dz_dy * dz_dy + 1.0)
    diffuse = (light_z - light_x * dz_dx - light_y * dz_dy) / length
    return _AMBIENT + (1.0 - _AMBIENT) * np.clip(diffuse, 0.0, 1.0)


def _format_tick(value: float) -> str:
    # Python formatting: independent of the Qt locale (always a decimal point)
    return f"{value:.4g}"


def _missing_gl_widget(on_install: Callable[[], object] | None) -> QWidget:
    """Placeholder for the 3D view; ``on_install=None``: OpenGL itself is missing."""
    widget = QWidget()
    widget.setObjectName("missing_opengl")
    label = QLabel(
        "The 3D view needs PyOpenGL (pip install PyOpenGL)."
        if on_install is not None
        else "The 3D view needs OpenGL, which this display doesn't provide."
    )
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    layout = QVBoxLayout(widget)
    layout.addStretch()
    layout.addWidget(label)
    if on_install is not None:
        button = Button(on_install, "Install PyOpenGL")
        layout.addWidget(button, alignment=Qt.AlignmentFlag.AlignHCenter)
    layout.addStretch()
    return widget


def _gl_module() -> ModuleType | None:
    """src.gui.panels.height_map_gl (the OpenGL part of the 3D view), or None without PyOpenGL."""
    try:
        from src.gui.panels import height_map_gl
    except ImportError:
        return None
    return height_map_gl


def _opengl_works():
    """True if this display can create an OpenGL context."""
    return QOpenGLContext().create()
