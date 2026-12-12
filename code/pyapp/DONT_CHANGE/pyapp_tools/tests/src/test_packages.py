"""Generated pyproject.toml: round trip of the package list and copying `uv add` changes back."""

import contextlib
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import List
from unittest import mock

import support  # first: makes the template importable

# isort: split

from pyapp.DONT_CHANGE.scripts import config
from pyapp.DONT_CHANGE.scripts.env import pyproject, venv
from pyapp.DONT_CHANGE.scripts.errors import NeedsVisibleConsole, SettingsError, SetupError
from pyapp.DONT_CHANGE.scripts.standalone import python_request


@mock.patch.dict(os.environ, {"NO_COLOR": "1"})
class PyprojectTests(unittest.TestCase):
    def test_requirements_with_quotes_survive_restarts(self):
        packages = ['pywin32; sys_platform == "win32"', "pkg[extra] ; python_version < '3.12'", "requests>=2"]
        with support.temporary_settings() as (_, load):
            config.set_list_setting("packages", packages)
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
            config.set_list_setting("packages", [])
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
            config.set_list_setting("packages", ["requests"])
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
        config.validate(load())
        self.assertEqual(config.all_packages(load()), ["requests", "numpy>=2"])
        pyproject.reconcile_pyproject(load(), (3, 14))
        self.assertEqual(pyproject.declared_dependencies(), ["requests", "numpy>=2"])

    def test_problems_in_the_file_are_named(self):
        for content, expected in (("-r other.txt\n", "-r other.txt"), ("Requests>=2\n", "also in")):
            with self.subTest(content=content):
                _, load = self.settings_with(content)
                with self.assertRaises(SettingsError) as raised:
                    config.validate(load())
                self.assertIn(expected, str(raised.exception))
        path, load = self.settings_with("numpy\n")
        (path.parent / "requirements.txt").unlink()
        with self.assertRaises(SettingsError) as raised:
            config.validate(load())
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
