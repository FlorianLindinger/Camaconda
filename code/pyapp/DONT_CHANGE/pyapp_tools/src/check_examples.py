"""Exercise the quick start exactly as published, with dialogs replaced by test inputs."""

from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import List

import _ui
from _paths import CODE_DIR, PROJECT_ROOT

sys.path.insert(0, str(CODE_DIR))
from pyapp.DONT_CHANGE.scripts.dev_tools.main import COMMANDS

RUNNER = """import runpy
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, sys.argv[1])
import pyapp_api

print("Python", sys.version)
with patch("tkinter.filedialog.askopenfilename", return_value="weekly.csv"), patch.object(pyapp_api, "message_box") as dialog:
    runpy.run_path("example.py")
    dialog.assert_called_once()
    if "weekly.csv" not in dialog.call_args.args[0] or not dialog.call_args.args[0].endswith("1 of 3"):
        raise RuntimeError("The README promises 1 of 3")
"""


def documented_commands(guide: str) -> List[str]:
    """Collect first-column command names from the guide's command tables."""
    tables = re.findall(r"^\| Command \|[^\n]*\n(?:^\|[^\n]*\n)+", guide, re.MULTILINE)
    return re.findall(r"^\| `([a-z-]+)(?=[ `])", "\n".join(tables), re.MULTILINE)


def main() -> int:
    text = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
    config, example = re.findall(r"^```python\n(.*?)^```", text, re.MULTILINE | re.DOTALL)
    (sample,) = re.findall(r"^```csv\n(.*?)^```", text, re.MULTILINE | re.DOTALL)
    settings = ast.parse((CODE_DIR / "pyapp/developer_settings.py").read_text(encoding="utf-8"))
    names = {node.id for node in ast.walk(settings) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)}
    values = {}
    for item in ast.parse(config).body:
        if (
            not isinstance(item, ast.Assign)
            or not isinstance(item.targets[0], ast.Name)
            or item.targets[0].id not in names
        ):
            raise RuntimeError(f"Unknown README setting at line {item.lineno} of the example.")
        values[item.targets[0].id] = ast.literal_eval(item.value)
    guide = (CODE_DIR / "pyapp/README.md").read_text(encoding="utf-8")
    commands = documented_commands(guide)
    if not commands or set(commands) - COMMANDS.keys():
        raise RuntimeError(f"Check the documented commands: {sorted(set(commands) - COMMANDS.keys())}")
    print(f"{len(commands)} documented commands, settings {sorted(values)}")
    uv = os.environ.get("PYAPP_UV") or shutil.which("uv")
    if not uv:
        raise RuntimeError("The isolated README example needs uv.")
    with tempfile.TemporaryDirectory(prefix="pyapp-example-") as folder:
        work = Path(folder)
        (work / "weekly.csv").write_text(sample, encoding="utf-8")
        (work / "example.py").write_text(example, encoding="utf-8")
        (work / "runner.py").write_text(RUNNER, encoding="utf-8")
        # Only the trusted checkout's example runs. Do not install anything in the app.
        return subprocess.run(  # noqa: S603
            [
                uv,
                "run",
                "--no-project",
                "--isolated",
                "--python",
                values["python_version"],
                "--with",
                values["packages"].strip(),
                "python",
                "-B",
                "-X",
                "utf8",
                "runner.py",
                str(CODE_DIR),
            ],
            cwd=work,
            check=False,
            timeout=600,
        ).returncode


if __name__ == "__main__":
    raise SystemExit(_ui.run(main))
