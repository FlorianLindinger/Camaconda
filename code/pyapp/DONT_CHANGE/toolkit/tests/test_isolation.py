"""The folder works on its own, also when it is copied elsewhere."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

PARENT = Path(__file__).resolve().parents[2]


def test_every_module_can_be_imported_without_the_launcher():
    script = f"""
import importlib
import pkgutil
import sys
sys.path.insert(0, {str(PARENT)!r})
import toolkit
for module in pkgutil.iter_modules(toolkit.__path__):
    importlib.import_module(f"toolkit.{{module.name}}")
for name in sorted(sys.modules):
    if name.split(".")[0] in ("pyapp", "pyapp_api"):
        print(name)
"""
    done = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONUTF8": "1"},
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == []
