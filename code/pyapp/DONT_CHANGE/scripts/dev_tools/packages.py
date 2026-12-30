"""Dev tools for packages: add, remove, clear, upgrade, sync, import/reset, terminal, export."""

from __future__ import annotations

import os
from pathlib import Path
from typing import List

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.console_tools import (
    ANSI_DIM,
    ANSI_GOOD,
    ask,
    finish_tool,
    print_choices,
    print_heading,
    print_info,
    print_success,
    print_warn,
    styled,
)
from pyapp.DONT_CHANGE.scripts.dev_tools.common import (
    COMMIT_HINT,
    ask_package_names,
    confirm,
    normalized,
    prepare,
    requirement_name,
)
from pyapp.DONT_CHANGE.scripts.env.uv import run_uv
from pyapp.DONT_CHANGE.scripts.env.venv import (
    add_packages,
    ensure_lock,
    open_package_terminal,
    refuse_mutation_while_running,
    remove_packages,
    sync,
)
from pyapp.DONT_CHANGE.scripts.errors import SetupError
from pyapp.DONT_CHANGE.scripts.settings.config import (
    all_packages,
    display_path,
    package_entries,
    require_editable_packages,
    requirement_key,
    requirements_file_entries,
    requirements_file_path,
    settings,
)
from pyapp.DONT_CHANGE.scripts.settings.settings_edit import set_list_setting
from pyapp.DONT_CHANGE.scripts.settings.settings_validation import validate


def cmd_add(arguments: List[str]) -> None:
    """Add packages and install them (recorded in developer_settings.py and uv.lock)."""
    s = settings()
    require_editable_packages(s)
    names = arguments or ask_package_names("Package(s) to add, e.g. requests numpy>=2 (Enter = cancel):")
    if not names:
        finish_tool("CANCELLED")
        print_info("Nothing was changed.")
        return
    # Before prepare(), which can already sync the environment.
    refuse_mutation_while_running()
    prepare(s)
    add_packages(names)
    print_success("Added: " + " ".join(names))
    if any("git+" in name for name in names):
        print_info("A package from a Git address needs Git on every PC that installs the app.")
        print_info(
            "Most packages (not those that take their version from Git) also install from a ZIP address, without Git:"
        )
        print_info('"NAME @ https://github.com/OWNER/REPOSITORY/archive/refs/tags/TAG.zip"')
    print_info(COMMIT_HINT)


def cmd_remove(arguments: List[str]) -> None:
    """Remove some declared packages: pick them from a list or pass their names."""
    s = settings()
    require_editable_packages(s)
    names = list(arguments)
    if not names:
        declared = package_entries(s)
        if not declared:
            print_info('"packages" in developer_settings.py is empty.')
            return
        print_heading("Declared packages")
        print_choices(declared)
        chosen = ask("Numbers or names to remove (space separated, Enter = cancel):").replace(",", " ").split()
        for item in chosen:
            if item.isdecimal() and 1 <= int(item) <= len(declared):
                names.append(requirement_name(declared[int(item) - 1]))
            elif item:
                names.append(item)
    if not names:
        finish_tool("CANCELLED")
        print_info("Nothing was changed.")
        return
    # The launcher never writes the requirements file, so uv remove could not take those out for good.
    from_file = {requirement_key(p) for p in requirements_file_entries(s)}
    in_file = [name for name in names if requirement_key(name) in from_file]
    if in_file:
        raise SetupError(
            f'{", ".join(in_file)}: in the requirements_path file, not in "packages". Remove them in that file.'
        )
    # Before prepare(), which can already sync the environment.
    refuse_mutation_while_running()
    prepare(s)
    remove_packages(names)
    print_success("Removed: " + " ".join(names))
    print_info(COMMIT_HINT)


def cmd_upgrade(arguments: List[str]) -> None:
    """Upgrade all (or the named) packages within their declared limits."""
    s = settings()
    # Before prepare(), which can already sync the environment.
    refuse_mutation_while_running()
    prepare(s)
    lock_arguments = ["lock"] + (
        [item for name in arguments for item in ("--upgrade-package", name)] if arguments else ["--upgrade"]
    )
    run_uv(lock_arguments)
    sync(paths.VENV_PYTHON_EXE, exact=True)
    print_success("Packages upgraded. Test the app, then commit code/pyapp/generated/uv.lock.")


