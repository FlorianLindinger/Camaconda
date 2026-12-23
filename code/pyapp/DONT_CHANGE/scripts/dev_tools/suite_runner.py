"""Run one selected suite inside the application's Python, including temporary pytest.

On GitHub Actions the counts and the failed tests also go to the run's summary page.
"""

from __future__ import annotations

import contextlib
import html
import importlib
import os
import sys
import time
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable, List, Optional, Protocol, Set, Tuple, TypeVar

if TYPE_CHECKING:
    from typing_extensions import override
else:
    _Method = TypeVar("_Method")

    def override(method: _Method) -> _Method:
        return method


DISCOVERY = "discovery"  # no named suite: every test the project's own rules find, manual ones too
PROGRESS_VARIABLE = "PYAPP_TEST_PROGRESS"  # a file that gets "done total" while the tests run
PROGRESS_SECONDS = 0.5
SUITE_VARIABLE = "PYAPP_TEST_SUITE"  # read by pytest_plugin/pyapp_test_suite.py
PLUGIN_DIR = Path(__file__).with_name("pytest_plugin")
SUMMARY_ROWS = 50
REASON_LENGTH = 300


def selected(suite: str, name: str, markers: Iterable[str] = ()) -> bool:
    """Match a pytest item's markers or a unittest method's name. Manual always takes priority."""
    if suite == DISCOVERY:
        return True
    labels = set(markers)
    for label in ("manual", "slow", "smoke"):
        if name.startswith(f"test_{label}_"):
            labels.add(label)
    if "manual" in labels:
        return suite == "manual"
    if suite == "all":
        return True
    if "slow" in labels:
        return suite == "slow"
    return suite == "standard" or (suite == "smoke" and "smoke" in labels)


class _Mark(Protocol):
    name: str


class _Item(Protocol):
    name: str

    def iter_markers(self) -> Iterable[_Mark]: ...


class _Hooks(Protocol):
    def pytest_deselected(self, *, items: List[_Item]) -> None: ...


class _Config(Protocol):
    hook: _Hooks

    def addinivalue_line(self, name: str, line: str) -> None: ...


class _Session(Protocol):
    items: List[_Item]


class Preview:
    """Count the same named suites without running test bodies."""

    def __init__(self) -> None:
        self.counts = dict.fromkeys(("smoke", "standard", "slow", "all", "manual"), 0)
        self.total = 0

    def add(self, name: str, labels: Iterable[str] = ()) -> None:
        self.total += 1
        for suite in self.counts:
            if selected(suite, name, labels):
                self.counts[suite] += 1

    def discover(self, tests: unittest.TestSuite) -> None:
        if type(tests) is not unittest.TestSuite:
            raise TypeError(f"Cannot preview custom suite {type(tests).__name__}")
        for test in tests:
            if isinstance(test, unittest.TestSuite):
                self.discover(test)
            elif isinstance(test, unittest.TestCase):
                self.add(test._testMethodName)
            else:
                raise TypeError(f"Cannot preview {type(test).__name__}")

    def report(self) -> None:
        print(
            f"\nTests collected: {self.total}. Manual tests excluded from named automatic suites: {self.counts['manual']}."
        )
        for name, count in self.counts.items():
            print(f"  {name:<10} {count or '0 (empty)'}")


class SuitePlugin:
    """Use pytest's public collection hooks without importing pytest in the launcher."""

    def __init__(self, suite: str) -> None:
        self.suite = suite
        self.preview = Preview()

    def pytest_configure(self, config: _Config) -> None:
        for label in ("smoke", "slow", "manual"):
            config.addinivalue_line("markers", f"{label}: PyApp {label} tests")

    def pytest_collection_modifyitems(self, config: _Config, items: List[_Item]) -> None:
        if self.suite == "preview":
            return
        kept: List[_Item] = []
        removed: List[_Item] = []
        for item in items:
            labels = {mark.name for mark in item.iter_markers()}
            (kept if selected(self.suite, item.name, labels) else removed).append(item)
        items[:] = kept
        if removed:
            config.hook.pytest_deselected(items=removed)

    def pytest_collection_finish(self, session: _Session) -> None:
        if self.suite == "preview":
            for item in session.items:
                self.preview.add(item.name, {mark.name for mark in item.iter_markers()})


