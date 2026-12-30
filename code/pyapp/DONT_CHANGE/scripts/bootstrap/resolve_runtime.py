"""Find or install uv and the Python that runs the launcher, and record both in tmp/runtime.cmd.

Started by resolve_runtime.bat when that cache is missing or stale, with any working uv and Python
(-I -S: standard library only). Standalone on purpose: it has to work before the launcher's own
Python environment exists. The launcher also runs it with --install-newer-than.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import sys
import tempfile
import traceback
from pathlib import Path
from typing import ContextManager, Dict, List, Optional, Tuple

# -I leaves this folder out; the tests and type checkers find it by themselves.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from runtime_base import (
    BACKEND_DIR,
    GENERATED_DIR,
    TEMPORARY_DIR,
    BootstrapError,
    Settings,
    assert_choice,
    clear_checking_line,
    console_cursor,
    enable_colors,
    file_lock,
    range_specifier,
    read_settings,
    run_captured,
    run_live,
    setting,
    show_error,
    start_problems,
    step,
    version_tuple,
)
from runtime_uv import install_newer_shared_uv, remove_bootstrap_folders, resolve_uv, select_newest_uv

SETTINGS_PATH = BACKEND_DIR / "developer_settings.py"
CACHE_PATH = TEMPORARY_DIR / "runtime.cmd"
LOCAL_PYTHONS_DIR = GENERATED_DIR / "pythons"
LOCAL_CACHE_DIR = GENERATED_DIR / "uv-cache"
VERSION_FILE = GENERATED_DIR / ".python-version"
MINIMUM_PYTHON = (3, 8)
# Same list as _OWN_UV_VARIABLES in scripts/env/uv.py (a test compares them); see there why
# UV_CACHE_DIR is missing.
OWN_UV_VARIABLES = (
    "UV_PYTHON",
    "UV_PYTHON_INSTALL_DIR",
    "UV_MANAGED_PYTHON",
    "UV_NO_MANAGED_PYTHON",
    "UV_PYTHON_PREFERENCE",
    "UV_PYTHON_INSTALL_BIN",
    "UV_PYTHON_INSTALL_REGISTRY",
    "UV_PROJECT_ENVIRONMENT",
    "UV_PROJECT",
    "UV_WORKING_DIR",
    "UV_NO_SYNC",
    "UV_FROZEN",
    "UV_LOCKED",
    "UV_OFFLINE",
    "UV_PYTHON_DOWNLOADS",
)


# ---------------------------------------------------------------- Python


def set_uv_environment(settings: Settings, source: object) -> None:
    """Mirrors uv_environment in scripts/env/uv.py."""
    for name in (*OWN_UV_VARIABLES, "VIRTUAL_ENV"):
        os.environ.pop(name, None)
    visible = "1" if setting(settings, "register_python_globally", True) else "0"
    if source == "uv_user":
        os.environ.update(UV_MANAGED_PYTHON="1", UV_PYTHON_INSTALL_BIN=visible, UV_PYTHON_INSTALL_REGISTRY=visible)
    elif source == "local":
        os.environ.update(
            UV_PYTHON_INSTALL_DIR=str(LOCAL_PYTHONS_DIR),
            UV_MANAGED_PYTHON="1",
            UV_PYTHON_INSTALL_BIN="0",
            UV_PYTHON_INSTALL_REGISTRY="0",
        )
    else:  # "system": only what is already installed on this PC
        os.environ["UV_PYTHON_PREFERENCE"] = "only-system"
    if setting(settings, "uv_cache", "global") == "local":
        os.environ["UV_CACHE_DIR"] = str(LOCAL_CACHE_DIR)
    if setting(settings, "use_system_certificates", False):
        os.environ["UV_SYSTEM_CERTS"] = "1"
    os.environ["UV_PYTHON_DOWNLOADS"] = "never" if source == "system" else "automatic"


def remove_broken_python_links() -> None:
    """uv links minor versions to the newest patch with junctions; after a move they point nowhere."""
    if not LOCAL_PYTHONS_DIR.is_dir():
        return
    for entry in LOCAL_PYTHONS_DIR.iterdir():
        try:
            is_link = bool(entry.lstat().st_file_attributes & 0x400)  # FILE_ATTRIBUTE_REPARSE_POINT
        except OSError:
            continue
        if is_link and not entry.exists():
            # Removes only the link; a cleanup that fails (e.g. no permission) must not stop the start.
            with contextlib.suppress(OSError):
                entry.rmdir()


def downloadable_pythons(uv: object, all_versions: bool = False) -> List[Dict[str, str]]:
    arguments = ["python", "list", "--only-downloads", "--output-format", "json"]
    code, lines = run_captured(uv, arguments + (["--all-versions"] if all_versions else []))
    if code:
        return []
    try:
        entries = json.loads("\n".join(lines))
    except ValueError:
        return []
    return [e for e in entries if e.get("implementation") == "cpython" and e.get("variant") == "default"]


def newest_stable_python(uv: object) -> str:
    stable = [
        version_tuple(e["version"]) or ()
        for e in downloadable_pythons(uv)
        if re.fullmatch(r"\d+\.\d+\.\d+", e.get("version", ""))
    ]
    if not stable:
        raise BootstrapError(
            'uv could not list downloadable Python versions (no internet?). Set python_version, e.g. "3.14".'
        )
    newest = max(stable)
    return f"{newest[0]}.{newest[1]}"


def available_summary(uv: object) -> str:
    versions = sorted({e["version"] for e in downloadable_pythons(uv, True)}, key=lambda v: version_tuple(v) or ())
    if not versions:
        return "uv could not list the downloadable versions (no internet?)."
    return f"uv offers {versions[0]} to {versions[-1]} for this PC."


def python_offered(uv: object, request: str) -> Optional[bool]:
    """Mirrors python_offered in scripts/env/pythons.py: does this uv have a download for request?"""
    arguments = ["python", "list", request, "--only-downloads", "--all-versions", "--output-format", "json"]
    code, lines = run_captured(uv, arguments)
    if code:
        return None
    try:
        entries = json.loads("\n".join(lines))
    except ValueError:
        return None
    return bool(entries) if isinstance(entries, list) else None


def find_python(uv: object, request: str) -> Optional[str]:
    code, lines = run_captured(uv, ["python", "find", "--no-project", *([request] if request else [])])
    return lines[-1].strip() if code == 0 and lines else None


def project_python_request(settings: Settings) -> str:
    """The project's current Python runs the launcher; the launcher itself offers a migration if the setting differs."""
    try:
        for raw_line in VERSION_FILE.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if line and not line.startswith("#"):
                return line
    except OSError:
        pass
    return str(setting(settings, "python_version", "3.14"))