def cmd_sync(_arguments: List[str]) -> None:
    """Sync locked packages exactly, then restore installation-specific requirements."""
    s = settings()
    # Before prepare(), which can already sync the environment.
    refuse_mutation_while_running()
    prepare(s)
    ensure_lock(s)
    sync(paths.VENV_PYTHON_EXE, exact=True)
    print_success("Project packages synchronized with uv.lock.")


def find_imports_and_add(*, reset: bool = False) -> None:
    """Show the imports found in the project, let the user review them, then add the chosen ones."""
    from pyapp.DONT_CHANGE.scripts.import_finder import find_requirements

    s = settings()
    require_editable_packages(s)
    requirements, problems = find_requirements()
    for problem in problems:
        print_warn("Could not parse " + problem)
    if reset and problems:
        raise SetupError("Fix the parse errors before resetting packages; imports may be missing from this scan.")
    declared = {requirement_name(r) for r in all_packages(s)}
    from_file = {requirement_name(r) for r in requirements_file_entries(s)}
    candidates = [r for r in requirements if normalized(r.distribution) not in (from_file if reset else declared)]
    if not requirements:
        print_info("No third-party imports found.")
        if reset:
            reset_packages_to_imports([])
        return
    print_heading("Third-party imports")
    width = max(len(r.distribution) for r in requirements)
    for r in requirements:
        state = "declared" if normalized(r.distribution) in declared else r.source
        note = ", optional import" if r.optional else ""
        files = ", ".join(r.files[:3]) + (" ..." if len(r.files) > 3 else "")
        print(
            f"  {r.distribution:<{width}}  "
            + styled(f"import {', '.join(r.imports)}; {state}{note}; in {files}", ANSI_DIM)
        )
    if not candidates:
        print()
        if reset:
            reset_packages_to_imports([])
            return
        print_success("Every imported package is already declared.")
        return
    # An ambiguous name has several candidates; none is checked, so the user picks the right one.
    selected = [not r.optional and r.source != "ambiguous" for r in candidates]
    print_heading("Packages to keep or add" if reset else "Packages to add")
    print_info(
        "installed = found in the environment, ambiguous = one of several installed packages with that name (pick one),"
        " mapping = bundled list, guess = same as the import name (check it!)"
    )
    while True:
        print()
        print_choices(
            f"[{styled('x', ANSI_GOOD) if chosen else ' '}] {r.distribution}  "
            + styled(r.source + (", optional" if r.optional else ""), ANSI_DIM)
            for r, chosen in zip(candidates, selected)
        )
        action = "review the reset" if reset else "add the checked ones"
        answer = ask(f"Enter = {action}, numbers = toggle (e.g. 2 5), n = cancel:").strip().lower()
        if answer in ("n", "no", "q"):
            finish_tool("CANCELLED")
            return
        if not answer:
            break
        for item in answer.replace(",", " ").split():
            if item.isdecimal() and 1 <= int(item) <= len(candidates):
                selected[int(item) - 1] = not selected[int(item) - 1]
    names = [r.distribution for r, chosen in zip(candidates, selected) if chosen]
    if reset:
        reset_packages_to_imports(names)
        return
    if not names:
        finish_tool("CANCELLED")
        return
    refuse_mutation_while_running()
    add_packages(names)
    print_success("Added: " + " ".join(names))
    print_info(COMMIT_HINT)


def cmd_find_imports(_arguments: List[str]) -> None:
    """Scan the code's imports and add the missing packages after review."""
    require_editable_packages(settings())
    prepare()
    find_imports_and_add()


