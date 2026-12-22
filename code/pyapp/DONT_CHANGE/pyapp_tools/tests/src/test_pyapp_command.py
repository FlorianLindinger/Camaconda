"""The command "pyapp-template" (pyapp_tools/cli): new apps and adding the launcher to a project."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from typing import Dict
from unittest import mock

import support  # noqa: F401 - first: makes the template importable

# isort: split

from project_location import DONT_CHANGE

with mock.patch.object(sys, "path", [str(DONT_CHANGE / "pyapp_tools" / "cli"), *sys.path]):
    import pyapp_template as tool

SETTINGS = (
    b'program_name = "PyApp-Template"\r\nversion = 1\r\nmain_script_path = "..\\\\main.py"\r\n'
    b'user_settings_path = "..\\\\settings.py"\r\n'
    b'python_version = "3.14"\r\npackages = """\r\n\r\n# Packages here\r\n\r\n"""\r\nrequirements_path = ""\r\nlast = """x"""\r\n'
)
TEMPLATE = {
    "README.md": b"template",
    "LICENSE.md": b"template",
    "Setup - run first.cmd": b"@echo off\r\n",
    ".gitignore": b"/*.lnk\n",
    ".gitattributes": b"*.cmd text eol=crlf\n",
    "code/main.py": b"example",
    "code/pyapp/default_settings.py": b"example",
    "code/pyapp_api.py": b"api",
    "code/pyapp/developer_settings.py": SETTINGS,
    "code/pyapp/DONT_CHANGE/B/run.bat": b"@exit /b 0\r\n",
}


def files_in(folder: Path) -> Dict[str, bytes]:
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


