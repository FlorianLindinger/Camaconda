"""Write settings into developer_settings.py: only the value changes, comments and layout stay."""

from __future__ import annotations

import ast
import codecs
import contextlib
import math
import re
import sys
from pathlib import Path
from typing import Callable, Iterable, List, Mapping, Optional, Union

from pyapp.DONT_CHANGE.scripts.errors import SettingsError
from pyapp.DONT_CHANGE.scripts.settings import config


def edit_settings(changes: Mapping[str, object]) -> List[str]:
    """Set top-level settings in developer_settings.py to new values; return a readable diff.

    Only the value is replaced: annotations, trailing comments and line endings are kept.
    """
    diff: List[str] = []
    for name, value in changes.items():
        literal = _literal(value)
        diff += _replace_setting_value(name, lambda _newline, _node, literal=literal: literal)
    return diff


def set_list_setting(name: str, values: Iterable[str]) -> List[str]:
    """Rewrite entries in a requirements-string or list setting; return a readable diff.

    For packages, always write a string. Preserve comments and blank lines in requirements blocks
    where possible (see _edited_block); use an escaped string when triple quotes would change values.
    """
    values = list(values)
    if name == "packages" and any("\n" in value or "\r" in value for value in values):
        raise SettingsError("packages: each package requirement must fit on one line; nothing was changed.")

    def body(newline: str, node: Optional[Union[ast.Assign, ast.AnnAssign]]) -> str:
        old = node.value.value if node is not None and isinstance(node.value, ast.Constant) else None
        # A plain triple-quoted block must not reinterpret escapes or close inside an entry.
        if isinstance(old, str) and not any(c in v for v in values for c in ("\\", '"""', "\n", "\r")):
            return '"""' + newline + "".join(line + newline for line in _edited_block(old, values)) + '"""'
        if name == "packages":
            return _quoted("\n".join(values))
        if not values:
            return "[]"
        return "[" + newline + "".join("    " + _quoted(v) + "," + newline for v in values) + "]"

    return _replace_setting_value(name, body)


# --- Private helpers ---


def _requirement_name(requirement: str) -> str:
    """The normalized distribution name of a requirement ("Typing_Extensions>=4" -> "typing-extensions")."""
    match = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", requirement)
    return re.sub(r"[-_.]+", "-", match.group(1) if match else requirement).lower()


def _edited_block(old: str, values: List[str]) -> List[str]:
    """The lines of the requirements block `old` after setting its entries to `values`.

    The block is edited, not regenerated, because it is where developers note why a package is
    pinned: comment and blank lines stay, an entry that is still wanted keeps its line (with its
    comment and --hash options), a changed requirement of the same package (e.g. a newer version
    from uv add) replaces the old one's text but keeps its comment, removed entries lose their
    line, and new entries are added at the end in the order given.

    `old` is the string's value, not its source text. A backslash in it came from an escape or a
    raw string and would mean something else written back between plain triple quotes, so such a
    block is regenerated from `values` instead. (A "\\" at a line end in the file is Python's own
    line continuation: the two lines are already one in the value, and are written back as one.)
    """
    if "\\" in old:
        return list(values)
    wanted = list(values)
    # The value's lines, without the line breaks right after the opening and before the closing quotes.
    lines = old.split("\n")
    if lines and not lines[0].strip():
        lines = lines[1:]
    if lines and not lines[-1].strip():
        lines = lines[:-1]

    entries = [next(iter(config.parse_requirements(line)), None) for line in lines]
    edited: List[Optional[str]] = []  # None: the line's requirement is no longer wanted
    for line, entry in zip(lines, entries):
        if entry is None or entry in wanted:
            if entry is not None:
                wanted.remove(entry)
            edited.append(line)
        else:
            edited.append(None)
    # Second pass, after every exact match was taken, so a pin that is still wanted is never re-used.
    for index, entry in enumerate(entries):
        if entry is None or edited[index] is not None:
            continue
        replacement = next((v for v in wanted if _requirement_name(v) == _requirement_name(entry)), None)
        if replacement is not None:
            wanted.remove(replacement)
            # pip's rule: "#" starts a comment only after whitespace (URLs may contain "#egg=").
            comment = re.search(r"\s+#.*$", lines[index])
            edited[index] = replacement + (comment.group(0) if comment else "")
    return [line for line in edited if line is not None] + wanted


