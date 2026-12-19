"""The summary page of a GitHub Actions run; nothing happens outside GitHub Actions.

Standard library only and no launcher code, like _ui.py: it reports when that code is broken.
"""

from __future__ import annotations

import html
import os
import re
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

VARIABLE = "GITHUB_STEP_SUMMARY"
FAILED_TESTS_SHOWN = 50
CELL_LENGTH = 300


def write(markdown: str) -> None:
    """Append Markdown to the page."""
    target = os.environ.get(VARIABLE)
    if target:
        with Path(target).open("a", encoding="utf-8") as file:
            file.write(markdown.rstrip("\n") + "\n\n")


def reporting(main: Callable[[], Optional[int]], name: str) -> Callable[[], Optional[int]]:
    """A tool's main() that names the tool on the page when it fails without a report of its own."""

    def run() -> Optional[int]:
        size_before = _size()
        try:
            code = main()
        except Exception as problem:
            write(f"**{name}: failed.** {cell(problem)}")
            raise
        if code and _size() == size_before:
            write(f"**{name}: failed.** The step's log has the details.")
        return code

    return run


def cell(text: object) -> str:
    """Text as a table cell: one line, without Markdown, HTML or table syntax from a test's output."""
    line = " ".join(str(text).split())
    if len(line) > CELL_LENGTH:
        line = line[:CELL_LENGTH] + " ..."
    return "<code>" + html.escape(line).replace("|", "&#124;") + "</code>" if line else ""


def table(headers: Sequence[str], rows: Iterable[Sequence[str]]) -> str:
    """A Markdown table; pass text from a test or a tool through cell()."""
    lines = [headers, ["---"] * len(headers), *rows]
    return "\n".join("| " + " | ".join(line) + " |" for line in lines)


def failed_tests(output: str) -> List[Tuple[str, str]]:
    """(test, reason) of every failure in unittest's plain output, each once."""
    found: Dict[str, str] = {}
    # unittest prints "=====", "ERROR: name", "-----", the traceback, and "-----" before the counts.
    for block in re.split(r"^={70}\r?\n", output, flags=re.MULTILINE)[1:]:
        title, _, rest = block.partition("\n")
        match = re.match(r"(?:ERROR|FAIL): (.+)", title)
        if match is None:
            continue
        report = re.split(r"^-{70}\r?$", rest, flags=re.MULTILINE)
        # Python 3.11 and newer repeat the method's name: "test_x (module.Class.test_x)".
        name = re.sub(r"^(\w+) \((\S+)\.\1\)", r"\1 (\2)", match.group(1).strip())
        found.setdefault(name, _reason(report[1] if len(report) > 1 else rest))
    return list(found.items())


# --- Private helpers ---


def _size() -> int:
    target = os.environ.get(VARIABLE)
    return Path(target).stat().st_size if target and Path(target).is_file() else 0


def _reason(report: str) -> str:
    """The exception at the end of a traceback, without the comparison lines that may follow it."""
    # Only at the start of a line: a message may quote another traceback.
    last = re.split(r"^Traceback \(most recent call last\):", report, flags=re.MULTILINE)[-1]
    return next((line.strip() for line in last.splitlines() if line.strip() and not line[0].isspace()), "")
