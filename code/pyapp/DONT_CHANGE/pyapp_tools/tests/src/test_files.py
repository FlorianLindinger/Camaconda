"""Static checks of the shipped batch, settings and config files, the READMEs and the test groups (any OS)."""

import ast
import re
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Dict, List, Set

from project_location import CODE, DONT_CHANGE, PROJECT_ROOT

# A copy of the files outside DONT_CHANGE: its relative paths are only right once it is copied there.
PROJECT_FILES_COPY = DONT_CHANGE / "data" / "files"


def batch_files(root: Path = PROJECT_ROOT):
    app = root / "code" / "pyapp"
    files = list(root.glob("*.cmd")) + list(app.rglob("*.cmd")) + list(app.rglob("*.bat"))
    return [
        f
        for f in files
        if not {".venv", "tmp"}.intersection(f.relative_to(root).parts) and PROJECT_FILES_COPY not in f.parents
    ]


class LauncherFileTests(unittest.TestCase):
    def test_batch_and_settings_files_use_crlf(self):
        # The settings files are opened in Notepad and edited by the launcher, which keeps CRLF.
        settings = [CODE / "pyapp" / "developer_settings.py", DONT_CHANGE / "data" / "developer_settings_default.py"]
        for path in batch_files() + settings:
            raw = path.read_bytes()
            self.assertEqual(raw.count(b"\n"), raw.count(b"\r\n"), f"{path.name} must use CRLF line endings")

    def test_referenced_scripts_exist(self):
        pattern = re.compile(r'(?:PYAPP_ENTRY_SCRIPT=|call ")%{1,2}~dp0([^"%]+?\.(?:py|bat|cmd))', re.IGNORECASE)
        checked = 0
        for path in batch_files():
            for relative in pattern.findall(path.read_text(encoding="utf-8", errors="replace")):
                if "tmp" in relative.replace("\\", "/").split("/"):
                    continue  # created at runtime
                target = (path.parent / relative.replace("\\", "/")).resolve()
                self.assertTrue(target.is_file(), f'{path.name} refers to missing "{relative}"')
                checked += 1
        self.assertGreater(checked, 20)

    def test_the_file_tables_name_existing_files(self):
        """The READMEs describe every file; a rename must not leave them pointing at nothing."""
        # The tables name files relative to the folder their section is about.
        bases = [
            DONT_CHANGE / folder
            for folder in (
                "",
                "scripts",
                "scripts/actions",
                "scripts/runtime",
                "scripts/bootstrap",
                "scripts/desktop",
                "scripts/github",
                "scripts/compiled",
                "scripts/standalone",
                "scripts/dev_tools",
                "scripts/dev_tools/compiling",
                "scripts/settings",
                "scripts/app_api",
                "scripts/env",
                "B",
                "data",
            )
        ]
        missing = []
        for line in (DONT_CHANGE / "README.md").read_text(encoding="utf-8").splitlines():
            first_cell = line.split("|")[1] if line.startswith("| `") else ""
            for quoted in re.findall(r"`([^`]+)`", first_cell):
                name = quoted.rstrip("/")
                if not re.fullmatch(r"[\w.-]+(/[\w.-]+)*", name) or ("." not in name and "/" not in name):
                    continue  # not a path: a shortcut name, a placeholder, ...
                if name.startswith("tmp"):
                    continue  # created at runtime
                if not any((base / name).exists() for base in bases):
                    missing.append(name)
        self.assertEqual(missing, [], "named in DONT_CHANGE/README.md, but not found")
        from groups import all_test_files

        readme = (DONT_CHANGE / "pyapp_tools" / "tests" / "README.md").read_text(encoding="utf-8")
        listed = set(re.findall(r"(?m)^\| `(test_\w+\.py)`", readme))
        self.assertEqual(listed, {path.name for path in all_test_files()}, "tests/README.md file table")

    def test_messages_and_comments_name_existing_files_and_folders(self):
        """Setup once told people to restore a backup folder by a name that no backup has."""
        name = re.compile(r"(?<![\w.%\\/-])((?:code[\\/]+pyapp|DONT_CHANGE|scripts)[\\/][\w.\\/-]*\w)")
        code = DONT_CHANGE.parent.parent
        roots = (code.parent, DONT_CHANGE.parent, DONT_CHANGE)
        shipped = [
            path
            for pattern in ("scripts/**/*.py", "scripts/**/*.bat", "B/*.bat", "*.py")
            for path in DONT_CHANGE.glob(pattern)
        ] + list(code.parent.glob("*.cmd"))
        # Files made on the user's PC: a batch file or a Python path has to name them, e.g. DIR / "backups".
        batch = "\n".join(path.read_text(encoding="utf-8") for path in shipped if path.suffix == ".bat")
        python = "\n".join(path.read_text(encoding="utf-8") for path in shipped if path.suffix == ".py")
        made = {part.lower() for part in re.findall(r"\\([\w.-]+)", batch)}
        made.update(re.findall(r'/ "([\w.-]+)"', python))
        made.update(re.findall(r'"(?:[\w.]*\\\\)*([\w.-]+)"', (DONT_CHANGE / "pyapp_settings.py").read_text("utf-8")))
        problems = []
        for path in shipped:
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if line.startswith("OLD_"):  # where an earlier launcher had it
                    continue
                for found in name.findall(line):
                    relative = re.sub(r"[\\/]+", "/", found)
                    # The pattern stops at a space, as in "Open Developer Tools Menu.cmd".
                    shipped_name = any(
                        (root / relative).exists() or any((root / relative).parent.glob((root / relative).name + " *"))
                        for root in roots
                    )
                    if not shipped_name and relative.rsplit("/", 1)[-1] not in made:
                        problems.append(f"{path.name}:{number}: {found}")
        self.assertEqual(problems, [])

    def test_runner_and_every_tool_have_a_main(self):
        self.assertIn(
            "..\\entrypoint.py", (DONT_CHANGE / "scripts" / "bootstrap" / "run.bat").read_text(encoding="utf-8")
        )
        for tool in [
            *list((DONT_CHANGE / "scripts" / "actions").glob("*.py")),
            DONT_CHANGE / "scripts" / "dev_tools" / "main.py",
        ]:
            self.assertRegex(tool.read_text(encoding="utf-8"), r"\ndef main\(", tool.name)

    def test_bootstrap_and_launcher_agree_on_the_environment_folder(self):
        settings = (DONT_CHANGE / "pyapp_settings.py").read_text(encoding="utf-8")
        self.assertIn('GENERATED_DIR = make_abs("..\\\\generated")', settings)
        script = (DONT_CHANGE / "scripts" / "bootstrap" / "runtime_base.py").read_text(encoding="utf-8")
        self.assertIn('GENERATED_DIR = BACKEND_DIR / "generated"', script)
        batch = (DONT_CHANGE / "scripts" / "bootstrap" / "ensure_runtime.bat").read_text(encoding="utf-8")
        self.assertIn("..\\..\\generated\\.python-version", batch)

    def test_the_runtime_cache_stamp_names_every_bootstrap_setting(self):
        from pyapp.DONT_CHANGE.scripts.settings.config import BOOTSTRAP_SETTINGS

        batch = (DONT_CHANGE / "scripts" / "bootstrap" / "ensure_runtime.bat").read_text(encoding="utf-8")
        self.assertEqual(sorted(re.findall(r'if "%%A"=="(\w+)"', batch)), sorted(BOOTSTRAP_SETTINGS))

    def test_the_bootstrap_avoids_what_antivirus_programs_distrust(self):
        for name in ("resolve_runtime.py", "runtime_base.py", "runtime_uv.py", "ensure_runtime.bat", "run.bat"):
            text = (DONT_CHANGE / "scripts" / "bootstrap" / name).read_text(encoding="utf-8").lower()
            for pattern in ("| iex", "invoke-expression", "certutil.exe -", "dllimport"):
                self.assertNotIn(pattern, text, f"{name} uses {pattern}")

    def test_the_setup_runs_no_powershell_script(self):
        for name in ("resolve_runtime.bat", "ensure_runtime.bat", "run.bat"):
            text = (DONT_CHANGE / "scripts" / "bootstrap" / name).read_text(encoding="utf-8").lower()
            self.assertNotIn("executionpolicy", text, name)
            self.assertNotIn(".ps1", text, name)

    def test_the_app_runs_in_utf8_mode(self):
        from pyapp.DONT_CHANGE.scripts.env.venv import APP_PYTHON_FLAGS

        self.assertEqual(APP_PYTHON_FLAGS[APP_PYTHON_FLAGS.index("-X") + 1], "utf8")

    def test_changelog_names_the_launcher_version(self):
        settings_text = (DONT_CHANGE / "pyapp_settings.py").read_text(encoding="utf-8")
        version = re.search(r'^LAUNCHER_VERSION = "(\d+\.\d+\.\d+)"', settings_text, re.MULTILINE)
        self.assertIsNotNone(version, "LAUNCHER_VERSION missing in pyapp_settings.py")
        changelog = (DONT_CHANGE / "CHANGELOG.md").read_text(encoding="utf-8")
        newest = re.search(r"^## (\d+\.\d+\.\d+)", changelog, re.MULTILINE)
        self.assertIsNotNone(newest, "CHANGELOG.md has no version heading")
        self.assertEqual(newest.group(1), version.group(1), "the newest CHANGELOG.md entry must match LAUNCHER_VERSION")


