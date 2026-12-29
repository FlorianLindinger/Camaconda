"""What to add to the build settings when a compiled program misses a module or a file.

compile-app's start test passes the crash report of the program to ``missing_part``.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import List, NamedTuple, Optional, Sequence

_MODULE = re.compile(r"^(?:ModuleNotFoundError|ImportError): No module named (['\"])([\w.]+)\1", re.MULTILINE)
_METADATA = re.compile(r"PackageNotFoundError: (?:No package metadata was found for )?([\w.-]+)")
_FILE = re.compile(r"^FileNotFoundError: .*?: ('(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\")\s*$", re.MULTILINE)
# The folder a single .exe unpacks itself into: PyInstaller's _MEI123, Nuitka's onefile_123_456 (and similar).
_UNPACKED = re.compile(r"[\\/](?:_MEI\w+|onefile_[\w.-]+)[\\/]", re.IGNORECASE)
_EXTRA_ARGS = {
    "module": {"nuitka": "--include-module=", "pyinstaller": "--hidden-import="},
    "metadata": {"nuitka": "--include-distribution-metadata=", "pyinstaller": "--copy-metadata="},
}


class Places(NamedTuple):
    """Where the build got its files from."""

    code: Path  # paths in the build settings start here
    main_script: Path
    site_packages: Path


def missing_part(report: str, backend: str, places: Places, settings: str) -> str:
    """The advice for a crash report; "" if nothing recognizable is missing.

    Parameters
    ----------
    report
        The text of the crash log.
    backend
        "nuitka" or "pyinstaller".
    places
        Where to look for the missing part.
    settings
        Where the build settings are, for the message.
    """
    # The last error is the one that ended the program; it can name earlier ones as its cause.
    found = sorted(
        ((match.start(), kind, match) for kind, pattern in _KINDS for match in pattern.finditer(report)),
        key=lambda item: item[0],
    )
    if not found:
        return ""
    _, kind, match = found[-1]
    if kind == "module":
        return _module_advice(match[2], backend, places, settings)
    if kind == "metadata":
        option = _EXTRA_ARGS["metadata"][backend] + match[1].rstrip(".")
        return _advice(
            f'The build has no version information of the package "{match[1]}".', "extra_args", option, settings
        )
    return _file_advice(str(ast.literal_eval(match[1])), places, settings)


def settings_text(key: str, values: Sequence[str], settings: str) -> str:
    """What to write into the build settings, on lines of its own."""
    return f"Add this to {settings} (keep what is already in the list) and build again:\n    {_line(key, values)}"


# --- Private helpers ---

_KINDS = (("module", _MODULE), ("metadata", _METADATA), ("file", _FILE))


def _module_advice(name: str, backend: str, places: Places, settings: str) -> str:
    folders = [places.main_script.parent, places.code, places.site_packages]
    top = name.partition(".")[0]
    if not any(_is_package(folder / top) or _is_module(folder, top) for folder in folders):
        return (
            f'The module "{name}" is not in your code or the installed packages, so the build cannot contain it.\n'
            "Add its package with the developer tool add, or check the spelling."
        )
    problem = f'The build does not contain the module "{name}".'
    # The parent of a missing module: others in it are probably loaded by name too.
    package = name if any(_is_package(folder / _as_path(name)) for folder in folders) else name.rpartition(".")[0]
    if package:
        return _advice(problem, "include_packages", package, settings)
    return _advice(problem, "extra_args", _EXTRA_ARGS["module"][backend] + name, settings)


def _file_advice(path: str, places: Places, settings: str) -> str:
    unpacked = _UNPACKED.search(path)
    if unpacked is None:
        if Path(path).is_absolute():
            return ""  # somewhere else on the PC: the build cannot help
        if not any((folder / path).exists() for folder in (places.main_script.parent, places.code)):
            return ""
        shown = Path(path).as_posix()
        return (
            f'The program looks for "{shown}" in the folder it was started from, not in its own files.\n'
            f'Use Path(__file__).parent / "{shown}" in your code, and add the file to the build:\n'
            + _file_lines(_source(shown, places) or shown, shown, settings)
        )
    inside = path[unpacked.end() :].replace("\\", "/")
    problem = f'The build does not contain "{inside}".'
    source = _source(inside, places)
    if source:
        return f"{problem}\n" + _file_lines(source, inside, settings)
    if (places.site_packages / inside).exists():
        return _advice(problem, "include_package_data", inside.partition("/")[0], settings)
    return f"{problem}\nIt is not in the code folder either: create it there, or check the path in your code."


def _file_lines(source: str, inside: str, settings: str) -> str:
    """The settings line for a file or a folder of the app."""
    is_folder = "." not in source.rpartition("/")[2]
    key = "include_data_dirs" if is_folder else "include_data_files"
    lines = settings_text(key, [f"{source}={inside}"], settings)
    folder, _, _ = source.rpartition("/")
    target, _, _ = inside.rpartition("/")
    if not is_folder and folder and target:
        lines += "\nOr the whole folder:\n    " + _line("include_data_dirs", [f"{folder}={target}"])
    return lines


def _source(inside: str, places: Places) -> Optional[str]:
    """The app's file for a path in the build, relative to the code folder."""
    if ".." in inside.split("/"):
        return None
    for folder in (places.main_script.parent, places.code):
        file = folder / inside
        if file.exists():
            try:
                return file.relative_to(places.code).as_posix()
            except ValueError:
                return file.as_posix()  # the main script is outside the code folder
    return None


def _advice(problem: str, key: str, value: str, settings: str) -> str:
    return f"{problem}\n{settings_text(key, [value], settings)}"


def _line(key: str, values: Sequence[str]) -> str:
    return f'"{key}": {json.dumps(list(values), ensure_ascii=False)}'


def _as_path(module: str) -> Path:
    return Path(*module.split("."))


def _is_package(folder: Path) -> bool:
    return folder.is_dir()


def _is_module(folder: Path, name: str) -> bool:
    files: Sequence[Path] = [folder / f"{name}.py", *_extensions(folder, name)]
    return any(file.is_file() for file in files)


def _extensions(folder: Path, name: str) -> List[Path]:
    return list(folder.glob(f"{name}.*pyd")) if folder.is_dir() else []
