"""Turning a launcher-only download into a project: "Create missing project files.cmd", its Python
tool, and data/project_files, the copy of the template's files it uses (pyapp_tools/src/project_copy.py)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Dict, Tuple
from unittest import mock

import support  # noqa: F401 - first: makes the template importable

# isort: split

from project_location import DONT_CHANGE
from pyapp.DONT_CHANGE.scripts.actions import create_project_files as tool
from pyapp.DONT_CHANGE.scripts.config import default_setting_expressions

with mock.patch.object(sys, "path", [str(DONT_CHANGE / "pyapp_tools" / "src"), *sys.path]):
    import project_copy
    import settings_table

BATCH = DONT_CHANGE / "Create missing project files.cmd"


def write_files(folder: Path, files: Dict[str, bytes]) -> Path:
    for name, data in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)
    return folder


class CreateMissingFilesTests(unittest.TestCase):
    def test_missing_files_are_created_and_existing_ones_are_kept(self):
        with tempfile.TemporaryDirectory() as folder:
            root = write_files(Path(folder) / "project", {"code/main.py": b"mine"})
            source = write_files(
                Path(folder) / "project_files",
                {"code/main.py": b"template", "code/tests/test_example.py": b"test", "Setup.cmd": b"@echo off\r\n"},
            )
            result = tool.create_missing_files(source, root)
            self.assertEqual(result.created, ["code/tests/test_example.py", "Setup.cmd"])  # same order on any OS
            self.assertEqual(result.skipped, ["code/main.py"])
            self.assertEqual((root / "code" / "main.py").read_bytes(), b"mine")
            self.assertEqual((root / "Setup.cmd").read_bytes(), b"@echo off\r\n")  # the same bytes

    def test_repair_keeps_existing_issue_shortcuts_in_the_original_folder(self):
        old = "code/pyapp/report/Report app problem.cmd"
        new = "code/pyapp/bugs_and_feature_requests/Report app problem.cmd"
        with tempfile.TemporaryDirectory() as folder:
            source = write_files(Path(folder) / "files", {new: b"template"})
            root = write_files(Path(folder) / "project", {old: b"mine"})
            self.assertEqual(tool.create_missing_files(source, root).created, [])
            self.assertFalse((root / new).exists())
            self.assertEqual((root / old).read_bytes(), b"mine")
            self.assertEqual(tool.create_missing_files(source, Path(folder) / "fresh").created, [new])

    def test_old_build_settings_are_not_joined_by_the_file_that_replaces_them(self):
        with tempfile.TemporaryDirectory() as folder:
            source = write_files(Path(folder) / "files", {tool.BUILD_SETTINGS: b"{}"})
            root = write_files(Path(folder) / "project", {tool.OLD_BUILD_SETTINGS: b"{}"})
            self.assertEqual(tool.create_missing_files(source, root)[:2], ([], [tool.BUILD_SETTINGS]))
            self.assertEqual(tool.create_missing_files(source, Path(folder) / "new").created, [tool.BUILD_SETTINGS])

    def test_an_app_with_a_license_gets_no_second_one(self):
        files = dict.fromkeys(tool.LICENSE_FILES, b"template")
        with tempfile.TemporaryDirectory() as folder:
            source = write_files(Path(folder) / "files", files)
            for name in ("LICENSE.md", "LICENSE", "LICENCE.txt"):
                root = write_files(Path(folder) / name, {name: b"mine"})
                with self.subTest(name=name):
                    self.assertEqual(tool.create_missing_files(source, root).created, [])
            self.assertEqual(tool.create_missing_files(source, Path(folder) / "new").created, list(files))

    def test_an_existing_rule_file_reports_only_the_rules_it_lacks(self):
        template = b"# comment\n* text=auto\n*.cmd text eol=crlf\n\n"
        with tempfile.TemporaryDirectory() as folder:
            source = write_files(Path(folder) / "files", {".gitattributes": template, "a/.gitignore": b".venv/\n"})
            root = write_files(
                Path(folder) / "project", {".gitattributes": b"*  text=auto\n", "a/.gitignore": b".venv/\n"}
            )
            result = tool.create_missing_files(source, root)
            self.assertEqual(result.skipped, [".gitattributes", "a/.gitignore"])
            self.assertEqual(result.missing_rules, {".gitattributes": ["*.cmd text eol=crlf"]})
            self.assertEqual((root / ".gitattributes").read_bytes(), b"*  text=auto\n")  # still not changed


@unittest.skipUnless(shutil.which("git"), "needs Git")
class IgnoredByGitTests(unittest.TestCase):
    """Outside a repository: tempfile folders are assumed not to be inside one."""

    def test_rules_that_drop_a_kept_file_are_reported_with_their_line(self):
        rules = b"/generated/*\n!/generated/uv.lock\n*.lock\n"  # the developer's *.lock comes last
        with tempfile.TemporaryDirectory() as folder:
            root = write_files(Path(folder), {"code/pyapp/.gitignore": rules})
            names = ["code/pyapp/generated/uv.lock", "code/main.py"]
            self.assertEqual(
                tool.ignored_by_git(root, names),
                [tool.IgnoredFile("code/pyapp/generated/uv.lock", "code/pyapp/.gitignore:3: *.lock")],
            )

    def test_an_exception_before_its_rule_does_not_keep_the_file(self):
        with tempfile.TemporaryDirectory() as folder:
            root = write_files(Path(folder), {".gitignore": b"!/generated/uv.lock\n/generated/*\n"})
            self.assertEqual(
                [item.name for item in tool.ignored_by_git(root, ["generated/uv.lock"]) or []], ["generated/uv.lock"]
            )

    def test_the_template_ignores_none_of_its_own_files(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "project"
            shutil.copytree(tool.PROJECT_FILES, root)
            names = [path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()]
            icons = [Path(name).relative_to(tool.PROJECT_ROOT).as_posix() for name in tool.ICON_FILES]
            self.assertEqual(tool.ignored_by_git(root, [*names, *icons, *tool.KEPT_IN_GIT]), [])


class ProjectCopyTests(unittest.TestCase):
    def test_update_adds_replaces_and_removes_until_nothing_differs(self):
        with tempfile.TemporaryDirectory() as folder:
            root = write_files(Path(folder) / "root", {"README.md": b"new", "code/main.py": b"main"})
            copy = write_files(Path(folder) / "copy", {"README.md": b"old", "gone/old.txt": b"x"})
            with mock.patch.object(project_copy, "wanted_files", return_value=["README.md", "code/main.py"]):
                self.assertEqual(project_copy.update(root, copy), (["code/main.py"], ["README.md"], ["gone/old.txt"]))
                self.assertEqual(project_copy.differences(root, copy), ([], [], []))
            self.assertEqual((copy / "README.md").read_bytes(), b"new")
            self.assertFalse((copy / "gone").exists())  # no empty folder is left behind

    def test_the_tool_settings_leave_the_launcher_and_app_settings_alone(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import migration
        from pyapp.DONT_CHANGE.scripts.dev_tools.pytest_support import pytest_config

        self.assertEqual(migration.config_gaps(tool.PROJECT_FILES), [])
        self.assertIsNone(pytest_config(tool.PROJECT_FILES), "the example tests need no pytest download")
        text = (tool.PROJECT_FILES / "code/pyproject.toml").read_text(encoding="utf-8")
        self.assertNotRegex(text, r"(?m)^\[project\]", "name, version and packages are in developer_settings.py")

    def test_the_tool_settings_do_not_override_an_apps_own(self):
        with tempfile.TemporaryDirectory() as folder:
            source = write_files(Path(folder) / "source", {"code/pyproject.toml": b"[tool.ruff]"})
            for own in tool.OWN_TOOL_SETTINGS:
                root = write_files(Path(folder) / own, {own: b""})
                self.assertEqual(tool.create_missing_files(source, root)[:2], ([], ["code/pyproject.toml"]), own)
            self.assertEqual(tool.create_missing_files(source, Path(folder) / "new")[:2], (["code/pyproject.toml"], []))

    def test_the_icons_are_left_out(self):
        self.assertTrue(project_copy._left_out("code/pyapp/icons/stop.ico"))
        self.assertFalse(project_copy._left_out("code/pyapp/icons/icon.png"))

    def test_the_settings_table_lists_every_setting_and_is_current(self):
        source = settings_table.DEFAULTS.read_text(encoding="utf-8")
        page = settings_table.table(source)
        names = default_setting_expressions(str(settings_table.DEFAULTS))
        self.assertEqual([name for name in names if f"\n| `{name}` | " not in page], [])
        rows = [line for line in page.splitlines() if line.startswith("| `")]
        self.assertEqual([row for row in rows if len(re.findall(r"(?<!\\)\|", row)) != 4], [])
        if project_copy.is_template():
            self.assertTrue(settings_table.current(), "run pyapp_tools/maintain/update_project_files.bat")

    def test_setup_keeps_the_settings_explanation_current(self):
        from pyapp.DONT_CHANGE.scripts.actions import setup

        original = tool.PROJECT_FILES / "code" / "pyapp" / settings_table.TABLE.name
        with tempfile.TemporaryDirectory() as folder:
            page = Path(folder) / original.name
            for before in (None, "from an older launcher"):
                with self.subTest(before=before):
                    if before is not None:
                        page.write_text(before, encoding="utf-8")
                    setup._refresh_settings_explanation(Path(folder))
                    self.assertEqual(page.read_text(encoding="utf-8"), original.read_text(encoding="utf-8"))

    @unittest.skipUnless(project_copy.is_template(), "an app: its files differ from the template's copy")
    @unittest.skipUnless((DONT_CHANGE.parents[2] / ".git").exists(), "not a Git checkout")
    def test_the_copy_matches_the_files_outside_dont_change(self):
        self.assertEqual(
            project_copy.differences(),
            ([], [], []),
            "data/project_files is out of date: run pyapp_tools/maintain/update_project_files.bat",
        )


@unittest.skipUnless(os.name == "nt", "Windows batch file")
class MovingTests(unittest.TestCase):
    """Only the move: without data/project_files the batch file stops before starting Python."""

    def run_batch(self, launcher: Path) -> Tuple[int, str]:
        launcher.mkdir(parents=True)
        shutil.copyfile(BATCH, launcher / BATCH.name)
        # cmd.exe with a batch file the test copied into its own temporary folder.
        completed = subprocess.run(  # noqa: S603
            ["cmd.exe", "/d", "/c", str(launcher / BATCH.name)],  # noqa: S607
            cwd=str(launcher),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            env={**os.environ, "PYAPP_ENTRYPOINT_NO_PAUSE": "1"},
            timeout=60,
            check=False,
        )
        return completed.returncode, completed.stdout + completed.stderr

    def assert_moved(self, start: str, expected: str) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "My (App)"  # parentheses: batch blocks must not break on them
            code, output = self.run_batch(root / start)
            self.assertFalse((root / start).exists(), output)
            self.assertTrue((root / expected / BATCH.name).is_file(), output)
            self.assertIn("project_files", output)  # the moved copy ran and found no project files
            self.assertEqual(code, 1, output)

    def test_a_loose_folder_moves_into_a_new_code_pyapp(self):
        self.assert_moved("DONT_CHANGE", "code/pyapp/DONT_CHANGE")

    def test_inside_code_only_pyapp_is_added(self):
        self.assert_moved("code/DONT_CHANGE", "code/pyapp/DONT_CHANGE")

    def test_a_renamed_folder_gets_its_name_back(self):
        self.assert_moved("code/pyapp/DONT_CHANGE-1.0.0", "code/pyapp/DONT_CHANGE")

    def test_in_place_nothing_moves(self):
        with tempfile.TemporaryDirectory() as folder:
            launcher = Path(folder) / "code" / "pyapp" / "DONT_CHANGE"
            code, output = self.run_batch(launcher)
            self.assertTrue((launcher / BATCH.name).is_file(), output)
            self.assertNotIn("Moving", output)
            self.assertIn("project_files", output)
            self.assertEqual(code, 1, output)

    def test_an_existing_launcher_is_not_replaced(self):
        with tempfile.TemporaryDirectory() as folder:
            existing = Path(folder) / "code" / "pyapp" / "DONT_CHANGE"
            existing.mkdir(parents=True)
            code, output = self.run_batch(Path(folder) / "DONT_CHANGE")
            self.assertTrue((Path(folder) / "DONT_CHANGE" / BATCH.name).is_file(), output)
            self.assertEqual(list(existing.iterdir()), [])
            self.assertIn("already exists", output)
            self.assertEqual(code, 1, output)


@unittest.skipUnless(os.name == "nt", "batch files need Windows")
class SetupFileTests(unittest.TestCase):
    """Setup names what is missing, before any Python runs."""

    def run_setup(self, files: Tuple[str, ...]) -> str:
        """The output of Setup in a project folder that has only empty `files` and the real run.bat if named."""
        setup = next(DONT_CHANGE.parents[2].glob("Setup*.cmd"))
        with tempfile.TemporaryDirectory(prefix="setup (1) ") as folder:
            root = write_files(Path(folder), dict.fromkeys(files, b""))
            shutil.copyfile(setup, root / "setup.cmd")
            if "code/pyapp/DONT_CHANGE/B/run.bat" in files:
                shutil.copyfile(DONT_CHANGE / "B" / "run.bat", root / "code/pyapp/DONT_CHANGE/B/run.bat")
            completed = subprocess.run(  # noqa: S603 - the fixed command line of this test
                [os.environ["COMSPEC"], "/d", "/c", ".\\setup.cmd"],
                cwd=folder,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=30,
                check=False,
            )
        self.assertEqual(completed.returncode, 1, completed.stdout)
        return completed.stdout

    def test_smoke_setup_names_what_is_missing(self):
        launcher = "code/pyapp/DONT_CHANGE/"
        needed = (
            "B/run.bat",
            "scripts/bootstrap/run.bat",
            "scripts/entrypoint.py",
            "scripts/actions/setup.py",
            "pyapp_settings.py",
            "data/developer_settings_default.py",
        )
        complete = tuple(launcher + name for name in needed)
        self.assertIn("Extract the ZIP first", self.run_setup(()))  # opened inside a ZIP, only this file is unpacked
        self.assertIn("The launcher is missing", self.run_setup(("code/main.py",)))
        for name in needed[1:]:
            with self.subTest(name=name):
                self.assertTrue((DONT_CHANGE / name).is_file())
                output = self.run_setup(tuple(item for item in complete if item != launcher + name))
                self.assertIn("Missing: " + name.replace("/", "\\"), output)
        self.assertIn('developer_settings.py" is missing', self.run_setup(complete))


if __name__ == "__main__":
    unittest.main()