def reset_packages_to_imports(names: List[str]) -> None:
    """Preview a replacement package list, keeping existing constraints, then sync after confirmation."""
    s = settings()
    require_editable_packages(s)
    wanted = {normalized(name) for name in names}
    previous = package_entries(s)
    kept = [entry for entry in previous if requirement_name(entry) in wanted]
    declared = {requirement_name(entry) for entry in kept}
    added = [name for name in names if normalized(name) not in declared]
    removed = [entry for entry in previous if requirement_name(entry) not in wanted]
    print_heading("Reset packages to imports")
    print_info("Keep: " + (", ".join(kept) or "(none)"))
    print_info("Add: " + (", ".join(added) or "(none)"))
    print_info("Remove: " + (", ".join(removed) or "(none)"))
    print_warn("Static imports cannot detect every plugin, command-line tool or dynamic import. Review removals.")
    print_info("The requirements_path file and its packages are kept. Dependencies still needed are kept by uv.")
    if not confirm("Replace packages with this list and sync the environment?"):
        finish_tool("CANCELLED")
        print_info("Nothing was changed.")
        return
    refuse_mutation_while_running()
    set_list_setting("packages", kept + added)
    # Reloaded settings are used by prepare(); reconciling regenerates pyproject.toml and uv.lock.
    prepare()
    sync(paths.VENV_PYTHON_EXE, exact=True)
    print_success("Packages reset to the reviewed imports.")
    print_info(COMMIT_HINT)


def cmd_reset_imports(_arguments: List[str]) -> None:
    """Replace the package list with what the code imports (after review)."""
    # Scan before preparation so declining cannot change the environment.
    validate(settings())
    find_imports_and_add(reset=True)


def cmd_clear_packages(_arguments: List[str]) -> None:
    """Remove every declared package (back to 0) and sync the environment."""
    s = settings()
    require_editable_packages(s)
    validate(s)
    declared = package_entries(s)
    if not declared:
        print_info('"packages" in developer_settings.py is already empty.')
        return
    print_heading("Declared packages")
    print_choices(declared)
    if requirements_file_entries(s):
        print_info("The requirements_path file and its packages are kept.")
    if not confirm(f"Remove all {len(declared)} packages and sync the environment?"):
        finish_tool("CANCELLED")
        print_info("Nothing was changed.")
        return
    refuse_mutation_while_running()
    set_list_setting("packages", [])
    # Reloaded settings are used by prepare(); reconciling regenerates pyproject.toml and uv.lock.
    prepare()
    sync(paths.VENV_PYTHON_EXE, exact=True)
    print_success("All packages removed.")
    print_info(COMMIT_HINT)


def cmd_install_requirements(arguments: List[str]) -> None:
    """Add and install the packages from a requirements.txt (uv add -r)."""
    require_editable_packages(settings())
    if len(arguments) > 1:
        raise SetupError("Pass one requirements file path, quoted if it contains spaces.")
    name = arguments[0] if arguments else ask("Requirements file path (Enter = cancel):").strip().strip('"')
    if not name:
        finish_tool("CANCELLED")
        print_info("Nothing was changed.")
        return
    source = Path(name).expanduser().resolve()
    if not source.is_file():
        raise SetupError(f'Requirements file not found: "{source}".')
    refuse_mutation_while_running()
    prepare()
    # Use the normal uv-add/reconciliation path, including recording resolved requirements in settings.
    add_packages(["-r", str(source)])
    print_success(f'Imported packages from "{source}". The source file is unchanged.')
    print_info(COMMIT_HINT)


def cmd_terminal(_arguments: List[str]) -> None:
    """Open a command prompt with the app environment activated and uv on PATH."""
    prepare()
    open_package_terminal()


def _same_path(first: str, second: str) -> bool:
    return os.path.normcase(os.path.normpath(str(Path(first).absolute()))) == os.path.normcase(
        os.path.normpath(str(Path(second).absolute()))
    )


def cmd_export(_arguments: List[str]) -> None:
    """Write pyapp/requirements.txt from uv.lock (for tools that need that format)."""
    source = requirements_file_path(settings())
    # The export is fully pinned and includes every dependency of a dependency: written over the
    # file requirements_path reads, all of them would become direct requirements of the app.
    if source and _same_path(source, paths.EXPORTED_REQUIREMENTS_PATH):
        raise SetupError(
            f'requirements_path is "{display_path(source)}", the file the export writes. '
            "Rename one of them; the launcher never writes the requirements_path file."
        )
    prepare()
    run_uv(
        [
            "export",
            "--format",
            "requirements.txt",
            "--no-hashes",
            "--no-header",
            "--output-file",
            paths.EXPORTED_REQUIREMENTS_PATH,
            "--quiet",
        ]
    )
    print_success(f'Wrote "{display_path(paths.EXPORTED_REQUIREMENTS_PATH)}".')
    finish_tool("DONE", folder=Path(paths.EXPORTED_REQUIREMENTS_PATH))
