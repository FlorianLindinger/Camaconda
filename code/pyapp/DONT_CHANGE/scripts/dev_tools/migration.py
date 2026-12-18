"""Dev tool check-migration: what an existing app moved onto the launcher may still need to change.

Finds installs with pip from the app's code (the launcher's environment has no pip), os._exit()
(it skips the launcher's report), tests that run-tests would not find, and Ruff/Pyrefly settings
in the project's own configuration that would check the launcher's files. It offers to add the
launcher to those settings. Setup runs it once per project folder (see run_first_migration_check).
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Iterator, List, NamedTuple, Optional

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.console_tools import print_heading, print_info, print_success, print_warn

CODE_FOLDER = Path(paths.PYTHON_SCRIPTS_DIR)
PROJECT_FOLDER = CODE_FOLDER.parent
# Folders that are not the app's own code.
SKIPPED_FOLDERS = {"pyapp", "__pycache__", ".venv", "venv", "site-packages", "node_modules"}
# Commands that run pip, not texts that only mention it ("install with pip install x" hints).
PIP_INSTALL = re.compile(
    r"""["']pip3?["']\s*,\s*["']install["']|["']-m["']\s*,\s*["']pip["']|\bpip\.main\(|\bpip\._internal\b"""
    r"""|\bensurepip\b|\b(?:subprocess|os\.system|Popen|check_call|check_output)\b.*\bpip3?\s+install\b"""
)
OS_EXIT = re.compile(r"\bos\._exit\(")
# Pyrefly replaces its default project-excludes with a configured list, so the defaults come along.
# {launcher}: code/pyapp relative to the configuration file's folder (the project or the code folder).
PYREFLY_EXCLUDES = (
    'project-excludes = ["**/node_modules", "**/__pycache__", "**/venv/**", "**/.[!/.]*/**", "{launcher}/**"]'
    "  # Pyrefly's defaults plus PyApp-Template's launcher (it has its own checks)"
)
RUFF_EXCLUDES = 'extend-exclude = ["{launcher}"]  # PyApp-Template\'s launcher (it has its own checks)'


class Finding(NamedTuple):
    """Something to look at: where (relative to the project folder, line 0 for a whole file) and why."""

    path: str
    line: int
    message: str


class ConfigGap(NamedTuple):
    """A checker configuration without the launcher excluded; line is what to insert ("": by hand)."""

    path: Path
    section: str  # "" for the top level of ruff.toml
    key: str
    line: str
    launcher: str  # code/pyapp as the file's paths are written: "code/pyapp" or, in the code folder, "pyapp"


