"""Lets a compiled program install Python packages while it runs, and delete them again.

A compiled program has neither pip nor a Python. install() downloads uv into a temporary folder, lets
it fetch a matching Python and the packages, and keeps only the packages and Python's standard library
(the program contains just the parts it uses itself). start() makes them importable.

Standalone: copy this file anywhere. Standard library only; installing works on Windows only.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib
import importlib.machinery
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Dict, Generator, List, NamedTuple, Optional, Sequence

DELETED, NEXT_START = "deleted", "next_start"
UV_ADDRESS = "https://github.com/astral-sh/uv/releases/latest/download/"
# Parts of Python's library that packages do not need.
_UNUSED = ("site-packages", "test", "idlelib", "ensurepip", "lib2to3", "tkinter", "turtledemo", "__pycache__")


class Result(NamedTuple):
    ok: bool
    output: str  # uv's messages


def start(folder: str, built_with: Sequence[str] = ()) -> None:
    """Make the packages in ``folder`` importable. Call it before the program imports anything.

    Parameters
    ----------
    folder
        Where install() puts the packages, e.g. %LOCALAPPDATA%\\<program>\\packages.
    built_with
        "name==version" of every package the program was compiled with. install() keeps to these
        versions. Packages installed by a build with other versions are not used.
    """
    global _root, _built_with
    _root, _built_with = Path(folder), sorted(built_with)
    if "--multiprocessing-fork" not in sys.argv:
        if (_root / _DELETE).is_file():
            _remove(_root)
        for left in _root.parent.glob(_root.name + _DELETED + "*"):
            shutil.rmtree(str(left), ignore_errors=True)  # its files were in use at that time
    if not (_root / _DELETE).is_file() and _state().get("built_with") == _built_with:
        _activate()


def available() -> bool:
    """Whether install() can work here: start() was called and this is Windows."""
    return _root is not None and os.name == "nt"


def install(names: Sequence[str]) -> Result:
    """Install packages so that they can be imported now and after later starts.

    Takes a while and needs internet access: call it from a background thread in a GUI.

    Parameters
    ----------
    names
        Requirements like "requests" or "numpy>=2", or paths of wheels.
    """
    if _root is None or os.name != "nt":
        return Result(False, "Packages cannot be installed here.")
    with _lock:
        try:
            return _install(_root, list(names))
        except (OSError, ValueError) as error:
            return Result(False, str(error))


def size() -> int:
    """Bytes the installed packages use; 0 without any."""
    if _root is None or (_root / _DELETE).is_file():
        return 0
    total = 0
    for path in _root.rglob("*"):
        with contextlib.suppress(OSError):
            total += path.stat().st_size if path.is_file() else 0
    return total


def delete() -> str:
    """Delete all installed packages.

    Returns DELETED, NEXT_START when some are in use (the next start deletes them), "" without any.
    """
    if _root is None or not _root.is_dir():
        return ""
    with _lock:
        _deactivate()
        if not _remove(_root):
            (_root / _DELETE).touch()
        return NEXT_START if _root.is_dir() or any(_root.parent.glob(_root.name + _DELETED + "*")) else DELETED


# --- Private helpers ---

_DELETE, _DELETED, _STATE = "delete at next start", "-deleted-", "installed.json"
_root: Optional[Path] = None
_built_with: List[str] = []
_lock = threading.Lock()


class _PartFinder:
    """Finds parts of a package that the program contains only partly.

    Compilers leave out the modules a program does not use, e.g. most of SciPy. Python looks for
    "scipy.fft" only where "scipy" is, so the installed copy would never be asked.
    """

    @staticmethod
    def find_spec(name: str, _path: object = None, _target: object = None) -> Optional[importlib.machinery.ModuleSpec]:
        package = name.rpartition(".")[0]
        if not package:
            return None  # sys.path has these
        places = [Path(place, *package.split(".")) for place in _places()]
        return importlib.machinery.PathFinder.find_spec(name, [str(place) for place in places if place.is_dir()])


def _root_folder() -> Path:
    return _root or Path()


def _version_folder() -> Path:
    return Path(_root_folder(), f"{sys.version_info[0]}.{sys.version_info[1]}")


def _places() -> List[str]:
    folder = _version_folder()
    return [str(folder / "packages"), str(folder / "python"), str(folder / "python-dlls")]


def _activate() -> None:
    # At the end: the program's own copy of a module wins.
    sys.path.extend(place for place in _places() if Path(place).is_dir() and place not in sys.path)
    if _PartFinder not in sys.meta_path:
        sys.meta_path.append(_PartFinder)
    importlib.invalidate_caches()


def _deactivate() -> None:
    places = _places()
    sys.path[:] = [place for place in sys.path if place not in places]
    if _PartFinder in sys.meta_path:
        sys.meta_path.remove(_PartFinder)
    importlib.invalidate_caches()


def _state() -> Dict[str, List[str]]:
    try:
        state = json.loads((_version_folder() / _STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def _remove(folder: Path) -> bool:
    """Delete a folder, or nothing of it (False). Files in use stay in a renamed folder for the next start."""
    moved = _root_folder().with_name(f"{_root_folder().name}{_DELETED}{uuid.uuid4().hex[:8]}")
    try:
        folder.rename(moved)
    except OSError:
        return False
    shutil.rmtree(str(moved), ignore_errors=True)
    return True


def _install(root: Path, names: List[str]) -> Result:
    if (root / _DELETE).is_file() and not _remove(root):
        return Result(False, "The old packages are deleted at the next start. Start the program again first.")
    folder = _version_folder()
    state = _state()
    wanted = list(dict.fromkeys([*state.get("requested", []), *names]))
    if state and state.get("built_with") != _built_with and not _remove(folder):
        return Result(False, "Another running copy of the program uses the packages. Close it first.")
    folder.mkdir(parents=True, exist_ok=True)
    with _temporary_folder() as temporary:
        work = Path(temporary)
        uv = shutil.which("uv") or _download_uv(work)
        constraints = work / "constraints.txt"
        constraints.write_text("\n".join(_built_with), encoding="utf-8")
        env = {name: value for name, value in os.environ.items() if not name.upper().startswith(("UV_", "PYTHON"))}
        env.update(UV_PYTHON_INSTALL_DIR=str(work / "python"), UV_CACHE_DIR=str(work / "cache"), UV_NO_CONFIG="1")
        env.update({name: value for name, value in os.environ.items() if name.upper().startswith(_KEPT)})
        result = Result(False, "")
        # The same Python, so that its library fits; an old patch version may no longer be offered.
        for version in (platform.python_version(), folder.name):
            found = _run_uv([uv, "python", "install", "--no-bin", "--no-registry", version], env)
            if not found.ok:
                result = found
                continue
            python = next((work / "python").glob("*/python.exe"))
            command = [uv, "pip", "install", "--python", str(python), "--target", str(folder / "packages")]
            command += ["--constraint", str(constraints)]
            result = _install_newest(command, wanted, env)
            if result.ok:
                _copy_library(python.parent, folder)
                (folder / _STATE).write_text(
                    json.dumps({"built_with": _built_with, "requested": wanted}), encoding="utf-8"
                )
                _activate()
            break
    return result


def _install_newest(command: List[str], names: List[str], env: Dict[str, str]) -> Result:
    """Run uv's install command; if that fails, again with only ready-made wheels.

    Wheels only from the start would hide new versions: when a dependency has no wheel, uv takes an old
    version of the package that did not need it. Most packages without a wheel are plain Python and build
    anywhere; the others need a compiler, which few PCs have.
    """
    newest = _run_uv([*command, "--", *names], env)
    if newest.ok:
        return newest
    wheels = _run_uv([*command, "--only-binary", ":all:", "--", *names], env)
    if not wheels.ok:
        return newest  # its message has the actual reason
    note = "The newest versions could not be installed (see above). Installed versions with ready-made wheels, maybe older:"
    return Result(True, f"{newest.output}\n{note}\n{wheels.output}")


_KEPT = ("UV_INDEX", "UV_DEFAULT_INDEX", "UV_EXTRA_INDEX", "UV_SYSTEM_CERTS", "UV_NATIVE_TLS")  # a company's own index


@contextlib.contextmanager
def _temporary_folder() -> Generator[str, None, None]:
    folder = tempfile.mkdtemp(prefix="packages_")
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)  # a virus scanner may still read in it


def _run(command: List[str], env: Dict[str, str]) -> Result:
    no_window = 0x08000000
    # Fixed programs; package names come after "--".
    done = subprocess.run(  # noqa: S603
        command,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        creationflags=no_window,
        check=False,
    )
    return Result(done.returncode == 0, done.stdout.decode("utf-8", "replace").strip())


def _run_uv(command: List[str], env: Dict[str, str]) -> Result:
    """Run uv; after a certificate error again with Windows' certificates, where company proxies have theirs."""
    result = _run(command, env)
    if not result.ok and "certificate" in result.output.lower() and "UV_SYSTEM_CERTS" not in env:
        env["UV_SYSTEM_CERTS"] = "1"  # also for the commands after this one
        result = _run(command, env)
    return result


