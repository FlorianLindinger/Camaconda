"""The table of all settings in code/pyapp/DEVELOPER_SETTINGS_EXPLANATION.md,
made from data/developer_settings_default.py.

project_copy.py (update_project_files.bat) writes and checks it together with data/project_files.
"""

from __future__ import annotations

import ast
import re
from typing import List, Tuple

from _paths import DONT_CHANGE_DIR, PROJECT_ROOT

DEFAULTS = DONT_CHANGE_DIR / "data" / "developer_settings_default.py"
TABLE = PROJECT_ROOT / "code" / "pyapp" / "DEVELOPER_SETTINGS_EXPLANATION.md"
HEADER = """# Developer settings explained

Search this page for a word, then change the setting in [developer_settings.py](developer_settings.py), where its
comment has the full description. The defaults are those of PyApp-Template, not the values of your app.
Do not edit this page: Setup replaces it with the one of the installed launcher.
"""
MAX_DEFAULT = 60  # characters; a longer value is a list or text to read in the file
MAX_TEXT = 260


def table(source: str) -> str:
    """The page for the text of a settings file."""
    parts = [HEADER]
    for heading, rows in _sections(source):
        parts.append(f"\n## {heading}\n\n| Setting | Default | What it does |\n| --- | --- | --- |\n")
        parts += [f"| `{name}` | {default} | {_short(text)} |\n" for name, default, text in rows]
    return "".join(parts)


def current() -> bool:
    """Whether the page matches the settings."""
    return TABLE.is_file() and TABLE.read_text(encoding="utf-8") == table(DEFAULTS.read_text(encoding="utf-8"))


def update() -> bool:
    """Write the page if it is out of date; returns whether it was."""
    if current():
        return False
    TABLE.write_bytes(table(DEFAULTS.read_text(encoding="utf-8")).encode("utf-8"))
    return True


# --- Private helpers ---


def _sections(source: str) -> List[Tuple[str, List[Tuple[str, str, str]]]]:
    """(heading, [(name, default, text)]) for each "# --- heading ---" with settings below it."""
    lines = source.splitlines()
    found: List[Tuple[str, List[Tuple[str, str, str]]]] = []
    previous = 0  # the line after the last setting
    for node in ast.parse(source).body:
        target = node.targets[0] if isinstance(node, ast.Assign) else getattr(node, "target", None)
        if not isinstance(node, (ast.Assign, ast.AnnAssign)) or not isinstance(target, ast.Name) or node.value is None:
            continue
        above = lines[previous : node.lineno - 1]
        for line in above:
            heading = re.match(r"# --- (.+?) -+$", line)
            if heading:
                found.append((heading.group(1), []))
        end = node.end_lineno or node.lineno
        trailing = lines[end - 1].encode("utf-8")[node.value.end_col_offset :].decode("utf-8").strip()
        text = _comment(above) or trailing.lstrip("# ")
        rows = found[-1][1]
        if not text and rows:
            text = rows[-1][2] if rows[-1][2].startswith("See `") else f"See `{rows[-1][0]}`."
        rows.append((target.id, _default(ast.get_source_segment(source, node.value) or ""), text))
        previous = end
    return found


def _comment(lines: List[str]) -> str:
    """The comment block right above a setting, as one line."""
    block: List[str] = []
    for line in reversed(lines):
        if not line.startswith("#") or re.match(r"# (---|region|endregion)", line) or line.startswith("# region"):
            break
        block.insert(0, line.lstrip("#").strip())
    return " ".join(block)


def _default(value: str) -> str:
    value = " ".join(value.split())
    escaped = value.replace("|", "\\|")
    return f"`{escaped}`" if len(value) <= MAX_DEFAULT and "`" not in value else "(see the file)"


def _short(text: str) -> str:
    """Whole sentences up to MAX_TEXT, with the characters escaped that mean something in a table."""
    text = " ".join(text.split()).rstrip(":")
    if len(text) > MAX_TEXT:
        ends = [match.end() for match in re.finditer(r"[.:;](?= )", text[:MAX_TEXT])]
        text = text[: ends[-1]].rstrip(":;") if ends else text[:MAX_TEXT].rsplit(" ", 1)[0]
        text += " …"
    return re.sub(r"([|<>*\[\]])", r"\\\1", text)
