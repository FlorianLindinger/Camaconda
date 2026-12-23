"""Start a bundled Windows app inside its browser terminal."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

from . import host


def run(program: Path, title: str, child_marker: str, ui_env_var: str, confirm_on_close: str = "close") -> int:
    """Run a fresh copy of the outer EXE inside the pseudoconsole."""
    bootloader = ("_PYI", "_MEI", "NUITKA_ONEFILE", "PYINSTALLER_")
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith(bootloader)}
    env.update({child_marker: "1", "PYINSTALLER_RESET_ENVIRONMENT": "1"})
    with tempfile.TemporaryDirectory(prefix="pyapp-browser-") as directory:
        return host.run(
            {
                "title": title,
                "state_dir": directory,
                "confirm_on_close": confirm_on_close,
                "hidden_env_prefixes": (*bootloader, "PYAPP_"),
                "ui_env_var": ui_env_var,
            },
            [str(program), *sys.argv[1:]],
            child_env=env,
        )
