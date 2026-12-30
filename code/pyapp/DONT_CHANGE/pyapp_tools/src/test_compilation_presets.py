"""Build and launch the example for nuitka-exe and pyinstaller-exe and a probe for the other Windows presets.

    test_compilation_presets.bat                    every single-file preset of compilation/presets.json
    test_compilation_presets.bat nuitka-exe         only these presets
    test_compilation_presets.bat --keep             keep the builds (code/pyapp/compilation/output/preset-test)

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
from urllib.parse import urlsplit
from urllib.request import urlopen

import _background
import _defender
import _parallel
import _ui
from _hidden_desktop import hidden
from _paths import CODE_DIR, VENV_PYTHON

sys.path.insert(0, str(CODE_DIR))
from pyapp.DONT_CHANGE.scripts.dev_tools.compiling import (
    build_output,
    build_parts,
    build_tools,
    compilation,
    compile_presets,
)
from pyapp.DONT_CHANGE.scripts.standalone.processes import terminate_tree

PROBE = """import os
import sys
from pathlib import Path

if os.environ.get("PYAPP_BROWSER_TERMINAL_UI"):
    answer = input("Browser input? ")
    if answer != "4826":
        raise ValueError(f"Unexpected browser input: {answer!r}")
Path(os.environ["PYAPP_PRESET_PROBE"]).write_text("ok " + sys.version.split()[0], encoding="utf-8")
print("probe ok")
"""
RUN_TIMEOUT_SECONDS = 120
BUILD_MEMORY_GB = 1.5  # one build with its C compilers
GUI_PRESETS = ("nuitka-exe", "pyinstaller-exe")


def prepare_gui(work: Path) -> Path:
    """Build the shipped Tk example with a one-shot event loop smoke test."""
    gui = work / "gui"
    gui.mkdir()
    template = CODE_DIR / "pyapp/DONT_CHANGE/data/files/code"
    source = (template / "main.py").read_text(encoding="utf-8")
    if source.count("    root.mainloop()") != 1 or source.count("\n    main()\n") != 1:
        raise RuntimeError("Update the GUI smoke test for the example's new startup or event loop.")
    copy_launcher(gui)
    probe = gui / "probe.py"
    probe.write_text(
        source.replace(
            "    root.mainloop()",
            """    root.after(350, root.quit)
    root.mainloop()
    if not root.winfo_viewable() or len(frame.winfo_children()) < 5:
        raise RuntimeError("Example window or buttons missing")
    if state is None:
        raise RuntimeError("Example GUI state is unavailable")
    close()
    import os
    import sys
    from pathlib import Path
    Path(os.environ["PYAPP_PRESET_PROBE"]).write_text("ok " + sys.version.split()[0], encoding="utf-8")""",
        ).replace(
            "\n    main()\n",
            """
    try:
        main()
    except Exception:
        import os
        import traceback
        from pathlib import Path

        Path(os.environ["PYAPP_PRESET_PROBE"]).write_text(traceback.format_exc(), encoding="utf-8")
        raise SystemExit(1) from None