def _replace_setting_value(
    name: str, make_value: Callable[[str, Optional[Union[ast.Assign, ast.AnnAssign]]], str]
) -> List[str]:
    """Replace the value of the last top-level assignment to `name` (the one Python uses).

    make_value(newline, node) returns the new value's source text (node: the current assignment or
    None). The file's line endings are kept.
    """
    with Path(config.DEV_SETTINGS_PATH).open(encoding="utf-8-sig", newline="") as stream:
        source = stream.read()
    newline = "\r\n" if "\r\n" in source else "\n"
    # Split exactly where ast counts lines (str.splitlines also splits at e.g. U+2028).
    lines = re.findall(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+$", source)
    node = None
    for item in ast.parse(source, config.DEV_SETTINGS_PATH).body:
        if name in config.assigned_names(item):
            node = item
    if node is None:
        if name not in config.default_setting_expressions():
            raise SettingsError(f"Could not find the setting {name} in developer_settings.py to edit.")
        # A setting that only had its default (added by a newer launcher version): append it.
        addition = f"{name} = {make_value(newline, None)}{newline}"
        _write_settings_source(source + ("" if source.endswith(("\n", "\r")) else newline) + addition)
        sys.modules.pop("pyapp.developer_settings", None)
        return [f"+ {line}" for line in addition.rstrip().splitlines()]
    if not isinstance(node, (ast.Assign, ast.AnnAssign)) or node.value is None:
        raise SettingsError(f"The setting {name} has no editable assignment value.")
    # The value's own lines: with parentheses around it, they differ from the assignment's lines.
    first, last = node.value.lineno - 1, (node.value.end_lineno or node.value.lineno) - 1
    # ast offsets count UTF-8 bytes
    head = lines[first].encode("utf-8")[: node.value.col_offset].decode("utf-8")  # e.g. "packages: list[str] = "
    tail = lines[last].encode("utf-8")[node.value.end_col_offset :].decode("utf-8").rstrip("\r\n")  # e.g. a comment
    replacement = (head + make_value(newline, node) + tail).rstrip() + newline
    old = "".join(lines[first : last + 1])
    if replacement == old:
        return []
    lines[first : last + 1] = [replacement]
    _write_settings_source("".join(lines))
    sys.modules.pop("pyapp.developer_settings", None)
    return [f"- {line}" for line in old.rstrip().splitlines()] + [
        f"+ {line}" for line in replacement.rstrip().splitlines()
    ]


def _literal(value: object) -> str:
    """Python source text for a setting value."""
    if isinstance(value, str):
        return _quoted(value)
    # repr() of inf/nan is a bare name that would fail when the settings are imported.
    if isinstance(value, float) and not math.isfinite(value):
        raise SettingsError(f"Cannot write the value {value!r} into developer_settings.py.")
    if value is None or isinstance(value, (bool, int, float)):
        return repr(value)
    raise SettingsError(f"Cannot write the value {value!r} into developer_settings.py.")


_STRING_ESCAPES = {"\\": "\\\\", '"': '\\"', "\n": "\\n", "\r": "\\r", "\t": "\\t"}


def _quoted(value: str) -> str:
    """Double-quoted Python string literal (the style used in developer_settings.py).

    Other control characters and lone surrogates are escaped too: a raw line break would end the
    literal, and a surrogate cannot be written as UTF-8. Other text is kept readable.
    """

    def escape(character: str) -> str:
        if character in _STRING_ESCAPES:
            return _STRING_ESCAPES[character]
        code = ord(character)
        if code < 0x20 or code == 0x7F:
            return f"\\x{code:02x}"
        if 0xD800 <= code <= 0xDFFF:
            return f"\\u{code:04x}"
        return character

    return '"' + "".join(escape(character) for character in value) + '"'


def _write_settings_source(source: str) -> None:
    """Write developer_settings.py only if it is still valid Python, so a bad edit cannot break it."""
    try:
        ast.parse(source, config.DEV_SETTINGS_PATH)
    except SyntaxError as error:
        raise SettingsError(
            f"The edit would make developer_settings.py invalid ({error.msg}); nothing was changed."
        ) from error
    # Some editors mark UTF-8 files with a byte order mark, which ast does not accept: keep it out of source.
    marked = Path(config.DEV_SETTINGS_PATH).read_bytes().startswith(codecs.BOM_UTF8)
    with Path(config.DEV_SETTINGS_PATH).open("w", encoding="utf-8-sig" if marked else "utf-8", newline="") as stream:
        stream.write(source)
    _forget_settings_bytecode()


def _forget_settings_bytecode() -> None:
    """Delete the cached bytecode of developer_settings.py after the launcher changed it.

    Python accepts a .pyc whose recorded source size and modification time (whole seconds) still
    match, so an equally long edit within the same second would otherwise be read as the old
    value. Every interpreter version's copy goes: the launcher and the app may use different ones.
    """
    settings_path = Path(config.DEV_SETTINGS_PATH)
    for cached in (settings_path.parent / "__pycache__").glob(settings_path.stem + ".*.pyc"):
        # In use or already gone: Python then compiles the source anyway if it changed.
        with contextlib.suppress(OSError):
            cached.unlink()