class _Crash(Protocol):
    message: str


class _Report(Protocol):
    nodeid: str
    when: str
    passed: bool
    failed: bool
    skipped: bool
    longrepr: object


class Progress:
    """Write "done total" to the file that run-tests reads for the taskbar; nothing without one."""

    def __init__(self) -> None:
        self._target = os.environ.pop(PROGRESS_VARIABLE, "")  # not for test runs started by the tests
        self._written = 0.0
        self._done = 0
        self.total = 0

    def advance(self) -> None:
        self._done += 1
        now = time.monotonic()
        if self._target and self.total and now - self._written >= PROGRESS_SECONDS:
            self._written = now
            with contextlib.suppress(OSError):
                Path(self._target).write_text(f"{min(self._done, self.total)} {self.total}", encoding="utf-8")

    # With parallel tests (pytest-xdist) the main process has no items, so the total stays unknown.
    def pytest_collection_finish(self, session: _Session) -> None:
        self.total = len(session.items)

    def pytest_runtest_logfinish(self) -> None:
        self.advance()


class ResultPlugin:
    """Collect what the summary page shows. With parallel tests, the main process gets every report."""

    def __init__(self) -> None:
        self._passed: Set[str] = set()  # names, because each subtest reports a pass of its own
        self.failures: List[Tuple[str, str]] = []

    @property
    def passed(self) -> int:
        return len(self._passed - {name for name, _ in self.failures})

    def pytest_runtest_logreport(self, report: _Report) -> None:
        if report.failed:
            self._add(report)
        elif report.when == "call" and report.passed:
            self._passed.add(report.nodeid)

    def pytest_collectreport(self, report: _Report) -> None:
        if report.failed:
            self._add(report)

    def _add(self, report: _Report) -> None:
        crash: Optional[_Crash] = getattr(report.longrepr, "reprcrash", None)
        self.failures.append((report.nodeid, crash.message if crash else _last_line(str(report.longrepr))))


def summary_markdown(failures: List[Tuple[str, str]], passed: int, seconds: float) -> str:
    """The counts, and a table of the failed tests with their reasons."""
    counts = f"{len(failures)} failed, {passed} passed" if failures else f"{passed} passed"
    lines = [f"**App tests: {counts}** ({seconds:.0f} s)", ""]
    if failures:
        lines += ["| Failed test | Reason |", "| --- | --- |"]
        lines += [f"| {_cell(name)} | {_cell(reason)} |" for name, reason in failures[:SUMMARY_ROWS]]
        if len(failures) > SUMMARY_ROWS:
            lines += ["", f"{len(failures) - SUMMARY_ROWS} more are in the log."]
        lines.append("")
    return "\n".join(lines) + "\n"


class SuiteLoader(unittest.TestLoader):
    """Filter unittest methods during discovery, before any fixtures run."""

    def __init__(self, suite: str) -> None:
        super().__init__()
        self.suite = suite

    @override
    def getTestCaseNames(self, testCaseClass: type) -> List[str]:
        names = super().getTestCaseNames(testCaseClass)
        return [name for name in names if selected(self.suite, name)]


def filter_discovery(tests: unittest.TestSuite, suite: str) -> unittest.TestSuite:
    """Check custom load_tests results as well as normally discovered methods."""
    if type(tests) is not unittest.TestSuite:
        raise TypeError(f"Cannot filter suite {suite} with custom suite {type(tests).__name__}")
    kept = unittest.TestSuite()
    for test in tests:
        if isinstance(test, unittest.TestSuite):
            kept.addTest(filter_discovery(test, suite))
        elif isinstance(test, unittest.TestCase):
            # Discovery failures must remain visible even in a filtered suite.
            if type(test).__module__ == "unittest.loader" or selected(suite, test._testMethodName):
                kept.addTest(test)
        else:
            raise TypeError(f"Cannot filter suite {suite} with {type(test).__name__}")
    return kept


