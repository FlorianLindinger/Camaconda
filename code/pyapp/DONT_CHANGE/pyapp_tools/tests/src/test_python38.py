"""The launcher runs on Python 3.8: syntax, library calls and annotations it inspects at runtime."""

import ast
import importlib
import inspect
import os
import re
import sys
import tempfile
import typing
import unittest
from pathlib import Path
from typing import List
from unittest import mock

from project_location import DONT_CHANGE


def launcher_python_files(root: Path = DONT_CHANGE) -> List[Path]:
    # Skip temporary work before descending into it. The app copy runs on the app's own Python.
    excluded = {root / "tmp", root / "data" / "project_files"}
    sources = []
    for folder, directories, files in os.walk(root):
        path = Path(folder)
        directories[:] = [name for name in directories if path / name not in excluded]
        sources.extend(path / name for name in files if name.lower().endswith(".py"))
    return sources


class SourceTests(unittest.TestCase):
    def test_source_scan_skips_temporary_files_and_the_app_copy(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("app_api.py", "scripts/tool.py", "tmp/run/probe.py", "data/project_files/code/main.py"):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            self.assertCountEqual(launcher_python_files(root), [root / "app_api.py", root / "scripts/tool.py"])

    def test_lint_configs_target_python_3_8(self):
        # Ruff and Pyrefly only report newer syntax and library calls when they check against 3.8.
        self.assertIn('target-version = "py38"', (DONT_CHANGE / "ruff.toml").read_text(encoding="utf-8"))
        self.assertIn('python-version = "3.8"', (DONT_CHANGE / "pyrefly.toml").read_text(encoding="utf-8"))

    def test_launcher_code_stays_python_3_8_compatible(self):
        forbidden = {
            r"^\s*match .+:\s*$": "match statement",
            r"\.removeprefix\(|\.removesuffix\(": "str.removeprefix/removesuffix",
            r"\bfunctools\.cache\b|from functools import cache\b": "functools.cache",
            r"zip\([^)]*strict=": "zip(strict=...)",
        }
        for path in launcher_python_files():
            if path.name == "test_python38.py":  # this file names the patterns
                continue
            text = path.read_text(encoding="utf-8")
            for pattern, what in forbidden.items():
                self.assertIsNone(
                    re.search(pattern, text, re.MULTILINE), f"{path.name} uses {what} (needs Python > 3.8)"
                )
            if re.search(r"\b(?:list|dict|tuple|set)\[|\w \| None", text) and path.name not in (
                "_pyapp.py",
                "script_wrapper.py",
            ):
                self.assertIn(
                    "from __future__ import annotations", text, f"{path.name} needs the __future__ import for 3.8"
                )


class AnnotationTests(unittest.TestCase):
    def test_runtime_type_hints(self):
        # Every launcher module (found by walking the folders, so a new one cannot be forgotten),
        # plus the settings and the standalone tools whose annotations are inspected too.
        launcher = sorted(
            "pyapp.DONT_CHANGE." + ".".join(path.relative_to(DONT_CHANGE).with_suffix("").parts)
            for folder in ("scripts",)
            for path in (DONT_CHANGE / folder).rglob("*.py")
            if path.name != "__init__.py" and "__pycache__" not in path.parts
        )
        modules = (
            "pyapp.developer_settings",
            "pyapp.DONT_CHANGE.pyapp_settings",
            *launcher,
            "pyapp.DONT_CHANGE.pyapp_tools.src.make_import_map",
            "pyapp.DONT_CHANGE.pyapp_tools.src.get_startup_time",
        )
        # Standalone tools and the wrapper also import helpers from their own folders.
        paths = [str(DONT_CHANGE / "pyapp_tools" / "src"), str(DONT_CHANGE / "scripts" / "runtime"), *sys.path]
        with mock.patch.object(sys, "path", paths):
            for name in modules:
                module = importlib.import_module(name)
                with self.subTest(module=name):
                    typing.get_type_hints(module)
                for member_name, member in vars(module).items():
                    if getattr(member, "__module__", None) != name:
                        continue
                    # Newer Python can materialize an empty __annotations__ on lookup.
                    # Leave classes with no declared annotations untouched.
                    if inspect.isfunction(member) or (inspect.isclass(member) and "__annotations__" in vars(member)):
                        with self.subTest(module=name, member=member_name):
                            typing.get_type_hints(member)
                    if inspect.isclass(member):
                        for method_name, attribute in vars(member).items():
                            method = attribute
                            if isinstance(attribute, (staticmethod, classmethod)):
                                method = attribute.__func__
                            elif isinstance(attribute, property):
                                method = attribute.fget
                            # Not the methods Python generates, e.g. a NamedTuple's __new__.
                            if inspect.isfunction(method) and method.__module__ == name:
                                with self.subTest(module=name, member=member_name, method=method_name):
                                    typing.get_type_hints(method)

    def test_annotations_avoid_syntax_that_cannot_be_evaluated_on_3_8(self):
        for path in launcher_python_files():
            if DONT_CHANGE / "toolkit" in path.parents:
                continue  # nothing evaluates its annotations; its own tests run on 3.8
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                annotation = None
                if isinstance(node, (ast.arg, ast.AnnAssign)):
                    annotation = node.annotation
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    annotation = node.returns
                if annotation is None:
                    continue
                for part in ast.walk(annotation):
                    with self.subTest(path=str(path.relative_to(DONT_CHANGE)), line=annotation.lineno):
                        if isinstance(part, ast.BinOp):
                            self.assertNotIsInstance(part.op, ast.BitOr, "Use typing.Union or Optional on Python 3.8")
                        if isinstance(part, ast.Subscript) and isinstance(part.value, ast.Name):
                            self.assertNotIn(part.value.id, {"list", "dict", "set", "tuple", "frozenset", "type"})


if __name__ == "__main__":
    unittest.main()
