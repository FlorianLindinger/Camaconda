"""What compile-app builds into a program: logs, crash reports, the splash screen and license texts."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple, cast
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from project_location import DONT_CHANGE

# isort: split

from pyapp.DONT_CHANGE import app_api
from pyapp.DONT_CHANGE.pyapp_tools.src import _ui
from pyapp.DONT_CHANGE.scripts.compiled import lifecycle
from pyapp.DONT_CHANGE.scripts.dev_tools.compiling import (
    build_code,
    build_hints,
    build_jump_list,
    build_parts,
    build_size,
    compilation,
    compile_presets,
    license_texts,
)
from pyapp.DONT_CHANGE.scripts.dev_tools.named_modules import named_modules
from pyapp.DONT_CHANGE.scripts.standalone import (
    app_logs,
    app_packages,
    app_splash,
    app_uninstall,
    app_update_hint,
    text_dialog,
)

# A program without a console: no stdout and stderr, like pythonw.exe and a compiled GUI. The
# message box becomes a file, so a test can read it.
WINDOWLESS = """import sys
sys.path.insert(0, {folder!r})
from pathlib import Path
import app_logs
app_logs._show_message = lambda app, text, path, details, *_: Path({root!r}, "message.txt").write_text(
    f"{{text}}|{{path}}|{{details}}", "utf-8")
