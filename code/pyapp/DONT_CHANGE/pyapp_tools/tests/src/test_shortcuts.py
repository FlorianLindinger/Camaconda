"""scripts/desktop/shortcuts.py: shortcut names, order, targets, taskbar identity, and removing them."""

from __future__ import annotations

import contextlib
import io
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Dict, List, Tuple
from unittest import mock
from urllib.parse import unquote

from project_location import CODE  # noqa: F401 - makes "pyapp" importable

# isort: split

from pyapp.DONT_CHANGE import pyapp_settings
from pyapp.DONT_CHANGE.scripts.desktop import shortcuts
from pyapp.DONT_CHANGE.scripts.dev_tools import housekeeping


class ShortcutTests(unittest.TestCase):
    def test_default_jump_list_offers_edit_code_next_to_settings(self):
        from pyapp.DONT_CHANGE.data import developer_settings_default as settings
        from pyapp.DONT_CHANGE.scripts.standalone import jump_list

        with mock.patch.object(jump_list, "set_tasks") as set_tasks:
            shortcuts.sync_jump_lists(settings, "app.1")
        self.assertTrue(set_tasks.called)
        icon = Path(pyapp_settings.DEFAULT_ICON_DIR) / "open_code.ico"
        for call in set_tasks.call_args_list:
            tasks = call.args[1]
            titles = [task.title for task in tasks]
            # Listed without the program name around them: "PyApp-Template (Settings)" -> "Settings".
            edit_code = titles.index("Settings") + 1
            task = tasks[edit_code]
            self.assertEqual(task.title, "Edit-Code")
            self.assertEqual(task.arguments, f'--headless "{shortcuts.LAUNCHER_OPEN_CODE}"')
            self.assertEqual(task.icon, str(icon))

    def test_each_start_buttons_jump_list_offers_the_other_start_modes_and_the_chosen_shortcuts(self):
        from pyapp.DONT_CHANGE.scripts.standalone import jump_list

        rows = [
            ("terminal", "App", "app.ico", "W.bat", "app.1", "app.1", ""),
            ("no_terminal", "App (No-Terminal)", "app.ico", "N.bat", "app.1", "app.1W", ""),
            ("browser_terminal", "", "app.ico", "B.bat", "app.1", "app.1B", ""),  # switched off
            ("logs", "App (Logs)", "log.ico", "L.bat", "", None, ""),
            ("stop", "App (STOP)", "stop.ico", "Q.bat", "", None, ""),
        ]
        # settings: no shortcut, left out; "terminal" listed again must not appear twice; a separator
        # never comes first, last or twice in a row.
        entries = ["START_MODES", "SEPARATOR", "stop", "logs", "settings", "terminal"]
        # The lower-case spelling of older settings files still counts as a separator.
        s = SimpleNamespace(
            taskbar_jump_list=[*entries, "SEPARATOR", "separator", "project_folder", "SEPARATOR"], program_name="App"
        )
        with mock.patch.object(shortcuts, "shortcut_definitions", return_value=rows), mock.patch.object(
            jump_list, "set_tasks"
        ) as set_tasks:
            shown = shortcuts.sync_jump_lists(s, "app.1")
        lists = {call.args[0]: [task.title or "---" for task in call.args[1]] for call in set_tasks.call_args_list}
        rest = ["---", "STOP", "Logs", "---", "Open project folder"]
        self.assertEqual(
            lists,
            {"app.1": ["No-Terminal", *rest], "app.1W": ["App", *rest]},  # Windows adds a button's own
        )
        self.assertEqual(shown, lists["app.1"])
        # The no-terminal start opens no console window; the terminal start its minimized one.
        starts = {call.args[0]: call.args[1][0] for call in set_tasks.call_args_list}
        self.assertEqual(starts["app.1"].arguments, '--headless "N.bat" "app.1"')
        self.assertEqual(starts["app.1W"].arguments, '"W.bat" "app.1"')
        stop, logs, folder = (set_tasks.call_args.args[1][i] for i in (2, 3, -1))
        # Openers have no console window either; Stop keeps its visible countdown.
        self.assertEqual(logs.arguments, '--headless "L.bat"')
        stop_icon = Path(pyapp_settings.DEFAULT_ICON_DIR) / "stop.ico"
        self.assertTrue(stop_icon.is_file())
        self.assertEqual((stop.program, stop.arguments, stop.icon), (shortcuts.CONHOST_EXE, '"Q.bat"', str(stop_icon)))
        self.assertEqual(set_tasks.call_args.args[1][0].icon, "app.ico")
        self.assertEqual(folder.icon, folder.program)
        self.assertTrue(folder.program.lower().endswith("explorer.exe"))
        self.assertEqual(folder.arguments, f'"{shortcuts.SHORTCUT_OUTPUT_DIR}"')
        # The only start mode enabled: no other start modes, so no separator in front of the rest.
        s.taskbar_jump_list = ["start_modes", "SEPARATOR", "logs"]  # the lower-case spelling of older files
        with mock.patch.object(shortcuts, "shortcut_definitions", return_value=[rows[0], rows[3]]), mock.patch.object(
            jump_list, "set_tasks"
        ) as set_tasks:
            self.assertEqual(shortcuts.sync_jump_lists(s, "app.1"), ["Logs"])
        s.taskbar_jump_list = []
        with mock.patch.object(shortcuts, "shortcut_definitions", return_value=rows), mock.patch.object(
            jump_list, "set_tasks"
        ) as set_tasks:
            self.assertEqual(shortcuts.sync_jump_lists(s, "app.1"), [])
        self.assertEqual(set_tasks.call_args.args[1], [])  # an empty list removes earlier tasks

    def test_jump_list_dictionary_follows_shortcuts_and_collapses_separators_per_button(self):
        from pyapp.DONT_CHANGE.data import developer_settings_default as defaults
        from pyapp.DONT_CHANGE.scripts.standalone import jump_list

        s = SimpleNamespace(
            **{
                **vars(defaults),
                "program_name": "App",
                "stop_shortcut_name": "App (STOP)",
                "terminal_shortcut_name": "App (Console)",
                "no_terminal_shortcut_name": "",
                "browser_terminal_shortcut_name": "App (Browser)",
                "taskbar_jump_list": {
                    "SEPARATOR_1": "auto",
                    "browser_terminal": "auto",
                    "settings": "off",
                    "SEPARATOR_2": "auto",
                    "no_terminal": "auto",
                    "SEPARATOR_3": "on",
                    "folder": "on",
                    "terminal": "auto",
                    "SEPARATOR_4": "auto",
                    "stop": "on",
                    "SEPARATOR_5": "auto",
                    "restart": "off",
                },
                "jump_list_labels": {"terminal": "", "no_terminal": "Start silently", "browser_terminal": "Browser UI"},
            }
        )

        def menus():
            with mock.patch.object(jump_list, "set_tasks") as set_tasks:
                shortcuts.sync_jump_lists(s, "app.1")
            return [[task.title or "---" for task in call.args[1]] for call in set_tasks.call_args_list]

        self.assertEqual(menus(), [["Browser UI", "---", "STOP"], ["Console", "---", "STOP"]])
        s.taskbar_jump_list["no_terminal"] = "on"
        s.taskbar_jump_list["SEPARATOR_4"] = "off"
        self.assertEqual(
            menus(),
            [["Browser UI", "---", "Start silently", "---", "STOP"], ["Start silently", "---", "Console", "STOP"]],
        )

    def test_the_jump_list_offers_the_issue_forms_only_with_a_repository(self):
        from pyapp.DONT_CHANGE.scripts.github import issues
        from pyapp.DONT_CHANGE.scripts.standalone import jump_list

        rows = [("terminal", "App", "app.ico", "W.bat", "app.1", "app.1", "")]
        s = SimpleNamespace(
            taskbar_jump_list=["report_problem", "request_feature"], github_repository="you/app", program_name="App"
        )
        with mock.patch.object(shortcuts, "shortcut_definitions", return_value=rows), mock.patch.object(
            jump_list, "set_tasks"
        ) as set_tasks:
            self.assertEqual(shortcuts.sync_jump_lists(s, "app.1"), ["Report a problem", "Request a feature"])
            report, request = set_tasks.call_args.args[1]
            # report.bat builds the address on every click, with the versions of that moment.
            self.assertEqual(report.program, shortcuts.CONHOST_EXE)
            self.assertTrue(report.arguments.endswith('report.bat" app bug'))
            self.assertTrue(request.arguments.endswith('report.bat" app feature'))
            self.assertTrue(report.minimized)
            self.assertTrue((Path(shortcuts.ENTRY_BATCHES_DIR) / "report.bat").is_file())
            s.github_repository = ""
            with mock.patch.object(issues, "detected_repository", return_value=""):
                self.assertEqual(shortcuts.sync_jump_lists(s, "app.1"), [])  # nowhere to report
            s.github_repository = "you/app"
            s.problem_reports = False  # each kind can be switched off on its own
            self.assertEqual(shortcuts.sync_jump_lists(s, "app.1"), ["Request a feature"])
            s.feature_requests = False
            self.assertEqual(shortcuts.sync_jump_lists(s, "app.1"), [])

    def test_the_report_action_fills_in_the_versions_and_reports_to_the_template_without_settings(self):
        from pyapp.DONT_CHANGE.scripts import config
        from pyapp.DONT_CHANGE.scripts.actions import report_issue

        s = SimpleNamespace(github_repository="you/app", program_name="App", app_version="2.0")
        with mock.patch.object(config, "settings", return_value=s):
            url = unquote(report_issue.report_url("app", "bug"))
            self.assertTrue(
                url.startswith("https://github.com/you/app/issues/new?template=bug.yml&version=App: App 2.0")
            )
            self.assertNotIn("version=", report_issue.report_url("app", "feature"))  # the form has no such field
        with mock.patch.object(config, "settings", side_effect=ValueError("broken settings")):
            url = report_issue.report_url("template", "bug")  # still opens, without the app's versions
            self.assertEqual(
                url, f"https://github.com/{pyapp_settings.TEMPLATE_REPOSITORY}/issues/new?template=bug.yml"
            )
            with self.assertRaises(ValueError):
                report_issue.report_url("app", "bug")

    def test_minimize_to_tray_is_offered_on_every_button_but_the_browser_terminals(self):
        from pyapp.DONT_CHANGE.scripts.standalone import jump_list

        rows = [
            ("terminal", "App", "app.ico", "W.bat", "app.1", "app.1", ""),
            ("browser_terminal", "App (Browser)", "app.ico", "B.bat", "app.1", "app.1B", ""),
        ]
        s = SimpleNamespace(taskbar_jump_list=["minimize_to_tray"])
        with mock.patch.object(shortcuts, "shortcut_definitions", return_value=rows), mock.patch.object(
            jump_list, "set_tasks"
        ) as set_tasks:
            shortcuts.sync_jump_lists(s, "app.1")
        lists = {call.args[0]: call.args[1] for call in set_tasks.call_args_list}
        self.assertEqual(lists["app.1B"], [])  # hiding the browser would hide every tab
        (task,) = lists["app.1"]
        self.assertEqual(task.title, "Minimize to tray")
        self.assertTrue(task.minimized)  # the helper's console never comes to the front
        self.assertEqual(task.program, shortcuts.CONHOST_EXE)
        self.assertTrue(task.arguments.endswith('minimize_to_tray.bat"'))
        self.assertTrue((Path(shortcuts.ENTRY_BATCHES_DIR) / "minimize_to_tray.bat").is_file())

    def test_jump_list_tasks_use_their_standalone_icons(self):
        from pyapp.DONT_CHANGE.scripts.github import issues
        from pyapp.DONT_CHANGE.scripts.standalone import jump_list

        shortcut_entries = ["settings", "logs", "crash_logs", "stop", "open_code", "folder"]
        rows = [
            ("terminal", "App", "app.ico", "W.bat", "app.1", "app.1", ""),
            *((kind, kind, "composite.ico", "Q.bat", "", None, "") for kind in shortcut_entries),
        ]
        entries = [
            *shortcut_entries,
            "minimize_to_tray",
            "always_on_top",
            "restart",
            "report_problem",
            "request_feature",
            "check_for_updates",
        ]
        s = SimpleNamespace(
            taskbar_jump_list=entries,
            github_repository="you/app",
            check_for_app_updates=True,
            app_version="1.0",
            program_name="App",
        )
        with mock.patch.object(shortcuts, "shortcut_definitions", return_value=rows), mock.patch.object(
            jump_list, "set_tasks"
        ) as set_tasks, mock.patch.object(issues, "detected_repository", return_value=""):
            shortcuts.sync_jump_lists(s, "app.1")
        icons = [Path(task.icon) for task in set_tasks.call_args.args[1]]
        self.assertEqual([icon.stem for icon in icons], entries)
        for icon in icons:
            self.assertTrue(icon.is_file(), icon)
            self.assertEqual(icon.parent, Path(pyapp_settings.DEFAULT_ICON_DIR))

    def test_an_own_symbol_png_becomes_the_jump_list_icon_by_itself(self):
        from pyapp.DONT_CHANGE.scripts.standalone import image_tools

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(shortcuts, "GENERATED_DIR", folder):
            ico = Path(folder, "folder.ico")
            bundled = shortcuts._task_icon("folder", str(ico))
            self.assertEqual(Path(bundled).parent, Path(shortcuts.DEFAULT_ICON_DIR))  # no own symbol yet
            symbol = Path(folder, "folder_symbol.png")
            symbol.write_bytes(b"camera")

            def build(output: str, base: str) -> str:
                Path(output).write_bytes(Path(base).read_bytes())
                return output

            with mock.patch.object(image_tools, "generate_ico_from_png", side_effect=build) as generate:
                first = shortcuts._task_icon("folder", str(ico))
                self.assertEqual(shortcuts._task_icon("folder", str(ico)), first)  # built once
                symbol.write_bytes(b"new camera")
                second = shortcuts._task_icon("folder", str(ico))
            self.assertEqual(generate.call_count, 2)
            # A new picture gets a new path (Windows caches icons by path); the old one is removed.
            self.assertNotEqual(first, second)
            self.assertFalse(Path(first).exists())
            self.assertEqual(Path(second).read_bytes(), b"new camera")

    def test_jump_list_labels_replace_any_title(self):
        from pyapp.DONT_CHANGE.scripts.standalone import jump_list

        rows = [
            ("terminal", "App", "app.ico", "W.bat", "app.1", "app.1", ""),
            ("no_terminal", "App (No-Terminal)", "app.ico", "N.bat", "app.1", "app.1W", ""),
            ("settings", "App (Settings)", "settings.ico", "S.bat", "", None, ""),
            ("logs", "Logs of App", "log.ico", "L.bat", "", None, ""),  # a name of the developer's own
            ("folder", "App (Captures)", "folder.ico", "F.bat", "", None, ""),
        ]
        s = SimpleNamespace(
            taskbar_jump_list=["settings", "logs", "folder", "restart", "START_MODES"],
            program_name="App",
            open_folder_path="..\\..\\captures",
            jump_list_labels={
                "restart": "Restart App",
                "no_terminal": "Start without terminal",
                "folder": "<folder> folder",
            },
        )
        with mock.patch.object(shortcuts, "shortcut_definitions", return_value=rows), mock.patch.object(
            jump_list, "set_tasks"
        ):
            shown = shortcuts.sync_jump_lists(s, "app.1")
        self.assertEqual(shown, ["Settings", "Logs of App", "Captures folder", "Restart App", "Start without terminal"])

    def test_always_on_top_is_offered_except_in_the_browser_and_switches_the_app_windows_else_the_terminal(self):
        from pyapp.DONT_CHANGE.scripts.actions import always_on_top
        from pyapp.DONT_CHANGE.scripts.desktop import app_window_settings
        from pyapp.DONT_CHANGE.scripts.standalone import jump_list

        rows = [
            ("terminal", "App", "app.ico", "W.bat", "app.1", "app.1", ""),
            ("browser_terminal", "App (Browser)", "app.ico", "B.bat", "app.1", "app.1B", ""),
        ]
        s = SimpleNamespace(taskbar_jump_list=["always_on_top"], program_name="App")
        with mock.patch.object(shortcuts, "shortcut_definitions", return_value=rows), mock.patch.object(
            jump_list, "set_tasks"
        ) as set_tasks:
            shortcuts.sync_jump_lists(s, "app.1")
        lists = {call.args[0]: call.args[1] for call in set_tasks.call_args_list}
        self.assertEqual(lists["app.1B"], [])  # a browser tab cannot stay on top by itself
        (task,) = lists["app.1"]
        self.assertEqual((task.title, task.minimized), ("Always on top (on/off)", True))
        self.assertTrue(task.arguments.endswith('always_on_top.bat"'))
        self.assertTrue((Path(shortcuts.ENTRY_BATCHES_DIR) / "always_on_top.bat").is_file())
        # Some windows not on top: all go on top. All on top: all go back.
        for topmost, expected in (({5}, True), ({5, 6}, False)):
            with self.subTest(topmost=topmost), mock.patch.object(
                app_window_settings, "is_topmost", side_effect=topmost.__contains__
            ), mock.patch.object(app_window_settings, "set_topmost") as switch:
                self.assertIs(always_on_top.toggle([5, 6]), expected)
                self.assertEqual(switch.call_args_list, [mock.call(5, expected), mock.call(6, expected)])
        # An instance with app windows switches only them; one without switches its terminal.
        records = [{"pid": 1, "console_hwnd": 9, "job": None}]
        cases: List[Tuple[List[int], Dict[str, List[int]]]] = [
            ([5], {"windows": [5], "terminal": []}),
            ([], {"windows": [], "terminal": [9]}),
        ]
        for app_windows, expected in cases:
            with self.subTest(app_windows=app_windows), mock.patch(
                "pyapp.DONT_CHANGE.scripts.desktop.windows_focus.app_windows", return_value=app_windows
            ), mock.patch(
                "pyapp.DONT_CHANGE.scripts.standalone.processes.process_tree", return_value={1, 2}
            ), mock.patch.object(always_on_top.ctypes, "windll", create=True), mock.patch.object(
                always_on_top, "_class_name", return_value=always_on_top.CLASSIC_CONSOLE_CLASS
            ):
                self.assertEqual(always_on_top.instance_windows(records), expected)
        # The notification says the new state plainly.
        self.assertEqual(
            always_on_top.notice("App", True, "windows"),
            (
                "Always on top: ON",
                "App's window now stays above all other windows. Click the same entry again to turn it off.",
            ),
        )
        self.assertEqual(always_on_top.notice("App", False, "terminal")[0], "Always on top: OFF")
        self.assertIn("App's terminal no longer stays on top", always_on_top.notice("App", False, "terminal")[1])
        self.assertIn(
            "is not running. Its next start opens like other windows", always_on_top.notice("App", False, "")[1]
        )

    def test_restart_starts_the_clicked_buttons_way_again(self):
        from pyapp.DONT_CHANGE.scripts.standalone import jump_list

        rows = [
            ("terminal", "App", "app.ico", "W.bat", "app.1", "app.1", ""),
            ("no_terminal", "App (No-Terminal)", "app.ico", "N.bat", "app.1", "app.1W", ""),
        ]
        s = SimpleNamespace(taskbar_jump_list=["restart"])
        with mock.patch.object(shortcuts, "shortcut_definitions", return_value=rows), mock.patch.object(
            jump_list, "set_tasks"
        ) as set_tasks:
            shortcuts.sync_jump_lists(s, "app.1")
        lists = {call.args[0]: call.args[1] for call in set_tasks.call_args_list}
        for app_id, target in (("app.1", "W.bat"), ("app.1W", "N.bat")):
            (task,) = lists[app_id]
            self.assertEqual((task.title, task.minimized), ("Restart", True))
            self.assertTrue(task.arguments.endswith(f'restart.bat" "{target}" "app.1"'), task.arguments)
        self.assertTrue((Path(shortcuts.ENTRY_BATCHES_DIR) / "restart.bat").is_file())

    def test_stop_reports_the_number_of_instances_stopped(self):
        from pyapp.DONT_CHANGE.scripts.actions import stop_program

        settings = SimpleNamespace(program_name="App", stop_timeout_seconds=1)
        for count, message in ((1, "Stopped one instance of App."), (2, "Stopped 2 instances of App.")):
            with self.subTest(count=count), mock.patch.object(
                stop_program, "settings", return_value=settings
            ), mock.patch.object(
                stop_program, "stop_running_instances", return_value=(count, 0, [])
            ), mock.patch.object(stop_program, "delete_finished_run_folders"), mock.patch.object(
                stop_program, "enable_unminimize_and_foreground_terminal_on_first_print"
            ), mock.patch.object(stop_program, "print_close_countdown"), mock.patch.object(
                stop_program, "print_success"
            ) as success:
                stop_program.main()
                success.assert_called_once_with(message)

    def test_restart_stops_then_starts_and_only_reports_a_failed_stop(self):
        from pyapp.DONT_CHANGE.scripts import launcher_ui
        from pyapp.DONT_CHANGE.scripts.actions import restart_program

        s = SimpleNamespace(program_name="App", stop_timeout_seconds=1)
        argv = ["restart_program.py", "W.bat", "app.1"]
        with mock.patch.object(restart_program, "settings", return_value=s), mock.patch.object(
            restart_program.ctypes, "windll", create=True
        ), mock.patch.object(restart_program.sys, "argv", argv), mock.patch.object(
            launcher_ui, "delete_finished_run_folders"
        ), mock.patch.object(restart_program, "start") as start, mock.patch.object(
            restart_program, "_notify"
        ) as notify:
            with mock.patch.object(launcher_ui, "stop_running_instances", return_value=(1, 0, [])):
                restart_program.main()
            start.assert_called_once_with(["W.bat", "app.1"])
            with mock.patch.object(launcher_ui, "stop_running_instances", return_value=(0, 0, ["pid 5"])):
                restart_program.main()
            start.assert_called_once()  # not started again while the old one still runs
            notify.assert_called_once()

    def test_check_for_updates_is_offered_only_with_update_checks(self):
        from pyapp.DONT_CHANGE.scripts.standalone import jump_list

        rows = [("terminal", "App", "app.ico", "W.bat", "app.1", "app.1", "")]
        s = SimpleNamespace(
            taskbar_jump_list=["check_for_updates"],
            github_repository="you/app",
            check_for_app_updates=True,
            app_version="1.0",
            program_name="App",
        )
        with mock.patch.object(shortcuts, "shortcut_definitions", return_value=rows), mock.patch.object(
            jump_list, "set_tasks"
        ) as set_tasks:
            self.assertEqual(shortcuts.sync_jump_lists(s, "app.1"), ["Check for updates"])
            (task,) = set_tasks.call_args.args[1]
            self.assertFalse(task.minimized)  # its window shows the answer
            self.assertTrue(task.arguments.endswith('check_for_updates.bat"'))
            self.assertTrue((Path(shortcuts.ENTRY_BATCHES_DIR) / "check_for_updates.bat").is_file())
            changes: List[Dict[str, object]] = [
                {"check_for_app_updates": False},
                {"app_version": None},
                {"github_repository": "https://x.org/new"},
            ]
            for change in changes:
                with self.subTest(change=change), mock.patch.dict(s.__dict__, change):
                    self.assertEqual(shortcuts.sync_jump_lists(s, "app.1"), [])

    def test_check_for_updates_asks_now_and_remembers_the_answer(self):
        from pyapp.DONT_CHANGE.scripts.actions import check_for_updates
        from pyapp.DONT_CHANGE.scripts.github import app_update, update_check

        s = SimpleNamespace(
            program_name="App", app_version="1.2.0", github_repository="you/app", check_for_app_updates=True
        )
        newer = {"version": "1.3.0", "url": "https://github.com/you/app/releases/tag/v1.3.0", "notes": "- Faster"}
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(
            app_update, "STATE_PATH", Path(folder) / "state.json"
        ):
            # A check from today does not stop a click from asking again.
            app_update.write_state({"repository": "you/app", "checked": time.time(), "latest": None})
            with mock.patch.object(update_check, "fetch_release", return_value=(newer, "")):
                title, _message, url = check_for_updates.update_message(s)
            self.assertEqual((title, url), ("App 1.3.0 is available", newer["url"]))
            with mock.patch.object(update_check, "fetch_release", return_value=(newer, "")):
                self.assertEqual(check_for_updates._check(s)[4], "- Faster")  # shown below the versions
            long_notes = "\r\n".join(f"line {n}" for n in range(1, 41))
            shown = check_for_updates._shortened(long_notes).split("\n")
            self.assertEqual(shown[-1], "... 10 more lines on the release page")
            self.assertEqual(len(shown), check_for_updates.NOTES_LINES + 1)
            # The next start neither asks GitHub nor announces the same version again.
            self.assertIsNone(
                app_update.release_to_announce("you/app", "1.2.0", fetch=mock.Mock(side_effect=AssertionError))
            )
            s.app_version = "1.3.0"
            with mock.patch.object(update_check, "fetch_release", return_value=(newer, "")):
                self.assertEqual(
                    check_for_updates.update_message(s)[1:], ("You have the latest version (1.3.0).", None)
                )
            offline = "No internet connection: api.github.com could not be found."
            with mock.patch.object(update_check, "fetch_release", return_value=(None, offline)):
                self.assertEqual(check_for_updates.update_message(s)[1], offline)
            s.app_version = None
            self.assertIn("set app_version", check_for_updates.update_message(s)[1])

    def test_windows_startup_is_opt_in_and_each_mode_uses_the_existing_launcher(self):
        s = SimpleNamespace(start_with_windows=False)
        with mock.patch.object(shortcuts, "special_folder") as folder:
            self.assertIsNone(shortcuts.create_windows_startup_shortcut(s, "app.copy"))
            folder.assert_not_called()
        s = SimpleNamespace(program_name="Example", start_with_windows=True)
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(
            shortcuts, "special_folder", return_value=folder
        ), mock.patch.object(shortcuts, "generate_shortcut", return_value="created.lnk") as create:
            for mode, launcher, suffix in (
                ("terminal", shortcuts.LAUNCHER_TERMINAL, ""),
                ("no_terminal", shortcuts.LAUNCHER_NO_TERMINAL, shortcuts.NO_TERMINAL_APP_ID_SUFFIX),
                ("browser", shortcuts.LAUNCHER_BROWSER_TERMINAL, shortcuts.BROWSER_APP_ID_SUFFIX),
            ):
                s.windows_startup_launch_mode = mode
                self.assertEqual(shortcuts.create_windows_startup_shortcut(s, "app.copy"), "created.lnk")
                self.assertEqual(create.call_args.args[2], launcher)
                self.assertEqual(create.call_args.kwargs["app_id"], "app.copy" + suffix)
                self.assertEqual(create.call_args.kwargs["args"], "app.copy")
                self.assertEqual(create.call_args.kwargs["headless"], mode == "no_terminal")

    @unittest.skipUnless(os.name == "nt", "Windows shell links")
    def test_startup_link_is_owned_recorded_and_removed_without_touching_an_unrelated_file(self):
        s = SimpleNamespace(program_name="Example", start_with_windows=True, windows_startup_launch_mode="no_terminal")
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(
            shortcuts, "special_folder", return_value=folder
        ), mock.patch.object(shortcuts, "CREATED_SHORTCUTS_LIST_PATH", str(Path(folder) / "created.json")):
            created = shortcuts.create_windows_startup_shortcut(s, "app.copy")
            self.assertIsNotNone(created)
            self.assertTrue(Path(created).is_file())
            self.assertTrue(shortcuts.is_generated_shortcut(created))
            shortcuts.write_created_shortcuts([created])
            s.start_with_windows = False
            self.assertIsNone(shortcuts.create_windows_startup_shortcut(s, "app.copy"))
            self.assertEqual(shortcuts.remove_shortcuts(shortcuts.read_created_shortcuts()), [created])
            Path(created).write_text("handmade", encoding="utf-8")
            s.start_with_windows = True
            with self.assertRaisesRegex(FileExistsError, "unrelated"):
                shortcuts.create_windows_startup_shortcut(s, "app.copy")
            self.assertEqual(Path(created).read_text(encoding="utf-8"), "handmade")

    @unittest.skipUnless(os.name == "nt", "Windows shell links")
    def test_shortcut_default_start_in_is_empty(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder, "shortcut location")
            shortcut = shortcuts.generate_shortcut(
                "Working folder probe", None, str(Path(folder, "target.cmd")), output_dir=str(output)
            )
            # IShellLink's HasWorkingDir flag (bit 4 of LinkFlags at byte 20).
            flags = int.from_bytes(Path(shortcut).read_bytes()[20:24], "little")
            self.assertEqual(flags & 0x10, 0)

    @unittest.skipUnless(os.name == "nt", "Windows shell links")
    def test_a_headless_shortcut_passes_the_option_before_the_target(self):
        with tempfile.TemporaryDirectory() as folder:
            target = str(Path(shortcuts.ENTRY_BATCHES_DIR) / "N.bat")
            shortcut = shortcuts.generate_shortcut(
                "Headless probe", None, target, "app.1", output_dir=folder, headless=True
            )
            self.assertIn(f'--headless "{target}" "app.1"'.encode("utf-16le"), Path(shortcut).read_bytes())
            self.assertTrue(shortcuts.is_generated_shortcut(shortcut))

    @unittest.skipUnless(os.name == "nt", "Windows shell links")
    def test_explicit_shortcut_start_folder_is_preserved(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder, "shortcut location")
            override = Path(folder, "explicit start folder")
            shortcut = shortcuts.generate_shortcut(
                "Working folder probe",
                None,
                str(Path(folder, "target.cmd")),
                wdir=str(override),
                output_dir=str(output),
            )
            self.assertIn(str(override).encode("utf-16le"), Path(shortcut).read_bytes())

    def test_taskbar_identity_is_per_project_folder(self):
        first = shortcuts.project_app_id("PyApp-Template", "D:/A")
        self.assertEqual(first, shortcuts.project_app_id("PyApp-Template", "D:/A"))
        self.assertNotEqual(first, shortcuts.project_app_id("PyApp-Template", "D:/B"))
        self.assertTrue(first.startswith("pyapp-template."))
        self.assertTrue(shortcuts.project_app_id("名前", "D:/A").startswith("pyapp."))
        self.assertLessEqual(len(shortcuts.project_app_id("x" * 300, "D:/A")), 128)

    def test_shortcut_file_names(self):
        self.assertEqual(shortcuts.shortcut_filename("My App"), "My App.lnk")
        cleaned = shortcuts.shortcut_filename('a<b>c:"d/e')
        self.assertTrue(cleaned.endswith(".lnk"))
        self.assertFalse(set('<>:"/') & set(cleaned))
        long_a, long_b = shortcuts.shortcut_filename("x" * 300 + "a"), shortcuts.shortcut_filename("x" * 300 + "b")
        self.assertNotEqual(long_a, long_b)
        self.assertLessEqual(len(long_a), 255)

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_shortcuts_are_made_in_their_listed_order(self):
        names = (
            "terminal_shortcut_name",
            "no_terminal_shortcut_name",
            "browser_terminal_shortcut_name",
            "open_settings_shortcut_name",
            "stop_shortcut_name",
            "open_log_folder_shortcut_name",
            "open_crash_log_folder_shortcut_name",
            "open_code_shortcut_name",
            "open_folder_shortcut_name",
        )
        s = SimpleNamespace(
            program_name="App", user_settings_path="settings.py", open_folder_path="captures", **{n: n for n in names}
        )
        kinds = [d[0] for d in shortcuts.shortcut_definitions(s, "app")]
        expected = [
            "terminal",
            "no_terminal",
            "browser_terminal",
            "settings",
            "stop",
            "logs",
            "crash_logs",
            "open_code",
            "folder",
        ]
        self.assertEqual(kinds, expected)
        # Without a settings file or folder there is no settings or folder shortcut, whatever its name.
        s.user_settings_path = ""
        s.open_folder_path = ""
        kinds = [d[0] for d in shortcuts.shortcut_definitions(s, "app")]
        self.assertEqual(kinds, [k for k in expected if k not in ("settings", "folder")])


class RemoveShortcutsTests(unittest.TestCase):
    def test_shortcuts_that_could_not_be_removed_stay_recorded(self):
        written: List[List[str]] = []

        def record(paths: List[str], *_arguments: object) -> None:
            written.append(list(paths))

        with mock.patch.object(shortcuts, "read_created_shortcuts", return_value=["a.lnk", "b.lnk"]), mock.patch.object(
            shortcuts, "remove_shortcuts", return_value=["a.lnk"]
        ), mock.patch.object(shortcuts, "is_generated_shortcut", return_value=True), mock.patch.object(
            shortcuts, "write_created_shortcuts", side_effect=record
        ), contextlib.redirect_stdout(io.StringIO()):
            housekeeping.cmd_remove_shortcuts([])
        self.assertEqual(written, [["b.lnk"]])


if __name__ == "__main__":
    unittest.main()
