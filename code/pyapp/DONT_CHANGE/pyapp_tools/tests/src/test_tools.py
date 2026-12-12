"""pyapp_tools: test_fresh_clone, test_all_pythons and check_path_lengths, without a clone or a build."""

from __future__ import annotations

import ast
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from project_location import DONT_CHANGE

with mock.patch.object(sys, "path", [str(DONT_CHANGE / "pyapp_tools" / "src"), *sys.path]):
    import _git
    import _ui
    import check_path_lengths as paths_tool
    import ignore_local_environment_pins as pins_tool
    import test_all_pythons as python_tool
    import test_fresh_clone as clone_tool


def assigned_values(source: str):
    """{name: value} of the plain assignments of a source text, the last one winning."""
    values = {}
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            values[node.targets[0].id] = ast.literal_eval(node.value)
    return values


@unittest.skipUnless(shutil.which("git"), "Git required")
class HideGeneratedPinsTests(unittest.TestCase):
    def make_repository(self, root: Path) -> Path:
        _git.output(root, "init", "-q")
        ignore = root / pins_tool.IGNORE_PATH
        ignore.parent.mkdir(parents=True)
        pyapp_ignore = ignore.parent.parent / ".gitignore"
        pyapp_ignore.write_bytes(b"/generated/*\n!/generated/.python-version\n!/generated/uv.lock\n")
        for name in pins_tool.PINS:
            (ignore.parent / name).write_bytes(b"keep")
        return ignore

    def test_round_trip_hides_only_the_pins_and_preserves_a_custom_rule(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            ignore = self.make_repository(root)
            original = b"# existing local rule\n/other"
            ignore.write_bytes(original)
            status = ["status", "--short", "--untracked-files=all", "--", "code/pyapp/generated"]
            before = _git.output(root, *status)
            self.assertIn(b"uv.lock", before)
            self.assertIn(b".python-version", before)

            pins_tool.set_hidden(root, True)
            after = ignore.read_bytes()
            self.assertEqual(_git.output(root, *status), b"")
            pins_tool.set_hidden(root, True)
            self.assertEqual(ignore.read_bytes(), after)
            pins_tool.set_hidden(root, False)
            self.assertEqual(ignore.read_bytes(), original)
            self.assertEqual(_git.output(root, *status), before)
            for name in pins_tool.PINS:
                self.assertEqual((ignore.parent / name).read_bytes(), b"keep")

    def test_hiding_a_tracked_pin_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            ignore = self.make_repository(root)
            _git.output(root, "add", "code/pyapp/generated/uv.lock")
            with self.assertRaisesRegex(RuntimeError, "already tracks"):
                pins_tool.set_hidden(root, True)
            self.assertFalse(ignore.exists())


class FreshCloneTests(unittest.TestCase):
    def test_setup_in_the_clone_cannot_touch_the_real_shortcuts(self):
        values = assigned_values(
            "start_menu_shortcuts = True\ndesktop_shortcuts = ['terminal']\n" + clone_tool.TEST_SETTINGS
        )
        self.assertIs(values["start_menu_shortcuts"], False)
        self.assertEqual(values["desktop_shortcuts"], [])

    def test_no_window_can_wait_for_someone(self):
        values = assigned_values(clone_tool.TEST_SETTINGS)
        self.assertIs(values["close_after_success"], True)
        self.assertIs(values["close_after_failure"], True)

    def test_main_script_value_understands_the_settings_file(self):
        text = 'main_script_path: str = "first.py"\nmain_script_path = "..\\\\main.py"\n'
        self.assertEqual(clone_tool.main_script_value(text), "..\\main.py")
        with self.assertRaises(RuntimeError):
            clone_tool.main_script_value("other = 1\n")

    def make_project(self, root: Path, main_script: str) -> Path:
        settings = root / "code" / "pyapp" / "developer_settings.py"
        settings.parent.mkdir(parents=True)
        settings.write_text(f"main_script_path = {main_script!r}\n", encoding="utf-8")
        (root / "code" / "main.py").write_text("real app", encoding="utf-8")
        return settings

    def test_an_absolute_main_script_is_replaced_in_the_clone_only(self):
        with tempfile.TemporaryDirectory() as folder:
            project, clone = Path(folder) / "project", Path(folder) / "clone"
            original = project / "code" / "main.py"
            self.make_project(project, str(original.parent.resolve() / "main.py"))
            clone_settings = self.make_project(clone, str(original.parent.resolve() / "main.py"))

            clone_tool.prepare_clone(clone, Path(folder) / "marker.txt", project)

            self.assertEqual(original.read_text(encoding="utf-8"), "real app")
            self.assertIn("marker.txt", (clone / "code" / "main.py").read_text(encoding="utf-8"))
            # The clone's launcher must run the clone's probe, not the original app.
            self.assertEqual(
                assigned_values(clone_settings.read_text(encoding="utf-8"))["main_script_path"], "..\\main.py"
            )

    def test_a_relative_main_script_stays_relative(self):
        with tempfile.TemporaryDirectory() as folder:
            project, clone = Path(folder) / "project", Path(folder) / "clone"
            self.make_project(project, "..\\main.py")
            self.make_project(clone, "..\\main.py")
            clone_tool.prepare_clone(clone, Path(folder) / "marker.txt", project)
            self.assertEqual((project / "code" / "main.py").read_text(encoding="utf-8"), "real app")
            self.assertIn("marker.txt", (clone / "code" / "main.py").read_text(encoding="utf-8"))

    def test_a_main_script_outside_the_clone_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            project, clone = Path(folder) / "project", Path(folder) / "clone"
            outside = Path(folder) / "elsewhere.py"
            outside.write_text("keep", encoding="utf-8")
            self.make_project(project, "..\\main.py")
            self.make_project(clone, "..\\..\\..\\elsewhere.py")
            with self.assertRaises(RuntimeError):
                clone_tool.prepare_clone(clone, Path(folder) / "marker.txt", project)
            self.assertEqual(outside.read_text(encoding="utf-8"), "keep")
            with self.assertRaises(RuntimeError):
                clone_tool.clone_main_script(clone, str(outside), project)

    def test_batch_command_quotes_paths_with_spaces(self):
        command = clone_tool.batch_command(Path("C:/a b/x.cmd"), "arg")
        self.assertTrue(command.startswith('cmd.exe /d /s /c ""'))
        self.assertTrue(command.endswith(' "arg""'))

    def test_status_separates_new_files(self):
        changed, new = clone_tool.split_status(" M a.py\n?? b.py\nA  c.py\n")
        self.assertEqual((changed, new), (["a.py", "c.py"], ["b.py"]))

    def test_the_launcher_variables_are_not_inherited(self):
        with mock.patch.dict("os.environ", {"PYAPP_PYTHON": "x", "OTHER": "y"}):
            env = clone_tool.clean_environment()
        self.assertNotIn("PYAPP_PYTHON", env)
        self.assertEqual(env["OTHER"], "y")


class ToolOutputTests(unittest.TestCase):
    def test_output_to_the_nul_device_is_switched_to_utf8(self):
        # Windows reports NUL as a terminal, but Python writes to it in the legacy code page.
        nul = mock.Mock(encoding="cp1252")
        nul.isatty.return_value = True
        _ui.use_utf8(nul)
        nul.reconfigure.assert_called_once_with(encoding="utf-8", errors="replace")

    def test_a_utf8_console_is_left_alone(self):
        for encoding in ("utf-8", "UTF8"):
            console = mock.Mock(encoding=encoding)
            _ui.use_utf8(console)
            console.reconfigure.assert_not_called()
        _ui.use_utf8(None)  # a pythonw launch has no stream


class AllPythonsTests(unittest.TestCase):
    def test_newest_stable_ignores_prereleases_and_other_builds(self):
        downloads = [
            {"implementation": "cpython", "variant": "default", "version": "3.9.1"},
            {"implementation": "cpython", "variant": "default", "version": "3.14.2"},
            {"implementation": "cpython", "variant": "default", "version": "3.15.0a1"},
            {"implementation": "cpython", "variant": "freethreaded", "version": "3.16.0"},
            {"implementation": "pypy", "variant": "default", "version": "3.17.0"},
        ]
        self.assertEqual(python_tool.newest_stable(downloads), "3.14")

    def test_no_downloads_is_a_clear_problem(self):
        with self.assertRaises(RuntimeError):
            python_tool.newest_stable([])

    def test_summary_reads_the_unittest_output(self):
        output = "noise\nRan 130 tests in 11.0s\n\nOK (skipped=2)\n"
        self.assertEqual(python_tool.summary_of(output), ("130", "OK (skipped=2)"))
        self.assertEqual(python_tool.summary_of("crashed"), ("?", "no result"))

    def test_failure_details_skip_the_noise_before_the_reports(self):
        output = "printed while running\n=====\nFAIL: x\n"
        self.assertEqual(python_tool.failure_details(output), ["=====", "FAIL: x"])

    def test_default_matrix_includes_the_configured_template_python(self):
        with mock.patch.object(sys, "argv", ["test_all_pythons.py"]), mock.patch.object(
            python_tool, "configured_python_request", return_value="3.13"
        ), mock.patch.object(python_tool, "find_uv", return_value="uv"), mock.patch.object(
            python_tool, "resolve_requests", return_value=[]
        ) as resolve, mock.patch("builtins.print"):
            self.assertEqual(python_tool.main(), 0)
        resolve.assert_called_once_with("uv", ["3.8", "3.13", "newest"])

    def test_configured_python_uses_the_setting_and_can_fall_back_to_the_default(self):
        with tempfile.TemporaryDirectory() as folder:
            code = Path(folder)
            pyapp = code / "pyapp"
            launcher = pyapp / "DONT_CHANGE"
            defaults = launcher / "data" / "developer_settings_default.py"
            defaults.parent.mkdir(parents=True)
            defaults.write_text('python_version: str = "3.14"\n', encoding="utf-8")
            with mock.patch.object(python_tool, "CODE_DIR", code), mock.patch.object(
                python_tool, "DONT_CHANGE_DIR", launcher
            ):
                self.assertEqual(python_tool.configured_python_request(), "3.14")
                settings = pyapp / "developer_settings.py"
                settings.write_text('python_version = "3.13"\n', encoding="utf-8")
                self.assertEqual(python_tool.configured_python_request(), "3.13")
                settings.write_text('python_version = ""\n', encoding="utf-8")
                self.assertEqual(python_tool.configured_python_request(), "newest")

    def test_duplicates_are_dropped(self):
        with mock.patch.object(python_tool, "uv_output", return_value="[]"):
            self.assertEqual(python_tool.resolve_requests("uv", ["3.8", "3.8", "3.12"]), ["3.8", "3.12"])


class PathLengthTests(unittest.TestCase):
    def test_it_fails_only_without_enough_room_to_grow(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder).resolve() / ("x" * 60 + ".txt")
            file.write_text("", encoding="utf-8")
            room = paths_tool.FILE_LIMIT - len(str(file))
            with mock.patch("builtins.print"):
                for headroom, expected in ((room, 0), (room + 1, 1)):
                    with self.subTest(headroom=headroom):
                        self.assertEqual(paths_tool.main(["5", folder, "--headroom", str(headroom)]), expected)
                self.assertEqual(paths_tool.main(["5", folder, "--headroom", str(room + 1), "--report"]), 0)

    def test_files_that_appear_later_are_counted(self):
        launcher = paths_tool.DONT_CHANGE_DIR
        existing = [
            paths_tool.Entry(str(launcher / "scripts" / "module.py"), False, ""),
            paths_tool.Entry(str(launcher / "tmp" / "cache.txt"), False, ""),  # local: never copied
        ]
        with mock.patch.object(paths_tool, "_cache_tags", return_value={"cpython-399"}):
            later = {entry.path: entry.source for entry in paths_tool.later_paths(existing)}
        self.assertEqual(later[str(launcher / "scripts" / "__pycache__" / "module.cpython-399.pyc")], "bytecode")
        sources = {source for path, source in later.items() if path.endswith("module.py")}
        self.assertEqual(sources, {"update", "update backup"})
        self.assertFalse(any(path.endswith("cache.txt") for path in later))
        self.assertIn("run folder", later.values())


if __name__ == "__main__":
    unittest.main()