sys.stdout = sys.stderr = None
app_logs.start("My App", {root!r}, "1.2"{options})
{body}
"""


class CompiledRecovery(unittest.TestCase):
    def test_a_crashed_program_is_started_again_until_it_ends_on_request(self):
        cases: Tuple[Tuple[str, List[int], str, int], ...] = (
            ("always crashes", [1, 1, 1, 1], "", 3),
            ("recovers", [1, 0], "", 2),
            ("stopped", [1, 1], "stop-requested", 1),
            ("Ctrl+C or a missing package", [1, 1], "no-restart", 1),
            ("closed console", [0xC000013A, 0], "", 1),
        )
        for title, codes, marker, starts in cases:
            seen: List[Tuple[str, str]] = []

            def run(
                _arguments: object,
                env: Dict[str, str],
                seen: List[Tuple[str, str]] = seen,
                codes: List[int] = codes,
                marker: str = marker,
            ) -> int:
                seen.append((env[lifecycle._RESTARTS_LEFT], env[lifecycle._RESTARTED]))
                if marker:
                    Path(env[lifecycle._RUN_FOLDER], marker).touch()
                return codes[len(seen) - 1]

            with self.subTest(title), mock.patch.dict(os.environ, {}, clear=False), mock.patch.object(
                lifecycle, "_wait_for_app", run
            ), mock.patch.object(lifecycle, "RESTART_DELAY_SECONDS", 0), self.assertRaises(SystemExit):
                lifecycle.supervise(Path("app.exe"), None, "app", [], lambda: None, 2)
            self.assertEqual(seen, [("2", ""), ("1", "1"), ("0", "1")][:starts])

    def test_the_restart_argument_is_not_passed_to_the_app(self):
        with mock.patch.dict(os.environ):
            for arguments, left in (
                (["app.exe", "--pyapp-restart", "x"], ["app.exe", "x"]),
                (["app.exe"], ["app.exe"]),
            ):
                os.environ.pop(lifecycle._REPLACE, None)
                replaces = len(arguments) > 1
                lifecycle.take_restart_argument(arguments)
                self.assertEqual((arguments, lifecycle._REPLACE in os.environ), (left, replaces))

    def test_only_a_native_crash_starts_the_recovery_process(self):
        for code in (1, 0xC0000005):
            with self.subTest(code=code), tempfile.TemporaryDirectory() as folder, mock.patch.dict(
                os.environ, {"LOCALAPPDATA": folder}, clear=True
            ), mock.patch.object(sys, "argv", ["app.exe", "extra"]), mock.patch.object(
                lifecycle.subprocess, "Popen"
            ) as start, self.assertRaises(SystemExit):
                start.return_value.wait.return_value = code
                lifecycle.supervise(Path("app.exe"), Path("recover.txt"), "app", ["configured"], lambda: None)
            self.assertEqual(start.call_count, 2 if code != 1 else 1)
            self.assertEqual(start.call_args_list[0].kwargs["env"][lifecycle.RECOVERY_STAGE], "child")
            if code != 1:
                recovery = start.call_args.kwargs["env"]
                self.assertEqual(recovery[lifecycle.RECOVERY_STAGE], "recover")
                self.assertEqual(recovery["CRASH_EXIT_CODE"], str(code))


@unittest.skipUnless(os.name == "nt", "Windows programs")
class ProgramLogs(unittest.TestCase):
    def setUp(self):  # pyrefly: ignore[missing-override-decorator]
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def run_program(self, body: str, options: str = "") -> subprocess.CompletedProcess[str]:
        script = self.root / "program.py"
        folder = str(DONT_CHANGE / "scripts" / "standalone")
        script.write_text(
            WINDOWLESS.format(folder=folder, root=str(self.root), body=body, options=options), encoding="utf-8"
        )
        # Fixed code in this interpreter.
        return subprocess.run(  # noqa: S603
            [sys.executable, "-X", "utf8", str(script)], capture_output=True, text=True, encoding="utf-8", check=False
        )

    def texts(self, folder: str) -> List[str]:
        return [path.read_text(encoding="utf-8") for path in sorted((self.root / folder).glob("*.txt"))]

    def test_prints_are_logged_and_a_silent_run_leaves_no_file(self):
        self.assertEqual(self.run_program("pass").returncode, 0)
        self.assertEqual(self.texts("logs"), [])
        self.assertEqual(self.run_program("print('größe')").returncode, 0)
        (log,) = self.texts("logs")
        self.assertTrue(log.startswith("My App 1.2, started "))
        self.assertIn("größe\n", log)
        self.assertEqual(self.texts("crash logs"), [])
        self.assertFalse((self.root / "message.txt").exists())

    def test_an_error_that_ends_the_program_saves_a_crash_log_and_shows_a_message(self):
        result = self.run_program("print('before')\nraise ValueError('wrong ä')")
        self.assertEqual(result.returncode, 1)
        (report,) = self.texts("crash logs")
        self.assertIn("before\n", report)
        self.assertEqual(report.count("ValueError: wrong ä"), 1)
        message = (self.root / "message.txt").read_text(encoding="utf-8")
        self.assertIn("My App stopped because of an error:\n\nValueError: wrong ä|", message)

    def test_variable_values_are_saved_beside_the_crash_log_and_deleted_with_it(self):
        for number in range(2):
            with self.subTest(number=number):
                keep = "app_logs.KEEP = 1\n" if number else ""
                self.run_program(
                    f"{keep}secret = 42\nraise ValueError('wrong')",
                    ", variables=lambda error, details: f'{details}secret = {error.__traceback__.tb_frame.f_globals[chr(115) + chr(101) + chr(99) + chr(114) + chr(101) + chr(116)]}'",
                )
        reports = [path for path in (self.root / "crash logs").glob("*.txt") if "_variables" not in path.name]
        self.assertEqual(len(reports), 2)
        for report in reports:
            values = report.with_name(report.stem + "_variables.txt").read_text(encoding="utf-8")
            self.assertTrue(values.endswith("secret = 42"))
            self.assertNotIn("secret = 42", report.read_text(encoding="utf-8").replace("secret = 42\n", "", 1))
        with mock.patch.object(app_logs, "KEEP", 1):
            app_logs._delete_old(self.root / "crash logs", app_logs.CRASH_LOG_NAME)
        self.assertEqual(len(list((self.root / "crash logs").glob("*.txt"))), 2)

    def test_too_large_variable_values_are_not_saved(self):
        self.run_program("raise ValueError('wrong')", ", variables=lambda error, details: 'x' * 1_000_001")
        self.assertEqual(len(self.texts("crash logs")), 1)

    def test_an_error_after_which_the_program_continues_is_only_logged(self):
        # What a GUI toolkit does with an error in a button's function.
        self.run_program(
            "def clicked():\n    raise ValueError('click')\n"
            "try:\n    clicked()\nexcept ValueError as error:\n"
            "    sys.excepthook(type(error), error, error.__traceback__.tb_next)\nprint('still running')"
        )
        (log,) = self.texts("logs")
        self.assertIn("ValueError: click", _ui.strip_ansi(log))
        self.assertIn("still running", log)
        self.assertEqual(self.texts("crash logs"), [])

    def test_an_interpreter_crash_is_reported_at_the_next_start(self):
        self.assertNotEqual(self.run_program("import faulthandler; faulthandler._sigsegv()").returncode, 0)
        self.assertEqual(self.texts("crash logs"), [])
        self.run_program("import time; time.sleep(0.5)")
        (report,) = self.texts("crash logs")
        self.assertIn("Fatal Python error", report)
        self.assertIn("crashed", (self.root / "message.txt").read_text(encoding="utf-8"))
        self.assertEqual(self.texts("logs"), [])
        (self.root / "message.txt").unlink()
        self.run_program("import time; time.sleep(0.5)")
        self.assertFalse((self.root / "message.txt").exists(), "each crash is reported once")

    def test_only_the_end_of_a_large_log_is_searched_for_a_crash(self):
        logs = self.root / "logs"
        logs.mkdir()
        filler = "x" * 99 + "\n"
        lines = filler * (app_logs._TAIL_BYTES // len(filler) + 1)
        crash = "Fatal Python error: Segmentation fault\n"
        (logs / "log_2026-01-01_00-00-00.txt").write_text(lines + crash, encoding="utf-8")
        (logs / "log_2026-01-01_00-00-01.txt").write_text(crash + lines, encoding="utf-8")
        (self.root / "crash logs").mkdir()
        with mock.patch.object(app_logs.threading, "Thread") as message:
            app_logs._report_last_crash(app_logs._App("My App", "", ""), self.root)
        self.assertEqual(message.call_args.kwargs["args"][3], crash)
        self.assertEqual([path.name for path in logs.iterdir()], ["log_2026-01-01_00-00-01.txt"])

    def test_with_a_console_prints_stay_there_and_a_crash_is_saved(self):
        body = "app_logs.start('My App', {root!r}, console=True)\nprint('shown')\nraise ValueError('wrong')"
        script = f"import sys; sys.path.insert(0, {str(DONT_CHANGE / 'scripts' / 'standalone')!r}); import app_logs\n"
        # Fixed code in this interpreter.
        result = subprocess.run(  # noqa: S603
            [sys.executable, "-c", script + body.format(root=str(self.root))],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.stdout, "shown\n")
        (path,) = (self.root / "crash logs").glob("*.txt")
        self.assertIn(f"Crash log: {path}", result.stderr)
        self.assertEqual(self.texts("logs"), [])

    def test_configured_names_are_used_and_only_own_files_are_deleted(self):
        names = ("run %Y-%m-%d.log", "%d.%m. crash 100%%.txt")
        with mock.patch.object(app_logs, "KEEP", 2):
            folder = self.root / "logs"
            folder.mkdir()
            own = ["run 2026-01-01.log", "run 2026-01-01_2.log", "log_2025-01-01_00-00-00.txt"]
            for age, name in enumerate([*own, "run notes.log", "log_notes.txt"]):
                (folder / name).touch()
                os.utime(folder / name, (1e9 - age, 1e9 - age))
            app_logs._delete_old(folder, names[0])
            self.assertEqual({path.name for path in folder.iterdir()}, {*own[:2], "run notes.log", "log_notes.txt"})
        self.assertTrue(app_logs._free_path(self.root, names[1]).name.endswith(" crash 100%.txt"))
        folder.rename(self.root / "earlier")
        options = f", file_names={names!r}, on_crash=lambda path, error: print(path.name, error) or True"
        result = self.run_program("raise ValueError('quiet')", options)
        self.assertEqual(result.returncode, 1)
        (log,) = folder.glob("run *.log")
        self.assertIn("crash 100%.txt ValueError: quiet", log.read_text(encoding="utf-8"))
        self.assertFalse((self.root / "message.txt").exists())

    def test_a_handled_error_gets_a_crash_log(self):
        self.run_program(
            "print('before')\ntry:\n    1 / 0\nexcept ZeroDivisionError as error:\n"
            "    print(app_logs.save_error(error, 'while testing').name)"
        )
        (report,) = self.texts("crash logs")
        for expected in ("before\n", "(the program kept running): while testing", "ZeroDivisionError"):
            self.assertIn(expected, report)
        (log,) = self.texts("logs")
        self.assertIn("crash_log_", log)

    def test_the_problem_report_is_filled_in_without_personal_data(self):
        line = '  File "C:\\Users\\bob\\x.py"\n'  # leak-check: ignore
        error = "Traceback (most recent call last):\n" + line * 400 + "ValueError: wrong"
        app = app_logs._App("My App", "1.2", "https://github.com/me/app/issues/new?template=bug.yml")
        address = app_logs._issue_address(app, error)
        self.assertLess(len(address), 7600)
        fields = parse_qs(urlsplit(address).query)
        self.assertEqual(fields["template"], ["bug.yml"])
        self.assertEqual(fields["title"], ["Crash: ValueError: wrong"])
        self.assertTrue(fields["version"][0].startswith("App: My App 1.2, Python: "))
        self.assertTrue(fields["log"][0].endswith("ValueError: wrong"))
        self.assertNotIn("bob", address)
        compiled = app_logs._issue_address(app._replace(build="PyInstaller, single file"), error)
        self.assertIn("compiled .exe (PyInstaller, single file)", parse_qs(urlsplit(compiled).query)["version"][0])
        other = app_logs._issue_address(app._replace(report_url="https://example.com/new"), "ValueError: wrong")
        self.assertIn("ValueError", parse_qs(urlsplit(other).query)["body"][0])

    def test_the_message_stays_open_until_it_is_closed(self):
        app = app_logs._App("My App", "", "https://example.com/new")
        clipboard = "pyapp.DONT_CHANGE.scripts.standalone.clipboard.copy_to_clipboard"
        with mock.patch.object(app_logs, "_ask", side_effect=[0, 1, 2, None]) as ask, mock.patch.object(
            os, "startfile"
        ) as opened, mock.patch.object(app_logs.webbrowser, "open") as reported, mock.patch(clipboard) as copied:
            app_logs._show_message(app, "It crashed.", self.root, "ValueError: wrong")
        self.assertEqual(ask.call_args.args[2], ["Open the crash log", "Report the problem ...", "Copy traceback"])
        opened.assert_called_once_with(self.root)
        reported.assert_called_once()
        copied.assert_called_once_with("ValueError: wrong")

    def test_traceback_can_be_copied_when_no_crash_log_was_saved(self):
        app = app_logs._App("My App", "", "")
        clipboard = "pyapp.DONT_CHANGE.scripts.standalone.clipboard.copy_to_clipboard"
        with mock.patch.object(app_logs, "_ask", side_effect=[0, None]) as ask, mock.patch(clipboard) as copied:
            app_logs._show_message(app, "It crashed.", None, "ValueError: wrong")
        self.assertEqual(ask.call_args.args[2], ["Copy traceback"])
        copied.assert_called_once_with("ValueError: wrong")

    def test_only_the_newest_files_are_kept(self):
        (self.root / "logs").mkdir()
        for number in range(app_logs.KEEP + 3):
            (self.root / "logs" / f"log_2020-01-01_00-{number // 60:02}-{number % 60:02}.txt").touch()
        own = self.root / "logs" / "notes.txt"
        own.touch()
        self.run_program("print('new')")
        logs = sorted((self.root / "logs").glob("log_*.txt"))
        self.assertEqual(len(logs), app_logs.KEEP)
        self.assertNotIn("2020-01-01_00-00-00", logs[0].name)
        self.assertTrue(own.exists())

    def test_workers_of_multiprocessing_start_nothing(self):
        with mock.patch.object(sys, "argv", ["app.exe", "--multiprocessing-fork"]):
            self.assertIsNone(app_logs.start("App", str(self.root)))
            self.assertIsNone(app_splash.start())
        self.assertEqual(list(self.root.iterdir()), [])


@unittest.skipUnless(os.name == "nt", "Windows programs")
class StartPicture(unittest.TestCase):
    def wait_for(self, thread: Optional[threading.Thread]) -> None:
        if thread is None:
            self.fail("no thread was started")
        thread.join(10)
        self.assertFalse(thread.is_alive())

    def test_it_closes_with_the_first_window(self):
        windows = iter([False, False, True])
        close = mock.Mock()
        module = SimpleNamespace(close=close)
        with mock.patch.dict(os.environ, {"_PYI_SPLASH_IPC": "1234"}), mock.patch.dict(
            sys.modules, {"pyi_splash": module}
        ), mock.patch.object(app_splash, "_has_window", side_effect=lambda: next(windows)):
            self.wait_for(app_splash.start())
        close.assert_called_once_with()
        self.assertIsNone(next(windows, None))

    def test_nuitkas_picture_closes_when_its_file_is_deleted_and_never_stays_for_ever(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(
            os.environ, {"NUITKA_ONEFILE_PARENT": "42"}
        ), mock.patch.object(tempfile, "gettempdir", return_value=folder), mock.patch.object(
            app_splash, "_has_window", return_value=False
        ):
            self.assertIsNone(app_splash.start(), "no picture is shown")
            signal = Path(folder, "onefile_42_splash_feedback.tmp")
            signal.touch()
            self.wait_for(app_splash.start(longest=0.1))
            self.assertFalse(signal.exists())


@unittest.skipUnless(os.name == "nt", "Windows programs")
class WindowIcon(unittest.TestCase):
    def icons(self, body: str) -> Tuple[int, int, int]:
        """(the window's big icon, the program's icon, the app's own icon) after the first second."""
        code = (
            f"import sys, time, tkinter; sys.path.insert(0, {str(DONT_CHANGE / 'scripts' / 'standalone')!r})\n"
            "import app_icon\n"
            "icons = app_icon._program_icons(); app_icon._program_icons = lambda: icons\n"
            "root = tkinter.Tk(); own = 0\n"
            "def big(): return app_icon._ask(user, int(root.frame(), 16), 0x7F, 1, 0)\n"
            f"user = app_icon._user32(); root.update()\n{body}\napp_icon.start()\n"
            "end = time.monotonic() + 1\nwhile time.monotonic() < end: root.update(); time.sleep(0.01)\n"
            "print(big(), icons[0], own)"
        )
        # Fixed code in this interpreter.
        result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)  # noqa: S603
        if "TclError" in result.stderr or "No module named" in result.stderr:
            self.skipTest("no Tk window")
        self.assertEqual(result.returncode, 0, result.stderr)
        shown, program, own = (int(part) for part in result.stdout.split())
        return shown, program, own

    def test_a_window_gets_the_programs_icon(self):
        shown, program, _ = self.icons("")
        self.assertNotEqual(program, 0)
        self.assertEqual(shown, program)

    def test_a_window_with_its_own_icon_keeps_it(self):
        body = "own = 65541\napp_icon._ask(user, int(root.frame(), 16), 0x80, 1, own)"
        shown, program, mine = self.icons(body)
        self.assertEqual((shown, shown != program), (mine, True))


