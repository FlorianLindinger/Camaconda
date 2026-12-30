"""The app environment (pyapp/generated/.venv): checked on every launch, built, re-linked, synced.

ensure_environment() is the entry point; it also handles a changed python_version and offers
the package actions used by the dev tools and the missing-package menu.
"""

from __future__ import annotations

import contextlib
import os
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Dict, List, Mapping, NamedTuple, Optional, Tuple, Union

from pyapp.DONT_CHANGE.pyapp_settings import (
    DEV_SETTINGS_PATH,
    ENVIRONMENT_LOCK_PATH,
    ENVIRONMENT_STAMP_PATH,
    LOCAL_PACKAGES_PATH,
    PROCESS_REGISTRY_DIR,
    PROJECT_DIR,
    PYPROJECT_PATH,
    PYTHON_SCRIPTS_DIR,
    PYTHON_VERSION_FILE,
    UV_LOCK_PATH,
    VENV_DIR,
    VENV_PYTHON_EXE,
)
from pyapp.DONT_CHANGE.scripts.banner import show_setup_window
from pyapp.DONT_CHANGE.scripts.console_tools import (
    ANSI_DIM,
    ANSI_GOOD,
    ask,
    print_choices,
    print_error,
    print_fields,
    print_heading,
    print_info,
    print_settings_diff,
    print_step,
    print_success,
    print_warn,
    styled,
)
from pyapp.DONT_CHANGE.scripts.env import local_packages
from pyapp.DONT_CHANGE.scripts.env.pyproject import (
    clear_dependencies,
    current_requires_python,
    declared_dependencies,
    reconcile_pyproject,
    set_requires_python,
    version_satisfies_requires,
)
from pyapp.DONT_CHANGE.scripts.env.pythons import (
    app_base_python,
    app_base_version,
    find_or_install_python,
    interpreter_version,
    invalidate_runtime_cache,
    read_python_version_file,
    version_text,
    write_python_version_file,
)
from pyapp.DONT_CHANGE.scripts.env.uv import (
    missing_git_problem,
    run_uv,
    run_uv_captured,
    uv_environment,
    uv_exe,
    uv_succeeds,
)
from pyapp.DONT_CHANGE.scripts.errors import LaunchCancelled, NeedsVisibleConsole, SetupError
from pyapp.DONT_CHANGE.scripts.settings.config import (
    describe_python_request,
    project_source,
    require_editable_packages,
    settings,
)
from pyapp.DONT_CHANGE.scripts.settings.settings_edit import edit_settings
from pyapp.DONT_CHANGE.scripts.settings.settings_validation import validate
from pyapp.DONT_CHANGE.scripts.standalone.file_tools import FileLock
from pyapp.DONT_CHANGE.scripts.standalone.python_request import recorded_request, request_matches


class AppPython(NamedTuple):
    """The interpreter that runs main.py and its extra interpreter options."""

    exe: str
    flags: List[str]


# -E: ignore PYTHON* variables. -s: no per-user packages. -X utf8: UTF-8 is the default text encoding.
APP_PYTHON_FLAGS = ["-E", "-s", "-X", "utf8"]


def read_venv_config(venv_dir: str = VENV_DIR) -> Dict[str, str]:
    values = {}
    try:
        with (Path(venv_dir) / "pyvenv.cfg").open(encoding="utf-8") as stream:
            for line in stream:
                if "=" in line:
                    key, value = line.split("=", 1)
                    values[key.strip().lower()] = value.strip()
    except OSError:
        pass
    return values


def venv_version(config: Mapping[str, str]) -> Optional[Tuple[int, ...]]:
    text = config.get("version_info") or config.get("version") or ""
    numbers = re.findall(r"\d+", text)
    return tuple(int(n) for n in numbers[:3]) if len(numbers) >= 2 else None


def venv_home_valid(config: Mapping[str, str]) -> bool:
    home = config.get("home", "")
    return bool(home) and (Path(home) / "python.exe").is_file()


