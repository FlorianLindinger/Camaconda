"""Install missing Python packages (camera SDK bindings, PyOpenGL) into this Python."""

import importlib
import importlib.util
import shutil
import sys

from PySide6.QtCore import QObject, QProcess, Signal


def install_command(packages: tuple[str, ...]) -> list[str]:
    """Command that installs ``packages`` into this Python.

    ``python -m pip``, or ``uv pip`` for environments made by uv (they have no pip).
    """
    if importlib.util.find_spec("pip") is None:
        uv = shutil.which("uv")
        if uv:
            return [uv, "pip", "install", "--python", sys.executable, *packages]
    return [sys.executable, "-m", "pip", "install", *packages]


class PackageInstaller(QObject):
    """Runs the install command in the background, one install at a time."""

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
        program, *arguments = install_command(tuple(packages))
        process.setProgram(program)
        process.setArguments(arguments)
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
            command = " ".join(install_command(self._packages)[:3])
            self._finish(False, f"could not start {command}")

    def _finish(self, ok: bool, output: str) -> None:
        process, self._process = self._process, None
        if process is not None:
            process.deleteLater()
        importlib.invalidate_caches()  # let find_spec/import see the new packages
        self.finished.emit(self._packages, ok, output)