class CommandTests(unittest.TestCase):
    def setUp(self):  # pyrefly: ignore[missing-override-decorator]
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.archive = self.root / "template.zip"
        with zipfile.ZipFile(self.archive, "w") as bundle:
            for name, data in TEMPLATE.items():
                bundle.writestr("PyApp-Template/" + name, data)
        self.output = io.StringIO()
        redirect = contextlib.redirect_stdout(self.output)
        redirect.__enter__()
        self.addCleanup(redirect.__exit__, None, None, None)

    def project(self, files: Dict[str, bytes]) -> Path:
        project = self.root / "My Project"
        for name, data in files.items():
            (project / name).parent.mkdir(parents=True, exist_ok=True)
            (project / name).write_bytes(data)
        return project

    def test_smoke_new_creates_the_whole_template_with_the_name(self):
        project = tool.new_app(self.root, "Größe & Co", self.archive)
        files = files_in(project)
        self.assertEqual(set(files), set(TEMPLATE))
        changed = SETTINGS.replace(b'"PyApp-Template"', '"Größe & Co"'.encode())
        self.assertEqual(files["code/pyapp/developer_settings.py"], changed)  # line endings kept too
        self.assertEqual(sorted(path.name for path in self.root.iterdir()), ["Größe & Co", "template.zip"])

    def test_smoke_new_without_a_name_uses_the_default(self):
        with mock.patch.object(Path, "cwd", return_value=self.root), mock.patch.object(tool, "run_setup") as setup:
            self.assertEqual(tool.main(["new", "--zip", str(self.archive)]), 0)
        setup.assert_not_called()
        project = self.root / "App built with PyApp-Template"
        settings = (project / tool.SETTINGS).read_bytes()
        self.assertIn(b'program_name = "App built with PyApp-Template"', settings)

    def test_python_and_packages_are_set_before_the_first_setup(self):
        packages = ["pandas>=2", 'tzdata; sys_platform == "win32"']
        new = tool.new_app(self.root, "App", self.archive, "3.13", packages)
        added = tool.add_launcher(self.project({"code/a.py": b""}), None, None, self.archive, "3.13", packages)
        for project in (new, added):
            data = (project / tool.SETTINGS).read_bytes()
            self.assertNotIn(b"\n", data.replace(b"\r\n", b""))
            settings: Dict[str, object] = {}
            exec(data, settings)  # noqa: S102 - the test's own text
            self.assertEqual(settings["python_version"], "3.13")
            self.assertEqual(str(settings["packages"]).split("\n")[-3:-1], packages)
            self.assertEqual(settings["last"], "x")

    def test_add_uses_the_projects_own_package_list(self):
        listed = b'[project]\nname = "x"\ndependencies = [\n  # the maths\n  "numpy",\n]\n'
        tools_only = b'[project]\nname = "x"\ndependencies = []\n[tool.ruff]\nx = ["y"]\n'
        cases = (
            ({"requirements.txt": b"# mine\r\nnumpy\r\n"}, "../../requirements.txt"),
            ({"code/requirements.txt": b"numpy"}, "../../code/requirements.txt"),
            ({"pyproject.toml": listed, "requirements.txt": b"numpy==2.0"}, "../../pyproject.toml"),
            ({"pyproject.toml": tools_only, "requirements.txt": b"numpy"}, "../../requirements.txt"),
            # Setup offers to copy these: the launcher cannot read them directly.
            ({"requirements.txt": b"-r other.txt\nnumpy\n"}, ""),
            ({"requirements.txt": "numpy".encode("utf-16")}, ""),
            ({"pyproject.toml": listed + b'[tool.uv.sources]\nnumpy = { git = "x" }\n'}, ""),
            ({"pyproject.toml": b'[project]\nname = "x"\n[tool.x]\ndependencies = ["y"]\n'}, ""),
            ({"requirements.txt": b"# none\n"}, ""),
        )
        for files, expected in cases:
            with self.subTest(files=files), tempfile.TemporaryDirectory() as folder:
                self.root = Path(folder).resolve()
                project = self.project({"code/a.py": b"", **files})
                tool.add_launcher(project, None, None, self.archive)
                self.assertIn(f'requirements_path = "{expected}"\r\n'.encode(), (project / tool.SETTINGS).read_bytes())
                self.assertEqual({name: (project / name).read_bytes() for name in files}, files)

    def test_add_refuses_packages_in_two_places(self):
        project = self.project({"code/a.py": b"", "pyproject.toml": b'[project]\ndependencies = ["numpy"]\n'})
        with self.assertRaisesRegex(tool.UserError, "lists the packages"):
            tool.add_launcher(project, None, None, self.archive, packages=["pandas"])
        self.assertFalse((project / "code/pyapp").exists())

    def test_unusable_python_versions_and_packages_create_nothing(self):
        wrong = [("3.7", None), ("2.7.18", None), ('3"', None), ("", None)]
        for python, packages in [*wrong, (None, ['x"""']), (None, ["--index-url"]), (None, ["a\nb"]), (None, [".\\x"])]:
            with self.subTest(python=python, packages=packages), self.assertRaises(tool.UserError):
                tool.new_app(self.root, "App", self.archive, python, packages)
        self.assertEqual([path.name for path in self.root.iterdir()], ["template.zip"])

    def test_new_refuses_an_existing_folder_and_unusable_names(self):
        (self.root / "Taken").mkdir()
        for name in ("Taken", "", " x", "a/b", "..", "a:b", "nul", "CON.txt", "end."):
            with self.subTest(name=name), self.assertRaises(tool.UserError):
                tool.new_app(self.root, name, self.archive)
        self.assertEqual(sorted(path.name for path in self.root.iterdir()), ["Taken", "template.zip"])

    def test_add_keeps_every_file_and_leaves_out_the_example_app(self):
        mine = {"code/app.py": b"mine", "README.md": b"mine", ".gitignore": b"*.lock\n", "code/pyapp_api.py": b"mine"}
        project = self.project(mine)
        tool.add_launcher(project, None, None, self.archive)
        files = files_in(project)
        self.assertEqual({name: files[name] for name in mine}, mine)
        added = {
            name for name in TEMPLATE if name.startswith("code/pyapp/") and name != "code/pyapp/default_settings.py"
        } | {
            "Setup - run first.cmd",
            ".gitattributes",
        }
        self.assertEqual(set(files) - set(mine), added)
        settings: Dict[str, object] = {}
        exec(files["code/pyapp/developer_settings.py"], settings)  # noqa: S102 - the test's own text
        self.assertEqual(settings["program_name"], "My Project")
        self.assertEqual(settings["main_script_path"], "..\\app.py")
        self.assertEqual(settings["user_settings_path"], "")
        output = self.output.getvalue()
        self.assertIn("add these lines to your .gitignore:\n  /*.lnk\n", output)
        self.assertIn("Kept your own code/pyapp_api.py.", output)
        self.assertEqual([path.name for path in project.glob(".pyapp-*")], [])

    def test_add_changes_nothing_when_it_cannot_finish(self):
        cases = {
            "no code folder": ({"app.py": b""}, None, 'no folder named "code"'),
            "several files": ({"code/a.py": b"", "code/b.py": b""}, None, "a.py, b.py"),
            "main outside code": ({"app.py": b"", "code/a.py": b""}, "app.py", "is not in"),
            "missing main": ({"code/a.py": b""}, "code/b.py", "does not exist"),
            "already there": ({"code/a.py": b"", "code/pyapp/x": b""}, None, "update-launcher"),
        }
        for label, (files, main_script, message) in cases.items():
            with self.subTest(label), tempfile.TemporaryDirectory() as folder:
                self.root = Path(folder).resolve()
                project = self.project(files)
                with self.assertRaises(tool.UserError) as raised:
                    tool.add_launcher(project, None, main_script, self.archive)
                self.assertIn(message, str(raised.exception))
                self.assertEqual(files_in(project), files)

    def test_add_starts_the_named_file_in_a_subfolder(self):
        project = self.project({"code/src/app.py": b"", "code/main.py": b""})
        tool.add_launcher(project, "Name", "code/src/app.py", self.archive)
        text = (project / tool.SETTINGS).read_text(encoding="utf-8")
        self.assertIn('main_script_path = "..\\\\src\\\\app.py"', text)

    def test_a_download_with_a_wrong_checksum_is_refused(self):
        data = self.archive.read_bytes()
        for checksum, fine in ((hashlib.sha256(data).hexdigest(), True), ("0" * 64, False)):
            release = tool.Release("1.0.0", "https://example.com/x.zip", checksum)
            with self.subTest(fine=fine), mock.patch.object(
                tool, "latest_release", return_value=release
            ), mock.patch.object(tool.urllib.request, "urlopen", return_value=io.BytesIO(data)):
                if fine:
                    tool.new_app(self.root, "App")
                else:
                    with self.assertRaises(tool.UserError):
                        tool.new_app(self.root, "Other")
        self.assertFalse((self.root / "Other").exists())

    def test_the_newest_release_uses_the_whole_template(self):
        names = ("PyApp-Template-launcher-1.2.0.zip", "SHA256SUMS.txt", "PyApp-Template-1.2.0.zip")
        assets = [
            {"name": name, "digest": "sha256:" + name, "browser_download_url": "https://x/" + name} for name in names
        ]
        answer = io.BytesIO(json.dumps({"assets": assets}).encode())
        with mock.patch.object(tool.urllib.request, "urlopen", return_value=answer):
            release = tool.latest_release()
        self.assertEqual(release, tool.Release("1.2.0", "https://x/" + names[2], names[2]))

    def test_add_creates_files_without_running_setup(self):
        for arguments in ((), ("--no-setup",)):
            with self.subTest(arguments=arguments), tempfile.TemporaryDirectory() as folder:
                project = Path(folder)
                (project / "code").mkdir()
                (project / "code/main.py").write_bytes(b"pass\n")
                with mock.patch.object(tool, "run_setup") as setup:
                    self.assertEqual(tool.main(["add", folder, "--zip", str(self.archive), *arguments]), 0)
                setup.assert_not_called()
                self.assertTrue((project / tool.SETTINGS).is_file())

    @unittest.skipUnless(os.name == "nt", "Setup needs Windows")
    def test_main_runs_setup_in_the_new_folder_when_requested(self):
        with mock.patch.object(tool.subprocess, "run") as run, mock.patch.object(
            tool.Path, "cwd", return_value=self.root
        ):
            run.return_value.returncode = 3
            self.assertEqual(tool.main(["new", "R&D", "--zip", str(self.archive), "--setup"]), 3)
        self.assertEqual(run.call_args.kwargs["cwd"], str(self.root / "R&D"))
        self.assertEqual(run.call_args.args[0][-2:], ["code\\pyapp\\DONT_CHANGE\\B\\run.bat", "setup"])
