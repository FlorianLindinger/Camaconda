"""Which packages make a compiled program large, from the files that the compilers leave beside it.

The sizes are those of the unpacked files: a single .exe is compressed, but unpacks all of them at every start.
"""

from __future__ import annotations

import ast
import re
from collections import Counter
from pathlib import Path
from typing import Counter as CounterType
from typing import Iterator, List, Tuple
from xml.etree import ElementTree

PYTHON = "Python itself"
LAUNCHER = "PyApp-Template"
OWN = "your app"
SHOWN = 10
# Packages that a finished program does not need. setuptools is left out: some packages use it at runtime.
DEVELOPMENT_TOOLS = (
    "IPython",
    "black",
    "coverage",
    "debugpy",
    "hypothesis",
    "ipykernel",
    "jupyter",
    "mypy",
    "notebook",
    "pylint",
    "pytest",
    "ruff",
    "sphinx",
    "tox",
)
EXCLUDE_OPTIONS = {"nuitka": "--nofollow-import-to=", "pyinstaller": "--exclude-module="}


def package_sizes(target: Path, backend: str, code: Path) -> CounterType[str]:
    """Bytes per package in a finished build, before the compression.

    Parameters
    ----------
    target
        The folder of the build.
    backend
        "nuitka" or "pyinstaller".
    code
        The app's code folder.

    Raises
    ------
    ValueError, OSError
        The compiler's files are missing or have an unknown form.
    """
    files = _nuitka_files(target) if backend == "nuitka" else _pyinstaller_files(target)
    sizes: CounterType[str] = Counter()
    for source, size in files:
        sizes[package_of(source, code)] += size
    if not sizes:
        raise ValueError(f"no files found in the {backend} build")
    return sizes


def package_of(source: str, code: Path) -> str:
    """The package that a file in the build comes from, by its original place."""
    path = source.replace("\\", "/")
    _, found, inside = path.rpartition("/site-packages/")
    if found:
        name = re.sub(r"-[^-]*\.(dist-info|data)$", "", inside.partition("/")[0]).partition(".")[0]
        return "pytest" if name == "_pytest" else name
    if "/pyapp_build_" in path:  # what build_parts adds
        return LAUNCHER
    for folder in ("${cwd}", code.as_posix()):  # Nuitka runs in the code folder
        if path.lower().startswith(folder.lower() + "/"):
            return LAUNCHER if path[len(folder) + 1 :].startswith("pyapp") else OWN
    return PYTHON


def size_lines(sizes: CounterType[str]) -> List[str]:
    """The largest packages as aligned lines, the others added up in the last one."""
    ranked = sizes.most_common()
    shown = [row for row in ranked[:SHOWN] if row[1] >= 100_000] or ranked[:1]
    lines = [f"  {_megabytes(size):>9}  {name}" for name, size in shown]
    others = ranked[len(shown) :]
    if others:
        lines.append(
            f"  {_megabytes(sum(size for _, size in others)):>9}  {len(others)} other{'s' if len(others) > 1 else ''}"
        )
    return lines


def development_tools(sizes: CounterType[str]) -> List[str]:
    """The packages in the build that only developers need."""
    return sorted((name for name in sizes if name in DEVELOPMENT_TOOLS), key=str.lower)


# --- Private helpers ---


def _megabytes(size: int) -> str:
    megabytes = size / 1_000_000
    return f"{megabytes:.0f} MB" if megabytes >= 10 else f"{megabytes:.1f} MB"


def _pyinstaller_files(target: Path) -> Iterator[Tuple[str, int]]:
    """(original file, its size) from the tables in PyInstaller's work folder."""
    for table in ("PKG-00.toc", "PYZ-00.toc"):
        file = next(target.glob(f"build/*/{table}"), None)
        if file is None:
            raise ValueError(f"{table} is missing")
        try:
            entries = [
                entry
                for part in ast.literal_eval(file.read_text(encoding="utf-8"))
                if isinstance(part, list)
                for entry in part
                if isinstance(entry, tuple) and len(entry) == 3
            ]
        except SyntaxError as error:
            raise ValueError(f"{table} has an unknown form") from error
        for name, source, kind in entries:
            if kind == "PYZ" or not source or not Path(source).is_file():
                continue  # the modules in the PYZ have a table of their own
            # Collected in the work folder, but it is Python's standard library.
            yield ("" if name == "base_library.zip" else source), Path(source).stat().st_size


def _nuitka_files(target: Path) -> Iterator[Tuple[str, int]]:
    """(original file, its size) from Nuitka's report; compiled modules share the size of the program."""
    program = next(target.glob("*.dist"), None)
    objects = next((folder for folder in target.glob("*.build") if not folder.name.endswith(".onefile-build")), None)
    if program is None or objects is None:
        raise ValueError("the .dist or .build folder is missing")
    try:
        # Written by the compiler that just ran.
        report = ElementTree.parse(str(target / "compilation-report.xml")).getroot()  # noqa: S314
    except ElementTree.ParseError as error:
        raise ValueError("the report has an unknown form") from error
    compiled = 0
    for item in report.iter():
        if item.tag == "data_file":
            place, source = item.get("name", ""), item.get("source", "")
        elif item.tag in ("included_dll", "included_extension") and item.get("ignored") != "yes":
            place, source = item.get("dest_path", ""), item.get("source_path", "")
        else:
            continue
        file = program / place
        if not place or not file.is_file():
            continue
        if source == "{generated}":
            compiled += file.stat().st_size
        else:
            yield source, file.stat().st_size
    sources = {item.get("name", ""): item.get("source_path", "") for item in report.iter("module")}
    parts: CounterType[str] = Counter()
    for file in objects.iterdir():
        if file.suffix not in (".o", ".obj", ".const"):
            continue
        # module.package.name.o; the others are Nuitka's own and the standard library's bytecode.
        name = file.stem[len("module.") :] if file.stem.startswith("module.") else ""
        parts[sources.get(name, "")] += file.stat().st_size
    total = sum(parts.values())
    for source, size in parts.items():
        yield source, compiled * size // total
