"""Dev tool run-tests: the app's own tests, with the app's environment.

A project with its own pytest configuration (pytest.ini, [tool.pytest...] in pyproject.toml,
[pytest] in tox.ini, [tool:pytest] in setup.cfg) runs pytest from the project folder, so its
testpaths, pythonpath and options apply; pytest comes from the app's packages or, if it is not
among them, uv adds it for this run only. Otherwise the tests in code/tests run (where the
template keeps an example): with pytest if the app has it, else with Python's own unittest, from
the code folder, so the tests import the app's modules as main.py does. The launcher's own tests
are run by DONT_CHANGE/pyapp_tools/tests/run_all.bat instead.
"""

from __future__ import annotations

import subprocess
import time
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.config import AUTO_SUITES, display_path, settings
from pyapp.DONT_CHANGE.scripts.console_tools import (
    ask,
    print_choices,
    print_error,
    print_fields,
    print_heading,
    print_info,
    print_success,
)
from pyapp.DONT_CHANGE.scripts.dev_tools.common import prepare
from pyapp.DONT_CHANGE.scripts.dev_tools.pytest_support import has_pytest, pytest_config, pytest_for_this_run
from pyapp.DONT_CHANGE.scripts.errors import SetupError

# Where an app keeps its tests, in this order.
TEST_FOLDERS = (Path(paths.PYTHON_SCRIPTS_DIR) / "tests",)  # code/tests
PROJECT_FOLDER = Path(paths.PYTHON_SCRIPTS_DIR).parent


def test_folders(candidates: Sequence[Path] = TEST_FOLDERS) -> List[Path]:
    """The existing tests folders that hold at least one Python file."""
    return [folder for folder in candidates if folder.is_dir() and any(folder.rglob("*.py"))]


def test_commands(
    runner: Sequence[str],
    flags: Sequence[str],
    folders: Sequence[Path],
    pytest: bool,
    extra: Sequence[str],
    suite: Optional[str] = None,
) -> List[List[str]]:
    """One command for pytest (all folders at once; none: its testpaths), or one unittest discovery per folder.

    runner is the interpreter, alone or after a prefix such as pytest_for_this_run's.
    """
    entry = [str(Path(__file__).with_name("suite_runner.py")), suite] if suite else ["-m"]
    if pytest:
        return [[*runner, *flags, *entry, "pytest", *(str(folder) for folder in folders), *extra]]
    # Each folder is its own top-level directory, so it needs no __init__.py; the code folder is
    # the working directory and therefore on sys.path, for imports of the app's modules.
    return [
        [*runner, *flags, *entry, "unittest", "discover", "-s", str(folder), "-t", str(folder), *extra]
        for folder in folders
    ]


