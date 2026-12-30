"""Windows bridge to isolated native Linux builds in WSL Ubuntu."""

from __future__ import annotations

import argparse
import ast
import datetime
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import List, Optional, Tuple

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.console_tools import (
    ANSI_CAUTION,
    finish_tool,
    print_choices,
    print_fields,
    print_heading,
    print_info,
    styled,
)
from pyapp.DONT_CHANGE.scripts.dev_tools.common import run_choice_menu
from pyapp.DONT_CHANGE.scripts.dev_tools.compiling import build_output, compilation, compile_presets
from pyapp.DONT_CHANGE.scripts.dev_tools.named_modules import OPTIONS, named_modules
from pyapp.DONT_CHANGE.scripts.errors import SetupError
from pyapp.DONT_CHANGE.scripts.settings.config import (
    all_packages,
    main_script_path,
    package_entries,
    project_source,
    requirements_file_path,
    settings,
)
from pyapp.DONT_CHANGE.scripts.settings.settings_validation import validate

# Everything the Linux tools need, installed together so that Linux asks for the password only once.
LINUX_PACKAGES = (
    "build-essential",
    "patchelf",
    "python3",
    "python3-tk",
    "curl",
    "ca-certificates",
    "git",
)
SETUP_HINT = "Linux command failed. Run setup-linux first; WSL installation may require a restart."

# Starts the program of a build archive ($1, script name $2) from a temporary folder in Linux.
RUN_ARCHIVE = """folder=$(mktemp -d) || exit 1
trap 'rm -rf "$folder"' EXIT
trap 'exit 130' INT TERM HUP
tar -xzf "$1" -C "$folder" || exit 1
program=$folder/$2.bin
[ -f "$program" ] || program=$folder/$2.dist/$2.bin
"$program"
"""


