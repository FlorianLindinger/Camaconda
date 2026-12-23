"""Create the project files that a download of only DONT_CHANGE lacks; existing files are kept.

Run by "Create missing project files.cmd" in DONT_CHANGE, after that file has moved DONT_CHANGE into
code/pyapp. The files come from data/project_files, a copy of the template's files outside
DONT_CHANGE (pyapp_tools/maintain/update_project_files.bat keeps it up to date). The icons (.ico)
are built from icon.png instead. With Git installed, it also asks Git whether the project's
.gitignore files would keep any of these files out of a commit.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Dict, Iterable, List, NamedTuple, Optional

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.console_tools import print_heading, print_info, print_success, print_warn
from pyapp.DONT_CHANGE.scripts.errors import SetupError

if TYPE_CHECKING:
    _GitResult = subprocess.CompletedProcess[bytes]
else:
    # CompletedProcess became subscriptable in Python 3.9.
    _GitResult = subprocess.CompletedProcess

PROJECT_FILES = Path(paths.DATA_DIR) / "project_files"
PROJECT_ROOT = Path(paths.BACKEND_DIR).parents[1]  # the folder that contains code/
# The .cmd creates developer_settings.py itself (the bootstrap needs it) and names it here.
CREATED_BY_BATCH_VARIABLE = "PYAPP_PROJECT_FILES_CREATED"
ICON_FILES = (
    paths.ICON_PATH,
    paths.SETTINGS_ICON_PATH,
    paths.STOP_ICON_PATH,
    paths.LOG_ICON_PATH,
    paths.SUCCESS_ICON_PATH,
    paths.FAILURE_ICON_PATH,
    paths.CRASH_LOG_ICON_PATH,
    paths.OPEN_CODE_ICON_PATH,
    paths.FOLDER_ICON_PATH,
    paths.HELP_ICON_PATH,
)

# Line-based rule files: an existing one is compared rule by rule, as missing rules matter (for
# example "*.cmd text eol=crlf", without which Git can break the batch files).
RULE_FILES = (".gitignore", ".gitattributes")
# Files below code/pyapp/generated that the template keeps in Git although the folder is ignored.
KEPT_IN_GIT = (
    "code/pyapp/generated/uv.lock",
    "code/pyapp/generated/.python-version",
    "code/pyapp/generated/auto_generated_icons.json",
)

# The template's checker settings apply to everything in code/, so they would override an existing
# app's own settings in the project folder.
TOOL_SETTINGS = "code/pyproject.toml"
# The build settings, and the file launchers before 1.2.0 had them in. It is used as long as it exists, so
# settings in a new file beside it would have no effect.
BUILD_SETTINGS = "code/pyapp/compilation/modifiable_presets.json"
OLD_BUILD_SETTINGS = "code/pyapp/compilation/settings.json"
ISSUE_SHORTCUTS = "code/pyapp/bugs_and_feature_requests/"
OLD_ISSUE_SHORTCUTS = "code/pyapp/report/"
# An app with its own license file gets neither: LICENSE would add a placeholder beside it, and the
# LICENSE.md of older launchers holds the notices too.
LICENSE_FILES = ("LICENSE", "THIRD_PARTY_NOTICES.md")
OWN_TOOL_SETTINGS = ("pyproject.toml", "ruff.toml", ".ruff.toml", "pyrefly.toml")

fail_message = "Creating the project files failed: {e}"


class CreatedFiles(NamedTuple):
    created: List[str]  # paths relative to the project folder, e.g. "code/main.py"
    skipped: List[str]  # already there, left unchanged; TOOL_SETTINGS also for the app's own settings
    missing_rules: Dict[str, List[str]]  # skipped rule files: template rules they lack


class IgnoredFile(NamedTuple):
    name: str  # relative to the project folder
    rule: str  # where Git found the rule that ignores it, e.g. ".gitignore:12: *.lock"


def create_missing_files(source: Path, root: Path) -> CreatedFiles:
    """Copy each file below `source` to the same place below `root`, unless it exists there.

    TOOL_SETTINGS is also skipped when `root` has its own (OWN_TOOL_SETTINGS), and BUILD_SETTINGS
    when `root` has OLD_BUILD_SETTINGS, and LICENSE_FILES when `root` has any license file.

    Parameters
    ----------
    source
        The folder with the project files (data/project_files).
    root
        The project folder; existing files and folders in it are never replaced.

    Returns
    -------
    CreatedFiles
        Names sorted the same way on every OS; for skipped .gitignore and .gitattributes files
        also the template's rules they lack.
    """
    own_tool_settings = any((root / name).exists() for name in OWN_TOOL_SETTINGS)
    own_license = _has_license(root)  # before LICENSE is created
    created: List[str] = []
    skipped: List[str] = []
    lacking: Dict[str, List[str]] = {}
    files = (path for path in source.rglob("*") if path.is_file() and "__pycache__" not in path.parts)
    for name in sorted((path.relative_to(source).as_posix() for path in files), key=str.casefold):
        path, target = source / name, root / name
        # A launcher update leaves the original shortcuts in place. Do not duplicate them on repair.
        if name.startswith(ISSUE_SHORTCUTS) and (root / OLD_ISSUE_SHORTCUTS / path.name).is_file():
            skipped.append(name)
            continue
        if target.exists():
            skipped.append(name)
            if path.name in RULE_FILES and target.is_file():
                rules = missing_rules(path, target)
                if rules:
                    lacking[name] = rules
            continue
        if (
            (name == TOOL_SETTINGS and own_tool_settings)
            or (name == BUILD_SETTINGS and (root / OLD_BUILD_SETTINGS).is_file())
            or (name in LICENSE_FILES and own_license)
        ):
            skipped.append(name)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        with path.open("rb") as original, target.open("xb") as copy:  # "x": never overwrite
            shutil.copyfileobj(original, copy)
        created.append(name)
    return CreatedFiles(created, skipped, lacking)


def missing_rules(template: Path, existing: Path) -> List[str]:
    """The rules of the `template` rule file that `existing` lacks, in the template's order.

    Only presence is compared, not order; ignored_by_git checks what .gitignore rules actually do.
    """
    present = set(_rules(existing))
    return [rule for rule in _rules(template) if rule not in present]


def ignored_by_git(root: Path, names: Iterable[str]) -> Optional[List[IgnoredFile]]:
    """The files of `names` that Git would ignore in `root`; None without a working Git.

    Parameters
    ----------
    root
        The project folder. Outside a Git repository, its .gitignore files are checked in a
        temporary repository.
    names
        Paths relative to `root`, with "/"; they need not exist.

    Notes
    -----
    Git evaluates the rules itself, so rule order, "!" exceptions, rules the developer added,
    .git/info/exclude and the global core.excludesFile all count.
    """
    git = shutil.which("git")
    names = list(names)
    if git is None or not names:
        return None if git is None else []
    if _git(git, root, ["rev-parse", "--is-inside-work-tree"]).returncode == 0:
        return _check_ignore(git, root, names)
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        if _git(git, work, ["init", "-q"]).returncode != 0:
            return None
        for rule_file in _gitignores_for(root, names):
            target = work / rule_file.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(rule_file, target)
        return _check_ignore(git, work, names)


def main() -> None:
    """Create the missing project files and list what was created and what was skipped."""
    if not PROJECT_FILES.is_dir():
        raise SetupError(f"{PROJECT_FILES} is missing. Download the launcher again, it is part of DONT_CHANGE.")
    result = create_missing_files(PROJECT_FILES, PROJECT_ROOT)
    by_batch = [name for name in os.environ.get(CREATED_BY_BATCH_VARIABLE, "").split("|") if name]
    created = by_batch + result.created
    skipped = [name for name in result.skipped if name not in by_batch]
    print_heading("Project files")
    print_info(f"Project folder: {PROJECT_ROOT}")
    for name in created:
        print(f"  created  {name}")
    for name in skipped:
        rules = result.missing_rules.get(name)
        if rules:
            print_warn(f"Kept {name}, but it lacks {len(rules)} rule(s) of the template. Add them unless on purpose:")
            for rule in rules:
                print(f"           {rule}")
        elif Path(name).name in RULE_FILES:
            print(f"  kept     {name} (it has every rule of the template)")
        elif name == TOOL_SETTINGS and not (PROJECT_ROOT / name).exists():
            print_info(f"Skipped {name}: the project folder has its own checker settings.")
        elif name == BUILD_SETTINGS and not (PROJECT_ROOT / name).exists():
            print_info(f"Kept {OLD_BUILD_SETTINGS} as the build settings.")
        elif name in LICENSE_FILES and not (PROJECT_ROOT / name).exists():
            print_info(f"Skipped {name}: the project folder has its own license file.")
        else:
            print_warn(f"Skipped {name}: it already exists and was left unchanged.")
    print_success(f"{len(created)} created, {len(skipped)} skipped.")
    _report_ignored(result.created + result.skipped)
    # The copy has no .ico files (most of the size): build them from icon.png, as
    # "regenerate icons.cmd" does. It asks before replacing an existing .ico it did not make.
    missing_icons = [name for name in ICON_FILES if not Path(name).is_file()]
    if missing_icons:
        from pyapp.DONT_CHANGE.scripts.actions import gen_icons

        print_heading("Icons")
        try:
            gen_icons.main()
        except SetupError as error:
            # Everything else works without them; the shortcuts show a plain Windows icon.
            print_warn(str(error))
    from pyapp.DONT_CHANGE.scripts.config import settings
    from pyapp.DONT_CHANGE.scripts.hidden_caches import apply_root_visibility

    apply_root_visibility(settings().hide_root_items)
    if created or missing_icons:
        print_info("Next: run Setup (the Setup file in the project folder).")


# --- Private helpers ---


def _has_license(root: Path) -> bool:
    return any(path.is_file() for path in root.glob("LICEN[CS]E*"))


def _report_ignored(project_files: List[str]) -> None:
    """Warn about files that belong in Git but that the project's ignore rules leave out."""
    icons = [Path(name).relative_to(PROJECT_ROOT).as_posix() for name in ICON_FILES]
    ignored = ignored_by_git(PROJECT_ROOT, [*project_files, *icons, *KEPT_IN_GIT])
    if ignored is None:
        print_info("Git was not found, so whether .gitignore leaves out project files was not checked.")
    elif ignored:
        print_warn(f"Git would ignore {len(ignored)} file(s) that belong in Git, so commits would lack them:")
        for item in ignored:
            print(f"           {item.name}  (by {item.rule})")


