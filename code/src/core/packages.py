"""Install missing Python packages (camera SDK bindings, PyOpenGL) into this Python."""

import importlib
import importlib.util
import os
import shutil
import sys
import threading

import pyapp_api
from PySide6.QtCore import QObject, QProcess, Signal
from src import config


def install_command(packages: tuple[str, ...]) -> list[str]:
    """Command that installs ``packages`` into this Python.

    ``python -m pip``, or ``uv pip`` for environments made by uv (they have no pip).
    """
    if importlib.util.find_spec("pip") is None:
        uv = shutil.which("uv")
        if uv:
            return [uv, "pip", "install", "--python", sys.executable, *packages]
    return [sys.executable, "-m", "pip", "install", *packages]


def install_description(packages: tuple[str, ...]) -> str:
    """What installing ``packages`` runs, for the confirmation dialog."""
    if config.COMPILED:
        return (
            f"uv pip install {' '.join(packages)}  (downloads uv and Python too; the packages "
            f"are kept in %LOCALAPPDATA%\\{config.APP_NAME}\\packages)"
        )
    if pyapp_api.launched():
        return f"uv pip install {' '.join(packages)}  (the launcher's uv, into Camaconda's environment)"
    return " ".join(install_command(packages))


class PackageInstaller(QObject):
    """Installs packages in the background, one install at a time.

    Under the PyApp launcher and in the single .exe, ``pyapp_api.add_packages`` installs them
    (not recorded in uv.lock); otherwise pip or uv runs as a QProcess.
    """

    #: packages, success, pip's output
    finished = Signal(tuple, bool, str)
    #: from the thread of ``pyapp_api.add_packages``: success
    _pyapp_done = Signal(bool)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._process: QProcess | None = None
        self._pyapp_install = False
        self._packages: tuple[str, ...] = ()
        self._pyapp_done.connect(self._on_pyapp_done)

    @property
    def running(self) -> bool:
        return self._process is not None or self._pyapp_install

    def install(self, packages: tuple[str, ...]) -> bool:
        """Start installing ``packages``; False if another install still runs."""
        if self.running or not packages:
            return False
        self._packages = tuple(packages)
        # in the .exe, sys.executable is Camaconda, not a Python that could run pip
        if config.COMPILED or pyapp_api.launched():
            self._pyapp_install = True
            # add_packages waits for uv: never on the GUI thread
            threading.Thread(target=self._install_with_pyapp, daemon=True).start()
            return True
        process = QProcess(self)
        program, *arguments = install_command(self._packages)
        process.setProgram(program)
        process.setArguments(arguments)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.finished.connect(self._on_finished)
        process.errorOccurred.connect(self._on_error)
        self._process = process
        process.start()
        return True

    def _install_with_pyapp(self) -> None:
        # the signal hands the result to the GUI thread (a queued connection)
        self._pyapp_done.emit(pyapp_api.add_packages(*self._packages, permanent=False))

    def _on_pyapp_done(self, ok: bool) -> None:
        self._pyapp_install = False
        log_path = os.environ.get("LOG_PATH", "")
        # pyapp_api tells only the result; uv's messages went to the log
        output = (
            ""
            if ok
            else "uv's messages are in the log" + (f": {log_path}" if log_path else "")
        )
        self._finish(ok, output)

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
