"""Read static project dependencies without installing the source project itself."""

from __future__ import annotations

import json
import re
import sys
from typing import Dict, List, Mapping, Tuple

from pyapp.DONT_CHANGE.scripts.settings.config import REQUIREMENT_START, requirement_key


def dependencies(text: str, selected: List[str]) -> List[str]:
    """Read project dependencies, selected extras and dependency groups in order."""
    if not isinstance(selected, list) or not all(isinstance(name, str) and name.strip() for name in selected):
        raise ValueError("dependency_groups must be a list of non-empty names.")
    data: Mapping[str, object]
    if sys.version_info >= (3, 11):
        import tomllib

        data = tomllib.loads(text)
    else:
        data = _legacy_tables(text)
    project = data.get("project")
    if not isinstance(project, dict):
        raise TypeError("Expected a [project] table with static dependencies.")
    dynamic = project.get("dynamic", [])
    if "dependencies" in dynamic or (selected and "optional-dependencies" in dynamic):
        raise ValueError("Dynamic project dependencies cannot be read. Declare project.dependencies explicitly.")
    result = _strings(project.get("dependencies", []), "project.dependencies")
    groups = _groups(data.get("dependency-groups", {}))
    extras = _groups(project.get("optional-dependencies", {}))

    def expand(name: str, parents: Tuple[str, ...]) -> None:
        key = requirement_key(name)
        if key in parents:
            raise ValueError(f"Circular dependency group: {' -> '.join((*parents, key))}")
        if key not in groups:
            raise ValueError(f"Unknown dependency group {name!r}.")
        for item in groups[key]:
            if isinstance(item, dict) and list(item) == ["include-group"] and isinstance(item["include-group"], str):
                expand(item["include-group"], (*parents, key))
            else:
                result.extend(_strings([item], name))

    for name in selected:
        key = requirement_key(name)
        if key in extras and key in groups:
            raise ValueError(f"Ambiguous {name!r}: both an extra and a dependency group.")
        if key in extras:
            result.extend(_strings(extras[key], name))
        else:
            expand(name, ())
    tool = data.get("tool")
    uv = tool.get("uv") if isinstance(tool, dict) else None
    sources = uv.get("sources") if isinstance(uv, dict) else None
    if isinstance(sources, dict):
        affected = {requirement_key(entry) for entry in result} & {requirement_key(k) for k in sources}
        if affected:
            raise ValueError(f"Use direct requirements instead of tool.uv.sources for {', '.join(sorted(affected))}.")
    return list(dict.fromkeys(result))


def legacy_array(text: str, start: int) -> List[object]:
    """Read an array of quoted TOML strings or include-group entries on older Python versions."""
    string = r""""(?:[^"\\\n]|\\.)*"|'[^'\n]*'"""
    token = re.compile(rf"""(?:\s|#[^\n]*)*(?:({string})|\{{\s*include-group\s*=\s*({string})\s*\}}|([,\]]))""")
    if text[start : start + 1] != "[":
        raise ValueError("Expected a TOML dependency array.")
    result: List[object] = []
    pos = start + 1
    comma = False
    while True:
        match = token.match(text, pos)
        if not match or (match[3] != "]" and (match[3] == ",") != comma):
            raise ValueError("Invalid or unsupported TOML dependency array. Use quoted requirement strings.")
        if match[3] == "]":
            return result
        if not comma:
            raw = match[1] or match[2]
            value = json.loads(raw) if raw.startswith('"') else raw[1:-1]
            result.append({"include-group": value} if match[2] else value)
        comma = not comma
        pos = match.end()


# --- Private helpers ---


def _groups(table: object) -> Dict[str, List[object]]:
    if not isinstance(table, dict):
        raise TypeError("Expected a table of dependency groups.")
    groups: Dict[str, List[object]] = {}
    for name, entries in table.items():
        key = requirement_key(name)
        if key in groups or not isinstance(entries, list):
            raise ValueError(f"Duplicate or invalid dependency group {name!r}.")
        groups[key] = entries
    return groups


def _strings(entries: object, label: str) -> List[str]:
    if not isinstance(entries, list):
        raise TypeError(f"{label} must be an array of requirements.")
    result: List[str] = []
    for entry in entries:
        if not isinstance(entry, str) or not REQUIREMENT_START.match(entry) or "\n" in entry or "\r" in entry:
            raise ValueError(f"Invalid requirement in {label}: {entry!r}")
        result.append(entry.strip())
    return result


def _legacy_tables(text: str) -> Dict[str, object]:
    """Python 3.8-3.10 lack tomllib. Accept conventional tables and single-line strings."""
    if re.search(r"(?m)^\s*\[tool\.uv\.sources\]", text):
        raise ValueError("tool.uv.sources requires direct requirements instead.")
    project: Dict[str, object] = {}
    extras: Dict[str, object] = {}
    groups: Dict[str, object] = {}
    sections = {"project": project, "project.optional-dependencies": extras, "dependency-groups": groups}
    headers = list(re.finditer(r"(?m)^[ \t]*\[([^]\n]+)\][ \t]*(?:#.*)?$", text))
    if not any(header[1] == "project" for header in headers):
        raise ValueError("Expected a [project] table.")
    for index, header in enumerate(headers):
        table = sections.get(header[1])
        if table is None:
            continue
        end = headers[index + 1].start() if index + 1 < len(headers) else len(text)
        body = text[header.end() : end]
        for field in re.finditer(r"""(?m)^[ \t]*(["']?)([\w.-]+)\1[ \t]*=[ \t]*""", body):
            key = field[2]
            if table is project and key not in ("dependencies", "dynamic"):
                continue
            if key in table:
                raise ValueError(f"Duplicate key {key!r}.")
            table[key] = legacy_array(body, field.end())
    project["optional-dependencies"] = extras
    return {"project": project, "dependency-groups": groups}
