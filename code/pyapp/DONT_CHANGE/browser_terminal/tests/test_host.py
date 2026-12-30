"""The browser terminal package on its own: no launcher, standard library only.

The host tests run host.run() with a small Python program and talk to it over a raw WebSocket
like the page does; no browser is opened. Run them from anywhere:

    python -m unittest discover -s <this folder>
"""

from __future__ import annotations

import base64
import http.server
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple, Union
from unittest import mock

PACKAGE = Path(__file__).resolve().parents[1]
# Imported as plain modules from the package folder, as `python <folder>` runs it.
if str(PACKAGE) not in sys.path:
    sys.path.insert(0, str(PACKAGE))
import ui

if os.name == "nt":
    import host as browser_terminal
    import opener
    import pseudoconsole
    import resources
    import terminal_session
    import web_server

PYTHON = getattr(sys, "_base_executable", sys.executable)
# Modules the package may import besides its own (all of the standard library).
STDLIB = set(getattr(sys, "stdlib_module_names", ())) or {
    "__future__",
    "argparse",
    "ast",
    "base64",
    "collections",
    "contextlib",
    "ctypes",
    "hashlib",
    "http",
    "json",
    "msvcrt",
    "os",
    "pathlib",
    "secrets",
    "shutil",
    "socket",
    "struct",
    "subprocess",
    "sys",
    "tempfile",
    "threading",
    "time",
    "traceback",
    "typing",
    "webbrowser",
    "winreg",
}

PROGRAM = r"""
import os, sys, time
print("tty", sys.stdin.isatty(), sys.stdout.isatty())
print("size", os.get_terminal_size().columns, os.get_terminal_size().lines)
print("\x1b[31mred\x1b[0m äöü €")
name = input("name? ")
try:
    print("hi " + name + ", waiting for Ctrl+C", flush=True)
    while True:
        time.sleep(0.05)
except KeyboardInterrupt:
    print("interrupted")
sys.exit(3)
"""


class SmallPartsTest(unittest.TestCase):
    def test_colors_follow_the_color_command(self):
        self.assertEqual(ui.colors_from_code("9F"), {"background": "#3B78FF", "foreground": "#F2F2F2"})
        # One digit is the text color, as with `color`; "" is the console's default.
        self.assertEqual(ui.colors_from_code("A"), {"background": "#0C0C0C", "foreground": "#16C60C"})
        self.assertEqual(ui.colors_from_code(""), {"background": "#0C0C0C", "foreground": "#CCCCCC"})

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_the_page_opens_in_a_tab_without_the_hidden_variables(self):
        seen: Dict[str, Any] = {}

        def fake_startfile(url: str) -> None:
            seen.update(url=url, visible=os.environ.get("MYTOOL_SECRET"))

        def fake_open(url: str, new: int) -> bool:
            seen.update(fallback=url, new=new)
            return True

        with mock.patch.dict(os.environ, {"MYTOOL_SECRET": "x"}), mock.patch(
            "os.startfile", fake_startfile, create=True
        ), mock.patch("webbrowser.open", fake_open):
            os.environ.pop("BROWSER", None)
            browser_terminal.open_browser("http://127.0.0.1:1/t/", ("MYTOOL_",))
            # Hidden only while the browser starts, which may outlive the run; back afterwards.
            self.assertEqual(os.environ.get("MYTOOL_SECRET"), "x")
        # The shell's default browser, as webbrowser's first choice on Windows, without its slow setup.
        self.assertEqual(seen, {"url": "http://127.0.0.1:1/t/", "visible": None})
        seen.clear()
        with mock.patch("os.startfile", side_effect=OSError("no default browser"), create=True), mock.patch(
            "webbrowser.open", fake_open
        ):
            browser_terminal.open_browser("http://127.0.0.1:1/t/")
        self.assertEqual(seen, {"fallback": "http://127.0.0.1:1/t/", "new": 2})

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_an_embedding_programs_report_hook_reaches_the_session(self):
        hook = mock.Mock()
        with mock.patch.object(browser_terminal, "report_ignored", hook), mock.patch.object(
            terminal_session, "report_ignored"
        ):
            # An invalid setting stops run() before anything starts, after it passed the hook on.
            with self.assertRaises(ValueError):
                browser_terminal.run({"confirm_on_close": "invalid"}, ["prog.exe"])
            session = browser_terminal.Session(browser_terminal.complete_config({}, ["prog.exe"]))
            session.receive(1, b"not json")
        hook.assert_called_once_with("browser terminal: message from the page")


