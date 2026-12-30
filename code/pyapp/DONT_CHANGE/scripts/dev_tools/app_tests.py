"""Dev tool run-tests: the app's own tests, with the app's environment.

A project with its own pytest configuration (pytest.ini, [tool.pytest...] in pyproject.toml,
[pytest] in tox.ini, [tool:pytest] in setup.cfg) in the project or code folder runs pytest from there, so its
testpaths, pythonpath and options apply; pytest comes from the app's packages or, if it is not
among them, uv adds it for this run only. Otherwise the tests in code/tests run (where the
template keeps an example): with pytest if the app has it, else with Python's own unittest, from
the code folder, so the tests import the app's modules as main.py does. The launcher's own tests
are run by DONT_CHANGE/pyapp_tools/tests/run_all.bat instead.

With pytest, app_test_workers (or --workers N) runs tests in parallel with pytest-xdist, and --changed
runs only the tests affected by changed Python code with pytest-testmon. uv adds both for the run only.

--python 3.10 runs the tests on another Python version, in a temporary environment with the newest
packages that the settings allow. The GitHub checks do so for each of test_python_versions.
"""

from __future__ import annotations

import contextlib
import os
import re
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from types import ModuleType
from typing import Dict, Generator, List, Optional, Sequence, Tuple

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.console_tools import (
    ask,
    print_choices,
    print_error,
    print_fields,
    print_heading,
    print_info,
    print_success,
    progress_visible,
    tool_step,
)
from pyapp.DONT_CHANGE.scripts.dev_tools.common import prepare, run_choice_menu, show_tool_result
from pyapp.DONT_CHANGE.scripts.dev_tools.pytest_support import (
    has_pytest,
    pytest_config,
    pytest_for_this_run,
    pytest_requirement,
)
from pyapp.DONT_CHANGE.scripts.dev_tools.suite_runner import DISCOVERY, PROGRESS_SECONDS, PROGRESS_VARIABLE
from pyapp.DONT_CHANGE.scripts.errors import SetupError
from pyapp.DONT_CHANGE.scripts.settings.config import (
    AUTO_SUITES,
    display_path,
    event_suite,
    requirements_file_path,
    settings,
)

# Where an app keeps its tests, in this order.
TEST_FOLDERS = (Path(paths.PYTHON_SCRIPTS_DIR) / "tests",)  # code/tests
PROJECT_FOLDER = Path(paths.PYTHON_SCRIPTS_DIR).parent
# What --changed remembers: which code each test ran.
TESTMON_DATA = Path(__file__).parents[2] / "tmp" / "testmon" / "testmondata"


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
    script = str(Path(__file__).with_name("suite_runner.py"))
    if pytest:
        entry = [script, suite] if suite else ["-m"]
        # Keep pytest's usual failures and errors, and show skip reasons unless the caller chose a report.
        report = [] if suite == "preview" or any(arg.startswith("-r") for arg in extra) else ["-rfEs"]
        return [[*runner, *flags, *entry, "pytest", *report, *(str(folder) for folder in folders), *extra]]
    entry = [script, suite or DISCOVERY]
    # Each folder is its own top-level directory, so it needs no __init__.py; the code folder is
    # the working directory and therefore on sys.path, for imports of the app's modules.
    return [
        [*runner, *flags, *entry, "unittest", "discover", "-s", str(folder), "-t", str(folder), *extra]
        for folder in folders
    ]


def cmd_run_tests(arguments: List[str]) -> None:
    """Run smoke, all, manual, standard or slow tests with pytest or unittest."""
    _run_tests(arguments, preview=False)


def cmd_test_preview(_arguments: List[str]) -> None:
    """Preview automatic test rules and count tests without running them."""
    _run_tests([], preview=True)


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


