"""Where builds go (compilation/output), and what happens when a build already exists."""

from __future__ import annotations

import shutil
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.console_tools import (
    ANSI_CAUTION,
    ask,
    finish_tool,
    print_choices,
    print_error,
    print_fields,
    print_heading,
    print_info,
    print_success,
)
from pyapp.DONT_CHANGE.scripts.dev_tools.common import confirm
from pyapp.DONT_CHANGE.scripts.dev_tools.compiling import compile_presets
from pyapp.DONT_CHANGE.scripts.errors import SetupError
from pyapp.DONT_CHANGE.scripts.standalone.file_tools import FileLock, atomic_json

# The builds (ignored by Git): output/<preset> for Windows, output/linux/<preset>, output/github-windows/<group>/<mode>.
OUTPUT = compile_presets.FOLDER / "output"
# Folders in OUTPUT that hold more than one build ("windows" did in earlier versions). A preset may have such a
# name, and a rebuild deletes the preset's folder.
SHARED_FOLDERS = ("linux", "github-windows", "windows", "preset-test")
MARKER = ".pyapp-compilation"
REBUILD_POLICY = Path(paths.GENERATED_DIR) / "compilation-rebuild.json"
REBUILD_ACTIONS = ("prompt", "replace", "number", "cancel")
REBUILD_LABELS = {"prompt": "Ask each time", "replace": "Replace", "number": "Add a number"}


def output_folder(
    build: compile_presets.BuildOptions,
    platform: str = "windows",
    keep: bool = False,
    *,
    github_group: Optional[str] = None,
) -> Path:
    """Choose the output path for the preset, build mode and console variant."""
    if github_group is not None:
        directory = OUTPUT / "github-windows" / github_group
        name = build.mode
    else:
        directory = OUTPUT if platform == "windows" else OUTPUT / platform
        definition = compile_presets.all_presets().get(build.preset, {})
        name = build.preset
        if definition.get("mode", build.mode) != build.mode:
            name += "-" + build.mode
        if platform == "windows" and definition.get("variant", build.variant) != build.variant:
            name += "-" + build.variant
        if directory == OUTPUT and name.casefold() in SHARED_FOLDERS:
            name += "-build"
    if keep:
        name += "-" + time.strftime("%Y-%m-%d_%H-%M-%S")
    return directory / name


def select_build_output(
    build: compile_presets.BuildOptions,
    action: str,
    *,
    platform: str = "windows",
    keep: bool = False,
    dry_run: bool = False,
    github_group: Optional[str] = None,
) -> Optional[Tuple[Path, bool]]:
    """Choose a destination and whether an existing folder may be replaced."""
    target = output_folder(build, platform, keep, github_group=github_group)
    if dry_run:
        # A preview never prompts, and shows the configured destination if the choice is still pending.
        if action == "prompt" and target.exists() and not keep:
            action = _rebuild_rule(build.preset)
        return (
            _numbered_output(target) if target.exists() and (keep or action == "number") else target,
            action == "replace" and not keep and target.exists(),
        )
    _check_output(target)
    if not target.exists():
        return target, False
    if keep:
        return _numbered_output(target), False
    if action == "prompt":
        action = _rebuild_rule(build.preset)
        if action == "prompt":
            action = _ask_rebuild_action(build.preset, target)
    if action == "cancel":
        finish_tool("CANCELLED")
        print_info(f"Build cancelled. Existing output kept at {target}")
        return None
    if action == "number":
        return _numbered_output(target), False
    return target, True


def cmd_compilation_rebuild(_arguments: List[str]) -> None:
    """Choose whether to ask, replace, or keep both when rebuilding a preset."""
    rules = _read_rebuild_rules()
    presets = list(compile_presets.all_presets())
    print_heading("When a build already exists")
    print_info("These local defaults apply only when the selected preset's output folder already exists.")
    print_choices(
        f"{preset:<22} {REBUILD_LABELS.get(str(rules.get(preset)), REBUILD_LABELS['prompt'])}" for preset in presets
    )
    choice = _numbered_choice("Choose a preset (Enter = back):", len(presets))
    if choice is None:
        return
    preset = presets[choice - 1]
    print_heading(f"When a {preset} build already exists")
    print_choices(REBUILD_LABELS.values())
    choice = _numbered_choice("Choose a default (Enter = cancel):", len(REBUILD_LABELS))
    if choice is not None:
        action = tuple(REBUILD_LABELS)[choice - 1]
        _save_rebuild_rule(preset, action)
        print_success(f"{preset}: {REBUILD_LABELS[action]}.")