def cmd_run_tests(arguments: List[str]) -> None:
    """Run smoke, all, manual, standard or slow tests with pytest or unittest."""
    print_heading("App tests")
    started = time.monotonic()
    s = settings()
    runs = getattr(s, "test_runs", {})
    suite = "all" if isinstance(runs, dict) and runs else None
    if arguments[:1] == ["--choose"]:
        suite = _choose_suite()
        if not suite:
            return
        arguments = arguments[1:]
    elif arguments[:1] == ["--suite"]:
        if len(arguments) < 2 or arguments[1] not in (*AUTO_SUITES, "manual"):
            raise SetupError("Choose --suite smoke, standard, slow, all or manual.")
        suite, arguments = arguments[1], arguments[2:]
    elif arguments[:1] == ["--event"]:
        if len(arguments) < 2 or arguments[1] not in ("github_actions", "scheduled"):
            raise SetupError("Choose --event github_actions or scheduled.")
        event, arguments = arguments[1], arguments[2:]
        if event in runs or event == "scheduled":
            suite = runs.get(event)
            if suite is None:
                print_info(f"No tests configured for {event}.")
                return
            if suite not in AUTO_SUITES:
                raise SetupError(f"Invalid automatic suite for {event}.")
    if suite:
        print_info(f"Test suite: {suite}")
    config = pytest_config(PROJECT_FOLDER)
    folders: List[Path] = [] if config else test_folders()
    if not config and not folders:
        if suite:
            raise SetupError(f"No tests found for suite {suite!r}. Check code/tests or pytest testpaths.")
        print_info(
            "No tests found. Put files named test_*.py into code/tests: plain\n"
            "unittest.TestCase classes work as they are, or add pytest with add_packages for its style.\n"
            "Tests elsewhere: configure pytest in pyproject.toml ([tool.pytest.ini_options] testpaths)."
        )
        return
    app_python = prepare(s)
    installed = has_pytest(app_python.exe)
    runner: List[str] = [app_python.exe]
    env: Optional[Dict[str, str]] = None
    if config and not installed:
        from pyapp.DONT_CHANGE.scripts.env.uv import uv_environment, uv_exe

        runner = pytest_for_this_run(uv_exe(), app_python.exe)
        env = uv_environment(s, python_command=False)  # the launcher's Python and cache settings
    if config:
        where = "as configured in " + display_path(str(config))
        how = "pytest" if installed else "pytest (added by uv for this run; the app's packages stay as they are)"
    else:
        where = ", ".join(display_path(str(folder)) for folder in folders)
        how = "pytest" if installed else "unittest (add pytest with add_packages to use pytest)"
    print_fields([("Tests", where), ("Runner", how), ("Python", display_path(app_python.exe))])
    print()
    if config:
        # Without testpaths, pytest would also collect the launcher's own tests below code/pyapp.
        arguments = ["--ignore=" + str(Path(paths.PYTHON_SCRIPTS_DIR) / "pyapp"), *arguments]
    codes = [
        # The app's interpreter runs its test runner on the app's own tests.
        subprocess.run(  # noqa: S603
            command, cwd=str(PROJECT_FOLDER) if config else paths.PYTHON_SCRIPTS_DIR, env=env, check=False
        ).returncode
        for command in test_commands(runner, app_python.flags, folders, installed or bool(config), arguments, suite)
    ]
    print()
    print_info(f"App tests completed in {time.monotonic() - started:.1f} s.")
    outcome = summary(codes)
    if outcome == "failed":
        raise SetupError("Some app tests failed (see above).")
    if outcome == "none":
        if suite:
            raise SetupError(f"Suite {suite!r} selected zero tests. Check test names, markers and filters.")
        print_info(NO_TESTS_HINT)
        return
    print_success("All app tests passed.")


# pytest, and unittest from Python 3.12 on, end with this code when they found no test at all.
NO_TESTS_RAN = 5
NO_TESTS_HINT = (
    "No tests ran: the tests folder has no test yet. Name test files test_*.py and put\n"
    "unittest.TestCase classes (or pytest functions) in them; see code/tests/test_example.py."
)


def summary(codes: Sequence[int]) -> str:
    """ "passed", "failed", or "none" when no runner found a single test (not counted as a failure)."""
    if any(code not in (0, NO_TESTS_RAN) for code in codes):
        return "failed"
    return "none" if codes and all(code == NO_TESTS_RAN for code in codes) else "passed"


# --- Private helpers ---


def _choose_suite() -> Optional[str]:
    suites = ("all", "smoke", "manual", "standard", "slow")
    print_choices(
        (
            "Run all tests (excludes manual)",
            "Run smoke tests",
            "Run manual tests",
            "Run standard tests (excludes slow and manual)",
            "Run slow tests",
        )
    )
    while True:
        try:
            choice = ask("Choose a suite (Enter = all, q = cancel):").strip().lower()
        except EOFError:
            return None
        if choice == "q":
            return None
        if not choice or choice in suites:
            return choice or "all"
        if choice.isdecimal() and 1 <= int(choice) <= len(suites):
            return suites[int(choice) - 1]
        print_error("Choose a number or a listed suite name.")
