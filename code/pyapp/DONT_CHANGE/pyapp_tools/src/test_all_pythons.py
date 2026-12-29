"""Run the launcher's regression tests on the oldest, configured and newest Python.

    test_all_pythons.bat                     Python 3.8, the configured Python and newest stable
    test_all_pythons.bat 3.10 3.12           these versions instead
    test_all_pythons.bat configured newest   the same by name; GitHub runs one job for each
    test_all_pythons.bat --pattern test_wrapper.py
    test_all_pythons.bat --pattern browser       one group of pyapp_tools/tests/src/groups.py

The Pythons are kept in a folder in your temporary directory, so they are downloaded once and
neither the project nor your installed Pythons change.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import _background
import _github_summary
import _parallel
import _ui
from _paths import CODE_DIR, DONT_CHANGE_DIR

sys.path.insert(0, str(CODE_DIR))
from pyapp.DONT_CHANGE.scripts.bootstrap.resolve_runtime import range_specifier, read_settings

PYTHONS_DIR = Path(tempfile.gettempdir()) / "pyapp_test_pythons"
RUNNER = DONT_CHANGE_DIR / "pyapp_tools" / "tests" / "src" / "run_regressions.py"
OLDEST_SUPPORTED = "3.8"
NEWEST = "newest"
CONFIGURED = "configured"
TIMEOUT_SECONDS = 600
SHOWN_FAILURE_LINES = 60
# Each Python runs the suite at the same time as the others when there is room.
SUITE_PROCESSES = 4
SUITE_MEMORY_GB = 0.6


def find_uv() -> str:
    """The uv the launcher's bootstrap chose, else the one on PATH."""
    chosen = os.environ.get("PYAPP_UV", "")
    if chosen and Path(chosen).is_file():
        return chosen
    found = shutil.which("uv")
    if found:
        return found
    raise RuntimeError("uv was not found. Start the app or run Setup once, so the launcher can install it.")


def uv_environment() -> Dict[str, str]:
    """Pythons go into PYTHONS_DIR only: not on PATH and not into the Windows registry."""
    env = {key: value for key, value in os.environ.items() if key.upper() != "UV_PYTHON"}
    env.update(
        UV_PYTHON_INSTALL_DIR=str(PYTHONS_DIR),
        UV_MANAGED_PYTHON="1",
        UV_PYTHON_INSTALL_BIN="0",
        UV_PYTHON_INSTALL_REGISTRY="0",
    )
    return env


def uv_output(uv: str, arguments: List[str]) -> str:
    """Run uv outside the project so it cannot prefer the app's environment."""
    # The launcher's uv with fixed arguments and version numbers.
    completed = subprocess.run(  # noqa: S603
        [uv, *arguments],
        cwd=tempfile.gettempdir(),
        env=uv_environment(),
        capture_output=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )
    if completed.returncode:
        detail = (completed.stderr or completed.stdout).decode("utf-8", "replace").strip()
        raise RuntimeError(f"uv {' '.join(arguments)} failed ({completed.returncode}): {detail}")
    return completed.stdout.decode("utf-8", "replace").strip()


def newest_stable(downloads: List[Dict[str, str]]) -> str:
    """ "X.Y" of the newest stable CPython in uv's list of downloads."""
    versions = [
        tuple(int(part) for part in entry["version"].split("."))
        for entry in downloads
        if entry.get("implementation") == "cpython"
        and entry.get("variant") == "default"
        and re.fullmatch(r"\d+\.\d+\.\d+", entry.get("version", ""))
    ]
    if not versions:
        raise RuntimeError("uv could not list the downloadable Pythons (no internet?). Name the versions to test.")
    newest = max(versions)
    return f"{newest[0]}.{newest[1]}"


def resolve_requests(uv: str, requests: List[str]) -> List[str]:
    """Replace "newest" with a version number and drop duplicates, keeping the order."""
    resolved: List[str] = []
    for requested in requests:
        request = requested
        if requested == NEWEST:
            listing = uv_output(uv, ["python", "list", "--only-downloads", "--output-format", "json"])
            request = newest_stable(json.loads(listing or "[]"))
        if request not in resolved:
            resolved.append(request)
    return resolved


def configured_python_request() -> str:
    """Read the template's Python setting, with the shipped default for a missing setting."""
    project = CODE_DIR / "pyapp" / "developer_settings.py"
    fallback = DONT_CHANGE_DIR / "data" / "developer_settings_default.py"
    defaults = read_settings(fallback.read_text(encoding="utf-8-sig"))
    config = read_settings(project.read_text(encoding="utf-8-sig")) if project.is_file() else {}
    version = config.get("python_version", defaults["python_version"])
    if not isinstance(version, str):
        raise TypeError("developer_settings.py: python_version must be a string.")
    version = version.strip()
    return range_specifier(version) or version or NEWEST


def python_for(uv: str, request: str) -> str:
    """The interpreter for a version, downloaded the first time."""

    find = ["python", "find", "--no-project", request]
    try:
        return uv_output(uv, find)
    except RuntimeError as error:
        _ui.info(str(error))
    # An interrupted install can leave the managed directory in place without python.exe.
    # A normal install then considers the request satisfied. Only repair our private cache.
    _ui.step(f"Installing or repairing Python {request} ...")
    uv_output(uv, ["python", "install", "--reinstall", request])
    return uv_output(uv, find)


