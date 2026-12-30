"""The demo starts, uses every part and shows the code of each example."""

from __future__ import annotations

import ast
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication, QDockWidget, QPlainTextEdit, QPushButton

from .. import demo
from ..buttons import Button
from ..choices import Dropdown
from ..testing import WINDOW_CHECKS, check_window, run_events_until
from .test_readme import FOLDER, table_of_parts

# Nothing to see: for saving, other processes and values shared between threads.
NOT_IN_THE_DEMO = {
    "GuiStateStore",
    "ImportantSettings",  # made by SidebarWindow
    "RecentSettings",  # made by SidebarWindow
    "Sidebar",  # made by SidebarWindow
    "OutputTerminal",  # made by SidebarWindow
    "PopupComboBox",  # inside Dropdown and SourceDropdown
    "WatchedValue",
    "animations_enabled",
    "collect_garbage_in_gui_thread",  # called by LoopThread and run_once
    "MemoryProfile",  # for tests, like the next four
    "check_lazy_imports",
    "check_window",
    "run_events_for",
    "run_events_until",
    "call_by_name",
    "clean_sys_path",
    "prepare_worker_process",
}


def test_the_demo_uses_every_part_in_the_readme():
    source = (FOLDER / "demo.py").read_text(encoding="utf-8")
    used = {n.id for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Name)}
    used |= set(re.findall(r"\.(add_tab)\(", source))
    assert table_of_parts().keys() - used - NOT_IN_THE_DEMO == set()


def test_the_demo_runs(
    qapp: QApplication,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
):
    window = demo.DemoWindow()
    window.show()
    try:
        for dock in window.workspace.findChildren(QDockWidget):
            dock.raise_()
            window.grab()
        buttons = {
            button.widget.text(): button for button in window.findChildren(Button)
        }
        for name in ("Information", "Problem", "Warning", "Hide what a library prints"):
            buttons[name].widget.click()
        assert "The signal is too high" in caplog.text
        monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
        window_part = demo.files_and_freezes(window)
        saving = {b.widget.text(): b for b in window_part.findChildren(Button)}
        saving["Save two files that belong together"].widget.click()
        saving["Save two files that belong together"].widget.click()
        assert "Saved scan_0.csv and scan_0.txt" in caplog.text
        saving["Fail while saving"].widget.click()
        assert "Not saved: The disk is full" in caplog.text
        assert len(list((tmp_path / "Toolkit demo").iterdir())) == 4

        slow = buttons["Start a slow task"]
        slow.widget.click()
        assert not slow.widget.isEnabled()
        run_events_until(lambda: "Slow task: done" in caplog.text)
        run_events_until(slow.widget.isEnabled)

        window.sidebar.findChildren(demo.ColorField)[0].set_and_trigger("#ff0000")
        assert "Line color: #ff0000" in caplog.text
    finally:
        window.close()
    assert not [record for record in caplog.records if record.exc_info]


@pytest.mark.parametrize("check", WINDOW_CHECKS)
def test_the_window_of_the_demo(check: str):
    check_window(lambda _open_profile: demo.DemoWindow(), checks=[check])


def test_the_demo_runs_as_a_file():
    """As an editor starts it: without the package, and with the toolkit's folder on the import path."""
    code = """
import runpy, sys
from PySide6.QtWidgets import QApplication
QApplication.exec = lambda *_: QApplication.closeAllWindows()  # None: exit code 0
sys.path[0] = sys.argv.pop(1)
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""
    command = [sys.executable, "-c", code, str(FOLDER), str(FOLDER / "demo.py")]
    result = subprocess.run(
        command, check=False, capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 0, result.stderr


def test_the_dialogs_of_the_demo_work(qapp: QApplication):
    window = demo.DemoWindow()
    try:
        dialog = demo.SelfTest(window)
        dialog.start_button.click()
        run_events_until(lambda: not dialog.running)
        assert dialog.report.toPlainText().splitlines()[-1] == "Stage: OK"

        live = demo.LiveImage(window)
        live.show()
        run_events_until(lambda: not live.view.pixmap().isNull())
        live.close()
    finally:
        window.close()


def test_the_demo_shows_the_code_of_every_example(qapp: QApplication):
    viewer = demo.code_viewer()
    (choice,) = viewer.findChildren(Dropdown)
    (text,) = viewer.findChildren(QPlainTextEdit)
    for title, parts in demo.EXAMPLES.items():
        choice.set_and_trigger(title)
        for part in parts:
            assert re.search(
                rf"^(def|class) {part.__name__}\b", text.toPlainText(), re.MULTILINE
            )
    assert not viewer.findChildren(QPushButton)