def reserve_output(target: Path, *, replace: bool = True) -> None:
    """Prepare a fresh build directory, replacing it only when requested."""
    _check_output(target)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / MARKER).write_text("PyApp compilation output\n", encoding="utf-8")
    if replace and target.exists():
        shutil.rmtree(target)
    try:
        target.mkdir(parents=True)
    except FileExistsError as error:
        raise SetupError(f"Build output already exists: {target}. Choose a new number and retry.") from error


def built_programs(target: Path) -> List[Path]:
    """The .exe files at the root of a Windows build, outside the compiler work folders."""
    return sorted(path for path in target.glob("*.exe") if path.is_file())


def cmd_clean_compilation(_arguments: List[str]) -> None:
    """Review the output folder and confirm deletion of builds. Keeps compiler caches."""
    target = _resolved_output()
    if not target.exists():
        print_info("No compilation output to remove.")
        finish_tool("CANCELLED")
        return
    if not (target / MARKER).is_file():
        raise SetupError(f"Refusing to delete unowned output: {target}")
    print_heading("Delete all compilation output?", style=ANSI_CAUTION)
    print_fields([("Folder", target)])
    print_info("This permanently removes all builds in this folder. Compiler caches are kept.")
    try:
        confirmed = confirm("Delete this folder?")
    except EOFError:
        confirmed = False
    if not confirmed:
        print_info("No compilation output was removed.")
        finish_tool("CANCELLED")
        return
    if _resolved_output() != target or not (target / MARKER).is_file():
        raise SetupError(f"Compilation output changed before deletion: {target}")
    size = sum(path.stat().st_size for path in target.rglob("*") if path.is_file())
    shutil.rmtree(target)
    print_success(f"Removed the compilation output ({size / 1_000_000:.0f} MB): {target}")
    finish_tool("DONE")


# --- Private helpers ---


def _read_rebuild_rules() -> Dict[str, object]:
    return compile_presets.read_object(REBUILD_POLICY) if REBUILD_POLICY.is_file() else {}


def _rebuild_rule(preset: str) -> str:
    action = _read_rebuild_rules().get(preset)
    return action if isinstance(action, str) and action in REBUILD_LABELS else "prompt"


def _save_rebuild_rule(preset: str, action: str) -> None:
    with FileLock(REBUILD_POLICY.with_suffix(".lock")):
        rules = _read_rebuild_rules()
        if action == "prompt":
            rules.pop(preset, None)
        else:
            rules[preset] = action
        atomic_json(REBUILD_POLICY, rules)


def _numbered_choice(question: str, count: int) -> Optional[int]:
    while True:
        try:
            answer = ask(question).strip().lower()
        except EOFError:
            return None
        if answer in ("", "b", "q"):
            return None
        if answer.isascii() and answer.isdecimal() and len(answer) <= len(str(count)):
            choice = int(answer)
            if 1 <= choice <= count:
                return choice
        print_error(f"Choose a number from 1 to {count}, or press Enter to go back.")


def _ask_rebuild_action(preset: str, target: Path) -> str:
    print_heading("A build already exists", style=ANSI_CAUTION)
    print_fields([("Preset", preset), ("Folder", target)])
    print_choices(
        (
            "Replace this build",
            "Keep it and add a number",
            "Cancel",
            "Always replace for this preset",
            "Always add a number for this preset",
        ),
        style=ANSI_CAUTION,
    )
    choice = _numbered_choice("Choose an action (Enter = cancel):", 5)
    if choice in (None, 3):
        return "cancel"
    action = "replace" if choice in (1, 4) else "number"
    if choice in (4, 5):
        _save_rebuild_rule(preset, action)
    return action


def _numbered_output(target: Path) -> Path:
    number = 2
    while True:
        candidate = target.with_name(f"{target.name}-{number}")
        if not candidate.exists() and not candidate.is_symlink():
            return candidate
        number += 1


def _check_output(target: Path) -> None:
    root = _resolved_output()
    if root not in target.resolve().parents:
        raise SetupError(f"Compilation build folder resolves outside {root}: {target}")
    if OUTPUT.exists() and not (OUTPUT / MARKER).is_file():
        raise SetupError(
            f"PyApp stopped before building because this output folder is missing the {MARKER} marker:\n"
            f"  {root}\n"
            "To keep the existing files, rename the folder. "
            "Then retry the build. PyApp will create a fresh output folder.\n"
            "This is a one-time step unless the marker goes missing again."
        )


def _resolved_output() -> Path:
    """Resolve the output folder before creating or removing build files."""
    target = OUTPUT.resolve()
    expected = Path(paths.BACKEND_DIR).resolve() / "compilation" / "output"
    if target != expected or OUTPUT.is_symlink():
        raise SetupError(f"Compilation output resolves outside {expected}.")
    return target
