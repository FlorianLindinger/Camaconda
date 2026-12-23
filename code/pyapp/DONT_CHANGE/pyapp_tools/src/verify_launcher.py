"""Lint, format-check and type-check the launcher (code/pyapp/DONT_CHANGE).

Uses the launcher's own ruff.toml and pyrefly.toml (Python 3.8, 120 columns). Pyrefly's type data starts at
Python 3.10, so an older mypy looks for functions that Python 3.8 does not have. Usage:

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

import _github_summary
import _ui
from _paths import CODE_DIR, DONT_CHANGE_DIR

# The shared defaults also apply to opt-in app checks. The launcher exercises --extend-project-excludes.
MINIMUM_VERSIONS: Dict[str, Tuple[int, ...]] = {"ruff": (0, 17, 0), "pyrefly": (1, 4, 0)}
LAUNCHER_PYREFLY_MINIMUM = (1, 5, 0)
# The last mypy with the type data of Python 3.8. It needs a Python of its time to run on.
MYPY, MYPY_PYTHON = "mypy==1.14.1", "3.12"
# The parts of the launcher that run in the app's Python.
MYPY_FILES = ("app_api.py", "pyapp_settings.py", "scripts", "browser_terminal")
# Pyrefly checks these better; here only names, attributes and arguments that Python 3.8 lacks matter.
MYPY_LEFT_TO_PYREFLY = (
    "arg-type",
    "assignment",
    "has-type",
    "misc",
    "no-redef",
    "operator",
    "type-var",
    "union-attr",
    "var-annotated",
)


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
    raise FileNotFoundError(f"Install {tool} {version_text(minimum)} or newer, or install uv for uvx.")


def latest_command(tool: str) -> List[str]:
    """Resolve the latest release independently of user-installed tools."""
    uv = os.environ.get("PYAPP_UV") or shutil.which("uv")
    if not uv:
        raise FileNotFoundError("The latest checker test needs uv.")
    requirement = f"pyrefly>={version_text(LAUNCHER_PYREFLY_MINIMUM)}" if tool == "pyrefly" else tool
    return [uv, "tool", "run", "--isolated", "--refresh", "--from", requirement, tool]


def python38_command() -> Optional[List[str]]:
    """The check for functions that Python 3.8 does not have; None without uv, which provides the old mypy."""
    uv = os.environ.get("PYAPP_UV") or shutil.which("uv")
    if not uv:
        return None
    options = ["--python-version=3.8", "--platform=win32", "--config-file=", "--no-error-summary"]
    options += ["--namespace-packages", "--explicit-package-bases", "--ignore-missing-imports", "--check-untyped-defs"]
    options += [r"--exclude=(^|[\\/])(tests|__main__\.py)", f"--cache-dir={Path(tempfile.gettempdir()) / 'pyapp-mypy'}"]
    options += [f"--disable-error-code={code}" for code in MYPY_LEFT_TO_PYREFLY]
    files = [str((DONT_CHANGE_DIR / name).relative_to(CODE_DIR)) for name in MYPY_FILES]
    return [uv, "tool", "run", "--python", MYPY_PYTHON, "--from", MYPY, "mypy", *options, *files]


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


def run_check(
    label: str,
    command: List[str],
    *,
    pyrefly: bool = False,
    allow_warnings: bool = False,
    cwd: Path = DONT_CHANGE_DIR,
) -> bool:
    _ui.heading(label)
    capture = not _ui.interactive()
    if pyrefly:
        completed = run_pyrefly(command, DONT_CHANGE_DIR, capture, allow_warnings=allow_warnings)
    else:
        completed = _run_tool(command, cwd, capture)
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
    parser.add_argument("--latest", action="store_true", help="resolve fresh isolated Ruff and Pyrefly releases")
    arguments = parser.parse_args()
    fix = arguments.fix or arguments.unsafe_fixes
    try:
        pyrefly = (
            latest_command("pyrefly") if arguments.latest else tool_command("pyrefly", minimum=LAUNCHER_PYREFLY_MINIMUM)
        )
    except FileNotFoundError as error:
        _ui.error(error)
        return 1
    try:
        ruff = latest_command("ruff") if arguments.latest else tool_command("ruff")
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
    for tool in (ruff, pyrefly):
        if not run_check("Tool version", [*tool, "--version"]):
            return 1
    results = [(label, run_check(label, command)) for label, command in checks]
    passed = run_check("Pyrefly", [*pyrefly, "check"], pyrefly=True, allow_warnings=arguments.allow_warnings)
    results.append(("Pyrefly", passed))
    python38 = python38_command()
    if python38:
        results.append(("Python 3.8 names", run_check("Python 3.8 names (mypy)", python38, cwd=CODE_DIR)))
    _ui.heading("Result")
    _ui.fields((label, "passed" if passed else "FAILED") for label, passed in results)
    if not python38:
        _ui.warn("Not checked: functions that Python 3.8 does not have. That needs uv.")
    _ui.blank_line()
    if all(passed for _, passed in results):
        _ui.success("The launcher passed verification.")
        return 0
    _ui.error("The launcher failed verification.")
    rows = [(label, "passed" if passed else "**failed**") for label, passed in results]
    _github_summary.write("**Launcher verification: failed**\n\n" + _github_summary.table(("Check", "Result"), rows))
    return 1


if __name__ == "__main__":
    raise SystemExit(_ui.run(main))