def _download_uv(work: Path) -> str:
    """uv.exe from its GitHub releases, checked against the published checksum.

    Windows' own curl and tar do the work, so the program needs no network modules.
    """
    machine = "aarch64" if platform.machine().upper() == "ARM64" else "x86_64"
    name = f"uv-{machine}-pc-windows-msvc.zip"
    system = Path(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32")
    for file in (name, f"{name}.sha256"):
        command = [str(system / "curl.exe"), "--fail", "--silent", "--show-error", "--location"]
        command += ["--output", str(work / file), UV_ADDRESS + file]
        done = _run(command, dict(os.environ))
        if not done.ok and "curl: (35)" in done.output:
            # The certificates of company proxies often do not name where to ask whether they were withdrawn.
            # Only then, as older versions of Windows' curl do not know the option.
            done = _run([*command, "--ssl-revoke-best-effort"], dict(os.environ))
        if not done.ok:
            raise OSError(f"uv, which installs the packages, could not be downloaded: {done.output}")
    expected = (work / f"{name}.sha256").read_text(encoding="utf-8").split()[0].lower()
    if hashlib.sha256((work / name).read_bytes()).hexdigest() != expected:
        raise OSError("The downloaded uv does not match its published checksum.")
    target = work / "uv"
    target.mkdir()
    done = _run([str(system / "tar.exe"), "-xf", str(work / name), "-C", str(target)], dict(os.environ))
    found = next(target.rglob("uv.exe"), None)
    if found is None:
        raise OSError(f"The downloaded uv could not be unpacked: {done.output}")
    return str(found)


def _copy_library(python: Path, folder: Path) -> None:
    """Keep the standard library: the program contains only the parts it uses itself."""
    if (folder / "python-dlls").is_dir():
        return
    shutil.copytree(str(python / "Lib"), str(folder / "python"), ignore=shutil.ignore_patterns(*_UNUSED))
    shutil.copytree(
        str(python / "DLLs"),
        str(folder / "python-dlls"),
        ignore=shutil.ignore_patterns("tcl*", "tk*", "_test*", "_tkinter*"),
    )