def _take_options(arguments: Sequence[str], workers: int) -> Tuple[List[str], int, bool, Optional[str]]:
    """Remove --workers N, --changed and --python V; returns (the other arguments, workers, changed, python)."""
    rest: List[str] = []
    changed = False
    python: Optional[str] = None
    values = iter(arguments)
    for argument in values:
        if argument == "--changed":
            changed = True
        elif argument == "--workers":
            value = next(values, "")
            if not value.isdecimal() or int(value) < 1:
                raise SetupError("Use --workers with a number, such as --workers 4.")
            workers = int(value)
        elif argument == "--python":
            python = next(values, "")
            if not re.fullmatch(r"3\.\d+(\.\d+)?t?", python):
                raise SetupError("Use --python with a version, such as --python 3.10.")
        else:
            rest.append(argument)
    if changed and os.environ.get("CI"):
        raise SetupError("--changed can miss changed data files. Run all tests in CI.")
    if changed and python:
        raise SetupError("--changed works only with the app's own Python. Leave out one of --changed and --python.")
    return rest, workers, changed, python


@contextlib.contextmanager
def _other_python(uv: str, s: ModuleType, python: str, added: Sequence[str]) -> Generator[List[str], None, None]:
    """A command prefix that runs another Python with the app's packages in a temporary environment."""
    with tempfile.TemporaryDirectory(prefix="pyapp_tests_") as folder:
        listed = Path(folder) / "requirements.txt"
        listed.write_text(s.packages, encoding="utf-8")
        second = requirements_file_path(s)
        files = [str(listed), *([second] if second else [])]
        prefix = [uv, "run", "--no-project", "--isolated", "--python", python]
        for file in files:
            prefix += ["--with-requirements", file]
        for package in added:
            prefix += ["--with", package]
        yield [*prefix, "python"]


def _report_crash(outcome: str, size_before: int) -> None:
    """Name a test run that ended without writing its own summary on GitHub's summary page."""
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    if target and outcome == "failed" and _file_size(target) == size_before:
        with Path(target).open("a", encoding="utf-8") as file:
            file.write("**App tests: stopped before they finished.** See the log of the App tests step.\n")


@contextlib.contextmanager
def _progress(env: Optional[Dict[str, str]]) -> Generator[Optional[Dict[str, str]], None, None]:
    """The environment for the test process, whose progress is shown on the taskbar meanwhile."""
    if not progress_visible():
        yield env
        return
    ended = threading.Event()
    with tempfile.TemporaryDirectory(prefix="pyapp_tests_") as folder:
        file = Path(folder) / "progress"

        def follow() -> None:
            shown = ""
            while not ended.wait(PROGRESS_SECONDS):
                with contextlib.suppress(OSError, ValueError):
                    text = file.read_text(encoding="utf-8")
                    done, total = map(int, text.split())
                    if text != shown:
                        shown = text
                        tool_step(done, total)

        thread = threading.Thread(target=follow, name="test progress", daemon=True)
        thread.start()
        try:
            yield {**(env or os.environ), PROGRESS_VARIABLE: str(file)}
        finally:
            ended.set()
            thread.join()


def _file_size(path: Optional[str]) -> int:
    return Path(path).stat().st_size if path and Path(path).is_file() else 0


def _show_rules(s: ModuleType) -> None:
    from pyapp.DONT_CHANGE.scripts.github.template_workflows import is_template_repository

    runs = dict(s.test_runs)
    default = "all" if runs else "discovery"
    if "tests" in s.git_hooks:
        runs.setdefault("push", "all" if "push_main" in runs else default)
    ci = "off (no checks workflow)"
    for action in s.github_actions:
        if action in ("checks", "checks-main", "checks-all"):
            scope = "all branches" if action == "checks-all" else "main"
            ci = f"{event_suite(s.test_runs, 'github_actions') or 'off'} (pushes and PRs to {scope}, merge queue)"
            if s.test_python_versions:
                ci += f", also on Python {', '.join(s.test_python_versions)}"
            break
    print_info("App rules after Setup. Counts below use working files, including local edits.")
    if is_template_repository(str(PROJECT_FOLDER)) or s.program_name == "PyApp-Template":
        print_info(
            "This template uses separate launcher hooks and workflows. App rules are shown for derived projects."
        )
    print_fields(
        [
            ("Commit / other branches (index)", event_suite(runs, "commit") or "off"),
            ("Commit / main (index)", event_suite(runs, "commit_main") or "off"),
            ("Push / other branches (submitted commit)", event_suite(runs, "push") or "off"),
            ("Push / main and tags (submitted commit)", event_suite(runs, "push_main") or "off"),
            ("GitHub checks", ci),
            ("Weekly / Monday 03:17 UTC", event_suite(runs, "scheduled") or "off"),
            ("Plain run-tests", default),
        ]
    )
    if default == "discovery":
        print_info("Discovery includes manual tests. Named automatic suites exclude them.")
    if "push" in s.test_runs or "push_main" in s.test_runs:
        print_info("Documentation-only updates skip configured tests. Different suites on one tip select all.")
    print_info("Collection imports test modules and runs discovery hooks. Test bodies are skipped.")