""",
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
    shutil.copyfile(launcher / "data/files/code/pyapp_api.py", app / "pyapp_api.py")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("presets", nargs="*", help="preset names (default: all)")
    parser.add_argument("--keep", action="store_true", help="keep the builds")
    arguments = parser.parse_args(argv)
    presets = arguments.presets or [
        name
        for name, value in compile_presets.base_presets().items()
        if isinstance(value, dict) and value.get("mode") == "onefile"
    ]
    _ui.heading("Test the compilation presets")
    _ui.fields([("Presets", ", ".join(presets)), ("Python", VENV_PYTHON)])
    if not VENV_PYTHON.is_file():
        _ui.error("The app's environment is missing. Run Setup first.")
        return 2
    results: List[List[str]] = []
    with tempfile.TemporaryDirectory(prefix="pyapp_presets_") as folder:
        work = Path(folder)
        _ui.info(f"Temporary builds: {work} ({shutil.disk_usage(work).free / 1024**3:.1f} GiB free)")
        saved = build_output.OUTPUT / "preset-test"
        if arguments.keep:
            build_output.reserve_output(saved)
        probe = work / "probe.py"
        probe.write_text(PROBE, encoding="utf-8")
        gui = prepare_gui(work) if any(name in GUI_PRESETS for name in presets) else probe
        # Only preset defaults: a missing settings file.
        no_settings = work / "no_settings.json"
        builds: Dict[str, compile_presets.BuildOptions] = {}
        for name in presets:
            try:
                selected = compile_presets.load_options(name, None, None, config=no_settings)
                if selected.mode != "onefile":
                    raise ValueError("the Windows preset check requires a single-file preset")
                builds[name] = selected
            except Exception as error:  # a broken preset is a result, not a crash of the whole run
                results.append([name, "", f"invalid preset: {error}"])
        # One temporary installation per compiler, shared by its presets.
        for backend in compile_presets.BACKENDS:
            names = [name for name, build in builds.items() if build.backend == backend]
            if not names:
                continue
            try:
                with build_tools.temporary_compiler(str(VENV_PYTHON), backend, fallback_dir=work) as env:

                    def build(name: str, env: Dict[str, str] = env) -> List[str]:
                        script = gui if name in GUI_PRESETS else probe
                        try:
                            # Release each build as soon as it is tested, including after a failed compilation.
                            target = (
                                contextlib.nullcontext(str(saved))
                                if arguments.keep
                                else tempfile.TemporaryDirectory(dir=work)
                            )
                            with target as directory:
                                output = Path(directory) / name
                                try:
                                    row = _test_preset(name, builds[name], script, output, env)
                                except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                                    return [name, "", _defender.describe(f"failed: {error}", output, error)]
                                if row[-1] != "passed":
                                    row[-1] = _defender.describe(row[-1], output)
                                return row
                        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                            return [name, "", f"failed: {error}"]

                    # The first one alone: it downloads what the compiler needs and fills its cache.
                    results.append(build(names[0]))
                    # Then two at a time: more would only wait for the same processors.
                    half = max(1, _background.processors() // 2)
                    results += _parallel.run_jobs(
                        [_parallel.Job(name, partial(build, name), BUILD_MEMORY_GB, half) for name in names[1:]]
                    )
            except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                results.extend([name, "", f"compiler unavailable: {error}"] for name in names)

    def blocked(result: str) -> bool:
        return result.startswith(_defender.BLOCKED)

    _ui.heading("Result")
    _ui.table(
        ("preset", "build", "result"),
        [
            (name, seconds, _ui.check_result(result if result == "passed" or blocked(result) else f"FAILED: {result}"))
            for name, seconds, result in results
        ],
    )
    _ui.blank_line()
    failed = [name for name, _, result in results if result != "passed"]
    if any(blocked(result) for _, _, result in results):
        _ui.warn(_defender.EXPLANATION)
    if failed:
        _ui.error("Failed or blocked: " + ", ".join(failed))
        return 1
    _ui.success("Every preset builds and its program starts.")
    return 0


# --- Private helpers ---


def _test_preset(
    name: str, build: compile_presets.BuildOptions, probe: Path, output: Path, env: Dict[str, str]
) -> List[str]:
    """[name, build time, result] for one preset: build the probe, start it, check what it wrote."""
    _ui.step(f"Building with the preset {name} ({compile_presets.BACKENDS[build.backend][1]}) ...")
    started = time.monotonic()
    # No questions while building, e.g. whether Nuitka may download a C compiler.
    extra = [*build.extra_args, "--assume-yes-for-downloads"] if build.backend == "nuitka" else build.extra_args
    if build.backend == "nuitka" and not any(arg.startswith(("--jobs", "-j")) for arg in extra):
        # Each concurrent C compiler can allocate hundreds of MB, especially for the GUI.
        extra.append("--jobs=2")
    if name == "nuitka-exe":
        extra = [*extra, "--enable-plugin=tk-inter"]
    extra, env = build_tools.lto_options(str(VENV_PYTHON), extra, env)
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        if name in GUI_PRESETS or build.variant == "browser":
            env = env.copy()
            parts = build_parts.Parts(
                "probe",
                console=build.variant == "browser",
                user_state_id="probe",
                user_state_mode="portable",
                browser=build.variant == "browser",
            )
            extra = [
                *extra,
                *build_parts.add_to_build(parts, Path(folder), str(VENV_PYTHON), build.backend, env, extra),
            ]
        command = compilation.build_command(
            str(VENV_PYTHON),
            probe,
            build.variant != "no_terminal",
            extra,
            output,
            build.backend,
            browser=build.variant == "browser",
        )
        # Show output afterwards: another build may run at the same time.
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
    programs = [path for path in build_output.built_programs(output) if path.name == "probe.exe"]
    if not programs:
        return [name, seconds, "no probe.exe in the build"]
    marker = probe.parent / f"{name}.txt"
    run_env = {**os.environ, "PYAPP_PRESET_PROBE": str(marker)}
    try:
        if build.variant == "browser":
            _exercise_browser(programs[0], marker, run_env)
            return [name, seconds, "passed"]
        # The program this run has just built.
        ran = subprocess.run(  # noqa: S603
            [str(programs[0])],
            env=run_env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=RUN_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return [name, seconds, f"program did not finish in {RUN_TIMEOUT_SECONDS} s"]
    report = marker.read_text(encoding="utf-8") if marker.is_file() else ""
    if ran.returncode or not report.startswith("ok"):
        details = report or (ran.stderr or ran.stdout).decode("utf-8", "replace")
        if details.strip():
            _ui.info(f"Program output of {name}:\n{details.rstrip()}")
        return [name, seconds, f"program failed (exit code {ran.returncode})"]
    return [name, seconds, "passed"]


def _exercise_browser(program: Path, marker: Path, env: Dict[str, str]) -> None:
    """Fetch the packaged page and use its WebSocket to enter text into the compiled app."""
    from pyapp.DONT_CHANGE.browser_terminal.tests.test_host import PageClient

    url_file = marker.with_suffix(".url")
    opener = marker.with_suffix(".py")
    opener.write_text(
        "import sys\nfrom pathlib import Path\n"
        "target = Path(sys.argv[1])\n"
        "pending = target.with_suffix('.tmp')\n"
        "pending.write_text(sys.argv[2], encoding='ascii')\n"
        "pending.replace(target)\n",
        encoding="utf-8",
    )
    env["BROWSER"] = f'"{VENV_PYTHON.as_posix()}" "{opener.as_posix()}" "{url_file.as_posix()}" %s'
    with subprocess.Popen([str(program)], env=env, stdin=subprocess.DEVNULL) as process:  # noqa: S603
        try:
            deadline = time.monotonic() + 30
            while process.poll() is None and not url_file.is_file() and time.monotonic() < deadline:
                time.sleep(0.05)
            if not url_file.is_file():
                raise RuntimeError(f"Browser host did not open a URL (exit code {process.poll()})")
            url = url_file.read_text(encoding="ascii")
            address = urlsplit(url)
            if address.scheme != "http" or address.hostname != "127.0.0.1" or address.port is None:
                raise RuntimeError("The browser executable did not open a local terminal URL")
            with urlopen(url, timeout=10) as response:  # noqa: S310 - validated loopback URL
                if b"terminal.js" not in response.read():
                    raise RuntimeError("The browser executable did not serve its terminal page")
            with urlopen(url + "terminal.js", timeout=10) as response:  # noqa: S310 - same local server
                if not response.read():
                    raise RuntimeError("The browser executable did not serve its terminal JavaScript")
            page = PageClient(address.port, address.path + "ws")
            try:
                if page.status != 101:
                    raise RuntimeError(f"Browser connection failed (HTTP {page.status})")
                page.send({"t": "r", "c": 100, "r": 30})
                if not page.wait_for("Browser input?", 30):
                    raise RuntimeError(f"The compiled app did not prompt through the browser: {page.output!r}")
                page.send({"t": "i", "d": "4826\r"})
                if not page.wait_for("probe ok"):
                    raise RuntimeError(f"The compiled app did not receive browser input: {page.output!r}")
            finally:
                page.close()
            if process.wait(timeout=20) or not marker.is_file():
                raise RuntimeError("The compiled app did not exit successfully after browser input")
        finally:
            if process.poll() is None:
                terminate_tree(process.pid)


if __name__ == "__main__":
    _background.stay_in_background()
    raise SystemExit(_ui.run(hidden(main)))
