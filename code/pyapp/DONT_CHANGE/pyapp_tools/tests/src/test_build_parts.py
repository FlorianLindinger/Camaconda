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
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple, cast
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from project_location import DONT_CHANGE

# isort: split

from pyapp.DONT_CHANGE import app_api
from pyapp.DONT_CHANGE.pyapp_tools.src import _ui
from pyapp.DONT_CHANGE.scripts.dev_tools import build_jump_list, build_parts, compilation, license_texts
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
app_logs._show_message = lambda app, text, path, details: Path({root!r}, "message.txt").write_text(
    f"{{text}}|{{path}}|{{details}}", "utf-8")
sys.stdout = sys.stderr = None
app_logs.start("My App", {root!r}, "1.2")
{body}
"""


@unittest.skipUnless(os.name == "nt", "Windows programs")
class ProgramLogs(unittest.TestCase):
    def setUp(self):  # pyrefly: ignore[missing-override-decorator]
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def run_program(self, body: str) -> subprocess.CompletedProcess[str]:
        script = self.root / "program.py"
        folder = str(DONT_CHANGE / "scripts" / "standalone")
        script.write_text(WINDOWLESS.format(folder=folder, root=str(self.root), body=body), encoding="utf-8")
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
        with mock.patch.object(app_logs, "_ask", side_effect=[0, 1, None]) as ask, mock.patch.object(
            os, "startfile"
        ) as opened, mock.patch.object(app_logs.webbrowser, "open") as reported:
            app_logs._show_message(app, "It crashed.", self.root, "ValueError: wrong")
        self.assertEqual(ask.call_args.args[2], ["Open the crash log", "Report the problem ..."])
        opened.assert_called_once_with(self.root)
        reported.assert_called_once()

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
            app_update_hint, "_newest_release", return_value=(newest, "https://example.com")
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

    def test_problems_show_nothing(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(
            app_update_hint, "_newest_release", side_effect=OSError("offline")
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

    def test_without_a_build_nothing_can_be_installed(self):
        self.assertFalse(app_api.can_add_packages())
        self.assertEqual((app_api.added_packages_size(), app_api.delete_added_packages()), (0, ""))


class BuildParts(unittest.TestCase):
    def setUp(self):  # pyrefly: ignore[missing-override-decorator]
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def add(self, parts: build_parts.Parts, backend: str, *extra: str) -> Tuple[List[str], Dict[str, str]]:
        env: Dict[str, str] = {}
        return build_parts.add_to_build(parts, self.folder, sys.executable, backend, "onefile", env, extra), env

    def test_program_names_become_file_names(self):
        self.assertEqual(build_parts.file_name("Bau Test ü"), "Bau Test ü")
        self.assertEqual(build_parts.file_name("A/B: test."), "A_B_ test")

    def test_the_exe_is_named_after_the_app(self):
        for backend, option in (("nuitka", "--output-filename=My App.exe"), ("pyinstaller", "--name=My App")):
            command = compilation.build_command(
                "python", Path("main.py"), "onefile", False, [], Path("out"), backend, "My App"
            )
            self.assertIn(option, command)

    @unittest.skipUnless(os.name == "nt", "the splash is drawn with Windows")
    def test_the_splash_of_a_normal_start_becomes_a_picture(self):
        try:
            import tkinter

            tkinter.Tk().destroy()
        except Exception as error:
            self.skipTest(f"no Tk window: {error}")
        for backend, size in (("pyinstaller", (560, 300)), ("nuitka", (648, 388))):
            with self.subTest(backend), tempfile.TemporaryDirectory() as folder:
                options = build_parts._splash_options(build_parts.Parts("App"), Path(folder), backend)
                self.assertTrue(options[0].startswith(build_parts.SPLASH_OPTIONS[backend]))
                picture = Path(options[0].split("=", 1)[1]).read_bytes()
                self.assertEqual(picture[:8], b"\x89PNG\r\n\x1a\n")
                self.assertEqual((int.from_bytes(picture[16:20], "big"), int.from_bytes(picture[20:24], "big")), size)
                hook = Path(folder, "hooks", f"hook-{build_parts.PACKAGE}.py")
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
        self.assertTrue(build_parts.splash_wanted(shown, "onefile", "no_terminal"))
        self.assertFalse(build_parts.splash_wanted(shown, "standalone", "no_terminal"))
        self.assertFalse(build_parts.splash_wanted(shown, "onefile", "terminal"))
        hidden = SimpleNamespace(show_splash_screen_for_no_terminal_start=False)
        self.assertFalse(build_parts.splash_wanted(hidden, "onefile", "no_terminal"))

    @unittest.skipUnless(os.name == "nt", "Windows programs")
    def test_the_package_runs_without_the_launcher(self):
        entry = ("Logs", "folder", f"{build_parts.DATA_FOLDER}\\logs", "logs")
        wish = ("Request a feature", "url", f"https://example.com/?version={build_jump_list.SYSTEM}", "")
        parts = build_parts.Parts("My App", "1.0", [entry, wish], logs=True, console=True, build="Nuitka, one folder")
        options, env = self.add(parts, "pyinstaller")
        self.assertTrue(any("licenses.txt" in option for option in options))
        texts = (self.folder / "licenses.txt").read_text(encoding="utf-8")
        self.assertTrue(texts.startswith("My App 1.0 (Nuitka, one folder)\n"))
        data = self.folder / "data"
        data.mkdir()
        code = (
            f"import json, pyapp_build as p, pyapp_build.app_logs as logs, pyapp_build.app_jump_list as menu\n"
            f"from pathlib import Path\n"
            f"logs.data_folder = lambda name: Path({str(data)!r})\n"
            f"menu.start = lambda entries, icons: print(json.dumps(entries))\n"
            f"p.start()"
        )
        (self.folder / build_parts.PACKAGE / "licenses.txt").write_text("texts", encoding="utf-8")
        # Fixed code in this interpreter.
        shown = subprocess.run(  # noqa: S603
            [sys.executable, "-c", code], env={**os.environ, **env}, capture_output=True, text=True, check=True
        )
        logs, filled = json.loads(shown.stdout)
        self.assertEqual(logs, ["Logs", "folder", f"{data}\\logs", "logs"])
        version = parse_qs(urlsplit(filled[2]).query)["version"][0]
        self.assertTrue(version.startswith("App: My App 1.0, Python: "))
        self.assertTrue(version.endswith("(Nuitka, one folder)"))
        self.assertEqual((data / "licenses.txt").read_text(encoding="utf-8"), "texts")
        self.assertTrue((data / "crash logs").is_dir(), "the logs started")

    def test_the_settings_decide_what_a_build_gets(self):
        values: Dict[str, object] = {
            "program_name": "App",
            "app_version": "1.2",
            "github_repository": "me/app",
            "check_for_app_updates": True,
            "taskbar_jump_list": {"project_folder": "on"},
            "show_splash_screen_for_no_terminal_start": True,
        }
        parts = build_parts.parts_for(SimpleNamespace(**values), "onefile", "no_terminal")
        self.assertEqual((parts.splash, parts.update_repository), (True, "me/app"))
        self.assertIn("github.com/me/app/issues/new?template=bug.yml", parts.report_url)
        self.assertEqual(parts.build, "single file, no console")
        self.assertEqual([entry[0] for entry in parts.entries][-2:], ["GitHub page", "Version 1.2 and licenses"])
        self.assertEqual((parts.github_page, parts.help_url), ("https://github.com/me/app", ""))
        console = build_parts.parts_for(SimpleNamespace(**values), "onefile", "terminal")
        self.assertEqual((console.splash, console.update_repository), (False, ""))
        values["github_repository"] = ""  # one found through the git remote may be private
        unnamed = build_parts.parts_for(SimpleNamespace(**values), "onefile", "no_terminal")
        self.assertEqual((unnamed.update_repository, unnamed.report_url, unnamed.github_page), ("", "", ""))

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
        build = compilation.load_options("pyinstaller-exe", None, None, settings)
        self.assertIn(f"--splash={Path(compilation.paths.PYTHON_SCRIPTS_DIR) / 'own.png'}", build.extra_args)

    def test_the_logs_setting(self):
        settings = self.folder / "settings.json"
        for content, expected in (("{}", True), ('{"logs": false}', False)):
            settings.write_text(content, encoding="utf-8")
            self.assertIs(compilation.load_options("nuitka-folder", None, None, settings).logs, expected)
        settings.write_text('{"logs": "yes"}', encoding="utf-8")
        with self.assertRaisesRegex(compilation.SetupError, "logs"):
            compilation.load_options("nuitka-folder", None, None, settings)

    @unittest.skipUnless(os.name == "nt", "Windows programs")
    def test_the_start_test_notices_a_broken_program(self):
        def start(code: str, seconds: float = 20) -> None:
            real = subprocess.Popen

            def popen(_command: List[str], **options: Any) -> subprocess.Popen[bytes]:
                # Fixed code in this interpreter.
                return real([sys.executable, "-c", code], **options)

            with mock.patch.object(compilation, "data_folder", return_value=self.folder), mock.patch.object(
                compilation.subprocess, "Popen", popen
            ), contextlib.redirect_stdout(io.StringIO()):
                compilation.start_test(Path("App.exe"), "App", seconds)

        start("pass")
        start("input()", seconds=1)  # still running: waits for input
        with self.assertRaisesRegex(compilation.SetupError, "exit code 3"):
            start("raise SystemExit(3)")
        report = self.folder / "crash logs" / "crash_log_x.txt"
        report.parent.mkdir()
        code = f"import time; open({str(report)!r}, 'w').write('ValueError: wrong'); time.sleep(60)"
        with self.assertRaisesRegex(compilation.SetupError, "ValueError: wrong"):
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
            result = license_texts.collect(Path(compilation.paths.DATA_DIR) / "licenses")
        self.assertIn("Own 1.0", result)
        self.assertIn("Own text", result)
        # It only names the LGPL, and the LGPL refers to the GPL.
        self.assertIn("GNU LESSER GENERAL PUBLIC LICENSE", result)
        self.assertIn("GNU GENERAL PUBLIC LICENSE", result)


if __name__ == "__main__":
    unittest.main()
