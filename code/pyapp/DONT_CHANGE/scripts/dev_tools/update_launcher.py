"""Dev tool update-launcher: replace code/pyapp/DONT_CHANGE with a newer PyApp-Template release.

It first shows what changes (versions, changelog, new and removed settings, files) and asks. The
folder is swapped by scripts/standalone/launcher_swap.py after this tool's window has closed,
because that window's batch file is inside DONT_CHANGE. The
previous version stays in generated/backups.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from http.client import HTTPException
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Set

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.console_tools import (
    finish_tool,
    print_fields,
    print_heading,
    print_info,
    print_success,
    print_warn,
)
from pyapp.DONT_CHANGE.scripts.dev_tools.common import confirm
from pyapp.DONT_CHANGE.scripts.errors import SetupError
from pyapp.DONT_CHANGE.scripts.github.update_check import fetch_latest, version_key
from pyapp.DONT_CHANGE.scripts.standalone.launcher_swap import UpdateTransaction, file_hashes, fingerprint

# Inside generated/ (ignored by Git) and on the same drive as DONT_CHANGE, so the swap only renames.
# Short names: every launcher file is copied below them, and check_path_lengths counts those paths.
UPDATE_DIR = Path(paths.GENERATED_DIR) / "update"
BACKUP_DIR = Path(paths.GENERATED_DIR) / "backups"
DOWNLOAD_TIMEOUT_SECONDS = 60
SHOWN = 15


class Changes(NamedTuple):
    added: List[str]
    removed: List[str]
    changed: List[str]


def cmd_update_launcher(arguments: List[str]) -> None:
    """Update the launcher (DONT_CHANGE) to the newest release; shows the changes and asks first."""
    parser = argparse.ArgumentParser(prog="update-launcher", description=cmd_update_launcher.__doc__)
    parser.add_argument("--zip", help="a downloaded release .zip instead of the newest GitHub release")
    parser.add_argument("--allow-major", action="store_true", help="also update to a new major version")
    parser.add_argument("--check", action="store_true", help="only show what would change")
    options = parser.parse_args(arguments)
    print_heading("Update the launcher")
    UPDATE_DIR.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(dir=UPDATE_DIR, prefix=""))
    handed_off = False
    try:
        archive = Path(options.zip) if options.zip else _download_latest(stage / "release.zip")
        launcher = extract_launcher(archive, stage / "new")
        current, new = paths.LAUNCHER_VERSION, launcher_version(launcher)
        print_fields([("Installed", current), ("New", new), ("Source", archive)])
        problem = update_problem(current, new, options.allow_major)
        if problem:
            if not version_key(new) or version_key(new) > version_key(current):
                finish_tool("CHECK OUTPUT")
            print_info(problem)
            return
        old = Path(paths.DONT_CHANGE_DIR)
        before, after = file_hashes(old), file_hashes(launcher)
        _show_changes(old, launcher, current, compare_hashes(before, after))
        if not options.check:
            _refuse_while_running()
        if options.check or not confirm(f"\nReplace DONT_CHANGE {current} with {new}?"):
            if not options.check:
                finish_tool("CANCELLED")
            print_info("Nothing was changed.")
            return
        if not options.zip:
            archive.unlink()
        transaction = UpdateTransaction(
            old, launcher, backup_folder(), current, new, fingerprint(before), fingerprint(after)
        )
        _start_swap(transaction)
        handed_off = True
        finish_tool("INPUT REQUIRED")
    finally:
        if not handed_off:
            shutil.rmtree(stage, ignore_errors=True)


def backup_folder(when: Optional[float] = None) -> Path:
    """Where the replaced launcher is kept, e.g. generated/backups/261207022207."""
    return BACKUP_DIR / time.strftime("%y%m%d%H%M%S", time.localtime(when))


def launcher_version(launcher: Path) -> str:
    """LAUNCHER_VERSION of the launcher folder `launcher`, read without importing it."""
    text = (launcher / "pyapp_settings.py").read_text(encoding="utf-8")
    match = re.search(r'(?m)^LAUNCHER_VERSION = "([^"]+)"', text)
    if not match:
        raise SetupError(f"{launcher}: no LAUNCHER_VERSION in pyapp_settings.py.")
    return match.group(1)


def update_problem(current: str, new: str, allow_major: bool) -> str:
    """Why `new` must not replace `current`; "" when the update may go ahead."""
    if not version_key(new):
        return f"{new!r} is not a version number; nothing was changed."
    if version_key(new) <= version_key(current):
        return f"The launcher is up to date ({current}); nothing was changed."
    if version_key(new)[0] > (version_key(current) or (0,))[0] and not allow_major:
        return (
            f"{new} is a new major version: it may need extra steps (see its CHANGELOG.md). "
            "Read them, then run update-launcher --allow-major."
        )
    return ""


def extract_launcher(archive: Path, target: Path) -> Path:
    """Unpack only the DONT_CHANGE folder of a release or repository archive into `target`.

    The archive's own folders above DONT_CHANGE are left out, so its files get no longer paths
    than they have in the project. Members that would land outside `target` are refused.
    """
    try:
        with zipfile.ZipFile(archive) as bundle:
            names = bundle.namelist()
            for name in names:
                parts = Path(name).parts
                if Path(name).is_absolute() or ".." in parts or (parts and ":" in parts[0]):
                    raise SetupError(f"Unsafe path in {archive.name}: {name}")
            # The outermost DONT_CHANGE folder with a pyapp_settings.py (tests may hold deeper ones).
            prefixes = [
                name[: -len("pyapp_settings.py")] for name in names if name.endswith("DONT_CHANGE/pyapp_settings.py")
            ]
            if not prefixes:
                raise SetupError("The archive has no DONT_CHANGE folder with pyapp_settings.py.")
            prefix = min(prefixes, key=lambda name: name.count("/"))
            for name in names:
                if name.startswith(prefix) and not name.endswith("/"):
                    destination = target.joinpath(*name[len(prefix) :].split("/"))
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_bytes(bundle.read(name))
    except (OSError, zipfile.BadZipFile) as error:
        raise SetupError(f"Cannot read {archive}: {error}") from error
    return target


def file_changes(old: Path, new: Path) -> Changes:
    """Files added, removed and changed from `old` to `new`, as relative paths."""
    return compare_hashes(file_hashes(old), file_hashes(new))


def compare_hashes(before: Dict[str, str], after: Dict[str, str]) -> Changes:
    return Changes(
        added=sorted(set(after) - set(before)),
        removed=sorted(set(before) - set(after)),
        changed=sorted(name for name in set(before) & set(after) if before[name] != after[name]),
    )


def setting_names(defaults: Path) -> Set[str]:
    """The settings a developer_settings_default.py defines: its top-level assignments."""
    try:
        tree = ast.parse(defaults.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return set()
    names: Set[str] = set()
    for node in tree.body:
        targets = (
            node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        )
        names.update(target.id for target in targets if isinstance(target, ast.Name))
    return names


def changelog_since(changelog: Path, current: str) -> List[str]:
    """The lines of the CHANGELOG.md sections for versions newer than `current`."""
    try:
        lines = changelog.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    shown: List[str] = []
    keep = False
    for line in lines:
        heading = re.match(r"^## (\S+)", line)
        if heading:
            keep = version_key(heading.group(1)) > version_key(current)
        if keep:
            shown.append(line)
    return shown


# --- Private helpers ---


def _download_latest(target: Path) -> Path:
    latest = fetch_latest(paths.TEMPLATE_REPOSITORY)
    if not latest or not latest.get("zip"):
        raise SetupError(
            f"Cannot find the newest release of {paths.TEMPLATE_REPOSITORY} (offline?). "
            "Download its .zip yourself and run update-launcher --zip PATH."
        )
    print_info(f"Downloading {latest['version']} from {latest['zip']} ...")
    # The release address GitHub's API returned for the template's fixed repository.
    request = urllib.request.Request(latest["zip"], headers={"User-Agent": "PyApp-Template-update"})  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=DOWNLOAD_TIMEOUT_SECONDS) as response:  # noqa: S310
            data = response.read()
    except (OSError, HTTPException) as error:  # HTTPException: the connection ended early
        raise SetupError(f"The download failed, nothing was changed: {error}") from error
    if not latest.get("sha256"):
        print_warn("GitHub reports no checksum for this file, so the download could not be compared with it.")
    elif hashlib.sha256(data).hexdigest() != latest["sha256"]:
        raise SetupError("The downloaded file is damaged (wrong checksum); nothing was changed. Try again.")
    target.write_bytes(data)
    return target


def _refuse_while_running() -> None:
    """A running app keeps files in DONT_CHANGE open (the swap would fail) and loads more of them later."""
    from pyapp.DONT_CHANGE.scripts.runtime_state import ProcessRegistry

    records, _ = ProcessRegistry(paths.PROCESS_REGISTRY_DIR).records()
    if records:
        raise SetupError("The app is running and uses DONT_CHANGE. Close it, then run update-launcher again.")


def _show_changes(old: Path, new: Path, current: str, changes: Changes) -> None:
    notes = changelog_since(new / "CHANGELOG.md", current)
    if notes:
        print_heading("What changed (CHANGELOG.md)")
        print("\n".join(notes[:40]))
        if len(notes) > 40:
            print_info(f"... {len(notes) - 40} more lines in {new / 'CHANGELOG.md'}")
    before = setting_names(old / "data" / "developer_settings_default.py")
    after = setting_names(new / "data" / "developer_settings_default.py")
    print_heading("Developer settings")
    print_fields(
        [
            ("New", ", ".join(sorted(after - before)) or "none (they use their defaults until you add them)"),
            ("Removed", ", ".join(sorted(before - after)) or "none"),
        ]
    )
    print_heading("Files in DONT_CHANGE")
    for label, names in (("Added", changes.added), ("Removed", changes.removed), ("Changed", changes.changed)):
        print(f"  {label}: {len(names)}")
        for name in names[:SHOWN]:
            print(f"    {name}")
        if len(names) > SHOWN:
            print(f"    ... and {len(names) - SHOWN} more")


def _start_swap(transaction: UpdateTransaction) -> None:
    """Start launcher_swap.py outside DONT_CHANGE to replace it with the unpacked new launcher `new`."""
    backup = transaction.backup
    # Relative to code/pyapp, where the helper runs it: cmd.exe would misread a project folder such as "R&D".
    launcher = transaction.current.name
    setup = [os.environ.get("COMSPEC", "cmd.exe"), "/c", f"{launcher}\\B\\run.bat", "setup"]
    # Import the installed helper and its UI before the swap. Neither the working directory
    # nor an open script file may hold DONT_CHANGE in use. Paths are arguments, never Python code.
    start = (
        "import sys; sys.path.insert(0, sys.argv.pop(1)); "
        "from pyapp.DONT_CHANGE.scripts.console_tools import enable_ansi, show_tool_result; "
        "from pyapp.DONT_CHANGE.scripts.standalone.launcher_swap import main; "
        "enable_ansi(); sys.exit(main(status=show_tool_result))"
    )
    subprocess.Popen(  # noqa: S603
        [
            sys.executable,
            "-I",
            "-B",
            "-c",
            start,
            paths.PYTHON_SCRIPTS_DIR,
            str(transaction.current),
            str(transaction.new),
            str(backup),
            str(os.getppid()),
            "--versions",
            transaction.installed,
            transaction.target,
            transaction.current_digest,
            transaction.new_digest,
            *setup,
        ],
        cwd=str(transaction.current.parent),
        creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
        close_fds=True,
    )
    print_success("The new version is ready.")
    print_info(
        "Close this window (and the developer menu, if it is open) to finish: a new window then swaps\n"
        f"DONT_CHANGE and offers to run Setup. The previous version is kept in {backup}."
    )
