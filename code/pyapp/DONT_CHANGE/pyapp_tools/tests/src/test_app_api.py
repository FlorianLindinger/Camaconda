"""DONT_CHANGE/app_api.py ("import pyapp_api"): the helpers main.py can use, with and without the launcher."""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from typing import Any, Callable, List, Optional, Tuple
from unittest import mock
from urllib.parse import unquote

import support  # noqa: F401 - makes the template importable
from project_location import CODE, DONT_CHANGE

# isort: split

from pyapp.DONT_CHANGE import app_api, pyapp_settings
from pyapp.DONT_CHANGE.scripts import runtime_state
from pyapp.DONT_CHANGE.scripts.app_api import app_api_support
from pyapp.DONT_CHANGE.scripts.env import local_packages
from pyapp.DONT_CHANGE.scripts.standalone import power

WRAPPER = DONT_CHANGE / "scripts" / "runtime" / "script_wrapper.py"


class ContractTests(unittest.TestCase):
    def test_the_public_names_are_the_protected_ones_and_callable(self):
        self.assertEqual(sorted(app_api.__all__), sorted(pyapp_settings.PROTECTED_APP_API_NAMES))
        for name in app_api.__all__:
            self.assertTrue(callable(getattr(app_api, name)), name)

    def test_the_forwarder_in_code_exposes_the_same_names(self):
        # Apps keep their copy when the launcher is updated: the star import takes newer helpers too.
        import importlib.util

        forwarder = (CODE / "pyapp_api.py").read_text(encoding="utf-8")
        self.assertIn("from pyapp.DONT_CHANGE.app_api import *", forwarder)
        # A project's own Ruff stays quiet, whether or not its rules include F401/F403.
        self.assertIn("# ruff: noqa: F401, F403, RUF100", forwarder)
        spec = importlib.util.spec_from_file_location("pyapp_api_forwarder_probe", CODE / "pyapp_api.py")
        if spec is None or spec.loader is None:
            self.fail("the forwarder cannot be loaded as a module")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(sorted(name for name in app_api.__all__ if hasattr(module, name)), sorted(app_api.__all__))


