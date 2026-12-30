"""What a pyproject.toml (and the files next to it) says besides its packages, for package_files.py.

- requires-python, name and version: offered as python_version, program_name and app_version
- optional dependencies and dependency groups (e.g. "dev" with pytest): offered as packages
- [tool.uv.sources] git and url sources: the packages become direct references, which work on
  every PC; a path source is reported, as a path next to this project would not exist elsewhere
- package indexes ([[tool.uv.index]], index-url, Poetry and Pipenv sources, --index-url in a
  requirements file): offered as package_indexes
- uv.lock (or poetry.lock, Pipfile.lock) next to it: the tested versions, for "add with the
  versions as tested"

Read with regular expressions rather than a TOML library: the launcher also runs on Python 3.8,
whose standard library has none. They cover the forms the tools write.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple

from pyapp.DONT_CHANGE.scripts.settings.config import REQUIREMENT_START, requirement_key


class ProjectDetails(NamedTuple):
    requires_python: str
    name: str
    version: str
    groups: Dict[str, List[str]]  # group name: packages
    sources: Dict[str, Dict[str, str]]  # package key: its source table, e.g. {"git": url, "tag": "v1"}
    indexes: List[str]  # "name=url" or "url", as package_indexes takes them


def _section(text: str, header: str) -> str:
    match = re.search(rf"(?m)^\[{re.escape(header)}\][ \t]*(?:#.*)?$", text)
    if not match:
        return ""
    end = re.search(r"(?m)^\[", text[match.end() :])
    return text[match.end() : match.end() + end.start()] if end else text[match.end() :]


def _sections(text: str, header: str) -> List[str]:
    """Every [[header]] array-of-tables entry."""
    bodies = []
    for match in re.finditer(rf"(?m)^\[\[{re.escape(header)}\]\][ \t]*(?:#.*)?$", text):
        end = re.search(r"(?m)^\[", text[match.end() :])
        bodies.append(text[match.end() : match.end() + end.start()] if end else text[match.end() :])
    return bodies


def _string(body: str, key: str) -> str:
    match = re.search(rf"""(?m)^{re.escape(key)}\s*=\s*["']([^"']*)["']""", body)
    return match.group(1).strip() if match else ""


def _strings_after(text: str, start: int) -> List[str]:
    """The quoted strings of the array that starts at text[start] ("["), up to its closing "]"."""
    values: List[str] = []
    position = start + 1
    depth = 0  # inline tables inside the array, e.g. {include-group = "x"}: not packages
    while position < len(text):
        char = text[position]
        if char in "\"'":
            end = text.find(char, position + 1)
            if end < 0:
                break
            if depth == 0:
                values.append(text[position + 1 : end].strip())
            position = end + 1
            continue
        if char == "#":
            newline = text.find("\n", position)
            position = len(text) if newline < 0 else newline
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
        elif char == "]" and depth == 0:
            break
        position += 1
    return [value for value in values if value and REQUIREMENT_START.match(value)]


def _arrays(body: str) -> Dict[str, List[str]]:
    """Every `key = [...]` of a section."""
    return {
        match.group(1).strip("\"'"): _strings_after(body, match.end() - 1)
        for match in re.finditer(r"""(?m)^\s*("[^"]+"|'[^']+'|[A-Za-z0-9_.-]+)\s*=\s*\[""", body)
    }


def _inline_tables(body: str) -> Dict[str, Dict[str, str]]:
    """`name = { key = "value", ... }` lines: {name: {key: value}} (only the string values)."""
    tables: Dict[str, Dict[str, str]] = {}
    for match in re.finditer(r"""(?m)^\s*"?([A-Za-z0-9][A-Za-z0-9._-]*)"?\s*=\s*\{([^}\n]*)\}""", body):
        values = dict(re.findall(r"""([A-Za-z-]+)\s*=\s*["']([^"']*)["']""", match.group(2)))
        tables[requirement_key(match.group(1))] = values
    return tables


def read_details(text: str) -> ProjectDetails:
    """What a pyproject.toml says besides its [project] dependencies."""
    project = _section(text, "project")
    poetry = _section(text, "tool.poetry")
    groups = {
        **_arrays(_section(text, "project.optional-dependencies")),
        **_arrays(_section(text, "dependency-groups")),
    }
    for match in re.finditer(r"(?m)^\[tool\.poetry\.group\.([A-Za-z0-9_.-]+)\.dependencies\]", text):
        from pyapp.DONT_CHANGE.scripts.dev_tools.package_files import _poetry_table

        groups[match.group(1)] = _poetry_table(_section(text, f"tool.poetry.group.{match.group(1)}.dependencies"))
    uv = _section(text, "tool.uv")
    indexes = [_index(_string(body, "name"), _string(body, "url")) for body in _sections(text, "tool.uv.index")]
    indexes += [_index(_string(body, "name"), _string(body, "url")) for body in _sections(text, "tool.poetry.source")]
    if _string(uv, "index-url"):
        indexes.append(_string(uv, "index-url"))
    indexes += _arrays(uv).get("extra-index-url", []) + (
        [_string(uv, "extra-index-url")] if _string(uv, "extra-index-url") else []
    )
    python = _string(project, "requires-python") or _poetry_python(text)
    return ProjectDetails(
        requires_python=python,
        name=_string(project, "name") or _string(poetry, "name"),
        version=_string(project, "version") or _string(poetry, "version"),
        groups={name: entries for name, entries in groups.items() if entries},
        sources=_inline_tables(_section(text, "tool.uv.sources")),
        indexes=[index for index in dict.fromkeys(indexes) if index and not _is_pypi(index)],
    )


