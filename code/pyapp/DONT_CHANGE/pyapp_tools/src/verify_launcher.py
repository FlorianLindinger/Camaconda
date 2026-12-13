"""Lint, format-check and type-check the launcher (code/pyapp/DONT_CHANGE).

Uses the launcher's own ruff.toml and pyrefly.toml (Python 3.8, 120 columns). Usage:

    verify_launcher.bat            check only
    verify_launcher.bat --fix      apply Ruff's safe fixes and formatting first
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import _ui
from _paths import DONT_CHANGE_DIR

# The oldest versions that pass with ruff.toml and pyrefly.toml (found by trying the releases):
# older Pyrefly stops at the error names in pyrefly.toml ("Fatal configuration error"), and older
# Ruff reports problems the configuration does not expect. ruff.toml also has required-version.
MINIMUM_VERSIONS: Dict[str, Tuple[int, ...]] = {"ruff": (0, 17, 0), "pyrefly": (1, 4, 0)}


def version_text(version: Tuple[int, ...]) -> str:
    return ".".join(map(str, version))


def tool_version(executable: str) -> Optional[Tuple[int, ...]]:
    """(0, 17, 4) from "ruff 0.17.4"; None if the program does not say."""
    try:
        # A tool found on PATH, asked for its version only.
        output = subprocess.run(  # noqa: S603
            [executable, "--version"], capture_output=True, text=True, check=False, timeout=60
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"(\d+)\.(\d+)\.(\d+)", output)
    return tuple(int(part) for part in match.groups()) if match else None


def tool_command(tool: str, *, minimum: Optional[Tuple[int, ...]] = None) -> List[str]:
    """The tool from PATH if it is new enough, else a new enough one through uvx."""
    minimum = minimum or MINIMUM_VERSIONS[tool]
    installed = shutil.which(tool)
    version = tool_version(installed) if installed else None
    if installed and version is not None and version >= minimum:
        return [installed]
    uvx = shutil.which("uvx")
    if uvx:
        return [uvx, "--from", f"{tool}>={version_text(minimum)}", tool]
    uv = os.environ.get("PYAPP_UV")
    if uv and Path(uv).is_file():
        return [uv, "tool", "run", "--from", f"{tool}>={version_text(minimum)}", tool]
    if installed:
        found = version_text(version) if version else "of unknown version"
        raise FileNotFoundError(
            f'"{tool}" on PATH is {found}; the launcher\'s checks need {version_text(minimum)} or newer '
            f"(update it, e.g. uv tool upgrade {tool}, or install uv for uvx)."
        )
    raise FileNotFoundError(f'Neither "{tool}" nor "uvx" was found on PATH.')


def only_warnings(report: Path) -> bool:
    """True when Pyrefly reported at least one diagnostic and all are warnings."""
    try:
        data = json.loads(report.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    diagnostics = data.get("errors") if isinstance(data, dict) else None
    return (
        isinstance(diagnostics, list)
        and bool(diagnostics)
        and all(isinstance(item, dict) and item.get("severity") == "warn" for item in diagnostics)
    )


def _run_tool(
    command: List[str], cwd: Path, capture: bool, env: Optional[Dict[str, str]] = None
) -> subprocess.CompletedProcess[bytes]:
    # Execute the Ruff/Pyrefly command resolved from local PATH or uvx.
    return subprocess.run(  # noqa: S603
        command,
        cwd=cwd,
        env=env,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if capture else 0,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.STDOUT if capture else None,
    )


def run_check(label: str, command: List[str], *, pyrefly: bool = False, allow_warnings: bool = False) -> bool:
    _ui.heading(label)
    capture = not _ui.interactive()
    if pyrefly:
        completed = run_pyrefly(command, DONT_CHANGE_DIR, capture, allow_warnings=allow_warnings)
    else:
        completed = _run_tool(command, DONT_CHANGE_DIR, capture)
    if capture and completed.stdout:
        _ui.info(completed.stdout.decode("utf-8", "replace").rstrip())
    code = completed.returncode
    if code == 1:
        _ui.warn(f"{label} reported problems; see the diagnostics above.")
    elif code != 0:
        _ui.error(f"{label} could not complete (exit code {code}).")
    return code == 0


def run_pyrefly(
    command: List[str],
    cwd: Path,
    capture: bool,
    *,
    allow_warnings: bool = False,
    quiet_if_clean: bool = False,
    env: Optional[Dict[str, str]] = None,
) -> subprocess.CompletedProcess[bytes]:
    command = [*command, "--min-severity", "warn", "--output=-"]
    if not allow_warnings:
        return _run_tool(command, cwd, capture, env)
    # Pyrefly uses exit code 1 for any displayed diagnostic at --min-severity warn. Keep its
    # normal text output, and use the structured report to distinguish warnings from errors.
    with tempfile.TemporaryDirectory(prefix="pyapp-pyrefly-") as folder:
        report = Path(folder) / "diagnostics.json"
        completed = _run_tool([*command, f"--output=json:{report}"], cwd, capture, env)
        if completed.returncode == 0 and quiet_if_clean:
            completed.stdout = b""
        elif completed.returncode == 1 and only_warnings(report):
            completed.returncode = 0
        return completed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fix", action="store_true", help="apply safe Ruff fixes and formatting before checking")
    parser.add_argument("--unsafe-fixes", action="store_true", help="also apply Ruff's unsafe fixes")
    parser.add_argument("--allow-warnings", action="store_true", help="let Pyrefly pass with only warnings")
    arguments = parser.parse_args()
    fix = arguments.fix or arguments.unsafe_fixes
    try:
        ruff = tool_command("ruff")
        pyrefly = tool_command("pyrefly")
    except FileNotFoundError as error:
        _ui.error(error)
        return 2

    checks = [
        (
            "Ruff lint",
            [*ruff, "check", *(["--fix"] if fix else []), *(["--unsafe-fixes"] if arguments.unsafe_fixes else []), "."],
        ),
        ("Ruff format", [*ruff, "format", *([] if fix else ["--check"]), "."]),
    ]
    _ui.heading("Verify the launcher")
    _ui.fields(
        [
            ("Folder", DONT_CHANGE_DIR),
            ("Ruff config", DONT_CHANGE_DIR / "ruff.toml"),  # the closest one to the checked folder
            ("Pyrefly config", DONT_CHANGE_DIR / "pyrefly.toml"),
        ]
    )
    results = [(label, run_check(label, command)) for label, command in checks]
    passed = run_check("Pyrefly", [*pyrefly, "check"], pyrefly=True, allow_warnings=arguments.allow_warnings)
    results.append(("Pyrefly", passed))
    _ui.heading("Result")
    _ui.fields((label, "passed" if passed else "FAILED") for label, passed in results)
    _ui.blank_line()
    if all(passed for _, passed in results):
        _ui.success("The launcher passed verification.")
        return 0
    _ui.error("The launcher failed verification.")
    return 1


if __name__ == "__main__":
    raise SystemExit(_ui.run(main))