class UpdateHint(unittest.TestCase):
    def check(self, newest: str, state: Path, version: str = "1.0", answer: bool = True) -> Tuple[int, int]:
        """How often GitHub was asked and the message shown."""
        with mock.patch.object(
            app_update_hint, "newest_release", return_value=app_update_hint.Release(newest, "https://example.com")
        ) as asked, mock.patch.object(app_update_hint, "_ask", return_value=answer) as shown, mock.patch.object(
            app_update_hint.webbrowser, "open"
        ):
            app_update_hint._check("App", version, "me/app", state, 0)
        return asked.call_count, shown.call_count

    def test_each_newer_version_is_shown_once_and_github_asked_once_a_day(self):
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder, "new", "update_check.json")
            self.assertEqual(self.check("v1.1", state), (1, 1))
            self.assertEqual(self.check("v1.1", state), (0, 0))
            for newest, shown in (("v1.1", 0), ("v1.2", 1), ("v1.0", 0)):
                saved = json.loads(state.read_text(encoding="utf-8"))
                state.write_text(json.dumps({**saved, "checked": 1}), encoding="utf-8")
                self.assertEqual(self.check(newest, state), (1, shown), newest)

    def test_only_a_file_that_clearly_belongs_to_this_build_is_installed(self):
        digest = "sha256:" + "a" * 64

        def files(*names: str, checksum: str = digest) -> List[Dict[str, Any]]:
            return [{"name": name, "digest": checksum, "browser_download_url": name} for name in names]

        first, second = "app-v2-windows-1-fast.exe", "app-v2-windows-2-my-own.exe"
        for title, assets, preset, expected in (
            ("one program", files("app-v2-windows.exe", "app-v2.zip"), "any", "app-v2-windows.exe"),
            ("the same preset", files(first, second), "my own", second),
            ("another preset", files(first, second), "other", ""),
            ("unknown preset", files(first, second), "", ""),
            ("an installer", files("app-setup.exe"), "any", ""),
            ("no checksum", files("app.exe", checksum=""), "any", ""),
            ("nothing", files(), "any", ""),
        ):
            with self.subTest(title):
                self.assertEqual(app_update_hint.program_file(assets, preset)[0], expected)

    def test_a_release_from_another_address_is_only_shown(self):
        for address, installs in (
            ("https://github.com/me/app/releases/download/v2/a.exe", True),
            ("https://x.y/a.exe", False),
        ):
            asset = {"name": "a.exe", "digest": "sha256:" + "a" * 64, "browser_download_url": address}
            answer = io.BytesIO(json.dumps({"tag_name": "v2", "assets": [asset]}).encode())
            with self.subTest(address), mock.patch("urllib.request.urlopen", return_value=answer):
                self.assertEqual(bool(app_update_hint.newest_release("me/app").file), installs)
        self.assertRaises(ValueError, app_update_hint.newest_release, "https://github.com/me/app")

    def test_the_person_chooses_between_installing_and_the_page(self):
        release = app_update_hint.Release("v2", "https://example.com", "https://example.com/a.exe", "a" * 64)
        for answer, installed, opened in ((0, 1, 0), (1, 0, 1), (2, 0, 0), (-1, 0, 0)):
            install = mock.Mock()
            with self.subTest(answer=answer), mock.patch.object(
                text_dialog, "show", return_value=answer
            ), mock.patch.object(app_update_hint.webbrowser, "open") as page:
                app_update_hint.offer("App", "1", release, install)
                self.assertEqual((install.call_count, page.call_count), (installed, opened))

    def test_problems_show_nothing(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(
            app_update_hint, "newest_release", side_effect=OSError("offline")
        ), mock.patch.object(app_update_hint, "_ask") as shown:
            app_update_hint._check("App", "1.0", "me/app", Path(folder, "state.json"), 0)
            shown.assert_not_called()
        self.assertIsNone(app_update_hint.start("App", "", "me/app", "state.json"))
        self.assertIsNone(app_update_hint.start("App", "1.0", "https://github.com/me/app", "state.json"))


class NamedModules(unittest.TestCase):
    def find(self, code: str, main: str = "main.py") -> List[str]:
        with tempfile.TemporaryDirectory() as folder:
            files = {
                main: code,
                "src/__init__.py": "",
                "src/fitting.py": "NAME = 'src.fitting'",
                "src/jobs/run.py": "broken syntax (",
                "utils.py": "",
                "tests/test_app.py": "patch('src.fitting')",
            }
            for name, text in files.items():
                path = Path(folder, name)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            return named_modules(Path(folder, main), Path(folder).rglob("*.py"))

    def test_own_modules_named_in_the_code_are_found(self):
        self.assertEqual(
            self.find("FIT = ('src.fitting', 'fit')\nJOB = 'src.jobs.run:start'"), ["src.fitting", "src.jobs.run"]
        )
        self.assertEqual(self.find("FIT = 'src.fitting.fit'"), ["src.fitting"])
        self.assertEqual(self.find("import importlib\nimportlib.import_module('utils')"), ["utils"])

    def test_other_texts_modules_and_tests_are_not(self):
        self.assertEqual(
            self.find("a = 'utils'; b = 'os.path'; c = 'see src.fitting'; d = 'src.missing'; e = 'main'"), []
        )


@unittest.skipUnless(os.name == "nt", "Windows programs")
class MissingParts(unittest.TestCase):
    """The advice of the start test: the line for the build settings."""

    def setUp(self):  # pyrefly: ignore[missing-override-decorator]
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        code, packages = root / "code", root / "site-packages"
        for file in (
            code / "main.py",
            code / "plugins/one.py",
            code / "single.py",
            code / "assets/a.json",
            packages / "library/deep/part.py",
            packages / "library/table.csv",
            packages / "native.cp312-win_amd64.pyd",
        ):
            file.parent.mkdir(parents=True, exist_ok=True)
            file.touch()
        self.places = build_hints.Places(code, code / "main.py", packages)

    def advice(self, error: str, backend: str = "pyinstaller") -> str:
        report = f'My App, started\n\nTraceback (most recent call last):\n  File "main.py", line 1\n{error}\n'
        return build_hints.missing_part(report, backend, self.places, "SETTINGS")

    def test_a_module_that_is_loaded_by_name(self):
        for name, line in (
            ("plugins", '"include_packages": ["plugins"]'),
            ("plugins.one", '"include_packages": ["plugins"]'),
            ("library.deep.part", '"include_packages": ["library.deep"]'),
            ("single", '"extra_args": ["--hidden-import=single"]'),
            ("native", '"extra_args": ["--hidden-import=native"]'),
        ):
            with self.subTest(name):
                self.assertIn(line, self.advice(f"ModuleNotFoundError: No module named '{name}'"))
        nuitka = self.advice("ModuleNotFoundError: No module named 'single'", "nuitka")
        self.assertIn('"extra_args": ["--include-module=single"]', nuitka)
        self.assertIn("developer tool add", self.advice("ModuleNotFoundError: No module named 'absent'"))

    def test_the_last_error_counts_and_other_errors_get_no_advice(self):
        both = "ModuleNotFoundError: No module named 'absent'\n\nDuring ...\n\nModuleNotFoundError: No module named 'single'"
        self.assertIn("single", self.advice(both))
        self.assertNotIn("absent", self.advice(both))
        self.assertEqual(self.advice("ValueError: wrong"), "")
        self.assertEqual(self.advice(r"FileNotFoundError: [Errno 2] No such file or directory: 'D:\\data\\x.csv'"), "")

    def test_a_file_that_is_not_in_the_build(self):
        def missing(path: str) -> str:
            return self.advice(f"FileNotFoundError: [Errno 2] No such file or directory: {path!r}")

        for unpacked in (r"C:\Temp\_MEI00005e082", r"C:\Temp\onefile_1234_5678_ab"):
            text = missing(unpacked + r"\assets\a.json")
            self.assertIn('"include_data_files": ["assets/a.json=assets/a.json"]', text)
            self.assertIn('"include_data_dirs": ["assets=assets"]', text)
            self.assertIn('"include_package_data": ["library"]', missing(unpacked + r"\library\table.csv"))
            self.assertIn("not in the code folder either", missing(unpacked + r"\assets\b.json"))
        self.assertIn("folder it was started from", missing("assets/a.json"))

    def test_missing_version_information(self):
        text = self.advice("importlib.metadata.PackageNotFoundError: No package metadata was found for My-Package")
        self.assertIn('"extra_args": ["--copy-metadata=My-Package"]', text)


class PackageSizes(unittest.TestCase):
    def setUp(self):  # pyrefly: ignore[missing-override-decorator]
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.code = self.root / "code"
        self.packages = self.code / "pyapp/generated/.venv/Lib/site-packages"
        self.build = self.root / "build"

    def file(self, path: Path, size: int) -> str:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * size)
        return str(path)

    def test_the_package_of_a_file(self):
        site = r"C:\x\Lib\site-packages" + "\\"
        for source, package in (
            (site + r"numpy\core\a.pyd", "numpy"),
            (site + r"numpy.libs\b.dll", "numpy"),
            (site + r"numpy-2.1.0.dist-info\METADATA", "numpy"),
            (site + r"_pytest\main.py", "pytest"),
            (site + "six.py", "six"),
            (str(self.code / "src/a.py"), build_size.OWN),
            (r"${cwd}\main.py", build_size.OWN),
            (str(self.code / "pyapp/DONT_CHANGE/app_api.py"), build_size.LAUNCHER),
            (r"C:\Temp\pyapp_build_abc\pyapp_build\app.ico", build_size.LAUNCHER),
            (r"${sys.real_prefix}\python312.dll", build_size.PYTHON),
        ):
            with self.subTest(source):
                self.assertEqual(build_size.package_of(source, self.code), package)

    def test_pyinstaller(self):
        library = self.file(self.packages / "library/a.dll", 700)
        module = self.file(self.packages / "library/b.py", 50)
        own = self.file(self.code / "main.py", 30)
        archive = self.file(self.build / "build/App/PYZ-00.pyz", 999)
        work = self.build / "build/App"
        (work / "PKG-00.toc").write_text(
            repr(("App.pkg", {}, [("opt", "", "OPTION"), ("PYZ", archive, "PYZ"), ("a.dll", library, "BINARY")])),
            encoding="utf-8",
        )
        (work / "PYZ-00.toc").write_text(
            repr(("PYZ", [("library.b", module, "PYMODULE"), ("main", own, "PYMODULE")])), encoding="utf-8"
        )
        sizes = build_size.package_sizes(self.build, "pyinstaller", self.code)
        self.assertEqual(sizes, {"library": 750, build_size.OWN: 30})

    def test_nuitka_shares_the_program_among_the_compiled_modules(self):
        self.file(self.build / "main.dist/main.dll", 1000)
        self.file(self.build / "main.dist/library/a.pyd", 200)
        self.file(self.build / "main.build/module.library.b.o", 300)
        self.file(self.build / "main.build/module.main.obj", 100)
        (self.build / "main.onefile-build").mkdir()
        site = self.packages
        (self.build / "compilation-report.xml").write_text(
            f"""<nuitka-compilation-report>
            <module name="library.b" source_path="{site / "library/b.py"}"/>
            <module name="main" source_path="${{cwd}}/main.py"/>
            <included_dll dest_path="main.dll" source_path="{{generated}}" ignored="no"/>
            <included_extension dest_path="library/a.pyd" source_path="{site / "library/a.pyd"}" ignored="no"/>
            </nuitka-compilation-report>""",
            encoding="utf-8",
        )
        sizes = build_size.package_sizes(self.build, "nuitka", self.code)
        self.assertEqual(sizes, {"library": 200 + 750, build_size.OWN: 250})

    def test_the_result_is_shown_with_development_tools_and_never_stops_the_build(self):
        output = io.StringIO()
        sizes = build_size.Counter({"PySide6": 180_000_000, "pytest": 1_400_000, "tiny": 5})
        with mock.patch.object(build_size, "package_sizes", return_value=sizes), contextlib.redirect_stdout(output):
            compilation.print_build_size(self.build, "pyinstaller")
        for text in ("180 MB  PySide6", "1 other", '"extra_args": ["--exclude-module=pytest"]'):
            self.assertIn(text, output.getvalue())
        with contextlib.redirect_stdout(output):
            compilation.print_build_size(self.build, "nuitka")  # nothing there
        self.assertIn("could not be read", output.getvalue())


