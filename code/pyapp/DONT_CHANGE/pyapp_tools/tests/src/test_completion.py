"""Taskbar outcome transitions and notification data, escaping, failures and completion routing."""

from __future__ import annotations

import base64
import contextlib
import ctypes
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Dict, List, Optional, Protocol, Tuple
from unittest import mock
from urllib.parse import parse_qs, unquote, urlsplit
from xml.etree import ElementTree as ET

from project_location import CODE

# isort: split

from pyapp.DONT_CHANGE import app_api
from pyapp.DONT_CHANGE import pyapp_settings as app_api_settings
from pyapp.DONT_CHANGE.scripts import console_tools
from pyapp.DONT_CHANGE.scripts.desktop import taskbar_status as taskbar
from pyapp.DONT_CHANGE.scripts.desktop import win_notifications as notifications
from pyapp.DONT_CHANGE.scripts.runtime import process_exit
from pyapp.DONT_CHANGE.scripts.settings import config, settings_validation


def settings(**changes: object) -> SimpleNamespace:
    result = SimpleNamespace(
        **{
            "program_name": "Example {app}",
            "start_menu_shortcuts": True,
            "close_after_success": True,
            "close_after_failure": True,
            "close_after_keyboard_interrupt": True,
            "enable_crash_log": False,
            "play_sound_after_success": False,
            "play_sound_after_failure": False,
            "bring_to_front_after_success": False,
            "bring_to_front_after_failure": False,
            **changes,
        }
    )
    config.fill_missing_settings(result)
    result.MISSING_SETTINGS_FILLED_IN = []  # the assembled fixture now contains a complete settings file
    return result


class DwordReference(Protocol):
    """The DWORD buffer exposed by ctypes.byref() to the fake native callback."""

    _obj: ctypes.c_ulong


