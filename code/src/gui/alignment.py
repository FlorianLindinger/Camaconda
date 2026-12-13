"""Target-based alignment in the displayed image coordinate system."""

import json
import math
import time
from dataclasses import asdict, dataclass

from cameras import Camera
from cameras.file_source import FileCamera
from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from src import config
from src.core.acquisition import AcquisitionLoop
from src.gui.image_view import ImageView
from src.gui.qt_helpers import GuiStateStore


@dataclass(frozen=True)
class Target:
    identity: str
    method: str
    pitch: float | None
    rotation: int
    mirror: bool
    width: int
    height: int
    x: float
    y: float
    diameter: float | None

    def compatible(self, other: "Target") -> bool:
        return (
            self.identity,
            self.method,
            self.pitch,
            self.rotation,
            self.mirror,
            self.width,
            self.height,
        ) == (
            other.identity,
            other.method,
            other.pitch,
            other.rotation,
            other.mirror,
            other.width,
            other.height,
        )


class AlignmentPanel(QWidget):
    demand_changed = Signal()

    def __init__(self, view: ImageView, loop: AcquisitionLoop, store: GuiStateStore):
        super().__init__()
        self._confirmed: tuple[Camera, Target] | None = None
        self._loop = loop
        self._store = store
        self._view = view
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        layout.addLayout(controls)
        self.method = QComboBox()
        self.method.addItems(["Gaussian", "Centroid", "Peak"])
        self.method.setCurrentText(str(store.value("alignment/method", "Gaussian")))
        self.method.currentTextChanged.connect(self._change_method)
        self.set_button = QPushButton("Set current beam as target")
        self.set_button.clicked.connect(self._set_target)
        self.clear_button = QPushButton("Clear target")
        self.clear_button.clicked.connect(self._clear_target)
        self.tolerance = QDoubleSpinBox()
        self.tolerance.setRange(0, 1e6)
        self.tolerance.setDecimals(3)
        self.tolerance.valueChanged.connect(self._save_tolerance)
        self._unit = ""
        self.circle = QCheckBox("Tolerance circle")
        self.circle.setChecked(True)
        for widget in (self.method, self.set_button, self.clear_button):
            controls.addWidget(widget)
        controls.addStretch()
        row = QHBoxLayout()
        layout.addLayout(row)
        row.addWidget(QLabel("Radial tolerance"))
        row.addWidget(self.tolerance)
        row.addWidget(self.circle)
        row.addStretch()
        self.state = QLabel()
        row.addWidget(self.state)
        self.canvas = _AlignmentView(view.scene())
        layout.addWidget(self.canvas, 1)
        self.confirm = QPushButton(
            "No device serial available — confirm this is the target camera"
        )
        self.confirm.clicked.connect(self._confirm)
        self.confirm.hide()
        layout.addWidget(self.confirm)
        self.readout = QLabel()
        self.readout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.readout.setWordWrap(True)
        layout.addWidget(self.readout)
        self.note = QLabel(
            "Cyan = target   ·   Yellow = measured center   ·   +X right, +Y down"
        )
        self.note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.note)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.setInterval(80)

    def set_active(self, visible: bool) -> None:
        if visible:
            self.timer.start()
            self.refresh()
        else:
            self.timer.stop()

    def refresh(self) -> None:
        rect = self._view.sceneRect()
        self.canvas.setSceneRect(rect)
        self.canvas.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)
        current = self._current()
        target = self._target()
        self.set_button.setEnabled(current is not None)
        self.clear_button.setEnabled(target is not None)
        self.canvas.current = current
        self.canvas.target = None
        self.canvas.viewport().update()
        camera = self._loop.camera.camera
        needs_confirmation = (
            current is not None
            and target is not None
            and current.compatible(target)
            and camera is not None
            and camera.serial_number is None
            and not camera.is_simulated
            and not isinstance(camera, FileCamera)
            and self._confirmed != (camera, target)
        )
        self.confirm.setVisible(needs_confirmation)
        self.readout.clear()
        if current is None:
            self.state.setText("Waiting for a fresh center")
            return
        unit = "µm" if current.pitch else "px"
        if self._unit != unit:
            self._unit = unit
            self.tolerance.setSuffix(" " + unit)
            default = 20.0 if current.pitch else 5.0
            value = self._store.value(
                "alignment/tolerance_" + unit, default, type=float
            )
            self.tolerance.setValue(
                value if isinstance(value, (float, int)) else default
            )
        if target is None:
            self.state.setText("No target for this method")
            return
        if not current.compatible(target):
            self.state.setText("Camera or geometry changed")
            self.readout.setText(
                "Restore the target camera, calibration and orientation, or set a new target."
            )
            return
        if needs_confirmation:
            self.state.setText("Confirm camera identity")
            return
        scale = current.pitch or 1.0
        dx, dy = (current.x - target.x) * scale, (current.y - target.y) * scale
        radial = math.hypot(dx, dy)
        self.canvas.target = target
        self.canvas.radius = (
            self.tolerance.value() / scale if self.circle.isChecked() else 0
        )
        self.state.setText(
            "Within tolerance"
            if radial <= self.tolerance.value()
            else "Outside tolerance"
        )
        text = f"ΔX {dx:+.3f} {unit}     ΔY {dy:+.3f} {unit}     Radial {radial:.3f} {unit}"
        if current.diameter and target.diameter:
            text += f"     Mean diameter {100 * (current.diameter / target.diameter - 1):+.2f}%"
        self.readout.setText(text)

    def _current(self) -> Target | None:
        loop = self._loop
        camera, frame = loop.camera.camera, loop.frame_info
        method = self.method.currentText()
        if (
            camera is None
            or frame is None
            or time.perf_counter() - frame.captured > camera.warn_after_no_frames_s
        ):
            return None
        diameter = None
        if method == "Gaussian":
            fit = loop.shared.fit_result.get()
            if (
                fit is None
                or time.time() - loop.shared.fit_result_time.get()
                > config.METRICS_FIT_FRESHNESS_S
            ):
                return None
            x, y = fit[1:3]
            diameter = float((fit[3] + fit[4]) / 2)
            if not math.isfinite(diameter) or diameter <= 0:
                return None
        elif method == "Centroid":
            center = loop.shared.alignment_center.get()
            if (
                center is None
                or time.perf_counter() - center[0] > camera.warn_after_no_frames_s
            ):
                return None
            _, x, y = center
        else:
            peak = loop.alignment_peak
            if peak is None:
                return None
            x, y = peak
        if not math.isfinite(x) or not math.isfinite(y):
            return None
        h, w = frame.image_shape
        return Target(
            camera.type_name + "/" + camera.calibration_key,
            method,
            loop.settings.pixel_size_um,
            frame.rotation,
            frame.mirror,
            w,
            h,
            float(x),
            float(y),
            diameter,
        )

    def _key(self) -> str:
        return "alignment/target_" + self.method.currentText()

    def _target(self) -> Target | None:
        try:
            values = json.loads(str(self._store.value(self._key(), "null")))
            if not isinstance(values, dict):
                return None
            target = Target(**values)
            if not math.isfinite(target.x) or not math.isfinite(target.y):
                return None
            if target.diameter is not None and (
                not math.isfinite(target.diameter) or target.diameter <= 0
            ):
                return None
            return target
        except (ValueError, TypeError):
            return None

    def _confirm(self) -> None:
        camera = self._loop.camera.camera
        target = self._target()
        if camera is not None and target is not None:
            if (
                camera.serial_number is None
                and not camera.is_simulated
                and not isinstance(camera, FileCamera)
            ):
                self._confirmed = (camera, target)
            self.refresh()

    def _set_target(self) -> None:
        current = self._current()
        if current is not None and not self._store.do_not_save_on_next_close:
            self._store.setValue(self._key(), json.dumps(asdict(current)))
            self._store.sync()
            self._confirm()

    def _clear_target(self) -> None:
        self._confirmed = None
        self._store.remove(self._key())
        self.refresh()

    def _change_method(self, name: str) -> None:
        if not self._store.do_not_save_on_next_close:
            self._store.setValue("alignment/method", name)
        self.demand_changed.emit()
        self.refresh()

    def _save_tolerance(self, value: float) -> None:
        if not self._store.do_not_save_on_next_close:
            self._store.setValue("alignment/tolerance_" + self._unit, value)


# --- Private helpers ---


class _AlignmentView(QGraphicsView):
    current: Target | None = None
    target: Target | None = None
    radius = 0.0

    def drawForeground(self, painter: QPainter, rect: QRectF | QRect) -> None:
        if self.current is None:
            return
        scale = max(self.transform().m11(), 1e-9)
        length = 11 / scale
        end = QPointF(self.current.x + 0.5, self.current.y + 0.5)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("#00efff"), 2 / scale))
        if self.target:
            start = QPointF(self.target.x + 0.5, self.target.y + 0.5)
            for offset in (QPointF(length, 0), QPointF(0, length)):
                painter.drawLine(start - offset, start + offset)
            if self.radius:
                painter.drawEllipse(start, self.radius, self.radius)
            diff = end - start
            distance = math.hypot(diff.x(), diff.y())
            if distance > length:
                painter.drawLine(start, end)
                direction = diff * (length * 0.7 / distance)
                wing = QPointF(-direction.y(), direction.x()) * 0.5
                painter.drawLine(end, end - direction + wing)
                painter.drawLine(end, end - direction - wing)
        painter.setPen(QPen(QColor("#ffe21a"), 2 / scale))
        painter.drawEllipse(end, length / 2, length / 2)
        painter.restore()
