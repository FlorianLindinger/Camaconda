"""Run one selected suite inside the application's Python, including temporary pytest."""

from __future__ import annotations

import importlib
import sys
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, Iterable, List, Protocol, TypeVar

if TYPE_CHECKING:
    from typing_extensions import override
else:
    _Method = TypeVar("_Method")

    def override(method: _Method) -> _Method:
        return method


def selected(suite: str, name: str, markers: Iterable[str] = ()) -> bool:
    """Match a pytest item's markers or a unittest method's name. Manual always takes priority."""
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


class SuitePlugin:
    """Use pytest's public collection hooks without importing pytest in the launcher."""

    def __init__(self, suite: str) -> None:
        self.suite = suite

    def pytest_configure(self, config: _Config) -> None:
        for label in ("smoke", "slow", "manual"):
            config.addinivalue_line("markers", f"{label}: PyApp {label} tests")

    def pytest_collection_modifyitems(self, config: _Config, items: List[_Item]) -> None:
        kept: List[_Item] = []
        removed: List[_Item] = []
        for item in items:
            labels = {mark.name for mark in item.iter_markers()}
            (kept if selected(self.suite, item.name, labels) else removed).append(item)
        items[:] = kept
        if removed:
            config.hook.pytest_deselected(items=removed)


class SuiteLoader(unittest.TestLoader):
    """Filter unittest methods during discovery, before any fixtures run."""

    def __init__(self, suite: str) -> None:
        super().__init__()
        self.suite = suite

    @override
    def getTestCaseNames(self, testCaseClass: type) -> List[str]:
        names = super().getTestCaseNames(testCaseClass)
        return [name for name in names if selected(self.suite, name)]


def main(suite: str, framework: str, arguments: List[str]) -> int:
    # Match python -m pytest/unittest: the working folder is on the app's import path.
    sys.path[0] = str(Path.cwd())
    if framework == "pytest":
        pytest = importlib.import_module("pytest")
        return int(pytest.main(arguments, plugins=[SuitePlugin(suite)]))
    program = unittest.main(module=None, argv=["unittest", *arguments], testLoader=SuiteLoader(suite), exit=False)
    if not program.result.wasSuccessful():
        return 1
    return 0 if program.result.testsRun else 5


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1], sys.argv[2], sys.argv[3:]))