def wsl(distribution: str, arguments: List[str], capture: bool = False, *, failure: str = SETUP_HINT) -> str:
    """Pass arguments directly to WSL; never interpolate project paths into shell code."""
    try:
        executable = shutil.which("wsl.exe")
        if executable is None:
            raise SetupError("WSL is required. Install it with: wsl --install -d Ubuntu")
        result = subprocess.run(  # noqa: S603 - explicit WSL executable/argv, no Windows shell
            [executable, "--distribution", distribution, "--exec", *arguments],
            capture_output=capture,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as error:
        raise SetupError("WSL is required. Install it with: wsl --install -d Ubuntu") from error
    if result.returncode:
        raise SetupError(failure + "\n" + (result.stderr.strip() if capture else "See Linux output above."))
    return result.stdout.strip() if capture else ""


def linux_path(distribution: str, path: Path) -> str:
    return wsl(distribution, ["wslpath", "-a", "-u", str(path.resolve())], capture=True)


def cmd_setup_linux(arguments: List[str]) -> None:
    """Install build tools in WSL Ubuntu (may ask for your Linux password)."""
    parser = argparse.ArgumentParser(description=cmd_setup_linux.__doc__)
    parser.add_argument("--distribution", default="Ubuntu")
    parser.add_argument(
        "--install-wsl", action="store_true", help="install WSL/distro; run from an administrator terminal"
    )
    options = parser.parse_args(arguments)
    print_heading("Set up Linux compilation")
    if options.install_wsl:
        executable = shutil.which("wsl.exe")
        if executable is None:
            raise SetupError("WSL is unavailable. Enable Windows Subsystem for Linux in Windows Features first.")
        result = subprocess.run(  # noqa: S603 - explicit user-requested WSL installation
            [executable, "--install", "--distribution", options.distribution], check=False
        )
        if result.returncode:
            raise SetupError("WSL installation failed. Use an administrator terminal and see the Windows output above.")
        finish_tool("CHECK OUTPUT")
        print_info("Restart Windows if requested, finish Ubuntu's first-run user setup, then run setup-linux again.")
        return
    if _packages_installed(options.distribution):
        print_info("Already installed: " + ", ".join(LINUX_PACKAGES) + ".")
    else:
        _install_packages(options.distribution)
    print_info("Linux prerequisites ready. compile-linux installs the requested Linux Python and app packages.")


def _wsl_succeeds(distribution: str, arguments: List[str]) -> bool:
    """True when the Linux command runs and exits with 0; nothing is printed."""
    executable = shutil.which("wsl.exe")
    if executable is None:
        return False
    try:
        # Explicit WSL executable and argument list, no Windows shell.
        result = subprocess.run(  # noqa: S603
            [executable, "--distribution", distribution, "--exec", *arguments],
            capture_output=True,
            check=False,
            timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def _packages_installed(distribution: str) -> bool:
    script = 'for package; do [ "$(dpkg-query -W -f \'${db:Status-Status}\' "$package" 2>/dev/null)" = installed ] || exit 1; done'
    return _wsl_succeeds(distribution, ["sh", "-c", script, "sh", *LINUX_PACKAGES])


def _install_packages(distribution: str) -> None:
    """Install LINUX_PACKAGES with a single sudo: each WSL call is a new session that would ask again."""
    print_info("Installing Ubuntu packages: " + ", ".join(LINUX_PACKAGES) + ".")
    print_info("Linux asks once for your Linux password.")
    script = 'apt-get update && apt-get install -y "$@"'
    wsl(
        distribution,
        ["sudo", "sh", "-c", script, "sh", *LINUX_PACKAGES],
        failure="The Ubuntu packages could not be installed.",
    )


def _ask_yes(question: str) -> bool:
    from pyapp.DONT_CHANGE.scripts.console_tools import ask

    try:
        return ask(question + " [y/N]").strip().lower() in ("y", "yes")
    except (EOFError, KeyboardInterrupt):
        return False


def cmd_test_linux(arguments: List[str]) -> None:
    """Run main.py with Linux's own Python in WSL, without compiling. Offers to set up Linux if needed."""
    parser = argparse.ArgumentParser(description=cmd_test_linux.__doc__)
    parser.add_argument("--distribution", default="Ubuntu")
    options = parser.parse_args(arguments)
    distribution = options.distribution
    print_heading("Test the app on Linux (WSL)")
    # 1. WSL and the Linux distribution.
    if not _wsl_succeeds(distribution, ["true"]):
        print(styled(f"WSL with {distribution} is not ready on this PC.", ANSI_CAUTION))
        print_info(
            "Installation needs administrator rights and may require a restart and a Linux user name and password."
        )
        if not _ask_yes(f"Install WSL with {distribution} now?"):
            finish_tool("CANCELLED")
            print_info(f'Nothing was changed. Later: run "wsl --install -d {distribution}" as administrator.')
            return
        executable = shutil.which("wsl.exe")
        if executable is None:
            raise SetupError("WSL is unavailable. Turn on 'Windows Subsystem for Linux' in Windows Features first.")
        # The user asked for this installation; Windows asks for administrator rights itself.
        subprocess.run([executable, "--install", "--distribution", distribution], check=False)  # noqa: S603
        finish_tool("CHECK OUTPUT")
        print_info("When the installation has finished (and Windows has restarted, if it asked), run test-linux again.")
        return
    # 2. Python with tkinter inside Linux (the example app is a Tkinter window).
    if not _wsl_succeeds(distribution, ["python3", "-c", "import tkinter"]):
        print(styled("Linux needs Python 3 with tkinter.", ANSI_CAUTION))
        print_info("This also installs the Linux build tools, so you enter your Linux password only once.")
        print_info("Install command: sudo apt-get install " + " ".join(LINUX_PACKAGES))
        if not _ask_yes("Install them now (asks for your Linux password)?"):
            finish_tool("CANCELLED")
            print_info("Nothing was changed.")
            return
        _install_packages(distribution)
    s = settings()
    validate(s)
    if package_entries(s) or requirements_file_path(s):
        print_info(
            "Note: the app's packages are not installed in Linux. The fallback start uses Linux's own Python;\n"
            "install them there yourself (e.g. with pip or apt) if the app needs them."
        )
    # 3. The Linux start script, run inside WSL. On Windows 11, Linux windows show up like Windows ones.
    script = Path(paths.BACKEND_DIR) / "fallback_start" / "Start without launcher --LINUX.sh"
    print_info("Starting the app in Linux. Close its window (or press Ctrl+C here) to come back.")
    wsl(distribution, ["sh", linux_path(distribution, script)], failure="The app ended with an error in Linux.")
    print_info("The app ended in Linux.")


def cmd_run_linux_build(arguments: List[str]) -> None:
    """Start a finished Linux build in WSL. Asks which one if there are several."""
    parser = argparse.ArgumentParser(description=cmd_run_linux_build.__doc__)
    parser.add_argument("--distribution", default="Ubuntu")
    distribution = parser.parse_args(arguments).distribution
    print_heading("Test a Linux build (WSL)")
    archives = _linux_archives()
    if not archives:
        print(styled("There is no Linux build yet.", ANSI_CAUTION))
        print_info("Build a folder or single executable in the Linux build tools first.")
        finish_tool("CHECK OUTPUT")
        return
    archive = archives[0]
    if len(archives) > 1:
        width = max(len(path.parent.name) for path in archives)
        print_choices(f"{path.parent.name.ljust(width)}  {_build_details(path)}" for path in archives)
        choice = build_output._numbered_choice("Choose a build (Enter = back):", len(archives))
        if choice is None:
            finish_tool("CANCELLED")
            return
        archive = archives[choice - 1]
    if not _wsl_succeeds(distribution, ["true"]):
        raise SetupError(f"WSL with {distribution} is not ready. Run setup-linux first.")
    print_fields([("Build", archive.parent.name), ("Details", _build_details(archive))])
    print_info("Starting the build in Linux. Close its window (or press Ctrl+C here) to come back.")
    script_name = archive.name.rpartition("-linux-")[0]
    wsl(
        distribution,
        ["sh", "-c", RUN_ARCHIVE, "sh", linux_path(distribution, archive), script_name],
        failure="The Linux build ended with an error.",
    )
    print_info("The app ended in Linux.")


def _linux_archives() -> List[Path]:
    """The archives of all finished Linux builds, newest first."""
    archives = (build_output.OUTPUT / "linux").glob("*/*-linux-*.tar.gz")
    return sorted(archives, key=lambda path: path.stat().st_mtime, reverse=True)


def _build_details(archive: Path) -> str:
    """The format and time of a build, e.g. "single executable, built 2026-12-21 20:15"."""
    try:
        mode = json.loads((archive.parent / "build-info.json").read_text(encoding="utf-8")).get("mode")
    except (OSError, ValueError, AttributeError):
        mode = None
    kind = {"standalone": "folder executable, ", "onefile": "single executable, "}.get(str(mode), "")
    built = datetime.datetime.fromtimestamp(archive.stat().st_mtime).astimezone()
    return f"{kind}built {built:%Y-%m-%d %H:%M}"


def linux_menu_groups() -> List[Tuple[str, List[Tuple[str, str, str]]]]:
    """Group the presets Linux can build by output format: (title, [(preset, label, description)])."""
    presets = compile_presets.all_presets()
    base = compile_presets.base_presets()
    formats = {"standalone": "Folder executable", "onefile": "Single executable"}
    rows: List[Tuple[str, bool, Tuple[str, str, str]]] = []
    for name in compile_presets.menu_order(presets, base):
        try:
            mode = _linux_options(name, None).mode
        except SetupError:
            continue  # a Windows preset
        row = (name, compile_presets.menu_label(name, base), str(presets[name].get("description", "")))
        rows.append((mode, name not in base, row))
    groups = [
        (
            f"Linux {title} · {'Custom' if custom else 'Presets'}",
            [row for row_mode, row_custom, row in rows if (row_mode, row_custom) == (mode, custom)],
        )
        for mode, title in formats.items()
        for custom in (False, True)
    ]
    return [group for group in groups if group[1]]


def cmd_compile_linux(arguments: List[str]) -> None:
    """Build a Linux version of the app in WSL; the result is an archive to copy to Linux."""
    parser = argparse.ArgumentParser(description=cmd_compile_linux.__doc__)
    parser.add_argument("--distribution", default="Ubuntu")
    parser.add_argument("--preset")
    parser.add_argument("--mode", choices=("standalone", "onefile"))
    parser.add_argument("--on-existing", choices=build_output.REBUILD_ACTIONS, default="replace")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--choose", action="store_true", help=argparse.SUPPRESS)
    options = parser.parse_args(arguments)
    if options.choose and options.preset is None:
        run_choice_menu(
            lambda: compilation.choose_build_preset(
                compile_presets.LINUX_CONFIG, lambda name: _is_linux_preset(name, options.mode), mode=options.mode
            ),
            lambda preset: _compile_linux(options, preset),
        )
    else:
        _compile_linux(options, options.preset)


def _imports_tkinter(sources: List[Path]) -> bool:
    for source in sources:
        try:
            tree = ast.parse(source.read_bytes())
        except (SyntaxError, ValueError):
            continue  # the compiler reports it if the app uses this file
        for node in ast.walk(tree):
            names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else []
            if isinstance(node, ast.ImportFrom) and not node.level:
                names = [node.module or ""]
            if any(name.partition(".")[0] == "tkinter" for name in names):
                return True
    return False


def _is_linux_preset(preset: str, mode: Optional[str]) -> bool:
    try:
        _linux_options(preset, mode)
    except SetupError:
        return False
    return True


def _linux_options(preset: Optional[str], mode: Optional[str]) -> compile_presets.BuildOptions:
    build = compile_presets.load_options(preset, mode, None, compile_presets.LINUX_CONFIG)
    if build.backend != "nuitka":
        raise SetupError("Linux builds use Nuitka; choose a preset without a PyInstaller backend.")
    if build.variant != "terminal":
        raise SetupError("Linux builds use terminal mode. Launch GUI apps from your Linux desktop as appropriate.")
    if any(arg.startswith(("--windows-", "--msvc", "--mingw")) for arg in build.extra_args):
        raise SetupError("Remove Windows-only options from the Linux build settings or the selected preset.")
    return build


def _compile_linux(options: argparse.Namespace, preset: Optional[str]) -> None:
    build = _linux_options(preset, options.mode)
    app = settings()
    validate(app)
    print_heading("Compile Linux app")
    print_info(f"WSL: {options.distribution}; Python: {app.python_version}; preset: {build.preset}; mode: {build.mode}")
    print_info("Linux settings: " + compile_presets.settings_source(compile_presets.LINUX_CONFIG))
    if options.dry_run:
        print_info("Nuitka options: " + subprocess.list2cmdline(build.extra_args))
        return
    root = build_output.OUTPUT
    destination = build_output.select_build_output(build, options.on_existing, platform="linux")
    if destination is None:
        return
    target, replace = destination
    if replace:
        print_fields([("Output", target), ("Replaces", styled("the previous build of this preset", ANSI_CAUTION))])
    build_output.reserve_output(target, replace=replace)
    distribution = options.distribution
    extra = []
    for argument in build.extra_args:
        mapped_argument = argument
        if argument.startswith(("--include-data-files=", "--include-data-dir=")):
            flag, source, destination = argument.split("=", 2)
            data = Path(source)
            if not data.is_absolute():
                data = Path(paths.PYTHON_SCRIPTS_DIR) / data
            mapped_argument = flag + "=" + linux_path(distribution, data) + "=" + destination
        extra.append(mapped_argument)
    sources = compilation.app_sources(Path(paths.PYTHON_SCRIPTS_DIR))
    extra += [OPTIONS["nuitka"] + module for module in named_modules(Path(main_script_path(app)), sources)]
    if _imports_tkinter(sources) and "--enable-plugin=tk-inter" not in extra:
        extra.append("--enable-plugin=tk-inter")  # bundles Tcl/Tk; without it the window cannot open
    # pyapp_api reads the app's settings by name and the shipped defaults as a file.
    defaults = Path(paths.DEFAULT_SETTINGS_PATH)
    extra += [
        "--include-module=pyapp.developer_settings",
        f"--include-data-files={linux_path(distribution, defaults)}=pyapp/DONT_CHANGE/data/{defaults.name}",
    ]
    # Without Setup's editable copy in code/, "import settings" gets the shipped defaults.
    user_defaults = Path(paths.BACKEND_DIR) / "default_settings.py"
    own_settings = Path(paths.PYTHON_SCRIPTS_DIR) / "settings.py"
    seed_settings = user_defaults.is_file() and not own_settings.exists()
    requirements = None if project_source(app) else requirements_file_path(app)
    job = {
        "python": app.python_version,
        "script": linux_path(distribution, Path(main_script_path(app))),
        "code": linux_path(distribution, Path(paths.PYTHON_SCRIPTS_DIR)),
        "output": linux_path(distribution, target),
        "mode": build.mode,
        "packages": all_packages(app) if project_source(app) else package_entries(app),
        "requirements": linux_path(distribution, Path(requirements)) if requirements else "",
        "extra": extra,
        "settings": linux_path(distribution, user_defaults) if seed_settings else "",
    }
    worker = Path(__file__).with_name("linux_worker.py")
    # WSL cannot access Windows TEMP reliably on all installations; use marked project output.
    with tempfile.TemporaryDirectory(prefix=".linux-job-", dir=root) as temporary:
        job_path = Path(temporary) / "job.json"
        job_path.write_text(json.dumps(job), encoding="utf-8")
        wsl(
            distribution,
            ["python3", linux_path(distribution, worker), linux_path(distribution, job_path)],
            failure="The Linux build failed. If a tool is missing, run setup-linux first.",
        )
    archive = next((path for path in target.glob("*.tar.gz") if path.is_file()), None)
    if archive is None:
        print()
        raise SetupError(f"The compiler finished without the expected Linux archive in {target}.")
    compilation.print_build_result(build.preset, "Nuitka", "Linux archive to share", archive)
    report = target / "compilation-report.xml"
    if report.is_file():
        print_fields([("Report beside the archive", report.name)])
    print()
    if build.mode == "standalone":
        print_info("Extract the archive on Linux. Keep the whole app folder together.")
    else:
        print_info("Extract the archive on Linux and run the executable.")
    finish_tool("DONE", folder=archive, open_folder=build.open_folder)