def _run_tests(arguments: List[str], *, preview: bool) -> None:
    print_heading("Test selection preview" if preview else "App tests")
    started = time.monotonic()
    s = settings()
    runs = getattr(s, "test_runs", {})
    suite = "all" if isinstance(runs, dict) and runs else None
    workers, changed, python = 1, False, None
    versions: List[Optional[str]] = [None]  # None: the app's own Python
    if not preview:
        arguments, workers, changed, python = _take_options(arguments, getattr(s, "app_test_workers", 1))
    if preview:
        _show_rules(s)
        suite = "preview"
    elif arguments[:1] == ["--choose"]:
        run_choice_menu(
            _choose_suite,
            lambda choice: _run_test_selection(s, choice, arguments[1:], workers, changed, preview, started, python),
        )
        return
    elif arguments[:1] == ["--suite"]:
        if len(arguments) < 2 or arguments[1] not in (*AUTO_SUITES, "manual"):
            raise SetupError("Choose --suite smoke, standard, slow, all or manual.")
        suite, arguments = arguments[1], arguments[2:]
    elif arguments[:1] == ["--event"]:
        if len(arguments) < 2 or arguments[1] not in ("github_actions", "scheduled"):
            raise SetupError("Choose --event github_actions or scheduled.")
        event, arguments = arguments[1], arguments[2:]
        if event in runs or event == "scheduled":
            suite = event_suite(runs, event)
            if suite is None:
                print_info(f"No tests configured for {event}.")
                return
            if suite not in AUTO_SUITES:
                raise SetupError(f"Invalid automatic suite for {event}.")
        if event == "github_actions":
            versions += s.test_python_versions
    if python:
        versions = [python]
    failures: List[str] = []
    for version in versions:
        try:
            _run_test_selection(s, suite, arguments, workers, changed, preview, started, version)
        except SetupError as error:
            if len(versions) == 1:
                raise
            print_error(str(error))
            failures.append(f"Python {version}" if version else "the app's Python")
    if failures:
        raise SetupError(f"The app tests failed on {' and '.join(failures)} (see above).")


