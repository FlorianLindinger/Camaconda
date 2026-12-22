"""The OpenGL part of the 3D height map: imported only when the 3D view is first shown.

Importing pyqtgraph.opengl and PyOpenGL takes about 0.6 s and memory the rest of the app
doesn't need. Raises ImportError without PyOpenGL.
"""

import logging
import math
import time

import numpy as np
import OpenGL
from numpy.typing import ArrayLike
from PySide6.QtCore import QEvent, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
    QMatrix4x4,
    QMouseEvent,
    QPainter,
    QSurfaceFormat,
    QVector3D,
)

# PyOpenGL checks every GL call for errors by default, which costs about a third of the
# frame time; pyqtgraph's calls are known-good. Must be set before OpenGL.GL is imported.
OpenGL.ERROR_CHECKING = False
# its optional speed-up module is not needed: don't announce that it is missing
logging.getLogger("OpenGL.acceleratesupport").setLevel(logging.WARNING)

import pyqtgraph.opengl as gl
from OpenGL import GL
from pyqtgraph.opengl.GLGraphicsItem import GLOptions
from pyqtgraph.opengl.GLViewWidget import GLViewMixin
from PySide6.QtOpenGL import QOpenGLWindow

#: a point of the 3D view (scene units) and an axis label at one
Label = tuple[tuple[ArrayLike, ArrayLike, ArrayLike], str]
# translucent, but drawn over everything: lines below the surface stay visible
ALWAYS_ON_TOP = {**GLOptions["translucent"], GL.GL_DEPTH_TEST: False}


def make_view(box_height: float) -> "HeightMapView":
    """The 3D view, looking at a box ``box_height`` high (relative to the image side)."""
    view = HeightMapView()
    view.setCameraPosition(
        pos=QVector3D(0, 0, box_height / 3),
        distance=2.6,
        elevation=30,
        azimuth=-60,
    )
    view.setCameraParams(fov=40)
    return view


class HeightMapView(GLViewMixin, QOpenGLWindow):
    """pyqtgraph 3D view in its own window, where a right drag zooms.

    A QOpenGLWidget would switch the whole main window to OpenGL compositing,
    even while the 3D tab is hidden; that made dragging the window lag the PC.
    Draws its axis labels itself with one QPainter per frame: a GLTextItem per
    label opens its own painter and cost more than the whole surface.
    """

    #: shortest time between redraws [s]: every mouse move asks for one, and
    #: drawing them all left the GUI thread no time for anything else
    MIN_FRAME_S = 1 / 60
    _last_paint = 0.0

    def __init__(self):
        super().__init__()
        self._deferred_update = QTimer(self, singleShot=True)
        self._deferred_update.timeout.connect(self.update)
        surface = QSurfaceFormat.defaultFormat()
        surface.setDepthBufferSize(24)  # a QOpenGLWidget's buffer had one built in
        surface.setStencilBufferSize(8)
        # No vsync: once the driver's queue of pending frames fills (a few
        # seconds into a drag), swapBuffers waits for the screen and blocks the
        # GUI thread, so the whole window lags. ``event`` limits the rate.
        surface.setSwapInterval(0)
        self.setFormat(surface)
        self.labels: list[tuple[QVector3D, str]] = []
        self.label_color = QColor("white")
        self.label_font = QFont("Segoe UI", 8)

    def devicePixelRatioF(self):  # GLViewMixin expects the QWidget name
        return self.devicePixelRatio()

    def event(self, ev: QEvent) -> bool:
        if ev.type() == QEvent.Type.UpdateRequest:
            wait = self.MIN_FRAME_S - (time.perf_counter() - self._last_paint)
            if wait > 0:  # too soon: draw once, a little later
                if not self._deferred_update.isActive():
                    self._deferred_update.start(max(1, math.ceil(wait * 1000)))
                return True
        return super().event(ev)

    def paintGL(self):
        self._last_paint = time.perf_counter()
        super().paintGL()
        if not self.labels:
            return
        rect = QRectF(0, 0, self.width(), self.height())
        to_widget = QMatrix4x4()
        to_widget.viewport(rect.left(), rect.bottom(), rect.width(), -rect.height())
        viewport = self.getViewport()
        project = (
            to_widget * self.projectionMatrix(viewport, viewport) * self.viewMatrix()
        )
        painter = QPainter(self)
        painter.setPen(self.label_color)
        painter.setFont(self.label_font)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        box = QRectF(0, 0, 200, 20)
        for position, text in self.labels:
            box.moveCenter(project.map(position).toPointF())
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        painter.end()

    def mousePressEvent(self, ev: QMouseEvent) -> None:
        self._zoom_origin = ev.position()
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev: QMouseEvent) -> None:
        if ev.buttons() == Qt.MouseButton.RightButton:
            position = ev.position()
            dy = position.y() - self._zoom_origin.y()
            self._zoom_origin = position
            self.opts["distance"] *= 1.01**dy
            self.update()
            return
        super().mouseMoveEvent(ev)


class GLItems:
    """The OpenGL items of the height map."""

    def __init__(self, view: "HeightMapView") -> None:
        # Colored per point without lighting, so normals would be wasted. "smooth" only
        # shares each point between its triangles: a sixth of the data to send.
        self.surface = gl.GLSurfacePlotItem(
            smooth=True, computeNormals=False, shader=None, glOptions="opaque"
        )
        self.surface.setVisible(False)  # an empty surface can't be drawn
        self.grid_lines = gl.GLLinePlotItem(mode="lines", glOptions="translucent")
        self.axis_lines = gl.GLLinePlotItem(
            mode="lines", width=1.5, antialias=True, glOptions="translucent"
        )
        self.wire = gl.GLLinePlotItem(
            mode="lines", color=(1, 1, 1, 1), width=1.5, antialias=True
        )
        self.hidden_wire = gl.GLLinePlotItem(
            mode="lines", color=(0, 0, 0, 1), width=1.5, antialias=True,
            glOptions=ALWAYS_ON_TOP,
        )  # fmt: skip
        self.contours = gl.GLLinePlotItem(
            mode="lines", width=3, antialias=True, glOptions="opaque"
        )
        for depth, item in enumerate(
            (
                self.grid_lines,
                self.surface,
                self.axis_lines,
                self.contours,
                self.wire,
                self.hidden_wire,
            )
        ):
            item.setDepthValue(depth)  # drawn in this order
            view.addItem(item)
        self._view = view
        self._labels: dict[str, list[tuple[QVector3D, str]]] = {}
        self._visible = {"x": True, "y": True, "z": True}

    def set_labels(
        self,
        labels: dict[str, list[Label]],
        color: QColor,
    ) -> None:
        self._labels = {
            axis: [
                (QVector3D(*(float(np.asarray(v)) for v in pos)), text)
                for pos, text in entries
            ]
            for axis, entries in labels.items()
        }
        self._view.label_color = QColor(color)
        self._push_labels()

    def show_labels(self, visible: dict[str, bool]) -> None:
        if visible != self._visible:
            self._visible = dict(visible)
            self._push_labels()

    def _push_labels(self):
        self._view.labels = [
            label
            for axis, entries in self._labels.items()
            if self._visible.get(axis, True)
            for label in entries
        ]
        self._view.update()
