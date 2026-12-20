"""Setup removes the template's own GitHub workflows and contributing guide from an app made from it.

The files .github/workflows/pyapp-template-*.yml test the template itself. Every job in them is
skipped unless the GitHub repository is named PyApp-Template, so in an app they never do anything
and only clutter the repository. Setup deletes them only when that is certain:

- the repository is not the template or a fork of it (its "origin" remote is not named
  PyApp-Template; a folder without Git is an app, too),
- .github holds nothing but the workflows folder and what the template ships beside it
  (TEMPLATE_GITHUB_ENTRIES), and the workflows folder nothing but these files,
- each file is byte for byte (apart from line endings) a version the template has published.

Otherwise, e.g. when the app added its own workflow or changed one of these files, everything
stays as it is.

.github/CONTRIBUTING.md explains how to work on the template. It is removed from an app on its own
terms: whenever it is unchanged, whatever else .github holds. The issue forms stay, apps use them.
"""

from __future__ import annotations

import contextlib
import hashlib
import re
from pathlib import Path
from typing import Dict, FrozenSet, List

from pyapp.DONT_CHANGE.pyapp_settings import SHORTCUT_OUTPUT_DIR

# SHA-256 of every published version, after replacing CRLF with LF (Git may check out either).
# Each version listed has "if: endsWith(github.repository, '/PyApp-Template')" in every job.
# After changing a workflow, add the hash that pyapp_tools/tests/src/test_template_workflows.py names.
KNOWN_TEMPLATE_WORKFLOWS: Dict[str, FrozenSet[str]] = {
    "pyapp-template-compile.yml": frozenset(
        {
            "4bd0d23bcc3e585b8887079372dd1c2bd4202189c4bb87cc9e898f13dd3b319a",
        }
    ),
    "pyapp-template-fresh-clone.yml": frozenset(
        {
            "c3b666298677ba0fe3c8d0db1aa146c9515b5c329f238480f60855a05b6b6e1c",
            "aa4672d2f525b7727bfa730431056672b3f0e6d78dd4749a5da69e87d5bb1810",
        }
    ),
    "pyapp-template-launcher-tests.yml": frozenset(
        {
            "eaa87bbe6d8bd9d189e76f98c6dab0d108112b1f6a3d8ea778f0132a0bf87b66",
            "d8b91c10b34bc8b2af3afb66c55ec31b5f97b87be4371f539abd3142caed6c51",
            "f28b40140d1a088acb4cc6af523d9a000297b089b2bd4897ac510f2a5054e0fd",
        }
    ),
    "pyapp-template-monthly.yml": frozenset(
        {
            "77ba8fbe239e18a5c4462fd7d50a83df26703573526dc20ebb11697bef032058",
            "f6dfcd31729259e7c7aebed4a62c4afa0f4d8168f068d511bb9269524defe72a",
        }
    ),
    "pyapp-template-publish-command.yml": frozenset(
        {
            "52dbc6032cc1a8e2b7acf7c1f8435ed664dfb23314924bd57be16a2113ed3cea",
        }
    ),
}
# The same for .github/CONTRIBUTING.md: after changing it, add the new hash.
CONTRIBUTING = "CONTRIBUTING.md"
KNOWN_CONTRIBUTING = frozenset(
    {
        "cc2b1f6428a0b3428821223c8f19a0d98bfd00055abb2531db8f4fd1049bd9e0",
        "fe9bd6e6a1d9bb2764a18e0afe34c5b16bdb86790a7022984ebfb35be6721533",
    }
)
# What the template itself has in .github; anything else there is the app's.
TEMPLATE_GITHUB_ENTRIES = frozenset({"workflows", "ISSUE_TEMPLATE", CONTRIBUTING})
# The same test as the workflows' own condition, but ignoring case and a ".git" ending.
TEMPLATE_REMOTE = re.compile(r"[/:]PyApp-Template(?:\.git)?/?$", re.IGNORECASE)


def workflow_hash(data: bytes) -> str:
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def is_template_repository(root: str) -> bool:
    """True for the template and its forks, and whenever that cannot be ruled out."""
    git = Path(root) / ".git"
    if not git.exists():
        return False  # a downloaded copy: an app
    if not git.is_dir():
        return True  # a worktree or submodule: its configuration is elsewhere, so keep everything
    if not (git / "config").is_file():
        return True
    from pyapp.DONT_CHANGE.scripts.github.issues import origin_urls

    # Read without Git, which may be missing: the url of [remote "origin"]; none: a local app repository.
    return any(TEMPLATE_REMOTE.search(url) for url in origin_urls(root))


def removable_template_workflows(root: str = SHORTCUT_OUTPUT_DIR) -> List[Path]:
    """The workflow files to delete, or [] when anything speaks against it."""
    github = Path(root) / ".github"
    workflows = github / "workflows"
    try:
        if not workflows.is_dir() or not {entry.name for entry in github.iterdir()} <= TEMPLATE_GITHUB_ENTRIES:
            return []
        files = sorted(workflows.iterdir())
        if not files:
            return []
        for path in files:
            known = KNOWN_TEMPLATE_WORKFLOWS.get(path.name)
            if (
                known is None
                or not path.is_file()
                or path.is_symlink()
                or workflow_hash(path.read_bytes()) not in known
            ):
                return []
    except OSError:
        return []
    return [] if is_template_repository(root) else files


def remove_template_workflows(root: str = SHORTCUT_OUTPUT_DIR) -> List[str]:
    """Delete the template's own workflows from an app (see the module docstring); returns their names."""
    files = removable_template_workflows(root)
    removed: List[str] = []
    for path in files:
        try:
            path.unlink()
            removed.append(path.name)
        except OSError:
            break  # nothing else is touched; the next Setup tries again
    if removed and len(removed) == len(files):
        _remove_empty_folders(root)
    return removed


def remove_template_contributing(root: str = SHORTCUT_OUTPUT_DIR) -> bool:
    """Delete the template's unchanged contributing guide from an app; True if it was removed."""
    path = Path(root) / ".github" / CONTRIBUTING
    try:
        if not path.is_file() or path.is_symlink() or workflow_hash(path.read_bytes()) not in KNOWN_CONTRIBUTING:
            return False
        if is_template_repository(root):
            return False
        path.unlink()
    except OSError:
        return False
    _remove_empty_folders(root)
    return True


# --- Private helpers ---


def _remove_empty_folders(root: str) -> None:
    """Remove .github/workflows and .github if nothing is left in them (rmdir refuses otherwise)."""
    for folder in (Path(root) / ".github" / "workflows", Path(root) / ".github"):
        with contextlib.suppress(OSError):
            folder.rmdir()
