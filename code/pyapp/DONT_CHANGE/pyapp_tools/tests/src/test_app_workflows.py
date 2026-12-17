"""The github_actions setting: Setup creates, updates and removes only its own workflow files."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import List
from unittest import mock

import support
from project_location import DONT_CHANGE

# isort: split

from pyapp.DONT_CHANGE.scripts import config
from pyapp.DONT_CHANGE.scripts.errors import SettingsError
from pyapp.DONT_CHANGE.scripts.github.app_workflows import sync_app_workflows, wanted_workflows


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
                config.validate(load())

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
            sync_app_workflows(["compile-all"], str(source), str(target))
            self.assertEqual(path.read_bytes(), (source / "compile.yml").read_bytes())

    def test_app_checks_can_be_enabled_alongside_leaks(self):
        def enable_both(text: str):
            return text + 'github_actions = ["leaks", "checks"]\r\n'

        with support.temporary_settings(enable_both) as (_, load), tempfile.TemporaryDirectory() as folder:
            settings = load()
            config.validate(settings)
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
        self.assertIn(r"run.bat dev compile-app < NUL", text)
        self.assertIn("actions/attest-build-provenance@", text)
        self.assertIn("id-token: write", text)
        self.assertIn("gh release upload", text)
        self.assertIn('tags: ["v*"]', text)
        # Nuitka gets permission to download in CI only, where nobody can answer its questions.
        from pyapp.DONT_CHANGE.scripts.dev_tools import compilation

        def command() -> List[str]:
            return compilation.build_command("python", Path("main.py"), "standalone", True, [], Path("out"))

        with mock.patch.dict(os.environ, {"CI": "true"}):
            self.assertIn("--assume-yes-for-downloads", command())
        with mock.patch.dict(os.environ, {"CI": ""}):
            self.assertNotIn("--assume-yes-for-downloads", command())

    def test_the_default_generates_main_checks_and_leaks(self):
        source = DONT_CHANGE / "data/workflows"
        with support.temporary_settings() as (_, load), tempfile.TemporaryDirectory() as folder:
            settings = load()
            config.validate(settings)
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
            config.validate(load())
        self.assertIn("github_actions", str(raised.exception))

    def test_each_workflow_accepts_one_scope(self):
        with support.temporary_settings() as (_, load):
            settings = SimpleNamespace(**vars(load()))
            settings.github_actions = ["leaks-all", "checks-main", "compile-main"]
            config.validate(settings)
            settings.github_actions.append("leaks-main")
            with self.assertRaisesRegex(SettingsError, "choose one variant per workflow"):
                config.validate(settings)


if __name__ == "__main__":
    unittest.main()
