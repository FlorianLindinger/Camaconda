"""Check the settings that the README and the manual show, and that the guide names only existing commands."""

from __future__ import annotations

import ast
import re
import runpy
import sys
import tempfile
import textwrap
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Set

import _ui
from _paths import CODE_DIR, PROJECT_ROOT

sys.path.insert(0, str(CODE_DIR))
from pyapp.DONT_CHANGE.scripts.dev_tools.main import COMMANDS
from pyapp.DONT_CHANGE.scripts.settings import settings_validation

SETTINGS = CODE_DIR / "pyapp" / "developer_settings.py"


def documented_commands(guide: str) -> List[str]:
    """Collect first-column command names from the guide's command tables."""
    tables = re.findall(r"^\| Command \|[^\n]*\n(?:^\|[^\n]*\n)+", guide, re.MULTILINE)
    return re.findall(r"^\| `([a-z-]+)(?=[ `])", "\n".join(tables), re.MULTILINE)


def python_examples(text: str) -> List[str]:
    """The Python code blocks of a document, also those inside a list."""
    blocks = re.findall(r"^( *)```python\n(.*?)^\1```", text, re.MULTILINE | re.DOTALL)
    return [textwrap.dedent(block) for _indent, block in blocks]


def with_examples(settings: str, examples: List[str]) -> Dict[str, Any]:
    """The values of developer_settings.py after pasting the documents' examples into it, in their order."""
    known = _assigned(settings)
    for example in examples:
        unknown = _assigned(example) - known
        if unknown:
            raise RuntimeError(f"The README or manual names settings that do not exist: {sorted(unknown)}")
    with tempfile.TemporaryDirectory(prefix="pyapp-example-") as folder:
        path = Path(folder) / SETTINGS.name
        path.write_text("\n".join([settings, *examples]), encoding="utf-8")
        return runpy.run_path(str(path))


def main() -> int:
    examples: List[str] = []
    for document in (PROJECT_ROOT / "README.md", CODE_DIR / "pyapp" / "MANUAL.md"):
        found = python_examples(document.read_text(encoding="utf-8"))
        if not found:
            raise RuntimeError(f"{document.name} shows no settings. Adapt this check when its examples move.")
        examples += found
    values = with_examples(SETTINGS.read_text(encoding="utf-8"), examples)
    settings_validation.validate(
        SimpleNamespace(**{name: value for name, value in values.items() if not name.startswith("__")})
    )
    guide = (CODE_DIR / "pyapp/README.md").read_text(encoding="utf-8")
    commands = documented_commands(guide)
    if not commands or set(commands) - COMMANDS.keys():
        raise RuntimeError(f"Check the documented commands: {sorted(set(commands) - COMMANDS.keys())}")
    shown = sorted(name for example in examples for name in _assigned(example))
    print(f"{len(commands)} documented commands, settings {shown}")
    return 0


# --- Private helpers ---


def _assigned(code: str) -> Set[str]:
    nodes = ast.walk(ast.parse(code))
    return {node.id for node in nodes if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)}


if __name__ == "__main__":
    raise SystemExit(_ui.run(main))