def venv_base_executable(venv_dir: str = VENV_DIR) -> Optional[str]:
    """The base interpreter the venv's python.exe really starts, or None if it cannot start.

    uv venvs on Windows can store the base path inside Scripts\\python.exe itself, so
    pyvenv.cfg alone does not show whether a moved project still works.
    """
    exe = str(Path(venv_dir) / "Scripts" / "python.exe")
    try:
        # Probe the selected interpreter or intentionally open the package command prompt.
        output = subprocess.check_output(  # noqa: S603
            [
                exe,
                "-I",
                "-S",
                "-X",
                "utf8",
                "-c",
                "import sys; print(getattr(sys, '_base_executable', sys.executable))",
            ],
            universal_newlines=True,
            encoding="utf-8",
            stderr=subprocess.DEVNULL,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    base = output.strip()
    return base if Path(base).is_file() else None


def _same_file(first: str, second: str) -> bool:
    return os.path.normcase(os.path.realpath(first)) == os.path.normcase(os.path.realpath(second))


def venv_needs_relink(config: Mapping[str, str], base_python: str) -> bool:
    """True if the venv points at a missing or different base interpreter than the project's Python."""
    if not venv_home_valid(config):
        return True
    base = venv_base_executable()
    return base is None or not _same_file(base, base_python)


def relink_venv(base_python: str, s: Optional[Union[ModuleType, SimpleNamespace]] = None) -> bool:
    """Point an existing venv at base_python (moved project, portable copy), keeping its packages."""
    previous = read_venv_config().get("home", "?")
    code = run_uv(
        ["venv", "--allow-existing", "--relocatable", "--quiet", "--python", base_python, VENV_DIR], check=False, s=s
    )
    # uv caches interpreter details keyed on python.exe's timestamp, which the re-link does not
    # change; without a new timestamp uv would keep using the old base and rebuild the venv.
    for name in ("python.exe", "pythonw.exe"):
        with contextlib.suppress(OSError):
            os.utime(str(Path(VENV_DIR) / "Scripts" / name), None)
    base = venv_base_executable()
    if code or base is None or not _same_file(base, base_python):
        return False
    print_info(
        f'Re-linked the environment to "{Path(base_python).parent!s}" (was "{previous}"), e.g. after moving the project.'
    )
    return True


def refuse_mutation_while_running() -> None:
    """Running app instances lock files inside the environment."""
    from pyapp.DONT_CHANGE.scripts.runtime_state import ProcessRegistry

    records, _ = ProcessRegistry(PROCESS_REGISTRY_DIR).records()
    if records:
        raise SetupError("Close the running app instance(s) first; they use the files in the Python environment.")


def ensure_lock(s: Optional[Union[ModuleType, SimpleNamespace]] = None) -> None:
    """Create or update uv.lock when pyproject.toml changed (online first, the local cache as fallback).

    Resolving offline first would only see versions that happen to be in uv's cache, often from
    other projects: a newly added package could be locked to an old release, or to one that no
    longer builds on this Python (e.g. numpy 1.21 on 3.12+). Packages that are already locked keep
    their versions either way.
    """
    if Path(UV_LOCK_PATH).is_file() and uv_succeeds(["lock", "--check", "--offline"], s=s):
        return
    print_step("Updating uv.lock for the declared dependencies...")
    if run_uv(["lock"], check=False, s=s) == 0:
        return
    if uv_succeeds(["lock", "--offline"], s=s):
        print_warn(
            "The package index could not be reached, so uv.lock was made from packages already downloaded"
            ' on this PC; they may be older than the newest release. Run the "upgrade" dev tool once'
            " you are online."
        )
        return
    raise SetupError(missing_git_problem() or "uv lock failed (see uv's message above); uv.lock was not changed.")


def sync(
    python_exe: str,
    *,
    venv_dir: str = VENV_DIR,
    exact: bool = False,
    show_changes: bool = True,
    s: Optional[Union[ModuleType, SimpleNamespace]] = None,
) -> None:
    """Sync locked dependencies offline first, then restore local requirements."""
    arguments = ["sync", "--locked", "--python", python_exe]
    if not exact:
        arguments.append("--inexact")  # keep packages added by hand (uv pip install) until the next exact sync
    project_environment = None if os.path.normcase(venv_dir) == os.path.normcase(VENV_DIR) else venv_dir
    code, out, err = run_uv_captured(
        [*arguments, "--offline"], check=False, project_environment=project_environment, s=s
    )
    if code == 0:
        # The quiet offline attempt would hide what changed; a new environment lists everything, so not then.
        if show_changes:
            print_package_changes(out + "\n" + err)
    else:
        show_setup_window()
        print_step("Installing packages...")
        run_uv(arguments, project_environment=project_environment, s=s)
    local_packages.restore(python_exe, s)


_PACKAGE_CHANGE = re.compile(r"^ ([+\-~]) (\S+)")


def print_package_changes(uv_output: str) -> None:
    """Print uv's " + name==1.0" / " - name==1.0" lines as one compact list; nothing if nothing changed."""
    changes = [m.groups() for m in map(_PACKAGE_CHANGE.match, uv_output.splitlines()) if m]
    if not changes:
        return
    marks = {"+": styled("+", ANSI_GOOD), "-": styled("-", ANSI_DIM), "~": styled("~", ANSI_DIM)}
    for mark, package in changes:
        print(f"  {marks[mark]} {package}")


def best_effort_install(python_exe: str, s: Optional[Union[ModuleType, SimpleNamespace]] = None) -> None:
    """For a Python outside requires-python: install the declared dependencies without the lock."""
    if not declared_dependencies():
        return
    if not uv_succeeds(["pip", "install", "--python", python_exe, "-r", PYPROJECT_PATH, "--offline"], s=s):
        run_uv(["pip", "install", "--python", python_exe, "-r", PYPROJECT_PATH], s=s)


def create_venv(base_python: str, venv_dir: str, s: Optional[Union[ModuleType, SimpleNamespace]] = None) -> None:
    run_uv(["venv", "--relocatable", "--quiet", "--python", base_python, venv_dir], s=s)


def build_venv(
    base_python: str, *, locked: bool = True, s: Optional[Union[ModuleType, SimpleNamespace]] = None
) -> None:
    """Build a new venv beside the old one, fill it, then swap it in (the old one stays until then)."""
    staging = VENV_DIR + ".staging-" + os.urandom(4).hex()
    try:
        show_setup_window()
        print_step(f"Creating the app environment for Python {version_text(interpreter_version(base_python))}...")
        create_venv(base_python, staging, s)
        staged_python = str(Path(staging) / "Scripts" / "python.exe")
        if locked:
            sync(staged_python, venv_dir=staging, exact=True, show_changes=False, s=s)
        else:
            best_effort_install(staged_python, s)
        swap_in_venv(staging)
    finally:
        if Path(staging).is_dir():
            import shutil

            shutil.rmtree(staging, ignore_errors=True)


def remove_abandoned_venvs(min_age_seconds: float = 3600) -> None:
    """Delete .venv.staging-*/.venv.previous-* folders that a killed build left behind.

    build_venv removes its folder itself, except when the process is killed (Task Manager, a closed
    window, power loss). Only folders untouched for an hour are removed, so a build that another
    tool is running right now keeps its folder.
    """
    import time

    parent = Path(VENV_DIR).parent
    if not parent.is_dir():
        return
    name = Path(VENV_DIR).name
    now = time.time()
    for folder in [*parent.glob(name + ".staging-*"), *parent.glob(name + ".previous-*")]:
        try:
            if folder.is_dir() and now - folder.stat().st_mtime >= min_age_seconds:
                import shutil

                shutil.rmtree(folder, ignore_errors=True)
        except OSError:
            pass  # tidying only


def swap_in_venv(staging: str) -> None:
    previous = VENV_DIR + ".previous-" + os.urandom(4).hex()
    if Path(VENV_DIR).is_dir():
        _rename_venv(Path(VENV_DIR), Path(previous))
    try:
        _rename_venv(Path(staging), Path(VENV_DIR))
    except OSError:
        if Path(previous).is_dir():
            _rename_venv(Path(previous), Path(VENV_DIR))
        raise
    if Path(previous).is_dir():
        import shutil

        shutil.rmtree(previous, ignore_errors=True)
        if Path(previous).is_dir():
            print_warn(f'The old environment could not be deleted completely: "{previous}"')


def ensure_environment(interactive: bool = True, fast_only: bool = False) -> AppPython:
    """Validate settings and make sure the app's interpreter and packages are ready.

    Parameters
    ----------
    interactive
        Ask in the console when the Python version changed; False uses the defaults.
    fast_only
        Raise NeedsVisibleConsole instead of anything slower than the up-to-date check.
    """
    s = settings()
    validate(s)
    Path(PROJECT_DIR).mkdir(parents=True, exist_ok=True)
    base_python = app_base_python()  # the launcher's Python, unless the project uses PyPy

    # Only one process at a time may change the environment (two starts at once would install
    # into the same folder). FileLock waits until no other launcher process holds the lock file.
    with FileLock(ENVIRONMENT_LOCK_PATH, timeout=600):
        remove_abandoned_venvs()
        base_version = app_base_version()
        file_request = read_python_version_file()
        if fast_only and (file_request is None or not request_matches(s.python_version, file_request)):
            raise NeedsVisibleConsole("first start or changed python_version")

        if file_request is None:
            # First run: the bootstrap resolved the launcher Python from python_version.
            # An empty or loose python_version ("3", ">=3.12", "3.12-3.14") keeps the Python
            # chosen now, so a newer Python release cannot leave the lock file unused later.
            write_python_version_file(recorded_request(s.python_version, base_version))
        elif not request_matches(s.python_version, file_request):
            switched = handle_version_change(file_request, s, interactive)
            if switched:
                return AppPython(VENV_PYTHON_EXE, APP_PYTHON_FLAGS)
        # Resolve the selected dependency source before testing the environment fingerprint.
        s = reconcile_pyproject(s, None if current_requires_python() else base_version)

        # Fast path: nothing relevant changed since the last successful check, so skip the uv
        # lock check, the sync and the venv check (each starts a process).
        fingerprint = environment_fingerprint(s)
        saved = _read_stamp()
        cached = saved == fingerprint
        if os.environ.get("PYAPP_STARTUP_PROFILE"):
            from pyapp.DONT_CHANGE.scripts.startup_profile import mark

            mark("cached" if cached else "changed" if saved else "missing")
        if cached:
            return AppPython(VENV_PYTHON_EXE, APP_PYTHON_FLAGS)
        if fast_only:
            raise NeedsVisibleConsole("the environment needs to be checked or synced")
        # From here on the environment may be synced or rebuilt, which a running instance would
        # see change under it (or block with its open files).
        refuse_mutation_while_running()
        _write_stamp(None)

        locked = version_satisfies_requires(base_version, current_requires_python())
        if not locked:
            print_warn(
                f"Python {version_text(base_version)} is outside requires-python ({current_requires_python()}); "
                "installing the declared dependencies without the lock file."
            )
        if locked:
            ensure_lock(s)

        config = read_venv_config()
        if not Path(VENV_PYTHON_EXE).is_file() or not config:
            build_venv(base_python, locked=locked, s=s)
        elif (venv_version(config) or ())[:2] == base_version[:2] and venv_needs_relink(config, base_python):
            # The project (or its Python) moved: re-link instead of reinstalling (works offline).
            if not relink_venv(base_python, s):
                build_venv(base_python, locked=locked, s=s)
            elif locked:
                sync(VENV_PYTHON_EXE, s=s)
        elif (venv_version(config) or ())[:2] != base_version[:2]:
            print_info(
                f"The environment uses Python {version_text(venv_version(config) or ())}; rebuilding it for Python {version_text(base_version)}."
            )
            build_venv(base_python, locked=locked, s=s)
        elif locked:
            sync(VENV_PYTHON_EXE, s=s)
        else:
            best_effort_install(VENV_PYTHON_EXE, s)
        if locked:
            _write_stamp(environment_fingerprint(s))
    return AppPython(VENV_PYTHON_EXE, APP_PYTHON_FLAGS)


def environment_fingerprint(s: Union[ModuleType, SimpleNamespace]) -> str:
    """Everything the environment check depends on: files (time and size), paths and settings.

    Any change (uv.lock, pyproject.toml, packages added or removed in site-packages, a moved
    project, another Python or uv, ...) makes the next launch run the full check again.
    """
    import hashlib

    parts = [
        "v3",
        PROJECT_DIR,
        sys.executable,
        ".".join(map(str, sys.version_info)),
        app_base_python(),
        os.environ.get("PYAPP_UV", ""),
        s.python_source,
        s.uv_cache,
    ]
    for path in (
        sys.executable,
        app_base_python(),
        PYPROJECT_PATH,
        UV_LOCK_PATH,
        LOCAL_PACKAGES_PATH,
        PYTHON_VERSION_FILE,
        VENV_PYTHON_EXE,
        str(Path(VENV_DIR) / "pyvenv.cfg"),
    ):
        try:
            stat = Path(path).stat()
            parts.append(f"{path}|{stat.st_mtime_ns}|{stat.st_size}")
        except OSError:
            parts.append(f"{path}|missing")
    parts.append(_site_packages_entries())
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def _site_packages_entries() -> str:
    """The names in site-packages, without __pycache__, as one line for the fingerprint.

    Not the folder's modification time: uv does not compile bytecode, so the app's first import
    of a top-level module (six.py, typing_extensions.py, ...) creates site-packages\\__pycache__ and
    changes that time. The stamp written by Setup would then never match on the second start, which
    repeats the uv checks and refuses to start while the first instance runs. Installing, removing
    or upgrading a package always adds, removes or renames a *.dist-info folder, so the names
    still see every change uv or pip makes.
    """
    site_packages = Path(VENV_DIR) / "Lib" / "site-packages"
    try:
        names = sorted(entry.name for entry in os.scandir(site_packages) if entry.name != "__pycache__")
    except OSError:
        return f"{site_packages}|missing"
    return f"{site_packages}|" + "|".join(names)


def _read_stamp() -> Optional[str]:
    try:
        with Path(ENVIRONMENT_STAMP_PATH).open(encoding="utf-8") as stream:
            return stream.read().strip()
    except OSError:
        return None


def _write_stamp(fingerprint: Optional[str]) -> None:
    """Record a successful check (None forgets it, e.g. before changing the environment)."""
    try:
        if fingerprint is None:
            if Path(ENVIRONMENT_STAMP_PATH).exists():
                Path(ENVIRONMENT_STAMP_PATH).unlink()
        else:
            with Path(ENVIRONMENT_STAMP_PATH).open("w", encoding="utf-8") as stream:
                stream.write(fingerprint)
    except OSError:
        from pyapp.DONT_CHANGE.scripts.diagnostics import note_ignored

        note_ignored("environment stamp")


def handle_version_change(current: str, s: Union[ModuleType, SimpleNamespace], interactive: bool) -> bool:
    """python_version differs from the Python the project uses. Returns True after a switch."""
    wanted = s.python_version
    show_setup_window()
    print()
    print_warn(
        f"python_version in developer_settings.py is {describe_python_request(wanted)}, but this project uses Python {current} (code\\pyapp\\generated\\.python-version)."
    )
    choices = [
        f"Switch to Python {wanted}; re-lock, keeping package versions where possible",
        f"Switch to Python {wanted}; re-lock and upgrade all packages",
        f"Switch to Python {wanted} with an empty package list (empties packages in developer_settings.py)",
        f"Keep Python {current} for this launch (ask again next time)",
        f'Keep Python {current} and set python_version = "{current}" in developer_settings.py',
        "Cancel this launch",
    ]
    # Keep the existing action numbers internally when the source owns the list.
    actions = [1, 2, 4, 5, 6] if project_source(s) else [1, 2, 3, 4, 5, 6]
    choices = [choices[number - 1] for number in actions]
    print_choices(choices)
    if not interactive or sys.stdin is None:
        raise SetupError(
            "python_version changed; run a launch with a terminal or the change_python dev tool to choose how to switch."
        )
    while True:
        try:
            # Enter: the last choice, cancel this launch.
            answer = ask("Choose a number (Enter = cancel):").strip() or str(len(choices))
        except EOFError:
            raise SetupError(
                "python_version changed, but no answer could be read; run the change_python dev tool."
            ) from None
        if answer in {str(i) for i in range(1, len(choices) + 1)}:
            break
    answer = actions[int(answer) - 1]
    if answer == 6:
        raise LaunchCancelled()
    if answer == 4:
        return False
    if answer == 5:
        print_settings_diff(edit_settings({"python_version": current}))
        return False
    if (
        answer == 3
        and ask('This empties "packages" in developer_settings.py. Type yes to continue:').strip().lower() != "yes"
    ):
        raise LaunchCancelled()
    switch_python(wanted, upgrade=answer == 2, clear=answer == 3, s=s)
    return True


def switch_python(
    request: str, *, upgrade: bool = False, clear: bool = False, s: Optional[Union[ModuleType, SimpleNamespace]] = None
) -> None:
    """Move the project to another Python; restores all files if anything fails."""
    s = s or settings()
    refuse_mutation_while_running()
    if clear:
        require_editable_packages(s)
    new_python = find_or_install_python(request, s)
    new_version = interpreter_version(new_python)
    backups: Dict[str, Optional[bytes]] = {}
    for path in (PYPROJECT_PATH, UV_LOCK_PATH, PYTHON_VERSION_FILE, DEV_SETTINGS_PATH):
        try:
            with Path(path).open("rb") as stream:
                backups[path] = stream.read()
        except OSError:
            backups[path] = None
    try:
        write_python_version_file(recorded_request(request, new_version))
        set_requires_python(new_version)
        if clear:
            clear_dependencies()
        print_step(f"Re-locking dependencies for Python {version_text(new_version)}...")
        lock_arguments = ["lock"] + (["--upgrade"] if upgrade else [])
        if not uv_succeeds([*lock_arguments, "--offline"], s=s):
            run_uv(lock_arguments, s=s)
        build_venv(new_python, locked=True, s=s)
    except BaseException:
        for path, content in backups.items():
            if content is None:
                if Path(path).exists():
                    Path(path).unlink()
            else:
                with Path(path).open("wb") as stream:
                    stream.write(content)
        sys.modules.pop("pyapp.developer_settings", None)
        print_error("Switching Python failed; the previous Python, environment and files were kept.")
        raise
    invalidate_runtime_cache()
    print_success(f"The project now uses Python {version_text(new_version)}.")


def add_packages(names: List[str], s: Optional[Union[ModuleType, SimpleNamespace]] = None) -> None:
    """uv add (resolves, locks, installs), then record the result in developer_settings.py."""
    refuse_mutation_while_running()
    require_editable_packages(s or settings())
    reconcile_pyproject(s)
    run_uv(["add", *names], s=s)
    reconcile_pyproject()
    local_packages.restore(VENV_PYTHON_EXE, s)


# uv's wording when a package has releases, but none that installs on this Python and Windows:
# no wheel for the platform, the Python ABI or implementation, or a Requires-Python that excludes it.
_NO_BUILD_HERE = re.compile(
    r"matching (?:platform|Python ABI|Python implementation) tag|for the current platform"
    r"|does not satisfy Python|requires-python",
    re.IGNORECASE,
)


def install_problem(name: str, s: Optional[Union[ModuleType, SimpleNamespace]] = None) -> Optional[str]:
    """Why a single package cannot be installed into the app's environment, in plain words, or None.

    Asks uv for a dry run of just this package; None when that works (the failure came from the
    combination with other packages) or uv's answer is something else.
    """
    _, _, err = run_uv_captured(["pip", "install", "--dry-run", "--python", VENV_PYTHON_EXE, name], check=False, s=s)
    if "not found in the package registry" in err:
        return f'there is no package "{name}" on PyPI.'
    if _NO_BUILD_HERE.search(err):
        import platform

        version = ".".join(str(part) for part in app_base_version()[:2])
        machine = {"AMD64": "64-bit", "ARM64": "ARM64", "x86": "32-bit"}.get(platform.machine(), platform.machine())
        return f"it does not exist for Python {version} on Windows ({machine})."
    return None


def remove_packages(names: List[str], s: Optional[Union[ModuleType, SimpleNamespace]] = None) -> None:
    """uv remove, then record the result in developer_settings.py."""
    refuse_mutation_while_running()
    require_editable_packages(s or settings())
    reconcile_pyproject(s)
    run_uv(["remove", *names], s=s)
    reconcile_pyproject()
    local_packages.restore(VENV_PYTHON_EXE, s)


def install_without_recording(
    names: List[str], python_exe: str, s: Optional[Union[ModuleType, SimpleNamespace]] = None
) -> None:
    """Install into an environment without recording it in developer_settings.py (uv pip install)."""
    refuse_mutation_while_running()
    run_uv(["pip", "install", "--python", python_exe, *names], s=s)


def open_package_terminal(s: Optional[Union[ModuleType, SimpleNamespace]] = None) -> int:
    """Open a command prompt with the app environment activated and uv on PATH; wait for exit."""
    s = s or settings()
    env = uv_environment(s, python_command=False)
    env["VIRTUAL_ENV"] = VENV_DIR
    env["UV_PROJECT"] = PROJECT_DIR  # uv add/remove/lock work from the code folder too
    env["PATH"] = os.pathsep.join([str(Path(VENV_DIR) / "Scripts"), str(Path(uv_exe()).parent), env.get("PATH", "")])
    env["PROMPT"] = "(app packages) $P$G"
    # Printed here, not with "echo" inside the cmd command line: paths like "R&D" would break that.
    print_heading("Package terminal")
    print_info("Python: " + VENV_PYTHON_EXE)
    source = project_source(s)
    edits = (
        [("Project packages", f"Edit {source} directly. Changes from uv add/remove are discarded.")]
        if source
        else [
            ("uv add NAME", "add a package and install it (copied into developer_settings.py on the next start)"),
            ("", "only plain uv add is kept: --dev, --group and --optional packages are dropped"),
            ("uv remove NAME", "remove a package"),
        ]
    )
    print_fields(
        [
            *edits,
            ("uv lock --upgrade", "upgrade all packages, then: uv sync"),
            ("uv pip list", "show installed packages"),
            ("uv pip install NAME", "install without recording it (the next exact sync removes it)"),
            ("python ...", "run this Python"),
            ("exit", "close this terminal"),
        ]
    )
    print(flush=True)
    # Probe the selected interpreter or intentionally open the package command prompt.
    from pyapp.DONT_CHANGE.pyapp_settings import CMD_EXE

    return subprocess.run([CMD_EXE, "/d"], cwd=PYTHON_SCRIPTS_DIR, env=env, check=False).returncode  # noqa: S603


# --- Private helpers ---


def _rename_venv(source: Path, target: Path) -> None:
    """Retry Windows directory renames briefly while another process has a handle open."""
    import time

    deadline = time.monotonic() + 2.0
    while True:
        try:
            source.rename(target)
            return
        except OSError as error:
            if getattr(error, "winerror", None) not in (5, 32, 33) or time.monotonic() >= deadline:
                raise
            time.sleep(0.05)
