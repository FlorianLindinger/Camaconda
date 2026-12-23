"""Check the settings that the README shows, and that the guide names only existing commands."""

from __future__ import annotations

import ast
import re
import runpy
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Set

import _ui
from _paths import CODE_DIR, PROJECT_ROOT

sys.path.insert(0, str(CODE_DIR))
from pyapp.DONT_CHANGE.scripts import config
from pyapp.DONT_CHANGE.scripts.dev_tools.main import COMMANDS

SETTINGS = CODE_DIR / "pyapp" / "developer_settings.py"


def documented_commands(guide: str) -> List[str]:
    """Collect first-column command names from the guide's command tables."""
    tables = re.findall(r"^\| Command \|[^\n]*\n(?:^\|[^\n]*\n)+", guide, re.MULTILINE)
    return re.findall(r"^\| `([a-z-]+)(?=[ `])", "\n".join(tables), re.MULTILINE)


def with_examples(settings: str, examples: List[str]) -> Dict[str, Any]:
    """The values of developer_settings.py after pasting the README's examples into it, in their order."""
    known = _assigned(settings)
    for example in examples:
        unknown = _assigned(example) - known
        if unknown:
            raise RuntimeError(f"The README names settings that do not exist: {sorted(unknown)}")
    with tempfile.TemporaryDirectory(prefix="pyapp-example-") as folder:
        path = Path(folder) / SETTINGS.name
        path.write_text("\n".join([settings, *examples]), encoding="utf-8")
        return runpy.run_path(str(path))


def main() -> int:
    text = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
    examples = re.findall(r"^```python\n(.*?)^```", text, re.MULTILINE | re.DOTALL)
    if not examples:
        raise RuntimeError("The README shows no settings. Adapt this check when its examples move.")
    values = with_examples(SETTINGS.read_text(encoding="utf-8"), examples)
    config.validate(SimpleNamespace(**{name: value for name, value in values.items() if not name.startswith("__")}))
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
