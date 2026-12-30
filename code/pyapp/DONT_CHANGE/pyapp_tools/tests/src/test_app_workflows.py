"""The github_actions setting: Setup creates, updates and removes only its own workflow files."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Tuple
from unittest import mock

import support
from project_location import DONT_CHANGE

# isort: split

from pyapp.DONT_CHANGE.scripts.errors import SettingsError
from pyapp.DONT_CHANGE.scripts.github import package_updates_issue
from pyapp.DONT_CHANGE.scripts.github.app_workflows import sync_app_workflows, wanted_workflows
from pyapp.DONT_CHANGE.scripts.settings import config, settings_validation


class SyncTests(unittest.TestCase):
    def setUp(self):  # pyrefly: ignore[missing-override-decorator]
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source = Path(folder.name) / "source"
        self.target = Path(folder.name) / "repo" / ".github" / "workflows"
        self.source.mkdir()
        (self.source / "leaks.yml").write_text("one", encoding="utf-8")

    def sync(self, wanted: List[str]):
        return sync_app_workflows(wanted, str(self.source), str(self.target))

    def test_setup_goes_on_when_a_workflow_cannot_be_written(self):
        from pyapp.DONT_CHANGE.scripts.actions import setup

        app = SimpleNamespace(program_name="App", github_actions=["leaks-main"], test_runs={})
        with mock.patch.object(
            setup, "sync_app_workflows", side_effect=PermissionError("read-only")
        ), mock.patch.object(setup, "print_warn") as warn:
            self.assertEqual(setup.sync_workflows(app), ([], []))
        self.assertIn("read-only", warn.call_args.args[0])

    def test_scheduled_tests_are_opt_in_and_manual_is_never_automatic(self):
        app = SimpleNamespace(program_name="App", github_actions=["checks-all"], test_runs={"scheduled": "slow"})
        self.assertEqual(wanted_workflows(app), ["checks-all", "scheduled"])
        source = DONT_CHANGE / "data/workflows"
        target = self.target / "pyapp-app-scheduled.yml"
        sync_app_workflows(wanted_workflows(app), str(source), str(self.target))
        self.assertIn("run-tests --event scheduled", target.read_text())
        app.test_runs.clear()
        sync_app_workflows(wanted_workflows(app), str(source), str(self.target))
        self.assertFalse(target.exists())
        for rule in ({"push": "manual"}, {"unknown": "all"}):
            fixture = support.temporary_settings(lambda text, rule=rule: text + f"test_runs = {rule!r}\n")
            with fixture as (_, load), self.assertRaisesRegex(SettingsError, "test_runs"):
                settings_validation.validate(load())

    def test_the_template_itself_gets_no_app_workflows(self):
        actions = ["leaks-main", "checks-main"]
        self.assertEqual(wanted_workflows(SimpleNamespace(program_name="App", github_actions=actions)), actions)
        # PyApp-Template runs its own pyapp-template-*.yml; Setup removes app workflows found there.
        self.assertEqual(wanted_workflows(SimpleNamespace(program_name="PyApp-Template", github_actions=actions)), [])

    def test_nothing_wanted_creates_no_folder(self):
        self.assertEqual(self.sync([]), ([], []))
        self.assertFalse(self.target.exists())

    def test_added_then_unchanged_then_updated(self):
        self.assertEqual(self.sync(["leaks"]), (["leaks"], []))
        self.assertEqual((self.target / "pyapp-app-leaks.yml").read_text(encoding="utf-8"), "one")
        self.assertEqual(self.sync(["leaks"]), ([], []))
        (self.source / "leaks.yml").write_text("two", encoding="utf-8")
        self.assertEqual(self.sync(["leaks"]), (["leaks"], []))

    def test_only_its_own_files_are_removed(self):
        self.sync(["leaks"])
        (self.target / "my-own.yml").write_text("mine", encoding="utf-8")
        self.assertEqual(self.sync([]), ([], ["leaks"]))
        self.assertTrue((self.target / "my-own.yml").exists())
        self.assertFalse((self.target / "pyapp-app-leaks.yml").exists())


class SettingTests(unittest.TestCase):
    def test_every_choice_has_a_workflow_file(self):
        source = DONT_CHANGE / "data/workflows"
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder)
            for name in config.APP_WORKFLOWS:
                with self.subTest(name=name):
                    sync_app_workflows([name], str(source), str(target))
                    workflow = name.split("-")[0]
                    self.assertTrue((target / f"pyapp-app-{workflow}.yml").is_file())
                    # ": " in an unquoted one-line command is invalid YAML, and GitHub rejects the file.
                    text = (target / f"pyapp-app-{workflow}.yml").read_text(encoding="utf-8")
                    self.assertNotRegex(text, r"(?m)^\s*(- )?run: [^|>\"'].*: ")

    def test_scopes_update_the_existing_workflows_in_place(self):
        source = DONT_CHANGE / "data/workflows"
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder)
            for name in ("leaks", "checks"):
                with self.subTest(name=name):
                    all_branches = f"{name}-all"
                    main_only = f"{name}-main"
                    path = target / f"pyapp-app-{name}.yml"
                    sync_app_workflows([name], str(source), str(target))
                    original = path.read_text(encoding="utf-8")
                    self.assertEqual(sync_app_workflows([all_branches], str(source), str(target)), ([all_branches], []))
                    text = path.read_text(encoding="utf-8")
                    self.assertIn("push:\n    branches: ['**', '!gh-readonly-queue/**']", text)
                    self.assertIn("pull_request:\n    branches: ['**']", text)
                    self.assertIn("merge_group:\n    types: [checks_requested]\n    branches: ['**']", text)
                    self.assertEqual(list(target.iterdir()), [path])
                    self.assertEqual(sync_app_workflows([main_only], str(source), str(target)), ([main_only], []))
                    self.assertEqual(path.read_text(encoding="utf-8"), original)

    def test_app_checks_are_skipped_only_after_a_pass_with_the_same_files(self):
        text = (DONT_CHANGE / "data/workflows/checks.yml").read_text(encoding="utf-8")
        setup, checks = text.split("      - uses: astral-sh/setup-uv", 1)
        self.assertIn("lookup-only: true", setup)
        # Every later step has the condition, and the cache is saved only when all steps passed.
        self.assertEqual(checks.count("if: steps.passed.outputs.cache-hit != 'true'"), checks.count("- name:") + 1)
        self.assertNotIn("continue-on-error", text)

        git_exe = shutil.which("git")
        bash = Path(git_exe).parents[1] / "bin" / "bash.exe" if git_exe else None
        if git_exe is None or bash is None or not bash.is_file():
            self.skipTest("needs Git Bash")
        git_command = [git_exe, "-c", "user.name=x", "-c", "user.email=x@example.invalid", "-c", "core.hooksPath="]
        lines = setup.split("        run: |\n", 1)[1].split("      # Saves", 1)[0]
        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder, "repo")
            repo.mkdir()
            output = Path(folder, "output")

            # A Git hook that runs these tests points Git at its own repository.
            clean = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}

            def fingerprint(event: str = "push", **files: str) -> str:
                for name, content in files.items():
                    (repo / name.replace("_", ".")).write_text(content, encoding="utf-8")
                for command in (["add", "-A"], ["commit", "-q", "--allow-empty", "-m", "x"]):
                    git(*command)
                output.unlink(missing_ok=True)
                environment = {
                    **clean,
                    "RUNNER_TEMP": folder,
                    "GITHUB_OUTPUT": str(output),
                    "GITHUB_EVENT_NAME": event,
                    "GITHUB_RUN_ID": "7",
                }
                subprocess.run(  # noqa: S603
                    [str(bash), "-eo", "pipefail", "-c", textwrap.dedent(lines)], cwd=repo, env=environment, check=True
                )
                return output.read_text(encoding="utf-8")

            def git(*arguments: str) -> None:
                subprocess.run(  # noqa: S603
                    [*git_command, *arguments], cwd=repo, env=clean, check=True, capture_output=True
                )

            git("init", "-q")
            first = fingerprint(main_py="1", README_md="1", data_txt="1")
            self.assertRegex(first, r"^fingerprint=[0-9a-f]{64}\n$")
            self.assertEqual(fingerprint(README_md="2", TODO_rst="new"), first)
            self.assertNotEqual(fingerprint(data_txt="2"), first)
            self.assertEqual(fingerprint(data_txt="1"), first)
            self.assertNotEqual(fingerprint("workflow_dispatch"), first, "a manual run always checks")

    def test_compile_main_checks_tag_ancestry_before_building(self):
        source = DONT_CHANGE / "data/workflows"
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder)
            path = target / "pyapp-app-compile.yml"
            sync_app_workflows(["compile-main"], str(source), str(target))
            text = path.read_text(encoding="utf-8")
            self.assertIn("github.ref == 'refs/heads/main'", text)
            self.assertIn("fetch-depth: 0", text)
            self.assertLess(
                text.index("git merge-base --is-ancestor HEAD refs/remotes/origin/main"), text.index("dev sync")
            )
            self.assertIn('tags: ["v*"]', text)
            self.assertIn("timeout-minutes: 180", text)
            sync_app_workflows(["compile-all"], str(source), str(target))
            self.assertEqual(path.read_bytes(), (source / "compile.yml").read_bytes())

    def test_gitleaks_scans_every_commit_of_a_pull_request(self):
        # GitHub sets "before" for a later push to a pull request too. It would leave out the earlier commits.
        workflow = (DONT_CHANGE / "data/workflows/leaks.yml").read_text(encoding="utf-8")
        (base,) = re.findall(r"BASE_SHA: \$\{\{ (.+) \}\}", workflow)
        self.assertEqual(base.split(" || ")[0], "github.event.pull_request.base.sha")
        self.assertEqual(base.split(" || ")[-1], "github.event.before")
        self.assertIn('check_git_leaks.py --since "$BASE_SHA"', workflow)

    def test_the_leak_check_skips_only_existing_launcher_files_with_sample_keys(self):
        # Without this allowlist, the first push of every new app fails on the launcher's own files.
        workflow = (DONT_CHANGE / "data/workflows/leaks.yml").read_text(encoding="utf-8")
        self.assertIn("--config=code/pyapp/DONT_CHANGE/data/gitleaks.toml", workflow)
        text = (DONT_CHANGE / "data/gitleaks.toml").read_text(encoding="utf-8")
        self.assertIn("useDefault = true", text)
        patterns = re.findall(r"^    '''(.+)''',$", text, flags=re.MULTILINE)
        self.assertEqual(len(patterns), 4)
        for pattern in patterns:
            with self.subTest(pattern=pattern):
                self.assertRegex(pattern, r"^\^code/pyapp/DONT_CHANGE/[\w/\\.-]+\$$")
                path = pattern[1:-1].replace("\\.", ".")
                self.assertTrue((DONT_CHANGE.parents[2] / path).is_file(), path)

    def test_app_checks_can_be_enabled_alongside_leaks(self):
        def enable_both(text: str):
            return text + 'github_actions = ["leaks", "checks"]\r\n'

        with support.temporary_settings(enable_both) as (_, load), tempfile.TemporaryDirectory() as folder:
            settings = load()
            settings_validation.validate(settings)
            source = DONT_CHANGE / "data/workflows"
            target = Path(folder) / ".github/workflows"
            self.assertEqual(
                sync_app_workflows(settings.github_actions, str(source), str(target)), (["leaks", "checks"], [])
            )
            self.assertEqual((target / "pyapp-app-checks.yml").read_bytes(), (source / "checks.yml").read_bytes())
            self.assertEqual(sync_app_workflows(["leaks"], str(source), str(target)), ([], ["checks"]))
            self.assertTrue((target / "pyapp-app-leaks.yml").is_file())
            self.assertFalse((target / "pyapp-app-checks.yml").exists())

    def test_the_compile_workflow_builds_attests_and_publishes_tags(self):
        text = (DONT_CHANGE / "data/workflows/compile.yml").read_text(encoding="utf-8")
        self.assertIn(r"run.bat dev compile-app --github < NUL", text)
        self.assertIn("actions/attest-build-provenance@", text)
        self.assertIn("id-token: write", text)
        self.assertIn("gh release upload", text)
        self.assertIn('tags: ["v*"]', text)
        # Nuitka gets permission to download in CI only, where nobody can answer its questions.
        from pyapp.DONT_CHANGE.scripts.dev_tools.compiling import compilation

        def command() -> List[str]:
            return compilation.build_command("python", Path("main.py"), True, [], Path("out"))

        with mock.patch.dict(os.environ, {"CI": "true"}):
            self.assertIn("--assume-yes-for-downloads", command())
        with mock.patch.dict(os.environ, {"CI": ""}):
            self.assertNotIn("--assume-yes-for-downloads", command())

    def test_only_the_job_without_the_apps_packages_may_sign_and_publish(self):
        workflow = (DONT_CHANGE / "data/workflows/compile.yml").read_text(encoding="utf-8")
        build, publish = workflow.split("\n  publish:\n")
        self.assertIn("run.bat dev sync", build)
        self.assertIn("contents: read", build)
        self.assertNotIn(": write", build)
        self.assertIn("id-token: write", publish)
        self.assertNotIn("run.bat", publish)

    @unittest.skipUnless(shutil.which("powershell"), "needs Windows PowerShell")
    def test_license_texts_beside_the_program_are_released_with_it(self):
        workflow = (DONT_CHANGE / "data/workflows/compile.yml").read_text(encoding="utf-8")
        step = workflow.split("- name: Package the build", 1)[1].split("run: |\n", 1)[1]
        script = textwrap.dedent(step.split("\n      - uses:", 1)[0])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for preset, files in (("1-menu", ["App.exe"]), ("2-plain", ["App.exe", "licenses.txt"])):
                onefile = root / "code/pyapp/compilation/output/github-windows" / preset / "onefile"
                onefile.mkdir(parents=True)
                for name in files:
                    (onefile / name).write_text(name, encoding="utf-8")
            (root / "package.ps1").write_text(script, encoding="utf-8")
            environment = {
                **os.environ,
                "GITHUB_REPOSITORY": "me/app",
                "GITHUB_REF_NAME": "v1.0",
                "GITHUB_OUTPUT": str(root / "output.txt"),
            }
            command = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(root / "package.ps1")]
            subprocess.run(command, cwd=root, env=environment, capture_output=True, check=True)  # noqa: S603
            released = sorted(path.name for path in (root / "dist").iterdir())
        start = "app-v1.0-windows"
        self.assertEqual(released, [f"{start}-1-menu.exe", f"{start}-2-plain-licenses.txt", f"{start}-2-plain.exe"])

    @unittest.skipUnless(shutil.which("powershell"), "needs Windows PowerShell")
    def test_a_release_is_published_only_after_its_files_are_uploaded(self):
        # Immutable releases accept no files once published.
        workflow = (DONT_CHANGE / "data/workflows/compile.yml").read_text(encoding="utf-8")
        script = textwrap.dedent(workflow.split("- name: Publish on the tag's release", 1)[1].split("run: |\n", 1)[1])
        fake = textwrap.dedent("""
            function gh {
              Add-Content calls.txt "gh $($args[1]) $($args -like '--draft*')".Trim()
              $global:LASTEXITCODE = [int]($args[1] -eq $env:FAKE_FAILS)
              if ($args[1] -eq 'view') { $env:FAKE_DRAFT }
            }
        """)
        for case, fails, draft, expected in (
            ("missing", "view", "", ["gh view", "gh create --draft", "gh upload", "gh edit --draft=false"]),
            ("saved draft", "", "true", ["gh view", "gh upload"]),
            ("published", "", "false", ["gh view", "gh upload"]),
            ("failed upload", "upload", "false", ["gh view", "gh upload"]),
        ):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as folder:
                (Path(folder) / "dist").mkdir()
                (Path(folder) / "dist/app.exe").write_bytes(b"")
                (Path(folder) / "step.ps1").write_text(fake + script + "\nexit $LASTEXITCODE\n", encoding="utf-8")
                completed = subprocess.run(
                    ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "step.ps1"],  # noqa: S607
                    cwd=folder,
                    env={
                        **os.environ,
                        "GITHUB_REF_NAME": "v1.0.0",
                        "GITHUB_REPOSITORY": "me/app",
                        "FAKE_FAILS": fails,
                        "FAKE_DRAFT": draft,
                    },
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                calls = (Path(folder) / "calls.txt").read_text(encoding="utf-8").splitlines()
                self.assertEqual(calls, expected, completed.stderr)
                self.assertEqual(completed.returncode, int(case == "failed upload"), completed.stderr)
                self.assertEqual("::notice::" in completed.stdout, case == "saved draft")

    def test_the_default_generates_main_checks_and_leaks(self):
        source = DONT_CHANGE / "data/workflows"
        with support.temporary_settings() as (_, load), tempfile.TemporaryDirectory() as folder:
            settings = load()
            settings_validation.validate(settings)
            target = Path(folder)
            self.assertEqual(
                sync_app_workflows(settings.github_actions, str(source), str(target)),
                (["leaks-main", "checks-main"], []),
            )
            self.assertFalse((target / "pyapp-app-compile.yml").exists())
            for name in ("leaks", "checks"):
                self.assertEqual((target / f"pyapp-app-{name}.yml").read_bytes(), (source / f"{name}.yml").read_bytes())

    def test_app_checker_exclusions_must_be_relative_folders(self):
        self.assertEqual(
            config.app_check_excludes([r"code\vendor", "code/tests/fixtures/"]), ["code/vendor", "code/tests/fixtures"]
        )
        for value in (["../outside"], ["D:/absolute"], ["/absolute"], ["code/**"], ["."], "code/vendor"):
            with self.subTest(value=value):
                self.assertIsNone(config.app_check_excludes(value))

    def test_unknown_names_are_reported(self):
        def bad(text: str):
            return text + 'github_actions = ["nope"]\r\n'

        with support.temporary_settings(bad) as (_, load), self.assertRaises(SettingsError) as raised:
            settings_validation.validate(load())
        self.assertIn("github_actions", str(raised.exception))

    def test_each_workflow_accepts_one_scope(self):
        with support.temporary_settings() as (_, load):
            settings = SimpleNamespace(**vars(load()))
            settings.github_actions = ["leaks-all", "checks-main", "compile-main", "updates-monthly"]
            settings_validation.validate(settings)
            settings.github_actions.append("leaks-main")
            with self.assertRaisesRegex(SettingsError, "choose one variant per workflow"):
                settings_validation.validate(settings)


class UpdatesIssueTests(unittest.TestCase):
    """updates-monthly: one issue that is opened, updated and closed, but never opened again against its owner."""

    REPORT = "<!-- pyapp-package-updates: numpy 1 to 2 -->\ntable\n"

    def run_with(self, report: str, *issues: Dict[str, Any]):
        """Returns the answer and the gh commands after the list, each with its input."""
        calls: List[Tuple[List[str], str]] = []

        def gh(arguments: List[str], text: str) -> str:
            calls.append((arguments, text))
            if arguments[1] != "list":
                return "https://github.com/me/app/issues/9\n"
            # GitHub returns no issues for other spellings, such as --app github-actions.
            found = arguments[2:4] == ["--author", "github-actions[bot]"]
            return json.dumps(issues if found else [])

        answer = package_updates_issue.update_issue(report, gh)
        return answer, [(arguments[1:3], text) for arguments, text in calls[1:]]

    @staticmethod
    def issue(number: int, state: str, body: str) -> Dict[str, Any]:
        return {"number": number, "state": state, "body": body}

    def test_a_first_issue_is_opened_and_other_issues_are_ignored(self):
        answer, calls = self.run_with(self.REPORT, self.issue(3, "OPEN", "Something else"))
        self.assertIn("issues/9", answer)
        self.assertEqual(calls, [(["create", "--title"], self.REPORT.strip())])

    def test_an_open_issue_is_updated_only_when_its_text_changed(self):
        same = self.issue(4, "OPEN", self.REPORT.replace("\n", "\r\n"))  # GitHub may change the line endings
        self.assertEqual(self.run_with(self.REPORT, same)[1], [])
        changed = self.REPORT.replace("table", "new table")
        self.assertEqual(self.run_with(changed, same)[1], [(["edit", "4"], changed.strip())])

    def test_the_issue_closes_when_nothing_is_newer(self):
        self.assertEqual(self.run_with("", self.issue(4, "OPEN", self.REPORT))[1], [(["close", "4"], "")])
        self.assertEqual(self.run_with("", self.issue(4, "CLOSED", self.REPORT))[1], [])
        self.assertEqual(self.run_with("")[1], [])

    def test_an_issue_closed_by_hand_returns_only_for_other_versions(self):
        older = self.issue(2, "CLOSED", self.REPORT.replace("to 2", "to 1.5"))
        closed = self.issue(4, "CLOSED", self.REPORT)
        self.assertEqual(self.run_with(self.REPORT.replace("table", "other dependencies"), older, closed)[1], [])
        newer = self.REPORT.replace("to 2", "to 3")
        self.assertEqual(self.run_with(newer, older, closed)[1], [(["create", "--title"], newer.strip())])

    def test_only_the_job_without_the_apps_packages_may_write_issues(self):
        workflow = (DONT_CHANGE / "data/workflows/updates.yml").read_text(encoding="utf-8")
        check, issue = workflow.split("\n  issue:\n")
        self.assertIn("dev list-packages --updates-report", check)
        self.assertNotIn(": write", check)
        self.assertIn("issues: write", issue)
        self.assertNotIn("run.bat", issue)
        (script,) = re.findall(r"python3 (\S+)", issue)
        self.assertTrue((DONT_CHANGE.parents[2] / script).is_file(), script)


if __name__ == "__main__":
    unittest.main()