def _git(git: str, folder: Path, arguments: List[str], data: bytes = b"") -> _GitResult:
    # Fixed read-only Git commands (and "init" in a temporary folder).
    return subprocess.run(  # noqa: S603
        [git, "-C", str(folder), *arguments], input=data, capture_output=True, timeout=60, check=False
    )


def _check_ignore(git: str, folder: Path, names: List[str]) -> Optional[List[IgnoredFile]]:
    """`git check-ignore -v`: one record per path that matches a rule, "!" rules included."""
    data = "\0".join(names).encode("utf-8") + b"\0"
    completed = _git(git, folder, ["check-ignore", "--no-index", "-v", "-z", "--stdin"], data)
    if completed.returncode not in (0, 1):  # 1: no path matched
        return None
    fields = completed.stdout.decode("utf-8", "replace").split("\0")
    records = [fields[index : index + 4] for index in range(0, len(fields) - 3, 4)]
    return [
        IgnoredFile(name, f"{source}:{line}: {pattern}")
        for source, line, pattern, name in records
        if not pattern.startswith("!")  # an exception matched: the file is kept
    ]


def _gitignores_for(root: Path, names: List[str]) -> List[Path]:
    """The .gitignore files in `root` and in the folders of `names` (the ones that apply to them)."""
    folders = {root}
    for name in names:
        folders.update(root / parent for parent in Path(name).parents)
    return sorted(folder / ".gitignore" for folder in folders if (folder / ".gitignore").is_file())


def _rules(path: Path) -> List[str]:
    """The rule lines of a .gitignore or .gitattributes file: no comments, blank lines or extra spaces."""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return [" ".join(line.split()) for line in lines if line.strip() and not line.lstrip().startswith("#")]