class TaskbarTests(unittest.TestCase):
    def test_first_output_wrapper_normalizes_custom_terminal_streams(self):
        with mock.patch.object(sys, "stdout", SimpleNamespace(isatty=lambda: 1)), mock.patch.object(
            sys, "stderr", object()
        ):
            console_tools.enable_unminimize_and_foreground_terminal_on_first_print()
            self.assertIs(sys.stdout.isatty(), True)
            self.assertIs(sys.stderr.isatty(), False)

    @unittest.skipUnless(os.name == "nt", "Windows native window handles")
    def test_foreground_uses_owned_hidden_wt_window_and_rejects_stale_handles(self):
        with mock.patch.dict(os.environ, {taskbar.WINDOW_ENV: "record"}), mock.patch.object(
            taskbar, "terminal_window", return_value=123
        ) as window, mock.patch.object(console_tools, "note_ignored"), mock.patch.object(
            taskbar.ctypes, "windll"
        ) as native, mock.patch.object(ctypes, "WinDLL", return_value=native.user32):
            native.user32.IsIconic.return_value = True
            console_tools.unminimize_terminal()
            console_tools.foreground_terminal()
            self.assertEqual(window.call_args_list, [mock.call(include_hidden=True)] * 2)
            self.assertEqual(native.user32.ShowWindow.call_args_list, [mock.call(123, 9)] * 2)
            native.user32.SetForegroundWindow.assert_called_once_with(123)
            native.user32.reset_mock()
            window.return_value = 0
            console_tools.unminimize_terminal()
            console_tools.foreground_terminal()
            native.user32.ShowWindow.assert_not_called()
            native.user32.SetForegroundWindow.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows native window handles")
    def test_completion_updates_activity_even_while_the_remembered_terminal_is_hidden(self):
        user = mock.Mock()
        user.IsWindow.return_value = True
        user.IsWindowVisible.return_value = False

        def owner(_hwnd: int, ptr: DwordReference) -> None:
            ptr._obj.value = 10

        def class_name(_hwnd: int, buffer: ctypes.Array[ctypes.c_wchar], _length: int) -> None:
            buffer.value = "ConsoleWindowClass"

        user.GetWindowThreadProcessId.side_effect = owner
        user.GetClassNameW.side_effect = class_name
        with mock.patch.object(taskbar.ctypes, "WinDLL", return_value=user), mock.patch.dict(
            os.environ, {taskbar.WINDOW_ENV: json.dumps({"hwnd": 123, "pid": 10}), taskbar.ACTIVITY_ENV: "1"}
        ), mock.patch.object(taskbar, "set_progress") as progress:
            taskbar.finish(settings(have_running_animation_in_taskbar=True), "success", stays_open=True)
            progress.assert_called_once_with(123, taskbar.TBPF_NOPROGRESS)
            self.assertNotIn(taskbar.ACTIVITY_ENV, os.environ)

    def test_running_animation_then_each_completion_policy(self):
        s = settings(
            have_running_animation_in_taskbar=True,
            highlight_on_success=True,
            highlight_on_failure=True,
            taskbar_flash_on_success=True,
            taskbar_flash_on_failure=True,
        )
        for outcome, state in (
            ("success", taskbar.TBPF_NORMAL),
            ("failure", taskbar.TBPF_ERROR),
            ("keyboard_interrupt", taskbar.TBPF_NOPROGRESS),
        ):
            with self.subTest(outcome=outcome), mock.patch.object(
                taskbar, "terminal_window", return_value=123
            ), mock.patch.object(taskbar, "set_progress") as progress, mock.patch.object(taskbar, "flash") as flash:
                taskbar.start(s)
                taskbar.finish(s, outcome, stays_open=True)
                self.assertEqual(
                    progress.call_args_list, [mock.call(123, taskbar.TBPF_INDETERMINATE), mock.call(123, state)]
                )
                self.assertEqual(flash.call_count, 0 if outcome == "keyboard_interrupt" else 1)

    def test_closing_clears_animation_instead_of_leaving_completion_attention(self):
        s = settings(have_running_animation_in_taskbar=True, highlight_on_failure=True, taskbar_flash_on_failure=True)
        with mock.patch.object(taskbar, "terminal_window", return_value=123), mock.patch.object(
            taskbar, "set_progress"
        ) as progress, mock.patch.object(taskbar, "flash") as flash:
            taskbar.finish(s, "failure", stays_open=False)
            progress.assert_called_once_with(123, taskbar.TBPF_NOPROGRESS)
            flash.assert_not_called()

    def test_activity_clears_even_if_settings_changed_and_flash_survives_progress_failure(self):
        with mock.patch.dict(os.environ, {taskbar.ACTIVITY_ENV: "1"}), mock.patch.object(
            taskbar, "terminal_window", return_value=123
        ), mock.patch.object(taskbar, "set_progress") as progress:
            taskbar.finish(settings(), "keyboard_interrupt", False)
            progress.assert_called_once_with(123, taskbar.TBPF_NOPROGRESS)
            self.assertNotIn(taskbar.ACTIVITY_ENV, os.environ)
        with mock.patch.object(taskbar, "terminal_window", return_value=123), mock.patch.object(
            taskbar, "set_progress", side_effect=OSError("progress denied")
        ), mock.patch.object(taskbar, "note_ignored"), mock.patch.object(taskbar, "flash") as flash:
            taskbar.finish(settings(taskbar_flash_on_failure=True), "failure", True)
            flash.assert_called_once_with(123)

    def test_defaults_no_window_and_denied_shell_do_not_interrupt_completion(self):
        with mock.patch.object(taskbar, "terminal_window") as window:
            taskbar.start(settings())
            taskbar.finish(settings(), "success", True)
            window.assert_not_called()
        with mock.patch.object(taskbar, "terminal_window", return_value=0), mock.patch.object(
            taskbar, "set_progress"
        ) as progress:
            taskbar.finish(settings(highlight_on_success=True), "success", True)
            progress.assert_not_called()
        with mock.patch.object(taskbar, "terminal_window", side_effect=OSError("shell unavailable")), mock.patch.object(
            taskbar, "note_ignored"
        ) as ignored:
            taskbar.finish(settings(highlight_on_success=True), "success", True)
            ignored.assert_called_once()

    def run_app_windows(
        self,
        launch_mode: str = "no_terminal",
        app_id: str = "",
        on_first_window: Optional[mock.Mock] = None,
        **settings: object,
    ) -> Dict[str, mock.Mock]:
        """manage_app_windows over three polls: no window yet, the main window, then a second one."""
        from pyapp.DONT_CHANGE.scripts.desktop import app_window_settings, windows_focus

        values = {
            "program_name": "App",
            "start_minimized": False,
            "start_maximized": False,
            "have_running_animation_in_taskbar": False,
            "set_app_window_icon": False,
            "set_app_window_title": False,
            "remember_app_window_placement": False,
            "app_window_title_bar": "",
            "app_window_always_on_top": False,
        }
        found = mock.Mock(side_effect=[[], [5], [5, 6]])
        polls = iter([True, True, True, False])
        process_ids = mock.Mock(return_value={42})
        with mock.patch.object(windows_focus, "app_windows", found), mock.patch.object(
            windows_focus, "mark_shown"
        ) as mark, mock.patch.object(taskbar, "set_progress") as progress, mock.patch.object(
            app_window_settings, "show_window"
        ) as show, mock.patch.object(ctypes.windll.user32, "IsWindow", side_effect=[False, True]):
            app_window_settings.manage_app_windows(
                SimpleNamespace(**{**values, **settings}),
                launch_mode,
                process_ids,
                lambda: next(polls),
                poll_seconds=0,
                app_id=app_id,
                on_first_window=on_first_window,
            )
        return {"found": found, "progress": progress, "show": show, "mark": mark, "process_ids": process_ids}

    def test_without_a_terminal_each_app_window_gets_the_animation_once(self):
        mocks = self.run_app_windows(have_running_animation_in_taskbar=True)
        mocks["found"].assert_called_with({42})
        self.assertEqual(
            mocks["progress"].call_args_list,
            [
                mock.call(5, taskbar.TBPF_INDETERMINATE),
                mock.call(6, taskbar.TBPF_INDETERMINATE),
                mock.call(6, taskbar.TBPF_NOPROGRESS),  # 5 closed with the app; 6 outlived it
            ],
        )
        self.assertEqual(mocks["process_ids"].call_count, 3)  # the process list is asked again on every poll
        mocks["show"].assert_not_called()

    def test_the_first_window_is_reported_once_even_without_window_settings(self):
        # The no-terminal splash waits for it; the settings above are all off here.
        shown = mock.Mock()
        self.run_app_windows(on_first_window=shown)
        shown.assert_called_once_with()

    def test_without_a_terminal_the_start_state_applies_to_the_first_window_only(self):
        from pyapp.DONT_CHANGE.scripts.desktop import app_window_settings

        mocks = self.run_app_windows(start_minimized=True)
        mocks["show"].assert_called_once_with(5, app_window_settings.SW_SHOWMINNOACTIVE)
        mocks["progress"].assert_not_called()
        mocks = self.run_app_windows(start_minimized=True, start_maximized=True)  # maximized wins
        mocks["show"].assert_called_once_with(5, app_window_settings.SW_MAXIMIZE)

    def test_without_window_settings_windows_are_only_marked_as_shown(self):
        # With a terminal, the start state and the animation belong to the terminal, not to the app's windows.
        mocks = self.run_app_windows("conhost", start_maximized=True, have_running_animation_in_taskbar=True)
        mocks["show"].assert_not_called()
        mocks["progress"].assert_not_called()
        # A later start recognizes the window by the mark even after something hid it.
        self.assertEqual(mocks["mark"].call_args_list, [mock.call(5), mock.call(6)])

    def test_the_project_icon_replaces_only_a_default_icon(self):
        from pyapp.DONT_CHANGE.scripts.desktop import app_window_settings as windows

        # Icon handles and their pixels: 99 is python.exe's own icon, 12 an icon the app chose.
        pixels = {99: b"python", 12: b"own icon"}

        def file_icons(file: Path) -> List[int]:
            return [99] if file.name == "python.exe" else []

        def render(handle: int) -> bytes:
            return pixels.get(handle, b"generic")

        for shown, replaced in ((0, True), (99, True), (12, False)):
            with tempfile.TemporaryDirectory() as folder, self.subTest(shown=shown):
                icon_file = Path(folder) / "icon.ico"
                icon_file.write_bytes(b"ico")
                program = str(Path(folder) / "python.exe")
                with mock.patch.object(windows, "_window_icon", return_value=shown), mock.patch.object(
                    windows, "_program_of_window", return_value=program
                ), mock.patch.object(windows, "_file_icons", side_effect=file_icons), mock.patch.object(
                    windows, "_render", side_effect=render
                ), mock.patch.object(windows, "_user32"), mock.patch.object(
                    windows, "_load_icon", side_effect=[1, 2]
                ), mock.patch.object(windows, "_send") as send:
                    windows.ProjectIcon(str(icon_file)).apply(5, True)
                expected = [
                    mock.call(5, windows.WM_SETICON, windows.ICON_SMALL, 1),
                    mock.call(5, windows.WM_SETICON, windows.ICON_BIG, 2),
                ]
                self.assertEqual(send.call_args_list, expected if replaced else [])

    def test_a_compiled_program_finds_tks_icon_in_its_unpacked_folder(self):
        from pyapp.DONT_CHANGE.scripts.desktop import app_window_settings as windows

        def file_icons(file: Path) -> List[int]:
            return [7] if file.name == "tk86t.dll" else []

        def render(handle: int) -> bytes:
            return b"feather" if handle in (7, 8) else b"generic"

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(
            windows, "_window_icon", return_value=8
        ), mock.patch.object(
            windows, "_program_of_window", return_value=str(Path(folder) / "app.exe")
        ), mock.patch.object(windows, "_file_icons", side_effect=file_icons), mock.patch.object(
            windows, "_render", side_effect=render
        ), mock.patch.object(windows, "_user32"):
            unpacked = Path(folder) / "_MEI1"
            unpacked.mkdir()
            (unpacked / "tk86t.dll").touch()
            self.assertFalse(windows.ProjectIcon("icon.ico").shows_default_icon(5))
            module = unpacked / "pyapp" / "DONT_CHANGE" / "scripts" / "desktop" / "app_window_settings.pyc"
            with mock.patch.object(windows, "__file__", str(module)):
                self.assertTrue(windows.ProjectIcon("icon.ico").shows_default_icon(5))

    def test_app_windows_can_stay_on_top_whatever_framework_made_them(self):
        from pyapp.DONT_CHANGE.scripts.desktop import app_window_settings as windows

        with tempfile.TemporaryDirectory() as folder:
            state = str(Path(folder) / "always_on_top.json")
            # The jump list's last choice on this PC wins over the setting; without one, the setting counts.
            for remembered, setting, on in (
                (None, True, True),
                (None, False, False),
                (False, True, False),
                (True, False, True),
            ):
                if remembered is not None:
                    with mock.patch.object(app_api_settings, "ALWAYS_ON_TOP_STATE_PATH", state):
                        windows.remember_on_top(remembered)
                expected = [mock.call(5, True), mock.call(6, True)] if on else []
                with self.subTest(remembered=remembered, setting=setting), mock.patch.object(
                    app_api_settings, "ALWAYS_ON_TOP_STATE_PATH", state if remembered is not None else folder + "/none"
                ), mock.patch.object(windows, "set_topmost") as topmost:
                    self.run_app_windows("conhost", app_window_always_on_top=setting)
                self.assertEqual(topmost.call_args_list, expected)
            # The app's windows and the terminal remember their own choice.
            with mock.patch.object(app_api_settings, "ALWAYS_ON_TOP_STATE_PATH", state):
                windows.remember_on_top(True, ["terminal"])
                windows.remember_on_top(False, ["windows"])
                self.assertEqual(
                    (windows.on_top_at_start(False, "terminal"), windows.on_top_at_start(True)), (True, False)
                )

    def test_the_title_bar_setting_chooses_dark_light_or_windows(self):
        from pyapp.DONT_CHANGE.scripts.desktop import app_window_settings as windows

        for setting, windows_dark, expected in (
            ("dark", False, True),
            ("light", True, False),
            ("windows", True, True),
            ("windows", False, False),
        ):
            with self.subTest(setting=setting, windows_dark=windows_dark), mock.patch.object(
                windows, "set_title_bar_theme"
            ) as theme, mock.patch.object(windows, "windows_uses_dark_mode", return_value=windows_dark):
                self.run_app_windows(app_window_title_bar=setting)
            self.assertEqual(theme.call_args_list, [mock.call(5, expected), mock.call(6, expected)])
        with mock.patch.object(windows, "set_title_bar_theme") as theme:
            self.run_app_windows(app_window_title_bar="")
        theme.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows native window handles")
    def test_a_tk_window_is_first_shown_at_its_remembered_place(self):
        # A real Tk app, without the polling restore(): only the hook moves the window, as it is created.
        import threading
        import time

        from pyapp.DONT_CHANGE.scripts.desktop import app_window_settings as windows
        from pyapp.DONT_CHANGE.scripts.standalone.processes import process_tree

        source = (
            "import ctypes, tkinter as tk\n"
            "root = tk.Tk(); root.title('placement probe')\n"
            "def report():\n"
            "    print(root.winfo_rootx(), root.winfo_rooty(), flush=True); root.destroy()\n"
            "root.after(700, report); root.mainloop()\n"
        )
        user = ctypes.WinDLL("user32")
        width, height = user.GetSystemMetrics(0), user.GetSystemMetrics(1)
        rect = (width // 4 + 13, height // 4 + 7, width // 4 + 613, height // 4 + 407)
        with tempfile.TemporaryDirectory() as folder:
            saved = Path(folder) / "placement.json"
            saved.write_text(json.dumps({"rect": list(rect), "maximized": False}), encoding="utf-8")
            child = subprocess.Popen(  # noqa: S603 - this test's own probe
                [sys.executable, "-c", source], stdout=subprocess.PIPE, text=True, creationflags=0x08000000
            )
            running = threading.Event()
            running.set()
            try:
                windows.RememberedPlacement(str(saved)).place_early(
                    lambda: process_tree([child.pid]), running.is_set, timeout=20
                )
                output, _ = child.communicate(timeout=30)
            finally:
                running.clear()
                if child.poll() is None:
                    child.kill()
            time.sleep(0.1)
        client_x, client_y = (int(value) for value in output.split())
        # winfo_rootx/y is the client area: inside the saved outer rectangle, near its top-left corner.
        self.assertTrue(rect[0] <= client_x < rect[0] + 40, (client_x, rect))
        self.assertTrue(rect[1] <= client_y < rect[1] + 80, (client_y, rect))

    def test_the_first_window_reopens_where_it_was_last_closed(self):
        from pyapp.DONT_CHANGE.scripts.desktop import app_window_settings as windows

        window = {"rect": (10, 10, 410, 310), "show": windows.SW_SHOWNORMAL, "on_screen": True}

        def get_placement(hwnd: int) -> Optional[Tuple[Tuple[int, int, int, int], int, int]]:
            return (window["rect"], window["show"], 0) if hwnd == 5 else None

        def set_placement(_hwnd: int, rect: Tuple[int, int, int, int], show: int) -> None:
            window.update(rect=rect, show=show)

        def on_screen(_rect: Tuple[int, int, int, int]) -> bool:
            return window["on_screen"] is True

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(
            windows, "_get_placement", get_placement
        ), mock.patch.object(windows, "_set_placement", set_placement), mock.patch.object(
            windows, "_on_screen", on_screen
        ):
            saved = Path(folder) / "placement.json"
            closing = windows.RememberedPlacement(str(saved))
            closing.restore(5, True)  # nothing saved yet: the window keeps its place
            self.assertEqual(window["rect"], (10, 10, 410, 310))
            window.update(rect=(100, 50, 900, 650), show=windows.SW_SHOWMAXIMIZED)  # the user moves and maximizes it
            closing.record()
            closing.save()
            self.assertEqual(json.loads(saved.read_text()), {"rect": [100, 50, 900, 650], "maximized": True})

            window.update(rect=(0, 0, 300, 200), show=windows.SW_SHOWNORMAL)  # the next start
            windows.RememberedPlacement(str(saved)).restore(6, False)  # not the first window
            self.assertEqual(window["rect"], (0, 0, 300, 200))
            windows.RememberedPlacement(str(saved)).restore(5, True)
            self.assertEqual((window["rect"], window["show"]), ((100, 50, 900, 650), windows.SW_SHOWMAXIMIZED))

            window.update(rect=(0, 0, 300, 200), on_screen=False)  # e.g. its monitor was unplugged
            windows.RememberedPlacement(str(saved)).restore(5, True)
            self.assertEqual(window["rect"], (0, 0, 300, 200))

            # pyapp_api.reset_window_placement() while the app runs: the end of the run forgets
            # the placement instead of saving it, and the next start leaves the window alone.
            window.update(on_screen=True)
            running = windows.RememberedPlacement(str(saved))
            running.restore(5, True)
            running.record()
            with mock.patch.object(app_api, "_launched", True), mock.patch.object(
                app_api_settings, "APP_WINDOW_PLACEMENT_PATH", str(saved)
            ):
                self.assertTrue(app_api.reset_window_placement())
            running.save()
            self.assertFalse(saved.exists())
            window.update(rect=(0, 0, 300, 200))
            windows.RememberedPlacement(str(saved)).restore(5, True)
            self.assertEqual(window["rect"], (0, 0, 300, 200))

    def test_every_app_window_gets_the_shortcuts_taskbar_identity_and_relaunch_command(self):
        from pyapp.DONT_CHANGE.scripts.standalone import com_tools as com

        rows = [
            ("terminal", "App", "C:\\icon.ico", "C:\\B\\W.bat", "app.1", "app.1", ""),
            ("no_terminal", "App (No-Terminal)", "C:\\icon.ico", "C:\\B\\N.bat", "app.1", "app.1W", ""),
        ]
        with mock.patch(
            "pyapp.DONT_CHANGE.scripts.desktop.shortcuts.shortcut_definitions", return_value=rows
        ), mock.patch.object(com, "set_window_strings") as set_strings:
            self.run_app_windows(app_id="app.1")
        self.assertEqual([call.args[0] for call in set_strings.call_args_list], [5, 6])  # every window
        values = set_strings.call_args.args[1]
        self.assertEqual(values["System.AppUserModel.ID"][1], "app.1W")  # the no-terminal shortcut's identity
        self.assertTrue(
            values["System.AppUserModel.RelaunchCommand"][1].endswith('conhost.exe" --headless "C:\\B\\N.bat" "app.1"')
        )
        self.assertEqual(values["System.AppUserModel.RelaunchDisplayNameResource"][1], "App (No-Terminal)")
        with mock.patch.object(com, "set_window_strings") as set_strings:
            self.run_app_windows()  # not started from a shortcut: no identity to give
        set_strings.assert_not_called()
        # Started in a mode whose shortcut is switched off (a batch entry point): the identity only.
        with mock.patch(
            "pyapp.DONT_CHANGE.scripts.desktop.shortcuts.shortcut_definitions", return_value=rows[:1]
        ), mock.patch.object(com, "set_window_strings") as set_strings:
            self.run_app_windows(app_id="app.1")
        self.assertEqual(list(set_strings.call_args.args[1]), ["System.AppUserModel.ID"])
        self.assertEqual(set_strings.call_args.args[1]["System.AppUserModel.ID"][1], "app.1W")

    def test_the_program_name_replaces_only_a_default_title(self):
        from pyapp.DONT_CHANGE.scripts.desktop import app_window_settings as windows

        for title, replaced in (("", True), ("tk", True), ("Python", True), ("pygame window", True), ("Editor", False)):
            with self.subTest(title=title), mock.patch.object(
                windows, "_window_title", return_value=title
            ), mock.patch.object(windows, "_program_of_window", return_value="C:\\py\\python.exe"), mock.patch.object(
                windows, "_set_title"
            ) as set_title:
                windows.ProgramNameTitle("My App").apply(5, True)
            self.assertEqual(set_title.call_args_list, [mock.call(5, "My App")] if replaced else [])


def helper(returncode: int, stdout: str = "", slow: bool = False) -> mock.Mock:
    """A stand-in for the PowerShell helper process."""
    process = mock.Mock(returncode=returncode)
    if slow:
        process.communicate.side_effect = subprocess.TimeoutExpired("powershell", 3)
    else:
        process.communicate.return_value = (stdout, "")
    return process


class NotificationTests(unittest.TestCase):
    def test_a_slow_helper_does_not_hold_up_the_end_of_the_run(self):
        slow = helper(0, slow=True)
        with mock.patch.object(notifications.subprocess, "Popen", return_value=slow):
            self.assertIsNone(notifications.show("title", "message", "app-id"))
        slow.communicate.assert_called_once_with(timeout=notifications.WAIT_SECONDS)
        slow.kill.assert_not_called()  # it keeps running and still shows the notification

    @unittest.skipUnless(os.name == "nt", "Windows PowerShell only")
    def test_a_company_policy_is_named_in_one_line(self):
        restricted = (
            "$ExecutionContext.SessionState.LanguageMode = 'ConstrainedLanguage'\n" + notifications.TOAST_SCRIPT
        )
        # PowerShell can need longer than a real run waits for it, on a busy PC
        with mock.patch.object(notifications, "TOAST_SCRIPT", restricted), mock.patch.object(
            notifications, "WAIT_SECONDS", 60
        ):
            problem = notifications.show("title", "message", "app-id")
        self.assertRegex(problem or "", "^No Windows notification: a company policy [^\\n]+$")

    def test_old_notifications_expire(self):
        self.assertIn("$toast.ExpirationTime = [DateTimeOffset]::Now.AddDays(1)", notifications.TOAST_SCRIPT)

    @unittest.skipUnless(os.name == "nt", "Windows PowerShell only")
    def test_xml_and_powershell_keep_untrusted_text_as_data(self):
        text = '<tag> & "quotes" \' apostrophe $(Get-Process) ä 日本 {braces}'
        with mock.patch.object(notifications.subprocess, "Popen", return_value=helper(0)) as run:
            self.assertIsNone(notifications.show(text, text, "app-id"))
        args, kwargs = run.call_args
        command = args[0]
        self.assertEqual(base64.b64decode(command[-1]).decode("utf-16-le"), notifications.TOAST_SCRIPT)
        self.assertNotIn(text, " ".join(command))
        self.assertEqual(kwargs["creationflags"], subprocess.CREATE_NO_WINDOW)
        # This is the escaped XML our own toast_xml() just generated, never an external document.
        xml = ET.fromstring(kwargs["env"]["PYAPP_TOAST_XML"])  # noqa: S314
        self.assertEqual([node.text for node in xml.findall("./visual/binding/text")], [text, text])
        audio = xml.find("audio")
        if audio is None:
            self.fail("The notification must suppress its own extra sound.")
        self.assertEqual(audio.attrib, {"silent": "true"})

    @unittest.skipUnless(os.name == "nt", "Windows PowerShell only")
    def test_disabled_notifications_do_nothing_and_blocked_settings_are_reported(self):
        with mock.patch.object(notifications, "show") as show:
            notifications.complete(settings(), "success", "done", None, None)
            show.assert_not_called()
        with mock.patch.object(
            notifications.subprocess, "Popen", return_value=helper(2, "Windows notification blocked: DisabledForUser")
        ):
            problem = notifications.show("title", "message", "app-id")
            if problem is None:
                self.fail("Blocked notifications must return a problem.")
            self.assertIn("DisabledForUser", problem)
        # The app is registered with Windows by Setup, so notifications no longer need Start Menu shortcuts.
        with mock.patch.object(notifications, "show", return_value=None) as show:
            notifications.complete(
                settings(windows_notification_on_success=True, start_menu_shortcuts=False), "success", None, None, None
            )
            show.assert_called_once()

    def test_setup_registers_the_app_ids_and_removes_stale_ones(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(
            notifications.paths, "REGISTERED_APP_IDS_PATH", str(Path(folder) / "ids.json")
        ), mock.patch.object(notifications, "register_app_ids") as register, mock.patch.object(
            notifications, "unregister_app_ids"
        ) as unregister:
            notifications.sync_app_ids(["old.1", "old.1W"], "App")
            notifications.sync_app_ids(["new.2", "new.2W"], "App")  # e.g. after moving the folder
            register.assert_called_with(["new.2", "new.2W"], "App")
            unregister.assert_called_with(["old.1", "old.1W"])
            self.assertEqual(notifications.unregister_recorded_app_ids(), ["new.2", "new.2W"])  # remove-shortcuts
            self.assertFalse((Path(folder) / "ids.json").exists())
            self.assertEqual(notifications.unregister_recorded_app_ids(), [])

    def test_a_notification_registers_an_unknown_app_id_once_and_records_it(self):
        registered = {"setup.1"}

        def register_in_memory(ids: List[str], _name: str) -> None:
            registered.update(ids)

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(
            notifications.paths, "REGISTERED_APP_IDS_PATH", str(Path(folder) / "generated" / "ids.json")
        ), mock.patch.object(notifications, "_is_registered", side_effect=registered.__contains__), mock.patch.object(
            notifications, "register_app_ids", side_effect=register_in_memory
        ) as register, mock.patch.object(notifications.subprocess, "Popen") as popen:
            popen.return_value.communicate.return_value = ("", "")
            popen.return_value.returncode = 0
            # A copied folder: its ID is not the one Setup registered.
            for _ in range(2):
                self.assertIsNone(notifications.show("Title", "Text", "copied.2", display_name="App"))
            register.assert_called_once_with(["copied.2"], "App")
            self.assertEqual(json.loads((Path(folder) / "generated" / "ids.json").read_text()), ["copied.2"])
            notifications.show("Title", "Text", "setup.1", display_name="App")
            register.assert_called_once()  # already known: nothing written
            # remove-shortcuts removes what the notification registered, too.
            with mock.patch.object(notifications, "unregister_app_ids") as unregister:
                self.assertEqual(notifications.unregister_recorded_app_ids(), ["copied.2"])
                unregister.assert_called_once_with(["copied.2"])

    def test_completion_formats_custom_text_even_when_closing_and_after_crash_log_is_written(self):
        s = settings(
            windows_notification_on_failure=True,
            windows_notification_title="Result: Example {app}",
            windows_notification_message_on_failure="{message} | {outcome} | {log_path} | {crash_log_path}",
        )
        with mock.patch.object(process_exit, "settings", return_value=s), mock.patch.object(
            process_exit, "print_report"
        ), mock.patch.object(process_exit, "write_crash_log", return_value="crash.txt"), mock.patch.object(
            process_exit, "print_crash_log_path"
        ), mock.patch.object(process_exit, "in_browser_terminal", return_value=False), mock.patch.object(
            notifications, "show", return_value=None
        ) as show, mock.patch.dict(os.environ, {"PYAPP_NOTIFICATION_APP_ID": "app-id"}), mock.patch.object(
            process_exit.sys, "stdout", io.StringIO()
        ):
            process_exit.complete("failure", "run.log", message="bad <input>")
        show.assert_called_once_with(
            "Result: Example {app}",
            "bad <input> | failure | run.log | crash.txt",
            "app-id",
            log_path="run.log",
            crash_log_path="crash.txt",
            display_name=s.program_name,  # registers the ID if Setup has not
        )

    def test_click_and_buttons_open_existing_logs_and_missing_ones_are_left_out(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder, "run log.txt")
            crash = Path(folder, "crash.txt")
            image = Path(folder, "icon.png")
            for file in (log, crash, image):
                file.write_text("x", encoding="utf-8")
            # Our own toast_xml() output, never an external document.
            xml = ET.fromstring(  # noqa: S314
                notifications.toast_xml("t", "m", log_path=str(log), crash_log_path=str(crash), image_path=str(image))
            )
            self.assertEqual(xml.attrib, {"activationType": "protocol", "launch": crash.resolve().as_uri()})
            self.assertEqual(
                [(a.attrib["content"], a.attrib["arguments"]) for a in xml.findall("./actions/action")],
                [("Open crash log", crash.resolve().as_uri()), ("Open log", log.resolve().as_uri())],
            )
            self.assertIn("%20", xml.findall("./actions/action")[1].attrib["arguments"])
            image_node = xml.find("./visual/binding/image")
            if image_node is None:
                self.fail("The app image must be shown.")
            self.assertEqual(image_node.attrib["placement"], "appLogoOverride")
            only_log = ET.fromstring(  # noqa: S314
                notifications.toast_xml("t", "m", log_path=str(log), crash_log_path=str(Path(folder, "missing.txt")))
            )
            self.assertEqual(only_log.attrib["launch"], log.resolve().as_uri())
            self.assertEqual([a.attrib["content"] for a in only_log.findall("./actions/action")], ["Open log"])
            self.assertIsNone(only_log.find("./visual/binding/image"))
        plain = ET.fromstring(notifications.toast_xml("t", "m"))  # noqa: S314
        self.assertEqual(plain.attrib, {})
        self.assertIsNone(plain.find("actions"))

    def test_links_keep_letters_that_windows_does_not_decode(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder).resolve() / "J\u00fcrgen \u4e2d #1 100%25.txt"
            log.write_text("x", encoding="utf-8")
            for argument in ("log_path", "open_path"):
                xml = ET.fromstring(notifications.toast_xml("t", "m", **{argument: str(log)}))  # noqa: S314
                self.assertTrue(
                    xml.attrib["launch"].endswith("/J\u00fcrgen%20\u4e2d%20%231%20100%2525.txt"), xml.attrib["launch"]
                )

    def test_every_notification_replaces_the_previous_one(self):
        self.assertIn("$toast.Tag = 'completion'", notifications.TOAST_SCRIPT)

    def test_notification_failure_does_not_replace_the_original_report(self):
        with mock.patch.object(notifications, "show", side_effect=OSError("PowerShell denied")), mock.patch.object(
            notifications, "note_ignored"
        ), mock.patch.object(notifications, "print_warn") as warn:
            notifications.complete(
                settings(windows_notification_on_failure=True), "failure", "original error", None, None
            )
            self.assertIn("Windows notification failed", warn.call_args[0][0])


def crash_report() -> Dict[str, object]:
    """A small crash report as the wrapper writes it, with a secret in a local variable."""
    return {
        "exception_type": "ValueError",
        "chain": [
            {
                "frames": [
                    {"filename": "C:\\app\\main.py", "lineno": 3, "name": "<module>", "line": "load()", "app": True}
                ],
                "exception_only": ["ValueError: bad input"],
            }
        ],
        "variables": [{"frames": [{"name": "load", "locals": {"password": "'hunter2'"}, "globals": {}}]}],
        "script": "C:\\app\\main.py",
        "python": "3.14.9",
        "time": "2026-11-20 10:00:00",
    }


class CrashSharingTests(unittest.TestCase):
    def test_the_shared_text_has_the_error_but_never_variable_values(self):
        with mock.patch.object(process_exit, "settings", return_value=settings()):
            text = process_exit.shareable_report(crash_report())
        self.assertIn("ValueError: bad input", text)
        self.assertNotIn("hunter2", text)

    def test_the_shared_text_has_the_versions_and_no_home_folder(self):
        from pyapp.DONT_CHANGE.scripts.github import issues

        report = crash_report()
        report["chain"][0]["frames"][0]["filename"] = "C:\\Users\\" + "bob" + "\\app\\main.py"  # type: ignore[index]
        s = settings(github_repository="you/app", app_version="1.2.0")
        with mock.patch.object(process_exit, "settings", return_value=s):
            text = process_exit.shareable_report(report)
            url = unquote(process_exit.issue_form_url(s, report))
        self.assertIn("App: Example {app} 1.2.0", text)
        self.assertIn(f"Launcher: PyApp-Template {app_api_settings.LAUNCHER_VERSION}", text)
        self.assertIn("%USERPROFILE%\\app\\main.py", text)
        self.assertNotIn("bob", text)
        self.assertIn(f"&{issues.VERSION_FIELD}=App: Example {{app}} 1.2.0, Launcher: PyApp-Template", url)

    def test_what_the_app_hides_reaches_the_crash_window_in_the_report(self):
        from pyapp.DONT_CHANGE.scripts.runtime import _pyapp
        from pyapp.DONT_CHANGE.scripts.standalone import leak_patterns

        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "report.json")
            with mock.patch.object(leak_patterns, "HIDDEN", {"Example GmbH"}):  # in the app's process
                try:
                    raise ValueError("no file for Example GmbH")
                except ValueError as error:
                    _pyapp.save_report(error, __file__, path)
            report = json.loads(Path(path).read_text(encoding="utf-8"))
        s = settings(github_repository="you/app")
        with mock.patch.object(leak_patterns, "HIDDEN", set()), mock.patch.object(
            process_exit, "settings", return_value=s
        ):  # in the launcher's process
            shared = [process_exit.shareable_report(report), unquote(process_exit.issue_form_url(s, report))]
        for text in shared:
            self.assertIn("no file for <hidden>", text)
            self.assertNotIn("Example GmbH", text)

    def test_the_title_of_an_issue_is_cleaned_before_it_is_shortened(self):
        report = crash_report()
        path = "C:\\Users\\" + "First Last" + "\\app\\"
        # The path crosses the length limit: cut first, it would no longer be recognized.
        message = "FileNotFoundError: " + "x" * 80 + " " + path + "y" * 100
        report["chain"][-1]["exception_only"] = [message]  # type: ignore[index]
        s = settings(github_repository="you/app", app_version="1.2.0")
        with mock.patch.object(process_exit, "settings", return_value=s):
            for template in (False, True):
                url = process_exit.issue_form_url(s, report, template=template)
                (title,) = parse_qs(urlsplit(url).query)["title"]
                self.assertIn("%USERPROFILE%", title)
                self.assertNotIn("First", title)
                self.assertLessEqual(len(title), 120)

    def test_the_report_link_of_a_launcher_error_has_a_clean_title(self):
        from pyapp.DONT_CHANGE.scripts import entrypoint

        error = PermissionError("Access denied: C:\\Users\\" + "First Last" + "\\app\\file.txt")
        with contextlib.redirect_stderr(io.StringIO()) as output:
            entrypoint._print_template_report_link(error)
        self.assertIn("%USERPROFILE%", unquote(output.getvalue()))
        self.assertNotIn("First", unquote(output.getvalue()))

    def test_an_error_in_the_launchers_code_can_be_reported_to_the_template(self):
        from pyapp.DONT_CHANGE.scripts.github import issues

        report = crash_report()
        self.assertFalse(issues.is_launcher_error(report))  # the app's own main.py
        launcher_file = str(Path(app_api_settings.DONT_CHANGE_DIR) / "scripts" / "app_api" / "app_api_support.py")
        report["chain"][0]["frames"].append({"filename": launcher_file, "lineno": 9, "name": "x"})  # type: ignore[index]
        self.assertTrue(issues.is_launcher_error(report))
        s = settings(github_repository="you/app")
        with mock.patch.object(process_exit, "settings", return_value=s):
            url = process_exit.issue_form_url(s, report, template=True)
        repository = app_api_settings.TEMPLATE_REPOSITORY
        self.assertTrue(url.startswith(f"https://github.com/{repository}/issues/new?template=bug.yml&title=ValueError"))

    def test_the_issue_form_is_prefilled_and_stays_under_the_address_limit(self):
        from pyapp.DONT_CHANGE.scripts.github import issues

        report = crash_report()
        report["chain"][0]["exception_only"] = ["ValueError: " + "x" * 20000]  # type: ignore[index]
        for repository, start, field in (
            ("you/app", "https://github.com/you/app/issues/new?template=bug.yml&title=ValueError", "&log="),
            ("https://example.org/new", "https://example.org/new?title=ValueError", "&body="),  # any other form
        ):
            s = settings(github_repository=repository)
            with self.subTest(repository=repository), mock.patch.object(process_exit, "settings", return_value=s):
                url = process_exit.issue_form_url(s, report)
            self.assertTrue(url.startswith(start), url[:120])
            self.assertIn(field, url)
            self.assertLessEqual(len(url), issues.URL_LIMIT)
            self.assertIn("shortened", unquote(url))
            self.assertNotIn("hunter2", unquote(url))

    def test_the_repository_is_found_in_the_project_folders_git_remote(self):
        from pyapp.DONT_CHANGE.scripts.github import issues

        cases = (
            ("https://github.com/you/your-app.git", "My App", "you/your-app"),
            ("git@github.com:you/your-app.git", "My App", "you/your-app"),
            ("https://gitlab.com/you/your-app.git", "My App", ""),  # not GitHub
            (
                "https://github.com/FlorianLindinger/PyApp-Template.git",
                "My App",
                "",
            ),  # an app that kept the template's remote
            (
                "https://github.com/FlorianLindinger/PyApp-Template.git",
                "PyApp-Template",
                "FlorianLindinger/PyApp-Template",
            ),
        )
        for url, name, expected in cases:
            with tempfile.TemporaryDirectory() as folder, self.subTest(url=url, name=name):
                (Path(folder) / ".git").mkdir()
                config = f'[core]\n\tbare = false\n[remote "origin"]\n\turl = {url}\n'
                (Path(folder) / ".git" / "config").write_text(config)
                self.assertEqual(issues.detected_repository(folder, name), expected)
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(issues.detected_repository(folder, "My App"), "")  # a copy from a zip: no git

    def test_only_the_enabled_options_are_offered(self):
        from pyapp.DONT_CHANGE.scripts.github import issues

        variables = ["open_variables", "copy_variables"]
        for issue, expected in (
            ("", [*variables, "copy_report"]),  # no git remote found
            ("https://example.org/new", [*variables, "copy_report", "issue"]),
            ("you/app", [*variables, "copy_report", "issue"]),
        ):
            s = settings(github_repository=issue)
            with self.subTest(issue=issue), mock.patch.object(
                process_exit, "settings", return_value=s
            ), mock.patch.object(issues, "detected_repository", return_value=""), mock.patch.object(
                process_exit, "_launch", ("conhost", "")
            ):
                actions = [action for action, _ in process_exit.crash_options(crash_report())]
            self.assertEqual(actions, expected)

    def test_no_issue_option_when_problem_reports_are_off(self):
        s = settings(github_repository="you/app", problem_reports=False)
        with mock.patch.object(process_exit, "settings", return_value=s):
            actions = [action for action, _ in process_exit.crash_options(crash_report())]
        self.assertNotIn("issue", actions)

    def test_copy_puts_the_report_on_the_clipboard(self):
        with mock.patch.object(process_exit, "settings", return_value=settings()), mock.patch.object(
            process_exit,
            "ask",
            side_effect=["3", ""],  # after the two variable choices
        ), mock.patch.object(process_exit, "_launch", ("conhost", "")), mock.patch.object(
            process_exit, "copy_to_clipboard", return_value=True
        ) as copy, mock.patch("builtins.print"):
            process_exit.wait_for_report(crash_report())
        self.assertIn("ValueError: bad input", copy.call_args.args[0])


class CompletionSettingsTests(unittest.TestCase):
    def test_a_crash_restarts_the_app_up_to_the_limit_in_a_row(self):
        s = SimpleNamespace(program_name="App", restart_after_crash=2)
        restarts_env, recovery_env = process_exit.CRASH_RESTARTS_ENV, "PYAPP_CRASH_RECOVERY_NOTICE"
        cases: List[Tuple[Dict[str, str], bool, Optional[str]]] = [
            ({}, True, "1"),  # the first crash after a start by hand
            ({restarts_env: "1"}, True, "2"),
            ({restarts_env: "2"}, False, "2"),  # the limit is reached
            ({recovery_env: "recovered"}, False, None),  # after_interpreter_crash_script ran
        ]
        for environment, restarts, count in cases:
            with tempfile.TemporaryDirectory() as folder, self.subTest(environment=environment), mock.patch.dict(
                os.environ, environment, clear=False
            ), mock.patch("pyapp.DONT_CHANGE.scripts.app_api.app_api_support.start_after_exit") as start, mock.patch(
                "time.sleep"
            ), mock.patch("builtins.print"):
                for name in (restarts_env, recovery_env):
                    if name not in environment:
                        os.environ.pop(name, None)  # patch.dict restores it afterwards
                log = Path(folder) / "log.txt"
                self.assertIs(process_exit.restart_after_crash(s, str(log)), restarts)
                self.assertEqual(start.called, restarts)
                self.assertEqual(os.environ.get(process_exit.CRASH_RESTARTS_ENV), count)
                if restarts:
                    self.assertIn(f"({count} of 2)", log.read_text(encoding="utf-8"))
        with mock.patch("builtins.print"):
            self.assertFalse(
                process_exit.restart_after_crash(SimpleNamespace(program_name="App", restart_after_crash=0), None)
            )

    def test_completion_focus_and_wait_policy_for_each_outcome_close_and_recovery_combination(self):
        # A hidden terminal is restored only by an explicit completion foreground request.
        for outcome in ("success", "failure", "keyboard_interrupt"):
            for close in (False, True):
                for foreground in (False, True):
                    for recovery in (False, True):
                        s = settings(
                            **{
                                "close_after_" + outcome: close,
                                "bring_to_front_after_success": foreground,
                                "bring_to_front_after_failure": foreground,
                            }
                        )
                        with self.subTest(
                            outcome=outcome, close=close, foreground=foreground, recovery=recovery
                        ), mock.patch.object(process_exit, "settings", return_value=s), mock.patch.object(
                            process_exit, "in_browser_terminal", return_value=False
                        ), mock.patch.object(process_exit, "set_terminal_title"), mock.patch.object(
                            process_exit, "set_terminal_icon"
                        ), mock.patch.object(process_exit, "set_terminal_colors"), mock.patch.object(
                            process_exit, "print_report"
                        ), mock.patch.object(process_exit, "write_crash_log", return_value=None), mock.patch.object(
                            process_exit, "unminimize_terminal"
                        ) as restore, mock.patch.object(
                            process_exit, "foreground_terminal"
                        ) as focus, mock.patch.object(process_exit, "wait_for_report") as wait, mock.patch.object(
                            taskbar, "finish"
                        ) as finish:
                            process_exit.complete(outcome, None, keep_open=recovery)
                            stays_open = not close or recovery
                            expected_focus = stays_open and foreground and outcome != "keyboard_interrupt"
                            self.assertEqual(restore.call_count, int(expected_focus))
                            self.assertEqual(focus.call_count, int(expected_focus))
                            self.assertEqual(wait.call_count, int(stays_open and not recovery))
                            finish.assert_called_once_with(s, outcome, stays_open)

    def test_custom_titles_and_sound_paths_are_used(self):
        s = settings(
            close_after_success=False,
            terminal_title_after_success="Done: Example {app}",
            play_sound_after_success=True,
            sound_after_success="sounds/custom.wav",
        )
        with mock.patch.object(process_exit, "settings", return_value=s), mock.patch.object(
            process_exit, "set_terminal_title"
        ) as title, mock.patch.object(process_exit, "set_terminal_icon"), mock.patch.object(
            process_exit, "print_report"
        ), mock.patch.object(process_exit, "wait_for_report"), mock.patch.object(process_exit, "play_sound") as sound:
            process_exit.complete("success", None)
        title.assert_called_once_with("Done: Example {app}")
        sound.assert_called_once_with(str(CODE / "pyapp" / "sounds" / "custom.wav"), wait=True)

    def test_the_end_title_says_what_happened_in_one_line(self):
        s = settings(
            close_after_failure=False,
            terminal_title_after_failure="[{exit_code}] {message} {outcome} {crash_log_path} {app}",
            play_sound_after_failure=False,
        )
        for code, message, expected in (
            (3, "It\n  broke", "[3] It broke failure {crash_log_path} {app}"),
            (True, "Stopped", "[1] Stopped failure {crash_log_path} {app}"),
            (None, "Stopped", "[] Stopped failure {crash_log_path} {app}"),
        ):
            with self.subTest(code=code), mock.patch.multiple(
                process_exit,
                settings=mock.Mock(return_value=s),
                set_terminal_title=mock.DEFAULT,
                set_terminal_icon=mock.DEFAULT,
                set_terminal_colors=mock.DEFAULT,
                write_crash_log=mock.Mock(return_value=None),
                wait_for_report=mock.DEFAULT,
                unminimize_terminal=mock.DEFAULT,
                foreground_terminal=mock.DEFAULT,
            ) as patched, mock.patch("builtins.print"):
                process_exit.complete("failure", None, None, message, exit_code=code)
            patched["set_terminal_title"].assert_called_once_with(expected)
        self.assertEqual(len(notifications.render_title("{message}", "failure", "x" * 900, 1, "")), 200)

    def test_the_exit_code_reaches_the_end_of_the_run(self):
        for code, expected in ((3, 3), (0, 0), (None, 0), ("text", 1), (True, 1)):
            report = {**crash_report(), "kind": "SystemExit", "system_exit_code": code}
            arguments = ["process_exit.py", str(process_exit.ExitMode.APP_EXIT), "", "false", "", "main.py"]
            with self.subTest(code=code), mock.patch.object(sys, "argv", arguments), mock.patch.object(
                process_exit, "settings"
            ), mock.patch.object(process_exit, "load_report", return_value=(report, "")), mock.patch.object(
                process_exit, "complete"
            ) as complete:
                process_exit.main()
            self.assertEqual(complete.call_args.kwargs["exit_code"], expected)

    def test_empty_sound_disables_playback_even_when_switch_is_on(self):
        with mock.patch.object(
            process_exit, "settings", return_value=settings(play_sound_after_success=True, sound_after_success="")
        ), mock.patch.object(process_exit, "print_report"), mock.patch.object(process_exit, "play_sound") as sound:
            process_exit.complete("success", None)
            sound.assert_not_called()

    def test_runtime_fields_preserve_literal_braces_and_do_not_reformat_inserted_values(self):
        values = {
            "message": "bad {outcome} {program_name}",
            "outcome": "failure",
            "log_path": "run.log",
            "crash_log_path": "",
        }
        self.assertEqual(
            notifications.render_text("Example {app}: {message}", values), "Example {app}: bad {outcome} {program_name}"
        )
        self.assertEqual(
            notifications.render_text("literal {unknown} and {unfinished", values), "literal {unknown} and {unfinished"
        )

    def test_new_settings_are_validated_and_old_files_receive_defaults(self):
        for name, value in (
            ("highlight_on_failure", "yes"),
            ("taskbar_flash_on_success", 1),
            ("terminal_allow_minimize", None),
            ("have_running_animation_in_taskbar", "yes"),
            ("windows_notification_on_failure", 1),
            ("sound_after_success", None),
            ("terminal_title_after_success", None),
            ("windows_notification_title", 5),
            ("windows_notification_message_on_failure", None),
        ):
            with self.subTest(name=name), self.assertRaisesRegex(config.SettingsError, name):
                settings_validation.validate(settings(**{name: value}))
        old = settings()
        self.assertIs(old.have_running_animation_in_taskbar, False)
        self.assertEqual(old.sound_after_success, r"%WINDIR%\Media\notify.wav")
        self.assertEqual(old.terminal_title_after_failure, "[Failure] Example {app}")
        self.assertIs(old.terminal_allow_minimize, True)


if __name__ == "__main__":
    unittest.main()
