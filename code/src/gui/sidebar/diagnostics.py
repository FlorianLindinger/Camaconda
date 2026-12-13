"""Read-only camera checks, with an explicit optional reconnect."""

import sys
import time
from statistics import mean, pstdev

import cv2
from cameras.file_source import FileCamera
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QLabel,
    QPlainTextEdit,
    QPushButton,
)
from src.core.acquisition import AcquisitionLoop, frame_rate_limit
from src.gui.qt_helpers import CollapsibleSection


class Diagnostics(CollapsibleSection):
    def __init__(self, loop: AcquisitionLoop):
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setMinimumHeight(220)
        self.serial = QCheckBox("Include serial number")
        self.copy = QPushButton("Copy diagnostics")
        self.run = QPushButton("Run acquisition check (3 s)")
        self.reconnect = QPushButton("Disconnect and reconnect")
        self.result = QLabel()
        self.result.setWordWrap(True)
        super().__init__(
            "Camera diagnostics",
            self.report,
            self.serial,
            self.copy,
            self.run,
            self.reconnect,
            self.result,
            expanded=False,
        )
        self._loop = loop
        self._start: tuple[float, int, int, tuple[int, ...], str, int] | None = None
        self._expected: tuple[str, str, float] | None = None
        self._low = float("inf")
        self._high = float("-inf")
        self._failed: set[str] = set()
        self.copy.clicked.connect(self._copy)
        self.run.clicked.connect(self._start_check)
        self.reconnect.clicked.connect(self._reconnect)
        self.serial.toggled.connect(self.refresh)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(250)
        self.run.setToolTip(
            "Observe incoming frames and camera write results without changing exposure or gain."
        )
        self.reconnect.setToolTip(
            "Disconnect this camera and try the same source again. Disabled during capture."
        )

    def refresh(self) -> None:
        loop = self._loop
        active = self.report.isVisible() or self._start is not None
        loop.settings.diagnostics_visible = active
        now = time.perf_counter()
        camera = loop.camera.camera
        frame = loop.frame_info
        if self._expected:
            key, serial, deadline = self._expected
            if (
                camera is not None
                and frame
                and frame.captured > deadline - 10
                and camera is not self._old_camera
            ):
                same = camera.type_name == key and camera.calibration_key == serial
                self.result.setText(
                    "Reconnected to matching source."
                    if same
                    else "Camera identity changed."
                )
                self._expected = None
            elif now >= deadline:
                self.result.setText("No matching reconnect within 10 seconds.")
                self._expected = None
        if not active:
            return
        ready = (
            camera is not None
            and not isinstance(camera, FileCamera)
            and frame is not None
        )
        self.run.setEnabled(ready and self._start is None and not self._expected)
        self.reconnect.setEnabled(
            ready and not self._start and not self._expected and not self._busy()
        )
        if camera is None or frame is None or isinstance(camera, FileCamera):
            self.report.setPlainText("Connect a live camera to inspect acquisition.")
            if self._start:
                self._start = None
                self.result.setText("Check interrupted — source unavailable.")
            return
        failures = loop.camera.read_failures
        if self._start:
            start, first, before, shape, dtype, device = self._start
            count = frame.sequence - first
            if count > 0 and frame.minimum is not None:
                self._low = min(self._low, frame.minimum)
                self._high = max(self._high, frame.maximum)
                self._failed.update(frame.failed)
            if device != id(camera) or frame.shape != shape or dtype != frame.dtype:
                self.result.setText("Source or frame format changed during check.")
                self._start = None
            elif now - start >= 3:
                duration = now - start
                summary = f"{count} frames in {duration:.1f} s ({count / duration:.1f} fps), {failures - before} read failures. "
                if self._low <= self._high:
                    summary += f"Shape and dtype unchanged. Sampled range {self._low:g} … {self._high:g}. "
                    summary += (
                        "Write errors: " + ", ".join(sorted(self._failed))
                        if self._failed
                        else "No write errors observed."
                    )
                else:
                    summary += "No new frames sampled."
                self.result.setText(summary)
                self._start = None
        intervals = loop.intervals
        timing = "Waiting for frames"
        if intervals and mean(intervals) > 0:
            timing = f"{1 / mean(intervals):.2f} fps, {1000 * mean(intervals):.2f} ± {1000 * pstdev(intervals):.2f} ms"
        backend = getattr(camera, "_backend", None)
        name = getattr(backend, "name", "") or type(camera).__name__
        sdk = getattr(backend, "sdk_version", "") or getattr(camera, "sdk_version", "")
        module = "PySpin" if name == "pyspin" else getattr(camera, "sdk_module", "")
        if module:
            version = getattr(sys.modules.get(module), "__version__", "")
            if version:
                sdk = f"{sdk} {module} {version}".strip()
        model = str(getattr(camera, "model", "") or getattr(backend, "model", ""))
        if camera.serial_number is not None and not self.serial.isChecked():
            model = model.replace(str(camera.serial_number), "[hidden]")
        configured = getattr(camera, "configured_format", "") or getattr(
            backend, "configured_format", ""
        )
        fmt = getattr(camera, "pixel_format", "") or getattr(
            backend, "pixel_format", ""
        )
        lines = [
            f"Device: {camera.type_name} {model}".rstrip(),
            f"Backend: {name}",
            f"SDK: {sdk or 'not reported'}",
            f"OpenCV: {cv2.__version__}",
            f"Received: {frame.shape[1]} × {frame.shape[0]} {frame.dtype}",
            f"Configured format: {configured or 'unknown'}",
            f"Reported format: {fmt or 'not reported'}",
            f"Observed: {frame.minimum:g} … {frame.maximum:g}"
            if frame.minimum is not None
            else "Observed: waiting",
            f"Configured 0–100%: {camera.zero_level:g} … {camera.full_scale:g}",
            f"Clipped pixels: {frame.clipped}",
            f"Arrival: {timing}",
            f"Limited by: {frame_rate_limit(intervals, loop.read_waits)}",
            f"Last frame: {now - frame.captured:.2f} s ago",
            f"Read failures (session): {failures}",
            f"Recording drops: {loop.recorder.frames_dropped}",
        ]
        for key in ("exposure", "gain"):
            unit = getattr(camera, key + "_unit")
            if unit is not None:
                applied = (
                    "FAILED"
                    if key in frame.failed
                    else dict(frame.controls).get(key, "unconfirmed")
                )
                lines.append(
                    f"{key.title()}: requested {getattr(loop.settings, key)}, applied {applied} {unit}"
                )
        if self.serial.isChecked():
            lines.append(
                f"Serial: {camera.serial_number if camera.serial_number is not None else 'unavailable'}"
            )
        scroll = self.report.verticalScrollBar()
        position = scroll.value()
        self.report.setPlainText("\n".join(lines))
        scroll.setValue(position)

    def _busy(self) -> bool:
        loop = self._loop
        return (
            loop.settings.capture_active
            or loop.averaging_capture
            or loop.recorder.is_recording
        )

    def _copy(self) -> None:
        self.refresh()
        QApplication.clipboard().setText(
            self.report.toPlainText() + "\n" + self.result.text()
        )

    def _start_check(self) -> None:
        loop = self._loop
        frame = loop.frame_info
        if frame is not None:
            self._low = float("inf")
            self._high = float("-inf")
            self._failed.clear()
            self._start = (
                time.perf_counter(),
                frame.sequence,
                loop.camera.read_failures,
                frame.shape,
                frame.dtype,
                id(loop.camera.camera),
            )
            self.result.setText("Observing incoming frames…")
            self.refresh()

    def _reconnect(self) -> None:
        camera = self._loop.camera.camera
        if camera is not None and not self._busy():
            self._old_camera = camera
            self._expected = (
                camera.type_name,
                camera.calibration_key,
                time.perf_counter() + 10,
            )
            self.result.setText("Waiting for reconnect…")
            self._loop.request_reconnect()
