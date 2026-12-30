"""release-app: the version, the changelog entry, and the commit and tag in a real Git repository."""

import contextlib
import datetime
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import types
import unittest
from pathlib import Path
from typing import List, Tuple
from unittest import mock

import project_location  # noqa: F401  # makes this checkout's code importable
from pyapp.DONT_CHANGE.scripts.dev_tools import package_list, release_app
from pyapp.DONT_CHANGE.scripts.errors import SetupError
from pyapp.DONT_CHANGE.scripts.settings import config

EXAMPLE = "# App changelog\r\n\r\n<!-- Example:\r\n\r\n## 1.2.0 - YYYY-MM-DD\r\n\r\n- Describe.\r\n-->\r\n"


class VersionTest(unittest.TestCase):
    def test_requests(self):
        for current, request, expected in (
            ("1.2.3", "patch", "1.2.4"),
            ("1.2.3", "minor", "1.3.0"),
            ("1.2", "major", "2.0.0"),
            ("", "v1.0.0", "1.0.0"),
            ("1.0.0", "1.0.0", "1.0.0"),
        ):
            with self.subTest(current=current, request=request):
                self.assertEqual(release_app.next_version(current, request), expected)
        for current, request in (("1.2.3", "1.2.2"), ("", "patch"), ("1.0.0", "next"), ("1.0.0", "1.1.0; x")):
            with self.subTest(current=current, request=request), self.assertRaises(SetupError):
                release_app.next_version(current, request)


class EntryTest(unittest.TestCase):
    def test_only_the_newest_section_for_this_version_counts(self):
        for heading in (
            "## unreleased",
            "## Unreleased",
            "## 1.2.0",
            "## 1.2.0 - unreleased",
            "## v1.2.0 - 2026-01-02",
        ):
            text = EXAMPLE + heading + "\r\n\r\n- New\r\n\r\n## 1.1.0 - 2026-01-01\r\n\r\n- Old\r\n"
            with self.subTest(heading=heading):
                entry = release_app.find_entry(text, "1.2.0")
                if entry is None:
                    self.fail("entry not found")
                self.assertEqual(entry.notes, "- New")
                self.assertEqual(text[entry.start : entry.end], heading)

    def test_example_empty_and_other_sections_are_no_entry(self):
        for rest in ("", "## unreleased\r\n\r\n## 1.1.0\r\n\r\n- Old\r\n", "## 1.2.10\r\n\r\n- Other\r\n"):
            with self.subTest(rest=rest):
                self.assertIsNone(release_app.find_entry(EXAMPLE + rest, "1.2.0"))

    def test_the_citation_keeps_everything_but_the_version_and_date(self):
        text = (
            "cff-version: 1.2.0\r\nversion: {} # mine\r\ndate-released: {}\r\ndoi: 10.5281/zenodo.1  # all\r\n"
            "references:\r\n  - version: 3.0\r\n    date-released: 2020-01-01\r\n"
        )
        expected = text.format('"1.10.0"', '"2026-01-31"')
        for version, date in (("1.2", "2025-01-01"), ('"1.2.0"', "'2025-01-01'"), ('""', '"2025-01-01"')):
            with self.subTest(version=version, date=date):
                self.assertEqual(release_app.cite_version(text.format(version, date), "1.10.0", "2026-01-31"), expected)
        self.assertEqual(release_app.cite_version("version:\nurl: x\n", "1.0.0", ""), 'version: "1.0.0"\nurl: x\n')
        without = "cff-version: 1.2.0\ntitle: App\n"
        self.assertEqual(release_app.cite_version(without, "1.10.0", "2026-01-31"), without)

    def test_release_page_leaves_out_a_text_too_long_for_an_address(self):
        short = release_app.release_page("me/app", "v1.2.0", "- A & B")
        self.assertEqual(short, "https://github.com/me/app/releases/new?tag=v1.2.0&title=v1.2.0&body=-%20A%20%26%20B")
        self.assertNotIn("body", release_app.release_page("me/app", "v1.2.0", "x" * 9000))


