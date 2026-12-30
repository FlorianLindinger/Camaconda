"""Generated pyproject.toml: round trip of the package list and copying `uv add` changes back."""

import contextlib
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import List, Tuple
from unittest import mock

import support  # first: makes the template importable

# isort: split

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.env import local_packages, pyproject, uv, venv
from pyapp.DONT_CHANGE.scripts.errors import NeedsVisibleConsole, SettingsError, SetupError
from pyapp.DONT_CHANGE.scripts.settings import config, settings_edit, settings_validation
from pyapp.DONT_CHANGE.scripts.standalone import python_request


@mock.patch.dict(os.environ, {"NO_COLOR": "1"})
class LocalPackagesTests(unittest.TestCase):
    def test_swap_retries_a_transient_windows_lock_on_the_staged_environment(self):
        with tempfile.TemporaryDirectory() as work:
            active = Path(work) / ".venv"
            staging = Path(work) / ".venv.staging-1234abcd"
            active.mkdir()
            staging.mkdir()
            (active / "old").touch()
            (staging / "new").touch()
            rename = Path.rename
            attempts = 0

            def briefly_locked(source: Path, target: Path) -> Path:
                nonlocal attempts
                if source == staging:
                    attempts += 1
                    if attempts == 1:
                        raise OSError(13, "temporary sharing violation", str(source), 32)
                return rename(source, target)

            with mock.patch.object(venv, "VENV_DIR", str(active)), mock.patch.object(Path, "rename", briefly_locked):
                venv.swap_in_venv(str(staging))
            self.assertEqual(attempts, 2)
            self.assertTrue((active / "new").is_file())
            self.assertFalse((active / "old").exists())
            self.assertEqual(list(Path(work).iterdir()), [active])

    def test_swap_restores_the_original_environment_on_failure(self):
        with tempfile.TemporaryDirectory() as work:
            active = Path(work) / ".venv"
            active.mkdir()
            (active / "old").touch()
            missing = Path(work) / ".venv.staging-missing"
            with mock.patch.object(venv, "VENV_DIR", str(active)), self.assertRaises(FileNotFoundError):
                venv.swap_in_venv(str(missing))
            self.assertTrue((active / "old").is_file())
            self.assertEqual(list(Path(work).iterdir()), [active])

    def test_exact_sync_restores_into_staging_with_transitive_constraints_despite_missing_wheel(self):
        with tempfile.TemporaryDirectory() as folder:
            manifest = Path(folder) / "local.json"
            wheel = Path(folder) / "camera_sdk-1-cp311-cp311-win_amd64.whl"
            pins = "core==2\ntransitive==1\n"
            installs: List[List[str]] = []

            def run(args: List[str], **kwargs: object):
                if args[0] == "export":
                    self.assertIn("--frozen", args)
                    return 0, pins, ""
                installs.append(args)
                self.assertEqual(Path(args[args.index("--constraints") + 1]).read_text(encoding="utf-8"), pins)
                return 0, "", ""

            with mock.patch.object(paths, "LOCAL_PACKAGES_PATH", str(manifest)), mock.patch.object(
                local_packages, "run_uv_captured", side_effect=run
            ), mock.patch.object(venv, "run_uv_captured", return_value=(0, "", "")), mock.patch.object(
                local_packages, "print_warn"
            ) as warn:
                local_packages.atomic_json(manifest, {"packages": [str(wheel), "other"]})
                venv.sync("staged-python", venv_dir=folder, exact=True)
                self.assertIn("Missing wheel", str(warn.call_args_list))
                self.assertEqual(len(installs), 1)
                self.assertEqual(installs[0][:4], ["pip", "install", "--python", "staged-python"])
                self.assertIn("other", installs[0])
                self.assertEqual(local_packages.read()["camera-sdk"], str(wheel.resolve()))
                self.assertIn("not installed", local_packages.description({"other": "1"}))

    def test_incompatible_wheel_is_remembered_and_reports_how_to_recover(self):
        with tempfile.TemporaryDirectory() as folder:
            manifest = Path(folder) / "local.json"
            wheel = Path(folder) / "camera_sdk-1-cp311-cp311-win_amd64.whl"
            wheel.touch()
            local_packages.atomic_json(manifest, {"packages": [str(wheel)]})
            with mock.patch.object(paths, "LOCAL_PACKAGES_PATH", str(manifest)), mock.patch.object(
                local_packages, "run_uv_captured", side_effect=[(0, "", ""), (1, "", "incompatible Python ABI")]
            ), mock.patch.object(local_packages, "print_warn") as warn:
                local_packages.restore("new-python")
                self.assertIn("register a compatible wheel", warn.call_args.args[0])
                self.assertEqual(local_packages.read(), {"camera-sdk": str(wheel.resolve())})

    def test_local_wheel_cannot_replace_a_locked_distribution_even_at_the_same_version(self):
        with tempfile.TemporaryDirectory() as folder:
            wheel = Path(folder) / "core_pkg-1-py3-none-any.whl"
            wheel.touch()
            with mock.patch.object(paths, "LOCAL_PACKAGES_PATH", str(Path(folder) / "local.json")), mock.patch.object(
                local_packages, "run_uv_captured", return_value=(0, "core-pkg==1", "")
            ) as uv:
                with self.assertRaisesRegex(SetupError, "cannot replace"):
                    local_packages.change([str(wheel)], True)
                uv.assert_called_once()
                self.assertEqual(local_packages.read(), {})

    def test_bad_manifest_is_preserved_and_never_treated_as_uv_arguments(self):
        with tempfile.TemporaryDirectory() as folder:
            manifest = Path(folder) / "local.json"
            text = '{"packages":["--upgrade"]}'
            manifest.write_text(text, encoding="utf-8")
            with mock.patch.object(paths, "LOCAL_PACKAGES_PATH", str(manifest)), mock.patch.object(
                local_packages, "run_uv_captured"
            ) as uv, mock.patch.object(local_packages, "print_warn") as warn:
                local_packages.restore("python")
                warn.assert_called_once()
                with self.assertRaises(SetupError):
                    local_packages.change(["other"], True)
                uv.assert_not_called()
            self.assertEqual(manifest.read_text(encoding="utf-8"), text)


