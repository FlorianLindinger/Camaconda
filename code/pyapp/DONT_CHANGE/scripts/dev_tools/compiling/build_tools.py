"""Nuitka and PyInstaller for one build, without installing them in the app's environment."""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Dict, Generator, List, Optional, Sequence, Tuple

from pyapp.DONT_CHANGE.scripts.console_tools import print_info
from pyapp.DONT_CHANGE.scripts.dev_tools.common import normalized
from pyapp.DONT_CHANGE.scripts.dev_tools.compiling import compile_presets
from pyapp.DONT_CHANGE.scripts.dev_tools.compiling.build_output import OUTPUT
from pyapp.DONT_CHANGE.scripts.env.uv import run_uv
from pyapp.DONT_CHANGE.scripts.errors import SetupError


def installed_packages(python: str) -> Dict[str, str]:
    """Inspect the managed interpreter without importing third-party packages."""
    program = (
        "import json; from importlib.metadata import distributions; "
        "print(json.dumps({d.metadata['Name']:d.version for d in distributions() if d.metadata['Name']}))"
    )
    result = subprocess.run(  # noqa: S603 - fixed metadata query in the managed interpreter
        [python, "-X", "utf8", "-c", program], capture_output=True, text=True, encoding="utf-8", check=False
    )
    if result.returncode:
        raise SetupError("Cannot inspect installed packages before compilation.\n" + result.stderr.strip())
    try:
        values = json.loads(result.stdout)
    except ValueError as error:
        raise SetupError("The managed interpreter did not return valid package metadata.") from error
    if not isinstance(values, dict):
        raise SetupError("The managed interpreter did not return a package-version mapping.")
    installed: Dict[str, str] = {}
    for name, version in values.items():
        if not isinstance(name, str) or not isinstance(version, str):
            raise SetupError("Invalid package name/version in managed interpreter metadata.")
        installed[normalized(name)] = version
    return installed


@contextlib.contextmanager
def temporary_compiler(
    python: str, backend: str = "nuitka", *, fallback_dir: Optional[Path] = None
) -> Generator[Dict[str, str], None, None]:
    """Expose build tools for one invocation without installing/uninstalling in the app venv.

    Existing distributions constrain the temporary resolution, keeping overlapping app
    dependencies at their installed versions. They go to the PC's temp folder (OUTPUT if that
    fails unless the caller supplies another fallback). The caller creates the fallback folder.
    """
    packages, name = compile_presets.BACKENDS[backend]
    installed = installed_packages(python)
    env = os.environ.copy()
    if all(package in installed for package in packages):
        print_info(f"Using the existing {name} build packages; no temporary installation needed.")
        yield env
        return
    print_info(f"Installing temporary {name} build packages; the app environment stays unchanged.")
    temporary = _install_build_packages(backend, python, packages, installed, fallback_dir or OUTPUT)
    target = temporary / "packages"
    try:
        env["PYTHONPATH"] = str(target) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        yield env
    finally:
        print_info(f"Removing temporary {name} build packages.")
        shutil.rmtree(temporary, ignore_errors=True)


def lto_options(python: str, extra: List[str], env: Dict[str, str]) -> Tuple[List[str], Dict[str, str]]:
    """Make ``--lto=yes`` work with zig, the C compiler Nuitka downloads for Python 3.13 and newer.

    Parameters
    ----------
    python
        The interpreter that runs Nuitka.
    extra
        The build's Nuitka options. Without ``--lto=yes`` nothing changes.
    env
        The environment Nuitka runs in, with Nuitka on its PYTHONPATH.

    Returns
    -------
    The options and the environment to build with; the arguments are not modified.

    Notes
    -----
    With ``-flto`` zig also links its own C runtime that way, which fails with undefined symbols
    (zig 0.17). ``-emit-llvm`` gives the linker the same input for the app's code only.
    """
    if not wants_lto(extra) or "-flto" in env.get("CCFLAGS", "") + env.get("CFLAGS", ""):
        return extra, env
    if not _nuitka_uses_zig(python, extra, env):
        return extra, env
    print_info("LTO with the zig compiler: the app's code is optimized as a whole, zig's C runtime is not.")
    return without_lto(extra), {**env, "CCFLAGS": f"{env.get('CCFLAGS', '')} -emit-llvm".strip()}


def wants_lto(extra: Sequence[str]) -> bool:
    """Whether the options force LTO; Nuitka uses the last --lto."""
    return [argument for argument in extra if argument.startswith("--lto=")][-1:] == ["--lto=yes"]


def without_lto(extra: Sequence[str]) -> List[str]:
    return [*(argument for argument in extra if not argument.startswith("--lto=")), "--lto=no"]


# --- Private helpers ---


def _install_build_packages(
    backend: str, python: str, packages: Sequence[str], installed: Dict[str, str], fallback_dir: Path
) -> Path:
    """Install the build packages into a new temporary folder; return that folder (packages in "packages").

    The PC's temp folder first: an interrupted build leaves nothing in the project, and it is usually
    on the drive of uv's cache. Use the caller's fallback if that fails. A failed attempt is removed.
    """
    for base in (None, fallback_dir):
        temporary: Optional[Path] = None
        try:
            temporary = Path(tempfile.mkdtemp(prefix=f".{backend}-build-", dir=base))
            constraints = temporary / "installed.txt"
            # Existing distributions keep overlapping app dependencies at their installed versions.
            constraints.write_text(
                "".join(f"{name}=={version}\n" for name, version in sorted(installed.items())), encoding="utf-8"
            )
            run_uv(
                [
                    "pip",
                    "install",
                    "--python",
                    python,
                    "--target",
                    str(temporary / "packages"),
                    "--constraint",
                    str(constraints),
                    *packages,
                ]
            )
            return temporary
        except BaseException as error:  # also Ctrl+C: never leave a half-filled folder behind
            if temporary is not None:
                shutil.rmtree(temporary, ignore_errors=True)
            if base is not None or not isinstance(error, (OSError, SetupError)):
                raise
            print_info(f"Could not install them in the temp folder ({error}); trying {fallback_dir} instead.")
    raise AssertionError("unreachable: the last attempt returns or raises")


def _nuitka_uses_zig(python: str, extra: Sequence[str], env: Dict[str, str]) -> bool:
    """Ask Nuitka which C compiler it would use. Unknown counts as no: a failed build is handled later."""
    choice = [argument for argument in extra if argument.startswith(("--zig", "--clang", "--mingw64", "--msvc"))]
    try:
        result = subprocess.run(  # noqa: S603 - fixed query in the managed interpreter
            [python, "-m", "nuitka", *choice, "--version"],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=120,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    text = result.stdout.decode("utf-8", "replace")
    if re.search(r"^Version C compiler: .*\(zig", text, re.MULTILINE):
        return True
    # Nothing installed yet: for these Python versions the build downloads zig, for older ones gcc.
    version = re.search(r"^Python: 3\.(\d+)", text, re.MULTILINE)
    return "Version C compiler: not found" in text and version is not None and int(version.group(1)) >= 13
