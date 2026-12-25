"""``toolkit`` does not depend on the rest of the app."""

import os
import subprocess
import sys
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[2]


def test_the_toolkit_can_be_copied_without_the_rest_of_the_app():
    """Fails if a toolkit module starts to import Camaconda's own modules or the launcher."""
    script = f"""
import importlib
import pkgutil
import sys
sys.path.insert(0, {str(CODE_DIR)!r})
import toolkit
for module in pkgutil.iter_modules(toolkit.__path__):
    importlib.import_module(f"toolkit.{{module.name}}")
for name in sorted(sys.modules):
    if name.split(".")[0] in ("src", "cameras", "pyapp", "pyapp_api"):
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
