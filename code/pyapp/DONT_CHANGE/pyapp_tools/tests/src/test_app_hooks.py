"""The app's Git hooks: git_hooks setting, Setup's core.hooksPath, the checks and the real shell hooks."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from typing import Dict, List, Tuple
from unittest import mock

from project_location import DONT_CHANGE

# isort: split

from pyapp.DONT_CHANGE.scripts.github import app_hooks
from pyapp.DONT_CHANGE.scripts.settings import config

with mock.patch.object(sys, "path", [str(DONT_CHANGE / "pyapp_tools" / "src"), *sys.path]):
    import check_app
    import check_staged_ruff
    import run_app_hooks


class FakeGit:
    """Git's local configuration as a dictionary."""

    def __init__(self, hooks_path: str = "") -> None:
        self.values: Dict[str, str] = {"core.hooksPath": hooks_path} if hooks_path else {}

    def __call__(self, arguments: List[str]) -> Tuple[int, str]:
        if arguments[:3] == ["config", "--local", "--get"]:
            return (0, self.values[arguments[3]]) if arguments[3] in self.values else (1, "")
        if arguments[:3] == ["config", "--local", "--unset"]:
            return (0, "") if self.values.pop(arguments[3], None) is not None else (5, "")
        if arguments[:2] == ["config", "--local"]:
            self.values[arguments[2]] = arguments[3]
            return 0, ""
        raise AssertionError(arguments)


class SyncHooksTests(unittest.TestCase):
    def repository(self) -> Path:
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        (folder / ".git").mkdir()
        (folder / ".git" / "config").write_text('[remote "origin"]\n\turl = https://example.com/me/app.git\n')
        return folder

    def test_turns_on_and_off_with_the_setting(self):
        root, git = self.repository(), FakeGit()
        self.assertEqual(app_hooks.sync_git_hooks(["leaks"], str(root), git), "on")
        self.assertEqual(git.values, {"core.hooksPath": app_hooks.HOOKS_PATH})
        self.assertEqual(app_hooks.sync_git_hooks(["leaks"], str(root), git), "")
        self.assertEqual(app_hooks.sync_git_hooks([], str(root), git), "off")
        self.assertEqual(git.values, {})

    def test_own_hooks_alone_keep_them_on(self):
        root, git = self.repository(), FakeGit()
        (root / "code" / "git_hooks").mkdir(parents=True)
        (root / "code" / "git_hooks" / "pre-commit").write_text("#!/bin/sh\n")
        self.assertEqual(app_hooks.sync_git_hooks([], str(root), git), "on")

    def test_another_hooks_path_is_left_alone(self):
        root, git = self.repository(), FakeGit(".husky")
        self.assertEqual(app_hooks.sync_git_hooks(["leaks"], str(root), git), "other:.husky")
        self.assertEqual(app_hooks.sync_git_hooks([], str(root), git), "")
        self.assertEqual(git.values, {"core.hooksPath": ".husky"})

    def test_downloaded_copies_and_the_template_are_left_alone(self):
        git = FakeGit()
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.assertEqual(app_hooks.sync_git_hooks(["leaks"], str(folder), git), "")
        template = self.repository()
        (template / ".git" / "config").write_text('[remote "origin"]\n\turl = https://github.com/x/PyApp-Template\n')
        self.assertEqual(app_hooks.sync_git_hooks(["leaks"], str(template), git), "")
        self.assertEqual(git.values, {})

    def test_missing_git_is_reported_only_when_hooks_are_wanted(self):
        root = self.repository()
        with mock.patch.object(app_hooks.shutil, "which", return_value=None):
            self.assertEqual(app_hooks.sync_git_hooks(["leaks"], str(root)), "no git")
            self.assertEqual(app_hooks.sync_git_hooks([], str(root)), "")
            (root / ".git").rename(root / "downloaded")
            self.assertEqual(app_hooks.sync_git_hooks(["leaks"], str(root)), "")

    def test_setting_choices_match_the_checks(self):
        self.assertEqual(config.GIT_HOOKS, app_hooks.CHOICES)
        self.assertEqual(config.default_setting_expressions()["git_hooks"].elts[0].value, "leaks")  # type: ignore[attr-defined]


class AppPyreflyTests(unittest.TestCase):
    def test_only_a_configured_project_missing_pytest_needs_uv(self):
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            stack.enter_context(mock.patch.object(check_app, "PROJECT_ROOT", Path(folder)))
            stack.enter_context(mock.patch.object(check_app, "tool_command", return_value=["pyrefly"]))
            installed = stack.enter_context(mock.patch.object(check_app, "has_pytest", return_value=True))
            uv = stack.enter_context(mock.patch.object(check_app, "uv_exe"))
            run = stack.enter_context(mock.patch.object(check_app, "run_pyrefly"))
            run.return_value.returncode = 0
            run.return_value.stdout = b""
            self.assertEqual(check_app.main("app.exe", False, "project"), 0)
            installed.assert_not_called()
            Path(folder, "pytest.ini").touch()
            self.assertEqual(check_app.main("app.exe", False, "project"), 0)
            installed.assert_called_once_with("app.exe")
            uv.assert_not_called()
            for call in run.call_args_list:
                command = call.args[0]
                self.assertEqual(command[command.index("--python-interpreter-path") + 1], "app.exe")

    def test_ci_and_hook_pass_the_live_overlay_interpreter_to_pyrefly(self):
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            stack.enter_context(mock.patch.object(check_app, "PROJECT_ROOT", Path(folder)))
            root = Path(folder)
            (root / "pytest.ini").touch()
            (root / "pyrefly-baseline.json").touch()
            # Stand in for uv with this Python, and have a fake checker record its actual arguments.
            checker = root / "fake checker.py"
            checker.write_text(
                "import sys, pathlib\npathlib.Path('args').write_text('\\n'.join(sys.argv[1:]), encoding='utf-8')\n",
                encoding="utf-8",
            )
            tool = [sys.executable, str(checker)]
            stack.enter_context(mock.patch.object(check_app, "tool_command", return_value=tool))
            stack.enter_context(mock.patch.object(check_app, "has_pytest", return_value=False))
            stack.enter_context(mock.patch.object(check_app, "uv_exe", return_value="uv.exe"))
            overlay = stack.enter_context(
                mock.patch.object(check_app, "pytest_for_this_run", return_value=[sys.executable])
            )
            for hook in (False, True):
                result = check_app.main("app.exe", False, "project", action=None, app_hook=hook)
                self.assertEqual(result, 0)
                overlay.assert_called_with("uv.exe", "app.exe")
                args = (root / "args").read_text(encoding="utf-8").splitlines()
                self.assertEqual(args[args.index("--python-interpreter-path") + 1], sys.executable)
                self.assertEqual(f"--baseline={root / 'pyrefly-baseline.json'}" in args, hook)
                self.assertTrue(any(arg.startswith("--output=json:") for arg in args))


class HookChecksTests(unittest.TestCase):
    def test_each_hook_runs_only_its_chosen_checks(self):
        def names(hook: str, wanted: List[str]) -> List[str]:
            commands = run_app_hooks.commands(hook, wanted)
            return [Path(c[2]).name if c[0] == sys.executable else c[-1] for c in commands]

        self.assertEqual(
            names("pre-commit", ["leaks", "ruff", "tests"]), ["check_git_leaks.py", "check_staged_ruff.py"]
        )
        self.assertEqual(names("pre-commit", ["tests"]), [])
        self.assertEqual(names("pre-commit", ["pyrefly"]), ["check_app.py"])
        self.assertIn("--app-hook", run_app_hooks.commands("pre-commit", ["pyrefly"])[0])
        self.assertEqual(names("pre-push", ["leaks", "tests"]), ["run-tests"])
        self.assertEqual(run_app_hooks.commands("pre-push", ["leaks"]), [])

    def test_push_dispatch_groups_destinations_and_skips_deletions(self):
        import io

        refs = "HEAD aaa refs/heads/dev 000\nHEAD aaa refs/tags/v1 000\nHEAD bbb refs/heads/other 000\n(delete) 000 refs/heads/deleted aaa"
        with mock.patch.object(run_app_hooks.sys, "stdin", io.StringIO(refs)), mock.patch.object(
            run_app_hooks.git_snapshot, "git", side_effect=[b"aaa", b"aaa", b"bbb"]
        ), mock.patch.object(run_app_hooks, "git", return_value=""), mock.patch.object(
            config, "settings", return_value=mock.Mock(git_hooks=[], test_runs={"push": "smoke", "push_main": "all"})
        ), mock.patch.object(run_app_hooks, "run_submitted", return_value=0) as run:
            self.assertEqual(run_app_hooks.main(["pre-push"]), 0)
            self.assertEqual(
                [(call.args[1], call.args[2][-2]) for call in run.call_args_list], [("aaa", "all"), ("bbb", "smoke")]
            )

    def test_suites_follow_destinations_and_keep_uncertain_updates(self):
        plan = run_app_hooks.test_plan
        runs = {"push": "smoke", "push_main": "all", "commit_main": "standard"}
        dev = "refs/heads/main aaa refs/heads/dev bbb"
        main = "refs/heads/dev aaa refs/heads/main bbb"
        tag = "HEAD aaa refs/tags/v1 000"
        delete = "(delete) 000 refs/heads/main ccc"
        with mock.patch.object(run_app_hooks, "git", return_value="") as git:
            self.assertEqual(plan("pre-push", runs, dev)[0], "smoke")
            self.assertEqual(plan("pre-push", runs, main)[0], "all")
            self.assertEqual(plan("pre-push", runs, tag)[0], "all")
            self.assertIsNone(plan("pre-push", runs, delete)[0])
            self.assertEqual(plan("pre-push", runs, dev + "\n" + delete)[0], "smoke")
            self.assertEqual(plan("pre-push", runs, main + "\n" + dev)[0], "all")
            git.return_value = "refs/heads/main"
            self.assertEqual(plan("pre-commit", runs, "")[0], "standard")
            git.return_value = "refs/heads/dev"
            self.assertIsNone(plan("pre-commit", runs, "")[0])
            git.return_value = "README.md\0guide.rst\0"
            self.assertIsNone(plan("pre-push", runs, dev)[0])
            git.return_value = "main.py\0README.md\0"
            self.assertEqual(plan("pre-push", runs, dev)[0], "smoke")
            git.side_effect = ["README.md\0", ""]
            self.assertEqual(plan("pre-push", runs, dev + "\n" + main)[0], "all")

    def test_hooks_use_the_uv_the_launcher_found(self):
        with tempfile.TemporaryDirectory() as folder:
            uv = Path(folder, "uv.exe")
            uv.write_bytes(b"")
            (Path(folder) / "tmp").mkdir()
            runtime = Path(folder, "tmp", "runtime.cmd")
            runtime.write_text(f'rem ascii\r\nset "PYAPP_UV={uv}"\r\n', encoding="utf-8")
            with mock.patch.object(run_app_hooks, "DONT_CHANGE_DIR", Path(folder)):
                self.assertEqual(run_app_hooks.launcher_uv(), str(uv))
                uv.unlink()
                self.assertEqual(run_app_hooks.launcher_uv(), "", "a uv that is gone is not used")

    def test_unreadable_settings_still_run_the_leak_check(self):
        with mock.patch("pyapp.DONT_CHANGE.scripts.settings.config.settings", side_effect=ValueError("broken")):
            self.assertEqual(tuple(run_app_hooks.wanted_checks()), ("leaks",))

    def test_staged_app_files_skip_the_launcher_generated_files_and_excluded_folders(self):
        staged = [
            "code/main.py",
            "code/vendor/lib.py",
            "code/tests/test_a.py",
            "code/pyapp/developer_settings.py",
            "code/pyapp/DONT_CHANGE/app_api.py",
            "code/pyapp/generated/x.py",
            "code/pyapp_api.py",
            "README.md",
        ]
        with mock.patch.object(check_staged_ruff, "git", return_value="\0".join(staged).encode()):
            self.assertEqual(
                check_staged_ruff.staged_python_files(True, ["code/vendor"]),
                ["code/main.py", "code/tests/test_a.py", "code/pyapp/developer_settings.py"],
            )
            self.assertEqual(check_staged_ruff.staged_python_files(), ["code/pyapp/DONT_CHANGE/app_api.py"])


