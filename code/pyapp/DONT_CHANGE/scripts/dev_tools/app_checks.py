"""Developer-menu commands for checking the app's working files."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.console_tools import (
    ask,
    finish_tool,
    print_choices,
    print_error,
    print_heading,
    print_success,
)
from pyapp.DONT_CHANGE.scripts.dev_tools.common import prepare, run_choice_menu, show_tool_result
from pyapp.DONT_CHANGE.scripts.errors import SetupError

RUFF_RULES = {"project": "", "basic": "E4,E7,E9,F", "strict": "E,F,I,B,UP"}
RUFF_LEVELS = {
    "project": "Use the project's Ruff rules",
    "basic": "Syntax, imports and likely bugs",
    "strict": "Style, lint, import sorting, bugbear and Python upgrades",
}
PYREFLY_LEVELS = {
    "project": "Use the project's preset, or default without a config",
    "basic": "Minimal checks",
    "default": "Standard checks",
    "strict": "Additional type checks",
    "all": "Enable every error category",
}


def cmd_check_ruff(arguments: List[str]) -> None:
    """Check app lint and formatting with Ruff."""
    _run_checks("check-ruff", arguments, ruff=True, pyrefly=False)


def cmd_check_pyrefly(arguments: List[str]) -> None:
    """Type-check the app with Pyrefly."""
    _run_checks("check-pyrefly", arguments, ruff=False, pyrefly=True)


def cmd_check_ruff_pyrefly(arguments: List[str]) -> None:
    """Check app lint, formatting and types with Ruff and Pyrefly."""
    _run_checks("check-ruff-pyrefly", arguments, ruff=True, pyrefly=True)


# --- Private helpers ---


def _run_checks(name: str, arguments: List[str], *, ruff: bool, pyrefly: bool) -> None:
    parser = argparse.ArgumentParser(prog=name)
    parser.add_argument("--choose", action="store_true", help=argparse.SUPPRESS)
    if ruff:
        parser.add_argument("--ruff-level", choices=tuple(RUFF_LEVELS), default="project")
    if pyrefly:
        parser.add_argument("--pyrefly-preset", choices=tuple(PYREFLY_LEVELS), default="project")
        policy = parser.add_mutually_exclusive_group()
        policy.add_argument("--fail-on-warnings", action="store_true", help="fail on Pyrefly warnings too")
        policy.add_argument("--allow-warnings", action="store_true", help=argparse.SUPPRESS)
    options = parser.parse_args(arguments)

    checker = Path(paths.DONT_CHANGE_DIR) / "pyapp_tools/src/check_app.py"
    if not checker.is_file():
        raise SetupError("App checks need pyapp_tools. Restore that folder from this version of PyApp Template.")

    ruff_level = options.ruff_level if ruff else "project"
    pyrefly_preset = options.pyrefly_preset if pyrefly else "off"
    fail_on_warnings = pyrefly and options.fail_on_warnings
    if options.choose and pyrefly:
        if ruff:
            ruff_level = _choose_level("Ruff level", RUFF_LEVELS)
            if ruff_level is None:
                finish_tool("CANCELLED")
                return
        run_choice_menu(
            lambda: _choose_level("Pyrefly preset", PYREFLY_LEVELS),
            lambda preset: _check(checker, ruff, ruff_level, preset, fail_on_warnings),
        )
    elif options.choose:
        run_choice_menu(
            lambda: _choose_level("Ruff level", RUFF_LEVELS),
            lambda level: _check(checker, ruff, level, pyrefly_preset, fail_on_warnings),
        )
    else:
        _check(checker, ruff, ruff_level, pyrefly_preset, fail_on_warnings)


def _check(checker: Path, ruff: bool, ruff_level: str, pyrefly_preset: str, fail_on_warnings: bool) -> None:
    interpreter = prepare().exe if pyrefly_preset != "off" else sys.executable
    command = [sys.executable, "-B", str(checker), interpreter, str(ruff), pyrefly_preset, "--working"]
    if fail_on_warnings:
        command.append("--fail-on-warnings")
    if ruff_level != "project":
        command.extend(("--ruff-select", RUFF_RULES[ruff_level]))
    # Launch the template's shared checker with the selected local rules.
    if subprocess.run(command, cwd=paths.SHORTCUT_OUTPUT_DIR, check=False).returncode:  # noqa: S603
        raise SetupError("App checks failed. See the diagnostics above.")
    print_success("App checks passed.")
    show_tool_result("App checks", "PASSED")


def _choose_level(title: str, levels: Dict[str, str]) -> Optional[str]:
    print_heading(title)
    print_choices(f"{level:<8} {description}" for level, description in levels.items())
    names = tuple(levels)
    while True:
        try:
            answer = ask("Choose a number (Enter = project, q = cancel):").strip().lower()
        except EOFError:
            return None
        if not answer:
            return "project"
        if answer == "q":
            return None
        if answer in levels:
            return answer
        if answer.isdecimal() and 1 <= int(answer) <= len(names):
            return names[int(answer) - 1]
        print_error(f"Choose a number from 1 to {len(names)}, or q to cancel.")
