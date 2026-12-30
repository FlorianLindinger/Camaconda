"""release-app: prepare a release of the app in Git. Nothing is uploaded.

The repository is the release: GitHub offers the files of a tag as "Source code (zip)". This tool
does what is easily forgotten before that: no uncommitted changes, app_version and an empty
github_repository set, changelog entry and CITATION.cff dated, all committed and tagged. Pushing and publishing
stay with the developer.
"""

from __future__ import annotations

import datetime
import os
import re
import shutil
import subprocess
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Dict, List, NamedTuple, Optional, Union
from urllib.parse import quote

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.console_tools import (
    ask,
    finish_tool,
    print_fields,
    print_heading,
    print_info,
    print_success,
    print_warn,
)
from pyapp.DONT_CHANGE.scripts.dev_tools.common import confirm
from pyapp.DONT_CHANGE.scripts.dev_tools.package_list import own_limits, show_newer_versions
from pyapp.DONT_CHANGE.scripts.env.uv import TextCompletedProcess
from pyapp.DONT_CHANGE.scripts.errors import SetupError, git_missing
from pyapp.DONT_CHANGE.scripts.github.issues import URL_LIMIT, detected_repository, issue_target
from pyapp.DONT_CHANGE.scripts.github.template_workflows import is_template_repository
from pyapp.DONT_CHANGE.scripts.github.update_check import version_key
from pyapp.DONT_CHANGE.scripts.settings.config import all_packages, app_version_text, settings
from pyapp.DONT_CHANGE.scripts.settings.settings_edit import edit_settings

CHANGELOG = "CHANGELOG.md"
CITATION = "CITATION.cff"  # optional: how to cite the app
SETTINGS_FILE = "code/pyapp/developer_settings.py"
VERSION = re.compile(r"\d+\.\d+(?:\.\d+)?")
COMMITS_SHOWN = 20
UPDATE_STEPS = (
    "**Update:** Right-click the app's taskbar button, choose **Check for updates** and answer `i` to install. "
    "Your settings and files stay.\n\n"
    "By hand: close the app, download **Source code (zip)** below, extract it over the old folder and run its Setup file. "
    "Do not delete the old folder first: in portable mode it holds your settings, window layout and logs."
)


class Entry(NamedTuple):
    """The changelog section of a release: its heading's place in the text, and its notes."""

    start: int
    end: int
    notes: str


def cmd_release_app(arguments: List[str]) -> None:
    """Prepare a release: version, changelog, citation file, commit, tag and release text."""
    root = Path(paths.SHORTCUT_OUTPUT_DIR)
    s = settings()
    print_heading("Release the app")
    _require_releasable(root)
    current = app_version_text(s)
    version = next_version(current, arguments[0] if arguments else _ask_version(root, current))
    tag = "v" + version
    if _git(root, "tag", "--list", tag):
        raise SetupError(f"The tag {tag} already exists. Choose a newer version.")
    changelog = root / CHANGELOG
    text = changelog.read_bytes().decode("utf-8") if changelog.is_file() else ""
    entry = find_entry(text, version)
    if entry is None:
        raise SetupError(_missing_entry(root, version))

    changes = {"app_version": version}
    fields = [("Version", f"{current or 'none'} -> {version}"), ("Tag", tag)]
    # A downloaded ZIP has no .git folder, so it can only find newer releases with the setting.
    repository = "" if s.github_repository else detected_repository(str(root), s.program_name)
    if repository:
        changes["github_repository"] = repository
        fields.append(("github_repository", f"empty -> {repository}"))
    today = datetime.date.today().isoformat()
    texts = {CHANGELOG: f"{text[: entry.start]}## {version} - {today}{text[entry.end :]}"}
    dated = f"dates the entry in {CHANGELOG}"
    citation = root / CITATION
    if citation.is_file():
        texts[CITATION] = cite_version(citation.read_bytes().decode("utf-8"), version, today)
        fields.append((CITATION, f"version {version}, {today}"))
        dated += f" and the version in {CITATION}"
    print_fields(fields)
    print_heading("Changes")
    print(entry.notes)
    packages = own_limits(all_packages(s))
    if packages:
        show_newer_versions(packages)
    print()
    print_info(f"This sets {' and '.join(changes)}, {dated}, commits these files and adds the tag.")
    merge_first = _must_merge_first(root, s)
    if merge_first:
        print_warn(
            'You are not on the branch "main". GitHub builds the app only from a tag whose commit is in main '
            '("compile-main" in github_actions), so merge the release into main before you upload the tag.'
        )
    if not confirm("Nothing is uploaded. Continue?"):
        finish_tool("CANCELLED")
        print_info("Nothing was changed.")
        return
    _commit_and_tag(root, changes, texts)
    print_success(f"{tag} is ready.")
    _show_next_steps(s, tag, entry.notes, merge_first)


