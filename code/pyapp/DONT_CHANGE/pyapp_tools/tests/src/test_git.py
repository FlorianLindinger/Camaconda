"""Guard: no ignore rule may hide a launcher file, so the folder keeps syncing through Git.

Asks Git itself (``git check-ignore``) which files in DONT_CHANGE are ignored. Only caches, the
runtime folder and local release artifacts are excluded. Everything else must be trackable.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Optional, Tuple

from project_location import DONT_CHANGE, PROJECT_ROOT

# Generated or runtime folders that DONT_CHANGE/.gitignore is meant to hide.
EXCLUDED_PARTS = {"tmp", "__pycache__", ".ruff_cache"}
# Release artifacts stay on this PC. The folder's .gitignore must still be trackable.
RELEASES = ("pyapp_tools", "maintain", "zip_releases")


def is_release_artifact(relative: Tuple[str, ...]) -> bool:
    return relative[: len(RELEASES)] == RELEASES and relative[-1] != ".gitignore"


def git(*args: str, stdin: Optional[str] = None) -> subprocess.CompletedProcess[str]:
    # Bytes in, so Windows does not turn each line end into CR LF: Git would read the CR as part of
    # the file name, which a negation such as "!/.gitignore" then no longer matches.
    # Test subprocesses execute fixed fixture/helper code using the local interpreter or Git.
    completed = subprocess.run(  # noqa: S603
        ["git", *args],  # noqa: S607 - Git is intentionally selected from the developer's local PATH.
        cwd=str(PROJECT_ROOT),
        input=None if stdin is None else stdin.encode("utf-8"),
        capture_output=True,
        check=False,
    )
    return subprocess.CompletedProcess(
        completed.args,
        completed.returncode,
        completed.stdout.decode("utf-8", "replace"),
        completed.stderr.decode("utf-8", "replace"),
    )


def inside_git_repository():
    if shutil.which("git") is None:
        return False
    result = git("rev-parse", "--is-inside-work-tree")
    return result.returncode == 0 and result.stdout.strip() == "true"


@unittest.skipUnless(inside_git_repository(), "not a git checkout")
class LauncherGitTrackingTests(unittest.TestCase):
    def test_local_release_artifacts_do_not_hide_the_ignore_rules_or_other_zips(self):
        folder = ("pyapp_tools", "maintain", "zip_releases")
        self.assertTrue(is_release_artifact((*folder, "PyApp-Template-launcher-1.0.0.zip")))
        self.assertFalse(is_release_artifact((*folder, ".gitignore")))
        self.assertFalse(is_release_artifact(("pyapp_tools", "maintain", "other.zip")))

    def test_no_launcher_file_is_ignored(self):
        files = [
            path.relative_to(PROJECT_ROOT).as_posix()
            for path in DONT_CHANGE.rglob("*")
            if path.is_file()
            and not EXCLUDED_PARTS.intersection(path.relative_to(DONT_CHANGE).parts)
            and not is_release_artifact(path.relative_to(DONT_CHANGE).parts)
            and path.suffix != ".pyc"
        ]
        self.assertGreater(len(files), 50)
        # Without -v, check-ignore prints only the paths Git would ignore (exit 1 when none).
        result = git("check-ignore", "--stdin", stdin="\n".join(files) + "\n")
        self.assertIn(result.returncode, (0, 1), result.stderr)
        ignored = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(
            ignored,
            [],
            "these DONT_CHANGE files are hidden by an ignore rule; move the rule or add a "
            "negation for it in code/pyapp/.gitignore:\n" + "\n".join(ignored),
        )


class GitEnvironmentTests(unittest.TestCase):
    def test_the_tests_never_use_an_index_from_outside(self):
        # A commit hook's GIT_INDEX_FILE made the tests' Git calls on temporary repositories write there.
        probe = "import os, project_location; print(os.environ.get('GIT_INDEX_FILE', 'none'))"
        env = {**os.environ, "GIT_INDEX_FILE": str(PROJECT_ROOT / ".git" / "index")}
        # A fixed check with the local interpreter.
        completed = subprocess.run(  # noqa: S603
            [sys.executable, "-B", "-c", probe],
            cwd=str(Path(__file__).parent),
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(completed.stdout.strip(), "none")


if __name__ == "__main__":
    unittest.main()
