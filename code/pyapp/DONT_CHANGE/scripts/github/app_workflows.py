"""GitHub Actions an app can switch on with the github_actions setting; Setup keeps their files up to date.

Only files named pyapp-app-*.yml are touched, so an app's own workflows are safe. To customize one
of these, rename it and take it off the list.
"""

from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Iterable, List, Tuple, Union

from pyapp.DONT_CHANGE.pyapp_settings import APP_WORKFLOW_SOURCE_DIR, APP_WORKFLOW_TARGET_DIR

FILE_PREFIX = "pyapp-app-"


def wanted_workflows(s: Union[ModuleType, SimpleNamespace]) -> List[str]:
    """github_actions, or none in PyApp-Template itself, which tests with its own pyapp-template-*.yml."""
    if s.program_name == "PyApp-Template":
        return []
    workflows = list(s.github_actions)
    if getattr(s, "test_runs", {}).get("scheduled"):
        workflows.append("scheduled")
    return workflows


def sync_app_workflows(
    wanted: Iterable[str], source_dir: str = APP_WORKFLOW_SOURCE_DIR, target_dir: str = APP_WORKFLOW_TARGET_DIR
) -> Tuple[List[str], List[str]]:
    """Make the folder match the setting; returns the names (added or updated, removed)."""
    target = Path(target_dir)
    changed: List[str] = []
    expected = set()
    for name in wanted:
        workflow, _, scope = name.partition("-")
        content = _workflow_content(Path(source_dir) / f"{workflow}.yml", scope)
        path = target / f"{FILE_PREFIX}{workflow}.yml"
        expected.add(path.name)
        if not path.is_file() or path.read_bytes() != content:
            target.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            changed.append(name)
    removed: List[str] = []
    for path in sorted(target.glob(f"{FILE_PREFIX}*.yml")):
        if path.name not in expected:
            path.unlink()
            removed.append(path.stem[len(FILE_PREFIX) :])
    return changed, removed


# --- Private helpers ---


def _workflow_content(source: Path, scope: str) -> bytes:
    content = source.read_bytes()
    if source.stem != "compile":
        if scope == "all":
            # Queue refs also receive push events. Scan those refs once, on merge_group.
            newline = b"\r\n" if b"\r\n" in content else b"\n"
            push_filter = b"  push:" + newline + b"    branches: [main]"
            all_pushes = b"  push:" + newline + b"    branches: ['**', '!gh-readonly-queue/**']"
            return content.replace(push_filter, all_pushes).replace(b"    branches: [main]", b"    branches: ['**']")
        return content
    if scope != "main":
        return content

    newline = b"\r\n" if b"\r\n" in content else b"\n"
    job = newline.join(
        (
            b"  compile:",
            b"    if: github.ref == 'refs/heads/main' || startsWith(github.ref, 'refs/tags/')",
            b"",
        )
    )
    guard = newline.join(
        (
            b"          persist-credentials: false",
            b"          fetch-depth: 0",
            b"      - name: Require the release tag to point to a commit on main",
            b"        if: startsWith(github.ref, 'refs/tags/')",
            b"        shell: bash",
            b"        run: git merge-base --is-ancestor HEAD refs/remotes/origin/main",
            b"",
        )
    )
    return content.replace(b"  compile:" + newline, job).replace(
        b"          persist-credentials: false" + newline, guard
    )