@mock.patch.dict(os.environ, {"NO_COLOR": "1"})
class PyprojectTests(unittest.TestCase):
    def test_requirements_with_quotes_survive_restarts(self):
        packages = ['pywin32; sys_platform == "win32"', "pkg[extra] ; python_version < '3.12'", "requests>=2"]
        with support.temporary_settings() as (_, load):
            settings_edit.set_list_setting("packages", packages)
            for _ in range(3):
                pyproject.reconcile_pyproject(load(), (3, 14))
            self.assertEqual(config.package_entries(load()), packages)
            self.assertEqual(pyproject.declared_dependencies(), packages)

    def test_parser_handles_comments_literal_and_escaped_strings(self):
        text = (
            'x = 1\n[project]\nname = "a"\n'
            'dependencies = [ # a comment with "quotes" and ]\n'
            '  "x>=1", \'lit "q"\',\n  "esc \\" ]",\n]\n[tool.uv]\n'
        )
        self.assertEqual(pyproject.declared_dependencies(text), ["x>=1", 'lit "q"', 'esc " ]'])

    def test_unicode_and_control_characters_make_valid_toml(self):
        packages = ["pkg @ file:///C:/pfad/😀/pkg", "café>=1", 'q"uote\\back', "tab\tnew\nline", "del\x7fnul\x00"]
        text = pyproject.render_pyproject(packages, "==3.14.*")
        self.assertEqual(pyproject.declared_dependencies(text), packages)
        if sys.version_info < (3, 11):
            self.skipTest("tomllib needs Python 3.11 or newer")
        else:
            import tomllib

            self.assertEqual(tomllib.loads(text)["project"]["dependencies"], packages)

    def test_the_lock_must_work_on_64_bit_windows(self):
        """Without it, uv add PyQt5 locked pyqt5-qt5 5.15.19, which has no Windows build."""
        text = pyproject.render_pyproject(["PyQt5"], "==3.14.*")
        if sys.version_info >= (3, 11):
            import tomllib

            self.assertEqual(
                tomllib.loads(text)["tool"]["uv"]["required-environments"],
                ["sys_platform == 'win32' and platform_machine == 'AMD64'"],
            )
        else:
            self.assertIn("required-environments = [\"sys_platform == 'win32'", text)

    def test_uv_add_in_pyproject_is_copied_into_the_settings(self):
        with support.temporary_settings() as (_, load):
            # Start without packages, whatever the project's own settings list.
            settings_edit.set_list_setting("packages", [])
            pyproject.reconcile_pyproject(load(), (3, 14))
            path = Path(pyproject.PYPROJECT_PATH)
            text = path.read_text(encoding="utf-8").replace(
                "dependencies = []", 'dependencies = [\n    "requests>=2.32",\n]'
            )
            path.write_text(text, encoding="utf-8")
            pyproject.reconcile_pyproject(load(), None)
            self.assertEqual(config.package_entries(load()), ["requests>=2.32"])

    def test_dropped_package_sources_are_reported(self):
        with support.temporary_settings() as (_, load):
            pyproject.reconcile_pyproject(load(), (3, 14))
            path = Path(pyproject.PYPROJECT_PATH)
            path.write_text(
                path.read_text(encoding="utf-8") + '\n[tool.uv.sources]\npkg = { git = "https://x.org/pkg" }\n',
                encoding="utf-8",
            )
            with mock.patch.object(pyproject, "print_warn") as warn:
                pyproject.reconcile_pyproject(load(), None)
                pyproject.reconcile_pyproject(load(), None)  # said once: the table is gone now
            warn.assert_called_once()
            self.assertIn("direct reference", warn.call_args[0][0])

    def test_dropped_dependency_groups_are_reported(self):
        with support.temporary_settings() as (_, load):
            pyproject.reconcile_pyproject(load(), (3, 14))
            path = Path(pyproject.PYPROJECT_PATH)
            path.write_text(
                path.read_text(encoding="utf-8") + '\n[dependency-groups]\ndev = ["pytest"]\n', encoding="utf-8"
            )
            with mock.patch.object(pyproject, "print_warn") as warn:
                pyproject.reconcile_pyproject(load(), None)
            warn.assert_called_once()
            self.assertIn("[dependency-groups]", warn.call_args[0][0])

    def test_settings_win_when_both_changed(self):
        with support.temporary_settings() as (_, load):
            pyproject.reconcile_pyproject(load(), (3, 14))
            path = Path(pyproject.PYPROJECT_PATH)
            path.write_text(
                path.read_text(encoding="utf-8").replace("dependencies = []", 'dependencies = ["numpy"]'),
                encoding="utf-8",
            )
            settings_edit.set_list_setting("packages", ["requests"])
            pyproject.reconcile_pyproject(load(), None)
            self.assertEqual(config.package_entries(load()), ["requests"])
            self.assertEqual(pyproject.declared_dependencies(), ["requests"])

    def test_requires_python_follows_the_project_python(self):
        with support.temporary_settings() as (_, load):
            pyproject.reconcile_pyproject(load(), (3, 12))
            self.assertEqual(pyproject.current_requires_python(), "==3.12.*")
            self.assertTrue(pyproject.version_satisfies_requires((3, 12, 5), "==3.12.*"))
            self.assertFalse(pyproject.version_satisfies_requires((3, 13, 0), "==3.12.*"))


