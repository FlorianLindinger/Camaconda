"""Developer settings that a compiled app applies itself (scripts/compiled/extras.py)."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from types import TracebackType
from typing import Any, Dict, List, Optional, Tuple
from unittest import mock

import project_location

# isort: split

from pyapp.DONT_CHANGE.scripts.app_api import app_api_support
from pyapp.DONT_CHANGE.scripts.compiled import console, extras, lifecycle, update
from pyapp.DONT_CHANGE.scripts.standalone import app_update_hint, text_dialog


@unittest.skipUnless(os.name == "nt", "compiled Windows apps")
class CompiledExtrasTests(unittest.TestCase):
    def setUp(self):  # pyrefly: ignore[missing-override-decorator]
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_the_sign_in_entry_follows_the_program_and_spares_others(self):
        import winreg

        key = rf"Software\PyApp-Template-tests\{uuid.uuid4().hex}"
        self.addCleanup(winreg.DeleteKey, winreg.HKEY_CURRENT_USER, key)
        winreg.CreateKey(winreg.HKEY_CURRENT_USER, key).Close()

        def value() -> str:
            with contextlib.suppress(FileNotFoundError), winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as opened:
                return winreg.QueryValueEx(opened, "App")[0]
            return ""

        old, new = Path("C:/old/app.exe"), Path("C:/new/app.exe")
        with mock.patch.object(extras, "RUN_KEY", key), mock.patch.dict(os.environ):
            for test_start, program, enabled, expected in (
                ("1", old, True, ""),
                ("", old, True, f'"{old}"'),
                ("", new, False, f'"{old}"'),
                ("", new, True, f'"{new}"'),
                ("", new, False, ""),
            ):
                os.environ[extras.TEST_START] = test_start
                extras.start_with_windows(program, "App", enabled)
                self.assertEqual(value(), expected)

    def test_menu_icons_stay_and_change_their_folder_with_their_content(self):
        source, target = self.folder / "unpacked", self.folder / "icons"
        source.mkdir()
        (source / "app.ico").write_bytes(b"app")
        (source / "menu-stop.ico").write_bytes(b"one")
        first = extras.install_menu_icons(source, target)
        self.assertEqual([path.name for path in first.iterdir()], ["stop.ico"])
        self.assertEqual(extras.install_menu_icons(source, target), first)
        (source / "menu-stop.ico").write_bytes(b"two")
        second = extras.install_menu_icons(source, target)
        self.assertNotEqual(first, second)
        self.assertEqual(list(target.iterdir()), [second])

    def test_a_menu_request_reaches_every_running_copy_once(self):
        calls: List[str] = []
        done = [threading.Event(), threading.Event()]
        requests = [extras.MenuRequests(self.folder) for _ in done]
        requests[0].path("stop").write_text("from an earlier run", encoding="utf-8")
        with mock.patch.object(extras, "_POLL_SECONDS", 0.01):
            for copy, event in zip(requests, done):
                copy.watch({"stop": lambda event=event: (calls.append("stop"), event.set())})
            threading.Event().wait(0.1)
            self.assertEqual(calls, [])
            requests[0].path("stop").write_text("now", encoding="utf-8")
            self.assertTrue(all(event.wait(5) for event in done))
            threading.Event().wait(0.1)
        self.assertEqual(calls, ["stop", "stop"])

    def test_the_last_on_top_choice_counts(self):
        state = self.folder / "on_top.json"
        self.assertTrue(extras.remembered_on_top(state, True))
        for text, expected in (('{"windows": false}', False), ("[]", True), ("broken", True)):
            state.write_text(text, encoding="utf-8")
            self.assertIs(extras.remembered_on_top(state, True), expected)

    def end(self, **options: Any) -> extras.EndActions:
        values: Dict[str, Any] = {
            "success": [],
            "failure": [],
            "keyboard_interrupt": [],
            "sounds": {},
            "texts": {},
            "logs": True,
        }
        values.update(options)
        with mock.patch.object(sys, "excepthook", sys.excepthook), mock.patch.object(
            sys, "exit", sys.exit
        ), mock.patch.object(extras.atexit, "register"):
            return extras.EndActions(
                "App", values, self.folder, str(self.folder / "stop-requested"), lambda: str(self.folder / "log.txt")
            )

    def test_end_actions_follow_the_outcome(self):
        (self.folder / "log.txt").touch()
        actions = {"success": ["open_log"], "failure": ["sound"], "sounds": {"failure": "sound-failure.wav"}}
        cases = (("end of the script", "end", "open"), ("sys.exit()", 0, "open"), ("sys.exit(2)", 2, "sound"))
        for title, status, expected in cases:
            end = self.end(**actions)
            with self.subTest(title), mock.patch.object(extras.os, "startfile") as opened, mock.patch.object(
                end, "_play"
            ) as play:
                if status == "end":
                    end.main_finished()
                else:
                    self.assertRaises(SystemExit, end._watched_exit, status)
                end.finish()
                end.finish()
                self.assertEqual((opened.call_count, play.call_count), (1, 0) if expected == "open" else (0, 1))
        end = self.end(**actions)
        (self.folder / "stop-requested").touch()
        with mock.patch.object(extras.os, "startfile") as opened:
            end.finish()
        opened.assert_not_called()

    def test_an_interrupted_or_incomplete_program_is_not_restarted(self):
        run = self.folder / "run"
        run.mkdir()
        for error, restarts in ((KeyboardInterrupt(), False), (ModuleNotFoundError("x"), False), (ValueError(), True)):
            (run / "no-restart").unlink(missing_ok=True)
            end = self.end()
            end._previous_hook = mock.Mock()
            with self.subTest(error=error), mock.patch.object(lifecycle, "_supervised_run", run), mock.patch.object(
                lifecycle, "_restarts_left", 1
            ):
                end._hook(type(error), error, _raise_in_main_script(error))
                self.assertIs(lifecycle.will_restart(), restarts)

    def test_a_system_exit_is_judged_by_its_exit_code_in_another_process(self):
        end = self.end(success=["open_log"], failure=["sound"])
        end.program = self.folder / "app.exe"
        with mock.patch.object(lifecycle, "watch_exit_code") as watch, mock.patch.object(end, "_play") as play:
            end.finish()  # neither the end of the script nor sys.exit() nor an error
            end.finish()
        play.assert_not_called()
        self.assertEqual(watch.call_count, 1)
        for code, expected in ((0, "success"), (1, "failure")):
            second = self.end(success=["notify"], failure=["notify"])
            with self.subTest(code=code), mock.patch.object(second, "_notify") as notify:
                second.finish_with(code, False)
                self.assertEqual(notify.call_args.args[0], expected)
                self.assertEqual(second.exit_code, code)
        caught = self.end(failure=["sound"])
        self.assertRaises(SystemExit, caught._watched_exit, 1)
        caught.main_finished()  # the app caught it and went on to its end
        with mock.patch.object(caught, "_play") as play:
            caught.finish()
        play.assert_not_called()

    def test_another_process_sees_the_exit_code(self):
        code = (
            "import os, sys\nfrom pathlib import Path\n"
            "from pyapp.DONT_CHANGE.scripts.compiled import lifecycle\n"
            "if lifecycle.EXIT_WATCH in os.environ:\n"
            "    request, code = lifecycle.exit_code_to_act_on()\n"
            "    Path(request['log']).write_text(str(code)); os._exit(0)\n"
            "lifecycle.watch_exit_code(Path(os.environ['PROBE']), {'log': sys.argv[1]}, False)\n"
            "raise SystemExit(7)\n"
        )
        script, probe, found = self.folder / "probe.py", self.folder / "probe.cmd", self.folder / "code.txt"
        script.write_text(code, encoding="utf-8")
        probe.write_text(f'@"{sys.executable}" "{script}"\n', encoding="utf-8")
        env = {**os.environ, "PROBE": str(probe), "PYTHONPATH": str(project_location.DONT_CHANGE.parents[1])}
        ended = subprocess.run([sys.executable, str(script), str(found)], env=env, check=False)  # noqa: S603
        self.assertEqual(ended.returncode, 7)
        deadline = time.monotonic() + 30
        while not (found.is_file() and found.read_text()) and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertEqual(found.read_text(), "7")

    def test_a_run_over_its_time_limit_is_a_failure(self):
        request = self.folder / "stop-requested"
        end = self.end(success=["open_log"], failure=["sound"])
        with mock.patch.object(end, "_play") as play, contextlib.redirect_stderr(io.StringIO()) as printed:
            self.assertTrue(end.timed_out(5))
            request.touch()  # how the program is asked to close
            end._hook(KeyboardInterrupt, KeyboardInterrupt(), _raise_in_main_script(KeyboardInterrupt()))
            end.main_finished()
            self.assertTrue(end.finish())
            self.assertFalse(end.finish())
            self.assertFalse(end.timed_out(5), "the program is ending already")
        play.assert_called_once()
        self.assertIn("longer than execution_timeout_seconds (5 s)", printed.getvalue())

    def test_a_program_that_ignores_its_time_limit_is_ended(self):
        for ends_itself in (False, True):
            done = threading.Event()
            with self.subTest(ends_itself=ends_itself), mock.patch(
                "pyapp.DONT_CHANGE.scripts.runtime_state.ShutdownWait"
            ) as wait, mock.patch("pyapp.DONT_CHANGE.scripts.standalone.processes.terminate_tree") as terminate:
                wait.return_value.waiting.return_value = False

                def finish(ends_itself: bool = ends_itself, done: threading.Event = done) -> bool:
                    threading.Timer(0.2, done.set).start()
                    return not ends_itself

                lifecycle.limit_run_time(0.01, str(self.folder / "x"), 1, lambda _: True, finish)
                self.assertTrue(done.wait(10))
                self.assertEqual(terminate.call_count, 0 if ends_itself else 1)

    def test_an_own_window_stays_open_unless_the_outcome_closes_it(self):
        cases: List[Tuple[str, Dict[str, List[str]], bool, bool]] = [
            ("success", {"success": ["close"]}, False, False),
            ("success", {}, False, True),
            ("failure", {"failure": ["to_front"]}, False, True),
            ("failure", {}, True, False),
            ("keyboard_interrupt", {}, False, True),
            ("keyboard_interrupt", {"keyboard_interrupt": ["close"]}, False, False),
        ]
        for outcome, actions, restarts, stays in cases:
            end = self.end(**actions)
            end.window = window = mock.Mock()
            with self.subTest(outcome=outcome, actions=actions, restarts=restarts), mock.patch.object(
                lifecycle, "will_restart", return_value=restarts
            ), mock.patch.object(lifecycle, "release_instance"):
                if outcome == "failure":
                    self.assertRaises(SystemExit, end._watched_exit, 1)
                elif outcome == "keyboard_interrupt":
                    end._previous_hook = mock.Mock()
                    end._hook(KeyboardInterrupt, KeyboardInterrupt(), _raise_in_main_script(KeyboardInterrupt()))
                else:
                    end.main_finished()
                end.finish()
                self.assertEqual(window.show_end.call_args.args[0], outcome)
                codes = {"success": 0, "failure": 1, "keyboard_interrupt": None}
                self.assertEqual(window.show_end.call_args.args[4], codes[outcome])
                self.assertEqual(window.wait.call_count, int(stays))

    def test_prefixes_reach_the_log_and_the_console(self):
        options = dict.fromkeys(("input_prefix", "input_postfix", "bring_to_front_on_first_print"), "")
        options.update(print_prefix="P ", print_postfix=" p", log_print_prefix="L ", log_print_postfix=" l")
        log = self.folder / "log.txt"
        with log.open("w", encoding="utf-8") as stream, mock.patch.object(sys, "stdout", stream), mock.patch.object(
            sys, "stderr", stream
        ):
            console.prefix_output(options, str(log), False, False)
            print("one\ntwo")
        self.assertEqual(log.read_text(encoding="utf-8"), "L one l\nL two l\n")
        shown = io.StringIO()
        with mock.patch.object(sys, "stdout", shown), mock.patch.object(sys, "stderr", None), mock.patch(
            "builtins.input", input
        ):
            console.prefix_output(options, "", True, False)
            print("one")
        self.assertEqual(shown.getvalue(), "P one p\n")
        with mock.patch.object(sys, "stdout", shown), mock.patch.object(sys, "stderr", None):
            console.prefix_output(dict.fromkeys(options, ""), "", True, False)
            self.assertIs(sys.stdout, shown, "a program without prefixes in someone's terminal is left alone")

    def test_only_a_window_that_opened_for_the_program_is_its_own(self):
        terminal = mock.Mock(isatty=mock.Mock(return_value=True))
        with mock.patch.object(sys, "stdin", terminal), mock.patch.object(sys, "stdout", terminal), mock.patch.object(
            console, "_console_processes", return_value=[1, 2]
        ), mock.patch("pyapp.DONT_CHANGE.scripts.console_tools.in_browser_terminal", return_value=False):
            for other, own in (("C:/temp/App.exe", True), ("C:/Windows/System32/cmd.exe", False)):
                paths = {1: "C:/x/app.exe", 2: other, os.getpid(): "C:/x/app.exe"}
                with self.subTest(other=other), mock.patch(
                    "pyapp.DONT_CHANGE.scripts.standalone.app_uninstall._path_of",
                    side_effect=paths.__getitem__,
                ):
                    self.assertIs(console.has_own_window(Path("C:/x/App.exe")), own)
            terminal.isatty.return_value = False
            self.assertFalse(console.has_own_window(Path("C:/x/App.exe")))

    def test_an_update_is_checked_and_replaces_the_program(self):
        new = self.folder / "new.exe"
        new.write_bytes(b"new version")
        digest = hashlib.sha256(b"new version").hexdigest()
        program = self.folder / "program" / "App.exe"
        program.parent.mkdir()
        program.write_bytes(b"old version")
        release = app_update_hint.Release("v2", "page", new.as_uri(), digest)
        target = self.folder / "update" / "v2" / "App.exe"
        self.assertRaises(ValueError, update.download, release._replace(sha256="0" * 64), target)
        self.assertEqual(list(target.parent.iterdir()), [])
        self.assertEqual(update.download(release, target).read_bytes(), b"new version")
        request = {"program": str(program), "arguments": ["a b"], "directory": str(self.folder / "gone")}
        for running, content, started in ((True, b"old version", 0), (False, b"new version", 1)):
            with self.subTest(running=running), mock.patch.dict(
                os.environ, {update.REQUEST: json.dumps(request)}
            ), mock.patch("pyapp.DONT_CHANGE.scripts.runtime_state.ProcessRegistry"), mock.patch(
                "pyapp.DONT_CHANGE.scripts.standalone.app_uninstall._wait", return_value=not running
            ), mock.patch.object(update, "_tell_problem") as told, mock.patch.object(
                update.subprocess, "Popen"
            ) as start:
                update.take_over("App", target, 1)
                self.assertNotIn(update.REQUEST, os.environ)
            self.assertEqual((program.read_bytes(), start.call_count), (content, started))
            self.assertEqual(told.call_count, int(running))
        self.assertEqual(start.call_args.args[0], [str(program), "a b"])
        self.assertEqual(start.call_args.kwargs["cwd"], str(program.parent))
        self.assertEqual([path.name for path in program.parent.iterdir()], ["App.exe"])

    def test_an_update_that_cannot_be_written_keeps_the_old_program(self):
        program, new = self.folder / "App.exe", self.folder / "new.exe"
        program.write_bytes(b"old")
        new.write_bytes(b"new")
        with mock.patch.object(update, "_RETRY_SECONDS", 0), mock.patch.object(
            Path, "replace", side_effect=PermissionError("in use")
        ):
            self.assertRaises(PermissionError, update._replace, program, new)
        self.assertEqual(program.read_bytes(), b"old")
        self.assertFalse((self.folder / "App.new.exe").exists())

    def test_the_program_only_restarts_for_an_update_when_the_person_agrees(self):
        release = app_update_hint.Release("v2", "page", "file", "sum")
        for answer, installs in ((0, True), (1, False)):
            with self.subTest(answer=answer), mock.patch.object(update, "download"), mock.patch.object(
                text_dialog, "show", return_value=answer
            ), mock.patch.object(update, "start_update") as start:
                program = self.folder / "App.exe"
                self.assertIs(update.install("App", program, self.folder, release, (), "."), installs)
                self.assertEqual(start.call_count, int(installs))

    def test_the_variable_values_come_with_the_traceback(self):
        def fail() -> None:
            answer = 42
            raise ValueError(answer)

        text = ""
        try:
            fail()
        except ValueError as error:
            with mock.patch("time.monotonic", return_value=0.0):  # a busy PC can use up the time limit of the capture
                text = extras.variable_values(error, "the traceback")
        self.assertIn("the traceback", text)
        self.assertIn("answer = 42", text)

    def test_printed_output_is_recorded_without_the_launcher(self):
        stream = io.StringIO()
        output = mock.Mock(write=stream.write)
        with mock.patch.object(sys, "stdout", output), mock.patch.object(sys, "stderr", None):
            app_api_support.record_printed_output(2)
            self.addCleanup(app_api_support.record_output_lines, 0)
            for line in ("one", "two", "three"):
                print(line)
        self.assertEqual(stream.getvalue(), "one\ntwo\nthree\n")
        self.assertEqual(app_api_support.recent_output(), ["two", "three"])


def _raise_in_main_script(error: BaseException) -> Optional[TracebackType]:
    """The traceback that Python gives sys.excepthook."""
    try:
        exec(compile("raise error", "main.py", "exec"), {"__name__": "__main__", "error": error})  # noqa: S102
    except BaseException as raised:
        trace = raised.__traceback__
        return trace.tb_next if trace else None
    return None


if __name__ == "__main__":
    unittest.main()
