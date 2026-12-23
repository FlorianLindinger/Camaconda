"""The example app in ``examples/small_gui``, and that its widgets need nothing else."""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from examples.small_gui.main import MainWindow
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from src.gui.widgets.saved_profile import json_file_profile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
CODE_DIR = Path(__file__).resolve().parents[1]


def test_settings_are_restored_and_reach_the_worker(tmp_path: Path):
    app = QApplication.instance() or QApplication([])
    open_profile = json_file_profile(tmp_path / "settings.json")
    first = MainWindow(open_profile)
    QTest.qWait(50)  # restores the (empty) saved state
    first.signal.set_and_trigger("Noise")
    first.interval.set_and_trigger(0.05)
    first.limit.set(0.25)
    first.close()

    second = MainWindow(open_profile)
    try:
        QTest.qWait(50)
        assert second.limit.get() == 0.25
        settings = second.settings.get()
        assert (settings.signal, settings.interval_s) == ("Noise", 0.05)
        deadline = time.monotonic() + 10
        while second.highest is None:
            assert time.monotonic() < deadline, "no reading"
            QTest.qWait(10)
    finally:
        second.close()
    assert app is QApplication.instance()  # kept until here


@pytest.mark.smoke
def test_start_prints_nothing_unexpected(tmp_path: Path):
    """Runs the real main(); a new print or Qt warning at the start fails here."""
    lines = _run(f"""
from pathlib import Path
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from examples.small_gui import main
main.SETTINGS_FILE = Path({str(tmp_path / "settings.json")!r})
run = QApplication.exec
def run_briefly():
    QTimer.singleShot(1000, QApplication.closeAllWindows)
    return run()
QApplication.exec = staticmethod(run_briefly)
sys.exit(main.main())
""")
    assert lines == []
    assert (tmp_path / "settings.json").is_file()


def test_the_widgets_can_be_copied_without_the_rest_of_the_app():
    """Fails if a widget starts to import Camaconda's own modules or the launcher."""
    lines = _run("""
import importlib
import pkgutil
import src.gui.widgets as widgets
for module in pkgutil.iter_modules(widgets.__path__):
    importlib.import_module(f"src.gui.widgets.{module.name}")
for name in sorted(sys.modules):
    if name.startswith(("src.", "cameras", "pyapp")):
        if not name.startswith("src.gui.widgets"):
            print(name)
""")
    assert lines == ["src.core", "src.core.log", "src.core.utils", "src.gui"]


# --- Private helpers ---


def _run(script: str) -> list[str]:
    """What ``script`` prints in a new Python process that must end without an error."""
    done = subprocess.run(
        [
            sys.executable,
            "-c",
            f"import sys\nsys.path.insert(0, {str(CODE_DIR)!r})\n{script}",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        env={
            **os.environ,
            "QT_QPA_PLATFORM": "offscreen",
            "QT_FORCE_STDERR_LOGGING": "1",  # else Qt messages skip a pipe
            "PYTHONUTF8": "1",
        },
        check=False,
    )
    assert done.returncode == 0, done.stderr
    # only of the invisible test platform
    offscreen = (
        "This plugin does not support",
        "QFontDatabase:",
        "Note that Qt no longer",
    )
    return [
        line
        for line in (done.stdout + done.stderr).splitlines()
        if line.strip() and not line.startswith(offscreen)
    ]
