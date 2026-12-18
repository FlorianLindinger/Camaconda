"""Traceback reports (scripts/runtime/_pyapp.py) and their rendering (scripts/traceback_render.py)."""

from __future__ import annotations

import runpy
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

from project_location import CODE  # noqa: F401 - makes "pyapp" importable

# isort: split

from pyapp.DONT_CHANGE.scripts.runtime import _pyapp
from pyapp.DONT_CHANGE.scripts.traceback_render import editor_linker, render


def report_for(source: str, extra_lines: int = 2):
    """Run source as an app file and return the report of the exception it raises."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "main.py"
        path.write_text(textwrap.dedent(source), encoding="utf-8")
        try:
            runpy.run_path(str(path), run_name="__main__")
        except BaseException as error:
            return _pyapp.build_report(error, str(path), folder, (extra_lines, extra_lines))
    raise AssertionError("the source did not raise")


class ReportTests(unittest.TestCase):
    def test_the_report_lists_the_installed_packages_once_each_and_sorted(self):
        packages = report_for("raise ValueError('broken')\n")["packages"]
        names = [name for name, _version in packages]
        self.assertEqual(names, sorted(names, key=lambda name: name.lower().replace("_", "-").replace(".", "-")))
        self.assertEqual(len({name.lower() for name in names}), len(names))
        with mock.patch.object(_pyapp, "installed_packages", side_effect=OSError("broken metadata")):
            self.assertEqual(report_for("raise ValueError('broken')\n")["packages"], [])

    def test_outcome_has_no_frame_payload_and_preserves_failure_category(self):
        report = report_for("class SystemExit(Exception): pass\nraise SystemExit('failed')")
        outcome = _pyapp.process_outcome(_pyapp.WrapperExit.APP_FAILED, report)
        self.assertEqual(outcome["kind"], "error")
        self.assertIn("failed", outcome["summary"])
        self.assertNotIn("variables", outcome)
        self.assertNotIn("packages", outcome)

    def test_shared_globals_are_captured_once_at_failure(self):
        report = report_for("value=42\ndef f(n):\n if n:f(n-1)\n else:raise ValueError()\nf(5)")
        frames = report["variables"][-1]["frames"]
        self.assertEqual(frames[-1]["globals"]["value"], "42")
        self.assertEqual(sum("value" in frame["globals"] for frame in frames), 1)

    def test_variable_snapshot_contains_frame_locals_globals_and_unredacted_values(self):
        report = report_for(
            'GLOBAL_VALUE = 42\ndef fail():\n    local_value = [1, 2]\n    password = "example"\n    raise ValueError("broken")\nfail()\n'
        )
        frame = report["variables"][-1]["frames"][-1]
        self.assertEqual(frame["name"], "fail")
        self.assertEqual(frame["locals"]["local_value"], "[1, 2]")
        self.assertEqual(frame["locals"]["password"], "'example'")
        self.assertEqual(frame["globals"]["GLOBAL_VALUE"], "42")
        exported = _pyapp.variable_dump(report)
        self.assertIn("LOCALS", exported)
        self.assertIn("GLOBALS", exported)
        self.assertIn("password = 'example'", exported)
        self.assertNotIn("GLOBALS", "\n".join(render(report, colors=False)))

    def test_crash_preview_skips_custom_repr_even_inside_containers(self):
        class Probe:
            called = False

            def __repr__(self):
                self.called = True
                return "unexpected"

        probe = Probe()
        text = _pyapp.snapshot_value({"nested": [probe, "x" * 1000000]})
        self.assertFalse(probe.called)
        self.assertIn("custom repr skipped", text)
        self.assertLess(len(text), 4200)

    def test_raising_repr_does_not_replace_the_original_exception(self):
        report = report_for(
            'class Bad:\n    def __repr__(self):\n        raise SystemExit(7)\nvalue = Bad()\nraise ValueError("original")\n'
        )
        self.assertEqual(report["exception_type"], "ValueError")
        self.assertIn("unrepresentable", report["variables"][-1]["frames"][-1]["globals"]["value"])

    def test_variable_snapshots_follow_visible_exception_chains(self):
        report = report_for(
            'try:\n    raise KeyError("first")\nexcept KeyError as error:\n    raise ValueError("second") from error\n'
        )
        self.assertEqual([entry["exception_type"] for entry in report["variables"]], ["KeyError", "ValueError"])

    def test_chain_order_and_relations(self):
        report = report_for(
            """
            try:
                raise KeyError('first')
            except KeyError as error:
                raise ValueError('second') from error
            """
        )
        chain = report["chain"]
        self.assertEqual([entry["exception_only"][0].split(":")[0] for entry in chain], ["KeyError", "ValueError"])
        self.assertIn("direct cause", chain[1]["relation"])

    def test_suppressed_context_is_left_out(self):
        report = report_for(
            """
            try:
                raise KeyError('hidden')
            except KeyError:
                raise ValueError('shown') from None
            """
        )
        self.assertEqual(len(report["chain"]), 1)
        self.assertEqual([entry["exception_type"] for entry in report["variables"]], ["ValueError"])

    def test_notes_are_kept(self):
        if sys.version_info < (3, 11):
            self.skipTest("exception notes need Python 3.11+")
        report = report_for("e = ValueError('x')\ne.add_note('a note')\nraise e\n")
        self.assertIn("a note", "\n".join(report["chain"][-1]["exception_only"]))

    def test_exception_groups_use_cpython_formatting(self):
        if sys.version_info < (3, 11):
            self.skipTest("exception groups need Python 3.11+")
        report = report_for("raise ExceptionGroup('group', [ValueError(1), TypeError(2)])\n")
        self.assertTrue(report["has_group"])
        text = "\n".join(render(report))
        self.assertIn("ExceptionGroup", text)
        self.assertIn("TypeError", text)

    def test_exception_group_children_keep_their_own_frame_variables(self):
        if sys.version_info < (3, 11):
            self.skipTest("exception groups need Python 3.11+")
        report = report_for(
            'errors = []\nfor number in (1, 2):\n    try:\n        def fail(value):\n            raise ValueError(value)\n        fail(number)\n    except ValueError as error:\n        errors.append(error)\nraise ExceptionGroup("group", errors)\n'
        )
        leaves = [entry for entry in report["variables"] if entry["exception_type"] == "ValueError"]
        self.assertEqual([entry["frames"][-1]["locals"]["value"] for entry in leaves], ["1", "2"])

    def test_success_rules_for_system_exit(self):
        for code, success in ((None, True), (0, True), (False, True), (1, False), (True, False), ("x", False)):
            self.assertEqual(_pyapp.exit_code_is_success(code), success, code)

    def test_explicit_exit_code_mapping(self):
        mapping = _pyapp.EXIT_MODE_FOR_WRAPPER_EXIT
        self.assertEqual(mapping[_pyapp.WrapperExit.SUCCESS], _pyapp.ExitMode.SUCCESS)
        self.assertEqual(mapping[_pyapp.WrapperExit.APP_FAILED], _pyapp.ExitMode.APP_EXIT)
        self.assertNotIn(_pyapp.WrapperExit.INIT_FAILED, mapping)
        self.assertFalse(set(vars(_pyapp.WrapperExit).values()) & {_pyapp.ExitMode.APP_EXIT, _pyapp.ExitMode.NO_REPORT})


class RenderTests(unittest.TestCase):
    def test_plain_text_has_context_and_marker(self):
        report = report_for("x = 1\ny = 2\nraise RuntimeError('boom')\n")
        text = "\n".join(render(report, colors=False))
        self.assertIn("RuntimeError: boom", text)
        self.assertIn(">", text)
        self.assertNotIn("\x1b[", text)

    def test_frames_of_the_import_system_become_one_line(self):
        report = report_for("import importlib\nimportlib.import_module('no_such_module_xyz')\n")
        text = "\n".join(render(report, colors=False))
        self.assertNotIn("<frozen importlib._bootstrap>", text)
        self.assertRegex(text, r"\.\.\. \d+ frames inside Python's import system")
        self.assertIn("ModuleNotFoundError: No module named 'no_such_module_xyz'", text)

    def test_error_comes_before_the_metadata(self):
        report = report_for("raise RuntimeError('boom')\n")
        lines = render(report, colors=False)
        error = next(index for index, line in enumerate(lines) if line.startswith("RuntimeError: boom"))
        script = next(index for index, line in enumerate(lines) if line.startswith("Script  "))
        self.assertLess(error, script)
        self.assertEqual(lines[0], "")
        self.assertEqual(set(lines[-1]), {"─"})

    def test_lines_before_and_after_are_separate(self):
        source = "a = 1\nb = 2\nc = 3\nraise RuntimeError('boom')\nd = 4\ne = 5\n"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "main.py"
            path.write_text(source, encoding="utf-8")
            try:
                runpy.run_path(str(path), run_name="__main__")
            except RuntimeError as error:
                report = _pyapp.build_report(error, str(path), folder, (2, 1))
            else:
                self.fail("the source did not raise")
        numbers = [number for number, _ in report["chain"][-1]["frames"][-1]["context"]]
        self.assertEqual(numbers, [2, 3, 4, 5])

    def test_frames_link_to_their_line_in_the_chosen_editor(self):
        report = report_for("x = 1\nraise RuntimeError('boom')\n")
        frame = report["chain"][-1]["frames"][-1]
        lines = render(report, colors=True, link=editor_linker("vscode"))
        linked = [line for line in lines if "\x1b]8;;vscode://file/" in line]
        path = Path(frame["filename"]).absolute().as_posix()
        target = f"{quote(path, safe='/:')}:{frame['lineno']}\x1b\\"
        self.assertTrue(any(target in line for line in linked), linked)  # runpy's frame gets one too
        self.assertNotIn("\x1b]8;;", "\n".join(render(report, colors=True)))  # no linker: plain text
        self.assertIsNone(editor_linker(""))
        pycharm = editor_linker("pycharm")
        self.assertEqual(pycharm and pycharm("C:\\a b\\x.py", 3), "pycharm://open?file=C:/a%20b/x.py&line=3")

    def test_colored_lines_keep_a_black_background(self):
        report = report_for("raise RuntimeError('boom')\n")
        for line in render(report, colors=True):
            self.assertTrue(line.startswith("\x1b[40m"), repr(line))


if __name__ == "__main__":
    unittest.main()
