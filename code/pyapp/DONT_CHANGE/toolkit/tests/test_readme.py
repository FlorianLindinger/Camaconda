"""The README lists what the toolkit offers: people and agents look there first."""

from __future__ import annotations

import ast
import re
from pathlib import Path

FOLDER = Path(__file__).resolve().parents[1]
PARTS = [path for path in FOLDER.glob("*.py") if path.name != "demo.py"]

# Used by the parts in the README, not meant to be looked for.
HELPERS = {
    "ConsoleHandler",
    "SavedProfile",
    "blend_colors",
    "block_widget_signals",
    "copy_appearance",
    "decode_object",
    "decode_value",
    "disguise_as_print",
    "encode_value",
    "literal_ampersands",
    "message_color",
    "message_text",
    "place_label",
    "print_is_suppressed",
    "refresh_widget_style",
}


def table_of_parts() -> dict[str, set[str]]:
    """The names in the README's table with the files in their row."""
    text = (FOLDER / "README.md").read_text(encoding="utf-8")
    table = text.split("## What it offers")[1].split("\n## ")[0]
    files: dict[str, set[str]] = {}
    for row in table.splitlines():
        cells = row.split(" | ")
        if len(cells) == 3:
            for name in re.findall(r"`(\w+)`", cells[1]):
                files[name] = set(re.findall(r"`(\w+\.py)`", cells[2]))
    return files


def test_the_readme_lists_every_part_and_its_file():
    files = table_of_parts()
    public = {
        node.name: path.name
        for path in PARTS
        for node in ast.parse(path.read_text(encoding="utf-8")).body
        if isinstance(node, (ast.ClassDef, ast.FunctionDef)) and node.name[0] != "_"
    }
    assert not HELPERS - public.keys()
    assert not public.keys() - files.keys() - HELPERS, "add these to the README"
    wrong = {
        name for name, file in public.items() if file not in files.get(name, {file})
    }
    assert not wrong
    assert not files.keys() - public.keys() - {"add_tab"}, "not in the toolkit"


def test_the_docstrings_explain_the_parameters():
    missing: list[str] = []
    for path in PARTS:
        for node in ast.parse(path.read_text(encoding="utf-8")).body:
            if not isinstance(node, (ast.ClassDef, ast.FunctionDef)):
                continue
            if node.name[0] == "_" or node.name in HELPERS:
                continue
            text = ast.get_docstring(node) or ""
            if "The other parameters are those of" in text:
                continue
            made = [node] if isinstance(node, ast.FunctionDef) else node.body
            for function in made:
                if isinstance(function, ast.FunctionDef) and (
                    function is node or function.name == "__init__"
                ):
                    arguments = [*function.args.args, *function.args.kwonlyargs]
                    names = [item.arg for item in arguments if item.arg != "self"]
                    if len(names) >= 3:
                        described = text.partition("Parameters\n---")[2]
                        missing += [
                            f"{node.name}: {name}"
                            for name in names
                            if not re.search(
                                rf"^(\w+, )*{name}\b", described, re.MULTILINE
                            )
                        ]
            if not text:
                missing.append(node.name)
    assert not missing
