"""Run the Linux shell tests, fallback start and both Linux build formats in WSL or on Linux.

    test_linux.bat                         all checks, including folder and single executable
    test_linux.bat --distribution Debian   another WSL distribution
    test_linux.bat --no-build              shell tests and fallback start (seconds, no internet)
    python3 test_linux.py --no-build       the same on Linux itself, as on GitHub

The fallback start runs `sh "Start without launcher --LINUX.sh"`, as its README tells Linux users,
from a copy in Linux's own file system (a folder with spaces) with a probe as main.py: it must run on
Linux's Python with the settings' arguments and the launcher's variables. The build runs the
compile-linux worker (uv, Python and Nuitka in a cache in Linux; minutes and internet the first time)
on a probe and starts the program from its archive. Nothing is installed with sudo: a missing WSL,
Python or build tool fails with the command that fixes it.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional

import _ui
from _paths import CODE_DIR

SHELL_FILE = "Start without launcher --LINUX.sh"
FALLBACK_HELPER = "DONT_CHANGE/scripts/actions/start_without_launcher.py"
WORKER = CODE_DIR / "pyapp/DONT_CHANGE/scripts/dev_tools/compiling/linux_worker.py"
# Prints what the start gave it on one line, for the fallback start and the built program alike.
PROBE = """import json, os, sys
print("PROBE " + json.dumps({"platform": sys.platform, "args": sys.argv[1:],
      "program": os.environ.get("PROGRAM_NAME"), "cwd": os.getcwd()}), flush=True)
"""
# Arguments with a space and a non-ASCII letter; main_script_path keeps the Windows separator
# that settings written on Windows have.
SETTINGS = 'program_name = "Linux probe"\nmain_script_path = "..\\\\main.py"\nmain_args = ["one two", "ä"]\n'
START_TIMEOUT_SECONDS = 120
BUILD_TIMEOUT_SECONDS = 1800


def check_linux_shell_tests(distribution: str) -> None:
    """Run the tests that need a POSIX host: the fallback start, pyapp_api and the user's data folder."""
    folder = Path(__file__).resolve().parents[1] / "tests" / "src"
    for name, selected in (
        ("test_fallback.py", "test_linux_shell_"),
        ("test_app_api.py", "LinuxApiTests"),
        ("test_user_state.py", "test_linux_"),
    ):
        output = run_linux(
            distribution,
            ["python3", "-B", linux_path(distribution, folder / name), "-v", "-k", selected],
            include_stderr=True,  # unittest writes its report to stderr even on success.
        )
        _ui.info(output)
        if not re.search(r"^Ran [1-9]\d* tests? ", output, re.MULTILINE) or "skipped=" in output:
            raise RuntimeError(f"The Linux tests of {name} did not all run.")


def check_fallback_start(distribution: str, linux_temp: str) -> None:
    """Run the Linux shell start from a copy of its files and check what the probe received."""
    with tempfile.TemporaryDirectory(prefix="pyapp-linux-") as folder:
        code = Path(folder) / "code"
        pyapp = code / "pyapp"
        (pyapp / "fallback_start").mkdir(parents=True)
        (pyapp / FALLBACK_HELPER).parent.mkdir(parents=True)
        source = CODE_DIR / "pyapp"
        shutil.copyfile(source / "fallback_start" / SHELL_FILE, pyapp / "fallback_start" / SHELL_FILE)
        shutil.copyfile(source / FALLBACK_HELPER, pyapp / FALLBACK_HELPER)
        (pyapp / "developer_settings.py").write_text(SETTINGS, encoding="utf-8")
        (code / "main.py").write_text(PROBE, encoding="utf-8")
        project = linux_temp + "/my app"
        run_linux(distribution, ["mkdir", "-p", project])
        run_linux(distribution, ["cp", "-r", linux_path(distribution, code), project])
    result = run_linux(
        distribution,
        ["sh", f"{project}/code/pyapp/fallback_start/{SHELL_FILE}", "extra"],
        timeout=START_TIMEOUT_SECONDS,
    )
    probe = _probe_output(result)
    expected = {
        "platform": "linux",
        "args": ["one two", "ä", "extra"],
        "program": "Linux probe",
        "cwd": f"{project}/code",
    }
    if probe != expected:
        raise RuntimeError(f"The fallback start gave the app {probe}, expected {expected}.\n{result}")
    _ui.success("The Linux fallback start runs the app with its settings.")


def check_build(distribution: str, linux_temp: str) -> None:
    """Build and launch both formats, testing custom data inclusion in the onefile build."""
    missing = [tool for tool in ("gcc", "patchelf", "curl") if not _found(distribution, tool)]
    if missing:
        raise RuntimeError(
            "Missing in Linux: "
            + ", ".join(missing)
            + ". Run the setup-linux dev tool once (asks for your Linux password)."
        )
    # Imported only here: the launcher's settings are made for Windows, and only the build needs them.
    sys.path.insert(0, str(CODE_DIR))
    from pyapp.DONT_CHANGE.scripts.settings.config import settings

    python = settings().python_version
    for mode in ("standalone", "onefile"):
        _check_build_mode(distribution, linux_temp, python, mode)