def next_version(current: str, request: str) -> str:
    """The version for "patch", "minor", "major" or an exact one such as 1.2.0."""
    request = request.strip()
    request = request[1:] if request[:1] in ("v", "V") else request
    if request in ("patch", "minor", "major"):
        if not VERSION.fullmatch(current):
            raise SetupError(f'app_version is not a version like 1.2.0, so "{request}" cannot raise it.')
        major, minor, patch = [int(part) for part in (current + ".0").split(".")[:3]]
        return {
            "patch": f"{major}.{minor}.{patch + 1}",
            "minor": f"{major}.{minor + 1}.0",
            "major": f"{major + 1}.0.0",
        }[request]
    if not VERSION.fullmatch(request):
        raise SetupError(f'"{request}" is not patch, minor, major or a version like 1.2.0.')
    if version_key(request) < version_key(current):
        raise SetupError(f"{request} is older than the current app_version {current}.")
    return request


def find_entry(changelog: str, version: str) -> Optional[Entry]:
    """The newest section, if it is "## unreleased" or already names version and has notes; else None."""
    # Blanked, not removed: the template's example entry is a comment, and positions must stay valid.
    visible = re.sub(r"<!--.*?-->", lambda match: " " * len(match.group()), changelog, flags=re.DOTALL)
    newest = re.search(r"^## +([^\r\n]*)", visible, flags=re.MULTILINE)
    if newest is None:
        return None
    if not re.fullmatch(rf"(?:v?{re.escape(version)}(?: - .*)?|unreleased) *", newest.group(1), flags=re.IGNORECASE):
        return None
    following = re.compile(r"^## ", flags=re.MULTILINE).search(visible, newest.end())
    end = following.start() if following else len(changelog)
    if not visible[newest.end() : end].strip():
        return None
    notes = changelog[newest.end() : end].strip().replace("\r\n", "\n")
    return Entry(newest.start(), newest.end(), notes)


def cite_version(citation: str, version: str, date: str) -> str:
    """The text of a CITATION.cff with the version and date of the release, where it names them.

    Only the app's own ``version`` and ``date-released`` count, not the indented ones of references.
    """
    for key, value in (("version", version), ("date-released", date)):
        citation = re.sub(
            rf"""^({key}:)(?:[ \t]*(?:"[^"\r\n]*"|'[^'\r\n]*'|[^\s"'#][^\s#]*))?(?=[ \t]*(?:#[^\r\n]*)?\r?$)""",
            rf'\g<1> "{value}"',
            citation,
            flags=re.MULTILINE,
        )
    return citation


def release_page(repository: str, tag: str, body: str) -> str:
    """The address of GitHub's new release form, filled in; without the text when it is too long."""
    base = f"https://github.com/{repository}/releases/new?tag={quote(tag)}&title={quote(tag)}"
    filled = f"{base}&body={quote(body)}"
    return filled if len(filled) <= URL_LIMIT else base


# --- Private helpers ---