def code_findings(code: Optional[Path] = None, project: Optional[Path] = None) -> List[Finding]:
    """pip installs and os._exit() in the app's Python files, and tests that run-tests would miss."""
    from pyapp.DONT_CHANGE.scripts.dev_tools.pytest_support import pytest_config

    code, project = code or CODE_FOLDER, project or PROJECT_FOLDER
    findings: List[Finding] = []
    test_folders = set()
    for file in _python_files(code):
        relative = file.relative_to(project).as_posix()
        is_test = file.name.startswith("test_") or file.stem.endswith("_test")
        if is_test and code / "tests" not in file.parents:
            test_folders.add(file.parent.relative_to(project).as_posix())
        try:
            text = file.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        # Already installs through the launcher where it can; tests only check such commands.
        uses_api = is_test or "add_packages" in text
        for number, line in enumerate(text.splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            if not uses_api and PIP_INSTALL.search(line):
                findings.append(
                    Finding(
                        relative, number, "installs with pip: use pyapp_api.add_packages (no pip under the launcher)"
                    )
                )
            if OS_EXIT.search(line):
                findings.append(
                    Finding(
                        relative,
                        number,
                        "os._exit() skips the launcher's report: non-zero codes show as unexpected ends",
                    )
                )
    if test_folders and pytest_config(project) is None:
        message = "tests outside code/tests: configure pytest (testpaths) so run-tests finds them"
        findings.extend(Finding(folder, 0, message) for folder in sorted(test_folders))
    return findings


def config_gaps(project: Optional[Path] = None) -> List[ConfigGap]:
    """Checker settings in the project or the code folder that do not exclude code/pyapp.

    Ruff and Pyrefly can get the line added; mypy and Pyright are only reported.
    """
    project = project or PROJECT_FOLDER
    gaps: List[ConfigGap] = []
    for folder, launcher in ((project, "code/pyapp"), (project / "code", "pyapp")):
        ruff, pyrefly = RUFF_EXCLUDES.format(launcher=launcher), PYREFLY_EXCLUDES.format(launcher=launcher)
        pyproject = folder / "pyproject.toml"
        for path, section, key, line in (
            (pyproject, "tool.ruff", "extend-exclude", ruff),
            (folder / "ruff.toml", "", "extend-exclude", ruff),
            (folder / ".ruff.toml", "", "extend-exclude", ruff),
            (pyproject, "tool.pyrefly", "project-excludes", pyrefly),
            (folder / "pyrefly.toml", "", "project-excludes", pyrefly),
            (pyproject, "tool.mypy", "exclude", ""),
            (folder / "mypy.ini", "mypy", "exclude", ""),
            (pyproject, "tool.pyright", "exclude", ""),
            (pyproject, "tool.basedpyright", "exclude", ""),
            (folder / "pyrightconfig.json", "", "exclude", ""),
        ):
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                continue
            body = text if path.suffix == ".json" else _section(text, section)
            # The launcher's folder as a quoted path, also "<it>/" or "<it>/**", or below another path.
            if body is None or re.search(r"""["'/]""" + re.escape(launcher) + r"""(?:/\*\*)?/?["']""", body):
                continue
            has_key = re.search(r"""(?m)^\s*["']?""" + re.escape(key) + r"""["']?\s*[=:]""", body) is not None
            gaps.append(ConfigGap(path, section, key, "" if has_key else line, launcher))
    return gaps


def add_exclude(gap: ConfigGap) -> None:
    """Insert gap.line as the first line of its section (the file's top level for ""), keeping line endings."""
    raw = gap.path.read_bytes().decode("utf-8")
    newline = "\r\n" if "\r\n" in raw else "\n"
    lines = raw.splitlines(keepends=True)
    index = 0
    if gap.section:
        index = next(i for i, line in enumerate(lines) if _is_header(line, gap.section)) + 1
    lines.insert(index, gap.line + newline)
    gap.path.write_bytes("".join(lines).encode("utf-8"))


def cmd_check_migration(_arguments: List[str]) -> None:
    """Find what an app moved onto the launcher may still need to change."""
    print_heading("Migration check")
    if not report(interactive=True):
        print_success("Nothing found: no pip installs, os._exit() or unchecked settings.")


def report(*, interactive: bool) -> bool:
    """Print the findings and offer the settings changes; whether there was anything."""
    findings, gaps = code_findings(), config_gaps()
    for finding in findings:
        where = finding.path + (f":{finding.line}" if finding.line else "")
        print_warn(f"{where}  {finding.message}")
    for gap in gaps:
        name = os.path.relpath(gap.path, PROJECT_FOLDER).replace("\\", "/")
        where = f"{name} [{gap.section}]" if gap.section else name
        if not gap.line:
            print_warn(f'{where}: add "{gap.launcher}" to {gap.key}; the launcher has its own checks.')
        elif interactive and _confirm(f"{where} lacks the launcher in {gap.key}. Add it? [y/N]"):
            add_exclude(gap)
            print_info(f"Added to {where}: {gap.line}")
        else:
            print_warn(f"{where}: add  {gap.line}")
    return bool(findings or gaps)


def run_first_migration_check() -> None:
    """Setup: the check once per project folder (generated/, not committed), only shown when it finds something."""
    marker = Path(paths.MIGRATION_CHECKED_PATH)
    if marker.exists():
        return
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("Setup ran the dev tool check-migration once; delete this file to run it again.\n")
    except OSError:
        return  # rather never than on every Setup
    if code_findings() or config_gaps():
        print()
        print_heading("Migration check (once; again with the dev tool check-migration)")
        report(interactive=True)


# --- Private helpers ---


def _python_files(folder: Path) -> Iterator[Path]:
    for directory, folders, files in os.walk(folder):
        folders[:] = [name for name in folders if name not in SKIPPED_FOLDERS and not name.startswith(".")]
        for name in files:
            if name.endswith(".py"):
                yield Path(directory) / name


def _is_header(line: str, section: str) -> bool:
    # "[section]", also with a comment behind it.
    return line.split("#", 1)[0].strip() == f"[{section}]"


def _section(text: str, section: str) -> Optional[str]:
    # The lines of one TOML table, up to the next table header; "" is the top level. None: no such table.
    lines = text.splitlines()
    if section:
        starts = [i for i, line in enumerate(lines) if _is_header(line, section)]
        if not starts:
            return None
        lines = lines[starts[0] + 1 :]
    body: List[str] = []
    for line in lines:
        if line.lstrip().startswith("["):
            break
        body.append(line)
    return "\n".join(body)


def _confirm(question: str) -> bool:
    from pyapp.DONT_CHANGE.scripts.dev_tools.common import confirm

    try:
        return confirm(question.replace(" [y/N]", ""))
    except (EOFError, KeyboardInterrupt):
        return False
