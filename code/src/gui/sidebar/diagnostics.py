"""Read-only camera diagnostics as selectable text."""

import sys
import time
from statistics import mean, pstdev

import cv2
from cameras.file_source import FileCamera
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QPlainTextEdit
from src.core.acquisition import AcquisitionLoop, frame_rate_limit
from src.gui.qt_widgets import CollapsibleSection

#: refresh period of the report (at most 5 Hz)
REFRESH_MS = 200


class Diagnostics(CollapsibleSection):
    """Camera, format and timing report; select and copy it to share it."""

    def __init__(self, loop: AcquisitionLoop):
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setMinimumHeight(220)
        self.report.setToolTip("Select the text and copy it (Ctrl+C) to share it")
        # foldable: a large field that refreshes while it is shown
        super().__init__(
            "Camera diagnostics", self.report, expanded=False, foldable=True
        )
        self._loop = loop
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(REFRESH_MS)

    def refresh(self) -> None:
        loop = self._loop
        active = self.report.isVisible()
        loop.settings.diagnostics_visible = active
        # a new text would drop the user's selection while they copy it
        if not active or self.report.textCursor().hasSelection():
            return
        camera = loop.camera.camera
        frame = loop.frame_info
        if camera is None or frame is None or isinstance(camera, FileCamera):
            self._show("Connect a live camera to inspect acquisition.")
            return
        now = time.perf_counter()
        intervals = loop.intervals
        timing = "Waiting for frames"
        if intervals and mean(intervals) > 0:
            timing = (
                f"{1 / mean(intervals):.0f} fps, {1000 * mean(intervals):.1f} ± "
                f"{1000 * pstdev(intervals):.1f} ms"
            )
        backend = getattr(camera, "_backend", None)
        name = getattr(backend, "name", "") or type(camera).__name__
        sdk = getattr(backend, "sdk_version", "") or getattr(camera, "sdk_version", "")
        module = "PySpin" if name == "pyspin" else getattr(camera, "sdk_module", "")
        if module:
            version = getattr(sys.modules.get(module), "__version__", "")
            if version:
                sdk = f"{sdk} {module} {version}".strip()
        model = str(getattr(camera, "model", "") or getattr(backend, "model", ""))
        configured = getattr(camera, "configured_format", "") or getattr(
            backend, "configured_format", ""
        )
        fmt = getattr(camera, "pixel_format", "") or getattr(
            backend, "pixel_format", ""
        )
        serial = camera.serial_number
        limit = frame_rate_limit(intervals, loop.read_waits, loop.frames_waiting)
        lines = [
            f"Device: {camera.type_name} {model}".rstrip(),
            f"Serial: {serial if serial is not None else 'unavailable'}",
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
            f"Limited by: {limit}",
            f"Last frame: {now - frame.captured:.2f} s ago",
            f"Read failures (session): {loop.camera.read_failures}",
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
                requested = getattr(loop.settings, key)
                lines.append(
                    f"{key.title()}: requested {requested}, applied {applied} {unit}"
                )
        self._show("\n".join(lines))

    def _show(self, text: str) -> None:
        if self.report.toPlainText() == text:
            return
        scroll = self.report.verticalScrollBar()
        position = scroll.value()
        self.report.setPlainText(text)
        scroll.setValue(position)