@unittest.skipUnless(shutil.which("git"), "needs Git")
class ReleaseTest(unittest.TestCase):
    def setUp(self) -> None:  # pyrefly: ignore[missing-override-decorator]
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.settings_file = self.root / release_app.SETTINGS_FILE
        self.settings_file.parent.mkdir(parents=True)
        self.settings_file.write_bytes(b'app_version = None  # version\r\ngithub_repository = ""\r\n')
        self.changelog = self.root / "CHANGELOG.md"
        self.changelog.write_bytes(EXAMPLE.encode())
        self.git("init", "-q")
        for name, value in (("user.name", "Test"), ("user.email", "test@example.invalid"), ("commit.gpgsign", "false")):
            self.git("config", name, value)
        self.git("config", "core.autocrlf", "false")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "First feature")
        self.app = types.SimpleNamespace(
            app_version=None, program_name="App", github_repository="me/app", github_actions=[], packages=""
        )
        for target, name, value in (
            (release_app.paths, "SHORTCUT_OUTPUT_DIR", str(self.root)),
            (release_app.paths, "DEV_SETTINGS_PATH", str(self.settings_file)),
            (config, "DEV_SETTINGS_PATH", str(self.settings_file)),
            (release_app, "settings", lambda: self.app),
        ):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def git(self, *arguments: str) -> str:
        # Fixed Git commands in this test's temporary repository.
        return subprocess.run(  # noqa: S603
            ["git", "-C", str(self.root), *arguments],  # noqa: S607
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    def release(self, *answers: bool, version: str = "1.0.0") -> str:
        output = io.StringIO()
        with mock.patch.object(release_app, "confirm", side_effect=answers), contextlib.redirect_stdout(output):
            release_app.cmd_release_app([version])
        return re.sub(r"\x1b\[[0-9;]*m", "", output.getvalue())  # colored with FORCE_COLOR, as on GitHub

    def add_entry(self) -> None:
        self.changelog.write_bytes(EXAMPLE.encode() + "\r\n## unreleased\r\n\r\n- Größer\r\n".encode())

    def test_commits_both_files_and_tags_without_pushing(self):
        self.add_entry()
        with mock.patch.object(release_app.os, "startfile", create=True) as browser:
            output = self.release(True, True)
        today = datetime.date.today().isoformat()
        self.assertTrue(self.changelog.read_bytes().endswith(f"## 1.0.0 - {today}\r\n\r\n- Größer\r\n".encode()))
        self.assertEqual(
            self.settings_file.read_bytes(), b'app_version = "1.0.0"  # version\r\ngithub_repository = ""\r\n'
        )
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(self.git("rev-parse", "v1.0.0"), self.git("rev-parse", "HEAD"))
        self.assertEqual(self.git("log", "-1", "--format=%s"), "Release 1.0.0")
        self.assertIn("git push origin HEAD v1.0.0", output)
        self.assertIn("/me/app/releases/new?tag=v1.0.0", browser.call_args.args[0])
        with self.assertRaisesRegex(SetupError, "already exists"):
            self.release()

    def add_citation(self) -> Path:
        citation = self.root / release_app.CITATION
        citation.write_bytes(b"title: App\r\nversion: 0.9.0\r\ndate-released: 2025-01-01\r\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "Citation")
        return citation

    def test_the_citation_file_is_part_of_the_release_commit(self):
        citation = self.add_citation()
        if os.name == "nt":  # as with hide_root_items
            subprocess.run(["attrib", "+h", str(citation)], check=True)  # noqa: S603, S607
        self.add_entry()
        self.assertIn("CITATION.cff", self.release(True, False))
        today = datetime.date.today().isoformat()
        self.assertEqual(
            citation.read_bytes(), f'title: App\r\nversion: "1.0.0"\r\ndate-released: "{today}"\r\n'.encode()
        )
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertIn("CITATION.cff", self.git("show", "--name-only", "--format=", "v1.0.0"))

    def test_an_empty_repository_setting_is_filled_from_the_git_remote(self):
        self.app.github_repository = ""
        self.git("remote", "add", "origin", "https://github.com/me/app.git")
        self.add_entry()
        self.assertIn("github_repository", self.release(True, False))
        self.assertIn(b'github_repository = "me/app"', self.settings_file.read_bytes())
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_refuses_uncommitted_files_and_a_missing_entry(self):
        with self.assertRaisesRegex(SetupError, "(?s)no entry for 1.0.0.*First feature"):
            self.release()
        self.add_entry()
        (self.root / "new.py").write_text("", encoding="utf-8")
        with self.assertRaisesRegex(SetupError, "new.py"):
            self.release()

    def test_declining_changes_nothing(self):
        self.add_entry()
        before = self.changelog.read_bytes()
        self.release(False)
        self.assertEqual(self.changelog.read_bytes(), before)
        self.assertEqual(self.git("tag"), "")

    def test_newer_package_versions_are_shown_before_the_question(self):
        self.add_entry()
        self.app.packages = "comtypes\npyopengl<4\nnumpy"
        newest = {"comtypes": "1.5.1", "PyOpenGL": "4.0.0", "by-hand": "2"}
        tree = "pyopengl v3.1.10\n"
        answers = {
            "pip": (0, json.dumps([{"name": name, "latest_version": new} for name, new in newest.items()]), ""),
            "lock": (0, "", "Update comtypes v1.5.0 -> v1.5.1\nUpdate pillow v13.0.0 -> v13.1.0\n"),
            "export": (0, "comtypes==1.5.0\nnumpy==2.5.5\npillow==13.0.0\npyopengl==3.1.10\n", ""),
        }

        def uv(arguments: List[str], *, check: bool = True) -> Tuple[int, str, str]:
            return (0, tree, "") if arguments[1] == "tree" else answers[arguments[0]]

        with mock.patch.object(package_list, "run_uv_captured", uv):
            output = self.release(False)
            self.assertRegex(output, r"comtypes +1\.5\.0 +-> 1\.5\.1")
            self.assertRegex(output, r"pyopengl +3\.1\.10 +-> 4\.0\.0 +excluded by your limit <4")
            self.assertRegex(output, r"pillow +13\.0\.0 +-> 13\.1\.0 +dependency")
            self.assertIn('run "upgrade"', output)
            self.assertNotIn("numpy", output)
            self.assertNotIn("by-hand", output)
            answers["pip"], answers["lock"] = (0, "[]", ""), (0, "", "")
            self.assertIn("Every package is at its newest version", self.release(False))
            answers["export"] = (2, "", "no uv.lock")
            self.assertIn("could not be checked", self.release(False))

    def test_a_failed_package_check_does_not_stop_the_release(self):
        self.add_entry()
        self.app.packages = "numpy"
        offline = mock.Mock(return_value=(2, "", "offline"))
        for uv in (offline, mock.Mock(side_effect=SetupError("no uv"))):
            with self.subTest(uv=uv), mock.patch.object(package_list, "run_uv_captured", uv):
                self.assertIn("could not be checked", self.release(False))
        with mock.patch.object(package_list, "run_uv_captured", offline):
            self.release(True, False)
        self.assertEqual(self.git("tag"), "v1.0.0")

    def test_a_refused_commit_restores_the_files(self):
        citation = self.add_citation()
        self.add_entry()
        before = self.changelog.read_bytes()
        hook = self.root / ".git" / "hooks" / "pre-commit"
        hook.parent.mkdir(exist_ok=True)
        hook.write_bytes(b"#!/bin/sh\necho blocked >&2\nexit 1\n")
        hook.chmod(0o755)
        with self.assertRaisesRegex(SetupError, "blocked"):
            self.release(True)
        self.assertEqual(self.changelog.read_bytes(), before)
        self.assertIn(b"None", self.settings_file.read_bytes())
        self.assertIn(b"0.9.0", citation.read_bytes())
        self.assertEqual(self.git("tag"), "")

    def test_the_template_itself_is_refused(self):
        self.git("remote", "add", "origin", f"https://github.com/{release_app.paths.TEMPLATE_REPOSITORY}.git")
        with self.assertRaisesRegex(SetupError, "release.bat"):
            self.release()

    def test_a_compiled_app_is_released_by_its_workflow(self):
        self.add_entry()
        self.app.github_actions = ["compile-all"]
        self.assertIn("GitHub builds the app", self.release(True))

    def test_a_tag_outside_main_is_uploaded_after_the_merge_when_only_main_is_built(self):
        self.add_entry()
        self.app.github_actions = ["compile-main"]
        self.git("branch", "-M", "main")
        self.assertNotIn("Merge it into main", self.release(True))
        self.git("switch", "-q", "-c", "dev")
        self.changelog.write_bytes(EXAMPLE.encode() + b"\r\n## unreleased\r\n\r\n- More\r\n")
        self.app.app_version = "1.0.0"
        output = self.release(True, version="1.1.0")
        self.assertIn('not on the branch "main"', output)
        self.assertNotIn("git push origin HEAD v1.1.0", output)
        self.assertLess(output.index("Merge it into main"), output.index("git push origin v1.1.0"))


if __name__ == "__main__":
    unittest.main()