def resolve_python(settings: Settings, uv: Path) -> Tuple[str, Path]:
    """(the project's Python, the uv to use from now on): the Python the app's environment is built on."""
    source = setting(settings, "python_source", "uv_user")
    assert_choice("python_source", source, ("local", "uv_user", "system"))
    set_uv_environment(settings, source)
    remove_broken_python_links()
    # uv has no range syntax; a loose request is resolved here, and the launcher records the result.
    request = project_python_request(settings)
    request = range_specifier(request) or request
    # Outside the project: uv would otherwise discover pyapp/generated/.venv as "the" Python.
    previous_folder = Path.cwd()
    os.chdir(tempfile.gettempdir())
    try:
        if not request:
            request = newest_stable_python(uv)
            step(f"python_version is empty: using the newest stable Python, {request}.")
        python = find_python(uv, request)
        if not python and source == "system":
            raise BootstrapError(
                f"python_source is \"system\", but no Python '{request}' is installed on this PC. Install one, or "
                "change python_version in developer_settings.py."
            )
        if not python:
            step(f"Installing Python {request} with uv...")
            code = run_live(uv, ["python", "install", request])
            # A newer uv only helps when this one does not know the requested Python; otherwise the
            # download itself failed (offline, proxy). An unclear answer keeps the retry.
            if code and python_offered(uv, request) is not True:
                newer = install_newer_shared_uv(settings, uv)
                if newer is not None:
                    uv = newer
                    code = run_live(uv, ["python", "install", request])
            if code:
                raise BootstrapError(
                    f"uv could not install Python '{request}'. {available_summary(uv)} The launcher needs Python 3.8 or "
                    "newer. Check python_version in developer_settings.py. On a company network, a firewall may block "
                    "the download from github.com; a folder made with the make_self_contained dev tool needs no download."
                )
            python = find_python(uv, request)
            if not python:
                raise BootstrapError(f"Python {request} was installed but uv cannot find it.")
    finally:
        os.chdir(previous_folder)
    version, _implementation = python_identity(python)
    if version[:2] < MINIMUM_PYTHON:
        raise BootstrapError(
            f"Python {'.'.join(map(str, version))} at '{python}' is older than 3.8, which the launcher needs. "
            "Choose python_version 3.8 or newer in developer_settings.py."
        )
    return python, uv


def python_identity(python: str) -> Tuple[Tuple[int, ...], str]:
    """(version, implementation such as "cpython" or "pypy") of an interpreter, without site or user code."""
    probe = "import sys; print('%d.%d.%d' % sys.version_info[:3]); print(sys.implementation.name)"
    code, lines = run_captured(python, ["-I", "-S", "-c", probe])
    version = version_tuple(lines[0]) if code == 0 and lines else None
    if version is None:
        raise BootstrapError(start_problems[-1] if start_problems else f"The Python at '{python}' does not start.")
    return version, (lines[1].strip() if len(lines) > 1 else "cpython")