class RealHookTests(unittest.TestCase):
    """The shell hooks in a disposable repository, with a stand-in for the launcher's checks."""

    def setUp(self) -> None:  # pyrefly: ignore[missing-override-decorator]
        self.git = shutil.which("git")
        if self.git is None:
            self.skipTest("Git is required")
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.root = Path(folder)
        self.run_git("init", "-q")
        launcher = self.root / "code" / "pyapp" / "DONT_CHANGE"
        shutil.copytree(DONT_CHANGE / "data" / "git_hooks", launcher / "data" / "git_hooks")
        (launcher / "tmp").mkdir()
        (launcher / "tmp" / "runtime.cmd").write_text(f'set "PYAPP_PYTHON={sys.executable}"\n', encoding="utf-8")
        tools = launcher / "pyapp_tools" / "src"
        tools.mkdir(parents=True)
        # Records its hook and fails when a file named "block" is staged or present.
        (tools / "run_app_hooks.py").write_text(
            "import pathlib, sys\n"
            "pathlib.Path('ran.txt').open('a').write(sys.argv[1] + '\\n')\n"
            "if pathlib.Path('block').exists():\n"
            "    print('Blocked: fixture leak', file=sys.stderr)\n"
            "    raise SystemExit(1)\n",
            encoding="utf-8",
        )
        own = self.root / "code" / "git_hooks"
        own.mkdir()
        (own / "pre-commit").write_bytes(b"#!/bin/sh\necho own >> ran.txt\n")
        self.run_git("config", "core.hooksPath", app_hooks.HOOKS_PATH)
        (self.root / ".gitignore").write_text("ran.txt\nblock\n")

    def run_git(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        assert self.git is not None  # noqa: S101 - setUp skipped otherwise
        identity = ["-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false"]
        # Git in a disposable test repository.
        return subprocess.run(  # noqa: S603
            [self.git, "-C", str(self.root), *identity, *arguments],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            timeout=60,
        )

    def test_launcher_checks_then_own_hook_and_a_failure_blocks_the_commit(self):
        self.run_git("add", "-A")
        result = self.run_git("commit", "-q", "-m", "first")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / "ran.txt").read_text().split(), ["pre-commit", "own"])
        (self.root / "block").write_text("")
        (self.root / "code" / "main.py").write_text("print(1)\n")
        self.run_git("add", "-A")
        result = self.run_git("commit", "-q", "-m", "second")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Blocked: fixture leak", result.stderr)
        self.assertEqual(self.run_git("rev-list", "--count", "HEAD").stdout.strip(), "1")


if __name__ == "__main__":
    unittest.main()