@unittest.skipUnless(os.name == "posix", "Linux")
class LinuxApiTests(unittest.TestCase):
    """Every function returns on Linux instead of raising. test_linux.py runs this class."""

    def test_every_function_can_be_called(self):
        code = """
import contextlib, json, sys, webbrowser
import pyapp_api as p
webbrowser.open = lambda *_args, **_options: True
def state():
    profile = p.open_user_state(1, defaults={"a": 1})
    profile.values["a"] = 2
    profile.save()
    return p.open_user_state(1).values["a"] == 2
def awake():
    with p.keep_awake(display=True):
        return True
special = {
    "on_stop": lambda: p.on_stop(lambda: None), "on_close": lambda: p.on_close(lambda: True),
    "on_shutdown_requested": lambda: p.on_shutdown_requested(lambda: None),
    "on_settings_changed": lambda: p.on_settings_changed(lambda: None),
    "on_new_start": lambda: p.on_new_start(lambda *_: None),
    "keep_awake": awake, "open_user_state": state, "set_title": lambda: p.set_title("x"),
    "set_progress": lambda: p.set_progress(0.5), "set_overlay": lambda: p.set_overlay(None),
    "set_shutdown_status": lambda: p.set_shutdown_status("x"), "notify": lambda: p.notify("a", "b"),
    "message_box": lambda: p.message_box("x"), "ask_yes_no": lambda: p.ask_yes_no("x?") is False,
    "report_error": lambda: p.report_error(ValueError("x")), "report_issue": lambda: p.report_issue("bug", title="t"),
    "check_for_update": lambda: p.check_for_update("no repository", "1.0"),
    "add_packages": lambda: p.add_packages("six"), "install_packages": lambda: p.install_packages("six"),
    "remove_packages": lambda: p.remove_packages("six"),
}
failed = {}
for name in p.__all__:
    if name[0].isupper():
        continue
    try:
        if special.get(name, getattr(p, name))() is False and name in ("open_user_state", "ask_yes_no"):
            failed[name] = "wrong result"
    except Exception as error:
        failed[name] = repr(error)
print("FAILED " + json.dumps(failed))
"""
        with tempfile.TemporaryDirectory() as home:
            result = subprocess.run(  # noqa: S603
                [sys.executable, "-B", "-c", code],
                cwd=str(CODE),
                env={**os.environ, "HOME": home, "XDG_DATA_HOME": ""},
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            self.assertIn("FAILED {}", result.stdout, result.stderr)
            self.assertTrue((Path(home) / ".local" / "share").is_dir())


class WithoutLauncherTests(unittest.TestCase):
    """python main.py: every launcher feature does nothing and returns a neutral value."""

    def setUp(self):  # pyrefly: ignore[missing-override-decorator]
        patcher = mock.patch.object(app_api, "_launched", False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_direct_runtime_info_uses_developer_settings_and_ignores_inherited_launch_values(self):
        import platform

        settings = types.SimpleNamespace(program_name="Lab", app_version=" 1.2 ")
        with mock.patch("pyapp.developer_settings", settings, create=True), mock.patch.dict(
            os.environ, PROGRAM_NAME="parent", APP_VERSION="parent", LOG_PATH="other.log"
        ), mock.patch("importlib.metadata.distributions") as scan:
            info = app_api.runtime_info()
            scan.assert_not_called()
        self.assertIsInstance(info, app_api.RuntimeInfo)
        self.assertEqual((info.app_name, info.app_version, info.launch_mode), ("Lab", "1.2", "direct"))
        self.assertFalse(info.launched)
        self.assertEqual((info.python_version, info.python_executable), (platform.python_version(), sys.executable))
        self.assertEqual(
            (info.app_dir, info.project_dir, info.environment_dir), (str(CODE), str(CODE.parent), sys.prefix)
        )
        data = json.loads(json.dumps(info.as_dict()))
        for key in (
            "log_path",
            "launcher_version",
            "packages",
            "instance_id",
            "started_at",
            "start_directory",
            "crash_log_dir",
        ):
            self.assertIsNone(data[key])

    def test_runtime_packages_are_optional_and_snapshot_copies_are_independent(self):
        distributions = [
            types.SimpleNamespace(metadata={"Name": "camera-sdk"}, version="3.1"),
            types.SimpleNamespace(metadata={}, version="unknown"),
        ]
        with mock.patch("importlib.metadata.distributions", return_value=distributions), mock.patch(
            "pyapp.developer_settings", types.SimpleNamespace(), create=True
        ), mock.patch.object(sys, "argv", ["experiment.py"]):
            info = app_api.runtime_info(include_packages=True)
        self.assertEqual(info.app_name, "experiment")
        self.assertIsNone(info.app_version)
        data = info.as_dict()
        self.assertEqual(json.loads(json.dumps(data))["packages"], {"camera-sdk": "3.1"})
        self.assertIsNot(data["packages"], info.packages)

    def test_data_folder_follows_the_storage_mode_and_stays_inside(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            s = types.SimpleNamespace(
                program_name="Lab", app_version="1", user_state_id="", user_data_folder=str(root / "mine")
            )
            with mock.patch("pyapp.DONT_CHANGE.scripts.settings.config.settings", return_value=s), mock.patch.object(
                pyapp_settings, "GENERATED_DIR", str(root / "generated")
            ):
                for mode, base in (
                    ("installed", root / "mine"),
                    ("prompt_installed", root / "mine"),
                    ("portable", root / "generated" / "app-data"),
                ):
                    with self.subTest(mode=mode):
                        s.user_state_mode = mode
                        exports = app_api.data_folder("exports")
                        self.assertTrue(exports.is_dir())
                        self.assertEqual(exports, app_api.data_folder() / "exports")
                        self.assertIn(base, exports.parents)
                for outside in ("..", "../other", str(root)):
                    with self.subTest(outside=outside), self.assertRaises(ValueError):
                        app_api.data_folder(outside)

    def test_launcher_features_do_nothing(self):
        self.assertFalse(app_api.launched())
        app_api.on_shutdown_requested(lambda: self.fail("unexpected shutdown"))
        app_api.set_shutdown_status("unused")
        app_api.shutdown_complete()
        self.assertFalse(app_api.notify("title", "text"))
        self.assertFalse(app_api.set_progress(0.5))
        self.assertFalse(app_api.set_overlay(None))
        self.assertFalse(app_api.highlight("error"))
        self.assertFalse(app_api.flash())
        self.assertFalse(app_api.bring_to_front())
        self.assertFalse(app_api.minimize_to_tray())
        self.assertFalse(app_api.close_to_tray())
        self.assertFalse(app_api.confirm_close())
        self.assertEqual(
            app_api.close_behavior(), {"to_tray": False, "on_close": False, "question": None, "confirm_on_close": ""}
        )
        self.assertFalse(app_api.on_close(lambda: True))
        self.assertEqual(app_api.instance_count(), 0)
        self.assertFalse(app_api.open_log())
        self.assertFalse(app_api.open_crash_logs())
        self.assertFalse(app_api.set_title("Working"))
        self.assertFalse(app_api.on_settings_changed(lambda: None))
        self.assertFalse(app_api.reset_settings())
        self.assertIsNone(app_api.report_error(ValueError("x")))
        self.assertIsNone(app_api.restart())  # returns instead of ending the app
        self.assertFalse(app_api.on_new_start(lambda arguments, folder: None))
        self.assertFalse(app_api.add_packages("requests"))
        self.assertFalse(app_api.remove_packages("requests", permanent=False))
        with mock.patch.object(power, "set_awake") as request:
            with app_api.keep_awake(display=True):
                pass
            request.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows windows")
    def test_on_close_decides_and_its_answer_comes_before_the_question(self):
        import ctypes

        from pyapp.DONT_CHANGE.scripts.app_api import app_api_support

        root, hwnd, closed = self.tk_window()
        answers = [False, True]  # e.g. "Save changes?" cancelled, then saved
        with mock.patch.dict(app_api_support._close_hook, {}, clear=True), mock.patch.object(
            app_api_support, "_yes", return_value=True
        ) as asked:
            app_api_support.confirm_close(hwnd, "Close App?", "App")
            app_api_support.on_close(hwnd, lambda: answers.pop(0))
            self.assertTrue(app_api_support.close_behavior()["on_close"])
            ctypes.windll.user32.SendMessageW(hwnd, 0x0010, 0, 0)  # the X: the callback says no
            root.update()
            self.assertEqual(closed, [])
            asked.assert_not_called()  # no question after the callback kept the window
            ctypes.windll.user32.SendMessageW(hwnd, 0x0010, 0, 0)  # yes, then the question (Yes)
            root.update()
            self.assertEqual(closed, [True])
            asked.assert_called_once()

    def test_a_failing_function_records_the_reason_once(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "diagnostics.log"
            with mock.patch("pyapp.DONT_CHANGE.scripts.diagnostics.DIAGNOSTICS_LOG_PATH", str(log)), mock.patch.object(
                app_api, "_launched", True
            ), mock.patch.object(app_api.support, "_noted_failures", set()), mock.patch.object(
                app_api.support, "instance_count", side_effect=OSError("registry unreadable")
            ):
                self.assertEqual([app_api.instance_count(), app_api.instance_count()], [0, 0])
            text = log.read_text(encoding="utf-8")
        self.assertEqual(text.count("pyapp_api: instance_count"), 1)
        self.assertIn("registry unreadable", text)

    def test_instance_count_counts_the_running_launcher_records(self):
        from pyapp.DONT_CHANGE.scripts import runtime_state

        with mock.patch.object(app_api, "_launched", True), mock.patch.object(
            runtime_state.ProcessRegistry, "records", return_value=([{"pid": 1}, {"pid": 2}], 0)
        ):
            self.assertEqual(app_api.instance_count(), 2)

    def test_notify_via_the_tray_uses_a_temporary_tray_icon(self):
        from pyapp.DONT_CHANGE.scripts.standalone import system_tray

        with self.assertRaises(ValueError):
            app_api.notify("title", via="balloon")  # reported also without the launcher
        with mock.patch.object(app_api, "_launched", True), mock.patch.object(
            system_tray, "show_balloon", return_value=True
        ) as balloon, mock.patch("pyapp.DONT_CHANGE.scripts.desktop.win_notifications.show") as toast:
            self.assertTrue(app_api.notify("Copied", "to the clipboard", via="tray"))
        toast.assert_not_called()
        self.assertEqual(balloon.call_args.args[1:3], ("Copied", "to the clipboard"))
        self.assertIsNone(balloon.call_args.args[4])  # no open_path: a click opens nothing

    @unittest.skipUnless(os.name == "nt", "Windows sessions")
    def test_sign_out_and_shutdown_run_the_stop_callbacks(self):
        import ctypes

        runtime = str(DONT_CHANGE / "scripts" / "runtime")
        with mock.patch.object(sys, "path", [runtime, *sys.path]):
            from pyapp.DONT_CHANGE.scripts.runtime import script_wrapper
        ran = threading.Event()
        with mock.patch.object(script_wrapper, "run_stop_callbacks", side_effect=ran.set):
            script_wrapper.app_stop.watch_session_end(script_wrapper.run_stop_callbacks)
            user = ctypes.windll.user32
            user.FindWindowExW.restype = ctypes.c_void_p
            user.FindWindowExW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p]

            def own_session_window() -> Optional[int]:
                # Another process (a running app, a parallel test) may have a window of this class too.
                found = user.FindWindowExW(None, None, "PyAppSessionEnd", None)
                while found:
                    pid = ctypes.c_ulong()
                    user.GetWindowThreadProcessId(ctypes.c_void_p(found), ctypes.byref(pid))
                    if pid.value == os.getpid():
                        return found
                    found = user.FindWindowExW(None, ctypes.c_void_p(found), "PyAppSessionEnd", None)
                return None

            deadline = time.monotonic() + 5
            hwnd = None
            while not hwnd and time.monotonic() < deadline:
                hwnd = own_session_window()
                time.sleep(0.05)
            self.assertTrue(hwnd, "the hidden session window was not created")
            user.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
            self.assertEqual(user.SendMessageW(hwnd, 0x0011, 0, 0), 1)  # WM_QUERYENDSESSION: never refused
            self.assertFalse(ran.is_set())
            user.SendMessageW(hwnd, 0x0016, 0, 0)  # WM_ENDSESSION, but the end was cancelled
            self.assertFalse(ran.is_set())
            user.SendMessageW(hwnd, 0x0016, 1, 0)  # WM_ENDSESSION: the session ends
            self.assertTrue(ran.wait(2))

    def test_help_and_github_page_open_what_the_settings_name(self):
        s = types.SimpleNamespace(help_url_or_path="https://example.com/help", github_repository="me/app")
        with mock.patch("pyapp.DONT_CHANGE.scripts.settings.config.settings", return_value=s), mock.patch.object(
            app_api.support, "open_address", return_value=True
        ) as opened:
            self.assertTrue(app_api.open_help())
            self.assertTrue(app_api.open_github_page())
        addresses = [call.args[0] for call in opened.call_args_list]
        self.assertEqual(addresses, ["https://example.com/help", "https://github.com/me/app"])
        self.assertFalse(app_api.support.open_address(""))

    def test_a_compiled_app_knows_its_version_and_pages(self):
        info = {
            "version": "1.2",
            "build": "PyInstaller, single file",
            "help": "",
            "github": "https://github.com/me/app",
        }
        program = types.SimpleNamespace(NAME="My App", INFO=info)
        with mock.patch.object(app_api, "_compiled_program", return_value=program), mock.patch.object(
            app_api.support.os, "startfile", create=True
        ) as opened, mock.patch.object(app_api.support.os, "name", "nt"):
            self.assertFalse(app_api.open_help())
            self.assertTrue(app_api.open_github_page())
            shown = app_api.runtime_info()
        opened.assert_called_once_with("https://github.com/me/app")
        self.assertEqual((shown.app_name, shown.app_version, shown.build), ("My App", "1.2", info["build"]))

    def test_open_log_selects_this_runs_log_and_open_crash_logs_creates_the_folder(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(app_api, "_launched", True), mock.patch.object(
            subprocess, "Popen"
        ) as popen, mock.patch("os.startfile", create=True) as startfile:
            log = Path(folder) / "logs" / "log.txt"
            log.parent.mkdir()
            log.write_text("x")
            crash_logs = Path(folder) / "crash logs"
            environment = {"LOG_DIR": str(log.parent), "LOG_PATH": str(log), "CRASH_LOG_DIR": str(crash_logs)}
            with mock.patch.dict(os.environ, environment):
                self.assertTrue(app_api.open_log())
                self.assertTrue(app_api.open_crash_logs())
            self.assertIn(f'/select,"{log}"', popen.call_args.args[0])
            self.assertTrue(crash_logs.is_dir())  # like the shortcut: created before it opens
            startfile.assert_called_once_with(str(crash_logs))
            with mock.patch.dict(os.environ, {"LOG_DIR": "", "LOG_PATH": "", "CRASH_LOG_DIR": ""}):
                self.assertFalse(app_api.open_log())  # logging off for this run
                self.assertFalse(app_api.open_crash_logs())

    def test_the_recent_output_keeps_only_the_last_lines_and_cuts_long_ones(self):
        from pyapp.DONT_CHANGE.scripts.app_api import app_api_support as api_support

        with mock.patch.object(api_support, "_output", api_support.deque(maxlen=0)), mock.patch.object(
            api_support, "_partial_line", [""]
        ):
            api_support.record_output("ignored while off\n")
            api_support.record_output_lines(3)
            for number in range(10):
                api_support.record_output(f"line {number}\n")
            api_support.record_output("x" * 5000 + "\npartial")  # a crazy print and an unfinished line
            lines = api_support.recent_output()
        self.assertEqual(lines[:2], ["line 8", "line 9"])
        self.assertEqual(len(lines[2]), api_support.OUTPUT_LINE_LIMIT)
        self.assertEqual(lines[3], "partial")

    def test_the_problem_report_is_cleaned_before_anything_leaves(self):
        from pyapp.DONT_CHANGE.scripts.github import issues

        # Fake secret and personal data, built from parts so this file itself passes the leak check.
        token = "ghp_" + "a" * 36
        home, mail = "C:\\Users\\" + "bob", "bob" + "@company.com"
        output = [f"token {token}", f"{home}\\Documents\\data.csv not found", f"mail {mail}"]
        text = issues.problem_report("bug", system={"App": "Example"}, output=output, private=["Secret Project"])
        for leaked in (token, "bob", "company.com"):
            self.assertNotIn(leaked, text)
        self.assertIn("%USERPROFILE%\\Documents\\data.csv", text)
        self.assertIn("App: Example", text)
        self.assertNotIn("Last output", issues.problem_report("feature", system={}, output=output))
        self.assertEqual(issues.problem_report("bug", system={}, output=output, lines=1).count("\n"), 1)

    def test_home_folders_with_spaces_are_removed_completely(self):
        from pyapp.DONT_CHANGE.scripts.standalone.leak_patterns import clean_text

        users = "C:\\" + "Users\\"
        with mock.patch.dict(os.environ, {"USERPROFILE": users + "Anna Maria Beck", "HOME": "/data/Anna Beck"}):
            for text, expected in (
                (users + "Other Person\\x.txt", "%USERPROFILE%\\x.txt"),
                (repr(users + "Other Person\\x.txt"), "'%USERPROFILE%\\\\x.txt'"),
                ((users + "Other Person\\x.txt").replace("\\", "/"), "%USERPROFILE%/x.txt"),
                (users + "bob and D:\\y", "%USERPROFILE% and D:\\y"),
            ):
                self.assertEqual(clean_text(text), expected)
            home = os.environ["USERPROFILE" if os.name == "nt" else "HOME"]
            short = "%USERPROFILE%" if os.name == "nt" else "~"
            # Also where no further folder tells where the name ends.
            self.assertEqual(clean_text(f"No access: {home}"), f"No access: {short}")
            self.assertEqual(clean_text(f"{home} is full"), f"{short} is full")
            if os.name == "nt":
                self.assertEqual(clean_text(repr(home).upper()), "'%USERPROFILE%'")

    def test_unquoted_passwords_and_ip_addresses_are_replaced_in_shared_text(self):
        from pyapp.DONT_CHANGE.scripts.standalone.leak_patterns import clean_text

        value = "hunter" + "2"
        long_value = "abcdef0123" * 3
        jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJl"  # {"alg":"HS256"}, {"sub":"1"}, "signature"
        for text, expected in (
            (f"token={long_value} next", "token=**** next"),
            (f"TOKEN: {long_value}", "TOKEN: ****"),
            (f"{{'accessToken': '{long_value}', 'x': 1}}", "{'accessToken': '****', 'x': 1}"),
            (f"tool --token {long_value} --fast", "tool --token **** --fast"),
            ("https://x.y/?token=abc123&a=1", "https://x.y/?token=****&a=1"),
            (f"DB_PASS={value}", "DB_PASS=****"),
            ("Cookie: session=abc; theme=dark\nHost: x", "Cookie: ****\nHost: x"),
            ("{'Cookie': 'session=abc; b=2', 'X': 1}", "{'Cookie': ****, 'X': 1}"),
            (f"got {jwt} here", "got eyJh**** here"),
            ("hf_" + "aB3" * 11 + " used", "hf_a**** used"),
            (f"DB_PASSWORD={value} next", "DB_PASSWORD=**** next"),
            (f"{{'password': '{value}', 'x': 1}}", "{'password': ****, 'x': 1}"),
            (f"tool --password {value} --fast", "tool --password **** --fast"),
            (f"Authorization: Bearer {value}", "Authorization: Bearer ****"),
            (f"https://example.org/?api_key={value}&x=1", "https://example.org/?api_key=****&x=1"),
            ("connection to 192.168.0.7:80 and 8.8.8.8.", "connection to <ip>:80 and <ip>."),
            ("Address:  10.0.0.5", "Address:  <ip>"),
            ("[2001:db8::5]:80", "[<ip>]:80"),
        ):
            with self.subTest(text=text):
                self.assertEqual(clean_text(text), expected)
        for text in (
            "connect(password=password, x=1)",
            "def login(password: str, token=None)",
            "hide_password=True, password_length: 12",
            "unexpected token: foo",
            "Unexpected token: ILLEGAL_CHARACTER_IN_NAME",
            "max_tokens=4096, tokens: 1234567890123456",
            "cookie: not found",
            "http://127.0.0.1:8765 and ::1",
            "numpy==1.2.3.4, version 1.2.3.4, Windows-11-10.0.26300-SP0",
            "data[1::2] at 12:30:45",
        ):
            with self.subTest(text=text):
                self.assertEqual(clean_text(text), text)

    def test_an_app_can_hide_its_own_texts_in_shared_reports(self):
        from pyapp.DONT_CHANGE.scripts.standalone import leak_patterns

        home = "C:\\Users\\" + "bob"
        with mock.patch.object(leak_patterns, "HIDDEN", set()), mock.patch.dict(
            os.environ, {"USERPROFILE": home, "USERNAME": "bob"}
        ):
            app_api.hide_in_reports("Example GmbH", "Li", " ")
            app_api.hide_in_reports(home + "\\Clinic")
            for text, expected in (
                ("D:\\EXAMPLE gmbh\\x.csv", "D:\\<hidden>\\x.csv"),
                ("Li opened a Line", "<hidden> opened a Line"),
                (home + "\\Clinic\\x", "<hidden>\\x"),
                (repr(home + "\\Clinic\\x"), "'<hidden>\\\\x'"),
            ):
                with self.subTest(text=text):
                    self.assertEqual(leak_patterns.clean_text(text), expected)
            self.assertEqual(
                leak_patterns.without_hidden("I use 10.0.0.1 at Example GmbH"), "I use 10.0.0.1 at <hidden>"
            )

    def test_report_issue_opens_the_prefilled_form_and_copies_the_full_report(self):
        from pyapp.DONT_CHANGE.scripts.app_api import app_api_support as api_support

        with self.assertRaises(ValueError):
            app_api.report_issue("question")  # reported also without the launcher
        s = types.SimpleNamespace(github_repository="you/app", program_name="Example")
        output = ["working", "C:\\Users\\" + "bob" + "\\file.txt failed"]  # built from parts: see above
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(app_api, "_launched", True), mock.patch(
            "pyapp.DONT_CHANGE.scripts.settings.config.settings", return_value=s
        ), mock.patch.object(api_support, "recent_output", return_value=output), mock.patch(
            "webbrowser.open", return_value=True
        ) as browser, mock.patch(
            "pyapp.DONT_CHANGE.scripts.standalone.clipboard.copy_to_clipboard"
        ) as clipboard, mock.patch.object(api_support, "DONT_CHANGE", Path(folder)), mock.patch.object(
            api_support, "show_in_explorer"
        ) as explorer:
            self.assertTrue(app_api.report_issue("bug", title="Crash on save", description="It crashed"))
            url = unquote(browser.call_args.args[0])
            self.assertTrue(
                url.startswith("https://github.com/you/app/issues/new?template=bug.yml&title=Crash on save")
            )
            self.assertIn("what-happened=It crashed", url)
            self.assertIn("&version=App: Example, Launcher: PyApp-Template", url)
            self.assertIn("file.txt failed", url)
            self.assertIn("Packages: ", clipboard.call_args.args[0])  # only the full report has room for them
            self.assertNotIn("bob", url)
            self.assertIn("file.txt failed", clipboard.call_args.args[0])
            self.assertTrue(app_api.report_issue("feature", attach="folder"))
            self.assertIn("template=feature.yml", browser.call_args.args[0])
            self.assertNotIn("log=", browser.call_args.args[0])  # no output for a wish
            explorer.assert_not_called()
            self.assertTrue(app_api.report_issue("either", attach="folder"))
            saved = Path(explorer.call_args.args[1])
            self.assertEqual(saved.parent, Path(folder) / "tmp" / "reports")
            self.assertNotIn("bob", saved.read_text(encoding="utf-8"))
            s.github_repository = "https://example.org/form"
            self.assertTrue(app_api.report_issue("bug"))
            self.assertTrue(browser.call_args.args[0].startswith("https://example.org/form?"))

    def test_an_update_is_a_newer_release_only(self):
        from pyapp.DONT_CHANGE.scripts.github import update_check

        latest = {"version": "1.3.0", "date": "2026-11-30", "url": "https://github.com/you/app/releases/tag/v1.3.0"}
        with mock.patch.object(update_check, "fetch_latest", return_value=latest) as fetch:
            self.assertEqual(app_api.check_for_update("you/app", "v1.2.9"), latest)  # works without the launcher
            self.assertIsNone(app_api.check_for_update("you/app", "1.3.0"))
            self.assertIsNone(app_api.check_for_update("you/app", "not a version"))
        fetch.assert_called_with("you/app")
        with mock.patch.object(update_check, "fetch_latest", return_value=None):
            self.assertIsNone(app_api.check_for_update("you/app", "1.0"))  # offline, or no release yet
        # A repository that is not "owner/name" never becomes part of the address.
        self.assertIsNone(update_check.fetch_latest("you/app?x=1"))

    def tk_window(self) -> Tuple[Any, int, List[bool]]:
        """A real Tk window: (root, its frame's handle, a list that gets True once it really closes)."""
        try:
            import tkinter
        except ImportError:
            self.skipTest("no Tkinter in this Python")
        closed: List[bool] = []
        root = tkinter.Tk()

        def destroy() -> None:
            if not closed:  # a failed test: the window is still there
                root.destroy()

        self.addCleanup(destroy)
        root.protocol("WM_DELETE_WINDOW", lambda: (closed.append(True), root.destroy()))
        root.update()
        return root, int(root.wm_frame(), 16), closed

    @unittest.skipUnless(os.name == "nt", "Windows windows")
    def test_close_to_tray_keeps_the_window_until_stop(self):
        import ctypes

        from pyapp.DONT_CHANGE.scripts.app_api import app_api_support

        root, hwnd, closed = self.tk_window()
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(
            app_api_support, "tray_controller"
        ), mock.patch.dict(app_api_support._close_hook, {}, clear=True):
            stop_request = Path(folder) / "stop"
            app_api_support.close_to_tray(hwnd, "App", "icon.ico", str(stop_request))
            self.assertEqual(app_api_support.close_behavior(), {"to_tray": True, "on_close": False, "question": None})
            ctypes.windll.user32.SendMessageW(hwnd, 0x0010, 0, 0)  # the X
            root.update()
            self.assertEqual(closed, [])  # minimized, for the tray, instead of closed
            self.assertTrue(ctypes.windll.user32.IsIconic(hwnd))
            stop_request.write_text("stop")  # what the Stop shortcut writes first
            ctypes.windll.user32.SendMessageW(hwnd, 0x0010, 0, 0)
            root.update()
            self.assertEqual(closed, [True])

    @unittest.skipUnless(os.name == "nt", "Windows windows")
    def test_confirm_close_asks_until_turned_off(self):
        import ctypes

        from pyapp.DONT_CHANGE.scripts.app_api import app_api_support

        root, hwnd, closed = self.tk_window()
        with mock.patch.dict(app_api_support._close_hook, {}, clear=True), mock.patch.object(
            app_api_support, "_yes", side_effect=[False, True]
        ) as asked:
            app_api_support.confirm_close(hwnd, "Close App?", "App")
            self.assertEqual(
                app_api_support.close_behavior(), {"to_tray": False, "on_close": False, "question": "Close App?"}
            )
            ctypes.windll.user32.SendMessageW(hwnd, 0x0010, 0, 0)  # the X, answered No
            root.update()
            self.assertEqual(closed, [])
            app_api_support.confirm_close(hwnd, None, "App")  # e.g. after saving: no more question
            ctypes.windll.user32.SendMessageW(hwnd, 0x0010, 0, 0)
            root.update()
            self.assertEqual(closed, [True])
        self.assertEqual(asked.call_count, 1)

    def test_wrong_arguments_are_still_reported(self):
        with mock.patch.object(app_api, "_launched", True), self.assertRaises(ValueError):
            app_api.set_progress(0.5, state="green")
        with self.assertRaises(ValueError):
            app_api.message_box("text", kind="question")
        with mock.patch.object(app_api, "_launched", True), self.assertRaises(ValueError):
            app_api.highlight("purple")


@unittest.skipUnless(os.name == "nt", "Windows power state")
class BatteryTests(unittest.TestCase):
    def test_only_a_known_battery_state_counts(self):
        for answered, ac_line, expected in ((1, 0, True), (1, 1, False), (1, 255, False), (0, 0, False)):
            kernel = mock.Mock()
            kernel.GetSystemPowerStatus.return_value = answered
            status = power._PowerStatus(ac_line)
            with self.subTest(answered=answered, ac_line=ac_line), mock.patch.object(
                power.ctypes, "WinDLL", return_value=kernel
            ), mock.patch.object(power, "_PowerStatus", return_value=status):
                self.assertIs(app_api.on_battery(), expected)

    def test_windows_answers(self):
        self.assertIsInstance(app_api.on_battery(), bool)


@unittest.skipUnless(os.name == "nt", "Windows power requests")
@mock.patch.object(app_api, "_launched", True)
class KeepAwakeTests(unittest.TestCase):
    def test_inner_exception_restores_the_outer_system_request(self):
        with mock.patch.object(power, "set_awake") as request:
            with app_api.keep_awake():
                request.assert_called_with(True, False)
                with self.assertRaisesRegex(ValueError, "snapshot"), app_api.keep_awake(display=True):
                    request.assert_called_with(True, True)
                    raise ValueError("snapshot")
                request.assert_called_with(True, False)
            request.assert_called_with(False, False)

    def test_overlapping_operations_can_finish_out_of_order(self):
        with mock.patch.object(
            power, "set_awake"
        ) as request, contextlib.ExitStack() as first, contextlib.ExitStack() as second:
            first.enter_context(app_api.keep_awake(display=True))
            second.enter_context(app_api.keep_awake(display=True))
            with app_api.keep_awake():
                request.assert_called_with(True, True)
                first.close()
                request.assert_called_with(True, True)
                second.close()
                request.assert_called_with(True, False)
            request.assert_called_with(False, False)

    def test_failed_display_request_does_not_leak_into_later_operations(self):
        with mock.patch.object(power, "set_awake") as request:
            with app_api.keep_awake():
                request.side_effect = OSError("denied")
                with self.assertRaises(OSError), app_api.keep_awake(display=True):
                    self.fail("failed request entered the block")
                request.side_effect = None
            request.assert_called_with(False, False)

    def test_worker_does_not_inherit_the_main_threads_display_request(self):
        from concurrent.futures import ThreadPoolExecutor

        def work() -> None:
            with app_api.keep_awake():
                request.assert_called_with(True, False)
            request.assert_called_with(False, False)

        with mock.patch.object(power, "set_awake") as request, ThreadPoolExecutor(max_workers=1) as pool:
            with app_api.keep_awake(display=True):
                pool.submit(work).result(timeout=5)
            request.assert_called_with(False, False)


class PackageTests(unittest.TestCase):
    """add_packages / remove_packages: which uv commands run, and what is refused."""

    def run_change(
        self,
        function: Callable[..., bool],
        *names: str,
        imported: Tuple[str, ...] = (),
        codes: Optional[List[int]] = None,
        **options: object,
    ) -> Tuple[bool, List[List[str]], int]:
        commands: List[List[str]] = []
        results = list(codes or [])

        def fake_uv(arguments: List[str], check: bool = True) -> Tuple[int, str, str]:
            commands.append(list(arguments))
            return (results.pop(0) if results else 0), "", ""

        with tempfile.TemporaryDirectory() as folder:
            python = Path(folder) / "python.exe"
            python.write_text("", encoding="utf-8")
            with mock.patch.object(app_api, "_launched", True), mock.patch.object(
                pyapp_settings, "VENV_PYTHON_EXE", str(python)
            ), mock.patch.object(
                pyapp_settings, "LOCAL_PACKAGES_PATH", str(Path(folder) / "local.json")
            ), mock.patch.object(pyapp_settings, "ENVIRONMENT_LOCK_PATH", str(Path(folder) / "env.lock")), mock.patch(
                "pyapp.DONT_CHANGE.scripts.env.uv.run_uv_captured", side_effect=fake_uv
            ), mock.patch(
                "pyapp.DONT_CHANGE.scripts.env.pyproject.reconcile_pyproject"
            ) as reconcile, mock.patch.object(
                app_api_support, "imported_distributions", return_value=list(imported)
            ), mock.patch("builtins.print"):
                done = function(*names, **options)
        return done, [command[:2] for command in commands], reconcile.call_count

    def test_local_diagnostics_include_versions_without_vendor_paths(self):
        with mock.patch("pyapp.DONT_CHANGE.scripts.settings.config.all_packages", return_value=[]), mock.patch.object(
            local_packages, "read", return_value={"camera": "private/camera-1-py3-none-any.whl"}
        ), mock.patch("importlib.metadata.version", return_value="1"):
            report = app_api_support._package_versions(types.SimpleNamespace())
        self.assertIn("camera==1 (local)", report)
        self.assertNotIn("private", report)

    def test_project_source_blocks_project_changes_but_allows_temporary_installs(self):
        source = types.SimpleNamespace(requirements_path="../../pyproject.toml")
        with mock.patch("pyapp.DONT_CHANGE.scripts.settings.config.settings", return_value=source):
            for change in (app_api.add_packages, app_api.remove_packages):
                self.assertEqual(self.run_change(change, "camera"), (False, [], 0))
            self.assertEqual(
                self.run_change(app_api.install_packages, "camera", scope="temporary"), (True, [["pip", "install"]], 0)
            )

    def test_explicit_scopes_keep_the_legacy_commands(self):
        for scope, commands in (
            ("temporary", [["pip", "install"]]),
            ("project", [["add", "--no-sync"], ["sync", "--locked"]]),
        ):
            done, actual, _ = self.run_change(app_api.install_packages, "camera", scope=scope)
            self.assertTrue(done)
            self.assertEqual(actual, commands)
        with self.assertRaises(ValueError):
            app_api.install_packages("camera", scope="unknown")
        with self.assertRaises(ValueError):
            app_api.add_packages("camera", scope="local", permanent=False)

    def test_local_changes_commit_only_after_success_and_forget_by_normalized_name(self):
        with tempfile.TemporaryDirectory() as folder:
            manifest = Path(folder) / "local.json"
            with mock.patch.object(app_api, "_launched", True), mock.patch.multiple(
                pyapp_settings,
                LOCAL_PACKAGES_PATH=str(manifest),
                ENVIRONMENT_LOCK_PATH=str(Path(folder) / "lock"),
                VENV_PYTHON_EXE=sys.executable,
            ), mock.patch.object(local_packages, "run_uv_captured") as uv, mock.patch("builtins.print"):
                uv.return_value = (0, "", "")
                self.assertTrue(app_api.install_packages("Camera_SDK>=1", scope="local"))
                self.assertTrue(app_api.add_packages("camera-sdk>=2", scope="local"))
                self.assertEqual(json.loads(manifest.read_text(encoding="utf-8")), {"packages": ["camera-sdk>=2"]})
                uv.side_effect = [(0, "core==1", ""), (1, "", "conflict")]
                self.assertFalse(app_api.install_packages("incompatible", scope="local"))
                self.assertEqual(local_packages.read(), {"camera-sdk": "camera-sdk>=2"})
                self.assertTrue(app_api.remove_packages("camera.sdk", scope="local"))
                self.assertEqual(local_packages.read(), {})

    def test_permanent_add_records_then_installs(self):
        done, commands, reconciled = self.run_change(app_api.add_packages, "requests", "numpy>=2")
        self.assertTrue(done)
        self.assertEqual(commands, [["add", "--no-sync"], ["sync", "--locked"]])
        self.assertEqual(reconciled, 2)  # before (settings edits) and after (copy into developer_settings.py)

    def test_permanent_add_whose_install_fails_stays_recorded(self):
        done, commands, _ = self.run_change(app_api.add_packages, "requests", codes=[0, 1])
        self.assertFalse(done)
        self.assertEqual(commands, [["add", "--no-sync"], ["sync", "--locked"]])

    def test_temporary_changes_only_install_or_uninstall(self):
        done, commands, reconciled = self.run_change(app_api.add_packages, "requests", permanent=False)
        self.assertTrue(done)
        self.assertEqual((commands, reconciled), ([["pip", "install"]], 0))
        done, commands, _ = self.run_change(app_api.remove_packages, "requests", permanent=False)
        self.assertEqual((done, commands), (True, [["pip", "uninstall"]]))

    def test_imported_packages_are_not_uninstalled(self):
        done, commands, _ = self.run_change(
            app_api.remove_packages, "requests", imported=("requests",), permanent=False
        )
        self.assertEqual((done, commands), (False, []))
        done, commands, _ = self.run_change(app_api.remove_packages, "requests", "six", imported=("requests",))
        self.assertTrue(done)  # recorded; requests stays installed until the sync dev tool
        self.assertEqual(commands, [["remove", "--no-sync"], ["pip", "uninstall"]])

    def test_names_are_checked_before_anything_runs(self):
        for names in ((), ("",), ("-r", "requirements.txt")):
            with self.subTest(names=names), self.assertRaises(ValueError):
                app_api.add_packages(*names)

    def test_imported_distributions_finds_loaded_modules(self):
        from importlib import metadata

        files = ["fake_dist_mod/__init__.py", "fake_dist_mod-1.0.dist-info/METADATA", "../../Scripts/fake.exe"]
        distribution = mock.Mock(files=files, read_text=mock.Mock(return_value=None))

        def find(name: str) -> Any:
            if name != "fake-dist":
                raise metadata.PackageNotFoundError(name)
            return distribution

        with mock.patch.object(metadata, "distribution", side_effect=find):
            self.assertEqual(app_api_support.imported_distributions(["fake-dist>=1", "missing"]), [])
            with mock.patch.dict(sys.modules, {"fake_dist_mod.sub": types.ModuleType("fake_dist_mod.sub")}):
                self.assertEqual(app_api_support.imported_distributions(["fake-dist>=1", "missing"]), ["fake-dist>=1"])


class StopCallbackTests(unittest.TestCase):
    def test_all_callbacks_run_once_in_order_even_if_one_fails(self):
        calls: List[str] = []

        def failing() -> None:
            calls.append("failing")
            raise RuntimeError("callback broke")

        callbacks: List[object] = []
        with mock.patch.object(app_api, "_stop_callbacks", callbacks), mock.patch("traceback.print_exc"):
            app_api.on_stop(lambda: calls.append("first"))
            app_api.on_stop(failing)
            app_api.on_stop(lambda: calls.append("last"))
            app_api._run_stop_callbacks()
            app_api._run_stop_callbacks()  # a second trigger (e.g. X after Ctrl+C) runs nothing again
        self.assertEqual(calls, ["first", "failing", "last"])


class ResetSettingsTests(unittest.TestCase):
    def setUp(self):  # pyrefly: ignore[missing-override-decorator]
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.settings, self.defaults = self.root / "settings.py", self.root / "default_settings.py"
        self.settings.write_bytes(b"value = 5\r\n")
        self.defaults.write_bytes(b"value = 1\r\n")

    def reset(self, compiled: Any = None) -> bool:
        def data_folder(name: str) -> Path:
            (self.root / "data" / name).mkdir(parents=True, exist_ok=True)
            return self.root / "data" / name

        with mock.patch.object(app_api, "_launched", compiled is None), mock.patch.object(
            app_api, "_compiled_program", return_value=compiled
        ), mock.patch.object(app_api, "data_folder", data_folder), mock.patch.dict(
            app_api._launch, settings_defaults=str(self.defaults)
        ), mock.patch.dict(os.environ, USER_SETTINGS_PATH=str(self.settings)):
            return app_api.reset_settings()

    def backups(self) -> List[bytes]:
        return sorted(file.read_bytes() for file in self.root.glob("data/settings backups/settings *.py"))

    def test_every_reset_keeps_the_users_file_and_restores_the_defaults(self):
        for content in (b"value = 5\r\n", b"value = 6\r\n"):  # twice within a second: two backups
            self.settings.write_bytes(content)
            self.assertTrue(self.reset())
            self.assertEqual(self.settings.read_bytes(), b"value = 1\r\n")
        self.assertTrue(self.reset())  # already the defaults: no third backup
        self.assertEqual(self.backups(), [b"value = 5\r\n", b"value = 6\r\n"])
        self.assertEqual(list(self.root.glob("*.tmp")), [])

    def test_a_deleted_file_comes_back(self):
        self.settings.unlink()
        self.assertTrue(self.reset())
        self.assertEqual(self.settings.read_bytes(), b"value = 1\r\n")

    def test_a_compiled_app_uses_its_built_in_defaults(self):
        self.assertTrue(self.reset(mock.Mock(SETTINGS_PATH=str(self.settings), SETTINGS_CONTENTS=b"value = 2\n")))
        self.assertEqual(self.settings.read_bytes(), b"value = 2\n")
        self.assertEqual(self.backups(), [b"value = 5\r\n"])

    def test_without_separate_defaults_nothing_changes(self):
        self.defaults.unlink()
        self.assertFalse(self.reset())
        self.defaults = self.settings  # an app without default_settings.py
        self.assertFalse(self.reset())
        self.assertEqual((self.settings.read_bytes(), self.backups()), (b"value = 5\r\n", []))

    def test_without_a_backup_the_settings_stay(self):
        (self.root / "data").write_text("a file, so no backup folder can be made", encoding="utf-8")
        with mock.patch.object(app_api_support, "note_failure") as noted:
            self.assertFalse(self.reset())
        noted.assert_called_once_with("reset_settings")
        self.assertEqual(self.settings.read_bytes(), b"value = 5\r\n")


class SettingsWatchTests(unittest.TestCase):
    def test_saving_the_settings_file_reloads_settings_and_calls_back(self):
        called = threading.Event()

        def change_at_once(_path: Path, on_change: Callable[[], None]) -> None:
            on_change()  # instead of waiting for the file to be saved

        with tempfile.TemporaryDirectory() as folder:
            settings_file = Path(folder, "settings.py")
            settings_file.write_text("value = 1\n", encoding="utf-8")
            with mock.patch.object(app_api, "_launched", True), mock.patch.dict(
                os.environ, {"USER_SETTINGS_PATH": str(settings_file)}
            ), mock.patch.object(app_api_support, "watch_file", side_effect=change_at_once), mock.patch.object(
                app_api_support, "reload_settings_module"
            ) as reload:
                self.assertTrue(app_api.on_settings_changed(called.set))
            reload.assert_called_once_with(settings_file)
        self.assertTrue(called.is_set())

    def test_the_watcher_notices_a_saved_file(self):
        changed = threading.Event()
        with tempfile.TemporaryDirectory() as folder:
            watched = Path(folder, "settings.py")
            watched.write_text("value = 1\n", encoding="utf-8")
            app_api_support.watch_file(watched, changed.set, interval=0.05)
            time.sleep(0.2)
            watched.write_text("value = 2\n", encoding="utf-8")
            os.utime(watched, (time.time() + 5, time.time() + 5))  # a clearly newer modification time
            self.assertTrue(changed.wait(5), "the change was not noticed")


class ForwardedStartTests(unittest.TestCase):
    def test_a_cancelled_start_reaches_the_running_listener(self):
        received: List[Tuple[List[str], str]] = []
        arrived = threading.Event()

        def callback(arguments: List[str], folder: str) -> None:
            received.append((arguments, folder))
            arrived.set()

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(
            app_api_support, "FORWARD_DIR", Path(folder) / "forwarded"
        ), mock.patch.object(app_api, "_launched", True):
            self.assertEqual(app_api_support.forward_start(["nobody listens"], folder), 0)
            self.assertTrue(app_api.on_new_start(callback))
            self.assertEqual(app_api_support.forward_start(["open", "file with spaces.txt"], "C:\\start"), 1)
            self.assertTrue(arrived.wait(5), "the listener did not receive the forwarded start")
            # A listener whose process has ended is cleaned up instead of receiving messages.
            (Path(folder) / "forwarded" / "listener-999999999").write_text("", encoding="utf-8")
            self.assertEqual(app_api_support.forward_start([], folder), 1)
            self.assertFalse((Path(folder) / "forwarded" / "listener-999999999").exists())
        self.assertEqual(received[0], (["open", "file with spaces.txt"], "C:\\start"))


class ShutdownTests(unittest.TestCase):
    def test_progress_does_not_extend_cleanup_or_delay_other_instances(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(runtime_state, "request_close") as close:
            run = Path(folder)
            (run / "shutdown-ready").touch()
            record = {"pid": 123, "run_dir": folder}
            messages: List[str] = []
            with mock.patch.object(runtime_state.time, "monotonic") as clock:
                clock.return_value = 0
                cleanup = runtime_state.ShutdownWait(record, 3, messages.append)
                close.assert_not_called()
                self.assertTrue((run / pyapp_settings.STOP_REQUEST_FILE_NAME).exists())
                other = runtime_state.ShutdownWait({"pid": 456}, 3, None)
                (run / "shutdown-active").touch()
                self.assertTrue(cleanup.waiting())
                clock.return_value = 4
                self.assertFalse(other.waiting())
                (run / "shutdown-status").write_text("Saving", encoding="utf-8")
                self.assertTrue(cleanup.waiting())
                self.assertIn("Saving", messages[-1])
                clock.return_value = 31
                self.assertFalse(cleanup.waiting())
                close.assert_called_once_with({"pid": 456})

    def test_completion_sends_one_normal_close_request(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(runtime_state, "request_close") as close:
            run = Path(folder)
            (run / "shutdown-ready").touch()
            record = {"pid": 123, "run_dir": folder}
            cleanup = runtime_state.ShutdownWait(record, 3, None)
            self.assertTrue(cleanup.waiting())
            close.assert_not_called()
            (run / "shutdown-done").touch()
            self.assertTrue(cleanup.waiting())
            self.assertTrue(cleanup.waiting())
            close.assert_called_once_with(record)


class WrapperTests(unittest.TestCase):
    def run_app(self, source: str, **extra: Any) -> Tuple[int, str, Path]:
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        script = folder / "main.py"
        script.write_text(source, encoding="utf-8")
        run = folder / "run"
        run.mkdir()
        no_arguments: List[str] = []
        config = {
            "script": str(script),
            "args": no_arguments,
            "traceback": str(run / "traceback.json"),
            "result": str(run / "result.json"),
            "ready": str(run / "ready"),
            # The real code folder, so "pyapp.DONT_CHANGE" (and with it pyapp_api) is importable.
            "app_root": str(CODE),
            "launch_mode": "conhost",
            "shortcut_app_id": "test-app",
            **extra,
        }
        (run / "wrapper.json").write_text(json.dumps(config), encoding="utf-8")
        # Test subprocesses execute fixed fixture/helper code using the local interpreter.
        process = subprocess.run(  # noqa: S603
            [sys.executable, "-E", "-s", str(WRAPPER), "--config", str(run / "wrapper.json")],
            cwd=str(folder),
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        return process.returncode, process.stdout + process.stderr, folder

    def test_runtime_info_captures_the_original_run_before_the_app_changes_its_environment(self):
        from datetime import datetime, timedelta

        source = """
import json, os, pyapp_api
from pathlib import Path
os.environ.update(APP_VERSION="different", LOG_PATH="other.log")
first = pyapp_api.runtime_info()
assert first.started_at == pyapp_api.runtime_info().started_at
Path("info.json").write_text(json.dumps(first.as_dict()), encoding="utf-8")
"""
        with mock.patch.dict(
            os.environ,
            APP_VERSION="2.1",
            LOG_PATH="run.log",
            PROJECT_DIR=str(CODE.parent),
            CRASH_LOG_DIR="crashes",
            START_DIR="original",
        ):
            code, output, folder = self.run_app(source, program_name="Lab", instance_id="abc123")
        self.assertEqual(code, 0, output)
        data = json.loads((folder / "info.json").read_text(encoding="utf-8"))
        self.assertTrue(data["launched"])
        self.assertEqual(data["launcher_version"], pyapp_settings.LAUNCHER_VERSION)
        self.assertEqual((data["app_name"], data["app_version"], data["launch_mode"]), ("Lab", "2.1", "conhost"))
        self.assertEqual((data["log_path"], data["crash_log_dir"]), ("run.log", "crashes"))
        self.assertEqual((data["instance_id"], data["start_directory"]), ("abc123", "original"))
        self.assertEqual((data["app_dir"], data["project_dir"]), (str(CODE), str(CODE.parent)))
        self.assertEqual(datetime.fromisoformat(data["started_at"]).utcoffset(), timedelta(0))

    def test_the_last_printed_lines_are_kept_for_issue_reports(self):
        source = (
            "import sys\n"
            "from pathlib import Path\n"
            "from pyapp.DONT_CHANGE.scripts.app_api import app_api_support\n"
            "for number in range(10):\n"
            "    print('line', number)\n"
            "print('error line', file=sys.stderr)\n"
            "Path('recent.txt').write_text('|'.join(app_api_support.recent_output()))\n"
        )
        code, output, folder = self.run_app(source, issue_log_lines=3)
        self.assertEqual(code, 0, output)
        self.assertEqual((folder / "recent.txt").read_text(), "line 8|line 9|error line")
        self.assertIn("line 0", output)  # still printed as usual

    def test_main_py_imports_pyapp_api_and_on_stop_runs_after_ctrl_c(self):
        source = (
            "import pyapp_api\n"
            "from pathlib import Path\n"
            "print('launched', pyapp_api.launched())\n"
            "pyapp_api.on_stop(lambda: Path('saved.txt').write_text('saved'))\n"
            "raise KeyboardInterrupt\n"
        )
        code, output, folder = self.run_app(source)
        self.assertEqual(code, 1, output)
        self.assertIn("launched True", output)
        self.assertEqual((folder / "saved.txt").read_text(encoding="utf-8"), "saved")

    def test_shutdown_runs_before_main_returns_and_stop_runs_afterwards(self):
        source = """
import threading
from pathlib import Path
import pyapp_api

def prepare():
    assert threading.current_thread() is not threading.main_thread()
    pyapp_api.set_shutdown_status("Saving")
    started.set()

started = threading.Event()
pyapp_api.on_shutdown_requested(prepare)
pyapp_api.on_stop(lambda: print("stopped"))
Path("stop-requested").write_text("cleanup")
assert started.wait(5)
assert Path("shutdown-active").exists()
assert Path("shutdown-status").read_text() == "Saving"
assert not Path("shutdown-done").exists()
pyapp_api.shutdown_complete()
print("main finished")
"""
        code, output, folder = self.run_app(source, stop_request="stop-requested")
        self.assertEqual(code, 0, output)
        self.assertTrue((folder / "shutdown-done").exists(), output)
        self.assertLess(output.index("main finished"), output.index("stopped"))

    def test_force_marker_does_not_start_cleanup(self):
        source = """
from pathlib import Path
import pyapp_api

pyapp_api.on_shutdown_requested(lambda: print("unexpected cleanup"))
Path("stop-requested").write_text("stop")
"""
        code, output, _ = self.run_app(source, stop_request="stop-requested")
        self.assertEqual(code, 0, output)
        self.assertNotIn("unexpected cleanup", output)

    def test_shutdown_failure_releases_the_close_request(self):
        source = """
from pathlib import Path
import pyapp_api

def fail():
    raise RuntimeError("cleanup failed")

pyapp_api.on_shutdown_requested(fail)
Path("stop-requested").write_text("cleanup")
"""
        code, output, folder = self.run_app(source, stop_request="stop-requested")
        self.assertEqual(code, 0, output)
        self.assertIn("cleanup failed", output)
        self.assertTrue((folder / "shutdown-done").exists())

    def test_a_normal_end_runs_no_stop_callback(self):
        source = (
            "import pyapp_api\n"
            "from pathlib import Path\n"
            "pyapp_api.on_stop(lambda: Path('saved.txt').write_text('saved'))\n"
        )
        code, output, folder = self.run_app(source)
        self.assertEqual(code, 0, output)
        self.assertFalse((folder / "saved.txt").exists())


@unittest.skipUnless(os.name == "nt", "Windows dialogs and notifications")
class WindowsTests(unittest.TestCase):
    def test_notify_uses_the_apps_id_and_the_click_target(self):
        with mock.patch.object(app_api, "_launched", True), mock.patch.dict(
            os.environ, {"APP_ID": "my-app", "PROGRAM_NAME": "My App"}
        ), mock.patch("pyapp.DONT_CHANGE.scripts.desktop.win_notifications.show", return_value=None) as show:
            self.assertTrue(app_api.notify("Done", "12 files", open_path="C:\\out"))
        # The name registers the ID with Windows where Setup has not.
        show.assert_called_once_with("Done", "12 files", "my-app", open_path="C:\\out", display_name="My App")

    def test_compiled_app_can_confirm_close_with_its_configured_name(self):
        compiled = mock.Mock(NAME="My App", STOP_REQUEST="")
        with mock.patch.object(app_api, "_launched", False), mock.patch.object(
            app_api, "_compiled_program", return_value=compiled
        ), mock.patch.object(app_api_support, "own_gui_window", return_value=42), mock.patch.object(
            app_api_support, "confirm_close"
        ) as confirm:
            self.assertTrue(app_api.confirm_close())
            app_api.confirm_close(None)
        self.assertEqual(
            confirm.call_args_list,
            [
                mock.call(42, "Do you really want to close My App?", "My App", ""),
                mock.call(42, None, "My App", ""),
            ],
        )

    def test_compiled_notifications_use_the_embedded_identity_and_executable(self):
        compiled = mock.Mock(NAME="My App", INFO={"user_state_id": "org.example"}, program_file=lambda: "renamed.exe")
        with mock.patch.object(app_api, "_launched", False), mock.patch.object(
            app_api, "_compiled_program", return_value=compiled
        ), mock.patch(
            "pyapp.DONT_CHANGE.scripts.desktop.win_notifications.show", return_value=None
        ) as show, mock.patch(
            "pyapp.DONT_CHANGE.scripts.standalone.system_tray.show_balloon", return_value=True
        ) as tray:
            self.assertTrue(app_api.notify("Done", open_path="C:\\out"))
            self.assertTrue(app_api.notify("Done", via="tray"))
        self.assertTrue(show.call_args.args[2].startswith("PyApp.Compiled."))
        self.assertEqual(show.call_args.kwargs, {"open_path": "C:\\out", "display_name": "My App", "compiled": True})
        tray.assert_called_once_with("My App", "Done", "", "renamed.exe", None)

    def test_compiled_apps_have_the_functions_of_a_launcher_run(self):
        issues = {
            "github_repository": "me/app",
            "problem_reports": True,
            "feature_requests": False,
            "issue_log_lines": 5,
        }
        compiled = mock.Mock(
            NAME="My App",
            STOP_REQUEST="request",
            INFO={"version": "1.2", "build": "Nuitka", "issues": issues},
            program_file=lambda: "app.exe",
        )
        with mock.patch.object(app_api, "_launched", False), mock.patch.object(
            app_api, "_compiled_program", return_value=compiled
        ), mock.patch.object(app_api_support, "own_gui_window", return_value=42), mock.patch.object(
            app_api_support, "close_to_tray"
        ) as tray, mock.patch("webbrowser.open", return_value=True) as browser, mock.patch(
            "pyapp.DONT_CHANGE.scripts.standalone.power.set_awake"
        ) as awake, mock.patch("ctypes.windll.kernel32.GetConsoleWindow", return_value=0):
            self.assertTrue(app_api.close_to_tray(notify=False))
            tray.assert_called_once_with(42, "My App", "app.exe", "request", False)
            self.assertTrue(app_api.report_issue("bug", description="It fails", include_log=False))
            address = browser.call_args.args[0]
            self.assertIn("github.com/me/app/issues/new?template=bug.yml", address)
            self.assertIn("compiled%20.exe%20%28Nuitka%29", address)
            self.assertFalse(app_api.report_issue("feature"), "switched off")
            compiled.INFO["issues"] = {}
            self.assertFalse(app_api.report_issue("bug"), "no github_repository")
            self.assertEqual(app_api.instance_count(), 1)
            self.assertFalse(app_api.set_title("x"), "no console")
            with app_api.keep_awake():
                awake.assert_called_once_with(True, False)

    def test_open_settings_edits_the_selected_file_in_either_distribution(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "settings.py"
            target.touch()
            compiled = mock.Mock(SETTINGS_PATH=str(target))
            with mock.patch.dict(os.environ, {"USER_SETTINGS_PATH": str(target)}), mock.patch(
                "pyapp.DONT_CHANGE.scripts.console_tools.open_in_editor"
            ) as editor:
                for launched, build in ((True, None), (False, compiled)):
                    with mock.patch.object(app_api, "_launched", launched), mock.patch.object(
                        app_api, "_compiled_program", return_value=build
                    ):
                        self.assertTrue(app_api.open_settings())
            self.assertEqual(editor.call_args_list, [mock.call(str(target)), mock.call(str(target))])

    def test_compiled_log_actions_and_window_controls_use_the_current_run(self):
        compiled = mock.Mock(
            NAME="My App",
            LOG_DIR="logs",
            STOP_REQUEST="stop-request",
            LOG_FILE="logs/current.txt",
            CRASH_LOG_DIR="crash logs",
            program_file=lambda: "app.exe",
        )
        callback = mock.Mock(return_value=False)
        with mock.patch.object(app_api, "_launched", False), mock.patch.object(
            app_api, "_compiled_program", return_value=compiled
        ), mock.patch.object(app_api_support, "show_in_explorer", return_value=True) as explorer, mock.patch.object(
            app_api_support, "own_gui_window", return_value=42
        ), mock.patch.object(app_api_support, "on_close") as close, mock.patch.object(
            app_api_support, "tray_controller"
        ) as tray, mock.patch("pyapp.DONT_CHANGE.scripts.desktop.windows_focus.mark_shown") as mark, mock.patch(
            "ctypes.windll.user32.ShowWindow"
        ) as show:
            self.assertTrue(app_api.open_log())
            self.assertTrue(app_api.open_crash_logs())
            self.assertTrue(app_api.on_close(callback))
            self.assertTrue(app_api.minimize_to_tray(notify=False))
            compiled.LOG_FILE = ""
            self.assertTrue(app_api.open_log())
        self.assertEqual(
            explorer.call_args_list,
            [mock.call("logs", "logs/current.txt"), mock.call("crash logs"), mock.call("logs", "")],
        )
        close.assert_called_once_with(42, callback, "stop-request")
        mark.assert_called_once_with(42)
        tray.assert_called_once_with(42, "My App", "app.exe", False)
        show.assert_called_once_with(42, 6)

    def test_restart_starts_the_same_shortcut_target_after_this_run(self):
        extra_args = ("", "two words", '"quoted"')
        launch = {"launch_mode": "no_terminal", "app_id": "my-app", "extra_args": extra_args}
        with mock.patch.object(app_api, "_launched", True), mock.patch.dict(app_api._launch, launch), mock.patch.object(
            subprocess, "Popen"
        ) as start, self.assertRaises(SystemExit) as ended:
            app_api.restart()
        self.assertEqual(ended.exception.code, 0)
        arguments = start.call_args.args[0]
        self.assertEqual(arguments[4], str(os.getpid()))
        self.assertTrue(arguments[5].endswith('N.bat" my-app"'), arguments[5])
        self.assertEqual(json.loads(start.call_args.kwargs["env"]["PYAPP_RESTART_ARGS"]), list(extra_args))

    def test_a_slow_start_is_not_mistaken_for_a_dead_listener(self):
        self.assertTrue(app_api_support.alive(os.getpid()))
        started = time.monotonic()
        self.assertFalse(app_api_support.alive(999999999))
        self.assertLess(time.monotonic() - started, 2)


if __name__ == "__main__":
    unittest.main()
