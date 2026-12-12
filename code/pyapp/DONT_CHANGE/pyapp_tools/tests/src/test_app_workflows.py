"""The github_actions setting: Setup creates, updates and removes only its own workflow files."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from typing import List
from unittest import mock

import support
from project_location import DONT_CHANGE

# isort: split

from pyapp.DONT_CHANGE.scripts import config
from pyapp.DONT_CHANGE.scripts.errors import SettingsError
from pyapp.DONT_CHANGE.scripts.github.app_workflows import sync_app_workflows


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
        for name in config.APP_WORKFLOWS:
            self.assertTrue((DONT_CHANGE / "data" / "workflows" / f"{name}.yml").is_file(), name)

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

    def test_the_default_is_off(self):
        with support.temporary_settings() as (_, load):
            self.assertEqual(load().github_actions, [])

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


if __name__ == "__main__":
    unittest.main()