def _run_test_selection(
    s: ModuleType,
    suite: Optional[str],
    arguments: List[str],
    workers: int,
    changed: bool,
    preview: bool,
    started: float,
    python: Optional[str] = None,
) -> None:
    if suite == "changed":
        suite, changed = "all", True
    if suite and not preview:
        print_info(f"Test suite: {suite}")
    config = pytest_config(PROJECT_FOLDER)
    folders: List[Path] = [] if config else test_folders()
    if not config and not folders:
        if preview:
            print_info("No tests found in code/tests. All suites are empty.")
            return
        if suite:
            raise SetupError(f"No tests found for suite {suite!r}. Check code/tests or pytest testpaths.")
        print_info(
            "No tests found. Put files named test_*.py into code/tests: plain\n"
            "unittest.TestCase classes work as they are, or add pytest with add_packages for its style.\n"
            "Tests elsewhere: configure pytest in code/pyproject.toml ([tool.pytest.ini_options] testpaths)."
        )
        show_tool_result("App tests", "NO TESTS")
        return
    app_python = prepare(s)
    installed = has_pytest(app_python.exe)
    runner: List[str] = [app_python.exe]
    env: Optional[Dict[str, str]] = None
    plugins: List[str] = []
    if config or installed:
        if changed:
            plugins = ["pytest-testmon"]
            arguments = ["--testmon", *arguments]
        elif workers > 1:
            plugins = ["pytest-xdist"]
            arguments = ["-n", str(workers), *arguments]
    elif changed or workers > 1:
        print_info("Parallel tests and --changed need pytest. Running all tests one after another.")
        changed = False
    other: contextlib.AbstractContextManager[List[str]] = contextlib.nullcontext(runner)
    if python or plugins or (config and not installed):
        from pyapp.DONT_CHANGE.scripts.env.uv import uv_environment, uv_exe

        if python:
            other = _other_python(uv_exe(), s, python, ["pytest", *plugins] if config or installed else [])
        else:
            pytest = pytest_requirement(app_python.exe) if installed else "pytest"
            runner = pytest_for_this_run(uv_exe(), app_python.exe, [pytest, *plugins])
            other = contextlib.nullcontext(runner)
        env = uv_environment(s, python_command=False)  # the launcher's Python and cache settings
    if config:
        where = "as configured in " + display_path(str(config))
        how = "pytest" if installed else "pytest (added by uv for this run; the app's packages stay as they are)"
    else:
        where = ", ".join(display_path(str(folder)) for folder in folders)
        how = "pytest" if installed else "unittest (add pytest with add_packages to use pytest)"
    if changed:
        how += ", only tests affected by changed Python code (the first time: all)"
        TESTMON_DATA.parent.mkdir(parents=True, exist_ok=True)
        env = {**(env or os.environ), "TESTMON_DATAFILE": str(TESTMON_DATA)}
    elif plugins:
        how += f", {workers} tests at a time"
    used = f"{python}, with the newest packages that the settings allow" if python else display_path(app_python.exe)
    print_fields([("Tests", where), ("Runner", how), ("Python", used)])
    print(flush=True)
    if config:
        # Without testpaths, pytest would also collect the launcher's own tests below code/pyapp.
        arguments = ["--ignore=" + str(Path(paths.PYTHON_SCRIPTS_DIR) / "pyapp"), *arguments]
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    size_before = _file_size(summary_path)
    # On GitHub, route plain pytest through the suite runner too for its job summary.
    run_suite = suite or (DISCOVERY if summary_path else None)
    with other as runner, _progress(env) as env:
        commands = test_commands(runner, app_python.flags, folders, installed or bool(config), arguments, run_suite)
        codes = [
            # The app's interpreter runs its test runner on the app's own tests.
            subprocess.run(  # noqa: S603
                command, cwd=str(config.parent) if config else paths.PYTHON_SCRIPTS_DIR, env=env, check=False
            ).returncode
            for command in commands
        ]
    print()
    outcome = summary(codes)
    _report_crash(outcome, size_before)
    if preview:
        if outcome == "failed":
            raise SetupError("Test collection failed (see above).")
        return
    print_info(f"App tests completed in {time.monotonic() - started:.1f} s.")
    if outcome == "failed":
        raise SetupError("Some app tests failed (see above).")
    if outcome == "none":
        if changed:
            show_tool_result("App tests", "NO AFFECTED TESTS")
            print_success("No test is affected by your changes. Run all tests before a release.")
            return
        if suite:
            raise SetupError(f"Suite {suite!r} selected zero tests. Check test names, markers and filters.")
        show_tool_result("App tests", "NO TESTS")
        print_info(NO_TESTS_HINT)
        return
    print_success("Affected tests finished without failures." if changed else "App tests finished without failures.")
    show_tool_result("App tests", "PASSED")


def _choose_suite() -> Optional[str]:
    suites = ("all", "smoke", "manual", "standard", "slow", "changed")
    print_choices(
        (
            "Run all tests (excludes manual)",
            "Run smoke tests",
            "Run manual tests",
            "Run standard tests (excludes slow and manual)",
            "Run slow tests",
            "Run tests affected by changed code (quick check, needs pytest)",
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