@unittest.skipUnless(os.name == "nt", "Windows only")
class SettingsFileTest(unittest.TestCase):
    """browser_terminal/settings.py: the defaults of every terminal."""

    def test_the_shipped_file_has_the_built_in_values(self):
        import types

        text = (PACKAGE / "settings.py").read_text(encoding="utf-8")
        module = types.ModuleType("shipped_settings")
        exec(compile(text, "settings.py", "exec"), module.__dict__)  # noqa: S102 - the package's own file
        shipped = {name: getattr(module, name) for name in dir(module) if name.isupper()}
        self.assertEqual(shipped, browser_terminal.SETTING_DEFAULTS)

    def test_wrong_values_fall_back_to_the_built_in_ones(self):
        import types

        module = types.SimpleNamespace(
            FONT_SIZE="big",
            CURSOR_STYLE="wave",
            CURSOR_BLINK=1,
            SCROLL_LINES=-2,
            MIN_FONT_SIZE=80,
            ZOOM_STEP_PERCENT=25,
        )
        values = browser_terminal.load_settings(module)
        defaults = browser_terminal.SETTING_DEFAULTS
        for name in ("FONT_SIZE", "CURSOR_STYLE", "CURSOR_BLINK", "SCROLL_LINES", "MIN_FONT_SIZE", "MAX_FONT_SIZE"):
            self.assertEqual(values[name], defaults[name], name)
        self.assertEqual(values["ZOOM_STEP_PERCENT"], 25)

    def test_the_settings_reach_the_page_and_a_caller_still_wins(self):
        chosen = {**browser_terminal.SETTING_DEFAULTS, "FONT_SIZE": 18, "SCROLL_LINES": 3, "ZOOM_STEP_PERCENT": 20}
        chosen["COLORS"] = {"red": "#ff0000"}
        with mock.patch.object(browser_terminal, "load_settings", return_value=chosen):
            config = browser_terminal.complete_config({"theme": {"red": "#aa0000"}}, ["prog.exe"])
        self.assertEqual(config["font"]["size"], 18)
        self.assertEqual(config["scroll"], 3)
        self.assertAlmostEqual(config["options"]["zoomStep"], 1.2)
        self.assertEqual(config["theme"]["red"], "#aa0000")  # the caller's theme over settings.py's colors
        self.assertIs(config["wrap_output"], True)
        self.assertIs(browser_terminal.complete_config({"wrap_output": False}, ["prog.exe"])["wrap_output"], False)