@mock.patch.dict(os.environ, {"NO_COLOR": "1"})
class TypedPackagesTests(unittest.TestCase):
    def split(self, text: str):
        from pyapp.DONT_CHANGE.scripts.dev_tools.common import split_package_entries

        return split_package_entries(text)

    def test_ranges_and_extras_stay_whole(self):
        self.assertEqual(
            self.split("numpy>=1,<2 requests[socks,security]"), ["numpy>=1,<2", "requests[socks,security]"]
        )

    def test_commas_and_spaces_separate_complete_requirements(self):
        self.assertEqual(self.split("requests, numpy,scipy"), ["requests", "numpy", "scipy"])
        self.assertEqual(self.split("numpy >= 1, < 2  pandas"), ["numpy >= 1, < 2", "pandas"])

    def test_markers_and_direct_references_stay_whole(self):
        self.assertEqual(
            self.split("pywin32; sys_platform == 'win32' pkg @ https://x.org/a.whl#sha256=ab requests"),
            ["pywin32; sys_platform == 'win32'", "pkg @ https://x.org/a.whl#sha256=ab", "requests"],
        )
        self.assertEqual(self.split("pkg[a, b] ; python_version < '3.12'"), ["pkg[a, b] ; python_version < '3.12'"])

    def test_names_ending_like_marker_words_are_separate(self):
        self.assertEqual(self.split("sign-in numpy"), ["sign-in", "numpy"])
        self.assertEqual(
            self.split("pkg; python_version >= '3.8' and sys_platform == 'win32' x"),
            ["pkg; python_version >= '3.8' and sys_platform == 'win32'", "x"],
        )

    def test_empty_input(self):
        self.assertEqual(self.split("  , "), [])


