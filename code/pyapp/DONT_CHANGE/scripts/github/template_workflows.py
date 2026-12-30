"""Setup removes the template's own GitHub workflows and guides from an app made from it.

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

.github/CONTRIBUTING.md and .github/SECURITY.md are about the template: how to work on it and where to
report a security problem in it. Each is removed from an app on its own terms: whenever it is
unchanged, whatever else .github holds. The issue forms stay, apps use them.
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
            "76b2b7eab618e4efa851bef7acc6e22a8b5209db979889a83e797e0707b128b1",
            "4bd0d23bcc3e585b8887079372dd1c2bd4202189c4bb87cc9e898f13dd3b319a",
        }
    ),
    "pyapp-template-fresh-clone.yml": frozenset(
        {
            "8b1a9f0f04c8a00da9ddc804e14cb32c2d4efefe366ac93efaa98b4ad3445c70",
            "f82ee082a50b88b62c3e21ab0bac3071ec2a3c4fb161f3259afa2018ecdefe9e",
            "c3b666298677ba0fe3c8d0db1aa146c9515b5c329f238480f60855a05b6b6e1c",
            "aa4672d2f525b7727bfa730431056672b3f0e6d78dd4749a5da69e87d5bb1810",
        }
    ),
    "pyapp-template-launcher-tests.yml": frozenset(
        {
            "bb7ec92f4b026b4a9e41cdceceddacedc53536dc7c836cd552a47f2a1ee1acd2",
            "1f46bbf56e1823be12f41fef3b19211a610433f36691da716a53f69c83eed142",
            "eaa87bbe6d8bd9d189e76f98c6dab0d108112b1f6a3d8ea778f0132a0bf87b66",
            "05b535a6541bf85ae59d9bbd5ff1217102b1f008d7f75cd204e9e882ce3df14c",
            "d8b91c10b34bc8b2af3afb66c55ec31b5f97b87be4371f539abd3142caed6c51",
            "f28b40140d1a088acb4cc6af523d9a000297b089b2bd4897ac510f2a5054e0fd",
            "a65a3799abc6b945429973364e4bafa6e27fc60edb9868cea9361d8ad710e1f8",
            "64a0efb92c148cbdf53c9ee1e9e7b9c555f37e29145a435db49b90479ffc799a",
        }
    ),
    "pyapp-template-monthly.yml": frozenset(
        {
            "10674fd24daace7b61fbe8a13cd28881e60a8fa3f56e921876e052c9ac67fec6",
            "77ba8fbe239e18a5c4462fd7d50a83df26703573526dc20ebb11697bef032058",
            "f6dfcd31729259e7c7aebed4a62c4afa0f4d8168f068d511bb9269524defe72a",
        }
    ),
    "pyapp-template-publish-command.yml": frozenset(
        {
            "fee284a6526740cd2fa5cc73bfa82d6a0c10392afa97c9513075af51a92bd180",
            "52dbc6032cc1a8e2b7acf7c1f8435ed664dfb23314924bd57be16a2113ed3cea",
            "ee67c37825608d13b58f23886f4d87535a11b161b7a55e207170ee997f6b3dd7",
        }
    ),
}
# The same for the guides in .github: after changing one, add the new hash.
KNOWN_GUIDES: Dict[str, FrozenSet[str]] = {
    "CONTRIBUTING.md": frozenset(
        {
            "cc2b1f6428a0b3428821223c8f19a0d98bfd00055abb2531db8f4fd1049bd9e0",
            "fe9bd6e6a1d9bb2764a18e0afe34c5b16bdb86790a7022984ebfb35be6721533",
        }
    ),
    "SECURITY.md": frozenset(
        {
            "549e5c5bf204610bf4a14219e00ab9fd5de907a9679a38db1fb953e5aec3c92e",
            "aa89329fb61b9849c5b949da1cfee382fffb31d4a889648593814f0e98ff8630",
        }
    ),
}
# What the template itself has in .github; anything else there is the app's.
TEMPLATE_GITHUB_ENTRIES = frozenset({"workflows", "ISSUE_TEMPLATE", *KNOWN_GUIDES})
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


def remove_template_guides(root: str = SHORTCUT_OUTPUT_DIR) -> List[str]:
    """Delete the template's unchanged guides (KNOWN_GUIDES) from an app; returns their names."""
    removed: List[str] = []
    for name, known in KNOWN_GUIDES.items():
        path = Path(root) / ".github" / name
        try:
            if not path.is_file() or path.is_symlink() or workflow_hash(path.read_bytes()) not in known:
                continue
            if is_template_repository(root):
                break
            path.unlink()
        except OSError:
            continue
        removed.append(name)
    if removed:
        _remove_empty_folders(root)
    return removed


# --- Private helpers ---


def _remove_empty_folders(root: str) -> None:
    """Remove .github/workflows and .github if nothing is left in them (rmdir refuses otherwise)."""
    for folder in (Path(root) / ".github" / "workflows", Path(root) / ".github"):
        with contextlib.suppress(OSError):
            folder.rmdir()