def _poetry_python(text: str) -> str:
    from pyapp.DONT_CHANGE.scripts.dev_tools.package_files import _version_spec

    value = _string(_section(text, "tool.poetry.dependencies"), "python")
    return _version_spec(value) if value else ""


def _index(name: str, url: str) -> str:
    if not url:
        return ""
    clean = re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-").lower()
    return f"{clean}={url}" if clean else url


def _is_pypi(index: str) -> bool:
    return bool(re.search(r"://(pypi\.org|pypi\.python\.org|files\.pythonhosted\.org)(/|$)", index))


def requirements_indexes(text: str) -> List[str]:
    """--index-url / -i / --extra-index-url lines of a requirements file."""
    found = re.findall(r"(?m)^\s*(?:--index-url|-i|--extra-index-url)[ =]\s*(\S+)", text)
    return [url for url in found if not _is_pypi(url)]


def pipfile_indexes(text: str) -> List[str]:
    return [
        index
        for index in (_index(_string(body, "name"), _string(body, "url")) for body in _sections(text, "source"))
        if index and not _is_pypi(index)
    ]


# ------------------------------------------------------------ sources and tested versions


def with_sources(entries: Sequence[str], sources: Dict[str, Dict[str, str]]) -> Tuple[List[str], List[str]]:
    """(entries with git and url sources as direct references, notes about sources not taken over)."""
    result: List[str] = []
    notes: List[str] = []
    for entry in entries:
        source = sources.get(requirement_key(entry))
        if not source or "index" in source:  # an index source: the package comes from package_indexes
            result.append(entry)
            continue
        match = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(\[[^\]]*\])?[^;]*(;.*)?$", entry)
        name, extras, marker = (
            (match.group(1), match.group(2) or "", match.group(3) or "") if match else (entry, "", "")
        )
        if source.get("git"):
            reference = next((source[key] for key in ("rev", "tag", "branch") if source.get(key)), "")
            url = "git+" + source["git"] + ("@" + reference if reference else "")
            if source.get("subdirectory"):
                url += "#subdirectory=" + source["subdirectory"]
            result.append(f"{name}{extras} @ {url}" + (" " + marker if marker else ""))
        elif source.get("url"):
            result.append(f"{name}{extras} @ {source['url']}" + (" " + marker if marker else ""))
        else:
            where = source.get("path") or "a workspace member"
            notes.append(f"{name}: comes from {where} in the old project; skipped. Add its original source explicitly.")
    return result, notes


def lock_versions(folder: Path) -> Dict[str, str]:
    """{package key: version} from a uv.lock, poetry.lock or Pipfile.lock in the folder."""
    versions: Dict[str, str] = {}
    for name in ("uv.lock", "poetry.lock"):
        path = folder / name
        if path.is_file():
            text = path.read_text(encoding="utf-8", errors="replace")
            for body in _sections(text, "package"):
                package, version = _string(body, "name"), _string(body, "version")
                if package and version and "source = { virtual" not in body and "source = { editable" not in body:
                    versions.setdefault(requirement_key(package), version)
    pipfile_lock = folder / "Pipfile.lock"
    if pipfile_lock.is_file():
        try:
            data = json.loads(pipfile_lock.read_text(encoding="utf-8"))
            for package, info in (data.get("default") or {}).items():
                version = str(info.get("version", "")).lstrip("=") if isinstance(info, dict) else ""
                if version:
                    versions.setdefault(requirement_key(package), version)
        except (OSError, ValueError, AttributeError):
            pass
    return versions


def pinned(entry: str, versions: Dict[str, str]) -> str:
    """The entry with the tested version, e.g. "requests>=2" -> "requests==2.32.3" (direct references stay)."""
    version = versions.get(requirement_key(entry))
    match = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(\[[^\]]*\])?([^;@]*)(;.*)?$", entry)
    if not version or not match:
        return entry
    marker = match.group(4) or ""
    return f"{match.group(1)}{match.group(2) or ''}=={version}" + (" " + marker.strip() if marker else "")


# ------------------------------------------------------------ Python versions