@mock.patch.dict(os.environ, {"NO_COLOR": "1"})
class ProjectSourceTests(unittest.TestCase):
    source = """
[project]
name = "experiment"
dependencies = [
  "numpy>=2", # comment
  'typing-extensions; python_version < "3.11"',
]
[project.optional-dependencies]
camera = ["camera-sdk[usb]"]
[dependency-groups]
device_tools = [
    "utility==1",
    "numpy>=2",
]
hardware = [{include-group = "device_tools"}, "driver"]
test = ["pytest"]
"""

    def test_selected_groups_are_read_only_and_follow_source_edits(self):
        with support.temporary_settings() as (path, load):
            root = path.parent / "source"
            root.mkdir()
            source = root / "pyproject.toml"
            source.write_text(self.source, encoding="utf-8")
            original = path.read_bytes()
            s = SimpleNamespace(**vars(load()))
            s.requirements_path = "source/pyproject.toml"
            s.dependency_groups = ["hardware", "camera"]
            settings_validation.validate(s)
            pyproject.reconcile_pyproject(s, (3, 10))
            expected = [
                "numpy>=2",
                'typing-extensions; python_version < "3.11"',
                "utility==1",
                "driver",
                "camera-sdk[usb]",
            ]
            self.assertEqual(pyproject.declared_dependencies(), expected)
            pyproject.write_pyproject(pyproject.read_pyproject().replace('    "driver",', '    "unwanted",'))
            with mock.patch.object(settings_edit, "set_list_setting") as write:
                pyproject.reconcile_pyproject(s)
                write.assert_not_called()
            self.assertEqual(pyproject.declared_dependencies(), expected)
            self.assertEqual(source.read_text(encoding="utf-8"), self.source)
            source.write_text(self.source.replace("driver", "replacement"), encoding="utf-8")
            pyproject.reconcile_pyproject(s)
            self.assertEqual(pyproject.declared_dependencies(), [*expected[:3], "replacement", expected[-1]])
            self.assertEqual(path.read_bytes(), original)

    def test_supported_arrays_on_python_before_tomllib(self):
        from pyapp.DONT_CHANGE.scripts.env import project_dependencies

        with mock.patch.object(project_dependencies.sys, "version_info", (3, 10)):
            self.assertEqual(
                project_dependencies.dependencies(self.source, ["device-tools", "hardware", "camera"]),
                ["numpy>=2", 'typing-extensions; python_version < "3.11"', "utility==1", "driver", "camera-sdk[usb]"],
            )
            with self.assertRaises(ValueError):
                project_dependencies.dependencies('[project]\ndependencies = ["unfinished"', [])

    def test_invalid_or_ambiguous_source_fails_before_generation(self):
        with support.temporary_settings() as (path, load):
            source = path.parent / "source" / "pyproject.toml"
            source.parent.mkdir()
            s = SimpleNamespace(**vars(load()))
            s.requirements_path = str(source)
            no_groups: List[str] = []
            for text, groups in (
                (self.source, ["unknown"]),
                (self.source + 'camera = ["other"]', ["camera"]),
                (self.source + 'cycle = [{include-group="cycle"}]', ["cycle"]),
                ('[project]\ndynamic = ["dependencies"]', no_groups),
                ('[project]\ndependencies = ["broken"', no_groups),
                ("[project]\ndependencies = [123]", no_groups),
                (self.source + '[tool.uv.sources]\nnumpy = {path="local"}', no_groups),
            ):
                with self.subTest(groups=groups, text=text):
                    source.write_text(text, encoding="utf-8")
                    s.dependency_groups = groups
                    with self.assertRaisesRegex(SettingsError, "pyproject.toml"):
                        settings_validation.validate(s)
                    self.assertFalse(Path(pyproject.PYPROJECT_PATH).exists())
            source.write_text(self.source, encoding="utf-8")
            s.packages = "other"
            with self.assertRaisesRegex(SettingsError, "empty"):
                settings_validation.validate(s)
            s.requirements_path = ""
            s.dependency_groups = ["hardware"]
            with self.assertRaisesRegex(SettingsError, "dependency_groups"):
                settings_validation.validate(s)

    def test_editing_commands_refuse_before_running_uv_or_writing_settings(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import package_files, packages

        s = SimpleNamespace(requirements_path="../../pyproject.toml", packages="")
        with mock.patch.object(packages, "settings", return_value=s), mock.patch.object(
            package_files, "settings", return_value=s
        ), mock.patch.object(packages, "prepare") as prepare, mock.patch.object(
            package_files, "find_package_files"
        ) as scan:
            package_files.check_package_files()
            scan.assert_not_called()
            for command in (
                packages.cmd_add,
                packages.cmd_remove,
                packages.cmd_clear_packages,
                packages.cmd_install_requirements,
                packages.cmd_find_imports,
                package_files.cmd_package_files,
            ):
                with self.subTest(command=command), self.assertRaisesRegex(SetupError, "Read-only"):
                    command(["example"])
            prepare.assert_not_called()


class MissingGitTests(unittest.TestCase):
    """uv failed: say so when a package needs Git and Git is missing."""

    def problem(self, declared: List[str], lock: str = "", arguments: Tuple[str, ...] = (), git: str = "") -> str:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "uv.lock"
            path.write_text(lock, encoding="utf-8")
            with mock.patch.object(uv, "UV_LOCK_PATH", str(path)), mock.patch.object(
                uv.shutil, "which", return_value=git or None
            ), mock.patch.object(pyproject, "declared_dependencies", return_value=declared):
                return uv.missing_git_problem(arguments)

    def test_names_the_packages_and_how_to_install_git(self):
        declared = ["numpy>=2", "My_Tool[x] @ git+https://github.com/me/tool@v1"]
        message = self.problem(declared)
        self.assertIn("needed for the package my-tool (from a Git address)", message)
        self.assertIn("winget install Git.Git", message)
        self.assertIn("https://git-scm.com/download/win", message)
        self.assertIn("git+https://x/y", self.problem([], arguments=("add", "git+https://x/y")))

    def test_finds_packages_that_only_the_lock_takes_from_git(self):
        lock = '[[package]]\nname = "deep"\nversion = "1.0"\nsource = { git = "https://x/y?rev=1#2" }\n'
        self.assertIn("the package deep ", self.problem(["numpy"], lock))

    def test_says_nothing_when_git_is_not_the_reason(self):
        git_package = ["tool @ git+https://x/y"]
        self.assertEqual(self.problem(git_package, git="git.exe"), "")
        registry = '[[package]]\nname = "a"\nversion = "1"\nsource = { registry = "https://pypi.org/simple" }\n'
        self.assertEqual(self.problem(["numpy"], registry), "")


class RequirementsFileTests(unittest.TestCase):
    """requirements_path: packages from a file, in addition to "packages"; the launcher only reads it."""

    def settings_with(self, requirements: str, packages: str = '"requests"'):
        def transform(text: str) -> str:
            return text + f'\r\npackages = {packages}\r\nrequirements_path = "requirements.txt"\r\n'

        context = support.temporary_settings(transform)
        path, load = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        (path.parent / "requirements.txt").write_text(requirements, encoding="utf-8")
        return path, load

    def test_both_lists_reach_the_environment(self):
        _, load = self.settings_with("# from the file\nnumpy>=2 \\\n    --hash=sha256:aa\n")
        settings_validation.validate(load())
        self.assertEqual(config.all_packages(load()), ["requests", "numpy>=2"])
        pyproject.reconcile_pyproject(load(), (3, 14))
        self.assertEqual(pyproject.declared_dependencies(), ["requests", "numpy>=2"])

    def test_problems_in_the_file_are_named(self):
        for content, expected in (("-r other.txt\n", "-r other.txt"), ("Requests>=2\n", "also in")):
            with self.subTest(content=content):
                _, load = self.settings_with(content)
                with self.assertRaises(SettingsError) as raised:
                    settings_validation.validate(load())
                self.assertIn(expected, str(raised.exception))
        path, load = self.settings_with("numpy\n")
        (path.parent / "requirements.txt").unlink()
        with self.assertRaises(SettingsError) as raised:
            settings_validation.validate(load())
        self.assertIn("cannot be read", str(raised.exception))
        self.assertIn("requirements_path", str(raised.exception))  # names the setting to fix
        self.assertIn('requirements_path = ""', str(raised.exception))

    def test_uv_add_is_copied_into_packages_but_never_the_file_packages(self):
        _, load = self.settings_with("numpy>=2\n")
        pyproject.reconcile_pyproject(load(), (3, 14))
        path = Path(pyproject.PYPROJECT_PATH)
        text = path.read_text(encoding="utf-8").replace('"numpy>=2",', '"numpy>=2",\n    "rich>=13",')
        path.write_text(text, encoding="utf-8")
        pyproject.reconcile_pyproject(load(), None)
        self.assertEqual(config.package_entries(load()), ["requests", "rich>=13"])
        self.assertEqual(pyproject.declared_dependencies(), ["requests", "rich>=13", "numpy>=2"])

    def test_a_file_package_is_removed_in_the_file(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import packages

        _, load = self.settings_with("numpy>=2\n")
        with mock.patch.object(packages, "settings", load), mock.patch.object(
            packages, "prepare"
        ) as prepare, self.assertRaises(SetupError) as raised:
            packages.cmd_remove(["NumPy"])
        self.assertIn("requirements_path", str(raised.exception))
        prepare.assert_not_called()


@mock.patch.dict(os.environ, {"NO_COLOR": "1"})
class RunningInstanceTests(unittest.TestCase):
    """Nothing changes the environment while the app runs (its files are in use)."""

    def an_instance_runs(self) -> None:
        registry = mock.Mock()
        registry.records.return_value = ([{"pid": 1}], 0)
        patcher = mock.patch("pyapp.DONT_CHANGE.scripts.runtime_state.ProcessRegistry", return_value=registry)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_package_changes_are_refused_before_uv_runs(self):
        self.an_instance_runs()
        with mock.patch.object(venv, "run_uv") as run_uv, mock.patch.object(venv, "reconcile_pyproject"):
            for change in (
                lambda: venv.add_packages(["x"]),
                lambda: venv.remove_packages(["x"]),
                lambda: venv.install_without_recording(["x"], "python.exe"),
            ):
                with self.assertRaises(SetupError):
                    change()
        run_uv.assert_not_called()

    def test_dev_tools_refuse_before_preparing_the_environment(self):
        self.an_instance_runs()
        from pyapp.DONT_CHANGE.scripts.dev_tools import packages

        with mock.patch.object(packages, "prepare") as prepare, mock.patch.object(packages, "settings"):
            for command in (packages.cmd_add, packages.cmd_remove, packages.cmd_upgrade, packages.cmd_sync):
                with self.assertRaises(SetupError):
                    command(["x"])
        prepare.assert_not_called()

    def test_a_launch_does_not_sync_under_a_running_instance(self):
        self.an_instance_runs()
        s = SimpleNamespace(python_version="3.14")
        read_stamp = mock.Mock(return_value="old")
        with mock.patch.multiple(
            venv,
            settings=mock.Mock(return_value=s),
            validate=mock.DEFAULT,
            FileLock=mock.Mock(return_value=contextlib.nullcontext()),
            read_python_version_file=mock.Mock(return_value="3.14"),
            request_matches=mock.Mock(return_value=True),
            reconcile_pyproject=mock.Mock(return_value=s),
            current_requires_python=mock.Mock(return_value="==3.14.*"),
            environment_fingerprint=mock.Mock(return_value="new"),
            _read_stamp=read_stamp,
            _write_stamp=mock.DEFAULT,
            sync=mock.DEFAULT,
            build_venv=mock.DEFAULT,
        ) as mocks:
            with self.assertRaises(SetupError):
                venv.ensure_environment()
            mocks["sync"].assert_not_called()
            mocks["build_venv"].assert_not_called()
            # An unchanged environment is not touched, so a second instance can still start.
            read_stamp.return_value = "new"
            venv.ensure_environment()

    def test_a_hidden_start_only_takes_the_fast_path(self):
        s = SimpleNamespace(python_version="3.14")
        read_stamp = mock.Mock(return_value="old")
        version_file = mock.Mock(return_value="3.14")
        with mock.patch.multiple(
            venv,
            settings=mock.Mock(return_value=s),
            validate=mock.DEFAULT,
            FileLock=mock.Mock(return_value=contextlib.nullcontext()),
            read_python_version_file=version_file,
            write_python_version_file=mock.DEFAULT,
            reconcile_pyproject=mock.Mock(return_value=s),
            current_requires_python=mock.Mock(return_value="==3.14.*"),
            environment_fingerprint=mock.Mock(return_value="new"),
            _read_stamp=read_stamp,
            _write_stamp=mock.DEFAULT,
            refuse_mutation_while_running=mock.DEFAULT,
            sync=mock.DEFAULT,
        ) as mocks:
            with self.assertRaises(NeedsVisibleConsole):
                venv.ensure_environment(fast_only=True)
            mocks["refuse_mutation_while_running"].assert_not_called()
            mocks["sync"].assert_not_called()
            read_stamp.return_value = "new"
            self.assertEqual(venv.ensure_environment(fast_only=True).exe, venv.VENV_PYTHON_EXE)
            # The first start and a changed python_version are slower work, too.
            for recorded in (None, "3.13"):
                version_file.return_value = recorded
                with self.subTest(recorded=recorded), self.assertRaises(NeedsVisibleConsole):
                    venv.ensure_environment(fast_only=True)
            mocks["write_python_version_file"].assert_not_called()


@mock.patch.dict(os.environ, {"NO_COLOR": "1"})
class PythonRequestTests(unittest.TestCase):
    """Loose python_version requests record the Python they resolved to (audit F18)."""

    def test_ranges_become_uv_specifiers_in_either_order(self):
        for value, expected in (
            ("3.12-3.14", ">=3.12,<3.15"),
            ("3.14-3.12", ">=3.12,<3.15"),
            ("3.12-3.19.1", ">=3.12,<=3.19.1"),
            ("3.19.1 - 3.12", ">=3.12,<=3.19.1"),
            ("3-3.12", ">=3,<3.13"),
            ("3.12-3", ">=3,<3.13"),
            ("3.13-3.13", ">=3.13,<3.14"),
        ):
            with self.subTest(value=value):
                self.assertEqual(python_request.uv_request(value), expected)

    def test_other_requests_reach_uv_unchanged(self):
        for value in ("", "3.14", "3.14.6", "3.14t", "pypy@3.11", ">=3.12", "cpython-3.12.3-windows-x86_64-none"):
            with self.subTest(value=value):
                self.assertEqual(python_request.uv_request(value), value)

    def test_loose_requests_record_the_resolved_minor_version(self):
        for value, version, expected in (
            ("", (3, 14, 2), "3.14"),
            ("3", (3, 14, 2), "3.14"),
            (">=3.12", (3, 14, 2), "3.14"),
            ("3.12-3.14", (3, 13, 9), "3.13"),
            # Not every 3.19 patch is allowed, so the patch is recorded too.
            ("3.12-3.19.1", (3, 19, 1), "3.19.1"),
            (">3.14", (3, 14, 1), "3.14.1"),
            # Fixed and non-numeric requests are recorded as before.
            ("3.14", (3, 14, 2), "3.14"),
            ("3.14.6", (3, 14, 6), "3.14.6"),
            ("3.14t", (3, 14, 2), "3.14t"),
            ("pypy@3.11", (3, 11, 13), "pypy@3.11"),
        ):
            with self.subTest(value=value):
                self.assertEqual(python_request.recorded_request(value, version), expected)

    def test_a_recorded_version_inside_the_setting_needs_no_migration(self):
        for setting, recorded, expected in (
            ("", "3.14", True),
            ("3", "3.14", True),
            (">=3.12", "3.14", True),
            (">=3.15", "3.14", False),
            ("3.12-3.14", "3.13", True),
            ("3.14-3.12", "3.15", False),
            ("3.12-3.19.1", "3.19.1", True),
            ("3.12-3.19.1", "3.19", False),
            ("3.12-3.19.1", "3.19.2", False),
            ("3.14", "3.14", True),
            ("3.14", "3.13", False),
            ("pypy@3.11", "pypy@3.11", True),
            # A file written before loose requests were recorded still matches its own text.
            (">=3.12", ">=3.12", True),
            (">=3.12", None, False),
        ):
            with self.subTest(setting=setting, recorded=recorded):
                self.assertEqual(python_request.request_matches(setting, recorded), expected)

    def test_ranges_outside_python_3_8_and_newer_are_reported(self):
        self.assertIsNone(config.python_version_problem("3.12-3.19.1"))
        self.assertIsNone(config.python_version_problem("3.6-3.12"))
        self.assertIn("3.8 or newer", config.python_version_problem("3.5-3.7") or "")
        self.assertIn("only Python 3", config.python_version_problem("2.7-3.12") or "")

    def test_first_start_records_the_python_a_loose_request_resolved_to(self):
        s = SimpleNamespace(python_version=">=3.12")
        written: List[str] = []
        with mock.patch.multiple(
            venv,
            settings=mock.Mock(return_value=s),
            validate=mock.DEFAULT,
            FileLock=mock.Mock(return_value=contextlib.nullcontext()),
            read_python_version_file=mock.Mock(return_value=None),
            write_python_version_file=written.append,
            reconcile_pyproject=mock.Mock(return_value=s),
            current_requires_python=mock.Mock(return_value="==3.14.*"),
            environment_fingerprint=mock.Mock(return_value="same"),
            _read_stamp=mock.Mock(return_value="same"),
        ), mock.patch.object(venv.sys, "version_info", (3, 14, 2, "final", 0)):
            venv.ensure_environment()
        self.assertEqual(written, ["3.14"])


@mock.patch.dict(os.environ, {"NO_COLOR": "1"})
class FingerprintTests(unittest.TestCase):
    def test_folders_of_a_killed_environment_build_are_removed_once_they_are_old(self):
        with tempfile.TemporaryDirectory() as folder:
            venv_dir = str(Path(folder, ".venv"))
            old_staging = Path(venv_dir + ".staging-1234abcd")
            old_previous = Path(venv_dir + ".previous-1234abcd")
            fresh = Path(venv_dir + ".staging-5678ef00")
            other = Path(folder, "keep-me")
            for path in (old_staging, old_previous, fresh, other):
                (path / "Scripts").mkdir(parents=True)
            two_hours_ago = time.time() - 7200
            for path in (old_staging, old_previous, other):
                os.utime(path, (two_hours_ago, two_hours_ago))
            with mock.patch.object(venv, "VENV_DIR", venv_dir):
                venv.remove_abandoned_venvs()
            self.assertFalse(old_staging.exists())
            self.assertFalse(old_previous.exists())
            self.assertTrue(fresh.exists(), "a build that may still be running keeps its folder")
            self.assertTrue(other.exists())

    def test_fingerprint_is_stable_and_sees_lock_changes(self):
        with support.temporary_settings() as (_, load):
            settings = load()
            first = venv.environment_fingerprint(settings)
            self.assertEqual(first, venv.environment_fingerprint(settings))
            Path(venv.UV_LOCK_PATH).write_text("changed", encoding="utf-8")
            self.assertNotEqual(first, venv.environment_fingerprint(settings))
            Path(venv.UV_LOCK_PATH).unlink()

            with mock.patch.object(venv, "LOCAL_PACKAGES_PATH", str(Path(venv.UV_LOCK_PATH).with_name("local.json"))):
                before = venv.environment_fingerprint(settings)
                Path(venv.LOCAL_PACKAGES_PATH).write_text('{"packages":["camera"]}', encoding="utf-8")
                self.assertNotEqual(before, venv.environment_fingerprint(settings))

    def test_fingerprint_ignores_bytecode_but_sees_installed_packages(self):
        """The first import after Setup writes site-packages/__pycache__; that must keep the fast path."""
        with support.temporary_settings() as (_, load), tempfile.TemporaryDirectory() as venv_dir:
            site_packages = Path(venv_dir, "Lib", "site-packages")
            site_packages.mkdir(parents=True)
            (site_packages / "six.py").write_text("", encoding="utf-8")
            with mock.patch.object(venv, "VENV_DIR", venv_dir):
                settings = load()
                first = venv.environment_fingerprint(settings)
                (site_packages / "__pycache__").mkdir()
                (site_packages / "__pycache__" / "six.cpython-314.pyc").write_bytes(b"")
                self.assertEqual(first, venv.environment_fingerprint(settings))
                (site_packages / "requests-2.32.0.dist-info").mkdir()
                self.assertNotEqual(first, venv.environment_fingerprint(settings))


# What "uv export --frozen --format requirements-txt --no-hashes --no-emit-project" prints (uv 0.13).
UV_EXPORT = """\
# This file was autogenerated by uv via the following command:
#    uv export --frozen --format requirements-txt --no-hashes --no-emit-project
certifi==2026.10.23
    # via requests
colorama==0.4.6 ; sys_platform == 'win32'
    # via rich
idna==3.20
    # via
    #   anyio
    #   requests
anyio==4.0.0
    # via pyapp
markdown-it-py==4.3.0
    # via rich
mdurl==0.1.2
    # via markdown-it-py
mypkg @ https://example.org/mypkg-1.0.whl
    # via pyapp
requests==2.34.2
    # via pyapp
rich==15.0.0
    # via pyapp
"""


@mock.patch.dict(os.environ, {"NO_COLOR": "1"})
class PackageListTests(unittest.TestCase):
    """dev tool list-packages: main packages and dependencies from uv's own data."""

    def setUp(self):  # pyrefly: ignore[missing-override-decorator]
        from pyapp.DONT_CHANGE.scripts.dev_tools import package_list

        self.tool = package_list
        self.locked = package_list.parse_export(UV_EXPORT)

    def test_versions_and_who_needs_what_come_from_the_export(self):
        self.assertEqual(self.locked["certifi"], ("2026.10.23", ["requests"]))
        self.assertEqual(self.locked["colorama"].version, "0.4.6")  # the marker is not part of it
        self.assertEqual(self.locked["idna"].needed_by, ["anyio", "requests"])  # several requirers
        self.assertEqual(self.locked["mypkg"].version, "https://example.org/mypkg-1.0.whl")
        self.assertEqual(len(self.locked), 9)  # the header comment is not a package

    def test_dependencies_are_traced_to_the_main_packages_they_serve(self):
        main = {"requests", "rich", "anyio", "mypkg"}
        self.assertEqual(self.tool.served_main_packages("mdurl", self.locked, main), ["rich"])
        self.assertEqual(self.tool.served_main_packages("idna", self.locked, main), ["anyio", "requests"])
        self.assertEqual(self.tool.dependency_count("rich", self.locked, main), 3)  # colorama, markdown-it-py, mdurl

    def test_the_report_shows_problems_and_packages_installed_by_hand(self):
        import contextlib
        import io

        declared = [
            ("requests>=2", "packages"),
            ("rich", "packages"),
            ("anyio", "requirements_path"),
            ("mypkg", "packages"),
        ]
        declared.append(("numpy", "packages"))  # declared, but not locked yet
        installed = {name: locked.version for name, locked in self.locked.items()}
        installed["certifi"] = "2020.1.1"  # another version than uv.lock
        del installed["mdurl"]  # missing
        installed["six"] = "1.16.0"  # installed by hand
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            problems = self.tool.show(declared, self.locked, installed)
        text = output.getvalue()
        self.assertEqual(problems, 3)
        self.assertRegex(text, r"requests\s+>=2\s+2\.34\.2\s+\+ 2 dependencies")  # certifi, idna
        self.assertRegex(text, r"mypkg\s+\(link\)\s+no dependencies")
        self.assertNotIn("example.org", text)  # a long link would widen the whole column
        self.assertIn("from requirements_path", text)
        self.assertIn("not in uv.lock yet", text)
        self.assertIn("installed: 2020.1.1", text)
        self.assertRegex(text, r"mdurl\s+0\.1\.2\s+needed by markdown-it-py  \(for rich\)\s+not installed")
        self.assertRegex(text, r"Installed by hand \(1\)[\s\S]*six\s+1\.16\.0")

    def test_newer_versions_within_and_beyond_the_limits(self):
        newest = self.tool.parse_outdated(
            '[{"name": "idna", "version": "3.4", "latest_version": "3.20"},'
            ' {"name": "rich", "version": "13.9.4", "latest_version": "15.0.0"},'
            ' {"name": "certifi", "version": "1", "latest_version": "3"}]'
        )
        # uv lock --upgrade --dry-run: what an upgrade within the limits would install.
        allowed = self.tool.parse_upgrades(
            "Resolved 11 packages in 233ms\nUpdate idna v3.4 -> v3.20\nUpdate certifi v1 -> v2\n"
        )
        extras = self.tool.Extras(frozenset(), newest, allowed)
        self.assertEqual(self.tool._update_note("idna", extras), "update: 3.20 (upgrade_packages)")
        self.assertEqual(self.tool._update_note("rich", extras), "newest 15.0.0, held back by the limits")
        self.assertEqual(
            self.tool._update_note("certifi", extras), "update: 2 (upgrade_packages), newest 3 needs other limits"
        )
        self.assertEqual(self.tool._update_note("mdurl", extras), "")  # current
        self.assertEqual(self.tool._update_note("idna", self.tool.Extras(frozenset(), None, {})), "")  # not checked

    def newer_versions(self, failing: str = "", tree: str = "", limit: str = "<14"):
        """newer_versions with uv's answers; the uv command that starts with `failing` fails.

        tree = uv's answer to which packages need rich; limit = the app's own limit of rich.
        """
        answers = {
            "pip": '[{"name": "rich", "latest_version": "99.0"}, {"name": "idna", "latest_version": "98.0"}]',
            "lock": "",
            "export": UV_EXPORT,
            "tree": tree,
        }

        def uv(arguments: List[str], check: bool = True):
            name = "tree" if arguments[1:2] == ["tree"] else arguments[0]
            if name == failing:
                return 2, "", "error: no connection"
            # uv writes the preview of an upgrade to stderr.
            return 0, answers[name], "Update idna v3.4 -> v98.0\nUpdate requests v2 -> v97.0\n" * (name == "lock")

        with mock.patch.object(self.tool, "run_uv_captured", side_effect=uv):
            return self.tool.newer_versions(self.tool.own_limits(["requests", f"rich{limit}"]))

    def test_newer_versions_put_main_packages_first(self):
        found = self.newer_versions()
        self.assertEqual(
            [(item.name, item.new, item.is_main, item.excluded) for item in found],
            [("requests", "97.0", True, False), ("rich", "99.0", True, True), ("idna", "98.0", False, False)],
        )

    def test_a_failed_version_check_is_never_reported_as_up_to_date(self):
        for failing in ("pip", "lock", "export", "tree"):
            with self.subTest(failing=failing), self.assertRaisesRegex(SetupError, "no connection"):
                self.newer_versions(failing)

    def test_the_issue_text_lists_main_packages_and_folds_dependencies(self):
        from pyapp.DONT_CHANGE.scripts.github import package_updates_issue

        found = self.newer_versions()
        report = self.tool.updates_report(found)
        marker, main = report.split("\n", 1)
        self.assertTrue(marker.startswith(package_updates_issue.MARKER))
        self.assertIn("rich", marker)
        self.assertNotIn("idna", marker)  # a new dependency version alone must not reopen a closed issue
        main, dependencies = main.split("<details>")
        self.assertRegex(main, r"\[rich\]\(\S+\) \| \S+ \| 99\.0 \| excluded by your limit `<14` \|")
        self.assertNotIn("idna", main)
        self.assertRegex(dependencies, r"\| idna \| \S+ \| 98\.0 \|")
        self.assertEqual(self.tool.updates_report([item for item in found if not item.is_main]), "")

    def test_a_version_that_another_package_blocks_is_no_reason_for_an_issue(self):
        tree = (
            "rich v13.9.4\n"
            "\u251c\u2500\u2500 Typer_X v1.2 [requires: rich >=10, <99]\n"
            "\u251c\u2500\u2500 other v2 (extra: cli) [requires: rich[jupyter] >=2]\n"
            "\u2514\u2500\u2500 any v3 [requires: rich *]\n"
        )
        for limit in ("", "<14"):  # raising the own limit would not help either
            with self.subTest(limit=limit):
                found = self.newer_versions(tree=tree, limit=limit)
                (rich,) = [item for item in found if item.name == "rich"]
                self.assertEqual((rich.limit, rich.waiting_for), ("", "typer-x (<99)"))
                report = self.tool.updates_report(found)
                self.assertNotIn("rich", report.split("\n", 1)[0])  # it must not reopen a closed issue
                self.assertIn("- rich 99.0: waiting for typer-x (<99)", report)
                self.assertNotIn("change the limit", report)
                self.assertEqual(self.tool.updates_report([rich]), "")
        (rich,) = [item for item in self.newer_versions(limit="") if item.name == "rich"]
        self.assertEqual(rich.waiting_for, "other packages")  # uv refuses it, but no single limit explains why

    def test_only_the_limits_that_exclude_a_version_are_named(self):
        for limits, version, expected in (
            (">=1.22, <2.6", "2.6.0", "<2.6"),
            (">=1.22, <2.6", "2.5.9", ""),
            ("<=2.6", "2.6.0", ""),
            ("==2.*", "3.0", "==2.*"),
            ("==2.0.*", "2", ""),
            ("~=1.4", "1.9", ""),
            ("~=1.4.2", "1.5", "~=1.4.2"),
            ("!=3.1, >2", "3.1.0", "!=3.1"),
            ("==5.1.0.95", "5.1.0.96", "==5.1.0.95"),
            ("", "1", ""),
            ("*", "1", ""),
            ("(direct link)", "1", "(direct link)"),
        ):
            with self.subTest(limits=limits, version=version):
                self.assertEqual(self.tool.excluding(limits, version), expected)

    def test_main_packages_no_code_imports_are_marked(self):
        providers = {"requests": ["requests"], "rich": ["rich"], "yaml": ["PyYAML"], "_yaml": ["PyYAML"]}
        unused = self.tool.unused_packages(
            {"requests", "rich", "pyyaml", "not-installed"}, providers, {"requests", "yaml"}
        )
        self.assertEqual(unused, {"rich"})  # PyYAML is used through "yaml"; unknown packages are not judged

    def test_installed_packages_are_read_from_uv_pip_list(self):
        self.assertEqual(
            self.tool.parse_installed('[{"name": "Markdown_It_Py", "version": "4.3.0"}]'), {"markdown-it-py": "4.3.0"}
        )
        self.assertEqual(self.tool.parse_installed("not json"), {})


class PypyReadinessTests(unittest.TestCase):
    """change-python to PyPy: packages without a pure-Python or PyPy wheel in uv.lock are reported."""

    LOCK = """version = 1

[[package]]
name = "app"
version = "0.1.0"
source = { virtual = "." }

[[package]]
name = "requests"
version = "2.32.0"
sdist = { url = "https://files/requests-2.32.0.tar.gz" }
wheels = [
    { url = "https://files/requests-2.32.0-py3-none-any.whl" },
]

[[package]]
name = "numpy"
version = "2.3.0"
sdist = { url = "https://files/numpy-2.3.0.tar.gz" }
wheels = [
    { url = "https://files/numpy-2.3.0-cp312-cp312-win_amd64.whl" },
    { url = "https://files/numpy-2.3.0-pp311-pypy311_pp73-win_amd64.whl" },
]

[[package]]
name = "fastlib"
version = "1.0"
sdist = { url = "https://files/fastlib-1.0.tar.gz" }
wheels = [
    { url = "https://files/fastlib-1.0-cp312-abi3-win_amd64.whl" },
    { url = "https://files/fastlib-1.0-pp310-pypy310_pp73-win_amd64.whl" },
]

[[package]]
name = "wheel-only"
version = "3.0"
wheels = [
    { url = "https://files/wheel_only-3.0-cp312-cp312-win_amd64.whl" },
]

[[package]]
name = "linux-only"
version = "1.0"
wheels = [
    { url = "https://files/linux_only-1.0-cp312-cp312-manylinux_2_17_x86_64.whl" },
]
"""

    def test_only_installed_packages_without_a_fitting_wheel_are_reported(self):
        from pyapp.DONT_CHANGE.scripts.env import pypy_check

        installed = ["app", "requests", "numpy", "fastlib", "Wheel_Only"]
        problems = pypy_check.pypy_problems(self.LOCK, installed, "pypy@3.11", "AMD64")
        self.assertEqual([label for label, _ in problems], ["fastlib==1.0", "wheel-only==3.0"])
        self.assertIn("source", problems[0][1])  # pp310 does not fit PyPy 3.11, but it can be built
        self.assertIn("cannot be installed", problems[1][1])
        # Without a version, any PyPy 3 wheel counts.
        any_pypy = pypy_check.pypy_problems(self.LOCK, installed, "pypy", "AMD64")
        self.assertEqual([label for label, _ in any_pypy], ["wheel-only==3.0"])

    def test_requests_and_installed_names(self):
        from pyapp.DONT_CHANGE.scripts.env import pypy_check

        self.assertTrue(pypy_check.is_pypy_request(" PyPy@3.11"))
        self.assertFalse(pypy_check.is_pypy_request("3.13"))
        self.assertEqual(pypy_check.pypy_tag("pypy@3.11"), "pp311")
        with tempfile.TemporaryDirectory() as folder:
            for name in ("Wheel_Only-3.0.dist-info", "requests-2.32.0.dist-info", "requests", "__pycache__"):
                (Path(folder) / name).mkdir()
            self.assertEqual(pypy_check.installed_distributions(Path(folder)), {"wheel-only", "requests"})
        self.assertEqual(pypy_check.installed_distributions(Path(folder)), set())  # deleted folder

    def test_change_python_asks_before_switching_to_pypy_with_problems(self):
        from pyapp.DONT_CHANGE.scripts.dev_tools import python_versions

        with mock.patch.object(
            python_versions, "pypy_problems", return_value=[("wheel-only==3.0", "no wheel")]
        ), mock.patch.object(python_versions, "confirm", return_value=False) as asked, mock.patch.object(
            Path, "read_text", return_value=self.LOCK
        ), mock.patch("builtins.print"):
            self.assertFalse(python_versions.pypy_ready("pypy@3.11"))
        asked.assert_called_once()
        with mock.patch.object(python_versions, "pypy_problems", return_value=[]), mock.patch.object(
            python_versions, "confirm"
        ) as asked, mock.patch.object(Path, "read_text", return_value=self.LOCK), mock.patch("builtins.print"):
            self.assertTrue(python_versions.pypy_ready("pypy@3.11"))
        asked.assert_not_called()


if __name__ == "__main__":
    unittest.main()