class Uninstall(unittest.TestCase):
    """Deleting a running program itself is checked with real builds."""

    def setUp(self):  # pyrefly: ignore[missing-override-decorator]
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve() / "App"
        self.logs, self.captures = self.folder / "logs", self.folder / "captures"
        for place in (self.logs, self.captures):
            place.mkdir(parents=True)
            (place / "file.txt").write_text("x" * 2000, encoding="utf-8")
        self.program = Path(folder.name).resolve() / "App.exe"
        self.program.touch()
        for patch in (
            mock.patch.object(app_uninstall, "program_path", return_value=self.program),
            mock.patch.object(app_uninstall, "_others", return_value=()),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def ask(self, agreed: bool, places: List[Path], single_file: bool = True) -> Tuple[str, Dict[str, object]]:
        """The question, and what the second start is told to do."""
        with mock.patch.object(app_uninstall, "_ask", return_value=agreed) as asked, mock.patch.object(
            app_uninstall.subprocess, "Popen"
        ) as started:
            done = app_uninstall.uninstall("App", places, [self.folder], single_file)
        self.assertEqual((done, started.called), (agreed, agreed))
        request = json.loads(started.call_args.kwargs["env"][app_uninstall.REQUEST]) if agreed else {}
        return asked.call_args.args[1], request

    def test_the_question_names_what_goes_and_what_stays(self):
        text, request = self.ask(True, [self.logs, self.folder / "missing"])
        goes, stays = text.split("This stays")
        self.assertIn(f"{self.logs}  (2 KB)", goes)
        self.assertIn(str(self.program), goes)
        self.assertNotIn("missing", text)
        self.assertIn(str(self.folder), stays)
        self.assertEqual(request["delete"], [str(self.program), str(self.logs)])
        self.assertEqual(self.ask(False, [self.logs])[1], {})

    def test_a_program_folder_is_only_shown(self):
        text, request = self.ask(True, [self.logs, self.captures], single_file=False)
        self.assertNotIn("This stays", text)
        self.assertNotIn(str(self.program), cast("List[str]", request["delete"]))
        self.assertEqual(request["show"], str(self.program.parent))

    def test_folders_of_other_programs_are_refused(self):
        home = Path(os.environ["USERPROFILE"])
        for place in (home, Path(os.environ["LOCALAPPDATA"]), home.parent, self.program.parent):
            with self.subTest(place=place), self.assertRaises(ValueError):
                self.ask(True, [place])

    def test_the_second_start_deletes_it_and_ends(self):
        def delete(place: Path) -> bool:
            if place.is_dir():
                shutil.rmtree(str(place))
            else:
                place.unlink()
            return True

        _, request = self.ask(True, [self.logs, self.captures])
        with mock.patch.dict(os.environ, {app_uninstall.REQUEST: json.dumps(request)}), mock.patch.object(
            app_uninstall,
            "recycle",
            side_effect=delete,
        ), mock.patch.object(app_uninstall, "_message") as shown, mock.patch.object(app_uninstall.os, "_exit") as end:
            app_uninstall.finish("App")
            app_uninstall.finish("App")  # a normal start: nothing to do
        end.assert_called_once_with(0)
        self.assertIn("was uninstalled", shown.call_args.args[1])
        self.assertFalse(self.folder.exists() or self.program.exists())

    def test_nothing_is_deleted_while_the_program_stays_open(self):
        _, request = self.ask(True, [self.logs])
        with mock.patch.dict(os.environ, {app_uninstall.REQUEST: json.dumps(request)}), mock.patch.object(
            app_uninstall, "_others", return_value=[1]
        ), mock.patch.object(app_uninstall, "_wait", return_value=False), mock.patch.object(
            app_uninstall, "_retry", return_value=False
        ), mock.patch.object(app_uninstall, "recycle") as recycle, mock.patch.object(
            app_uninstall.os, "_exit", side_effect=SystemExit
        ), self.assertRaises(SystemExit):
            app_uninstall.finish("App")
        recycle.assert_not_called()

    def test_only_a_compiled_program_can_uninstall_itself(self):
        self.assertFalse(app_api.can_uninstall())
        self.assertFalse(app_api.uninstall([self.logs]))
        self.assertTrue(self.logs.exists())


@unittest.skipUnless(os.name == "nt", "Windows programs")
class TextDialog(unittest.TestCase):
    def show(self, answer: int) -> Tuple[int, str]:
        """Send the window this command; returns what show() gives and the text in the window."""
        import ctypes

        user = ctypes.WinDLL("user32")
        user.FindWindowW.restype = user.GetDlgItem.restype = ctypes.c_void_p
        title, read = f"PyApp test {os.getpid()}", ctypes.create_unicode_buffer(200)

        def click() -> None:
            for _ in range(200):
                window = user.FindWindowW(None, title)
                if window:
                    get_text, command = 0xD, 0x111
                    box = ctypes.c_void_p(user.GetDlgItem(ctypes.c_void_p(window), 100))
                    user.SendMessageW(box, get_text, 200, read)
                    if not read.value:
                        time.sleep(0.05)  # the window exists before it has its text
                        continue
                    user.PostMessageW(ctypes.c_void_p(window), command, answer, 0)
                    return
                time.sleep(0.05)

        thread = threading.Thread(target=click)
        thread.start()
        chosen = text_dialog.show(title, "C:\\ü\nsecond line", ["&Yes", "No"], 1)
        thread.join()
        return chosen, read.value

    def test_the_text_is_in_a_text_box_and_the_button_is_returned(self):
        self.assertEqual(self.show(1001), (1, "C:\\ü\r\nsecond line"))
        self.assertEqual(self.show(2)[0], -1, "Escape and the X")


class AddedPackages(unittest.TestCase):
    """install() itself needs the internet: checked with real builds."""

    def run_code(self, root: Path, code: str, built_with: str = "['a==1']") -> str:
        script = (
            f"import sys; sys.path.insert(0, {str(DONT_CHANGE / 'scripts' / 'standalone')!r}); import app_packages as p\n"
            f"p.start({str(root)!r}, {built_with})\n{code}"
        )
        # Fixed code in this interpreter.
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, check=False)  # noqa: S603
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def setUp(self):  # pyrefly: ignore[missing-override-decorator]
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name, "packages")
        version = self.root / f"{sys.version_info[0]}.{sys.version_info[1]}"
        files = {"extra.py": "A = 1", "json/pyapp_extra.py": "B = 2"}  # json: a package the program has in part
        for name, text in files.items():
            path = version / "packages" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        (version / "installed.json").write_text(json.dumps({"built_with": ["a==1"], "requested": ["extra"]}))

    def test_installed_packages_and_missing_parts_of_included_ones_are_found(self):
        code = "import extra, json, json.pyapp_extra as part; print(extra.A, part.B, hasattr(json, 'loads'))"
        self.assertEqual(self.run_code(self.root, code), "1 2 True")

    def test_packages_of_a_build_with_other_versions_are_not_used(self):
        code = "import importlib.util as u; print(u.find_spec('extra'))"
        self.assertEqual(self.run_code(self.root, code, "['a==2']"), "None")

    def test_delete_removes_them_now_and_leftovers_at_the_next_start(self):
        left = self.root.with_name("packages-deleted-1")
        left.mkdir()
        code = "import importlib.util as u; print(p.size() > 0, p.delete(), p.size(), u.find_spec('extra'), p.delete())"
        self.assertEqual(self.run_code(self.root, code), "True deleted 0 None")
        self.assertFalse(self.root.exists() or left.exists())

    def test_company_proxies_get_a_second_try(self):
        calls: List[Tuple[List[str], Dict[str, str]]] = []

        def run(answers: List[app_packages.Result]) -> Any:
            def answer(command: List[str], env: Dict[str, str]) -> app_packages.Result:
                calls.append((command, dict(env)))
                return answers.pop(0)

            calls.clear()
            return mock.patch.object(app_packages, "_run", side_effect=answer)

        ok = app_packages.Result(True, "")
        env: Dict[str, str] = {}
        with run([app_packages.Result(False, "invalid peer certificate: UnknownIssuer"), ok]):
            self.assertTrue(app_packages._run_uv(["uv"], env).ok)
        self.assertEqual([used.get("UV_SYSTEM_CERTS") for _, used in calls], [None, "1"])
        with run([app_packages.Result(False, "No solution found")]):
            self.assertFalse(app_packages._run_uv(["uv"], {}).ok)

        revocation = app_packages.Result(False, "curl: (35) schannel: ... unable to check revocation")
        offline = app_packages.Result(False, "curl: (6) Could not resolve host")
        with run([revocation, offline]), self.assertRaisesRegex(OSError, "Could not resolve host"):
            app_packages._download_uv(self.root)
        self.assertEqual(["--ssl-revoke-best-effort" in command for command, _ in calls], [False, True])

    def test_the_newest_versions_come_first_and_wheels_only_as_a_fallback(self):
        ok, failed, old = (
            app_packages.Result(True, "+ a==2"),
            app_packages.Result(False, "Failed to build b"),
            app_packages.Result(True, "+ a==1"),
        )
        for answers, expected in (
            ([ok], (True, ["+ a==2"], [False])),
            ([failed, old], (True, ["Failed to build b", "maybe older", "+ a==1"], [False, True])),
            ([failed, app_packages.Result(False, "no wheels")], (False, ["Failed to build b"], [False, True])),
        ):
            succeeds, texts, only_wheels = expected
            with self.subTest(texts=texts), mock.patch.object(app_packages, "_run", side_effect=answers) as run:
                result = app_packages._install_newest(["uv", "pip", "install"], ["a"], {})
                self.assertEqual(result.ok, succeeds)
                for text in texts:
                    self.assertIn(text, result.output)
                commands = [call[0][0] for call in run.call_args_list]
                self.assertEqual(["--only-binary" in command for command in commands], only_wheels)
                self.assertEqual([command[-2:] for command in commands], [["--", "a"]] * len(commands))

    def test_without_a_build_nothing_can_be_installed(self):
        self.assertFalse(app_api.can_add_packages())
        self.assertEqual((app_api.added_packages_size(), app_api.delete_added_packages()), (0, ""))


