"""Before change-python moves a project to PyPy: which installed packages PyPy cannot install as they are.

Reads uv.lock only, so it costs nothing and works offline. uv locks for every platform, so the lock
already lists all wheels of each locked version. A package is ready when one of its wheels is pure
Python (py3-none-...) or built for PyPy (pp311-...) on this platform; packages with C extensions
usually have neither, and PyPy would have to build them from source.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable, List, Optional, Set, Tuple
from urllib.parse import unquote

_PLATFORM_TAGS = {"AMD64": "win_amd64", "ARM64": "win_arm64", "x86": "win32"}


def is_pypy_request(request: str) -> bool:
    """True for a python_version such as "pypy", "pypy@3.11" or "pypy3.11"."""
    return request.strip().lower().startswith("pypy")


def pypy_tag(request: str) -> Optional[str]:
    """The wheel tag of the requested PyPy ("pypy@3.11" -> "pp311"); None when no version is named."""
    match = re.search(r"(\d+)\.(\d+)", request)
    return f"pp{match.group(1)}{match.group(2)}" if match else None


def platform_tag(machine: str) -> str:
    """The wheel platform tag of this Windows (platform.machine())."""
    return _PLATFORM_TAGS.get(machine, "win_amd64")


def normalized(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def installed_distributions(site_packages: Path) -> Set[str]:
    """The normalized names of the packages in a site-packages folder (from their .dist-info folders)."""
    try:
        entries = [entry.name for entry in site_packages.iterdir()]
    except OSError:
        return set()
    return {
        normalized(entry[: -len(".dist-info")].rsplit("-", 1)[0]) for entry in entries if entry.endswith(".dist-info")
    }


def wheel_fits(filename: str, pp_tag: Optional[str], platform: str) -> bool:
    """Whether PyPy (pp_tag, None: any PyPy 3) on ``platform`` can install this wheel file."""
    parts = filename[: -len(".whl")].split("-")
    if len(parts) < 5:
        return False
    pythons, abis, platforms = (part.split(".") for part in parts[-3:])
    if not any(tag in ("any", platform) for tag in platforms):
        return False
    if "none" in abis and any(tag.startswith("py") for tag in pythons):
        return True  # pure Python, or ctypes-based for this platform
    return any(tag == pp_tag if pp_tag else tag.startswith("pp3") for tag in pythons)


def pypy_problems(lock_text: str, installed: Iterable[str], request: str, machine: str) -> List[Tuple[str, str]]:
    """(package==version, reason) for each installed, locked package without a fitting wheel."""
    wanted = {normalized(name) for name in installed}
    pp_tag, platform = pypy_tag(request), platform_tag(machine)
    problems: List[Tuple[str, str]] = []
    for block in re.split(r"^\[\[package\]\]\s*$", lock_text, flags=re.MULTILINE)[1:]:
        name = re.search(r'^name = "([^"]+)"', block, re.MULTILINE)
        if not name or normalized(name.group(1)) not in wanted:
            continue
        if re.search(r"^source = \{ (?:virtual|editable) ", block, re.MULTILINE):
            continue  # the app's own project
        version = re.search(r'^version = "([^"]+)"', block, re.MULTILINE)
        wheels = [unquote(url.rsplit("/", 1)[-1]) for url in re.findall(r'url = "([^"]+?\.whl)"', block)]
        if any(wheel_fits(wheel, pp_tag, platform) for wheel in wheels):
            continue
        label = name.group(1) + (f"=={version.group(1)}" if version else "")
        if re.search(r"^sdist = ", block, re.MULTILINE):
            reason = "no PyPy wheel: built from source (fine for pure Python, otherwise needs a C compiler)"
        else:
            reason = "no PyPy wheel and no source to build: cannot be installed"
        problems.append((label, reason))
    return problems