class OpenInEditorTest(unittest.TestCase):
    """Paths clicked in the output: an editor, never the file's own Windows association."""

    # typing.override requires Python 3.12; keep this override dependency-free on 3.8.
    def setUp(self):  # pyrefly: ignore[missing-override-decorator]
        # Opening starts a thread that looks for the new window; these tests start no real window.
        patcher = mock.patch.object(terminal_session, "focus_when_shown")
        self.focus = patcher.start()
        self.addCleanup(patcher.stop)

    def test_vs_code_opens_the_file_at_its_line(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "main.py"
            file.write_text("print(1)\n", encoding="utf-8")
            with mock.patch.object(terminal_session, "_vscode", return_value="C:\\Code\\Code.exe"), mock.patch.object(
                browser_terminal.subprocess, "Popen"
            ) as popen, mock.patch("os.startfile", create=True) as startfile:
                terminal_session.open_in_editor(str(file), 9)
            self.assertEqual(popen.call_args[0][0], ["C:\\Code\\Code.exe", "--goto", f"{file}:9"])
            startfile.assert_not_called()  # it would run a .py file
            self.focus.assert_called_once_with("main.py", terminal_session.VSCODE_EXECUTABLES)

    def test_without_vs_code_notepad_opens_it(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "main.py"
            file.write_text("print(1)\n", encoding="utf-8")
            with mock.patch.object(terminal_session, "_vscode", return_value=None), mock.patch.object(
                browser_terminal.subprocess, "Popen"
            ) as popen:
                terminal_session.open_in_editor(str(file), 9)
            self.assertTrue(popen.call_args[0][0][0].lower().endswith("notepad.exe"))
            self.focus.assert_called_once_with("main.py", ("notepad.exe",))

    def test_a_path_that_is_no_file_opens_nothing(self):
        with mock.patch.object(browser_terminal.subprocess, "Popen") as popen:
            terminal_session.open_in_editor("C:\\does\\not\\exist.py", 1)
        popen.assert_not_called()


@unittest.skipUnless(os.name == "nt", "Windows only")
class StandaloneTest(unittest.TestCase):
    def test_a_copy_of_the_folder_runs_on_its_own(self):
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder) / "terminal_copy"
            shutil.copytree(str(PACKAGE), str(copy))
            # -I: no current folder, no PYTHONPATH, so nothing of the launcher can be imported.
            # The test's own interpreter with fixed arguments.
            completed = subprocess.run(  # noqa: S603
                [PYTHON, "-I", "-S", str(copy), "--help"], capture_output=True, text=True, timeout=60, check=False
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertIn("--title", completed.stdout)

    def test_the_package_imports_only_itself_and_the_standard_library(self):
        import ast

        own = {path.stem for path in PACKAGE.glob("*.py")}
        for path in PACKAGE.glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names = [alias.name.split(".")[0] for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    names = [node.module.split(".")[0]]
                else:
                    continue
                for name in names:
                    self.assertTrue(name in own or name in STDLIB, f"{path.name} imports {name}")


@unittest.skipUnless(os.name == "nt", "Windows only")
class PageButtonsTest(unittest.TestCase):
    def test_live_prefix_preferences_are_written_only_for_managed_wrappers(self):
        with tempfile.TemporaryDirectory() as folder:
            request = Path(folder) / "ui.jsonl"
            session = self.session(ui_file=str(request), prefix_controls=True)
            session.handle_message(1, json.dumps({"t": "p", "printPrefix": False, "inputPrefix": True}).encode())
            path = request.with_suffix(".preferences.json")
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"printPrefix": False, "inputPrefix": True})
            path.unlink()
            session.config["prefix_controls"] = False
            session.handle_message(1, json.dumps({"t": "p", "printPrefix": True}).encode())
            self.assertFalse(path.exists())

    def test_application_status_survives_a_reconnect(self):
        session = self.session()
        with mock.patch.object(session, "broadcast") as broadcast:
            session._apply_ui_request({"status": "failure"})
            broadcast.assert_called_once_with({"t": "status", "status": "failure"})
        session.ever_connected.set()
        page = mock.Mock()
        session.connect(page)
        self.assertEqual(page.send_json.call_args_list[0].args[0]["status"], "failure")

    def test_standalone_toolbar_can_be_selected_and_validates_names(self):
        session = self.session(buttons=["info", "view"])
        self.assertEqual(session.config["buttons"], ["info", "view"])
        with self.assertRaisesRegex(ValueError, "buttons"):
            self.session(buttons=["unsupported"])

    """The page's clear and open buttons, handled by the host."""

    # typing.override requires Python 3.12; keep this override dependency-free on 3.8.
    def setUp(self):  # pyrefly: ignore[missing-override-decorator]
        # Opening starts a thread that looks for the new window; these tests start no real window.
        patcher = mock.patch.object(terminal_session, "focus_when_shown")
        self.focus = patcher.start()
        self.addCleanup(patcher.stop)

    def session(self, **config: Any) -> Any:
        return browser_terminal.Session(browser_terminal.complete_config(config, ["prog.exe", "a b"]))

    def test_explicit_title_is_broadcast_and_kept_for_reconnect(self):
        session = self.session()
        with mock.patch.object(session, "broadcast") as broadcast:
            session._apply_ui_request({"title": "[Finished] App"})
        self.assertEqual(session.config["title"], "[Finished] App")
        broadcast.assert_called_once_with({"t": "title", "title": "[Finished] App"})

    def test_icon_message_embeds_the_file_for_server_shutdown(self):
        session = self.session()
        with tempfile.TemporaryDirectory() as folder:
            icon = Path(folder, "success.ico")
            icon.write_bytes(b"example icon")
            with mock.patch.object(session, "broadcast") as broadcast:
                session._apply_ui_request({"icon": str(icon)})
        message = broadcast.call_args.args[0]
        self.assertEqual(base64.b64decode(message["url"].split(",", 1)[1]), b"example icon")
        self.assertEqual(message["v"], 1)

    def test_info_updates_replace_values_and_keep_other_fields_on_reconnect(self):
        session = self.session(info=[["Project", "tool"], ["Current log file", "starting..."]])
        with tempfile.TemporaryDirectory() as folder:
            request_file = Path(folder) / "ui.jsonl"
            with mock.patch.dict(os.environ, {ui.ENV_VAR: str(request_file)}):
                ui.request(info={"Current log file": "run-123.log", "Working folder": "work"})
            with mock.patch.object(session, "broadcast") as broadcast:
                session.read_ui_requests(request_file)
        expected = [["Project", "tool"], ["Current log file", "run-123.log"], ["Working folder", "work"]]
        self.assertEqual(session.config["info"], expected)
        broadcast.assert_called_once_with({"t": "info", "info": expected})
        session.ever_connected.set()  # No browser-window search is needed for this reconnect.
        page = mock.Mock()
        session.connect(page)
        self.assertEqual(page.send_json.call_args_list[0].args[0]["info"], expected)

    def test_explicit_foreground_request_does_not_depend_on_input_preferences(self):
        with tempfile.TemporaryDirectory() as folder:
            request_file = Path(folder, "ui.jsonl")
            with mock.patch.dict(os.environ, {ui.ENV_VAR: str(request_file)}):
                ui.request(foreground=True)
            self.assertEqual(json.loads(request_file.read_text(encoding="utf-8")), {"foreground": True})
        session = self.session()
        session.window = 123
        session.front_on_input = False
        with mock.patch.object(session, "broadcast") as broadcast, mock.patch.object(
            terminal_session, "bring_to_front"
        ) as front:
            session._apply_ui_request({"foreground": True})
        broadcast.assert_called_once_with({"t": "front"})
        front.assert_called_once_with(123)

    def test_invalid_info_updates_do_not_replace_existing_fields(self):
        session = self.session(info=[["Project", "tool"]])
        invalid_updates: List[object] = [["not a mapping"], {"Project": None}, {1: "not a label"}]
        with mock.patch.object(session, "broadcast") as broadcast:
            for info in invalid_updates:
                session._apply_ui_request({"info": info})
        self.assertEqual(session.config["info"], [["Project", "tool"]])
        broadcast.assert_not_called()

    def test_a_button_opens_only_the_path_from_the_config(self):
        with tempfile.TemporaryDirectory() as folder:
            code = Path(folder) / "main.py"
            code.write_text("print(1)\n", encoding="utf-8")
            session = self.session(code_file=str(code), log_path=folder)
            with mock.patch.object(terminal_session, "open_in_editor") as editor, mock.patch.object(
                browser_terminal.subprocess, "Popen"
            ) as popen:
                # A path sent along by the page is ignored: the host opens what it was told to.
                session.handle_message(1, json.dumps({"t": "open", "what": "code", "path": "C:\\x.bat"}).encode())
                session.handle_message(1, json.dumps({"t": "open", "what": "logs"}).encode())
                session.handle_message(1, json.dumps({"t": "open", "what": "settings"}).encode())  # none given
                session.handle_message(1, json.dumps({"t": "open", "what": "C:\\x.bat"}).encode())
            editor.assert_called_once_with(str(code))
            ((command,), _) = popen.call_args
            self.assertTrue(command[0].lower().endswith("explorer.exe"))
            self.assertEqual(command[1:], [folder])
            self.assertEqual(popen.call_count, 1)
            self.focus.assert_called_once_with(Path(folder).name, ("explorer.exe",))

    def test_the_logs_button_selects_this_runs_log_once_it_is_named(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "log 1.txt"
            log.write_text("x", encoding="utf-8")
            session = self.session(log_path=folder)
            with tempfile.TemporaryDirectory() as requests:
                request_file = Path(requests) / "ui.jsonl"
                with mock.patch.dict(os.environ, {ui.ENV_VAR: str(request_file)}):
                    ui.request(log_file=str(log))
                with mock.patch.object(session, "broadcast"):
                    session.read_ui_requests(request_file)
            with mock.patch.object(browser_terminal.subprocess, "Popen") as popen:
                session.handle_message(1, b'{"t": "open", "what": "logs"}')
            ((command,), _) = popen.call_args
            self.assertTrue(command.endswith(f' /select,"{log}"'), command)
            self.focus.assert_called_once_with(Path(folder).name, ("explorer.exe",))

    def test_a_clicked_notification_brings_the_browser_window_to_the_front(self):
        session = self.session()
        with mock.patch.object(terminal_session, "bring_to_front") as front:
            session.handle_message(1, b'{"t": "front"}')  # the window is not known yet
            session.window = 1234
            session.handle_message(1, b'{"t": "front"}')
        front.assert_called_once_with(1234)

    def test_crash_logs_button_uses_only_the_configured_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            session = self.session(crash_log_path=folder)
            with mock.patch.object(browser_terminal.subprocess, "Popen") as popen:
                session.handle_message(1, json.dumps({"t": "open", "what": "crash_logs", "path": "C:\\x.bat"}).encode())
            ((command,), _) = popen.call_args
            self.assertTrue(command[0].lower().endswith("explorer.exe"))
            self.assertEqual(command[1:], [folder])
            self.assertEqual(popen.call_count, 1)
        with mock.patch.object(terminal_session, "open_path") as open_path:
            self.session().handle_message(1, b'{"t": "open", "what": "crash_logs"}')
        open_path.assert_not_called()

    def test_clearing_forgets_the_output_for_every_page(self):
        session = self.session()
        session.history.extend(b"old output\r\n")
        with mock.patch.object(session, "broadcast") as broadcast:
            session.handle_message(1, b'{"t": "clear"}')
        self.assertEqual(bytes(session.history), b"")
        broadcast.assert_called_once_with({"t": "clear"})

    def test_the_info_panel_lists_the_command_unless_told_otherwise(self):
        config = browser_terminal.complete_config({"cwd": "C:\\work"}, ["prog.exe", "a b"])
        self.assertEqual(config["info"], [["Command", 'prog.exe "a b"'], ["Working folder", "C:\\work"]])
        config = browser_terminal.complete_config({"info": [["Python", "C:\\py.exe"]]}, ["prog.exe"])
        self.assertEqual(config["info"], [["Python", "C:\\py.exe"]])


class StalledPageTest(unittest.TestCase):
    """A page that stops reading must stop neither the program nor the other pages."""

    def test_the_others_go_on_and_the_page_catches_up_when_it_reads_again(self):
        session = browser_terminal.Session(browser_terminal.complete_config({}, ["prog.exe"]))
        session.ever_connected.set()  # no browser window is looked for
        blocks = [bytes([65 + number % 26]) * 65536 + b"\n" for number in range(100)]
        console = mock.Mock()
        console.read.side_effect = [*blocks, b"the end", b""]
        pages = []
        for _ in range(2):
            server_end, page_end = socket.socketpair()
            self.addCleanup(server_end.close)
            self.addCleanup(page_end.close)
            client = web_server.WebSocket(server_end, session.replay)
            session.connect(client)
            page = PageClient.__new__(PageClient)
            page.socket, page.output = page_end, b""
            page.messages = []
            pages.append(page)
        stalled, healthy = pages
        threading.Thread(target=healthy._read, daemon=True).start()
        with mock.patch.object(web_server, "STALL_SECONDS", 0.3):
            pump = threading.Thread(target=session.pump_output, args=(console,), daemon=True)
            pump.start()
            pump.join(20)
            self.assertFalse(pump.is_alive(), "the page that does not read stopped the output")
        self.assertTrue(healthy.wait_for(b"the end"))
        self.assertEqual(healthy.output, b"".join(blocks) + b"the end")
        # Still connected: a program whose only page looks closed would be ended.
        self.assertEqual(len(session.clients), 2)
        session.broadcast({"t": "exit", "code": 0})
        threading.Thread(target=stalled._read, daemon=True).start()
        self.assertTrue(stalled.wait_for(b"the end"))
        self.assertTrue(stalled.output.endswith(bytes(session.history)))
        self.assertEqual(stalled.output.count(b"the end"), 1)
        deadline = time.monotonic() + 5
        while len(stalled.messages) < 3 and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual([message["t"] for message in stalled.messages], ["hello", "clear", "exit"])


@unittest.skipUnless(os.name == "nt", "Windows only")
class FocusOpenedWindowTest(unittest.TestCase):
    """The window opened for a clicked file or folder comes to the front once it shows."""

    def run_focus(self, windows: List[int]) -> mock.Mock:
        found = mock.Mock(side_effect=windows + [0] * 100)

        def run_at_once(target: Callable[[], None], daemon: bool) -> mock.Mock:
            return mock.Mock(start=target)  # the waiting thread, run in this one instead

        with mock.patch.object(terminal_session, "window_of_program", found), mock.patch.object(
            terminal_session, "bring_to_front"
        ) as front, mock.patch.object(terminal_session, "FOCUS_WAIT_SECONDS", 1), mock.patch.object(
            browser_terminal.threading, "Thread", side_effect=run_at_once
        ):
            terminal_session.focus_when_shown("main.py", ("Code.exe",))
        found.assert_called_with("main.py", {"code.exe"})
        return front

    def test_the_window_is_raised_once_it_appears(self):
        self.run_focus([0, 0, 777]).assert_called_once_with(777)

    def test_no_window_means_nothing_is_raised(self):
        self.run_focus([]).assert_not_called()

    def test_windows_are_matched_by_program_and_title(self):
        hwnd = pseudoconsole.window_of_program("", {"explorer.exe"})
        if hwnd:  # Explorer's taskbar is always there on a desktop session
            self.assertEqual(pseudoconsole._program_of_window(hwnd), "explorer.exe")
        self.assertEqual(pseudoconsole.window_of_program("no window has this title 9f3c", {"explorer.exe"}), 0)


@unittest.skipUnless(os.name == "nt", "Windows process counters")
class ResourceTest(unittest.TestCase):
    def test_tree_counts_children_but_not_a_reused_parent_id(self):
        # 7 started 5; 9 names 5 as parent but is older: its real parent ended and 5 was reused.
        readings = {5: (100, 0, 10, 0), 7: (150, 0, 20, 0), 9: (50, 0, 40, 0), 11: (160, 0, 80, 0)}
        pairs = [(5, 1), (7, 5), (9, 5), (11, 7), (0, 0)]
        tree = resources.tree_readings(5, pairs, readings.get)
        self.assertEqual(sorted(tree), [5, 7, 11])
        self.assertEqual(resources.tree_readings(3, pairs, readings.get), {})

    def test_rates_count_only_processes_seen_in_both_samples(self):
        now = [10.0]
        readings: Dict[int, Tuple[int, int, int, int]] = {5: (100, 0, 1000, 0)}
        sampler = resources.ResourceSampler(5, pairs=lambda: [(7, 5)], read=readings.get, clock=lambda: now[0], cpus=2)
        self.assertEqual(sampler.sample(), {"cpu": None, "memory": 1000, "io": None, "processes": 1})
        # 2 s later: 5 used 1 s of CPU (one of two cores half the time) and moved 4 MB; the new
        # child 7 brings its earlier CPU time and I/O, which are not counted.
        now[0] = 12.0
        readings.update({5: (100, 10_000_000, 1500, 4_000_000), 7: (150, 50_000_000, 500, 9_000_000)})
        self.assertEqual(sampler.sample(), {"cpu": 25.0, "memory": 2000, "io": 2_000_000, "processes": 2})
        del readings[5]
        self.assertIsNone(sampler.sample())

    def test_real_sample_adds_up_a_busy_child(self):
        busy = """import sys, time
from pathlib import Path

if sys.stdin.buffer.read(1):
    end = time.process_time() + 0.25
    while time.process_time() < end:
        pass
    Path(sys.argv[1]).touch()
    sys.stdin.buffer.read(1)
"""
        starter = "import subprocess, sys; subprocess.run([sys.executable, '-c', *sys.argv[1:]], check=True)"
        with tempfile.TemporaryDirectory() as folder:
            completed = Path(folder) / "cpu-work-done"
            with subprocess.Popen(  # noqa: S603 - fixed test programs
                [PYTHON, "-c", starter, busy, str(completed)], stdin=subprocess.PIPE
            ) as process:
                # The unit test covers core-count normalization. Here measure one core so rounding
                # does not hide the sample on many-core machines.
                sampler = resources.ResourceSampler(process.pid, cpus=1)
                deadline = time.monotonic() + 15
                first = sampler.sample()
                while first is not None and first["processes"] < 2 and time.monotonic() < deadline:
                    time.sleep(0.02)
                    first = sampler.sample()
                self.assertIsNotNone(first)
                self.assertGreaterEqual(first["processes"], 2, "the baseline must include the child")
                stdin = process.stdin
                self.assertIsNotNone(stdin)
                stdin.write(b"x")  # start the CPU work after both processes have a baseline
                stdin.flush()
                deadline = time.monotonic() + 15
                while not completed.exists() and process.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertTrue(completed.exists(), "the child did not finish its CPU work")
                second = sampler.sample()  # the child waits for EOF before exiting
                self.assertIsNotNone(second)
                self.assertGreaterEqual(second["processes"], 2)
                self.assertGreater(second["memory"], 1_000_000)
                self.assertGreater(second["cpu"], 0)


class PageClient:
    """The page's side of the WebSocket: binary output collected, JSON messages listed."""

    def __init__(self, port: int, path: str, origin: str = "", host_name: str = "127.0.0.1") -> None:
        self.host = f"{host_name}:{port}"
        self.socket = socket.create_connection(("127.0.0.1", port), timeout=30)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        request = (
            f"GET {path} HTTP/1.1\r\nHost: {self.host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nOrigin: {origin or 'http://' + self.host}\r\n\r\n"
        )
        self.socket.sendall(request.encode("ascii"))
        head = b""
        while b"\r\n\r\n" not in head:
            head += self.socket.recv(1)
        self.status = int(head.split(b" ", 2)[1])
        self.output = b""
        self.messages: List[Dict[str, Any]] = []
        if self.status == 101:
            threading.Thread(target=self._read, daemon=True).start()

    def _receive(self, count: int) -> bytes:
        data = b""
        while len(data) < count:
            chunk = self.socket.recv(count - len(data))
            if not chunk:
                raise EOFError
            data += chunk
        return data

    def _frame(self) -> Tuple[int, bytes]:
        first, second = self._receive(2)
        length = second & 0x7F
        if length == 126:
            length = struct.unpack("!H", self._receive(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", self._receive(8))[0]
        return first & 0x0F, self._receive(length)

    def _read(self) -> None:
        try:
            while True:
                opcode, payload = self._frame()
                if opcode == 2:
                    self.output += payload
                elif opcode == 1:
                    self.messages.append(json.loads(payload))
                else:
                    return
        except (OSError, EOFError):
            return

    def send(self, message: Dict[str, Any]) -> None:
        payload = json.dumps(message).encode("utf-8")
        mask = os.urandom(4)
        header = (
            struct.pack("!BB", 0x81, 0x80 | len(payload))
            if len(payload) < 126
            else struct.pack("!BBH", 0x81, 0xFE, len(payload))
        )
        self.socket.sendall(header + mask + bytes(byte ^ mask[i % 4] for i, byte in enumerate(payload)))

    def wait_for(self, text: Union[str, bytes], seconds: float = 20) -> bool:
        """Match visible text across terminal control sequences, or raw bytes for escape tests."""
        deadline = time.monotonic() + seconds
        while True:
            if isinstance(text, str):
                if text in _visible_text(self.output):
                    return True
            elif text in self.output:
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.02)

    def close(self) -> None:
        self.socket.close()


@unittest.skipUnless(os.name == "nt", "Windows only")
class HostTest(unittest.TestCase):
    def setUp(self) -> None:  # pyrefly: ignore[missing-override-decorator]
        # A restricted runner can bind a socket while denying client connections to it.
        try:
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                listener.listen()
                with socket.create_connection(listener.getsockname(), timeout=1):
                    pass
        except PermissionError as error:
            self.skipTest(f"local WebSocket tests require loopback socket access ({error})")

        # Report an unexpected dialog as a test failure instead of blocking a host thread.
        dialogs = mock.patch.object(browser_terminal.user32, "MessageBoxW", return_value=1)
        message_box = dialogs.start()
        self.addCleanup(dialogs.stop)
        self.addCleanup(message_box.assert_not_called)
        timeout = mock.patch.object(browser_terminal, "CONNECT_TIMEOUT_SECONDS", 20)
        timeout.start()
        self.addCleanup(timeout.stop)

    def test_hide_keeps_program_running_and_allows_reconnection(self):
        path, port, result = self.start(
            "name = input('ready? '); print('resumed ' + name, flush=True)", confirm_on_close="hide"
        )
        with mock.patch.object(browser_terminal, "RECONNECT_GRACE_SECONDS", 0.1):
            page = PageClient(port, path + "ws")
            page.send({"t": "r", "c": 80, "r": 24})
            # ConPTY may encode the prompt's trailing space as a cursor movement.
            self.assertTrue(page.wait_for("ready?"), page.output)
            page.socket.shutdown(socket.SHUT_RDWR)
            page.close()
            time.sleep(0.8)
            self.assertNotIn("code", result)
            reconnected = PageClient(port, path + "ws")
            self.addCleanup(reconnected.close)
            reconnected.send({"t": "i", "d": "Bob\r"})
            self.assertTrue(reconnected.wait_for("resumed Bob"), reconnected.output)
            deadline = time.monotonic() + 10
            while "code" not in result and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertEqual(result.get("code"), 0)

    def start(self, program: str, **settings: Any) -> Tuple[str, int, Dict[str, int]]:
        """Run program in the host; returns (token path, port, {"code": ...} once it ended)."""
        run_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, run_dir, True)
        self.run_dir = Path(run_dir)
        urls: List[str] = []

        def open_browser(url: str, hidden_env_prefixes: Tuple[str, ...] = ()) -> None:
            urls.append(url)

        def find_window(_session: object) -> None:
            """No window is ever found without a browser: do not wait for one."""

        patcher = mock.patch.object(browser_terminal, "open_browser", open_browser)
        patcher.start()
        self.addCleanup(patcher.stop)
        finder = mock.patch.object(browser_terminal.Session, "find_window", find_window)
        finder.start()
        self.addCleanup(finder.stop)
        config: Dict[str, Any] = {"title": "T", "state_dir": run_dir, **settings}
        result: Dict[str, int] = {}
        thread = threading.Thread(
            target=lambda: result.setdefault("code", browser_terminal.run(config, [PYTHON, "-c", program])),
            daemon=True,
        )
        thread.start()
        self.addCleanup(thread.join, 40)
        deadline = time.monotonic() + 20
        while not urls and time.monotonic() < deadline:
            time.sleep(0.02)
        self.url = urls[0]
        host, path = urls[0][len("http://") :].split("/", 1)
        return "/" + path, int(host.rsplit(":", 1)[1]), result

    def test_a_fixed_address_is_used_and_a_busy_port_skipped(self):
        taken = self._busy_port_with_free_neighbor()
        path, port, _ = self.start(
            "import time; time.sleep(30)", host_name="my-tool.localhost", port=taken, key="fixed-key-123456"
        )
        self.assertEqual(path, "/fixed-key-123456/")
        self.assertEqual(port, taken + 1)
        self.assertEqual(self.url, f"http://my-tool.localhost:{taken + 1}/fixed-key-123456/")
        # The page under its .localhost name may connect, as under 127.0.0.1.
        page = PageClient(port, path + "ws", host_name="my-tool.localhost")
        self.addCleanup(page.close)
        self.assertEqual(page.status, 101)
        other = PageClient(port, path + "ws", host_name="evil.example")
        self.addCleanup(other.close)
        self.assertEqual(other.status, 404)

    def test_a_program_runs_in_a_real_console(self):
        path, port, result = self.start(PROGRAM)
        page = PageClient(port, path + "ws")
        self.addCleanup(page.close)
        self.assertEqual(page.status, 101)
        page.send({"t": "r", "c": 100, "r": 30})
        self.assertTrue(page.wait_for("name? "), page.output)
        text = " ".join(_visible_text(page.output).split())
        self.assertIn("tty True True", text, page.output)
        # The program started at the page's size, not at a default one that would be redrawn later.
        self.assertIn("size 100 30", text)
        self.assertIn("äöü €", text)
        page.send({"t": "i", "d": "Bob\r"})
        self.assertTrue(page.wait_for("hi Bob, waiting for Ctrl+C"), page.output)
        # Icon and color requests of the launcher processes reach the page.
        icon = str(self.run_dir / "icon.ico")
        (self.run_dir / "browser-ui.jsonl").write_text(
            json.dumps({"colors": {"background": "#000000", "foreground": "#FFFFFF"}})
            + "\n"
            + json.dumps({"icon": icon})
            + "\n"
            + json.dumps({"notify": '"main.py" failed: ValueError', "failed": True})
            + "\n",
            encoding="utf-8",
        )
        # A path clicked in the output opens in the editor, at its line.
        with mock.patch.object(terminal_session, "open_in_editor") as opened:
            page.send({"t": "o", "path": "C:\\x\\main.py", "line": 9})
            deadline = time.monotonic() + 5
            while not opened.called and time.monotonic() < deadline:
                time.sleep(0.02)
        opened.assert_called_once_with("C:\\x\\main.py", 9)
        # Ctrl+C typed in the page is a KeyboardInterrupt in the program.
        page.send({"t": "i", "d": "\x03"})
        self.assertTrue(page.wait_for("interrupted"), page.output)
        deadline = time.monotonic() + 20
        while "code" not in result and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual(result.get("code"), 3)
        time.sleep(0.2)
        kinds = [message["t"] for message in page.messages]
        self.assertEqual(kinds[0], "hello")
        self.assertIn({"t": "colors", "colors": {"background": "#000000", "foreground": "#FFFFFF"}}, page.messages)
        self.assertIn({"t": "icon", "v": 1}, page.messages)
        self.assertIn({"t": "notify", "text": '"main.py" failed: ValueError', "failed": True}, page.messages)
        exit_message = page.messages[-1]
        self.assertEqual((exit_message["t"], exit_message["code"]), ("exit", 3))
        started = next(m["at"] for m in page.messages if m["t"] == "started")
        self.assertLessEqual(abs(started / 1000 - time.time()), 60)
        self.assertGreaterEqual(exit_message["at"], started)

    def test_a_busy_server_refuses_none_of_a_pages_connections(self):
        # A page opens about ten connections at once; one refused script leaves it blank.
        early = opener.listen(0)
        self.addCleanup(early.close)
        server = browser_terminal.start_server(0, http.server.BaseHTTPRequestHandler)
        self.addCleanup(server.server_close)
        for listener in (early, server.socket):  # nothing accepts on either of them
            for _ in range(30):
                client = socket.create_connection(listener.getsockname(), timeout=5)
                self.addCleanup(client.close)

    def test_a_page_opened_before_the_host_runs_is_served_on_its_socket(self):
        taken = self._busy_port_with_free_neighbor()
        listener = opener.listen(taken)
        port = listener.getsockname()[1]
        self.assertEqual(port, taken + 1)
        run_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, run_dir, True)
        config = {"title": "T", "state_dir": run_dir, "host_name": "127.0.0.1", "key": "early-key-123456"}
        result: Dict[str, int] = {}
        with mock.patch.object(browser_terminal, "open_browser") as opened, mock.patch.object(
            browser_terminal.Session, "find_window"
        ):
            thread = threading.Thread(
                target=lambda: result.setdefault(
                    "code", browser_terminal.run(config, [PYTHON, "-c", "print('served', flush=True)"], listener)
                ),
                daemon=True,
            )
            thread.start()
            self.addCleanup(thread.join, 40)
            page = PageClient(port, "/early-key-123456/ws")
            self.addCleanup(page.close)
            self.assertEqual(page.status, 101)
            page.send({"t": "r", "c": 80, "r": 24})
            self.assertTrue(page.wait_for("served"), page.output)
            deadline = time.monotonic() + 20
            while "code" not in result and time.monotonic() < deadline:
                time.sleep(0.05)
        self.assertEqual(result.get("code"), 0)
        opened.assert_not_called()

    def test_with_ready_env_var_the_program_starts_before_the_page_and_gets_its_size(self):
        program = (
            "import os, sys, time\n"
            "ready = os.environ['MY_READY']\n"
            "open(os.path.join(os.path.dirname(ready), 'started'), 'w').close()\n"
            "while not os.path.exists(ready):\n"
            "    time.sleep(0.01)\n"
            "size = os.get_terminal_size()\n"
            "print('size', size.columns, size.lines, flush=True)\n"
        )
        path, port, result = self.start(program, ready_env_var="MY_READY")
        deadline = time.monotonic() + 20
        while not (self.run_dir / "started").exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue((self.run_dir / "started").exists(), "the program did not start before a page connected")
        self.assertFalse((self.run_dir / "console-ready").exists())
        page = PageClient(port, path + "ws")
        self.addCleanup(page.close)
        page.send({"t": "r", "c": 100, "r": 30})
        self.assertTrue(page.wait_for("size 100 30"), page.output)
        deadline = time.monotonic() + 20
        while "code" not in result and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual(result.get("code"), 0)

    def test_only_the_page_may_connect(self):
        path, port, result = self.start("import time; time.sleep(30)")
        foreign = PageClient(port, path + "ws", origin="http://example.com")
        self.addCleanup(foreign.close)
        self.assertEqual(foreign.status, 403)
        guessed = PageClient(port, "/wrong-token/ws")
        self.addCleanup(guessed.close)
        self.assertEqual(guessed.status, 404)
        # The real page connects, then the window closes: the program ends like in a closed console.
        with mock.patch.object(browser_terminal, "RECONNECT_GRACE_SECONDS", 0.3):
            page = PageClient(port, path + "ws")
            page.wait_for(b"\x1b[", 10)
            page.close()
            deadline = time.monotonic() + 30
            while "code" not in result and time.monotonic() < deadline:
                time.sleep(0.05)
        self.assertIn("code", result)

    def _busy_port_with_free_neighbor(self) -> int:
        # Windows often assigns consecutive ephemeral ports to parallel Python runs.
        # Claim separate pairs below the dynamic range and keep the first port occupied.
        for port in range(31000, 33000, 2):
            busy = socket.socket()
            try:
                busy.bind(("127.0.0.1", port))
                with socket.socket() as neighbor:
                    neighbor.bind(("127.0.0.1", port + 1))
            except OSError:
                busy.close()
                continue
            self.addCleanup(busy.close)
            return port
        raise OSError("No available pair of loopback ports")


# --- Private helpers ---

# OSC (ended by BEL or ST) and CSI sequences: ConPTY may put a window title or a cursor
# change anywhere in the output, even in the middle of a printed line.
# It may also skip a blank cell with a cursor move instead of printing a space.
_CURSOR_MOVE = re.compile(r"\x1b\[[0-9;]*[CGH]")
_ESCAPE_SEQUENCE = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-?]*[ -/]*[@-~]")


def _visible_text(output: bytes) -> str:
    return _ESCAPE_SEQUENCE.sub("", _CURSOR_MOVE.sub(" ", output.decode("utf-8", "replace")))


if __name__ == "__main__":
    unittest.main()
