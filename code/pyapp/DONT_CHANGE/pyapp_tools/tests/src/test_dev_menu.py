"""The dev tools menu offers every command exactly once."""

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from unittest import mock

import project_location  # also makes this checkout's code importable
from pyapp.DONT_CHANGE.scripts import console_tools
from pyapp.DONT_CHANGE.scripts.dev_tools import app_checks, app_tests, common
from pyapp.DONT_CHANGE.scripts.dev_tools import main as dev_tools
from pyapp.DONT_CHANGE.scripts.dev_tools.compiling import compilation, compile_presets, linux_build
from pyapp.DONT_CHANGE.scripts.errors import SetupError


class MenuTests(unittest.TestCase):
    def test_every_command_is_in_the_menu_once_except_template_development(self):
        names = [name for _, group in dev_tools.MENU_GROUPS for name in group]
        names += [name for _, group in dev_tools.COMPILATION_GROUPS for name in group]
        names += [name for _, group in dev_tools.LINUX_COMPILATION_GROUPS for name in group]
        self.assertNotIn("test", names)  # the launcher's own tests: run_all.bat
        self.assertEqual(sorted(names + list(dev_tools.COMMAND_LINE_ONLY)), sorted(dev_tools.COMMANDS))

    def test_the_compilation_menu_groups_windows_builds_and_offers_the_github_build(self):
        with mock.patch.object(dev_tools, "_run_menu") as show:
            dev_tools.cmd_compilation_menu([])
            groups = dict(show.call_args.args[0]())
            default, release = groups["Build"]
            self.assertTrue(default.default_name)
            self.assertEqual(release.arguments, ("--on-existing", "prompt", "--github"))
            names = set()
            for entry, variant in zip(groups["Windows builds"], ("Console", "No console", "Browser")):
                self.assertTrue(entry.line.startswith(f"Windows {variant}"))
                entry.submenu()
                (rows,) = [rows for _, rows in show.call_args.args[0]()]
                for name, row in zip(("PyInstaller", "Nuitka", "Nuitka optimized"), rows):
                    self.assertIn(name.ljust(24), row.line)
                    self.assertNotIn(".exe", row.line)
                names |= {row.arguments[-1] for row in rows}
        base = compile_presets.base_presets()
        self.assertEqual(names, {name for name, value in compile_presets.windows_presets().items() if name in base})
        self.assertEqual(
            [entry.command for title, _ in dev_tools.COMPILATION_GROUPS for entry in groups[title]],
            [name for _, group in dev_tools.COMPILATION_GROUPS for name in group],
        )

    def test_the_first_menu_is_short_and_typed_names_reach_every_tool(self):
        listed = [name for _, group in dev_tools.MENU_GROUPS for name in group]
        self.assertLessEqual(set(dev_tools.COMMON_COMMANDS) | set(dev_tools.RISKY_COMMANDS), set(listed))
        self.assertLessEqual(set(listed), set(dev_tools.MENU_LABELS))
        # An exact name, a unique part, one of several matches, the full menu, nothing found.
        answers = ["sync", "startup-p", "ruff", "1", "q", str(len(dev_tools.COMMON_COMMANDS) + 1), "1", "q", "xyz", "q"]
        with mock.patch.object(dev_tools, "ask", side_effect=answers), mock.patch.object(
            dev_tools, "run_command"
        ) as run, mock.patch.object(dev_tools, "wait_for_enter"), contextlib.redirect_stdout(
            io.StringIO()
        ) as output, contextlib.redirect_stderr(io.StringIO()) as errors:
            dev_tools.cmd_menu([])
        self.assertEqual(
            [call.args[0] for call in run.call_args_list], ["sync", "startup-profile", "check-ruff", listed[0]]
        )
        self.assertIn("the name of a tool", output.getvalue() + errors.getvalue())

    def test_zero_runs_make_portable_from_the_top_of_the_compilation_menu(self):
        with mock.patch.object(dev_tools, "ask", side_effect=["0", "q"]), mock.patch.object(
            dev_tools, "run_command"
        ) as run, mock.patch.object(dev_tools, "wait_for_enter"), contextlib.redirect_stdout(io.StringIO()) as output:
            dev_tools.cmd_compilation_menu([])
        run.assert_called_once_with("make-self-contained", [])
        self.assertLess(output.getvalue().index("Make portable"), output.getvalue().index("Build release locally"))

    def test_the_linux_menu_lists_every_build_directly_and_returns_after_each(self):
        with mock.patch.object(dev_tools, "ask", side_effect=["", "2", "q"]) as ask, mock.patch.object(
            dev_tools, "run_command"
        ) as run, mock.patch.object(dev_tools, "wait_for_enter") as pause, contextlib.redirect_stdout(
            io.StringIO()
        ) as shown:
            dev_tools.cmd_linux_compilation_menu([])
        ask.assert_called_with("Choose a number (Enter = Linux Folder executable / Nuitka, b = back):")
        self.assertEqual(shown.getvalue().count("<- Enter"), 3)  # one default in each of the three drawings
        self.assertNotIn("from source", shown.getvalue())
        self.assertEqual(
            run.call_args_list,
            [
                mock.call("compile-linux", ["--on-existing", "prompt", "--preset", preset])
                for preset in ("nuitka-folder-console", "custom-nuitka-folder-console")
            ],
        )
        titles = [title for title, _ in linux_build.linux_menu_groups()]
        self.assertEqual(
            titles,
            [
                f"Linux {kind} · {origin}"
                for kind in ("Folder executable", "Single executable")
                for origin in ("Presets", "Custom")
            ],
        )
        offered = [row for _, rows in linux_build.linux_menu_groups() for row in rows]
        self.assertFalse([name for name, _, _ in offered if "pyinstaller" in name or "console" not in name])
        self.assertEqual(pause.call_count, 2)

    def test_cancelling_a_linux_build_redraws_its_menu_without_a_pause(self):
        def cancel(*_args: object, **_kwargs: object) -> None:
            console_tools.finish_tool("CANCELLED")

        with mock.patch.object(dev_tools, "ask", side_effect=["1", "q"]), mock.patch.object(
            compilation,
            "select_build_output",
            side_effect=cancel,
        ), mock.patch.object(dev_tools, "wait_for_enter") as pause, contextlib.redirect_stdout(io.StringIO()):
            dev_tools.cmd_linux_compilation_menu([])
        pause.assert_not_called()

    def test_completed_build_can_open_its_output_folder_before_returning(self):
        folder = Path("build output")

        def finish(_name: str, _arguments: List[str]) -> None:
            console_tools.finish_tool("DONE", folder=folder)

        with mock.patch.object(dev_tools, "ask", side_effect=["1", "", "b"]), mock.patch.object(
            dev_tools, "run_command", side_effect=finish
        ), mock.patch.object(dev_tools, "wait_for_enter") as pause, mock.patch(
            "pyapp.DONT_CHANGE.scripts.app_api.app_api_support.show_in_explorer", return_value=True
        ) as explorer, contextlib.redirect_stdout(io.StringIO()):
            dev_tools.cmd_linux_compilation_menu([])
        pause.assert_not_called()
        explorer.assert_called_once_with(str(folder), "", new_window=True)

    def test_a_build_opens_its_output_folder_without_a_question(self):
        def finish(_name: str, _arguments: List[str]) -> None:
            console_tools.finish_tool("DONE", folder=Path("build output"), open_folder=True)

        for result in (True, False, OSError()):
            with self.subTest(result=result), mock.patch.object(
                dev_tools, "ask", side_effect=["1", "b"]
            ), mock.patch.object(dev_tools, "run_command", side_effect=finish), mock.patch.object(
                dev_tools, "wait_for_enter"
            ) as pause, mock.patch(
                "pyapp.DONT_CHANGE.scripts.app_api.app_api_support.show_in_explorer", side_effect=[result]
            ) as explorer, contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                dev_tools.cmd_linux_compilation_menu([])
                explorer.assert_called_once_with("build output", "", new_window=True)
                pause.assert_called_once()  # the result stays readable
                self.assertFalse(console_tools.opens_result())

    def test_b_and_q_leave_the_output_folder_closed(self):
        for answer in ("b", "q", "n", EOFError()):
            with self.subTest(answer=answer), mock.patch.object(
                dev_tools, "ask", side_effect=[answer]
            ) as ask, mock.patch("pyapp.DONT_CHANGE.scripts.app_api.app_api_support.show_in_explorer") as explorer:
                dev_tools._offer_output_folder(Path("build output"), "b = back")
                self.assertEqual(ask.call_args.args[0], "Open the output folder? (Enter = open, b = back):")
                explorer.assert_not_called()

    def test_a_generated_file_is_selected_in_explorer(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(dev_tools, "ask", return_value=""), mock.patch(
            "pyapp.DONT_CHANGE.scripts.app_api.app_api_support.show_in_explorer", return_value=True
        ) as explorer:
            program = Path(folder) / "app.exe"
            program.touch()
            dev_tools._offer_output_folder(program, "b = back")
        explorer.assert_called_once_with(str(program.parent), str(program), new_window=True)

    def test_the_copies_have_the_order_of_their_originals_and_other_presets_follow(self):
        base = compile_presets.base_presets()
        own = {
            "mine": {"mode": "onefile", "variant": "browser"},
            "old-folder": {"mode": "standalone"},
            **{name: {**copy, "lto": "changed"} for name, copy in compile_presets.custom_copies(base).items()},
        }
        with mock.patch.object(compile_presets, "_custom_presets", return_value=own):
            groups = dict(compile_presets.preset_menu_groups())
            single = [name for name, _, _ in groups["Windows Browser · Presets"]]
            yours = [name for name, _, _ in groups["Windows Browser · Custom"]]
        self.assertEqual(yours, [*(f"custom-{name}" for name in single), "mine"])

    def test_unchanged_copies_are_hidden_unless_one_is_the_default(self):
        copies = compile_presets.custom_copies(compile_presets.base_presets())
        with mock.patch.object(compile_presets, "_custom_presets", return_value=copies):
            for default in ("nuitka-exe", "custom-nuitka-exe"):
                with self.subTest(default=default), mock.patch.object(
                    compile_presets, "configured_preset", return_value=default
                ):
                    groups = compile_presets.preset_menu_groups()
                    shown = [row[0] for title, rows in groups if "Custom" in title for row in rows]
                    self.assertEqual(shown, [default] if default in copies else [])

    def test_enter_builds_the_default_preset_and_q_quits(self):
        with mock.patch.object(dev_tools, "configured_preset", return_value="nuitka-exe-browser"), mock.patch.object(
            dev_tools, "ask", side_effect=["", "q"]
        ) as ask, mock.patch.object(dev_tools, "run_command") as run, mock.patch.object(
            dev_tools, "wait_for_enter"
        ), mock.patch.dict(os.environ, {"NO_COLOR": "1"}), contextlib.redirect_stdout(io.StringIO()) as shown:
            dev_tools.cmd_compilation_menu([])
        marked = [line for line in shown.getvalue().splitlines() if line.endswith("<- Enter")]
        self.assertEqual(len(marked), 2)  # one line each time the menu is shown
        self.assertIn("/ Nuitka", marked[0])
        self.assertEqual(ask.call_args.args[0], "Choose a number (Enter = Windows Browser · Presets / Nuitka):")
        run.assert_called_once_with("compile-app", ["--on-existing", "prompt", "--preset", "nuitka-exe-browser"])

    def test_the_main_menu_opens_the_compilation_menu_without_an_extra_pause(self):
        with mock.patch.object(dev_tools, "ask", side_effect=["compilation", "q", ""]), mock.patch.object(
            dev_tools, "wait_for_enter"
        ) as pause, mock.patch("builtins.print"):
            dev_tools.cmd_menu([])
        pause.assert_not_called()
        self.assertIn("compilation", dev_tools.NO_PAUSE)

    def test_a_failed_build_returns_to_the_compilation_menu(self):
        groups = [("Windows Console · Presets", [("nuitka-exe", "Nuitka", ""), ("pyinstaller-exe", "PyInstaller", "")])]
        with mock.patch.object(dev_tools, "preset_menu_groups", return_value=groups), mock.patch.object(
            dev_tools, "ask", side_effect=["3", "1", "2", "q", "q"]
        ), mock.patch.object(
            compilation, "_compile_selected", side_effect=[SetupError("Build failed"), None]
        ) as build, mock.patch.object(common, "wait_for_enter") as failure_pause, mock.patch.object(
            dev_tools, "wait_for_enter"
        ) as success_pause, contextlib.redirect_stdout(io.StringIO()) as output:
            dev_tools.cmd_compilation_menu([])
        self.assertEqual([call.args[1] for call in build.call_args_list], ["nuitka-exe", "pyinstaller-exe"])
        self.assertEqual(build.call_args.args[0].on_existing, "prompt")
        self.assertIn("Build failed", output.getvalue())
        failure_pause.assert_called_once()
        success_pause.assert_called_once()

    def test_unexpected_command_failure_keeps_the_menu_open(self):
        show_help = mock.Mock()
        with mock.patch.object(dev_tools, "preset_menu_groups", return_value=[]), mock.patch.object(
            dev_tools, "_run_menu"
        ) as show:
            dev_tools.cmd_compilation_menu([])
            names = [entry.command for _, group in show.call_args.args[0]() for entry in group]
        choices = [str(names.index(name) + 1) for name in ("clean-compilation", "compilation-help")]
        with mock.patch.object(dev_tools, "preset_menu_groups", return_value=[]), mock.patch.object(
            dev_tools, "ask", side_effect=[*choices, "q"]
        ), mock.patch.dict(
            dev_tools.COMMANDS,
            {
                "clean-compilation": mock.Mock(side_effect=RuntimeError("broken tool")),
                "compilation-help": show_help,
            },
        ), mock.patch.object(common, "wait_for_enter") as failure_pause, mock.patch.object(
            dev_tools, "wait_for_enter"
        ) as success_pause, contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(
            io.StringIO()
        ) as errors:
            dev_tools.cmd_compilation_menu([])
            show_help.assert_called_once_with([])
        self.assertIn("RuntimeError: broken tool", errors.getvalue())
        failure_pause.assert_called_once()
        success_pause.assert_called_once()

    def test_failed_suite_returns_to_suite_picker(self):
        with mock.patch.object(app_tests, "ask", side_effect=["smoke", "q"]), mock.patch.object(
            app_tests, "_run_test_selection", side_effect=SetupError("Tests failed")
        ) as run, mock.patch.object(common, "wait_for_enter") as pause, contextlib.redirect_stdout(io.StringIO()):
            app_tests.cmd_run_tests(["--choose"])
        run.assert_called_once()
        self.assertEqual(run.call_args.args[1], "smoke")
        pause.assert_called_once()

    def test_settings_diff_uses_app_name_and_hides_sensitive_values(self):
        from pyapp.DONT_CHANGE.scripts.settings.config import fill_missing_settings, with_folder_name

        app = types.SimpleNamespace(
            program_name="Example", open_folder_path="photos", main_environment={"KEY": "secret"}
        )
        fill_missing_settings(app)
        app.open_folder_shortcut_name = with_folder_name(app.open_folder_shortcut_name, app.open_folder_path)
        output = io.StringIO()
        with mock.patch(
            "pyapp.DONT_CHANGE.scripts.dev_tools.housekeeping.settings", return_value=app
        ), contextlib.redirect_stdout(output):
            dev_tools.COMMANDS["settings-diff"]([])
        report = output.getvalue()
        for value in ("program_name", "PyApp-Template", "Example", "open_folder_path", "main_environment", "3 of"):
            self.assertIn(value, report)
        self.assertIn("Run Setup", report)
        self.assertIn("Next launch", report)
        for value in ("secret", "terminal_title", "open_folder_shortcut_name"):
            self.assertNotIn(value, report)

    def test_zero_opens_the_developer_settings_and_returns_to_the_menu(self):
        with mock.patch.object(dev_tools, "ask", side_effect=["0", ""]), mock.patch(
            "pyapp.DONT_CHANGE.scripts.console_tools.open_in_editor"
        ) as editor, mock.patch.object(dev_tools, "run_command") as run, mock.patch("builtins.print"):
            dev_tools.cmd_menu([])
        editor.assert_called_once()
        self.assertTrue(editor.call_args.args[0].endswith("developer_settings.py"))
        run.assert_not_called()

    def test_github_report_menu_entries_open_the_matching_app_forms(self):
        from pyapp.DONT_CHANGE.scripts.actions import report_issue

        for command, kind in (("report-problem", "bug"), ("request-feature", "feature")):
            url = f"https://github.com/owner/app/issues/new?template={kind}.yml"
            with self.subTest(command=command), mock.patch.object(
                dev_tools, "ask", side_effect=[command, ""]
            ), mock.patch.object(dev_tools, "wait_for_enter"), mock.patch("builtins.print"), mock.patch.object(
                report_issue, "report_url", return_value=url
            ) as resolve, mock.patch("os.startfile", create=True) as open_browser:
                dev_tools.cmd_menu([])
            resolve.assert_called_once_with("app", kind)
            open_browser.assert_called_once_with(url)

    def test_github_update_menu_entry_prints_the_app_release_result(self):
        from pyapp.DONT_CHANGE.scripts.actions import check_for_updates

        settings = types.SimpleNamespace(program_name="App")
        url = "https://github.com/owner/app/releases/tag/v2.0"
        with mock.patch.object(dev_tools, "ask", side_effect=["check-for-updates", ""]), mock.patch.object(
            dev_tools, "wait_for_enter"
        ), mock.patch("builtins.print"), mock.patch(
            "pyapp.DONT_CHANGE.scripts.settings.config.settings", return_value=settings
        ), mock.patch.object(
            check_for_updates, "update_message", return_value=("App 2.0 is available", "You have version 1.0.", url)
        ) as check, mock.patch.object(dev_tools, "print_info") as info:
            dev_tools.cmd_menu([])
        check.assert_called_once_with(settings)
        self.assertEqual(info.call_args_list, [mock.call("You have version 1.0."), mock.call(url)])

    def test_tool_batch_title_takes_precedence_for_test_and_menu_commands(self):
        with mock.patch.dict(os.environ, {"PYAPP_TERMINAL_TITLE": "run_browser.bat"}), mock.patch(
            "pyapp.DONT_CHANGE.scripts.console_tools.set_terminal_title"
        ) as title, mock.patch("pyapp.DONT_CHANGE.scripts.console_tools.set_terminal_icon"):
            dev_tools._set_window_title_and_icon("test")
            dev_tools._set_window_title_and_icon("menu")
        self.assertEqual(title.call_args_list, [mock.call("run_browser.bat")] * 2)

    def test_tool_progress_waits_for_input_and_restores_the_menu(self):
        def answer(_prompt):
            title.assert_called_with("INPUT REQUIRED - Change Python")
            self.assertTrue(output.getvalue().endswith("\033]9;4;4;100\a"))
            return "q"

        with mock.patch.object(console_tools, "_interactive_terminal", return_value=True), mock.patch.dict(
            os.environ, {"WT_SESSION": "test", "PYAPP_TERMINAL_TITLE": "Tools.cmd"}
        ), mock.patch.object(console_tools, "set_terminal_title") as title, mock.patch(
            "builtins.input", side_effect=answer
        ), contextlib.redirect_stdout(io.StringIO()) as output:
            with console_tools.tool_progress("Change Python"):
                self.assertEqual(console_tools.ask("Choose"), "q")
                title.assert_called_with("RUNNING - Change Python")
                console_tools.finish_tool("CANCELLED")
            title.assert_called_with("CANCELLED - Change Python")
            self.assertEqual(output.getvalue().count("\033]9;4;3;0\a"), 2)
            self.assertTrue(output.getvalue().endswith("\033]9;4;0;0\a"))
            self.assertNotIn("1;100", output.getvalue())
            console_tools.clear_tool_result()
            title.assert_called_with("Tools.cmd")

    def test_steps_show_on_the_taskbar_and_the_last_line_names_result_time_and_place(self):
        with mock.patch.object(console_tools, "_interactive_terminal", return_value=True), mock.patch.dict(
            os.environ, {"WT_SESSION": "test"}
        ), mock.patch.object(console_tools, "set_terminal_title") as title, mock.patch.object(
            console_tools, "_notify_in_background"
        ) as notify, contextlib.redirect_stdout(io.StringIO()) as output:
            console_tools.tool_step(1, 4)  # no tool runs: nothing to show
            self.assertEqual(output.getvalue(), "")
            with console_tools.tool_progress("Windows build"):
                console_tools.tool_step(1, 4)
                title.assert_called_with("RUNNING 1/4 - Windows build")
                self.assertTrue(output.getvalue().endswith("\033]9;4;1;25\a"))
                console_tools.finish_tool("DONE", folder=Path("app.exe"))
            notify.assert_called_once_with("Windows build", "DONE")
            self.assertIn("Windows build · 0 s · app.exe", output.getvalue())
            console_tools.clear_tool_result()

    def test_only_long_operations_behind_another_window_notify(self):
        from pyapp.DONT_CHANGE.scripts.desktop import win_notifications

        for seconds, behind, outcome, shown in (
            (40, True, "DONE", True),
            (40, True, "FAILED", True),
            (40, True, "CANCELLED", False),
            (40, False, "DONE", False),
            (10, True, "DONE", False),
        ):
            with self.subTest(seconds=seconds, behind=behind, outcome=outcome), mock.patch.object(
                console_tools, "_busy_since", 100
            ), mock.patch.object(console_tools.time, "monotonic", return_value=100 + seconds), mock.patch.object(
                console_tools, "_terminal_in_background", return_value=behind
            ), mock.patch.object(win_notifications, "show") as show:
                console_tools._notify_in_background("App tests", outcome)
                self.assertEqual(show.called, shown)

    def test_a_test_run_reports_its_progress(self):
        for framework in ("unittest", "pytest"):
            if framework == "pytest" and importlib.util.find_spec("pytest") is None:
                continue
            with self.subTest(framework=framework), tempfile.TemporaryDirectory() as folder:
                tests, target = Path(folder), Path(folder) / "progress"
                (tests / "test_two.py").write_text(
                    "import os, unittest\nclass T(unittest.TestCase):\n"
                    "    def test_a(self): self.assertNotIn('PYAPP_TEST_PROGRESS', os.environ)\n"
                    "    def test_b(self): pass\n",
                    encoding="utf-8",
                )
                script = str(Path(app_tests.__file__).with_name("suite_runner.py"))
                # --rootdir: pytest would also look at the temporary folder's other content, which other tests delete.
                pytest_options = ["-p", "no:cacheprovider", f"--rootdir={folder}", folder]
                extra = ["discover", "-s", folder] if framework == "unittest" else pytest_options
                result = subprocess.run(  # noqa: S603
                    [sys.executable, "-B", script, "all", framework, *extra],
                    env={**os.environ, "PYAPP_TEST_PROGRESS": str(target)},
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(target.read_text(encoding="utf-8"), "1 2")  # the next one is too soon to write

    def test_long_commands_report_real_outcome_and_quick_queries_stay_quiet(self):
        with mock.patch.object(console_tools, "_interactive_terminal", return_value=True), mock.patch.object(
            console_tools, "_display_tool"
        ) as display, mock.patch.dict(
            dev_tools.COMMANDS,
            {"sync": mock.Mock(), "status": mock.Mock(), "upgrade": mock.Mock(side_effect=SetupError("failed"))},
        ), mock.patch.object(dev_tools, "print_heading"):
            dev_tools.run_command("status", [])
            display.assert_not_called()
            dev_tools.run_command("sync", [])
            with self.assertRaises(SetupError):
                dev_tools.run_command("upgrade", [])
            self.assertEqual(
                display.call_args_list,
                [
                    mock.call("Sync packages", "RUNNING"),
                    mock.call("Sync packages", "DONE"),
                    mock.call("Upgrade packages", "RUNNING"),
                    mock.call("Upgrade packages", "FAILED"),
                ],
            )
            console_tools.clear_tool_result()

    def test_setup_marks_errors_and_declined_self_contained_setup_never_shows_success(self):
        from pyapp.DONT_CHANGE.scripts.actions import setup
        from pyapp.DONT_CHANGE.scripts.dev_tools import self_contained

        with mock.patch.object(console_tools, "_interactive_terminal", return_value=True), mock.patch.object(
            console_tools, "_display_tool"
        ) as display, mock.patch.object(setup, "_setup", side_effect=SetupError("stopped")), mock.patch.object(
            self_contained, "settings", return_value=mock.Mock()
        ), mock.patch.object(self_contained, "confirm", return_value=False), mock.patch("builtins.print"):
            with self.assertRaises(SetupError):
                setup.main()
            display.assert_called_with("Setup", "FAILED")
            dev_tools.run_command("make-self-contained", [])
            display.assert_called_with("Make self-contained", "CANCELLED")
            console_tools.clear_tool_result()

    def test_terminal_result_is_visible_until_the_menu_returns(self):
        with mock.patch.dict(
            os.environ, {"WT_SESSION": "test", "PYAPP_TERMINAL_TITLE": "Tools.cmd"}
        ), mock.patch.object(console_tools, "set_terminal_title") as title, mock.patch.object(
            console_tools, "_interactive_terminal", return_value=True
        ), contextlib.redirect_stdout(io.StringIO()) as output:
            common.show_tool_result("App tests", "PASSED")
            self.assertIn("\033]9;4;1;100\a", output.getvalue())
            self.assertIn("PASSED", title.call_args.args[0])
            common.clear_tool_result()
            title.assert_called_with("Tools.cmd")
            self.assertTrue(output.getvalue().endswith("\033]9;4;0;0\a"))

    def test_double_clicked_tests_signal_terminal_without_wt_session(self):
        from pyapp.DONT_CHANGE.scripts.desktop import taskbar_status

        env = {"PYAPP_TERMINAL_TITLE": "run_all_tests.cmd", "PYAPP_ENTRYPOINT_NO_PAUSE": "1"}
        with mock.patch.dict(os.environ, env), mock.patch.object(
            taskbar_status, "terminal_window", return_value=0
        ), mock.patch.object(console_tools, "set_terminal_title"), mock.patch.object(
            os, "name", "nt"
        ), contextlib.redirect_stdout(io.StringIO()) as output, mock.patch.object(output, "isatty", return_value=True):
            os.environ.pop("WT_SESSION", None)
            os.environ.pop("CI", None)
            common.show_tool_result("App tests", "PASSED")
            common.clear_tool_result()
        self.assertEqual(output.getvalue(), "\033]9;4;1;100\a\033]9;4;0;0\a")

    def test_interactive_menu_can_signal_done_with_the_batch_pause_disabled(self):
        env = {"WT_SESSION": "test", "PYAPP_ENTRYPOINT_NO_PAUSE": "1"}
        with mock.patch.dict(os.environ, env), mock.patch.object(os, "name", "nt"), mock.patch.object(
            sys.stdin, "isatty", return_value=True
        ), mock.patch.object(console_tools, "set_terminal_title") as title, contextlib.redirect_stdout(
            io.StringIO()
        ) as output, mock.patch.object(output, "isatty", return_value=True):
            os.environ.pop("CI", None)
            with console_tools.menu_operation(), console_tools.tool_progress("Windows build"):
                console_tools.finish_tool("DONE")
            title.assert_called_with("DONE - Windows build")
            self.assertIn("\033]9;4;1;100\a", output.getvalue())
            console_tools.clear_tool_result()

    def test_failed_menu_command_marks_failure_during_acknowledgement(self):
        with mock.patch.object(console_tools, "_interactive_terminal", return_value=True), mock.patch.dict(
            os.environ, {"WT_SESSION": "test"}
        ), mock.patch.object(console_tools, "set_terminal_title") as title, contextlib.redirect_stdout(
            io.StringIO()
        ) as output:

            def check_pause(_prompt):
                self.assertIn("FAILED", title.call_args.args[0])
                self.assertIn("\033]9;4;2;100\a", output.getvalue())

            with mock.patch.object(common, "wait_for_enter", side_effect=check_pause) as pause:
                self.assertFalse(common.run_menu_action(mock.Mock(side_effect=SetupError("check failed"))))
            pause.assert_called_once()
            self.assertTrue(output.getvalue().endswith("\033]9;4;0;0\a"))

    def test_no_terminal_results_in_captured_output(self):
        with contextlib.redirect_stdout(io.StringIO()) as output, mock.patch.object(
            console_tools, "set_terminal_title"
        ) as title:
            common.show_tool_result("App tests", "PASSED")
        title.assert_not_called()
        self.assertEqual(output.getvalue(), "")

    def test_classic_console_uses_the_current_window_and_clears_its_progress(self):
        from pyapp.DONT_CHANGE.scripts.desktop import taskbar_status
        from pyapp.DONT_CHANGE.scripts.standalone import taskbar

        with mock.patch.dict(os.environ, {"WT_SESSION": ""}), mock.patch.object(
            taskbar_status, "terminal_window", return_value=42
        ), mock.patch.object(taskbar, "set_progress") as progress, mock.patch.object(taskbar, "flash") as flash:
            for state in ("RUNNING", "INPUT REQUIRED", "CHECK OUTPUT", "PASSED", "DONE", "FAILED", "CANCELLED", ""):
                console_tools._highlight(state)
        self.assertEqual(flash.call_args_list, [mock.call(42), mock.call(42)])
        self.assertEqual(
            progress.call_args_list,
            [
                mock.call(42, state)
                for state in (
                    taskbar.TBPF_INDETERMINATE,
                    taskbar.TBPF_PAUSED,
                    taskbar.TBPF_PAUSED,
                    taskbar.TBPF_NORMAL,
                    taskbar.TBPF_NORMAL,
                    taskbar.TBPF_ERROR,
                    taskbar.TBPF_NOPROGRESS,
                    taskbar.TBPF_NOPROGRESS,
                )
            ],
        )

    def test_successful_app_tests_mark_the_window_and_empty_runs_do_not_claim_success(self):
        with mock.patch.object(app_tests, "show_tool_result") as result, mock.patch.object(
            app_tests, "settings", return_value=types.SimpleNamespace(test_runs={})
        ), mock.patch.object(app_tests, "pytest_config", return_value=None), mock.patch.object(
            app_tests, "test_folders", return_value=[Path("tests")]
        ), mock.patch.object(
            app_tests, "prepare", return_value=types.SimpleNamespace(exe="python", flags=[])
        ), mock.patch.object(app_tests, "has_pytest", return_value=False), mock.patch.object(
            app_tests.subprocess, "run"
        ) as run, contextlib.redirect_stdout(io.StringIO()):
            run.return_value.returncode = 0
            app_tests.cmd_run_tests([])
            result.assert_called_once_with("App tests", "PASSED")
            run.return_value.returncode = 5
            app_tests.cmd_run_tests([])
            result.assert_called_with("App tests", "NO TESTS")

    def test_headings_belong_to_commands(self):
        self.assertLessEqual(set(dev_tools.HEADINGS), set(dev_tools.COMMANDS))


class AppCheckMenuTests(unittest.TestCase):
    def test_combined_menu_choice_passes_both_levels_to_the_checker(self):
        with mock.patch.object(dev_tools, "ask", side_effect=["check-ruff-pyrefly", ""]), mock.patch.object(
            app_checks, "ask", side_effect=["3", "4"]
        ), mock.patch.object(
            app_checks, "prepare", return_value=types.SimpleNamespace(exe="app-python")
        ), mock.patch.object(
            app_checks.subprocess, "run", return_value=types.SimpleNamespace(returncode=0)
        ) as run, mock.patch.object(dev_tools, "wait_for_enter"), mock.patch("builtins.print"):
            dev_tools.cmd_menu([])
        self.assertEqual(
            run.call_args.args[0][3:],
            ["app-python", "True", "strict", "--working", "--ruff-select", "E,F,I,B,UP"],
        )

    def test_failed_combined_check_returns_to_pyrefly_and_keeps_ruff_choice(self):
        with mock.patch.object(app_checks, "ask", side_effect=["strict", "all", "basic"]), mock.patch.object(
            app_checks, "prepare", return_value=types.SimpleNamespace(exe="app-python")
        ), mock.patch.object(
            app_checks.subprocess,
            "run",
            side_effect=[types.SimpleNamespace(returncode=1), types.SimpleNamespace(returncode=0)],
        ) as run, mock.patch.object(common, "wait_for_enter") as pause, contextlib.redirect_stdout(io.StringIO()):
            app_checks.cmd_check_ruff_pyrefly(["--choose"])
        self.assertEqual([call.args[0][5] for call in run.call_args_list], ["all", "basic"])
        self.assertEqual([call.args[0][-2:] for call in run.call_args_list], [["--ruff-select", "E,F,I,B,UP"]] * 2)
        pause.assert_called_once()

    def test_manual_pyrefly_blocks_warnings_only_when_requested(self):
        with mock.patch.object(
            app_checks, "prepare", return_value=types.SimpleNamespace(exe="app-python")
        ), mock.patch.object(
            app_checks.subprocess, "run", return_value=types.SimpleNamespace(returncode=0)
        ) as run, mock.patch("builtins.print"):
            for name in ("check-pyrefly", "check-ruff-pyrefly"):
                for option in ("", "--allow-warnings", "--fail-on-warnings"):
                    options = [option] if option else []
                    with self.subTest(name=name, options=options):
                        dev_tools.run_command(name, options)
                        self.assertEqual("--fail-on-warnings" in run.call_args.args[0], "--fail-on-warnings" in options)

    def test_ruff_cli_uses_project_rules_and_needs_no_app_environment(self):
        with mock.patch.object(app_checks, "prepare") as prepare, mock.patch.object(
            app_checks.subprocess, "run", return_value=types.SimpleNamespace(returncode=0)
        ) as run, mock.patch("builtins.print"):
            dev_tools.run_command("check-ruff", [])
        prepare.assert_not_called()
        self.assertEqual(run.call_args.args[0][3:], [sys.executable, "True", "off", "--working"])

    def test_cancelled_preset_does_not_prepare_or_check_the_app(self):
        with mock.patch.object(app_checks, "ask", return_value="q"), mock.patch.object(
            app_checks, "prepare"
        ) as prepare, mock.patch.object(app_checks.subprocess, "run") as run, mock.patch("builtins.print"):
            dev_tools.run_command("check-pyrefly", ["--choose"])
        prepare.assert_not_called()
        run.assert_not_called()


class CancelTests(unittest.TestCase):
    """Every prompt has a way out that changes nothing."""

    def test_change_python_can_be_cancelled(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import python_versions

        s = types.SimpleNamespace(python_version="3.14")
        for answer in ("q", "Cancel", " n "):
            with mock.patch.multiple(
                python_versions,
                settings=mock.Mock(return_value=s),
                read_python_version_file=mock.Mock(return_value="3.14"),
                available_summary=mock.Mock(return_value=""),
                ask=mock.Mock(return_value=answer),
                edit_settings=mock.DEFAULT,
                prepare=mock.DEFAULT,
            ) as mocks, mock.patch("builtins.print"):
                python_versions.cmd_change_python([])
            mocks["edit_settings"].assert_not_called()
            mocks["prepare"].assert_not_called()

    def test_enter_cancels_a_launch_after_a_python_version_change(self):
        from pyapp.DONT_CHANGE.scripts.env import venv
        from pyapp.DONT_CHANGE.scripts.errors import LaunchCancelled

        s = types.SimpleNamespace(python_version="3.13")
        with mock.patch.multiple(
            venv,
            show_setup_window=mock.DEFAULT,
            ask=mock.Mock(return_value=""),
            switch_python=mock.DEFAULT,
            edit_settings=mock.DEFAULT,
        ) as mocks, mock.patch.object(venv.sys, "stdin", object()), mock.patch("builtins.print"), self.assertRaises(
            LaunchCancelled
        ):
            venv.handle_version_change("3.14", s, interactive=True)
        mocks["switch_python"].assert_not_called()
        mocks["edit_settings"].assert_not_called()

    def test_enter_quits_the_missing_package_menu(self):
        from pyapp.DONT_CHANGE.scripts.env import venv
        from pyapp.DONT_CHANGE.scripts.runtime import process_exit

        with mock.patch.multiple(
            process_exit,
            local_module_exists=mock.Mock(return_value=False),
            ask=mock.Mock(return_value=""),
        ), mock.patch(
            "pyapp.DONT_CHANGE.scripts.import_finder.distribution_for_import", return_value="requests"
        ), mock.patch.object(venv, "add_packages") as add, mock.patch.object(
            venv, "install_problem", return_value=None
        ), mock.patch("builtins.print"):
            process_exit.handle_missing_module("requests", "", False)
        add.assert_not_called()

    def test_digits_int_cannot_read_are_asked_again(self):
        """ "²".isdigit() is True, but int("²") fails: the menu must ask again, not crash."""
        from pyapp.DONT_CHANGE.scripts.env import venv
        from pyapp.DONT_CHANGE.scripts.runtime import process_exit

        with mock.patch.multiple(
            process_exit,
            local_module_exists=mock.Mock(return_value=False),
            ask=mock.Mock(side_effect=["\u00b2", ""]),
        ), mock.patch(
            "pyapp.DONT_CHANGE.scripts.import_finder.distribution_for_import", return_value="requests"
        ), mock.patch.object(venv, "install_problem", return_value=None), mock.patch("builtins.print"):
            process_exit.handle_missing_module("requests", "", False)

    def menu(self, problem: Optional[str], answers: List[str], add_error: Optional[Exception] = None) -> Dict[str, Any]:
        """Run the missing-package menu for PySide2; returns the mocks of what it printed and did."""
        from pyapp.DONT_CHANGE.scripts.env import venv
        from pyapp.DONT_CHANGE.scripts.runtime import process_exit

        with mock.patch.multiple(
            process_exit,
            local_module_exists=mock.Mock(return_value=False),
            ask=mock.Mock(side_effect=answers),
            print_traceback=mock.DEFAULT,
            print_error=mock.DEFAULT,
            print_warn=mock.DEFAULT,
            print_choices=mock.DEFAULT,
            restart_program=mock.DEFAULT,
        ) as mocks, mock.patch(
            "pyapp.DONT_CHANGE.scripts.import_finder.distribution_for_import", return_value="PySide2"
        ), mock.patch.object(venv, "add_packages", side_effect=add_error) as add, mock.patch.object(
            venv, "install_problem", return_value=problem
        ), mock.patch("builtins.print"):
            process_exit.handle_missing_module("PySide2", "", False)
        mocks["add"] = add
        return mocks

    def test_a_package_that_cannot_exist_here_is_said_once_without_add_choices(self):
        mocks = self.menu("it does not exist for Python 3.14 on Windows (64-bit).", [""])
        headline = mocks["print_warn"].call_args[0][0]
        self.assertIn("cannot be: it does not exist for Python 3.14", headline)
        self.assertIn("older python_version", headline)
        choices = list(mocks["print_choices"].call_args[0][0])
        self.assertFalse([choice for choice in choices if choice.startswith(("Add", "Install"))])
        mocks["add"].assert_not_called()

    def test_a_failed_add_gives_a_message_not_a_traceback(self):
        from pyapp.DONT_CHANGE.scripts.errors import SetupError

        mocks = self.menu(None, ["1", ""], add_error=SetupError("uv add PySide2 failed (exit code 1)."))
        mocks["print_traceback"].assert_not_called()
        mocks["restart_program"].assert_not_called()
        self.assertIn("uv's message above says why", mocks["print_error"].call_args[0][0])

    def test_uv_answers_become_plain_reasons(self):
        from pyapp.DONT_CHANGE.scripts.env import venv

        for err, expected in (
            (
                "cause: Because all versions of pyside2 have no wheels with a matching platform tag",
                "does not exist for",
            ),
            ("cause: ... have no wheels with a matching Python ABI tag (e.g., `cp314`)", "does not exist for"),
            ("the requested Python version (>=3.14) does not satisfy Python>=3.6,<3.11", "does not exist for"),
            ("cause: Because nope was not found in the package registry", "there is no package"),
            ("cause: Because a==1 depends on b<2 and c depends on b>=2", None),
        ):
            with self.subTest(err=err), mock.patch.object(venv, "run_uv_captured", return_value=(1, "", err)):
                problem = venv.install_problem("x")
                if expected is None:
                    self.assertIsNone(problem)
                else:
                    self.assertIn(expected, problem or "")


class ExportTests(unittest.TestCase):
    def test_the_export_never_overwrites_the_requirements_path_file(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import packages
        from pyapp.DONT_CHANGE.scripts.errors import SetupError

        exported = packages.paths.EXPORTED_REQUIREMENTS_PATH
        with mock.patch.object(packages, "requirements_file_path", return_value=exported.upper()), mock.patch.object(
            packages, "settings"
        ), mock.patch.object(packages, "prepare") as prepare, mock.patch.object(
            packages, "run_uv"
        ) as run_uv, self.assertRaises(SetupError):
            packages.cmd_export([])
        prepare.assert_not_called()
        run_uv.assert_not_called()


class PackageImportTests(unittest.TestCase):
    def test_requirements_path_with_spaces_is_one_uv_argument(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import packages

        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder, "my requirements.txt")
            source.write_text("requests>=2\n", encoding="utf-8")
            with mock.patch.multiple(
                packages, prepare=mock.DEFAULT, refuse_mutation_while_running=mock.DEFAULT, add_packages=mock.DEFAULT
            ) as mocks, mock.patch("builtins.print"):
                packages.cmd_install_requirements([str(source)])
            mocks["add_packages"].assert_called_once_with(["-r", str(source.resolve())])
            self.assertEqual(source.read_text(encoding="utf-8"), "requests>=2\n")

    def test_cancel_or_missing_requirements_file_does_not_prepare(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import packages
        from pyapp.DONT_CHANGE.scripts.errors import SetupError

        with mock.patch.object(packages, "ask", return_value=""), mock.patch.object(
            packages, "prepare"
        ) as prepare, mock.patch("builtins.print"):
            packages.cmd_install_requirements([])
            with tempfile.TemporaryDirectory() as folder, self.assertRaises(SetupError):
                packages.cmd_install_requirements([str(Path(folder, "missing.txt"))])
            prepare.assert_not_called()

    def test_reset_keeps_constraints_and_removes_unused_declarations(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import packages

        with mock.patch.multiple(
            packages,
            settings=mock.DEFAULT,
            package_entries=mock.Mock(return_value=['requests[socks]>=2; python_version >= "3.8"', "unused==1"]),
            confirm=mock.Mock(return_value=True),
            refuse_mutation_while_running=mock.DEFAULT,
            set_list_setting=mock.DEFAULT,
            prepare=mock.DEFAULT,
            sync=mock.DEFAULT,
        ) as mocks, mock.patch("builtins.print"):
            packages.reset_packages_to_imports(["requests", "numpy"])
        mocks["set_list_setting"].assert_called_once_with(
            "packages", ['requests[socks]>=2; python_version >= "3.8"', "numpy"]
        )
        mocks["sync"].assert_called_once_with(packages.paths.VENV_PYTHON_EXE, exact=True)

    def test_clear_packages_empties_the_list_only_after_confirmation(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import packages

        for answer in (True, False):
            with self.subTest(confirmed=answer), mock.patch.multiple(
                packages,
                settings=mock.DEFAULT,
                validate=mock.DEFAULT,
                package_entries=mock.Mock(return_value=["requests", "numpy>=2"]),
                requirements_file_entries=mock.Mock(return_value=[]),
                confirm=mock.Mock(return_value=answer),
                refuse_mutation_while_running=mock.DEFAULT,
                set_list_setting=mock.DEFAULT,
                prepare=mock.DEFAULT,
                sync=mock.DEFAULT,
            ) as mocks, mock.patch("builtins.print"):
                packages.cmd_clear_packages([])
            if answer:
                mocks["set_list_setting"].assert_called_once_with("packages", [])
                mocks["sync"].assert_called_once_with(packages.paths.VENV_PYTHON_EXE, exact=True)
            else:
                for name in ("set_list_setting", "prepare", "sync"):
                    mocks[name].assert_not_called()

    def test_clear_packages_with_nothing_declared_does_not_ask(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import packages

        with mock.patch.multiple(
            packages,
            settings=mock.DEFAULT,
            validate=mock.DEFAULT,
            package_entries=mock.Mock(return_value=[]),
            confirm=mock.DEFAULT,
            prepare=mock.DEFAULT,
        ) as mocks, mock.patch("builtins.print"):
            packages.cmd_clear_packages([])
        mocks["confirm"].assert_not_called()
        mocks["prepare"].assert_not_called()

    def test_declining_reset_changes_nothing(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import packages

        with mock.patch.multiple(
            packages,
            settings=mock.DEFAULT,
            package_entries=mock.Mock(return_value=["unused"]),
            confirm=mock.Mock(return_value=False),
            set_list_setting=mock.DEFAULT,
            prepare=mock.DEFAULT,
            sync=mock.DEFAULT,
        ) as mocks, mock.patch("builtins.print"):
            packages.reset_packages_to_imports([])
        for name in ("set_list_setting", "prepare", "sync"):
            mocks[name].assert_not_called()

    def test_reset_never_removes_after_a_parse_error(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import packages
        from pyapp.DONT_CHANGE.scripts.errors import SetupError

        with mock.patch.object(packages, "settings"), mock.patch.object(packages, "validate"), mock.patch(
            "pyapp.DONT_CHANGE.scripts.import_finder.find_requirements", return_value=([], ["broken.py"])
        ), mock.patch.object(packages, "set_list_setting") as write, mock.patch("builtins.print"), self.assertRaises(
            SetupError
        ):
            packages.cmd_reset_imports([])
        write.assert_not_called()

    def test_requirements_path_packages_are_excluded_from_replacement_list(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import packages
        from pyapp.DONT_CHANGE.scripts.import_finder import Requirement

        found = [Requirement("requests", ["requests"], "installed", ["main.py"], False)]
        with mock.patch.multiple(
            packages,
            settings=mock.DEFAULT,
            all_packages=mock.Mock(return_value=["requests>=2", "unused"]),
            requirements_file_entries=mock.Mock(return_value=["requests>=2"]),
            reset_packages_to_imports=mock.DEFAULT,
            validate=mock.DEFAULT,
        ) as mocks, mock.patch(
            "pyapp.DONT_CHANGE.scripts.import_finder.find_requirements", return_value=(found, [])
        ), mock.patch("builtins.print"):
            packages.cmd_reset_imports([])
        mocks["reset_packages_to_imports"].assert_called_once_with([])

    def test_running_app_blocks_reset_before_writing(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import packages
        from pyapp.DONT_CHANGE.scripts.errors import SetupError

        with mock.patch.multiple(
            packages,
            settings=mock.DEFAULT,
            package_entries=mock.Mock(return_value=["unused"]),
            confirm=mock.Mock(return_value=True),
            refuse_mutation_while_running=mock.Mock(side_effect=SetupError("app running")),
            set_list_setting=mock.DEFAULT,
            prepare=mock.DEFAULT,
        ) as mocks, mock.patch("builtins.print"), self.assertRaises(SetupError):
            packages.reset_packages_to_imports([])
        mocks["set_list_setting"].assert_not_called()
        mocks["prepare"].assert_not_called()


class SelfContainedTests(unittest.TestCase):
    def test_status_tells_whether_everything_is_inside_the_folder(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import self_contained

        local = types.SimpleNamespace(**self_contained.SELF_CONTAINED_SETTINGS)
        shared = types.SimpleNamespace(**{**self_contained.SELF_CONTAINED_SETTINGS, "python_source": "uv_user"})
        with tempfile.TemporaryDirectory() as folder:
            uv = Path(folder) / "uv" / "uv.exe"
            pythons = Path(folder) / "pythons"
            uv.parent.mkdir()
            uv.touch()
            config = {"home": str(pythons / "cpython-3.14" / "")}
            with mock.patch.multiple(
                self_contained.paths, LOCAL_UV_EXE=str(uv), LOCAL_PYTHONS_DIR=str(pythons)
            ), mock.patch.object(self_contained, "read_venv_config", return_value=config):
                self.assertTrue(self_contained.is_self_contained(local))
                self.assertFalse(self_contained.is_self_contained(shared))
                config["home"] = "D:/shared/uv/python/cpython-3.14"  # a shared Python outside the folder
                self.assertFalse(self_contained.is_self_contained(local))

    def make(
        self, *, confirmed: bool = True, venv_is_local: bool = False, python_inside: bool = True
    ) -> Dict[str, Any]:
        """Run cmd_make_self_contained in a temporary folder with uv, Python and the environment mocked."""
        import io
        import os

        from pyapp.DONT_CHANGE.scripts.dev_tools import self_contained
        from pyapp.DONT_CHANGE.scripts.errors import SetupError

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        shared_uv = root / "shared" / "uv.exe"
        shared_uv.parent.mkdir()
        for name in ("uv.exe", "uvx.exe"):  # uvw.exe is missing, as in some uv installs
            (shared_uv.parent / name).write_bytes(b"exe " + name.encode())
        local_uv_dir = root / "generated" / "uv"
        (local_uv_dir / "old.exe").parent.mkdir(parents=True)
        (local_uv_dir / "old.exe").touch()  # an older copy is replaced
        pythons = root / "generated" / "pythons"
        python = (pythons if python_inside else root / "shared") / "cpython-3.14" / "python.exe"
        venv_home = str(pythons / "cpython-3.14") if venv_is_local else "D:/shared/uv/python/cpython-3.14"
        s = types.SimpleNamespace(python_version="3.14", uv_prefer="global", uv_install_if_missing="local")
        s.python_source = "uv_user"
        mocks: Dict[str, Any] = {}
        patches = {
            "settings": mock.Mock(return_value=s),
            "confirm": mock.Mock(return_value=confirmed),
            "refuse_mutation_while_running": mock.Mock(),
            "prepare": mock.Mock(),
            "uv_exe": mock.Mock(return_value=str(shared_uv)),
            "uv_version": mock.Mock(return_value="0.11.0"),
            "read_python_version_file": mock.Mock(return_value="3.14"),
            "find_python": mock.Mock(return_value=str(python)),
            "install_python": mock.Mock(),
            "interpreter_version": mock.Mock(return_value="3.14.6"),
            "write_python_version_file": mock.Mock(),
            "set_requires_python": mock.Mock(),
            "ensure_lock": mock.Mock(),
            "read_venv_config": mock.Mock(return_value={"home": venv_home}),
            "build_venv": mock.Mock(),
            "sync": mock.Mock(),
            "invalidate_runtime_cache": mock.Mock(),
            "edit_settings": mock.Mock(return_value=[]),
            "print_settings_diff": mock.Mock(),
        }
        with mock.patch.multiple(self_contained, **patches), mock.patch.multiple(
            self_contained.paths,
            LOCAL_UV_DIR=str(local_uv_dir),
            LOCAL_UV_EXE=str(local_uv_dir / "uv.exe"),
            LOCAL_PYTHONS_DIR=str(pythons),
            SELF_CONTAINED_UNDO_PATH=str(root / "undo.json"),
        ), mock.patch.dict(os.environ), mock.patch("sys.stdout", io.StringIO()):
            mocks.update(patches)
            try:
                self_contained.cmd_make_self_contained([])
            except SetupError as error:
                mocks["error"] = error
            mocks["PYAPP_UV"] = os.environ.get("PYAPP_UV")
        mocks["local_uv_dir"] = local_uv_dir
        mocks["undo_file"] = root / "undo.json"
        return mocks

    def test_declining_changes_nothing(self):
        mocks = self.make(confirmed=False)
        mocks["prepare"].assert_not_called()
        mocks["build_venv"].assert_not_called()
        mocks["edit_settings"].assert_not_called()
        self.assertTrue((mocks["local_uv_dir"] / "old.exe").is_file())

    def test_copies_uv_rebuilds_on_the_local_python_and_changes_only_differing_settings(self):
        mocks = self.make()
        local_uv_dir = mocks["local_uv_dir"]
        self.assertEqual(sorted(path.name for path in local_uv_dir.iterdir()), ["uv.exe", "uvx.exe"])
        self.assertFalse(local_uv_dir.with_name("uv.staging").exists())
        self.assertEqual(mocks["PYAPP_UV"], str(local_uv_dir / "uv.exe"))
        mocks["build_venv"].assert_called_once()
        self.assertIs(mocks["build_venv"].call_args.kwargs["locked"], True)
        self.assertEqual(mocks["build_venv"].call_args.kwargs["s"].python_source, "local")
        mocks["sync"].assert_not_called()
        # uv_install_if_missing is already "local": only the two others change.
        mocks["edit_settings"].assert_called_once_with({"uv_prefer": "local", "python_source": "local"})
        saved = json.loads(mocks["undo_file"].read_text(encoding="utf-8"))
        self.assertEqual(saved, {"uv_prefer": "global", "python_source": "uv_user"})

    def undo(self, saved: Optional[str], *, confirmed: bool = True, **current: str) -> Dict[str, Any]:
        """Run cmd_undo_self_contained with this undo file content; return its mocks."""
        from pyapp.DONT_CHANGE.scripts.dev_tools import self_contained

        patches: Dict[str, Any] = {
            "settings": mock.Mock(
                return_value=types.SimpleNamespace(**{**self_contained.SELF_CONTAINED_SETTINGS, **current})
            ),
            "confirm": mock.Mock(return_value=confirmed),
            "refuse_mutation_while_running": mock.Mock(),
            "invalidate_runtime_cache": mock.Mock(),
            "edit_settings": mock.Mock(return_value=[]),
            "print_settings_diff": mock.Mock(),
        }
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder, "undo.json")
            if saved is not None:
                file.write_text(saved, encoding="utf-8")
            with mock.patch.multiple(self_contained, **patches), mock.patch.object(
                self_contained.paths, "SELF_CONTAINED_UNDO_PATH", str(file)
            ), mock.patch("builtins.print"):
                self_contained.cmd_undo_self_contained([])
            patches["file_left"] = file.is_file()
        return patches

    def test_undo_restores_the_saved_settings(self):
        mocks = self.undo('{"python_source": "system", "uv_prefer": "global"}')
        mocks["edit_settings"].assert_called_once_with({"uv_prefer": "global", "python_source": "system"})
        mocks["invalidate_runtime_cache"].assert_called_once()
        self.assertFalse(mocks["file_left"])

    def test_undo_without_usable_saved_settings_takes_the_defaults(self):
        for saved in (None, "broken", "[]", '{"python_source": "nonsense"}'):
            with self.subTest(saved=saved):
                self.undo(saved)["edit_settings"].assert_called_once_with(
                    {"uv_prefer": "global", "uv_install_if_missing": "global", "python_source": "uv_user"}
                )

    def test_undo_changes_nothing_when_declined_or_not_self_contained(self):
        declined = self.undo('{"python_source": "system"}', confirmed=False)
        declined["edit_settings"].assert_not_called()
        self.assertTrue(declined["file_left"])
        shared = self.undo(None, uv_prefer="global", uv_install_if_missing="global", python_source="uv_user")
        shared["edit_settings"].assert_not_called()
        shared["confirm"].assert_not_called()

    def test_an_environment_already_on_the_local_python_is_only_synced(self):
        mocks = self.make(venv_is_local=True)
        mocks["build_venv"].assert_not_called()
        mocks["sync"].assert_called_once()
        self.assertIs(mocks["sync"].call_args.kwargs["exact"], True)

    def test_a_python_outside_the_folder_stops_before_the_settings_change(self):
        mocks = self.make(python_inside=False)
        self.assertIn("did not install Python", str(mocks.get("error")))
        mocks["build_venv"].assert_not_called()
        mocks["edit_settings"].assert_not_called()


class AppTestsTests(unittest.TestCase):
    """dev tool run-tests: the app's tests folders and how they are run."""

    def test_only_tests_folders_with_python_files_count(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import app_tests

        with tempfile.TemporaryDirectory() as folder:
            code_tests, pyapp_tests, empty = (Path(folder, name) for name in ("tests", "pyapp_tests", "empty"))
            (code_tests / "unit").mkdir(parents=True)
            (code_tests / "unit" / "test_a.py").write_text("", encoding="utf-8")
            pyapp_tests.mkdir()
            (pyapp_tests / "notes.txt").write_text("", encoding="utf-8")
            empty.mkdir()
            found = app_tests.test_folders([code_tests, pyapp_tests, empty, Path(folder, "missing")])
        self.assertEqual(found, [code_tests])

    def test_pytest_gets_every_folder_and_unittest_one_run_each(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import app_tests

        folders = [Path("C:/code/tests"), Path("C:/code/pyapp/tests")]
        self.assertEqual(
            app_tests.test_commands(["py.exe"], ["-E"], folders, True, ["-k", "x"]),
            [["py.exe", "-E", "-m", "pytest", "-rfEs", str(folders[0]), str(folders[1]), "-k", "x"]],
        )
        commands = app_tests.test_commands(["py.exe"], [], folders, False, [])
        self.assertEqual(len(commands), 2)
        self.assertEqual(commands[1][-4:], ["-s", str(folders[1]), "-t", str(folders[1])])

    def test_the_projects_pytest_configuration_is_found_like_pytest_finds_it(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import app_tests

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "pyproject.toml").write_text('[project]\nname = "app"\n', encoding="utf-8")
            (root / "pyproject.toml").write_text("[tool.pytest_something]\n", encoding="utf-8")
            self.assertIsNone(app_tests.pytest_config(root))
            (root / "setup.cfg").write_text("[metadata]\n", encoding="utf-8")
            self.assertIsNone(app_tests.pytest_config(root), "files without a pytest section do not count")
            (root / "setup.cfg").write_text("[tool:pytest]\ntestpaths = src\n", encoding="utf-8")
            self.assertEqual(app_tests.pytest_config(root), root / "setup.cfg")
            (root / "pyproject.toml").write_text('[tool.pytest.ini_options]\ntestpaths = ["t"]\n', encoding="utf-8")
            self.assertEqual(app_tests.pytest_config(root), root / "pyproject.toml")
            (root / "pytest.ini").write_text("", encoding="utf-8")
            self.assertEqual(app_tests.pytest_config(root), root / "pytest.ini", "pytest.ini wins, even empty")
            (root / "code").mkdir()
            (root / "code" / "pyproject.toml").write_text("[tool.pytest.ini_options]\n", encoding="utf-8")
            self.assertEqual(app_tests.pytest_config(root), root / "pytest.ini", "the project folder comes first")
            for name in ("pytest.ini", "pyproject.toml", "setup.cfg"):
                (root / name).unlink()
            self.assertEqual(app_tests.pytest_config(root), root / "code" / "pyproject.toml")

    def test_a_configured_project_runs_pytest_from_its_folder_without_installing_it(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import app_tests
        from pyapp.DONT_CHANGE.scripts.env import uv
        from pyapp.DONT_CHANGE.scripts.errors import SetupError

        with tempfile.TemporaryDirectory() as folder, contextlib.ExitStack() as stack:
            config = Path(folder, "pyproject.toml")
            config.write_text('[tool.pytest.ini_options]\ntestpaths = ["code/src/tests"]\n', encoding="utf-8")
            stack.enter_context(mock.patch.object(app_tests, "PROJECT_FOLDER", Path(folder)))
            settings = types.SimpleNamespace(test_runs={}, app_test_workers=1)
            stack.enter_context(mock.patch.object(app_tests, "settings", return_value=settings))
            stack.enter_context(mock.patch.dict(app_tests.os.environ))
            for name in ("CI", "GITHUB_STEP_SUMMARY"):  # set where GitHub runs these tests
                os.environ.pop(name, None)
            app_python = types.SimpleNamespace(exe="app.exe", flags=["-E"])
            stack.enter_context(mock.patch.object(app_tests, "prepare", return_value=app_python))
            stack.enter_context(mock.patch.object(app_tests, "has_pytest", return_value=False))
            stack.enter_context(mock.patch.object(uv, "uv_exe", return_value="uv.exe"))
            stack.enter_context(mock.patch.object(uv, "uv_environment", return_value={"UV": "1"}))
            for name in ("print_heading", "print_fields", "print_success"):
                stack.enter_context(mock.patch.object(app_tests, name))
            stack.enter_context(mock.patch("builtins.print"))
            run = stack.enter_context(mock.patch.object(app_tests.subprocess, "run"))
            run.return_value.returncode = 0
            app_tests.cmd_run_tests(["-v"])
            first = run.call_args
            settings.app_test_workers = 4
            app_tests.cmd_run_tests([])
            parallel = run.call_args.args[0]
            stack.enter_context(mock.patch.object(app_tests, "TESTMON_DATA", Path(folder, "testmon", "data")))
            run.return_value.returncode = 5  # nothing affected is fine here, unlike an empty suite
            app_tests.cmd_run_tests(["--suite", "all", "--changed"])
            changed, changed_options = run.call_args
            with self.assertRaisesRegex(SetupError, "app's own Python"):
                app_tests.cmd_run_tests(["--changed", "--python", "3.10"])
            with self.assertRaisesRegex(SetupError, "such as --python 3.10"):
                app_tests.cmd_run_tests(["--python", "newest"])
            settings.packages, settings.test_python_versions = "numpy>=2\n", ["3.10", "3.11"]
            seen: List[Tuple[str, str]] = []

            def run_version(command: List[str], **_options: object) -> types.SimpleNamespace:
                python = command[command.index("--python") + 1]
                if "--with-requirements" in command:
                    listed = Path(command[command.index("--with-requirements") + 1])
                    seen.append((python, listed.read_text(encoding="utf-8")))
                return types.SimpleNamespace(returncode=int(python == "3.10"))

            run.side_effect = run_version
            stack.enter_context(mock.patch.object(app_tests, "requirements_file_path", return_value=None))
            stack.enter_context(mock.patch.object(app_tests, "print_error"))
            app_tests.cmd_run_tests(["--python", "3.11"])
            self.assertEqual(seen, [("3.11", "numpy>=2\n")])
            with self.assertRaisesRegex(SetupError, r"failed on Python 3\.10 \("):
                app_tests.cmd_run_tests(["--event", "github_actions"])
            self.assertEqual([python for python, _ in seen], ["3.11", "3.10", "3.11"], "a failure stops no other")
            run.side_effect = None
            os.environ["CI"] = "true"
            with self.assertRaisesRegex(SetupError, "--changed"):
                app_tests.cmd_run_tests(["--changed"])
        self.assertIn("pytest-xdist", parallel)
        self.assertEqual(parallel[parallel.index("-n") + 1], "4")
        self.assertIn("pytest-testmon", changed[0])
        self.assertNotIn("-n", changed[0])
        self.assertEqual(changed_options["env"]["TESTMON_DATAFILE"], str(Path(folder, "testmon", "data")))
        (command,), options = first
        # No folder argument: pytest takes its testpaths; uv adds pytest over the app's environment.
        # The launcher's own tests stay out even without testpaths.
        ignore = "--ignore=" + str(Path(app_tests.paths.PYTHON_SCRIPTS_DIR) / "pyapp")
        prefix = app_tests.pytest_for_this_run("uv.exe", "app.exe")
        self.assertEqual(command, [*prefix, "-E", "-m", "pytest", "-rfEs", ignore, "-v"])
        self.assertEqual((options["cwd"], options["env"]), (folder, {"UV": "1"}))

    def test_the_migration_check_finds_what_an_existing_app_still_needs(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import migration

        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder)
            code = project / "code"
            (code / "src" / "tests").mkdir(parents=True)
            (code / "pyapp").mkdir()
            (code / "src" / "install.py").write_text(
                "import os, subprocess, sys\n"
                "# pip install x  (a comment)\n"
                'subprocess.run([sys.executable, "-m", "pip", "install", "x"])\n'
                "os._exit(3)\n",
                encoding="utf-8",
            )
            (code / "src" / "tests" / "test_a.py").write_text("", encoding="utf-8")
            (code / "pyapp" / "launcher.py").write_text("os._exit(1)\n", encoding="utf-8")  # not the app's
            findings = migration.code_findings(code, project)
            self.assertEqual(
                [(f.path, f.line) for f in findings],
                [("code/src/install.py", 3), ("code/src/install.py", 4), ("code/src/tests", 0)],
            )
            (project / "pytest.ini").write_text("[pytest]\ntestpaths = code/src/tests\n", encoding="utf-8")
            self.assertEqual(len(migration.code_findings(code, project)), 2, "configured tests are found")

    def test_the_migration_check_adds_the_launcher_to_ruff_and_pyrefly_settings(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import migration

        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder)
            pyproject = project / "pyproject.toml"
            pyproject.write_bytes(
                b'[project]\r\nname = "app"\r\n\r\n[tool.ruff]  # lint\r\nline-length = 100\r\n\r\n'
                b'[tool.ruff.lint]\r\nselect = ["E"]\r\n\r\n[tool.pyrefly]\r\nproject-excludes = ["x"]\r\n'
            )
            gaps = migration.config_gaps(project)
            self.assertEqual([(g.section, bool(g.line)) for g in gaps], [("tool.ruff", True), ("tool.pyrefly", False)])
            # Pyrefly's own project-excludes is never rewritten: only a missing key is added.
            migration.add_exclude(gaps[0])
            text = pyproject.read_bytes().decode("utf-8")
            self.assertIn('[tool.ruff]  # lint\r\nextend-exclude = ["code/pyapp"]', text)
            self.assertEqual(text.count("\r\n"), text.count("\n"), "line endings kept")
            self.assertEqual([g.section for g in migration.config_gaps(project)], ["tool.pyrefly"])

    def test_checker_settings_in_the_code_folder_use_paths_relative_to_it(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import migration

        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder)
            (project / "code").mkdir()
            (project / "code" / "pyrefly.toml").write_text('search-path = ["."]\n', encoding="utf-8")
            (project / "code" / "ruff.toml").write_text('extend-exclude = ["pyapp"]\n', encoding="utf-8")
            (project / "pyproject.toml").write_text("[tool.mypy]\nstrict = true\n", encoding="utf-8")
            gaps = migration.config_gaps(project)
            self.assertEqual(
                [(g.path.name, g.launcher) for g in gaps], [("pyproject.toml", "code/pyapp"), ("pyrefly.toml", "pyapp")]
            )
            self.assertEqual(gaps[0].line, "", "mypy is only reported")
            self.assertIn('"pyapp/**"', gaps[1].line)
            migration.add_exclude(gaps[1])
            self.assertEqual(migration.config_gaps(project)[1:], [])

    def test_setup_runs_the_migration_check_once(self):
        from pyapp.DONT_CHANGE import pyapp_settings
        from pyapp.DONT_CHANGE.scripts.dev_tools import migration

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(
            pyapp_settings, "MIGRATION_CHECKED_PATH", str(Path(folder, "checked.txt"))
        ), mock.patch.object(migration, "code_findings", return_value=[]) as find, mock.patch.object(
            migration, "config_gaps", return_value=[]
        ):
            migration.run_first_migration_check()
            migration.run_first_migration_check()
        find.assert_called_once()

    def test_menu_choices_and_manual_exclusion(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import app_tests, suite_runner

        self.assertEqual(dev_tools.MENU_ARGUMENTS["run-tests"], ["--choose"])
        with mock.patch.object(app_tests, "ask", side_effect=["1", "2", "3", "q"]), mock.patch.object(
            app_tests, "print_choices"
        ):
            self.assertEqual([app_tests._choose_suite() for _ in range(4)], ["all", "smoke", "manual", None])
        for suite in ("smoke", "standard", "all", "slow"):
            self.assertFalse(suite_runner.selected(suite, "test_device", ["manual", "smoke"]))
        self.assertTrue(suite_runner.selected("all", "test_something", ["slow"]))
        self.assertFalse(suite_runner.selected("standard", "test_something", ["slow"]))

    def test_preview_counts_manual_and_smoke_without_running_tests(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import suite_runner

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "test_preview_fixture.py").write_text(
                "import unittest\nclass Sample(unittest.TestCase):\n"
                "    def test_smoke_one(self): self.fail()\n"
                "    def test_manual_hardware(self): self.fail()\n",
                encoding="utf-8",
            )
            output = io.StringIO()
            with mock.patch.object(sys, "path", sys.path.copy()), contextlib.redirect_stdout(output):
                self.assertEqual(suite_runner.main("preview", "unittest", ["discover", "-s", folder]), 0)
            self.assertIn("excluded from named automatic suites: 1", output.getvalue())
            self.assertRegex(output.getvalue(), r"smoke\s+1")
            self.assertRegex(output.getvalue(), r"slow\s+0 \(empty\)")
            self.assertRegex(output.getvalue(), r"all\s+1")

    def test_preview_includes_ci_and_overrides(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import app_tests

        settings = mock.Mock(
            program_name="Example",
            github_actions=["checks-all"],
            git_hooks=["tests"],
            test_runs={"push_main": "standard", "scheduled": "slow", "github_actions": None},
            test_python_versions=["3.10"],
        )
        with mock.patch.object(app_tests, "print_fields") as show, contextlib.redirect_stdout(io.StringIO()):
            app_tests._show_rules(settings)
        fields = dict(show.call_args.args[0])
        self.assertEqual(fields["Push / other branches (submitted commit)"], "all")
        self.assertEqual(fields["Push / main and tags (submitted commit)"], "standard")
        self.assertTrue(fields["GitHub checks"].startswith("off"))
        self.assertTrue(fields["GitHub checks"].endswith("also on Python 3.10"))
        self.assertEqual(fields["Weekly / Monday 03:17 UTC"], "slow")

    def test_startup_profile_reports_only_observed_stages(self):
        from pyapp.DONT_CHANGE.scripts import startup_profile as profile

        self.assertEqual(profile.lookup_ms("23:59:59,99", " 0:00:00.02"), 30)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "python").write_text("10000000", encoding="ascii")
            (root / "ready").write_text("35000000", encoding="ascii")
            rows = profile.timings(root, 0)
            self.assertEqual(len(rows), 2)
            self.assertIn("25.0 ms", rows[-1][1])
            self.assertIn("35.0 ms total", rows[-1][1])

    def test_the_copied_status_has_no_names_and_folders(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import housekeeping

        text = housekeeping.status_text(
            {
                "Project": [("Program", "Secret Project"), ("Settings", "wrong", False)],
                "uv and Python": [
                    ("uv", r"0.9 at C:\Users\Bob Smith\my tools\uv.exe (global)", True),  # leak-check: ignore
                    ("Launcher Python", r"3.14 at D:\Work\Customer A\python.exe"),
                    ("Share", r"\\server\team\x.exe"),
                    ("Index", "https://example.com/simple"),
                    ("Folder", r"code\pyapp\generated\.venv"),
                ],
            }
        )
        for private in ("Secret Project", "Bob", "my tools", "Customer", "server", "team"):
            self.assertNotIn(private, text)
        for useful in (
            "Windows: ",
            "- Settings: wrong  <- needs attention",
            "- uv: 0.9 at <folder>/uv.exe (global)",
            "- Launcher Python: 3.14 at <folder>/python.exe",
            "https://example.com/simple",
            r"code\pyapp\generated\.venv",
        ):
            self.assertIn(useful, text)

    def test_only_the_imports_of_the_start_are_measured(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import import_times

        source = """from __future__ import annotations
import first
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    import only_types
try:
    import maybe
except ImportError:
    maybe = None
def later():
    import not_at_start
def main():
    from package import (
        thing,
    )
    helper()
def helper():
    import helped
if __name__ == "__main__":
    import last
    main()
"""
        found = import_times.start_imports(source.encode())
        self.assertEqual(
            [" ".join(statement.split()) for statement in found],
            [
                "import first",
                "from typing import TYPE_CHECKING",
                "import maybe",
                "import last",
                "from package import ( thing, )",
                "import helped",
            ],
        )

    def test_import_times_are_added_up_per_package_and_name_the_importing_module(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import import_times

        output = """import time:       900 |        900 | encodings
PYAPP-IMPORTS-START
import time:      2000 |       2000 |       json
import time:     30000 |      30000 |       library.deep
import time:     50000 |      82000 |     library
import time:      5000 |      87000 |   src.window
import time:      1000 |      88000 | src
"""
        rows = import_times.import_times(output, {"src"}, {"json", "encodings"})
        self.assertEqual(
            [tuple(row) for row in rows],
            [
                ("library", 80.0, "src.window"),
                ("src.window", 5.0, "src"),
                (import_times.PYTHON_ITSELF, 2.0, "src.window"),
                ("src", 1.0, import_times.MAIN_SCRIPT),
            ],
        )
        self.assertIn("80 ms  library", import_times.table(rows)[0])

    def test_the_imports_run_without_the_app(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import import_times

        with tempfile.TemporaryDirectory() as folder:
            main = Path(folder) / "main.py"
            main.write_text("raise SystemExit('started')", encoding="utf-8")
            (Path(folder) / "local_part.py").write_text("import settings; settings.VALUE", encoding="utf-8")
            settings = Path(folder) / "elsewhere" / "settings.py"
            settings.parent.mkdir()
            settings.write_text("VALUE = 1", encoding="utf-8")
            statements = ["import local_part", "import not_installed_anywhere"]
            with mock.patch.object(import_times.paths, "PYTHON_SCRIPTS_DIR", folder):
                output = import_times._run_imports(sys.executable, main, statements, settings)
        rows = import_times.import_times(output, {"local_part"}, set())
        self.assertIn("local_part", [row.name for row in rows])
        (failed,) = import_times._failed_imports(output)
        self.assertIn("not_installed_anywhere", failed)

    def test_settings_actions(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools.housekeeping import setting_action

        self.assertIn("Setup", setting_action("desktop_shortcuts"))
        self.assertIn("Setup", setting_action("test_runs"))
        self.assertIn("migration", setting_action("python_version"))
        self.assertIn("sync", setting_action("packages"))
        self.assertEqual(setting_action("prevent_sleep"), "Next launch")

    def test_unittest_discovery_runs_only_the_selected_tests(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import suite_runner

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "test_sample.py").write_text(
                "import unittest\nclass Sample(unittest.TestCase):\n"
                "    def test_smoke_one(self): pass\n"
                "    def test_normal(self): pass\n"
                "    def test_manual_hardware(self): pass\n",
                encoding="utf-8",
            )
            for suite, expected in (("smoke", 1), ("all", 2), ("manual", 1), ("slow", 0)):
                errors = io.StringIO()
                with mock.patch.object(sys, "path", sys.path.copy()), mock.patch.dict(
                    sys.modules
                ), contextlib.redirect_stderr(errors):
                    code = suite_runner.main(suite, "unittest", ["discover", "-s", folder, "-v"])
                self.assertEqual(code, 0 if expected else 5, errors.getvalue())
                self.assertIn(f"Ran {expected} test", errors.getvalue())
                self.assertEqual("test_manual_hardware" in errors.getvalue(), suite == "manual")

    def test_unittest_skip_reason_is_visible_once_in_discovery_and_suites(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "test_skip_reason.py").write_text(
                "import unittest\nclass Sample(unittest.TestCase):\n"
                "    @unittest.skip('needs a camera')\n"
                "    def test_smoke_camera(self): pass\n"
                "    def test_other(self): pass\n",
                encoding="utf-8",
            )
            for suite, flags in ((None, ()), ("smoke", ()), ("all", ("-v",))):
                (command,) = app_tests.test_commands([sys.executable], ["-B"], [Path(folder)], False, flags, suite)
                result = subprocess.run(command, capture_output=True, text=True, check=False)  # noqa: S603
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stderr.count("needs a camera"), 1, result.stderr)
                self.assertIn("test_smoke_camera", result.stderr)
                self.assertIn("skipped=1", result.stderr)

    def test_pytest_skip_summary_respects_explicit_report_flags(self):
        for args in (["-ra"], ["-r", "f"], ["--disable-warnings", "-rA"]):
            (command,) = app_tests.test_commands(["python"], [], [], True, args)
            self.assertNotIn("-rfEs", command)
        (command,) = app_tests.test_commands(["python"], [], [], True, [], "smoke")
        self.assertIn("-rfEs", command)

    def test_failed_tests_reach_the_github_summary(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import suite_runner

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(sys, "path", sys.path.copy()), mock.patch.dict(
            sys.modules
        ), mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(Path(folder, "summary.md"))}):
            Path(folder, "test_summary_sample.py").write_text(
                "import unittest\nclass Sample(unittest.TestCase):\n"
                "    def test_good(self): pass\n"
                "    def test_bad(self): self.fail('a | <b>')\n"
                "    def test_manual_device(self): pass\n",
                encoding="utf-8",
            )
            with contextlib.redirect_stderr(io.StringIO()):
                code = suite_runner.main(suite_runner.DISCOVERY, "unittest", ["discover", "-s", folder])
            text = Path(folder, "summary.md").read_text(encoding="utf-8")
        self.assertEqual(code, 1)
        self.assertIn("1 failed, 2 passed", text)  # without a named suite, manual tests run too
        self.assertIn("test_summary_sample.Sample.test_bad", text)
        self.assertIn("a &#124; &lt;b&gt;", text)

    def test_a_test_with_subtests_counts_once_in_the_github_summary(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import suite_runner

        def report(name: str, failed: bool = False):
            return types.SimpleNamespace(
                nodeid=name, when="call", passed=not failed, failed=failed, longrepr="x\nwhy\n"
            )

        results = suite_runner.ResultPlugin()
        for item in (report("a"), report("a"), report("b"), report("c"), report("c", failed=True)):
            results.pytest_runtest_logreport(item)
        self.assertEqual((results.passed, results.failures), (2, [("c", "why")]))

    def test_custom_discovery_cannot_inject_manual_tests(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import suite_runner

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(sys, "path", sys.path.copy()), mock.patch.dict(
            sys.modules
        ):
            path = Path(folder, "test_custom.py")
            path.write_text(
                "import unittest\nclass Case(unittest.TestCase):\n"
                " def test_manual_example(self): self.fail('unexpected manual execution')\n"
                "def load_tests(loader,tests,pattern):\n"
                " return unittest.TestSuite([unittest.TestSuite([Case('test_manual_example')])])\n",
                encoding="utf-8",
            )
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(suite_runner.main("smoke", "unittest", ["discover", "-s", folder]), 5)

    def test_empty_configured_suite_fails_and_ci_can_be_disabled(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import app_tests
        from pyapp.DONT_CHANGE.scripts.errors import SetupError

        with contextlib.ExitStack() as stack:
            settings = types.SimpleNamespace(test_runs={"github_actions": None, "scheduled": "slow"})
            stack.enter_context(mock.patch.object(app_tests, "settings", return_value=settings))
            stack.enter_context(mock.patch.object(app_tests, "pytest_config", return_value=None))
            stack.enter_context(mock.patch.object(app_tests, "test_folders", return_value=[Path("tests")]))
            prepare = stack.enter_context(mock.patch.object(app_tests, "prepare"))
            prepare.return_value = types.SimpleNamespace(exe="python", flags=[])
            stack.enter_context(mock.patch.object(app_tests, "has_pytest", return_value=True))
            stack.enter_context(mock.patch("builtins.print"))
            run = stack.enter_context(mock.patch.object(app_tests.subprocess, "run"))
            app_tests.cmd_run_tests(["--event", "github_actions"])
            run.assert_not_called()
            run.return_value.returncode = 5
            with self.assertRaisesRegex(SetupError, "slow.*zero tests"):
                app_tests.cmd_run_tests(["--event", "scheduled"])
            self.assertIn("slow", run.call_args.args[0])

    def test_no_tests_at_all_is_a_note_not_a_failure(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import app_tests

        # 5: pytest, and unittest from Python 3.12 on, found no test.
        self.assertEqual(app_tests.summary([0, 0]), "passed")
        self.assertEqual(app_tests.summary([5, 5]), "none")
        self.assertEqual(app_tests.summary([0, 5]), "passed")  # one folder with tests, one empty
        self.assertEqual(app_tests.summary([1, 5]), "failed")

    def test_the_launchers_own_tests_are_never_app_tests(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import app_tests

        launcher = Path(project_location.DONT_CHANGE)
        self.assertFalse(any(launcher in folder.parents or folder == launcher for folder in app_tests.TEST_FOLDERS))


if __name__ == "__main__":
    unittest.main()