class BuildParts(unittest.TestCase):
    def setUp(self):  # pyrefly: ignore[missing-override-decorator]
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def with_launcher(self, env: Dict[str, str]) -> Dict[str, str]:
        """The environment of a build's test, which has the launcher's modules like the program."""
        return {**os.environ, **env, "PYTHONPATH": env["PYTHONPATH"] + os.pathsep + str(DONT_CHANGE.parents[1])}

    def add(self, parts: build_parts.Parts, backend: str, *extra: str) -> Tuple[List[str], Dict[str, str]]:
        env: Dict[str, str] = {}
        return build_parts.add_to_build(parts, self.folder, sys.executable, backend, env, extra), env

    def test_program_names_become_file_names(self):
        self.assertEqual(build_parts.file_name("Bau Test ü"), "Bau Test ü")
        self.assertEqual(build_parts.file_name("A/B: test."), "A_B_ test")

    def test_the_exe_is_named_after_the_app(self):
        for backend, option in (("nuitka", "--output-filename=My App.exe"), ("pyinstaller", "--name=My App")):
            command = compilation.build_command("python", Path("main.py"), False, [], Path("out"), backend, "My App")
            self.assertIn(option, command)

    def test_nuitka_startup_exit_stops_before_main(self):
        code = (
            "import sys\nfrom types import SimpleNamespace\n"
            "def start():\n    raise SystemExit(0)\n"
            f"sys.modules[{build_code.PACKAGE!r}] = SimpleNamespace(start=start)\n"
            "try:\n"
            f"{textwrap.indent(build_code.NUITKA_START_CODE, '    ')}"
            "except BaseException:\n    pass\n"
            "raise RuntimeError('main ran')\n"
        )
        result = subprocess.run(  # noqa: S603 - fixed launcher hook and test fixture
            [sys.executable, "-B", "-c", code], capture_output=True, timeout=10, check=False
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))

    @unittest.skipUnless(os.name == "nt", "the splash is drawn with Windows")
    def test_the_splash_of_a_normal_start_becomes_a_picture(self):
        try:
            import tkinter

            tkinter.Tk().destroy()
        except Exception as error:
            self.skipTest(f"no Tk window: {error}")
        sizes = {"pyinstaller": (560, 300), "nuitka": (648, 388)}
        folders = {backend: self.folder / backend for backend in sizes}
        for folder in folders.values():
            folder.mkdir()
        parts = build_parts.Parts("App")
        with ThreadPoolExecutor() as pool:  # drawing one takes several seconds
            drawn = {name: pool.submit(build_parts._splash_options, parts, folders[name], name) for name in sizes}
        for backend, size in sizes.items():
            options = drawn[backend].result()
            with self.subTest(backend):
                self.assertTrue(options[0].startswith(build_parts.SPLASH_OPTIONS[backend]))
                picture = Path(options[0].split("=", 1)[1]).read_bytes()
                self.assertEqual(picture[:8], b"\x89PNG\r\n\x1a\n")
                self.assertEqual((int.from_bytes(picture[16:20], "big"), int.from_bytes(picture[20:24], "big")), size)
                hook = Path(folders[backend], "hooks", f"hook-{build_code.PACKAGE}.py")
                self.assertEqual(hook.is_file(), backend == "pyinstaller")
                if hook.is_file():
                    self.assertIn("pyapp_move_bar", hook.read_text(encoding="utf-8"))

    def test_a_splash_of_the_apps_own_replaces_it_and_still_closes(self):
        parts = build_parts.Parts("App", splash=True)
        with mock.patch.object(build_parts, "_splash_options") as draw:
            options, _ = self.add(parts, "pyinstaller", "--splash=own.png")
        draw.assert_not_called()
        self.assertIn("--hidden-import=pyi_splash", options)

    def test_only_a_single_file_without_console_shows_it(self):
        shown = SimpleNamespace(show_splash_screen_for_no_terminal_start=True)
        self.assertTrue(build_parts.splash_wanted(shown, "no_terminal"))
        self.assertFalse(build_parts.splash_wanted(shown, "terminal"))
        hidden = SimpleNamespace(show_splash_screen_for_no_terminal_start=False)
        self.assertFalse(build_parts.splash_wanted(hidden, "no_terminal"))

    @unittest.skipUnless(os.name == "nt", "Windows programs")
    def test_the_package_runs_without_the_launcher(self):
        entry = ("Logs", "folder", f"{build_jump_list.DATA_FOLDER}\\logs", "logs")
        settings = ("Open Settings", "editor", build_jump_list.SETTINGS_TARGET, "settings")
        wish = ("Request a feature", "url", f"https://example.com/?version={build_jump_list.SYSTEM}", "")
        licenses = ("Version and licenses", "folder", build_jump_list.LICENSES_TARGET, "")
        documents = self.folder / "OneDrive" / "Documents"
        data = documents / "My App"
        folder_setting = "{documents}/{program_name}"
        settings_seed = self.folder / "default_settings.py"
        settings_seed.write_text("answer = 42\n", encoding="utf-8")
        parts = build_parts.Parts(
            "My App",
            "1.0",
            [entry, settings, wish, licenses],
            logs=True,
            console=True,
            build="Nuitka, one folder",
            user_state_id="org.app",
            user_state_mode="prompt_installed",
            user_data_folder=folder_setting,
            user_settings_file=self.folder / "settings.py",
            user_settings_defaults=settings_seed,
        )
        options, env = self.add(parts, "pyinstaller")
        self.assertTrue(any("licenses.txt" in option for option in options))
        texts = (self.folder / "licenses.txt").read_text(encoding="utf-8")
        self.assertTrue(texts.startswith("My App 1.0 (Nuitka, one folder)\n"))
        code = (
            "import json, pyapp_build as p, pyapp_build.app_jump_list as menu\n"
            "from pathlib import Path\n"
            "from pyapp_build import app_logs\n"
            f"app_logs.documents_folder = lambda: Path({str(documents)!r})\n"
            "menu.start = lambda entries, icons, program: print(json.dumps(entries))\n"
            "p.start()\nimport settings\nassert settings.answer == 42\nprint(json.dumps(p.INFO))"
        )
        (self.folder / build_code.PACKAGE / "licenses.txt").write_text("texts", encoding="utf-8")
        # Fixed code in this interpreter.
        shown = subprocess.run(  # noqa: S603
            [sys.executable, "-c", code], env=self.with_launcher(env), capture_output=True, text=True, check=True
        )
        menu, info = shown.stdout.splitlines()
        # A file from an older version of the app gets what it does not name from the build.
        (data / "settings.py").write_text("own = 1\n", encoding="utf-8")
        older = code.replace("settings.answer == 42", "(settings.answer, settings.own) == (42, 1)")
        subprocess.run([sys.executable, "-c", older], env=self.with_launcher(env), capture_output=True, check=True)  # noqa: S603
        (data / "settings.py").write_bytes(settings_seed.read_bytes())
        logs, open_settings, filled, licenses_entry = json.loads(menu)
        metadata = json.loads(info)
        self.assertEqual(metadata["user_state_id"], "org.app")
        self.assertEqual(metadata["user_state_mode"], "prompt_installed")
        self.assertEqual(metadata["user_data_folder"], folder_setting)
        self.assertEqual((data / "settings.py").read_bytes(), settings_seed.read_bytes())
        self.assertEqual(logs, ["Logs", "folder", f"{data}\\logs", "logs"])
        self.assertEqual(open_settings, ["Open Settings", "editor", str(data / "settings.py"), "settings"])
        version = parse_qs(urlsplit(filled[2]).query)["version"][0]
        self.assertTrue(version.startswith("App: My App 1.0, Python: "))
        self.assertTrue(version.endswith("(Nuitka, one folder)"))
        self.assertEqual(licenses_entry[2], str(data / "licenses.txt"))
        self.assertEqual((data / "licenses.txt").read_text(encoding="utf-8"), "texts")
        self.assertTrue((data / "crash logs").is_dir(), "the logs started")

    def test_licenses_name_the_app_its_license_and_the_template(self):
        project = self.folder / "project"
        project.mkdir()
        parts = build_parts.Parts("App", "1.0", github_page="https://github.com/me/app", browser=True)
        placeholder = f"{build_parts.LICENSE_PLACEHOLDER}\n"
        notices = "# Notices\n\n<!-- For the\ndeveloper. -->\n\nIcons by Someone\n"
        (project / build_parts.THIRD_PARTY_NOTICES).write_text(notices, encoding="utf-8")
        with mock.patch.object(build_parts.paths, "SHORTCUT_OUTPUT_DIR", str(project)), mock.patch.object(
            build_parts, "_write_licenses", return_value=False
        ):
            for text, included in (("My own license", True), (placeholder, False)):
                (project / "LICENSE").write_text(text, encoding="utf-8")
                with self.subTest(included=included):
                    licenses = build_parts._licenses(parts, self.folder, sys.executable)
                    self.assertTrue(licenses.startswith("App 1.0\nhttps://github.com/me/app\n"))
                    self.assertEqual("License of App" in licenses, included)
                    self.assertEqual("My own license" in licenses, included)
                    self.assertIn("MIT License\n\nCopyright (c) 2026", licenses)
                    self.assertIn("The above copyright notice and this permission notice shall be included", licenses)
                    self.assertNotIn("The license above covers", licenses)
                    self.assertIn("Icons by Someone", licenses)
                    self.assertNotIn("developer.", licenses)
                    self.assertIn("xterm.js", licenses)
            private = build_parts._licenses(parts._replace(github_page="", browser=False), self.folder, sys.executable)
        self.assertNotIn("github.com", private)

    def test_a_console_build_knows_its_window_and_the_end_of_the_main_script(self):
        s = SimpleNamespace(
            program_name="App",
            app_version="1.2",
            terminal_text_color="A",
            show_program_name_banner=True,
            confirm_on_close="prompt",
            close_after_success=True,
            bring_to_front_after_failure=True,
            open_log_file_after_keyboard_interrupt=True,
            print_prefix="%H | ",
        )
        with contextlib.redirect_stdout(io.StringIO()) as warning:
            options = build_parts._options(s, True, "terminal")
        self.assertIn("confirm_on_close", warning.getvalue())
        console = options["console"]
        self.assertEqual((console["colors"], console["confirm_on_close"]), ("0A", "close"))
        self.assertEqual(console["below_banner"], "v1.2\n\n")
        self.assertTrue(console["banner"])
        end = options["end"]
        self.assertEqual(
            (end["success"], end["failure"], end["keyboard_interrupt"]), (["close"], ["to_front"], ["open_log"])
        )
        self.assertEqual(options["output"]["print_prefix"], "%H | ")
        self.assertEqual(build_parts._options(s, True, "browser")["console"]["confirm_on_close"], "prompt")
        self.assertEqual(build_parts._options(s, True)["end"]["failure"], [])
        self.add(build_parts.Parts("App", console=True, options=options), "pyinstaller")
        self.assertTrue((self.folder / "outcome-failure.ico").is_file())
        (script,) = build_parts.end_scripts(self.folder, "pyinstaller")
        compile(Path(script).read_text(encoding="utf-8"), script, "exec")
        self.assertEqual(build_parts.end_scripts(self.folder, "nuitka"), [])
        self.assertIn(repr("\n" + build_code.END_CODE), build_code.NUITKA_PLUGIN)

    def test_license_copy_is_only_needed_for_a_taskbar_entry(self):
        for has_entry in (True, False):
            with self.subTest(has_entry=has_entry), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                data = root / "data"
                bundled = root / build_code.PACKAGE / "licenses.txt"
                entries = [("Licenses", "folder", build_jump_list.LICENSES_TARGET, "")] if has_entry else []
                parts = build_parts.Parts(
                    "App", entries=entries, user_state_mode="installed", user_data_folder=str(data)
                )
                env: Dict[str, str] = {}
                options = build_parts.add_to_build(parts, root, sys.executable, "pyinstaller", env, [])
                self.assertTrue(any("licenses.txt" in option for option in options))
                bundled.write_text("bundled notices", encoding="utf-8")
                code = (
                    "import json, pyapp_build as p, pyapp_build.app_jump_list as menu\n"
                    "menu.start = lambda entries, icons, program: print(json.dumps(entries))\n"
                    "p.start()"
                )
                shown = subprocess.run(  # noqa: S603
                    [sys.executable, "-c", code],
                    env=self.with_launcher(env),
                    capture_output=True,
                    text=True,
                    check=True,
                )
                actual = json.loads(shown.stdout or "null")
                self.assertEqual(
                    actual, [["Licenses", "folder", str(data / "licenses.txt"), ""]] if has_entry else None
                )
                self.assertEqual((data / "licenses.txt").exists(), has_entry)

    def test_the_settings_decide_what_a_build_gets(self):
        values: Dict[str, object] = {
            "program_name": "App",
            "app_version": "1.2",
            "github_repository": "me/app",
            "check_for_app_updates": True,
            "taskbar_jump_list": {"project_folder": "on"},
            "show_splash_screen_for_no_terminal_start": True,
        }
        parts = build_parts.parts_for(SimpleNamespace(**values), "no_terminal")
        self.assertEqual((parts.splash, parts.update_repository), (True, "me/app"))
        self.assertIn("github.com/me/app/issues/new?template=bug.yml", parts.report_url)
        self.assertEqual(parts.entries[0][0], "Open app folder")
        self.assertEqual(parts.build, "single file, no console")
        self.assertEqual([entry[0] for entry in parts.entries][-2:], ["GitHub page", "Version 1.2 and licenses"])
        self.assertEqual((parts.github_page, parts.help_url), ("https://github.com/me/app", ""))
        console = build_parts.parts_for(SimpleNamespace(**values), "terminal")
        self.assertEqual((console.splash, console.update_repository), (False, ""))
        self.assertTrue(parts.update_hint)
        values["taskbar_jump_list"] = {"check_for_updates": "on"}
        asked = build_parts.parts_for(SimpleNamespace(**values), "terminal", preset="fast")
        self.assertEqual((asked.update_repository, asked.update_hint, asked.preset), ("me/app", False, "fast"))
        values["github_repository"] = ""  # one found through the git remote may be private
        unnamed = build_parts.parts_for(SimpleNamespace(**values), "no_terminal")
        self.assertEqual((unnamed.update_repository, unnamed.report_url, unnamed.github_page), ("", "", ""))

    @unittest.skipUnless(os.name == "nt", "Windows paths")
    def test_the_settings_for_a_running_and_ending_program_are_built_in(self):
        sound = self.folder / "done.wav"
        sound.write_bytes(b"RIFF")
        s = SimpleNamespace(
            program_name="App",
            restart_after_crash=2,
            log_path="C:\\old\\run %Y.txt",
            play_sound_after_success=True,
            sound_after_success=str(sound),
            play_sound_after_failure=True,
            sound_after_failure=r"%WINDIR%\Media\notify.wav",
            windows_notification_on_failure=True,
            windows_notification_message_on_failure="{message}",
        )
        parts = build_parts.Parts("App", options=build_parts._options(s, True))
        options, data = build_parts._bundled_options(parts, self.folder)
        self.assertEqual(options["log_file_names"], ("run %Y.txt", app_logs.CRASH_LOG_NAME))
        self.assertEqual((options["end"]["success"], options["end"]["failure"]), (["sound"], ["sound", "notify"]))
        self.assertEqual(options["end"]["sounds"]["success"], "sound-success.wav")
        self.assertEqual(options["end"]["sounds"]["failure"].lower(), r"%windir%\media\notify.wav")
        self.assertEqual([path.name for path in data], ["sound-success.wav"])
        self.assertIsNone(options["console"])
        self.add(parts._replace(update_repository="me/app", update_hint=True, preset="fast"), "nuitka")
        code = (self.folder / build_code.PACKAGE / "__init__.py").read_text(encoding="utf-8")
        self.assertIn("preset='fast'", code)
        compile(code, "package", "exec")
        self.assertIn("'restart_after_crash': 2", code)

    def test_the_files_details_name_the_app_and_its_version(self):
        parts = build_parts.Parts("My App", "v1.2.3rc1", copyright="Copyright (c) 2026 Me")
        options, _ = self.add(parts, "pyinstaller")
        (option,) = [item for item in options if item.startswith("--version-file=")]
        text = Path(option.split("=", 1)[1]).read_text(encoding="utf-8")
        compile(text, "version", "eval")
        for expected in ("filevers=(1, 2, 3, 0)", "'My App'", "'v1.2.3rc1'", "'Copyright (c) 2026 Me'"):
            self.assertIn(expected, text)
        options = build_parts._details_options(parts, self.folder, "nuitka", [])
        self.assertIn("--file-version=1.2.3.0", options)
        # Nuitka needs a version for them, and the app's own options win.
        self.assertEqual(build_parts._details_options(build_parts.Parts("App"), self.folder, "nuitka", []), [])
        self.assertEqual(build_parts._details_options(parts, self.folder, "nuitka", ["--product-name=x"]), [])

    def test_relative_pictures_start_at_the_code_folder_like_the_data_files(self):
        settings = self.folder / "settings.json"
        settings.write_text(json.dumps({"extra_args": ["--splash=own.png"]}), encoding="utf-8")
        build = compile_presets.load_options("pyinstaller-exe", None, None, settings)
        self.assertIn(f"--splash={Path(compilation.paths.PYTHON_SCRIPTS_DIR) / 'own.png'}", build.extra_args)

    def test_the_logs_setting(self):
        settings = self.folder / "settings.json"
        for content, expected in (("{}", True), ('{"logs": false}', False)):
            settings.write_text(content, encoding="utf-8")
            self.assertIs(compile_presets.load_options("nuitka-exe", None, None, settings).logs, expected)
        settings.write_text('{"logs": "yes"}', encoding="utf-8")
        with self.assertRaisesRegex(compilation.SetupError, "logs"):
            compile_presets.load_options("nuitka-exe", None, None, settings)

    @unittest.skipUnless(os.name == "nt", "Windows programs")
    def test_the_start_test_notices_a_broken_program(self):
        def start(code: str, seconds: float = 20) -> None:
            real = subprocess.Popen

            def popen(_command: List[str], **options: Any) -> subprocess.Popen[bytes]:
                # Fixed code in this interpreter.
                return real([sys.executable, "-c", code], **options)

            with mock.patch.object(compilation.subprocess, "Popen", popen), contextlib.redirect_stdout(io.StringIO()):
                compilation.start_test(
                    portable / "App.exe", "App", seconds, backend="pyinstaller", user_data_folder=str(self.folder)
                )

        portable = self.folder / "portable"

        start("pass")
        start("input()", seconds=1)  # still running: waits for input
        with self.assertRaisesRegex(compilation.SetupError, "exit code 3"):
            start("raise SystemExit(3)")
        report = self.folder / "crash logs" / "crash_log_x.txt"
        report.parent.mkdir()
        code = f"import time; open({str(report)!r}, 'w').write('ValueError: wrong'); time.sleep(60)"
        with self.assertRaisesRegex(compilation.SetupError, "ValueError: wrong"):
            start(code)
        # The log exists before its text: as when the PC is busy.
        report.unlink()
        code = f"import time; f = open({str(report)!r}, 'w'); time.sleep(1); f.write('ValueError: late'); f.close(); time.sleep(60)"
        with self.assertRaisesRegex(compilation.SetupError, "ValueError: late"):
            start(code)
        # Portable data is beside the program. The file with the variables is not the report.
        report = portable / "crash logs" / "crash_log_y.txt"
        report.parent.mkdir(parents=True)
        values = report.with_name("crash_log_y_variables.txt")
        code = (
            f"open({str(values)!r}, 'w').write('x = 1'); "
            f"open({str(report)!r}, 'w').write(\"ModuleNotFoundError: No module named 'not_there'\")"
        )
        with self.assertRaisesRegex(compilation.SetupError, "(?s)No module named 'not_there'.*not in your code"):
            start(code)

    def test_license_texts_of_the_packages_are_complete(self):
        packages = self.folder / "packages"
        for name, license_name, text in (("Own", "MIT", "Own text"), ("Qt_like", "LGPL-3.0-only", "")):
            info = packages / f"{name}-1.0.dist-info"
            info.mkdir(parents=True)
            (info / "METADATA").write_text(f"Metadata-Version: 2.4\nName: {name}\nVersion: 1.0\n"
                                           f"License-Expression: {license_name}\n", encoding="utf-8")  # fmt: skip
            files = f"{info.name}/METADATA,,\n"
            if text:
                (info / "LICENSE").write_text(text, encoding="utf-8")
                files += f"{info.name}/LICENSE,,\n"
            (info / "RECORD").write_text(files, encoding="utf-8")
        found = license_texts.metadata.distributions(path=[str(packages)])
        with mock.patch.object(license_texts.metadata, "distributions", return_value=found):
            result, lgpl, gpl = license_texts.collect(Path(compilation.paths.DATA_DIR) / "licenses")
        self.assertEqual((lgpl, gpl), (["Qt_like 1.0"], []))
        self.assertIn("Own 1.0", result)
        self.assertIn("Own text", result)
        # It only names the LGPL, and the LGPL refers to the GPL.
        self.assertIn("GNU LESSER GENERAL PUBLIC LICENSE", result)
        self.assertIn("GNU GENERAL PUBLIC LICENSE", result)

    def test_licenses_are_beside_the_program_only_without_a_menu_entry(self):
        (self.folder / "licenses.txt").write_text("texts", encoding="utf-8")
        target = self.folder / "output"
        target.mkdir()
        entry = ("Licenses", "folder", build_jump_list.LICENSES_TARGET, "")
        self.assertIsNone(build_parts.licenses_to_share(build_parts.Parts("App", entries=[entry]), self.folder, target))
        self.assertEqual(list(target.iterdir()), [])
        shared = build_parts.licenses_to_share(build_parts.Parts("App"), self.folder, target)
        self.assertEqual(shared, target / "licenses.txt")
        self.assertEqual((target / "licenses.txt").read_text(encoding="utf-8"), "texts")

    def test_the_least_strict_license_to_choose_counts(self):
        for declared, expected in (
            ("LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only", "LGPL"),  # PySide6
            ("GPL-3.0-only", "GPL"),  # PyQt6
            ("Dual Licensed - GNU AFFERO GPL 3.0 or Artifex Commercial License", "GPL"),  # PyMuPDF
            ("GPLv2-or-later with a special exception which allows to use it", ""),  # PyInstaller
            ("GPLv2 or later", "GPL"),
            ("MIT OR GPL-2.0-or-later", ""),
            ("MIT/GPL", ""),
            ("BSD-3-Clause AND LGPL-2.1-or-later", "LGPL"),
            ("License :: OSI Approved :: GNU Library or Lesser General Public License (LGPL)", "LGPL"),
            ("License :: OSI Approved :: GNU General Public License v3 (GPLv3)", "GPL"),
            ("License :: OSI Approved :: Apache Software License; License :: OSI Approved :: GPLv2", ""),
            ("GNU Library General Public License v2", "LGPL"),  # the old name of the LGPL
            ("(MIT OR GPL-3.0-only) AND LGPL-2.1-only", "LGPL"),
            ("MIT OR (GPL-3.0-only AND LGPL-2.1-only)", ""),
            ("MIT AND (LGPL-2.1-only OR GPL-3.0-only)", "LGPL"),
            ("MIT AND GPL-3.0-only", "GPL"),
            ("Dual license (MIT or GPL)", ""),
            ("GPL and a linking exception", ""),
            ("LGPL with exceptions", "LGPL"),  # psycopg2
            ("LGPL-2.0-or-later WITH WxWindows-exception-3.1", ""),
            ("LicenseRef-Commercial", ""),
            ("MIT", ""),
            ("", ""),
        ):
            with self.subTest(declared):
                self.assertEqual(license_texts.copyleft(declared), expected)

    def test_lgpl_libraries_are_named_and_gpl_packages_warned_about(self):
        packages = self.folder / "packages"
        lgpl = "\n   GNU LESSER GENERAL PUBLIC LICENSE\n   Version 2.1\n"
        links = "Project-URL: Homepage, https://qt.example\nProject-URL: Source, https://qt.example/source\n"
        for name, metadata, text in (
            ("Qt_like", f"License-Expression: LGPL-3.0-only OR GPL-3.0-only\n{links}", ""),
            ("Video", "License: Apache 2.0\nHome-page: https://video.example\n", lgpl),
            ("Strict", "License-Expression: GPL-3.0-only\n", ""),
            ("pylint", "License-Expression: GPL-2.0-or-later\n", ""),
        ):
            info = packages / f"{name}-1.0.dist-info"
            info.mkdir(parents=True)
            head = f"Metadata-Version: 2.4\nName: {name}\nVersion: 1.0\n"
            (info / "METADATA").write_text(head + metadata, encoding="utf-8")
            (info / "LICENSE").write_text(text, encoding="utf-8")
            (info / "RECORD").write_text(f"{info.name}/METADATA,,\n{info.name}/LICENSE,,\n", encoding="utf-8")
        found = list(license_texts.metadata.distributions(path=[str(packages)]))
        target = self.folder / "licenses.txt"

        def worker(command: List[str], **_: object) -> SimpleNamespace:
            output = io.StringIO()
            with mock.patch.object(
                license_texts.metadata, "distributions", return_value=found
            ), contextlib.redirect_stdout(output):
                license_texts.main(command[4:])
            return SimpleNamespace(returncode=0, stdout=output.getvalue(), stderr="")

        for source, instruction in (
            ("https://github.com/me/app", "build it again: https://github.com/me/app"),
            ("", "Ask the author"),
        ):
            with self.subTest(source=source), mock.patch.object(
                build_parts.subprocess, "run", side_effect=worker
            ), mock.patch.object(build_parts, "print_info") as info_lines, mock.patch.object(
                build_parts, "print_warn"
            ) as warnings:
                self.assertTrue(build_parts._write_licenses(target, sys.executable, source))
                text = target.read_text(encoding="utf-8")
                self.assertIn("- Qt_like 1.0: https://qt.example/source\n", text)
                self.assertIn("- Video 1.0 (parts of it): https://video.example\n", text)
                self.assertIn(instruction, text)
                shown = "\n".join(call.args[0] for call in info_lines.call_args_list)
                self.assertIn("With LGPL code: Qt_like 1.0, Video 1.0.", shown)
                self.assertEqual("set github_repository" in shown, not source)
                warnings.assert_called_once()
                warning = warnings.call_args.args[0]
                self.assertIn("Strict 1.0", warning)
                self.assertNotIn("pylint", warning)


if __name__ == "__main__":
    unittest.main()
