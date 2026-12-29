"""The "Test camera" dialog: runs ``cameras.check`` with the selected camera."""

from __future__ import annotations  # MainWindow only in annotations: see TYPE_CHECKING

import logging
import threading
import time
from typing import TYPE_CHECKING

from cameras.check import CameraTest, Cancelled, Finding, report_header, summary
from cameras.file_source import FILE_PREFIX
from pyapp.DONT_CHANGE.toolkit.report_dialog import ReportDialog
from PySide6.QtCore import QTimer, Signal, Slot
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QPushButton, QWidget
from shiboken6 import isValid

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow

log = logging.getLogger(__name__)


class CameraTestDialog(ReportDialog):
    """Disconnects the camera, tests it in a thread of its own and connects it again."""

    _found = Signal(str)
    _asked = Signal(str)
    _ended = Signal(str)

    def __init__(self, window: MainWindow) -> None:
        super().__init__(
            window,
            "Test Camera",
            "Checks the connection, frame format, frame rate, missing frames, exposure and "
            "gain of the selected camera. It takes about half a minute. The camera "
            "disconnects from Camaconda meanwhile. Exposure and gain change "
            "for a moment. Block a strong beam that could damage the camera. Let some "
            "light reach it: otherwise the effect of exposure and gain can't be seen.",
        )
        self._window = window
        self._source_before = ""  # to connect again
        self._subtract_background = False
        self._test: CameraTest | None = None
        self._thread: threading.Thread | None = None
        self._answered = threading.Event()
        self._answer = False
        self._disconnect_deadline = 0.0
        self.guided_checkbox = QCheckBox(
            "Also test darkness, saturation and unplugging, step by step"
        )
        self.content.insertWidget(1, self.guided_checkbox)
        self.instruction = QLabel()
        self.instruction.setWordWrap(True)
        self.instruction.setStyleSheet("font-weight: 700;")
        done = QPushButton("Continue")
        done.clicked.connect(lambda: self._give_answer(True))
        skip = QPushButton("Skip")
        skip.clicked.connect(lambda: self._give_answer(False))
        self.instruction_row = QWidget()
        row = QHBoxLayout(self.instruction_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.instruction, 1)
        row.addWidget(done)
        row.addWidget(skip)
        self.instruction_row.hide()
        self.content.insertWidget(3, self.instruction_row)
        self._found.connect(self.add_line)
        self._asked.connect(self._show_instruction)
        self._ended.connect(self._finish)

    def start_test(self) -> None:
        source = self._window.settings.source or self._window.state.paused_source
        if not source or source.startswith(FILE_PREFIX):
            self.add_line("Select a camera first.")
            return
        problem = self._window.busy_reason()
        if problem:
            self.add_line(problem)
            return
        self._source_before = self._window.settings.source
        self._subtract_background = self._window.settings.subtract_background
        self.set_running(True)
        self.guided_checkbox.setEnabled(False)
        guided = self.guided_checkbox.isChecked()
        self._test = CameraTest(
            source,
            report=lambda finding: self._found.emit(str(finding)),
            ask=self._ask if guided else None,
        )
        self._window.camera_manager._apply_camera_selection("")
        self._disconnect_deadline = time.monotonic() + _DISCONNECT_S
        self._run_once_disconnected()

    def stop_test(self) -> None:
        if self._test is not None:
            self._test.cancel()
        self._give_answer(False)

    def wait_until_stopped(self) -> None:
        """Before the program ends: the camera should be closed properly."""
        self.stop_test()
        if self._thread is not None:
            self._thread.join(timeout=_DISCONNECT_S)

    def _run_once_disconnected(self) -> None:
        if (
            self._window.acquisition.camera.connected
            and time.monotonic() < self._disconnect_deadline
        ):
            QTimer.singleShot(50, self, self._run_once_disconnected)
            return
        self._thread = threading.Thread(
            target=self._run, name="camera-test", daemon=True
        )
        self._thread.start()

    def _run(self) -> None:
        test = self._test
        assert test is not None  # made by start_test
        try:
            self._found.emit(report_header(test.key))
            findings: list[Finding] = test.run()
            result = summary(findings)
        except Cancelled:
            result = "Cancelled"
        except Exception as error:
            log.exception("The camera test failed")
            result = f"The test itself failed: {error}"
        if isValid(self):  # else the window was closed meanwhile
            self._ended.emit(result)

    def _ask(self, instruction: str) -> bool:
        self._answered.clear()
        self._answer = False
        self._asked.emit(instruction)
        while not self._answered.wait(0.2):
            if self._test is None or self._test.cancelled:
                return False
        return self._answer

    @Slot(str)
    def _show_instruction(self, instruction: str) -> None:
        self.instruction.setText(instruction)
        self.instruction_row.show()

    def _give_answer(self, done: bool) -> None:
        self.instruction_row.hide()
        self._answer = done
        self._answered.set()

    @Slot(str)
    def _finish(self, result: str) -> None:
        self.add_line(result)
        self._thread = self._test = None
        self.guided_checkbox.setEnabled(True)
        self.set_running(False)
        window = self._window
        if window.settings.source:  # another one was chosen meanwhile
            return
        window.state.restore_background_on_connect = self._subtract_background
        window.camera_manager._apply_camera_selection(self._source_before)
        window.camera_manager.update_connect_button()


# --- Private helpers ---

_DISCONNECT_S = 5.0
