"""The app's own modules that its code loads by name, e.g. importlib.import_module("src.fitting").

Compilers only follow import statements, so without these options such a module is missing in the .exe.
"""

from __future__ import annotations

import ast
import re
import warnings
from pathlib import Path
from typing import Dict, Iterable, List, Set

# How each compiler is told to include a module.
OPTIONS = {"nuitka": "--include-module=", "pyinstaller": "--hidden-import="}
# "package.module" or "package.module:function".
_NAME = re.compile(r"[^\W\d]\w*(?:\.[^\W\d]\w*)*(?::[^\W\d]\w*)?")


def named_modules(main_script: Path, sources: Iterable[Path]) -> List[str]:
    """The modules below the main script's folder that a text in ``sources`` names.

    Parameters
    ----------
    main_script
        The script that is compiled; modules are named relative to its folder.
    sources
        The app's Python files. Tests are left out.

    Notes
    -----
    A text counts when it is the whole name of an existing module with a dot in it, also followed by a
    function ("src.jobs.run", "src.jobs:run"). A name without a dot is too often an ordinary word, so it
    only counts directly in import_module(...) or __import__(...). Names put together at runtime are not
    found: they need include_packages.
    """
    root = main_script.resolve().parent
    files = [path.resolve() for path in sources]
    files = [path for path in files if root in path.parents and not _is_test(path.relative_to(root))]
    modules: Dict[str, Path] = {}
    for path in files:
        parts = path.relative_to(root).with_suffix("").parts
        name = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
        if name and path != main_script.resolve():
            modules[name] = path
    found: Set[str] = set()
    for path in files:
        for text in _names_in(path):
            package = text.rpartition(".")[0]
            for name in (text, package) if "." in package else (text,):
                if name in modules and modules[name] != path:
                    found.add(name)
                    break
    return sorted(found)


# --- Private helpers ---


def _is_test(path: Path) -> bool:
    return any(part in ("test", "tests") for part in path.parts[:-1]) or path.name.startswith(("test_", "conftest."))


def _names_in(path: Path) -> Set[str]:
    """Texts in a file that can be a module's name, without a ":function" at the end."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # e.g. invalid escapes in the app's texts
            tree = ast.parse(path.read_bytes())
    except (OSError, SyntaxError, ValueError):
        return set()  # validate_sources reports it, or the app's Python is newer than this one
    names: Set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and "." in node.value:
            if _NAME.fullmatch(node.value):
                names.add(node.value.partition(":")[0])
        elif isinstance(node, ast.Call) and node.args:
            called = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            first = node.args[0]
            by_name = called in ("import_module", "__import__")
            if by_name and isinstance(first, ast.Constant) and isinstance(first.value, str):
                names.add(first.value)
    return names
