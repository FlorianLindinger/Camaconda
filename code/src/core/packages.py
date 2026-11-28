"""Install missing Python packages (camera SDK bindings, PyOpenGL) into this Python."""

import importlib
import sys

from PySide6.QtCore import QObject, QProcess, Signal


class PackageInstaller(QObject):
    """Runs ``python -m pip install ...`` in the background, one install at a time."""

    #: packages, success, pip's output
    finished = Signal(tuple, bool, str)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._process: QProcess | None = None
        self._packages: tuple[str, ...] = ()

    @property
    def running(self) -> bool:
        return self._process is not None

    def install(self, packages: tuple[str, ...]) -> bool:
        """Start installing ``packages``; False if another install still runs."""
        if self.running or not packages:
            return False
        process = QProcess(self)
        process.setProgram(sys.executable)
        process.setArguments(["-m", "pip", "install", *packages])
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.finished.connect(self._on_finished)
        process.errorOccurred.connect(self._on_error)
        self._process = process
        self._packages = tuple(packages)
        process.start()
        return True

    def _on_finished(self, exit_code: int, status: QProcess.ExitStatus) -> None:
        process = self._process
        if process is None:
            return
        output = bytes(process.readAll().data()).decode(errors="replace")
        ok = status == QProcess.ExitStatus.NormalExit and exit_code == 0
        self._finish(ok, output)

    def _on_error(self, error: QProcess.ProcessError) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self._finish(False, f"could not start {sys.executable} -m pip")

    def _finish(self, ok: bool, output: str) -> None:
        process, self._process = self._process, None
        if process is not None:
            process.deleteLater()
        importlib.invalidate_caches()  # let find_spec/import see the new packages
        self.finished.emit(self._packages, ok, output)