def satisfies(version: Sequence[int], spec: str) -> bool:
    """Whether a Python version meets a requires-python specifier such as ">=3.10,<4"."""
    for part in (item.strip() for item in spec.split(",") if item.strip()):
        match = re.fullmatch(r"(~=|===|==|!=|<=|>=|<|>)?\s*(\d+(?:\.\d+)*)(\.\*)?", part)
        if not match:
            return True  # something this check does not know: let uv decide
        operator, number, wildcard = (
            match.group(1) or "==",
            tuple(int(n) for n in match.group(2).split(".")),
            match.group(3),
        )
        width = max(len(number), len(version))
        mine = tuple(version) + (0,) * (width - len(version))
        other = number + (0,) * (width - len(number))
        if wildcard or operator == "~=":
            prefix = number if wildcard else number[:-1]
            inside = tuple(version[: len(prefix)]) == prefix
            ok = (inside and mine >= other) if operator == "~=" else (inside if operator == "==" else not inside)
        else:
            ok = {
                "==": mine == other,
                "===": mine == other,
                "!=": mine != other,
                "<=": mine <= other,
                ">=": mine >= other,
                "<": mine < other,
                ">": mine > other,
            }[operator]
        if not ok:
            return False
    return True


def version_tuple(text: Optional[str]) -> Optional[Tuple[int, ...]]:
    match = re.match(r"\s*(\d+(?:\.\d+)*)", text or "")
    return tuple(int(n) for n in match.group(1).split(".")) if match else None


# ------------------------------------------------------------ the offers


class Offer(NamedTuple):
    key: str
    question: str
    apply: Callable[[], None]


def settings_offers(details: ProjectDetails, s: object, known_packages: Sequence[str]) -> List[Offer]:
    """The questions worth asking for this pyproject.toml, given the current settings."""
    from pyapp.DONT_CHANGE.scripts.env.pythons import read_python_version_file
    from pyapp.DONT_CHANGE.scripts.settings.config import python_version_problem
    from pyapp.DONT_CHANGE.scripts.settings.settings_edit import edit_settings

    offers: List[Offer] = []
    current = version_tuple(read_python_version_file())
    requested = getattr(s, "python_version", "")
    if (
        details.requires_python
        and python_version_problem(details.requires_python) is None
        and requested != details.requires_python
        and (not requested or current is None or not satisfies(current, details.requires_python))
    ):

        def change_python() -> None:
            from pyapp.DONT_CHANGE.scripts.dev_tools.python_versions import cmd_change_python

            cmd_change_python([details.requires_python])

        now = f" (now {'.'.join(map(str, current))})" if current else ""
        offers.append(
            Offer(
                "python_version",
                f'requires-python -> python_version: "{details.requires_python}"{now}.',
                change_python,
            )
        )
    name = getattr(s, "program_name", "")
    if details.name and name == "PyApp-Template":
        offers.append(
            Offer(
                "program_name",
                f'name -> program_name: "{name}" -> "{details.name}". Run Setup again for the shortcuts.',
                lambda: print("\n".join(edit_settings({"program_name": details.name}))),
            )
        )
    if details.version and not getattr(s, "app_version", None):
        offers.append(
            Offer(
                "app_version",
                f'version -> app_version: "{details.version}".',
                lambda: print("\n".join(edit_settings({"app_version": details.version}))),
            )
        )
    known = {requirement_key(entry) for entry in known_packages}
    for group, entries in details.groups.items():
        # Developer tools never go to the users: run-tests brings pytest itself, checkers run on their own.
        missing = [
            entry
            for entry in entries
            if requirement_key(entry) not in known and not is_developer_tool(requirement_key(entry))
        ]
        if missing:

            def add(missing: List[str] = missing) -> None:
                from pyapp.DONT_CHANGE.scripts.dev_tools.common import prepare
                from pyapp.DONT_CHANGE.scripts.env.venv import add_packages

                prepare()
                add_packages(missing)

            shown = ", ".join(missing)
            offers.append(Offer(f"group:{group}", f'"{group}" group ({shown}) -> packages.', add))
    return offers


# Test runners, checkers, formatters, hook managers and documentation builders: not app packages.
DEVELOPER_TOOLS = frozenset(
    (
        "pytest",
        "pre-commit",
        "ruff",
        "pyrefly",
        "mypy",
        "pyright",
        "black",
        "isort",
        "flake8",
        "pylint",
        "coverage",
        "tox",
        "nox",
        "build",
        "twine",
        "sphinx",
        "mkdocs",
        "nuitka",
        "pyinstaller",
    )
)


def is_developer_tool(key: str) -> bool:
    """Whether a normalized package name is a development tool (pytest plugins and Sphinx/MkDocs themes included)."""
    return key in DEVELOPER_TOOLS or key.startswith(("pytest-", "sphinx-", "mkdocs-", "types-"))
