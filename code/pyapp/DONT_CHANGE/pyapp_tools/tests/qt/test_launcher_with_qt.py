"""The launcher's saved state with real PySide6 windows, and the starter app of the toolkit's README.

Run by pyapp_tools/src/test_toolkit.py, which supplies PySide6: the launcher's other tests need no packages.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import List, Tuple
from unittest import mock

from PySide6.QtCore import QRect, Qt
from PySide6.QtWidgets import QApplication, QDockWidget, QLabel, QMainWindow

DONT_CHANGE = Path(__file__).resolve().parents[3]
CODE = DONT_CHANGE.parents[1]
if str(CODE) not in sys.path:
    sys.path.insert(0, str(CODE))

from pyapp.DONT_CHANGE import pyapp_settings
from pyapp.DONT_CHANGE.scripts.runtime import run_setup
from pyapp.DONT_CHANGE.scripts.standalone.user_state import StatePaths, UserState, open_state

# Prints where Qt saves an app's files, with its own idea of the app's name and with the one of python.exe.
SAVE_FOLDERS = """
import json
from PySide6.QtCore import QCoreApplication, QStandardPaths

def folders():
    kinds = (QStandardPaths.StandardLocation.AppDataLocation, QStandardPaths.StandardLocation.AppLocalDataLocation)
    return [QStandardPaths.writableLocation(kind) for kind in kinds]

app = QCoreApplication([])
unnamed = folders()
app.setApplicationName("python")
print(json.dumps([unnamed, folders()]))
"""

# Uses the app like a person: waits for a reading, prints the interval, changes it and closes the window.
USE_STARTER_APP = """
import runpy
import sys
from pathlib import Path

import pyapp_api
from pyapp.DONT_CHANGE.scripts.standalone.user_state import StatePaths, open_state
from PySide6.QtCore import QTimer

main_script, folder = map(Path, sys.argv[1:])
paths = StatePaths(folder / "portable", folder / "installed", "installed")
# The real profile code, but never the settings of the app in this checkout.
pyapp_api.open_user_state = lambda: open_state(paths, 1, "1.0", None, None, None)
app = runpy.run_path(str(main_script))
window_type = app["MainWindow"]
create = window_type.__init__


def use(window):
    if not window.reading.text().startswith(("+", "-")):
        QTimer.singleShot(20, lambda: use(window))
        return
    print("interval", window.interval.get(), flush=True)
    window.interval.set_and_trigger(0.5)
    assert window.interval_s.get() == 0.5
    window.close()


def __init__(window):
    create(window)
    QTimer.singleShot(100, lambda: use(window))


window_type.__init__ = __init__
sys.exit(app["main"]())
"""


class SavedWindowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = QApplication.instance() or QApplication([])  # kept: Qt needs it while there are windows
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def open(self) -> UserState:
        paths = StatePaths(self.root / "portable", self.root / "installed", "installed")
        return open_state(paths, 1, "1.0", None, None, None)

    def test_a_real_window_and_its_docks_are_restored_from_the_file(self) -> None:
        window, dock = make_window()
        window.setGeometry(QRect(60, 70, 420, 330))
        window.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, dock)
        state = self.open()
        state.save_qt_window(window)
        state.save()

        again, dock = make_window()
        self.assertIs(self.open().restore_qt_window(again), True)
        self.assertEqual(again.geometry(), QRect(60, 70, 420, 330))
        self.assertEqual(again.dockWidgetArea(dock), Qt.DockWidgetArea.BottomDockWidgetArea)

        # Docks of another layout version: only the position fits, and the file is kept as a backup.
        changed, dock = make_window()
        state = self.open()
        self.assertIs(state.restore_qt_window(changed, layout_version=2), False)
        self.assertEqual(changed.geometry(), QRect(60, 70, 420, 330))
        self.assertEqual(changed.dockWidgetArea(dock), Qt.DockWidgetArea.LeftDockWidgetArea)
        self.assertEqual(len(list(state.path.parent.glob("backups/*.json"))), 1)

    def test_a_window_without_saved_layout_stays_as_it_is(self) -> None:
        window, _dock = make_window()
        before = window.geometry()
        self.assertIsNone(self.open().restore_qt_window(window))
        self.assertEqual(window.geometry(), before)


class StarterAppTests(unittest.TestCase):
    def test_the_app_in_the_readme_starts_and_remembers_its_setting(self) -> None:
        readme = (DONT_CHANGE / "toolkit" / "README.md").read_text(encoding="utf-8")
        (source,) = re.findall(r"```python\n(.*?)```", readme, flags=re.DOTALL)
        env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONUTF8": "1", "PYTHONPATH": str(CODE)}
        with tempfile.TemporaryDirectory() as folder:
            main_script = Path(folder) / "main.py"
            main_script.write_text(source, encoding="utf-8")
            for expected in ("interval 0.2", "interval 0.5"):  # the first and the second start
                # This Python with the text above.
                done = subprocess.run(  # noqa: S603
                    [sys.executable, "-B", "-c", USE_STARTER_APP, str(main_script), folder],
                    capture_output=True,
                    encoding="utf-8",
                    env=env,
                    timeout=60,
                    check=False,
                )
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertNotIn("Traceback", done.stderr)  # Qt goes on after an error in a slot
                self.assertIn(expected, done.stdout)


class AppNameTests(unittest.TestCase):
    """The release notes of 2.4.0 tell Qt apps without a name how to keep their old folders."""

    def folders(self, root: Path, *, named: bool) -> List[List[str]]:
        """What SAVE_FOLDERS prints in an app that the launcher starts, with or without its own process name."""
        base = getattr(sys, "_base_executable", sys.executable)
        env = {**os.environ, "PYTHONUTF8": "1", "PYTHONPATH": os.pathsep.join(sys.path)}
        patches = [mock.patch.object(sys, "executable", base)]
        patches.append(mock.patch.object(pyapp_settings, "APP_PYTHON_DIR", str(root / "copies")))
        if not named:
            patches.append(mock.patch.object(run_setup, "_named_python", return_value=""))
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        child = run_setup.start_app_python(
            str(root / "env/Scripts/python.exe"), ["-c", SAVE_FOLDERS], "Lab App", cwd=str(root), env=env, capture=True
        )
        output = child.communicate(timeout=60)[0].decode("utf-8")
        self.assertEqual(child.returncode, 0, output)
        return json.loads(output.splitlines()[-1])

    def test_an_app_without_a_name_can_keep_the_folders_of_python_exe(self) -> None:
        base = getattr(sys, "_base_executable", sys.executable)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            # This Python's own venv module; PySide6 comes from PYTHONPATH.
            subprocess.run([base, "-I", "-m", "venv", "--without-pip", str(root / "env")], check=True)  # noqa: S603
            unnamed, as_python = self.folders(root, named=True)
            before, _ = self.folders(root, named=False)
        self.assertEqual([Path(path).name for path in unnamed], ["Lab App", "Lab App"])
        self.assertEqual([Path(path).name for path in before], ["python", "python"])
        self.assertEqual(as_python, before)


def make_window() -> Tuple[QMainWindow, QDockWidget]:
    """A main window with a dock on the left; both have the names that Qt needs to restore them."""
    window = QMainWindow()
    window.setObjectName("window")
    window.setCentralWidget(QLabel("main"))
    dock = QDockWidget("Plot", window)
    dock.setObjectName("plot")
    window.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, dock)
    return window, dock
