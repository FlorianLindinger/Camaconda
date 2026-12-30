"""Optional requirements owned by one installation, outside the project lock."""

from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Dict, List, Optional, Union

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.console_tools import print_warn
from pyapp.DONT_CHANGE.scripts.env.uv import run_uv_captured
from pyapp.DONT_CHANGE.scripts.errors import SetupError
from pyapp.DONT_CHANGE.scripts.settings.config import requirement_key
from pyapp.DONT_CHANGE.scripts.standalone.file_tools import atomic_json


def read() -> Dict[str, str]:
    """Read normalized names and requirements, preserving an invalid file for repair."""
    path = Path(paths.LOCAL_PACKAGES_PATH)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        entries = data["packages"]
        if not isinstance(entries, list):
            raise TypeError("expected a list of packages")
        return _requirements(entries)
    except FileNotFoundError:
        return {}
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise SetupError(f"Check {path}: {error}") from error


def description(installed: Optional[Dict[str, str]] = None) -> str:
    """Show installation-specific requirements even when an environment is missing."""
    try:
        packages = read()
        if installed is None:
            return ", ".join(packages.values())
        return ", ".join(f"{entry} ({installed.get(key, 'not installed')})" for key, entry in packages.items())
    except SetupError as error:
        return str(error)


def change(names: List[str], add: bool) -> None:
    """Under the environment lock, install before recording or forget for the next exact sync."""
    current = read()
    changes = _requirements(names)
    if add:
        current.update(changes)
        _install(current, paths.VENV_PYTHON_EXE, None)
    else:
        for key in changes:
            current.pop(key, None)
    atomic_json(paths.LOCAL_PACKAGES_PATH, {"packages": list(current.values())})


def restore(python: str, s: Optional[Union[ModuleType, SimpleNamespace]] = None) -> None:
    """Keep the locked app usable even if an optional package cannot be restored."""
    try:
        packages = read()
    except SetupError as error:
        print_warn(str(error))
        return
    if not packages:
        return
    try:
        _install(packages, python, s)
        return
    except (SetupError, OSError) as error:
        print_warn(f"Could not restore all local packages. Kept {paths.LOCAL_PACKAGES_PATH}. {error}")
    if len(packages) > 1:
        # A stale vendor wheel must not disable unrelated features. Keep earlier
        # successes in each solve so later packages cannot break their dependencies.
        restored: Dict[str, str] = {}
        for key, entry in packages.items():
            try:
                _install({**restored, key: entry}, python, s)
                restored[key] = entry
            except (SetupError, OSError) as error:
                print_warn(f"Skipped local package {entry}: {error}")


# --- Private helpers ---


def _requirements(entries: List[str]) -> Dict[str, str]:
    result: Dict[str, str] = {}
    for raw in entries:
        if not isinstance(raw, str) or not raw.strip() or raw.strip().startswith("-"):
            raise ValueError("Expected a package requirement or a wheel path.")
        entry = raw.strip()
        if entry.lower().endswith(".whl"):
            wheel = Path(entry).resolve()
            key = requirement_key(wheel.name.split("-")[0])
            entry = str(wheel)
        else:
            if not re.match(r"^[A-Za-z0-9]", entry) or any(c in entry for c in "@/\\\r\n"):
                raise ValueError(f"Use a named requirement or a local wheel path: {entry}")
            key = requirement_key(entry)
        result[key] = entry
    return result


def _install(packages: Dict[str, str], python: str, s: Optional[Union[ModuleType, SimpleNamespace]]) -> None:
    # Export transitive pins and platform markers too. Never resolve a new project lock here.
    _, pins, _ = run_uv_captured(
        ["export", "--frozen", "--offline", "--no-hashes", "--no-header", "--no-annotate", "--no-emit-project"], s=s
    )
    protected = {requirement_key(line) for line in pins.splitlines() if line.strip()}
    wheels: List[str] = []
    for key, entry in packages.items():
        if entry.lower().endswith(".whl"):
            if key in protected:
                raise SetupError(f"Local wheel {entry} cannot replace {key} in uv.lock.")
            if not Path(entry).is_file():
                raise SetupError(f"Missing wheel {entry}. Restore it or register its new path.")
            wheels.append(entry)
    with tempfile.TemporaryDirectory() as folder:
        constraints = Path(folder) / "locked.txt"
        constraints.write_text(pins, encoding="utf-8")
        args = ["pip", "install", "--python", python, "--constraints", str(constraints), *packages.values()]
        code, _, error = run_uv_captured(args, check=False, s=s)
        if code:
            hint = ""
            if wheels and re.search(r"platform|python|abi|wheel tag", error, re.IGNORECASE):
                hint = (
                    f" Check wheel compatibility with the target Python version, ABI and platform ({', '.join(wheels)})."
                    " After a Python change, register a compatible wheel."
                )
            raise SetupError(f"Local install constrained by uv.lock failed.{hint}\n{error.strip()}")
