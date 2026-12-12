"""Build a small probe with every compilation preset and start each build.

    test_compilation_presets.bat                    every preset of compilation/presets.json
    test_compilation_presets.bat standalone gui     only these presets
    test_compilation_presets.bat --keep             keep the builds (code/pyapp/compilation/output/windows/preset-test)

Each build uses the preset's own options (not settings.json) with the app's Python and the preset's
compiler (Nuitka or PyInstaller), the same way compile-app does. The probe writes a file and exits,
so a build passes when its .exe starts and finishes on this PC. Nuitka needs a C compiler or
downloads one and takes minutes per preset (repeated builds are faster through its cache).
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Dict, List, Optional

import _ui
from _paths import CODE_DIR, VENV_PYTHON

sys.path.insert(0, str(CODE_DIR))
from pyapp.DONT_CHANGE.scripts.dev_tools import compilation

PROBE = """import os
import sys
from pathlib import Path

Path(os.environ["PYAPP_PRESET_PROBE"]).write_text("ok " + sys.version.split()[0], encoding="utf-8")
print("probe ok")
"""
RUN_TIMEOUT_SECONDS = 120


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("presets", nargs="*", help="preset names (default: all)")
    parser.add_argument("--keep", action="store_true", help="keep the builds")
    arguments = parser.parse_args(argv)
    presets = arguments.presets or list(compilation._presets())
    _ui.heading("Test the compilation presets")
    _ui.fields([("Presets", ", ".join(presets)), ("Python", VENV_PYTHON)])
    if not VENV_PYTHON.is_file():
        _ui.error("The app's environment is missing. Run Setup first.")
        return 2
    results: List[List[str]] = []
    with tempfile.TemporaryDirectory(prefix="pyapp_presets_") as folder:
        work = Path(folder)
        output = work / "builds"
        output.mkdir()
        if arguments.keep:
            output = compilation.OUTPUT / "windows" / "preset-test"
            compilation.reserve_output(output)
        probe = work / "probe.py"
        probe.write_text(PROBE, encoding="utf-8")
        # Only preset defaults: a missing settings file.
        no_settings = work / "no_settings.json"
        builds: Dict[str, compilation.BuildOptions] = {}
        for name in presets:
            try:
                builds[name] = compilation.load_options(name, None, None, config=no_settings)
            except Exception as error:  # a broken preset is a result, not a crash of the whole run
                results.append([name, "", f"invalid preset: {error}"])
        # One temporary installation per compiler, shared by its presets.
        for backend in compilation.BACKENDS:
            names = [name for name, build in builds.items() if build.backend == backend]
            if names:
                with compilation.temporary_compiler(str(VENV_PYTHON), backend, fallback_dir=work) as env:
                    results.extend(_test_preset(name, builds[name], probe, output / name, env) for name in names)
    _ui.heading("Result")
    _ui.table(("preset", "build", "result"), [(name, seconds, result) for name, seconds, result in results])
    _ui.blank_line()
    failed = [name for name, _, result in results if result != "passed"]
    if failed:
        _ui.error("Failed: " + ", ".join(failed))
        return 1
    _ui.success("Every preset builds and its program starts.")
    return 0


# --- Private helpers ---


def _test_preset(
    name: str, build: compilation.BuildOptions, probe: Path, output: Path, env: Dict[str, str]
) -> List[str]:
    """[name, build time, result] for one preset: build the probe, start it, check what it wrote."""
    _ui.step(f"Building with the preset {name} ({compilation.BACKENDS[build.backend][1]}) ...")
    started = time.monotonic()
    # No questions while building, e.g. whether Nuitka may download a C compiler.
    extra = [*build.extra_args, "--assume-yes-for-downloads"] if build.backend == "nuitka" else build.extra_args
    command = compilation.build_command(
        str(VENV_PYTHON), probe, build.mode, build.variant == "terminal", extra, output, build.backend
    )
    # The app's Python runs the compiler with the preset's fixed options.
    built = subprocess.run(command, cwd=probe.parent, env=env, stdin=subprocess.DEVNULL, check=False)  # noqa: S603
    seconds = f"{time.monotonic() - started:.0f} s"
    if built.returncode:
        return [name, seconds, f"build failed (exit code {built.returncode})"]
    programs = [path for path in compilation.built_programs(output) if path.name == "probe.exe"]
    if not programs:
        return [name, seconds, "no probe.exe in the build"]
    marker = probe.parent / f"{name}.txt"
    try:
        # The program this run has just built.
        ran = subprocess.run(  # noqa: S603
            [str(programs[0])],
            env={**os.environ, "PYAPP_PRESET_PROBE": str(marker)},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=RUN_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return [name, seconds, f"program did not finish in {RUN_TIMEOUT_SECONDS} s"]
    if ran.returncode or not marker.is_file() or not marker.read_text(encoding="utf-8").startswith("ok"):
        return [name, seconds, f"program failed (exit code {ran.returncode})"]
    return [name, seconds, "passed"]


if __name__ == "__main__":
    raise SystemExit(_ui.run(main))