def _run_git(root: Path, *arguments: str) -> TextCompletedProcess:
    git = shutil.which("git")
    if git is None:
        raise SetupError(
            git_missing(
                "the commit and tag of the release",
                "Then try again in a new window, or release on GitHub by hand (code/pyapp/MANUAL.md: Release your app).",
            )
        )
    # Fixed Git commands in the project's own repository.
    return subprocess.run(  # noqa: S603
        [git, "-C", str(root), *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def _git(root: Path, *arguments: str) -> str:
    completed = _run_git(root, *arguments)
    if completed.returncode != 0:
        details = (completed.stderr.strip() or completed.stdout.strip())[-2000:]
        raise SetupError(f"git {arguments[0]} failed:\n{details}")
    return completed.stdout.rstrip()


def _require_releasable(root: Path) -> None:
    """Refuse the template itself, a folder without commits, and changes the release would miss."""
    if _run_git(root, "rev-parse", "--verify", "HEAD").returncode != 0:
        raise SetupError("The project has no Git commit yet. Commit it and push it to GitHub first.")
    if is_template_repository(str(root)):
        raise SetupError(
            "This repository is PyApp-Template or a Git worktree, not an app's own repository. "
            "The template is released with code/pyapp/DONT_CHANGE/pyapp_tools/maintain/release.bat."
        )
    # The changelog may be unfinished: its entry is part of the release commit.
    changes = [line for line in _git(root, "status", "--porcelain").splitlines() if line[3:] != CHANGELOG]
    if changes:
        more = [f"... and {len(changes) - COMMITS_SHOWN} more"] if len(changes) > COMMITS_SHOWN else []
        raise SetupError(
            "These changes are not committed, so the release would not contain them:\n  "
            + "\n  ".join(changes[:COMMITS_SHOWN] + more)
            + "\nCommit them, or add files that do not belong to the app to .gitignore."
        )


def _ask_version(root: Path, current: str) -> str:
    """Ask for the version; Enter takes the current one while it has no tag, else the next patch."""
    if not VERSION.fullmatch(current):
        suggestion = "1.0.0"
    elif _git(root, "tag", "--list", "v" + current):
        suggestion = next_version(current, "patch")
    else:
        suggestion = current
    print_info(f"Current version: {current or 'none'}")
    return ask(f"New version, or patch, minor, major (Enter = {suggestion}):").strip() or suggestion


def _missing_entry(root: Path, version: str) -> str:
    """What to write into the changelog, with the commits since the last tag as a reminder."""
    described = _run_git(root, "describe", "--tags", "--abbrev=0")
    last = described.stdout.strip() if described.returncode == 0 else ""
    commits = _git(root, "log", "--format=%s", f"-{COMMITS_SHOWN}", *([f"{last}..HEAD"] if last else []))
    message = (
        f'{CHANGELOG} has no entry for {version}. Add "## unreleased" above the older entries, with short bullets '
        "about what users will notice, and run release-app again."
    )
    if commits:
        since = f"Commits since {last}" if last else "Latest commits"
        message += f"\n{since}:\n  " + "\n  ".join(commits.splitlines())
    return message


def _commit_and_tag(root: Path, changes: Dict[str, str], texts: Dict[str, str]) -> None:
    """Write the settings and texts, commit only them and tag the commit; put the files back if that fails."""
    version = changes["app_version"]
    files = [root / name for name in texts]
    before = {path: path.read_bytes() for path in (*files, Path(paths.DEV_SETTINGS_PATH))}
    try:
        edit_settings(changes)
        for path, text in zip(files, texts.values()):
            _overwrite(path, text.encode("utf-8"))
        # Nothing to commit when version and date were already written by hand.
        if _git(root, "status", "--porcelain", "--", *texts, SETTINGS_FILE):
            _git(root, "add", "--", CHANGELOG)  # a new changelog is not tracked yet
            _git(root, "commit", "-m", f"Release {version}", "--", *texts, SETTINGS_FILE)
    except BaseException:
        for path, content in before.items():
            _overwrite(path, content)
        raise
    _git(root, "tag", "v" + version)


def _overwrite(path: Path, content: bytes) -> None:
    """Replace the content of an existing file; Windows refuses "wb" for files hidden by hide_root_items."""
    with path.open("r+b") as file:
        file.write(content)
        file.truncate()


def _must_merge_first(root: Path, s: Union[ModuleType, SimpleNamespace]) -> bool:
    """Whether the build workflow would refuse a tag on the current branch: it only accepts commits in main."""
    if "compile-main" not in (getattr(s, "github_actions", None) or ()):
        return False
    return _git(root, "rev-parse", "--abbrev-ref", "HEAD") != "main"


def _show_next_steps(s: Union[ModuleType, SimpleNamespace], tag: str, notes: str, merge_first: bool = False) -> None:
    target, where = issue_target(s)
    repository = where if target == "github" else ""
    if not target:
        print_warn(
            "No GitHub repository found: set github_repository, or downloaded copies cannot find newer releases."
        )
    print_heading("Next: publish it")
    if merge_first:
        print("  1. Upload the commit:  git push origin HEAD")
        print("     Merge it into main with a merge commit. Squash and rebase make new commits without the tag.")
        print(f"     Then upload the tag:  git push origin {tag}")
    else:
        print(f"  1. Upload the commit and the tag:  git push origin HEAD {tag}")
    if any(str(name).startswith("compile") for name in getattr(s, "github_actions", None) or ()):
        print("  2. GitHub builds the app and creates the release. Replace its text with the changes above:")
        print(f"     https://github.com/{repository or 'OWNER/NAME'}/releases")
        return
    body = f"{notes}\n\n{UPDATE_STEPS}"
    print('  2. Publish the release on GitHub. It adds "Source code (zip)", the committed files, by itself.')
    print_heading("Release text")
    print(body)
    print()
    if not repository:
        print_info("On GitHub: Releases > Draft a new release, choose the tag and paste the text.")
        return
    print_info("Push first: publishing without the pushed tag would release GitHub's older state.")
    if confirm("Pushed? Open GitHub's release form with this text?"):
        os.startfile(release_page(repository, tag, body))  # noqa: S606 - a https://github.com address
