"""Public app environment: resolved paths and titles, disabled values, and no filesystem side effects."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Dict, List, Optional
from unittest import mock

import project_location
from pyapp.DONT_CHANGE.scripts import app_data
from pyapp.DONT_CHANGE.scripts.runtime import bg_watchdog as watchdog


class AppEnvironmentTests(unittest.TestCase):
    def test_installed_settings_and_crash_paths_follow_the_run_folder(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(
            os.environ, {"PYAPP_DATA_MODE": "installed", "PYAPP_DATA_DIR": folder}
        ):
            root = Path(folder)
            env = watchdog.app_environment(self.settings(), False, str(root / "logs" / "run.log"), "")
            self.assertEqual(env["USER_SETTINGS_PATH"], str(root / "settings.py"))
            self.assertEqual(env["LOG_DIR"], str(root / "logs"))
            self.assertEqual(env["CRASH_LOG_DIR"], str(root / "crash logs"))
            self.assertFalse((root / "settings.py").exists())

    def test_preferred_storage_falls_back_when_an_enabled_data_path_is_blocked(self):
        for blocked in ("logs", "crash logs", "settings.py", "portable logs"):
            with self.subTest(blocked=blocked), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                installed = root / "installed"
                installed.mkdir()
                prefer_portable = blocked == "portable logs"
                log_dir = root / "portable logs"
                if blocked == "settings.py":
                    (installed / blocked).mkdir()
                else:
                    blocker = log_dir if prefer_portable else installed / blocked
                    blocker.write_text("Blocks the folder", encoding="utf-8")
                s = self.settings(
                    user_state_mode="prefer_portable" if prefer_portable else "prefer_installed",
                    user_state_id="org.app",
                    user_data_folder=str(installed),
                    user_settings_path=str(root / "settings.py"),
                    enable_log_for_no_terminal_start=True,
                    log_path=str(log_dir / "output.txt"),
                    crash_log_path=str(root / "portable crashes" / "report.txt"),
                )
                with mock.patch.object(app_data.paths, "GENERATED_DIR", str(root / "generated")):
                    selected = app_data.select_storage(s)
                self.assertEqual(selected.mode, "installed" if prefer_portable else "portable")

    def test_disabled_logging_does_not_make_installed_storage_fall_back(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            installed = root / "installed"
            installed.mkdir()
            (installed / "logs").touch()
            (installed / "crash logs").touch()
            s = self.settings(
                user_state_mode="prefer_installed",
                user_state_id="org.app",
                user_data_folder=str(installed),
                log_path="output.txt",
                enable_crash_log=False,
            )
            with mock.patch.object(app_data.paths, "GENERATED_DIR", str(root / "generated")):
                self.assertEqual(app_data.select_storage(s).mode, "installed")

    def test_explicit_working_directory_accepts_absolute_and_settings_relative_paths(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            chosen = root / "chosen folder"
            chosen.mkdir()
            script = root / "main.py"
            s = self.settings(use_shortcut_start_folder=True, working_directory=str(chosen))
            self.assertEqual(watchdog.app_working_folder(s, str(script)), str(chosen))
            with mock.patch.object(watchdog.paths, "DEV_SETTINGS_PATH", str(root / "developer_settings.py")):
                s.working_directory = "chosen folder"
                self.assertEqual(watchdog.app_working_folder(s, str(script)), str(chosen))
                s.working_directory = "missing"
                with self.assertRaisesRegex(FileNotFoundError, "working_directory"):
                    watchdog.app_working_folder(s, str(script))

    def test_working_folder_keeps_windows_start_or_switches_to_main_script_folder(self):
        script = project_location.CODE / "nested" / "main.py"
        inherited = str(project_location.PROJECT_ROOT / "shortcut location")
        with mock.patch.dict(os.environ, {"PYAPP_START_DIR": inherited}):
            self.assertEqual(
                watchdog.app_working_folder(self.settings(use_shortcut_start_folder=True), str(script)), inherited
            )
            self.assertEqual(
                watchdog.app_working_folder(self.settings(use_shortcut_start_folder=False), str(script)),
                str(script.parent),
            )

    def settings(self, **changes: object) -> SimpleNamespace:
        return SimpleNamespace(
            **{
                "program_name": "Example {app}",
                "title_after_success": "[Finished] Example {app}",
                "title_after_failure": "[Failure] Example {app}",
                "main_environment": {"CUSTOM": "kept", "PROGRAM_NAME": "overridden"},
                "user_settings_path": "../settings.py",
                "enable_crash_log": True,
                "crash_log_path": "crashes/report.txt",
                "crash_log_path_is_relative_to_start_folder_if_relative": True,
                "use_shortcut_start_folder": False,
                "close_after_failure": False,
                "close_after_success": True,
                **changes,
            }
        )

    def test_execution_timeout_ends_the_run_and_marks_it(self):
        with tempfile.TemporaryDirectory() as folder:
            run = Path(folder)
            no_limit = SimpleNamespace(execution_timeout_seconds=None, stop_timeout_seconds=0)
            self.assertIsNone(watchdog.start_execution_timer(no_limit, mock.Mock(), run))
            # A real child that would run for a minute; the limit ends it (terminated, as stop_timeout is 0).
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
            self.addCleanup(child.kill)
            timer = watchdog.start_execution_timer(
                SimpleNamespace(execution_timeout_seconds=0.2, stop_timeout_seconds=0), child, run
            )
            self.assertIsNotNone(timer)
            child.wait(timeout=30)
            self.assertTrue((run / watchdog.paths.TIMEOUT_FILE_NAME).is_file())
            self.assertFalse((run / watchdog.paths.STOP_REQUEST_FILE_NAME).exists())  # a failure, not a quiet stop
            self.assertEqual(
                watchdog.end_note(watchdog.ExitMode.NO_REPORT, run, 1, 0.2),
                "Stopped by execution_timeout_seconds after 0.2 s.",
            )
            # The completion handler learns the reason and does not treat the run as a success.
            settings = SimpleNamespace(execution_timeout_seconds=0.2, close_after_success=True)
            with mock.patch.object(watchdog.subprocess, "run") as completion:
                watchdog.handle_exit(settings, watchdog.ExitMode.SUCCESS, "app", False, "", "main.py", run)
            self.assertEqual(completion.call_args.kwargs["env"]["PYAPP_EXECUTION_TIMEOUT"], "0.2")
            self.assertEqual(completion.call_count, 1)
            # Shown in a new window, not handled hidden like a success.
            self.assertEqual(completion.call_args.kwargs.get("creationflags"), subprocess.CREATE_NEW_CONSOLE)

    def test_exit_code_zero_without_a_report_is_a_normal_end(self):
        # os._exit(0) (e.g. past hanging threads) skips the wrapper's result.json.
        with tempfile.TemporaryDirectory() as folder:
            run = Path(folder)
            self.assertEqual(watchdog.exit_mode_for(run, 0), (watchdog.ExitMode.SUCCESS, None, True))
            self.assertEqual(watchdog.exit_mode_for(run, 7), (watchdog.ExitMode.NO_REPORT, 7, False))
            self.assertIn("os._exit(0)", watchdog.end_note(watchdog.ExitMode.SUCCESS, run, None, 1, hard_exit=True))
            (run / "result.json").write_text('{"wrapper_exit_code": 1}', encoding="utf-8")
            # A report that does not match the exit code: ended abruptly while shutting down.
            self.assertEqual(watchdog.exit_mode_for(run, 0), (watchdog.ExitMode.NO_REPORT, 0, False))

    def test_the_log_says_how_each_run_ended_and_after_how_long(self):
        with tempfile.TemporaryDirectory() as folder:
            run = Path(folder)
            self.assertEqual(
                watchdog.end_note(watchdog.ExitMode.SUCCESS, run, None, 3.25),
                "Ended normally after 3.2 s (exit code 0).",
            )
            self.assertIn(
                "exit code 3221225477 (0xc0000005)", watchdog.end_note(watchdog.ExitMode.NO_REPORT, run, -1073741819, 1)
            )
            for report, expected in (
                ({"exception_type": "KeyboardInterrupt"}, "Stopped with Ctrl+C after 2 min 5 s."),
                ({"exception_type": "SystemExit", "system_exit_code": 3}, "Ended with sys.exit(3) after 2 min 5 s."),
                (
                    {"exception_type": "ValueError", "chain": [{"exception_only": ["ValueError: bad input\n"]}]},
                    "Ended with an error after 2 min 5 s: ValueError: bad input",
                ),
            ):
                (run / "traceback.json").write_text(json.dumps(report), encoding="utf-8")
                self.assertEqual(watchdog.end_note(watchdog.ExitMode.APP_EXIT, run, None, 125), expected)
            (run / watchdog.paths.STOP_REQUEST_FILE_NAME).write_text("stop", encoding="utf-8")
            self.assertIn("Stopped by the Stop shortcut", watchdog.end_note(watchdog.ExitMode.APP_EXIT, run, None, 1))
            log = run / "logs" / "run.log"
            watchdog.log_note(str(log), "Started Example.")
            self.assertRegex(
                log.read_text(encoding="utf-8"), r"^---- \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}  Started Example\.\n$"
            )
            self.assertEqual(watchdog.duration_text(3700), "1 h 1 min")

    def test_qt_messages_go_to_stderr_unless_the_app_decides_otherwise(self):
        with mock.patch.object(watchdog, "clean_python_environment", return_value={}):
            env = watchdog.app_environment(self.settings(), False, "", "app-id")
            self.assertEqual(env["QT_FORCE_STDERR_LOGGING"], "1")
            own = self.settings(main_environment={"QT_FORCE_STDERR_LOGGING": "0"})
            self.assertEqual(watchdog.app_environment(own, False, "", "app-id")["QT_FORCE_STDERR_LOGGING"], "0")

    def test_paths_and_titles_are_resolved_without_creating_folders(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {"PYAPP_START_DIR": folder}):
            log = Path(folder, "logs", "current.log")
            with mock.patch.object(watchdog, "clean_python_environment", return_value={}):
                env = watchdog.app_environment(self.settings(), True, str(log), "app-id")
            self.assertEqual(env["USER_SETTINGS_PATH"], str(project_location.CODE / "settings.py"))
            self.assertEqual(env["PROJECT_DIR"], str(project_location.PROJECT_ROOT))
            self.assertEqual(env["START_DIR"], folder)
            self.assertEqual(env["LOG_DIR"], str(log.parent))
            self.assertEqual(env["LOG_PATH"], str(log))
            self.assertEqual(env["CRASH_LOG_DIR"], str(Path(folder, "crashes")))
            self.assertEqual(env["TITLE_AFTER_SUCCESS"], "[Finished] Example {app}")
            self.assertEqual(env["TITLE_AFTER_FAILURE"], "[Failure] Example {app}")
            self.assertEqual(list(Path(folder).iterdir()), [])
            for name in ("SUCCESS", "FAILURE", "SETTINGS", "LOG", "CRASH_LOG", "OPEN_CODE"):
                self.assertEqual(env[name + "_ICON_PATH"], getattr(watchdog.paths, name + "_ICON_PATH"))
            self.assertNotIn("LAUNCHER_VERSION", env)
            self.assertEqual(env["CUSTOM"], "kept")
            self.assertEqual(env["PROGRAM_NAME"], "Example {app}")
            self.assertEqual(env["APP_ID"], "app-id")

    def test_bundled_jump_list_icon_paths_are_available_to_the_app(self):
        with mock.patch.object(watchdog, "clean_python_environment", return_value={}):
            env = watchdog.app_environment(self.settings(), False, "", "app-id")
        folder = project_location.DONT_CHANGE / "data" / "icons"
        for name in (
            "CHECK_FOR_UPDATES",
            "CRASH_LOGS",
            "FOLDER",
            "LOGS",
            "MINIMIZE_TO_TRAY",
            "OPEN_CODE",
            "REPORT_PROBLEM",
            "REQUEST_FEATURE",
            "RESTART",
            "SETTINGS",
            "STOP",
        ):
            with self.subTest(icon=name):
                icon = Path(env[f"JUMP_LIST_{name}_ICON_PATH"])
                self.assertEqual(icon, folder / f"{name.lower()}.ico")
                self.assertTrue(icon.is_file())
        self.assertEqual(env["ICON_PATH"], watchdog.paths.ICON_PATH)
        self.assertEqual(env["SETTINGS_ICON_PATH"], watchdog.paths.SETTINGS_ICON_PATH)

    def test_disabled_paths_are_empty_and_existing_flags_are_preserved(self):
        with mock.patch.object(watchdog, "clean_python_environment", return_value={}):
            env = watchdog.app_environment(self.settings(user_settings_path="", enable_crash_log=False), False, "", "")
        for name in ("USER_SETTINGS_PATH", "LOG_PATH", "LOG_DIR", "CRASH_LOG_DIR"):
            self.assertEqual(env[name], "")
        self.assertEqual(env["PROGRAM_HAS_TERMINAL"], "0")
        self.assertEqual(env["WDIR_IS_SCRIPT_DIR"], "1")
        self.assertEqual(env["CLOSE_AFTER_FAILURE"], "0")
        self.assertEqual(env["CLOSE_AFTER_SUCCESS"], "1")

    def test_crash_logs_relative_to_settings_and_absolute_user_settings(self):
        configured = str(project_location.PROJECT_ROOT / "other" / "settings.py")
        with mock.patch.object(watchdog, "clean_python_environment", return_value={}):
            env = watchdog.app_environment(
                self.settings(
                    user_settings_path=configured, crash_log_path_is_relative_to_start_folder_if_relative=False
                ),
                True,
                "",
                "",
            )
        self.assertEqual(env["USER_SETTINGS_PATH"], configured)
        self.assertEqual(env["CRASH_LOG_DIR"], str(Path(watchdog.paths.DEV_SETTINGS_DIR, "crashes")))

    def test_start_dir_fallback_uses_cwd_and_internal_environment_is_removed(self):
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(
            watchdog, "clean_python_environment", return_value={"PYAPP_RUN_DIR": "internal", "OTHER": "kept"}
        ):
            env = watchdog.app_environment(self.settings(use_shortcut_start_folder=True), True, "", "")
        self.assertEqual(env["START_DIR"], str(Path.cwd()))
        self.assertEqual(env["WDIR_IS_SCRIPT_DIR"], "0")
        self.assertNotIn("PYAPP_RUN_DIR", env)
        self.assertEqual(env["OTHER"], "kept")


class VenvInterpreterTests(unittest.TestCase):
    """The watchdog starts the venv's base Python itself instead of the venv's redirector python.exe."""

    def venv(self, root: Path, config: str) -> str:
        scripts = root / "Scripts"
        scripts.mkdir(parents=True)
        (root / "pyvenv.cfg").write_text(config, encoding="utf-8")
        return str(scripts / "python.exe")

    def test_only_a_cpython_venv_of_this_launchers_python_is_started_directly(self):
        home = str(Path(sys.executable).parent)
        with tempfile.TemporaryDirectory() as folder:
            exe = self.venv(Path(folder) / "own", f"home = {home}\nimplementation = CPython\n")
            self.assertEqual(
                watchdog.venv_interpreter(exe),
                (str(Path(home, "python.exe")), {"__PYVENV_LAUNCHER__": exe}),
            )
            for name, config in (
                ("other", f"home = {folder}\n"),
                ("pypy", f"home = {home}\nimplementation = PyPy\n"),
                ("no-home", "implementation = CPython\n"),
            ):
                with self.subTest(name):
                    exe = self.venv(Path(folder) / name, config)
                    self.assertEqual(watchdog.venv_interpreter(exe), (exe, {}))
            self.assertEqual(
                watchdog.venv_interpreter(str(Path(folder) / "app.exe")), (str(Path(folder) / "app.exe"), {})
            )

    @unittest.skipUnless(os.name == "nt" and Path(sys.executable).name.lower() == "python.exe", "Windows venv launcher")
    def test_the_app_sees_the_same_interpreter_as_through_the_venvs_python_exe(self):
        probe = "import json, os, sys; print(json.dumps([sys.executable, sys.prefix, sys.path, '__PYVENV_LAUNCHER__' in os.environ]))"

        def run(command: List[str], env: Optional[Dict[str, str]] = None) -> str:
            # Only this test's own interpreter and the venv it has just created.
            return subprocess.run(command, env=env, capture_output=True, text=True, check=True).stdout  # noqa: S603

        # The watchdog runs on the launcher's base Python. When these tests run from a venv's
        # python.exe, act as that base Python, whose venv venv_interpreter accepts.
        base = getattr(sys, "_base_executable", sys.executable)
        with tempfile.TemporaryDirectory() as folder:
            venv = Path(folder).resolve() / "app env"
            run([base, "-I", "-m", "venv", "--without-pip", str(venv)])
            exe = str(venv / "Scripts" / "python.exe")
            with mock.patch.object(sys, "executable", base):
                interpreter, variables = watchdog.venv_interpreter(exe)
            self.assertNotEqual(interpreter, exe)
            flags = ["-E", "-s", "-X", "utf8", "-c", probe]
            through_venv = run([exe, *flags])
            direct = run([interpreter, *flags], {**os.environ, **variables})
            self.assertEqual(json.loads(direct), json.loads(through_venv))
            self.assertFalse(json.loads(direct)[3])


if __name__ == "__main__":
    unittest.main()
