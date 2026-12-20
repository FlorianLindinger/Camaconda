"""Build and launch the example for nuitka-folder and pyinstaller-folder and a probe for the other presets.

    test_compilation_presets.bat                    every preset of compilation/presets.json
    test_compilation_presets.bat nuitka-exe         only these presets
    test_compilation_presets.bat --keep             keep the builds (code/pyapp/compilation/output/windows/preset-test)

Each build uses the preset's own options (not settings.json) with the app's Python and the preset's
compiler (Nuitka or PyInstaller), the same way compile-app does. The probe writes a file and exits,
so a build passes when its .exe starts and finishes on this PC. Nuitka needs a C compiler or
downloads one and takes minutes per preset (repeated builds are faster through its cache). After a
compiler's first build, two run at the same time when the memory allows.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import shutil
import subprocess
import sys
import tempfile
import time
from functools import partial
from pathlib import Path
from typing import Dict, List, Optional

import _parallel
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
BUILD_MEMORY_GB = 1.5  # one build with its C compilers


def prepare_gui(work: Path) -> Path:
    """Build the shipped Tk example with a one-shot event loop smoke test."""
    gui = work / "gui"
    gui.mkdir()
    template = CODE_DIR / "pyapp/DONT_CHANGE/data/project_files/code"
    source = (template / "main.py").read_text(encoding="utf-8")
    if source.count("    root.mainloop()") != 1:
        raise RuntimeError("Update the GUI smoke test for the example's new event loop.")
    copy_launcher(gui)
    probe = gui / "probe.py"
    probe.write_text(
        source.replace(
            "    root.mainloop()",
            """    root.after(350, root.quit)
    root.mainloop()
    if not root.winfo_viewable() or len(frame.winfo_children()) < 5:
        raise RuntimeError("Example window or buttons missing")
    root.destroy()
    import os
    import sys
    from pathlib import Path
    Path(os.environ["PYAPP_PRESET_PROBE"]).write_text("ok " + sys.version.split()[0], encoding="utf-8")""",
        ),
        encoding="utf-8",
    )
    return probe


def copy_launcher(app: Path) -> None:
    """Put pyapp_api and the parts of the launcher it needs into the code folder ``app``."""
    launcher, target = CODE_DIR / "pyapp/DONT_CHANGE", app / "pyapp/DONT_CHANGE"
    shutil.copytree(launcher / "scripts", target / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("app_api.py", "pyapp_settings.py"):
        shutil.copyfile(launcher / name, target / name)
    shutil.copyfile(launcher / "data/project_files/code/pyapp_api.py", app / "pyapp_api.py")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("presets", nargs="*", help="preset names (default: all)")
    parser.add_argument("--keep", action="store_true", help="keep the builds")
    arguments = parser.parse_args(argv)
    presets = arguments.presets or list(compilation._base_presets())
    _ui.heading("Test the compilation presets")
    _ui.fields([("Presets", ", ".join(presets)), ("Python", VENV_PYTHON)])
    if not VENV_PYTHON.is_file():
        _ui.error("The app's environment is missing. Run Setup first.")
        return 2
    results: List[List[str]] = []
    with tempfile.TemporaryDirectory(prefix="pyapp_presets_") as folder:
        work = Path(folder)
        _ui.info(f"Temporary builds: {work} ({shutil.disk_usage(work).free / 1024**3:.1f} GiB free)")
        saved = compilation.OUTPUT / "windows" / "preset-test"
        if arguments.keep:
            compilation.reserve_output(saved)
        probe = work / "probe.py"
        probe.write_text(PROBE, encoding="utf-8")
        gui_presets = ("nuitka-folder", "pyinstaller-folder")
        gui = prepare_gui(work) if any(name in gui_presets for name in presets) else probe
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
            if not names:
                continue
            try:
                with compilation.temporary_compiler(str(VENV_PYTHON), backend, fallback_dir=work) as env:

                    def build(name: str, env: Dict[str, str] = env) -> List[str]:
                        script = gui if name in gui_presets else probe
                        try:
                            # Release each build as soon as it is tested, including after a failed compilation.
                            target = (
                                contextlib.nullcontext(str(saved))
                                if arguments.keep
                                else tempfile.TemporaryDirectory(dir=work)
                            )
                            with target as directory:
                                return _test_preset(name, builds[name], script, Path(directory) / name, env)
                        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                            return [name, "", f"failed: {error}"]

                    # The first one alone: it downloads what the compiler needs and fills its cache.
                    results.append(build(names[0]))
                    # Then two at a time: more would only wait for the same processors.
                    half = max(1, (os.cpu_count() or 1) // 2)
                    results += _parallel.run_jobs(
                        [_parallel.Job(name, partial(build, name), BUILD_MEMORY_GB, half) for name in names[1:]]
                    )
            except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                results.extend([name, "", f"compiler unavailable: {error}"] for name in names)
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
    if build.backend == "nuitka" and not any(arg.startswith(("--jobs", "-j")) for arg in extra):
        # Each concurrent C compiler can allocate hundreds of MB, especially for the GUI.
        extra.append("--jobs=2")
    if name == "nuitka-folder":
        extra = [*extra, "--enable-plugin=tk-inter"]
    extra, env = compilation.lto_options(str(VENV_PYTHON), extra, env)
    command = compilation.build_command(
        str(VENV_PYTHON), probe, build.mode, build.variant == "terminal", extra, output, build.backend
    )
    # The app's Python runs the compiler with the preset's fixed options.
    # Its output is shown afterwards: another build may run at the same time.
    built = subprocess.run(  # noqa: S603
        command,
        cwd=probe.parent,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    _ui.info(f"Output of {name}:\n" + "\n".join(built.stdout.decode("utf-8", "replace").splitlines()))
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