def summary_of(output: str) -> Tuple[str, str]:
    """(number of tests, unittest's result line) of the runner's output."""
    ran = re.findall(r"^Ran (\d+) tests? in", output, flags=re.MULTILINE)
    results = re.findall(r"^(?:OK|FAILED)\b.*$", output, flags=re.MULTILINE)
    return (ran[-1] if ran else "?"), (results[-1].strip() if results else "no result")


def failure_details(output: str) -> List[str]:
    """unittest's failure reports, without the messages printed while the tests ran."""
    lines = output.splitlines()
    start = next((index for index, line in enumerate(lines) if line.startswith("=====")), 0)
    return lines[start:][:SHOWN_FAILURE_LINES]


def summary_markdown(rows: List[Tuple[str, str, str, str]], failures: List[Tuple[str, str]]) -> str:
    """GitHub's summary page: the result on each Python, then the failed tests with their reasons."""
    cell, table = _github_summary.cell, _github_summary.table
    parts = [
        "**Launcher tests: " + ("failed" if failures else "passed") + "**",
        table(
            ("Python", "Tests", "Time", "Result"), [(p, tests, time_, cell(result)) for p, tests, time_, result in rows]
        ),
    ]
    pythons: Dict[Tuple[str, str], List[str]] = {}  # (test, reason): where it failed
    for request, output in failures:
        # A crash, a timeout or a failed download names no test: show its last line instead.
        tests = _github_summary.failed_tests(output) or [("", (output.strip().splitlines() or ["no output"])[-1])]
        for test in tests:
            pythons.setdefault(test, []).append(request)
    failed = [(", ".join(where), cell(name), cell(reason)) for (name, reason), where in pythons.items()]
    if failed:
        shown = failed[: _github_summary.FAILED_TESTS_SHOWN]
        parts.append(table(("Python", "Failed test", "Reason"), shown))
        if len(failed) > len(shown):
            parts.append(f"{len(failed) - len(shown)} more are in the log.")
    return "\n\n".join(parts)


def run_tests(python: str, pattern: Optional[str]) -> Tuple[bool, str]:
    """Run the suite with one interpreter; (passed, combined output)."""
    # Tests that run the tools' main() must not write to this run's summary page.
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith("PYAPP_") and key != _github_summary.VARIABLE
    }
    command = [
        python,
        "-B",
        "-X",
        "utf8",
        str(RUNNER),
        "-q",
        "-j",
        str(SUITE_PROCESSES),
        *([pattern] if pattern else []),
    ]
    try:
        # The chosen interpreter runs this checkout's fixed test runner.
        completed = subprocess.run(  # noqa: S603
            command,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=TIMEOUT_SECONDS,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )
    except subprocess.TimeoutExpired:
        return False, f"The tests did not finish within {TIMEOUT_SECONDS} seconds."
    # Newer Pythons color unittest's result lines on GitHub; summary_of and failure_details read plain text.
    return completed.returncode == 0, _ui.strip_ansi(completed.stdout.decode("utf-8", "replace"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "versions", nargs="*", help='Python versions, "configured" or "newest" (default: oldest, configured, newest)'
    )
    parser.add_argument("--pattern", help="test file pattern or group, e.g. test_wrapper.py or browser")
    arguments = parser.parse_args()

    _ui.heading("Launcher tests on several Pythons")
    uv = find_uv()
    chosen = arguments.versions or [OLDEST_SUPPORTED, CONFIGURED, NEWEST]
    versions = [configured_python_request() if version == CONFIGURED else version for version in chosen]
    rows: List[Tuple[str, str, str, str]] = []
    failures: List[Tuple[str, str]] = []
    try:
        requests = resolve_requests(uv, versions)
    except (OSError, RuntimeError, subprocess.TimeoutExpired, ValueError) as error:
        failures.append((NEWEST, str(error)))
        requests = list(dict.fromkeys(version for version in versions if version != NEWEST))
    _ui.fields([("Pythons", ", ".join(requests)), ("Kept in", PYTHONS_DIR)])
    pythons: Dict[str, str] = {}
    for request in requests:  # one after the other: they share uv's folder
        started = time.monotonic()
        try:
            pythons[request] = python_for(uv, request)
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
            failures.append((request, str(error)))
            rows.append((request, "-", f"{time.monotonic() - started:.0f} s", "setup failed"))
    ready = list(pythons)

    def test_on(python: str) -> Callable[[], Tuple[bool, str]]:
        return lambda: run_tests(python, arguments.pattern)

    def finished(index: int, result: Tuple[bool, str], seconds: float) -> None:
        passed, output = result
        tests, summary = summary_of(output)
        rows.append((ready[index], tests, f"{seconds:.0f} s", summary))
        if not passed:
            failures.append((ready[index], output))

    _parallel.run_jobs(
        [_parallel.Job(request, test_on(pythons[request]), SUITE_MEMORY_GB, SUITE_PROCESSES) for request in ready],
        started=lambda index: _ui.step(f"Testing on Python {ready[index]} ({pythons[ready[index]]}) ..."),
        finished=finished,
    )

    _ui.heading("Result")
    _ui.table(("Python", "tests", "time", "result"), rows)
    for request, output in failures:
        _ui.heading(f"Failures on Python {request}")
        for line in failure_details(output):
            _ui.info(line)
    _github_summary.write(summary_markdown(rows, failures))
    _ui.blank_line()
    if failures:
        _ui.error(f"Tests failed on: {', '.join(request for request, _ in failures)}.")
        return 1
    _ui.success(f"All tests passed on {len(rows)} Python version(s).")
    return 0


if __name__ == "__main__":
    _background.stay_in_background()
    raise SystemExit(_ui.run(main))