def main(suite: str, framework: str, arguments: List[str]) -> int:
    # Match python -m pytest/unittest: the working folder is on the app's import path.
    sys.path[0] = str(Path.cwd())
    if framework == "pytest":
        pytest = importlib.import_module("pytest")
        plugin = SuitePlugin(suite)
        results = ResultPlugin()
        # Parallel tests (pytest-xdist) collect in worker processes, which get only -p plugins.
        sys.path.append(str(PLUGIN_DIR))
        os.environ[SUITE_VARIABLE] = suite
        arguments = ["-p", "pyapp_test_suite", *arguments]
        if suite == "preview":
            arguments = [*arguments, "--collect-only", "-qqq", "-p", "no:cacheprovider"]
        started = time.monotonic()
        code = int(pytest.main(arguments, plugins=[plugin, results, Progress()]))
        if code in (0, 1) or results.failures:
            _write_summary(results.failures, results.passed, time.monotonic() - started)
        if suite == "preview" and code in (0, 5):
            plugin.preview.report()
        return code

    if suite == "preview":
        loader = unittest.TestLoader()
        tests = loader.discover(arguments[arguments.index("-s") + 1])
        if loader.errors:
            print(*loader.errors, sep="\n", file=sys.stderr)
            return 1
        preview = Preview()
        preview.discover(tests)
        preview.report()
        return 0 if preview.total else 5

    progress = Progress()

    class Result(unittest.TextTestResult):
        @override
        def stopTest(self, test: unittest.TestCase) -> None:
            super().stopTest(test)
            progress.advance()

    def result_for(stream: Any, descriptions: bool, verbosity: int) -> unittest.TextTestResult:
        return Result(stream, descriptions, verbosity)

    class Runner(unittest.TextTestRunner):
        resultclass = staticmethod(result_for)

    class Program(unittest.TestProgram):
        @override
        def runTests(self) -> None:
            if suite != DISCOVERY:
                self.test = filter_discovery(self.test, suite)
            progress.total = self.test.countTestCases()
            super().runTests()

    started = time.monotonic()
    program = Program(
        module=None, argv=["unittest", *arguments], testRunner=Runner, testLoader=SuiteLoader(suite), exit=False
    )
    result = program.result
    # Verbose unittest already prints the reason next to each skipped test.
    if program.verbosity < 2:
        for test, reason in result.skipped:
            print(f"Skipped {test}: {reason or 'no reason given'}", file=sys.stderr)
    failures = [(test.id(), _last_line(trace)) for test, trace in [*result.errors, *result.failures]]
    failures += [(test.id(), "passed, but is marked as an expected failure") for test in result.unexpectedSuccesses]
    if failures or result.testsRun:
        passed = result.testsRun - len({name for name, _ in failures}) - len(result.skipped)
        _write_summary(failures, max(0, passed), time.monotonic() - started)
    if not result.wasSuccessful():
        return 1
    return 0 if result.testsRun else 5


# --- Private helpers ---


def _last_line(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else ""


def _cell(text: str) -> str:
    # One line, and no Markdown, HTML or table syntax from a test's output.
    line = " ".join(text.split())
    if len(line) > REASON_LENGTH:
        line = line[:REASON_LENGTH] + " ..."
    return "<code>" + html.escape(line).replace("|", "&#124;") + "</code>"


def _write_summary(failures: List[Tuple[str, str]], passed: int, seconds: float) -> None:
    """Append to the GitHub run's summary page; nothing outside GitHub Actions."""
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    if target:
        with Path(target).open("a", encoding="utf-8") as file:
            file.write(summary_markdown(failures, passed, seconds))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1], sys.argv[2], sys.argv[3:]))
