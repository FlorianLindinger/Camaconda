"""scripts/entrypoint.py: how every launcher tool is run (exit codes, prompts, error messages)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from typing import Dict, List, Sequence
from unittest import mock

from project_location import DONT_CHANGE

# isort: split

from pyapp.DONT_CHANGE.scripts import entrypoint
from pyapp.DONT_CHANGE.scripts.errors import SetupError


@mock.patch.dict(os.environ, {"NO_COLOR": "1"})
class RunFileTests(unittest.TestCase):
    def tool(self, source: str):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name, "tool.py")
        path.write_text(textwrap.dedent(source), encoding="utf-8")
        return path

    def run_tool(self, source: str, arguments: Sequence[str] = (), batch_pauses: bool = False):
        prompts: List[str] = []
        # The test runner itself is started through run.bat, which sets this variable.
        environment = {"PYAPP_BATCH_PAUSES_ON_FAILURE": "1" if batch_pauses else ""}
        with mock.patch.object(entrypoint, "acknowledge", prompts.append), mock.patch.object(
            entrypoint, "_wait_for_enter", prompts.append
        ), mock.patch.object(entrypoint, "_show_console"), mock.patch.dict(os.environ, environment):
            code = entrypoint.run_file(self.tool(source), arguments)
        return code, prompts

    def test_exit_codes(self):
        cases = {
            "def main():\n    pass\n": 0,
            "def main():\n    return 4\n": 4,
            "import sys\ndef main():\n    sys.exit(2)\n": 2,
            "def main():\n    raise KeyboardInterrupt\n": 130,
            "def main():\n    raise ValueError('x')\n": 1,
            "from pyapp.DONT_CHANGE.scripts.errors import LaunchCancelled\ndef main():\n    raise LaunchCancelled()\n": 0,
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(self.run_tool(source)[0], expected)

    def test_prompts(self):
        self.assertEqual(self.run_tool("def main():\n    pass\n")[1], [])
        self.assertEqual(
            self.run_tool("pause_on_success = True\ndef main():\n    pass\n")[1], ["Press Enter to close this window."]
        )
        source = "pause_on_success = True\ndef main():\n    global pause_on_success\n    pause_on_success = False\n"
        self.assertEqual(self.run_tool(source)[1], [], "main() turning the pause off must be respected")
        self.assertEqual(len(self.run_tool("def main():\n    raise ValueError('x')\n")[1]), 1, "failures always wait")

    def test_after_a_failure_only_run_bat_waits_when_it_says_so(self):
        # run.bat waits after every failure itself (also when Python cannot start the entrypoint):
        # the entrypoint must not ask a second time, but a success with pause_on_success still asks.
        for source in (
            "def main():\n    raise ValueError('x')\n",
            "from pyapp.DONT_CHANGE.scripts.errors import SetupError\ndef main():\n    raise SetupError('x')\n",
            "import sys\ndef main():\n    sys.exit(3)\n",
            "pause_on_success = True\ndef main():\n    return 2\n",
        ):
            with self.subTest(source=source):
                self.assertEqual(self.run_tool(source, batch_pauses=True)[1], [])
                self.assertEqual(len(self.run_tool(source)[1]), 1, "without run.bat the entrypoint waits itself")
        self.assertEqual(
            self.run_tool("pause_on_success = True\ndef main():\n    pass\n", batch_pauses=True)[1],
            ["Press Enter to close this window."],
        )

    def test_after_ctrl_c_the_tool_waits_before_cmd_offers_to_close_the_window(self):
        for source in ("def main():\n    raise KeyboardInterrupt\n", "def main():\n    return 130\n"):
            for no_pause, outer_waits, hidden, prompts in (
                ("", "", "", 1),
                ("1", "", "", 0),  # automation
                ("1", "1", "", 1),  # Setup and the other batch files that wait themselves
                ("", "", "1", 0),  # nobody sees this console
            ):
                environment = {
                    "PYAPP_ENTRYPOINT_NO_PAUSE": no_pause,
                    "PYAPP_PAUSE_AFTER_CTRL_C": outer_waits,
                    "PYAPP_HIDDEN_START": hidden,
                }
                with self.subTest(source=source, **environment), mock.patch.dict(os.environ, environment):
                    code, shown = self.run_tool(source, batch_pauses=True)
                    self.assertEqual((code, len(shown)), (130, prompts))

    def test_a_hidden_start_that_needs_a_window_fails_without_waiting(self):
        # Nobody could answer a prompt in a console without a window; run.bat starts again visibly.
        source = (
            "from pyapp.DONT_CHANGE.scripts.errors import NeedsVisibleConsole\n"
            "def main():\n    raise NeedsVisibleConsole('x')\n"
        )
        self.assertEqual(self.run_tool(source), (1, []))

    def test_expected_problems_are_recognised_by_class(self):
        self.assertEqual(entrypoint.expected_problem(SetupError("fix this")), "fix this")
        self.assertIsNone(entrypoint.expected_problem(RuntimeError("bug")))


@mock.patch.dict(os.environ, {"NO_COLOR": "1"})
class RunnerProcessTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt" and sys.executable.isascii(), "batch files; stand-in written as ASCII")
    def test_a_hidden_no_terminal_start_hands_a_failure_to_a_visible_window(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(remove_when_free, folder)
        bootstrap = folder / "scripts" / "bootstrap"
        bootstrap.mkdir(parents=True)
        shutil.copyfile(DONT_CHANGE / "scripts" / "bootstrap" / "run.bat", bootstrap / "run.bat")
        # Stand-ins: the runtime is found at once, and the "entrypoint" records how it ran. It fails,
        # except in the visible second start, which therefore does not wait for a key.
        (bootstrap / "ensure_runtime.bat").write_bytes(f'@echo off\r\nset "PYAPP_PYTHON={sys.executable}"\r\n'.encode())
        log = folder / "starts.log"
        (folder / "scripts" / "entrypoint.py").write_text(
            "import os, sys\n"
            f"with open({str(log)!r}, 'a') as stream:\n"
            "    stream.write('%s|%s|%s|%s\\n' % (os.environ.get('PYAPP_HIDDEN_START', ''),"
            " os.environ.get('PYAPP_VISIBLE_RESTART', ''), sys.argv[2:],"
            " os.environ.get('PYAPP_MAY_START_HIDDEN', '')))\n"
            "sys.exit(0 if os.environ.get('PYAPP_VISIBLE_RESTART') == '1' else 1)\n",
            encoding="utf-8",
        )
        env = {**os.environ, "PYAPP_LAUNCH_MODE": "no_terminal", "PYAPP_ENTRY_SCRIPT": "tool.py"}
        for name in (
            "PYAPP_ENTRYPOINT_NO_PAUSE",
            "PYAPP_HIDDEN_START",
            "PYAPP_VISIBLE_RESTART",
            "PYAPP_MAY_START_HIDDEN",
        ):
            env.pop(name, None)

        def start(environment: Dict[str, str]) -> int:
            # The copied run.bat of this test, without a window like the "(No-Terminal)" shortcut.
            return subprocess.run(  # noqa: S603
                ["cmd.exe", "/d", "/c", str(bootstrap / "run.bat"), "app.1"],  # noqa: S607
                env=environment,
                creationflags=subprocess.CREATE_NO_WINDOW,
                timeout=60,
                check=False,
            ).returncode

        # The openers (B\S.bat, ...) ask for the same with PYAPP_MAY_START_HIDDEN; it ends in run.bat.
        opener = {**env, "PYAPP_MAY_START_HIDDEN": "1"}
        del opener["PYAPP_LAUNCH_MODE"]
        for environment in (env, opener):
            with self.subTest(launch_mode=environment.get("PYAPP_LAUNCH_MODE")):
                self.assertEqual(start(environment), 0)
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline and len(read_lines(log)) < 2:
                    time.sleep(0.1)
                self.assertEqual(read_lines(log), ["1||['app.1']|", "|1|['app.1']|"])
                log.unlink()
        # A caller that keeps its own window open gets the failure itself, without a second start.
        self.assertEqual(start({**env, "PYAPP_ENTRYPOINT_NO_PAUSE": "1"}), 1)
        self.assertEqual(read_lines(log), ["||['app.1']|"])

    @unittest.skipUnless(os.name == "nt" and sys.executable.isascii(), "batch files; stand-in written as ASCII")
    def test_a_python_that_a_policy_blocks_is_looked_up_once_more(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(remove_when_free, folder)
        bootstrap, cache = folder / "scripts" / "bootstrap", folder / "tmp" / "runtime.cmd"
        bootstrap.mkdir(parents=True)
        cache.parent.mkdir()
        cache.touch()
        shutil.copyfile(DONT_CHANGE / "scripts" / "bootstrap" / "run.bat", bootstrap / "run.bat")
        (bootstrap / "ensure_runtime.bat").write_bytes(
            f'@echo off\r\necho lookup\r\nset "PYAPP_PYTHON={sys.executable}"\r\n'.encode()
        )
        # Windows ends a program it refuses to start with 1260.
        (folder / "scripts" / "entrypoint.py").write_text("raise SystemExit(1260)\n", encoding="utf-8")
        ran = subprocess.run(  # noqa: S603 - the copied run.bat of this test
            ["cmd.exe", "/d", "/c", str(bootstrap / "run.bat")],  # noqa: S607
            env={**os.environ, "PYAPP_ENTRY_SCRIPT": "tool.py", "PYAPP_ENTRYPOINT_NO_PAUSE": "1"},
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        self.assertEqual((ran.returncode, ran.stdout.split()), (1260, ["lookup", "lookup"]))
        self.assertFalse(cache.exists())

    def test_runner_as_bootstrap_runs_it(self):
        with tempfile.TemporaryDirectory() as folder:
            tool = Path(folder, "tool.py")
            tool.write_text(
                "import sys\nfrom pyapp.DONT_CHANGE.scripts.errors import SettingsError\n"
                "def main():\n    print('argv', sys.argv[1:])\n    if sys.argv[1:] == ['bad']:\n"
                "        raise SettingsError('python_version is wrong')\n",
                encoding="utf-8",
            )
            command = [sys.executable, "-I", "-S", str(DONT_CHANGE / "scripts" / "entrypoint.py"), str(tool)]
            env = {**os.environ, "PYAPP_ENTRYPOINT_NO_PAUSE": "1"}
            # Test subprocesses execute fixed fixture/helper code using the local interpreter or Git.
            good = subprocess.run(  # noqa: S603
                [*command, "a", "b c"], capture_output=True, text=True, env=env, timeout=60, check=False
            )
            self.assertEqual(good.returncode, 0, good.stderr)
            self.assertIn("argv ['a', 'b c']", good.stdout)
            # Test subprocesses execute fixed fixture/helper code using the local interpreter or Git.
            bad = subprocess.run([*command, "bad"], capture_output=True, text=True, env=env, timeout=60, check=False)  # noqa: S603
            self.assertEqual(bad.returncode, 1)
            self.assertIn("ERROR  python_version is wrong", bad.stderr)
            self.assertNotIn("Traceback", bad.stderr)

    def test_app_modules_named_like_stdlib_modules_do_not_shadow_the_launchers(self):
        """code/random.py etc. belong to the app; the launcher imports most stdlib modules lazily."""
        with tempfile.TemporaryDirectory() as folder:
            code = Path(folder, "code")
            launcher = code / "pyapp" / "DONT_CHANGE"
            # The entrypoint finds the code folder from its own location, so it must run from a copy.
            shutil.copytree(DONT_CHANGE / "scripts", launcher / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copyfile(DONT_CHANGE / "pyapp_settings.py", launcher / "pyapp_settings.py")
            shadowing = ("random", "signal", "json", "uuid")
            for name in shadowing:
                (code / f"{name}.py").write_text(
                    f"raise RuntimeError('app {name}.py was imported')\n", encoding="utf-8"
                )
            tool = Path(folder, "tool.py")
            tool.write_text(f"def main():\n    import {', '.join(shadowing)}\n", encoding="utf-8")
            # Test subprocesses execute fixed fixture/helper code using the local interpreter or Git.
            completed = subprocess.run(  # noqa: S603
                [sys.executable, "-I", "-S", str(launcher / "scripts" / "entrypoint.py"), str(tool)],
                capture_output=True,
                text=True,
                env={**os.environ, "PYAPP_ENTRYPOINT_NO_PAUSE": "1"},
                timeout=60,
                check=False,
            )
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)


def read_lines(path: Path) -> List[str]:
    """The lines of a file, [] while it does not exist."""
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []


def remove_when_free(folder: Path, seconds: float = 10) -> None:
    """Delete a folder; a console started by the test may still have its batch file open for a moment."""
    deadline = time.monotonic() + seconds
    while True:
        try:
            shutil.rmtree(folder)
            return
        except OSError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.1)


if __name__ == "__main__":
    unittest.main()