# Folders whose README files are not the project's documentation (installed or generated content).
SKIPPED_PARTS = {".git", ".venv", "node_modules", "tmp", "__pycache__", ".ruff_cache", "site-packages"}
MARKDOWN_LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")


def readme_files(root: Path = PROJECT_ROOT):
    return [
        path
        for path in root.rglob("README.md")
        if not SKIPPED_PARTS.intersection(path.relative_to(root).parts) and PROJECT_FILES_COPY not in path.parents
    ]


def heading_anchors(text: str):
    """The #anchors GitHub gives a document's headings (lowercase, punctuation dropped, "-" for spaces)."""
    anchors: Set[str] = set()
    seen: Dict[str, int] = {}
    for heading in re.findall(r"(?m)^#{1,6}\s+(.+?)\s*#*\s*$", re.sub(r"```.*?```", "", text, flags=re.DOTALL)):
        slug = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading)  # a link in a heading keeps its text
        slug = re.sub(r"[^\w\- ]", "", re.sub(r"<[^>]+>", "", slug).strip().lower()).replace(" ", "-")
        count = seen.get(slug, 0)
        seen[slug] = count + 1
        anchors.add(slug if count == 0 else f"{slug}-{count}")  # GitHub numbers repeated headings
    return anchors


class StandaloneTests(unittest.TestCase):
    def test_standalone_modules_need_nothing_but_the_standard_library_and_each_other(self):
        # scripts/standalone promises: copy a file (plus the siblings it names) anywhere and it works.
        # So no launcher imports and no packages; siblings only by relative import, named in the
        # docstring; and a file that runs as a script imports no siblings (relative imports need a package).
        folder = DONT_CHANGE / "scripts" / "standalone"
        files = sorted(folder.glob("*.py"))
        siblings = {path.stem for path in files}
        self.assertGreater(len(files), 1)
        stdlib = getattr(sys, "stdlib_module_names", None)  # Python 3.10+
        for path in files:
            text = path.read_text(encoding="utf-8")
            tree = ast.parse(text)
            docstring = ast.get_docstring(tree) or ""
            runs_as_script = 'if __name__ == "__main__":' in text
            with self.subTest(path.name):
                self.assertIn("Standalone:", docstring, "the docstring states the promise")
                for node in ast.walk(tree):
                    where = f"{path.name}:{getattr(node, 'lineno', 0)}"
                    if isinstance(node, ast.ImportFrom) and node.level:
                        self.assertEqual(node.level, 1, f"{where}: only siblings in this folder")
                        self.assertFalse(runs_as_script, f"{where}: a file run as a script cannot import siblings")
                        used = [node.module] if node.module else [alias.name for alias in node.names]
                        for name in used:
                            self.assertIn(name, siblings, f"{where}: no sibling {name}.py")
                            self.assertIn(f"{name}.py", docstring, f"{where}: name {name}.py in the docstring")
                        continue
                    if isinstance(node, ast.ImportFrom):
                        names = [node.module or ""]
                    elif isinstance(node, ast.Import):
                        names = [alias.name for alias in node.names]
                    else:
                        continue
                    for name in names:
                        top = name.split(".")[0]
                        self.assertNotEqual(top, "pyapp", f"{where}: imports the launcher")
                        self.assertNotIn(top, siblings, f"{where}: import siblings relatively (from . import {top})")
                        if stdlib is not None:
                            self.assertIn(top, stdlib, f"{where}: {name} is not standard library")

    def test_the_browser_terminal_imports_nothing_outside_its_folder(self):
        # Its README promises that the copied folder works in other projects.
        folder = DONT_CHANGE / "browser_terminal"
        own = {path.stem for path in folder.glob("*.py")}
        allowed = own | set(getattr(sys, "stdlib_module_names", ()))  # Python 3.10+
        for path in sorted(folder.glob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                names: List[str] = []
                if isinstance(node, ast.ImportFrom):
                    self.assertLessEqual(node.level, 1, f"{path.name}:{node.lineno} leaves the folder")
                    names = [] if node.level else [node.module or ""]
                elif isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                for name in names:
                    top = name.split(".")[0]
                    with self.subTest(path.name, name=name):
                        self.assertNotIn(top, ("pyapp", "scripts", "pyapp_settings"))
                        if len(allowed) > len(own):
                            self.assertIn(top, allowed)

    def test_the_toolkit_imports_only_its_packages_and_itself(self):
        # Apps without PySide6 have this folder too, and its README promises that a copy of it works.
        folder = DONT_CHANGE / "toolkit"
        stdlib = getattr(sys, "stdlib_module_names", None)  # Python 3.10+
        files = [*folder.glob("*.py"), *(folder / "tests").glob("*.py")]
        self.assertGreater(len(files), 10)
        for path in files:
            in_tests = path.parent != folder
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                names: List[str] = []
                if isinstance(node, ast.ImportFrom):
                    self.assertLessEqual(
                        node.level, 2 if in_tests else 1, f"{path.name}:{node.lineno} leaves the folder"
                    )
                    names = [] if node.level else [node.module or ""]
                elif isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                for name in names:
                    top = name.split(".")[0]
                    if top not in ("PySide6", "shiboken6", "numpy") and not (in_tests and top == "pytest"):
                        with self.subTest(path.name, name=name):
                            self.assertNotIn(top, ("pyapp", "pyapp_api", "toolkit", "scripts"))
                            if stdlib is not None:
                                self.assertIn(top, stdlib)

    def test_the_launcher_never_loads_the_toolkit(self):
        # It needs packages that most apps do not have.
        for path in [DONT_CHANGE / "app_api.py", *(DONT_CHANGE / "scripts").rglob("*.py")]:
            self.assertNotRegex(path.read_text(encoding="utf-8"), r"(import|from)\s+\S*\btoolkit\b", path.name)


class ReadmeLinkTests(unittest.TestCase):
    def test_only_tmp_inside_the_checkout_is_ignored(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "tmp" / "project"
            (root / "tmp").mkdir(parents=True)
            (root / "README.md").touch()
            (root / "tmp" / "README.md").touch()
            self.assertEqual(readme_files(root), [root / "README.md"])
            app = root / "code" / "pyapp"
            (app / "tmp").mkdir(parents=True)
            (app / "run.cmd").touch()
            (app / "tmp" / "scratch.cmd").touch()
            self.assertEqual(batch_files(root), [app / "run.cmd"])

    def test_links_in_the_guides_point_to_existing_files_and_headings(self):
        import urllib.parse

        guides = [path for path in (PROJECT_ROOT / "code" / "pyapp").glob("*.md") if path.name != "README.md"]
        files = [*readme_files(), *guides]
        self.assertGreaterEqual(len(files), 5)
        broken = []
        for readme in files:
            text = re.sub(r"```.*?```", "", readme.read_text(encoding="utf-8"), flags=re.DOTALL)  # not code examples
            for target in MARKDOWN_LINK.findall(text):
                if re.match(r"[a-z][a-z0-9+.-]*:", target):
                    continue  # https:, mailto:, ...: not checked offline
                path, _, anchor = target.partition("#")
                document = (readme.parent / urllib.parse.unquote(path)).resolve() if path else readme
                if PROJECT_ROOT.resolve() not in document.parents and document != PROJECT_ROOT.resolve():
                    continue  # leaves the repository, e.g. GitHub's ../../archive/... download link
                place = f"{readme.relative_to(PROJECT_ROOT).as_posix()}: {target}"
                if not document.exists():
                    broken.append(place + "  (no such file)")
                elif (
                    anchor
                    and document.suffix == ".md"
                    and anchor not in heading_anchors(document.read_text(encoding="utf-8"))
                ):
                    broken.append(place + "  (no such heading)")
        self.assertEqual(broken, [], "broken links in the guides")

    def test_heading_anchors_follow_github(self):
        # The README headings use an en dash (U+2013), which GitHub drops like other punctuation.
        text = "# Tests, linting and type checking\n## `actions/` \u2013 entry tools\n## Notes\n## Notes\n"
        self.assertEqual(
            heading_anchors(text),
            {"tests-linting-and-type-checking", "actions--entry-tools", "notes", "notes-1"},
        )


class TestFolderTests(unittest.TestCase):
    def test_every_test_file_is_in_exactly_one_group(self):
        from groups import GROUPS, all_test_files

        listed = [name for names in GROUPS.values() for name in names]
        self.assertEqual(len(listed), len(set(listed)), "a file is in more than one group")
        found = [path.name for path in all_test_files()]
        # Groups name files without their folder.
        self.assertEqual(len(found), len(set(found)), "two test folders have a file of the same name")
        self.assertEqual(sorted(listed), sorted(found), "groups.py must list every test file")
        # Each group has its own section in tests/README.md and its own launcher.
        readme = (DONT_CHANGE / "pyapp_tools" / "tests" / "README.md").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"(?m)^### `(\w+)`", readme), list(GROUPS), "tests/README.md group sections")
        for name in GROUPS:
            launcher = DONT_CHANGE / "pyapp_tools" / "tests" / f"run_{name}.bat"
            self.assertIn(f'run_all.bat" {name} ', launcher.read_text(encoding="utf-8"), launcher.name)