def resolve_launcher_python(settings: Settings, uv: Path, app_python: str) -> str:
    """The Python that runs the launcher: the project's own Python if it is CPython.

    The launcher uses ctypes, COM and console APIs that only CPython is tested with. For a project
    on PyPy (or another implementation) it gets a CPython of the same minor version, found or
    installed where python_source says, like the project's Python; any installed CPython 3.8+ also
    works. Only the app runs on PyPy. The launcher needs no environment of its own (-I -S).
    """
    version, implementation = python_identity(app_python)
    if implementation == "cpython":
        return app_python
    minor = f"{version[0]}.{version[1]}"
    previous_folder = Path.cwd()
    os.chdir(tempfile.gettempdir())  # outside the project, as in resolve_python
    try:
        for request in (f"cpython@{minor}", "cpython"):
            found = find_python(uv, request)
            if found and python_identity(found)[0][:2] >= MINIMUM_PYTHON:
                return found
        if setting(settings, "python_source", "uv_user") == "system":
            raise BootstrapError(
                f"The project uses {implementation} {minor}; the launcher itself runs on CPython 3.8 or newer, but "
                'python_source is "system" and no CPython is installed on this PC. Install one (for example from '
                "python.org), or choose another python_source in developer_settings.py."
            )
        step(f"The project uses {implementation}; installing CPython {minor} for the launcher with uv...")
        if run_live(uv, ["python", "install", f"cpython@{minor}"]):
            raise BootstrapError(
                f"uv could not install CPython {minor}, which runs the launcher of a {implementation} project. "
                "On a company network, a firewall may block the download from github.com."
            )
        found = find_python(uv, f"cpython@{minor}")
        if not found:
            raise BootstrapError(f"CPython {minor} was installed but uv cannot find it.")
        return found
    finally:
        os.chdir(previous_folder)


# ---------------------------------------------------------------- project folder


def create_generated_folder() -> None:
    try:
        GENERATED_DIR.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise BootstrapError(f"Could not create {GENERATED_DIR}. ({error})") from error


def cache_text(uv: object, python: str, stamp: str, app_python: str = "") -> str:
    """ensure_runtime.bat skips its code page switch for caches whose first line is "rem ascii".

    PYAPP_PYTHON runs the launcher; PYAPP_APP_PYTHON is the project's Python, which the app's
    environment is built on (the same file unless the project uses PyPy or another implementation).
    """
    app_python = app_python or python
    ascii_only = all(" " <= character <= "~" for character in f"{uv}{python}{app_python}{stamp}")
    lines = [
        "rem ascii" if ascii_only else "rem utf-8",
        "rem Generated by resolve_runtime.py. Delete this file to force a new uv/Python lookup.",
        'set "PYAPP_UV=' + str(uv).replace("%", "%%") + '"',
        'set "PYAPP_PYTHON=' + python.replace("%", "%%") + '"',
        'set "PYAPP_APP_PYTHON=' + app_python.replace("%", "%%") + '"',
        'set "PYAPP_CACHED_STAMP=' + stamp.replace("%", "%%") + '"',
    ]
    return "\r\n".join(lines) + "\r\n"


def bootstrap_lock() -> ContextManager[None]:
    """Only one launcher of this project at a time prepares uv and Python."""
    return file_lock(TEMPORARY_DIR / "bootstrap.lock", "Another launcher is still preparing uv/Python.")


def resolve(stamp: str) -> None:
    settings = read_settings(SETTINGS_PATH.read_text(encoding="utf-8"))
    create_generated_folder()
    uv = select_newest_uv(settings, resolve_uv(settings))
    app_python, uv = resolve_python(settings, uv)
    python = resolve_launcher_python(settings, uv, app_python)
    CACHE_PATH.write_bytes(cache_text(uv, python, stamp, app_python).encode("utf-8"))


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Find or install uv and the launcher's Python.")
    parser.add_argument("--stamp", default="")
    parser.add_argument(
        "--install-newer-than", default="", help="used by the launcher when changing the project's Python"
    )
    arguments = parser.parse_args(argv)
    enable_colors()
    cursor = console_cursor()
    try:
        with bootstrap_lock():
            if arguments.install_newer_than:
                settings = read_settings(SETTINGS_PATH.read_text(encoding="utf-8"))
                return 0 if install_newer_shared_uv(settings, arguments.install_newer_than) else 1
            resolve(arguments.stamp)
        remove_bootstrap_folders()
        clear_checking_line(cursor)
        return 0
    except BootstrapError as error:
        show_error(str(error))
        return 1
    except Exception as error:
        traceback.print_exc()
        show_error(f"Preparing uv and Python failed: {error}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
