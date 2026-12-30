"""Package lists from other tools (scripts/dev_tools/package_files.py): reading them and the question."""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any, List
from unittest import mock

import support  # noqa: F401 - first: makes the template importable

# isort: split

from pyapp.DONT_CHANGE.scripts.dev_tools import package_files as tool
from pyapp.DONT_CHANGE.scripts.dev_tools import pyproject_import as project

COMMON = "pyapp.DONT_CHANGE.scripts.dev_tools.common"
VENV = "pyapp.DONT_CHANGE.scripts.env.venv"


def dedent(text: str) -> str:
    return textwrap.dedent(text).lstrip("\n")


class ReadingTests(unittest.TestCase):
    def test_pyproject_dependencies_over_several_lines_with_extras_and_comments(self):
        text = dedent(
            """
            [project]
            name = "old-app"
            dependencies = [
                "requests>=2",  # HTTP
                'uvicorn[standard]',
                "numpy; python_version >= '3.10'",
            ]
            [project.optional-dependencies]
            dev = ["pytest"]
            """
        )
        self.assertEqual(
            tool.pyproject_packages(text), ["requests>=2", "uvicorn[standard]", "numpy; python_version >= '3.10'"]
        )

    def test_poetry_and_pipfile_versions_become_specifiers(self):
        poetry = dedent(
            """
            [tool.poetry.dependencies]
            python = "^3.11"
            requests = "^2.31"
            rich = "*"
            pillow = {version = "10.1.0", extras = ["jpeg"]}
            """
        )
        self.assertEqual(tool.pyproject_packages(poetry), ["requests>=2.31,<3", "rich", "pillow[jpeg]==10.1.0"])
        pipfile = '[packages]\nflask = ">=3"\nclick = "*"\n\n[dev-packages]\npytest = "*"\n'
        self.assertEqual(tool.pipfile_packages(pipfile), ["flask>=3", "click"])

    def test_poetry_caret_and_tilde_keep_their_upper_bound(self):
        cases = {
            "^1.2.3": ">=1.2.3,<2",
            "^0.2.3": ">=0.2.3,<0.3",
            "^0.0.3": ">=0.0.3,<0.0.4",
            "^0.0": ">=0.0,<0.1",
            "~1.2.3": ">=1.2.3,<1.3",
            "~1": ">=1,<2",
            "~=1.2": "~=1.2",
            "^1.2,!=1.4.0": ">=1.2,<2,!=1.4.0",
            ">=1,<3": ">=1,<3",
        }
        for spec, expected in cases.items():
            with self.subTest(spec=spec):
                self.assertEqual(
                    tool.pyproject_packages(f'[tool.poetry.dependencies]\nx = "{spec}"\n'), ["x" + expected]
                )

    def test_poetry_markers_are_kept_and_what_cannot_be_kept_is_reported(self):
        poetry = dedent(
            """
            [tool.poetry.dependencies]
            a = {version = "^1", markers = "sys_platform == 'win32'"}
            b = "^1 || ^2"
            c = {version = "^1", python = "<3.11"}
            d = [{version = "<2", python = "<3.11"}, {version = ">=2", python = ">=3.11"}]
            """
        )
        self.assertEqual(tool.pyproject_packages(poetry), ["a>=1,<2; sys_platform == 'win32'", "b", "c>=1,<2", "d"])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "pyproject.toml"
            path.write_text(poetry, encoding="utf-8")
            notes = "\n".join(tool.untranslated_constraints(path))
        self.assertNotIn("a:", notes)
        for name in ("b:", "c:", "d:"):
            self.assertIn(name, notes)

    def test_poetry_sources_optional_and_comments(self):
        text = (
            '[tool.poetry.dependencies]\nlocal = {path="../local"}\nremote = {git="example"}\n'
            'feature = {version="1",optional=true}\nfoo = "^1.2" # note\n'
        )
        self.assertEqual(tool.pyproject_packages(text), ["foo>=1.2,<2"])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "pyproject.toml"
            path.write_text(text, encoding="utf-8")
            self.assertEqual(len(tool.untranslated_constraints(path)), 3)

    @unittest.skipUnless(sys.version_info >= (3, 11), "tomllib")
    def test_direct_sources_preserve_refs_extras_and_markers(self):
        text = (
            'widget = {git="https://example.invalid/widget", tag="v2", extras=["io"], subdirectory="lib", markers="os_name == \'nt\'"}\n'
            'wheel = {file="https://example.invalid/a.whl"}\n'
            'local = {path="../local"}\n'
            'bad = {git="https://example.invalid/a", branch="dev", tag="v2"}\n'
            'private = {url="https://user@example.invalid/x"}\n'
            'conditional = {git="https://example.invalid/a", python="^3.11"}\n'
        )
        expected = [
            "widget[io] @ git+https://example.invalid/widget@v2#subdirectory=lib ; os_name == 'nt'",
            "wheel @ https://example.invalid/a.whl",
        ]
        self.assertEqual(tool.pyproject_packages("[tool.poetry.dependencies]\n" + text), expected)
        self.assertEqual(tool.pipfile_packages("[packages]\n" + text), expected)

    def test_escaped_marker_and_indentation(self):
        text = '[project]\n  dependencies = ["httpx; python_version < \\"3.12\\""]'
        self.assertEqual(tool.pyproject_packages(text), ['httpx; python_version < "3.12"'])

    def test_import_preserves_other_branches_and_reports_both_sources(self):
        branch = "lib>=2; python_version >= '3.12'"
        self.assertEqual(
            tool.import_plan([(Path("new"), [branch])], ["lib<2; python_version < '3.12'"]).additions, [branch]
        )
        found = [(Path("first"), ["lib<2"]), (Path("second"), ["lib>=2"])]
        for inputs in (found, found[::-1]):
            plan = tool.import_plan(inputs, [])
            self.assertFalse(plan.additions)
            for name in ("first", "second"):
                self.assertIn(name, plan.conflicts[0])
        with self.assertRaisesRegex(tool.SetupError, "Conflicting"):
            tool.replacement_plan([], ["lib<2", "lib>=2"], [])

    def test_each_environment_marker_of_a_package_is_offered(self):
        found = [(Path("requirements.txt"), ["x<2; python_version < '3.11'", 'x>=2 ; python_version >= "3.11"'])]
        self.assertEqual(tool.missing_packages(found, []), found[0][1])
        self.assertEqual(tool.missing_packages(found, ["x"]), [])  # the package is already there
        plan = tool.replacement_plan(["x<2; python_version<'3.11'"], found[0][1], [])
        self.assertEqual(plan.wanted, found[0][1])
        self.assertEqual(plan.kept, [found[0][1][0]])  # the same marker, spelled differently
        self.assertEqual(plan.added, [found[0][1][1]])

    def test_setup_cfg_environment_yml_and_requirements_options(self):
        cfg = "[metadata]\nname = x\n[options]\ninstall_requires =\n    attrs>=22\n    tqdm\npackages = find:\n"
        self.assertEqual(tool.setup_cfg_packages(cfg), ["attrs>=22", "tqdm"])
        yml = "name: x\ndependencies:\n  - python=3.12\n  - pip\n  - pip:\n    - httpx\n    - '-e .'\n  - numpy\n"
        self.assertEqual(tool.environment_yml_packages(yml), ["httpx"])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "requirements.txt"
            path.write_text("-r base.txt\n--index-url https://example.invalid\nrequests==2.32.3  # pinned\n")
            self.assertEqual(tool.read_packages(path), ["requests==2.32.3"])

    def test_files_are_found_directly_in_the_folders_only(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            for name in ("pyproject.toml", "requirements-dev.txt", "README.md"):
                (base / name).write_text("")
            (base / "sub").mkdir()
            (base / "sub" / "requirements.txt").write_text("x\n")
            names = [path.name for path in tool.find_package_files([folder, folder])]
        self.assertEqual(names, ["pyproject.toml", "requirements-dev.txt"])


class ReplacementPlanTests(unittest.TestCase):
    def test_the_plan_names_what_is_added_changed_removed_and_kept(self):
        plan = tool.replacement_plan(
            ["numpy", "requests>=2", "rich", "pillow"],
            ["requests>=2.31", "numpy", "httpx", "httpx", "attrs"],
            ["attrs"],
        )
        self.assertEqual(plan.wanted, ["requests>=2.31", "numpy", "httpx"])
        self.assertEqual(plan.added, ["httpx"])
        self.assertEqual(plan.changed, ["requests>=2 -> requests>=2.31"])
        self.assertEqual(plan.removed, ["rich", "pillow"])
        self.assertEqual(plan.kept, ["numpy"])
        self.assertEqual(plan.skipped, ["attrs"])


class QuestionTests(unittest.TestCase):
    def setUp(self):  # pyrefly: ignore[missing-override-decorator]
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.base = Path(folder)
        (self.base / "requirements.txt").write_text("requests>=2\nnumpy\n")
        self.state = self.base / "seen.json"
        self.settings = SimpleNamespace(packages="numpy\n", requirements_path="")
        output = mock.patch("sys.stdout", io.StringIO())  # the question's text
        output.start()
        self.addCleanup(output.stop)
        for target, value in (
            ("SEARCH_FOLDERS", (folder,)),
            ("STATE_PATH", self.state),
            ("settings", lambda: self.settings),
        ):
            patcher = mock.patch.object(tool, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_choice(self, reply: str) -> List[str]:
        """[choice, *offered packages], or [] when nothing was asked."""
        chosen: List[str] = []
        ask_packages = tool._ask_packages

        def recording(found: Any, missing: List[str], *rest: Any) -> str:
            choice = ask_packages(found, missing, *rest)
            chosen.extend([choice, *missing])
            return choice

        with mock.patch.object(tool, "_apply"), mock.patch.object(tool, "_ask_packages", recording):
            tool.check_package_files(answer=lambda _question: reply)
        return chosen

    def test_only_packages_that_settings_lack_are_offered(self):
        self.assertEqual(self.run_choice("1"), ["add", "requests>=2"])

    def test_one_requirements_file_can_become_requirements_path(self):
        self.assertEqual(self.run_choice("4")[0], "use")
        self.assertTrue(self.state.exists())  # answered: not asked again until the file changes
        self.state.unlink()
        self.assertEqual(self.run_choice("")[0], "later")
        self.assertEqual(self.run_choice("99")[0], "later")

    def test_dont_ask_again_lasts_until_the_file_changes(self):
        tool.dismiss([(self.base / "requirements.txt", ["requests>=2", "numpy"])])
        self.assertEqual(self.run_choice("1"), [])  # not asked
        (self.base / "requirements.txt").write_text("requests>=2\nnumpy\nrich\n")
        self.assertEqual(self.run_choice("1"), ["add", "requests>=2", "rich"])

    def test_answers_name_files_relative_to_the_project_and_ignore_line_endings(self):
        requirements = self.base / "requirements.txt"
        with mock.patch.object(tool, "PROJECT_DIR", self.base):
            tool.dismiss([(requirements, ["requests>=2", "numpy"])])
            self.assertEqual(list(json.loads(self.state.read_text(encoding="utf-8"))), ["requirements.txt"])
            # the same content with the other line endings, as another checkout has it
            other = b"\r\n" if b"\r\n" not in requirements.read_bytes() else b"\n"
            requirements.write_bytes(b"requests>=2\nnumpy\n".replace(b"\n", other))
            self.assertEqual(self.run_choice("1"), [])  # still answered

    def test_no_console_means_not_now(self):
        def closed(_question: str) -> str:
            raise EOFError

        with mock.patch.object(tool, "_apply") as apply:
            tool.check_package_files(answer=closed)
        apply.assert_not_called()
        self.assertFalse(self.state.exists())  # asked again next time

    def test_the_requirements_path_file_itself_is_not_offered(self):
        self.settings.requirements_path = str(self.base / "requirements.txt")
        with mock.patch.object(tool, "all_packages", return_value=["numpy"]):
            self.assertEqual(self.run_choice("1"), [])

    def test_settings_are_reviewed_by_source_even_when_package_choices_were_dismissed(self):
        root_file = self.base / "pyproject.toml"
        root_file.write_text('[project]\nname = "old-app"\n')
        code = self.base / "code"
        code.mkdir()
        code_file = code / "pyproject.toml"
        code_file.write_text('[project]\nversion = "1.4.0"\n')
        self.settings.program_name = "PyApp-Template"
        self.settings.app_version = None
        tool.dismiss(
            [
                (root_file, []),
                (code_file, []),
                (self.base / "requirements.txt", ["requests>=2", "numpy"]),
            ]
        )

        with mock.patch.object(tool, "SEARCH_FOLDERS", (str(code), str(self.base))), mock.patch.object(
            tool.paths, "SHORTCUT_OUTPUT_DIR", str(self.base)
        ), mock.patch.object(tool, "_ask_packages") as packages, mock.patch(
            "pyapp.DONT_CHANGE.scripts.settings.settings_edit.edit_settings", return_value=[]
        ) as edit, mock.patch("sys.stdout", new_callable=io.StringIO) as output:
            answers = mock.Mock(side_effect=["3", "2"])
            tool.check_package_files(answer=answers)
            self.assertEqual(answers.call_count, 2)
            shown = output.getvalue()
            self.assertIn(f"Migrate app settings from {Path('code/pyproject.toml')}", shown)
            self.assertIn("Migrate app settings from pyproject.toml", shown)
            self.assertIn('version -> app_version: "1.4.0"', shown)
            self.assertIn('name -> program_name: "PyApp-Template" -> "old-app"', shown)
            self.assertIn("code/pyapp/developer_settings.py", shown)
            self.assertIn("Don't ask again until this file changes", shown)
            edit.assert_not_called()

            answers = mock.Mock(return_value="1")
            tool.check_package_files(answer=answers)
            answers.assert_called_once()  # only the root file was deferred
            edit.assert_called_once_with({"program_name": "old-app"})
            packages.assert_not_called()
            self.assertEqual(root_file.read_text(), '[project]\nname = "old-app"\n')
            self.assertEqual(code_file.read_text(), '[project]\nversion = "1.4.0"\n')

            output.truncate(0)
            output.seek(0)
            packages.return_value = "later"
            tool.check_package_files(always=True, answer=lambda _question: "")
            self.assertIn('version -> app_version: "1.4.0"', output.getvalue())

            code_file.write_text('[project]\nversion = "1.4.1"\n')
            output.truncate(0)
            output.seek(0)
            tool.check_package_files(answer=lambda _question: "")
            self.assertIn('version -> app_version: "1.4.1"', output.getvalue())

    def test_a_cancelled_replacement_asks_again(self):
        with mock.patch.object(tool, "_apply", return_value=False) as apply:
            tool.check_package_files(answer=lambda _question: "3")
        self.assertEqual(apply.call_args.args[0], "replace")
        self.assertFalse(self.state.exists())


class ReplaceTests(unittest.TestCase):
    """_apply("replace"): the list it writes, and nothing at all when the user declines."""

    def replace(self, agreed: bool):
        found = [(Path("pyproject.toml"), ["widget>=1", "numpy"])]
        sources = {"widget": {"git": "https://example.invalid/widget", "tag": "v2"}}
        indexes: List[int] = []
        with contextlib.ExitStack() as stack:
            for target in (f"{COMMON}.prepare", f"{VENV}.refuse_mutation_while_running", f"{VENV}.sync"):
                stack.enter_context(mock.patch(target))
            stack.enter_context(mock.patch(f"{COMMON}.confirm", return_value=agreed))
            stack.enter_context(mock.patch.object(tool, "requirements_file_entries", return_value=[]))
            stack.enter_context(mock.patch("sys.stdout", io.StringIO()))
            write = stack.enter_context(mock.patch.object(tool, "set_list_setting"))
            settings = SimpleNamespace(packages="numpy\n", requirements_path="")
            result = tool._apply("replace", found, ["widget>=1"], settings, sources, lambda: indexes.append(1))
        return result, [call.args[1] for call in write.call_args_list], indexes

    def test_replace_keeps_the_git_source_and_writes_the_indexes_once_confirmed(self):
        self.assertEqual(self.replace(True), (True, [["widget @ git+https://example.invalid/widget@v2", "numpy"]], [1]))

    def test_declining_changes_nothing(self):
        self.assertEqual(self.replace(False), (False, [], []))


class ProjectImportTests(unittest.TestCase):
    PYPROJECT = dedent(
        """
        [project]
        name = "old-app"
        version = "1.4.0"
        requires-python = ">=3.11"
        dependencies = ["requests>=2", "mylib", "tool[cli]>=1; sys_platform == 'win32'", "local"]

        [project.optional-dependencies]
        plot = ["matplotlib"]

        [dependency-groups]
        dev = ["pytest>=8", {include-group = "plot"}]

        [tool.uv.sources]
        mylib = { git = "https://github.com/org/mylib", tag = "v2.0" }
        tool = { url = "https://example.invalid/tool-1.0.tar.gz" }
        local = { path = "../local", editable = true }
        private = { index = "corp" }

        [[tool.uv.index]]
        name = "Corp"
        url = "https://pkgs.example.invalid/simple"

        [[tool.uv.index]]
        name = "pypi"
        url = "https://pypi.org/simple"
        """
    )

    def test_details_of_a_pyproject(self):
        details = project.read_details(self.PYPROJECT)
        self.assertEqual((details.requires_python, details.name, details.version), (">=3.11", "old-app", "1.4.0"))
        self.assertEqual(details.groups, {"plot": ["matplotlib"], "dev": ["pytest>=8"]})
        self.assertEqual(details.indexes, ["corp=https://pkgs.example.invalid/simple"])
        entries, notes = project.with_sources(tool.pyproject_packages(self.PYPROJECT), details.sources)
        self.assertEqual(
            entries,
            [
                "requests>=2",
                "mylib @ git+https://github.com/org/mylib@v2.0",
                "tool[cli] @ https://example.invalid/tool-1.0.tar.gz ; sys_platform == 'win32'",
            ],
        )
        self.assertEqual(len(notes), 1)
        self.assertIn("../local", notes[0])

    def test_tested_versions_from_lock_files_pin_the_entries(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "uv.lock").write_text(
                '[[package]]\nname = "old-app"\nversion = "1.4.0"\nsource = { virtual = "." }\n\n'
                '[[package]]\nname = "Requests"\nversion = "2.32.3"\nsource = { registry = "https://pypi.org/simple" }\n'
            )
            versions = project.lock_versions(Path(folder))
        self.assertEqual(versions, {"requests": "2.32.3"})
        self.assertEqual(
            project.pinned("requests[socks]>=2 ; python_version >= '3.9'", versions),
            "requests[socks]==2.32.3 ; python_version >= '3.9'",
        )
        self.assertEqual(project.pinned("numpy", versions), "numpy")
        self.assertEqual(project.pinned("requests @ https://x/r.whl", versions), "requests @ https://x/r.whl")

    def test_requires_python_checks(self):
        self.assertTrue(project.satisfies((3, 12, 1), ">=3.10,<4"))
        self.assertFalse(project.satisfies((3, 9), ">=3.10"))
        self.assertTrue(project.satisfies((3, 11, 4), "==3.11.*"))
        self.assertFalse(project.satisfies((3, 12), "~=3.11.0"))
        self.assertTrue(project.satisfies((3, 12), "~=3.11"))

    def test_indexes_in_requirements_and_pipfiles(self):
        self.assertEqual(
            project.requirements_indexes(
                "--index-url https://pypi.org/simple\n--extra-index-url https://corp.invalid/simple\nx\n"
            ),
            ["https://corp.invalid/simple"],
        )
        pipfile = '[[source]]\nname = "corp"\nurl = "https://corp.invalid/simple"\nverify_ssl = true\n'
        self.assertEqual(project.pipfile_indexes(pipfile), ["corp=https://corp.invalid/simple"])

    def test_offers_only_what_the_settings_lack(self):
        details = project.read_details(self.PYPROJECT)
        fresh = SimpleNamespace(python_version="3.14", program_name="PyApp-Template", app_version=None)
        with mock.patch("pyapp.DONT_CHANGE.scripts.env.pythons.read_python_version_file", return_value="3.14.2"):
            questions = [offer.question for offer in project.settings_offers(details, fresh, ["matplotlib"])]
            # program_name and app_version; 3.14.2 meets >=3.11, and the dev group holds only pytest
            self.assertEqual(len(questions), 2)
            self.assertIn("old-app", questions[0])
            old = SimpleNamespace(python_version="3.10", program_name="Mine", app_version="2.0")
        with mock.patch("pyapp.DONT_CHANGE.scripts.env.pythons.read_python_version_file", return_value="3.10.11"):
            questions = [offer.question for offer in project.settings_offers(details, old, ["matplotlib", "pytest"])]
        self.assertEqual(len(questions), 1)
        self.assertIn('requires-python -> python_version: ">=3.11"', questions[0])

    def test_groups_are_offered_without_their_developer_tools(self):
        groups = {
            "dev": ["pytest>=8", "pre-commit", "ruff==0.17.6", "pyrefly==1.4.1", "pytest-qt"],
            "seek": ["pyusb", "libusb"],
            "test": ["pytest", "pyqtgraph"],
        }
        details = project.read_details(self.PYPROJECT)._replace(groups=groups)
        configured = SimpleNamespace(python_version="3.14", program_name="App", app_version="1.0")
        with mock.patch("pyapp.DONT_CHANGE.scripts.env.pythons.read_python_version_file", return_value="3.14.2"):
            questions = [offer.question for offer in project.settings_offers(details, configured, [])]
        self.assertEqual(len(questions), 2, questions)
        self.assertIn('"seek" group (pyusb, libusb)', questions[0])
        self.assertIn('"test" group (pyqtgraph)', questions[1])


if __name__ == "__main__":
    unittest.main()