class DownloadMarkTests(unittest.TestCase):
    """Setup removes the "Mark of the Web" from the project's scripts, and only from them."""

    @unittest.skipUnless(sys.platform == "win32", "NTFS streams")
    def test_marked_scripts_are_unblocked_and_other_files_left_alone(self):
        import tempfile
        from pathlib import Path

        from pyapp.DONT_CHANGE.scripts.desktop.download_mark import STREAM, remove_download_marks

        mark = "[ZoneTransfer]\nZoneId=3\n"
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "code" / "generated").mkdir(parents=True)
            files = {
                name: root / name
                for name in ("Setup.cmd", "code/main.py", "code/notes.txt", "code/generated/python.exe", "plain.bat")
            }
            for path in files.values():
                path.write_text("x", encoding="utf-8")
            for name in ("Setup.cmd", "code/main.py", "code/notes.txt", "code/generated/python.exe"):
                try:
                    Path(str(files[name]) + STREAM).write_text(mark, encoding="utf-8")
                except OSError:
                    self.skipTest("the temporary folder does not support NTFS streams")
            self.assertEqual(remove_download_marks(root), 2)
            for name, still_marked in (
                ("Setup.cmd", False),
                ("code/main.py", False),
                ("code/notes.txt", True),  # not a type Windows checks
                ("code/generated/python.exe", True),  # skipped folder
            ):
                self.assertEqual(Path(str(files[name]) + STREAM).exists(), still_marked, name)
            self.assertEqual(remove_download_marks(root), 0)


if __name__ == "__main__":
    unittest.main()