def _check_build_mode(distribution: str, linux_temp: str, python: str, mode: str) -> None:
    build = f"{linux_temp}/build {mode}"
    output = build + "/output"
    run_linux(distribution, ["mkdir", "-p", output])
    bundled = mode == "onefile"
    packages: List[str] = []
    job = {
        "python": python,
        "script": build + "/probe.py",
        "code": build,
        "output": output,
        "mode": mode,
        "packages": packages,
        "requirements": "",
        "extra": [f"--include-data-files={build}/message.txt=assets/message.txt"] if bundled else [],
    }
    probe_source = PROBE
    if bundled:
        probe_source += (
            "from pathlib import Path\n"
            'assert Path(__file__).with_name("assets").joinpath("message.txt").read_text() == "bundled data"\n'
        )
    with tempfile.TemporaryDirectory(prefix="pyapp-linux-") as folder:
        (Path(folder) / "probe.py").write_text(probe_source, encoding="utf-8")
        (Path(folder) / "job.json").write_text(json.dumps(job), encoding="utf-8")
        (Path(folder) / "message.txt").write_text("bundled data", encoding="utf-8")
        shutil.copyfile(WORKER, Path(folder) / WORKER.name)
        for name in ("probe.py", "job.json", "message.txt", WORKER.name):
            run_linux(distribution, ["cp", linux_path(distribution, Path(folder) / name), build])
    _ui.step(f"Building a {mode} probe with Python {python} and Nuitka in Linux ...")
    run_linux(distribution, ["python3", f"{build}/{WORKER.name}", f"{build}/job.json"], timeout=BUILD_TIMEOUT_SECONDS)
    archives = run_linux(distribution, ["find", output, "-maxdepth", "1", "-name", "*.tar.gz"]).splitlines()
    if len(archives) != 1:
        raise RuntimeError(f"Expected one archive in {output}, found {archives}.")
    unpacked = build + "/unpacked"
    run_linux(distribution, ["mkdir", "-p", unpacked])
    run_linux(distribution, ["tar", "-xzf", archives[0], "-C", unpacked])
    program = unpacked + ("/probe.dist/probe.bin" if mode == "standalone" else "/probe.bin")
    probe = _probe_output(
        run_linux(distribution, ["env", "-i", "PATH=/usr/bin:/bin", program, "built"], timeout=START_TIMEOUT_SECONDS)
    )
    if probe.get("platform") != "linux" or probe.get("args") != ["built"]:
        raise RuntimeError(f"The built program reported {probe}.")
    _ui.success(f"The Linux {mode} build runs from its extracted archive.")


def run_linux(
    distribution: str, arguments: List[str], timeout: float = 120, check: bool = True, *, include_stderr: bool = False
) -> str:
    """Run a command in WSL, or directly on Linux, and return its output; RuntimeError when it fails."""
    command = arguments
    if not _on_linux():
        # An argument list for wsl.exe --exec: no Windows or Linux shell reads the paths.
        executable = shutil.which("wsl.exe")
        if executable is None:
            raise RuntimeError("WSL is missing. As administrator: wsl --install -d Ubuntu")
        command = [executable, "--distribution", distribution, "--exec", *arguments]
    try:
        result = subprocess.run(  # noqa: S603
            command,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"Linux command {arguments[0]} took longer than {timeout:.0f} s.") from exc
    if check and result.returncode:
        raise RuntimeError(
            f"Linux command {arguments[0]} failed (exit code {result.returncode}):\n"
            + (result.stdout + result.stderr).strip()[-3000:]
        )
    return (result.stdout + result.stderr if include_stderr else result.stdout).strip()


def linux_path(distribution: str, path: Path) -> str:
    """The path of a Windows file in WSL; on Linux the resolved path."""
    if _on_linux():
        return str(path.resolve())
    return run_linux(distribution, ["wslpath", "-a", "-u", str(path.resolve())])


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--distribution", default="Ubuntu", help="the WSL distribution (default Ubuntu)")
    parser.add_argument(
        "--no-build", action="store_true", help="run the shell tests and fallback start without building"
    )
    arguments = parser.parse_args(argv)
    distribution = arguments.distribution
    if _on_linux():
        _ui.heading("Linux")
    else:
        _ui.heading("Linux in WSL")
        _ui.fields([("Distribution", distribution)])
    try:
        run_linux(distribution, ["python3", "-c", "import sys; sys.exit(sys.version_info < (3, 8))"])
    except RuntimeError:
        if _on_linux():
            _ui.error("python3 is missing or older than 3.8.")
            return 1
        _ui.error(
            f"WSL with {distribution} and its python3 (3.8 or newer) is not ready. As administrator: "
            f"wsl --install -d {distribution}; then in Linux: sudo apt-get install python3"
        )
        return 1
    linux_temp = run_linux(distribution, ["mktemp", "-d"])
    try:
        _ui.step("Running the Linux shell tests ...")
        check_linux_shell_tests(distribution)
        _ui.step("Starting the app through the Linux fallback start ...")
        check_fallback_start(distribution, linux_temp)
        if not arguments.no_build:
            check_build(distribution, linux_temp)
    except RuntimeError as error:
        _ui.error(str(error))
        return 1
    finally:
        run_linux(distribution, ["rm", "-rf", linux_temp], check=False)
    _ui.success("Linux works.")
    return 0


# --- Private helpers ---


def _on_linux() -> bool:
    return sys.platform == "linux"


def _found(distribution: str, tool: str) -> bool:
    return bool(run_linux(distribution, ["which", tool], check=False))


def _probe_output(output: str) -> Dict[str, object]:
    for line in output.splitlines():
        if line.startswith("PROBE "):
            return json.loads(line[len("PROBE ") :])
    raise RuntimeError("The probe did not run. Output:\n" + output[-3000:])


if __name__ == "__main__":
    raise SystemExit(_ui.run(main))
