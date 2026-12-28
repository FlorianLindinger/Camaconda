"""Fallback start: run the app's main script without the launcher, for when the launcher is broken.

Started by "Start without launcher.cmd" or "Start without launcher --LINUX.sh" in code/pyapp/fallback_start.
The Windows script tries the app's environment before system Python; the Linux script uses its
python_command setting or system Python on PATH. This file is the
only one of DONT_CHANGE that must work: developer_settings.py is only read, never executed, and
the one launcher helper it uses (the place of the user's settings.py) is optional, so a broken
launcher or a mistake in the settings cannot stop this start.

What the launcher would add is missing on purpose: setup, installing or syncing packages, the
log and crash log, tracebacks reports, single-instance rules, the STOP shortcut and window styling.
Standard library only, and Python 3.8 compatible, because the global Python may be an old one.

Not run by entrypoint.py like the other actions. Keep the file at this path: the .cmd outside
DONT_CHANGE names it (FALLBACK_START_PATH in pyapp_settings.PROTECTED_PATHS), so projects that
update by replacing DONT_CHANGE still find it.
"""

from __future__ import annotations

import ast
import contextlib
import io
import os
import platform
import re
import subprocess
import sys
import sysconfig
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

LAUNCHER_DIR = Path(__file__).resolve().parents[2]  # pyapp/DONT_CHANGE
PYAPP_DIR = LAUNCHER_DIR.parent
SETTINGS_PATH = PYAPP_DIR / "developer_settings.py"
VENV_DIR = PYAPP_DIR / "generated" / ".venv"
ICON_PATH = PYAPP_DIR / "icons" / "icon.ico"
# Used when developer_settings.py lacks a setting or cannot be read at all.
DEFAULTS: Dict[str, object] = {
    "program_name": "App",
    "app_version": None,
    "python_version": "",
    "main_script_path": "..\\main.py",
    "working_directory": "",
    "main_args": [],
    "main_environment": {},
    "packages": "",
    "requirements_path": "",
    "user_settings_path": "..\\settings.py",
    "user_state_mode": "prompt_installed",
    "user_data_folder": "",
}
# Set by the fallback start scripts: chosen Python and state of the app's environment.
SOURCES = {
    "venv": "the app's environment",
    "py": "global default Python (py launcher)",
    "path": "global Python on PATH",
    "python3": "system Python (python3 on PATH)",
    "python": "system Python (python on PATH)",
    "configured": "Python selected by python_command in the Linux shell file",
}
VENV_STATES = {
    "missing": "the app's environment does not exist yet (Setup creates it)",
    "broken": "the app's environment exists, but its Python does not start (moved or removed base Python?)",
}

_interrupted: List[bool] = []  # not empty once Ctrl+C was pressed while the app ran
USE_COLOR = sys.stdout.isatty()
# Windows Terminal turns these escape sequences into clickable links; the classic console would not.
USE_LINKS = USE_COLOR and bool(os.environ.get("WT_SESSION"))


def style(text: str, code: str) -> str:
    return f"\x1b[{code}m{text}\x1b[0m" if USE_COLOR else text


def link(path: Path) -> str:
    """The path as text, clickable where the terminal supports it."""
    text = str(path)
    if not USE_LINKS or not path.is_absolute():
        return text
    # Characters such as "ü" must not be percent-encoded: Windows does not find the file then.
    uri = re.sub(
        r"(?:%[89A-F][0-9A-F])+", lambda part: os.fsdecode(bytes.fromhex(part[0].replace("%", ""))), path.as_uri()
    )
    return f"\x1b]8;;{uri}\x1b\\{text}\x1b]8;;\x1b\\"


def row(label: str, value: str, note: str = "") -> None:
    # Two spaces at least, so a long package name stays apart from its version.
    print(f"  {style(label.ljust(15), '90')}  {value}" + (f"  {style(note, '90')}" if note else ""))


def heading(text: str) -> None:
    print(f"\n {style(text, '1;36')}")


def warn(text: str) -> None:
    print(f"  {style('!', '1;33')} {text}")


def read_settings() -> Tuple[Dict[str, object], str]:
    """The plain values in developer_settings.py (the last assignment wins) and a problem, if any.

    Read with ast instead of importing: values that are expressions (e.g. f-strings) are skipped
    and fall back to DEFAULTS, and a file that does not even parse still allows a start.
    """
    values = dict(DEFAULTS)
    try:
        tree = ast.parse(SETTINGS_PATH.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError) as error:
        return values, f"{type(error).__name__}: {error}"
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            target, value = node.target, node.value
        else:
            continue
        if isinstance(target, ast.Name):
            with contextlib.suppress(ValueError):
                values[target.id] = ast.literal_eval(value)
    return values, ""


def requirement_names(text: str) -> List[str]:
    """Distribution names from requirements text: comments, options and version limits are left out."""
    names: List[str] = []
    for line in text.replace("\\\n", " ").splitlines():
        requirement = line.split("#")[0].strip()  # the name always comes before a comment or URL fragment
        match = re.match(r"[A-Za-z0-9][A-Za-z0-9._-]*", requirement)
        if match:
            names.append(match.group(0))
    return names


def installed_version(name: str) -> Optional[str]:
    try:
        from importlib import metadata
    except ImportError:  # Python 3.7 or older
        return None
    for candidate in (name, re.sub(r"[-_.]+", "-", name).lower()):
        try:
            return metadata.version(candidate)
        except metadata.PackageNotFoundError:
            continue
    return None


def text_setting(settings: Dict[str, object], name: str) -> str:
    value = settings.get(name)
    return value if isinstance(value, str) else str(DEFAULTS[name])


def configured_path(value: str) -> Path:
    """Accept the template's Windows separators on Linux while preserving native Windows paths."""
    if os.name != "nt":
        value = value.replace("\\", "/")
    return (PYAPP_DIR / value).resolve()


def user_settings_file(settings: Dict[str, object], program: str) -> Optional[Path]:
    """The editable file behind "import settings", created from the shipped defaults if missing.

    None when the app has no such file or its place cannot be found.
    """
    portable = configured_path(text_setting(settings, "user_settings_path"))
    if portable.name != "settings.py" or portable.is_file():
        return portable if portable.is_file() else None
    defaults = PYAPP_DIR / "default_settings.py"
    target = portable
    if "portable" not in text_setting(settings, "user_state_mode"):
        try:
            sys.path.append(str(PYAPP_DIR.parent))
            from pyapp.DONT_CHANGE.scripts.standalone.user_state import installed_directory

            target = installed_directory(program, text_setting(settings, "user_data_folder")) / portable.name
        except Exception as error:  # the launcher may be what is broken
            if defaults.is_file():
                warn(f'"import settings" cannot find the user settings ({type(error).__name__}: {error}).')
            return None
    if not target.is_file():
        if not defaults.is_file():
            return None
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as stream:
                stream.write(defaults.read_bytes())
        except OSError as error:
            warn(f"The user settings could not be created: {error}")
            if target == portable or text_setting(settings, "user_state_mode") == "installed":
                return None
            # As with the launcher, another folder is better than no settings.
            try:
                portable.write_bytes(defaults.read_bytes())
            except OSError:
                return None
            return portable
    return target


def enable_color_sequences() -> None:
    """Let the classic Windows console interpret color sequences (Windows Terminal always does)."""
    if os.name != "nt":
        return
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
    mode = ctypes.c_uint32()
    if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
        kernel32.SetConsoleMode(handle, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING


def main() -> int:
    # Redirected output (a pipe, a file) uses the legacy code page on older Pythons, which has no ✓
    # or ✗; a real console is UTF-8 already.
    if isinstance(sys.stdout, io.TextIOWrapper) and sys.stdout.encoding.lower().replace("-", "") != "utf8":
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if USE_COLOR:
        enable_color_sequences()
    settings, settings_problem = read_settings()
    program = text_setting(settings, "program_name")
    main_script = configured_path(text_setting(settings, "main_script_path"))
    arguments = [str(a) for a in settings["main_args"]] if isinstance(settings["main_args"], list) else []
    arguments += sys.argv[1:]  # what was passed to either fallback start script
    environment = settings["main_environment"]
    extra_env = {str(k): str(v) for k, v in environment.items()} if isinstance(environment, dict) else {}

    title = f" {program}  ·  started without the launcher "
    print()
    print(style(title, "1;36"))
    print(style(" " + "─" * (len(title) - 1), "33"))
    warn("The launcher (code\\pyapp\\DONT_CHANGE) is bypassed. This start has no setup, no package")
    print("    installation or sync, no log or crash log, no single-instance check and no STOP shortcut.")
    print(
        "    Use it to keep working or to find out what is broken; Setup repairs the launcher."
        if os.name == "nt"
        else "    Linux fallback only: use a Linux Python/environment with the packages your app needs."
    )

    heading("App")
    row("Main script", link(main_script), "" if main_script.is_file() else style("not found", "1;31"))
    row("Working folder", link(main_script.parent))
    row("Arguments", " ".join(arguments) if arguments else "(none)")
    row("Environment", ", ".join(f"{k}={v}" for k, v in extra_env.items()) if extra_env else "(none extra)")
    row("Settings", link(SETTINGS_PATH), "read only, not run")
    user_settings = user_settings_file(settings, program)
    if user_settings:
        row("User settings", link(user_settings))
    if settings_problem:
        warn(f"developer_settings.py could not be read ({settings_problem}); using defaults.")
    row("Launcher", link(LAUNCHER_DIR), "not used (only this script and the path of the user settings)")

    heading("Python")
    source = os.environ.get("PYAPP_FALLBACK_SOURCE", "")
    venv_state = os.environ.get("PYAPP_FALLBACK_VENV", "")
    in_venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix)
    row("Executable", link(Path(sys.executable)))
    bits = platform.architecture()[0]
    row("Version", f"{platform.python_version()} ({platform.python_implementation()}, {bits})")
    row("Source", SOURCES.get(source, "started directly"), f"virtual environment {sys.prefix}" if in_venv else "")
    if in_venv:
        row("Base Python", link(Path(sys.base_prefix)))
    row("Packages folder", link(Path(sysconfig.get_paths()["purelib"])))
    if venv_state in VENV_STATES:
        warn(VENV_STATES[venv_state] + ":")
        print(f"    {link(VENV_DIR)}")
    requested = text_setting(settings, "python_version")
    wanted = re.match(r"\d+\.\d+", requested)
    running = f"{sys.version_info[0]}.{sys.version_info[1]}"
    if wanted and wanted.group(0) != running:
        warn(f'developer_settings.py asks for python_version = "{requested}"; this is {running}.')

    heading("Packages (from developer_settings.py)")
    names = requirement_names(text_setting(settings, "packages"))
    requirements_file = text_setting(settings, "requirements_path")
    if Path(requirements_file).name.lower() == "pyproject.toml":
        warn(f"Fallback start skips dependency checks for {requirements_file}. Use the list-packages dev tool.")
    elif requirements_file:
        try:
            names += requirement_names(configured_path(requirements_file).read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            warn(f"requirements_path {requirements_file!r} could not be read: {error}")
    missing = []
    for name in names:
        version = installed_version(name)
        if version is None:
            missing.append(name)
        mark = style("✓", "1;32") if version else style("✗ missing", "1;31")
        row(name, f"{version or ''}  {mark}".strip())
    if not names:
        row("(none)", "")
    if missing:
        warn("Missing packages make the app fail on import. Install them into this Python with")
        print(f'    "{sys.executable}" -m pip install {" ".join(missing)}')
        print(
            "    or repair the launcher (Setup) to get the app's own environment back."
            if os.name == "nt"
            else "    or set python_command in the Linux shell file to a Python with the app's packages."
        )

    if not main_script.is_file():
        print()
        print(style(f" ERROR  The main script does not exist: {main_script}", "1;31"))
        print(
            "        Change main_script_path in developer_settings.py, or make sure the Python file exists at this path."
        )
        return 1

    env = {k: v for k, v in os.environ.items() if not k.startswith("PYAPP_")}
    env.update(extra_env)
    # Direct Python keeps the script folder first; add code next and preserve existing extra imports.
    code_folder = str(PYAPP_DIR.parent)
    folders = [code_folder, env.get("PYTHONPATH", "")]
    if user_settings and user_settings.name == "settings.py":
        folders.append(str(user_settings.parent))  # last: only "import settings" should find something there
    env["PYTHONPATH"] = os.pathsep.join(filter(None, folders))
    # The variables the launcher gives the app, as far as they make sense without it.
    directory = text_setting(settings, "working_directory")
    # "<shortcut>" is the folder of a start through a shortcut, which this start does not have.
    working = configured_path(directory) if directory not in ("", "<shortcut>") else main_script.parent
    if not working.is_dir():
        print(style(f' ERROR  working_directory does not exist or is not a folder: "{working}"', "1;31"))
        return 1
    env.update(
        PROGRAM_NAME=program,
        APP_VERSION=str(settings.get("app_version") or ""),  # None: no version
        PROGRAM_HAS_TERMINAL="1",
        WDIR_IS_SCRIPT_DIR=str(int(working == main_script.parent)),
        LOG_PATH="",
    )
    if os.name == "nt" and ICON_PATH.is_file():
        env["ICON_PATH"] = str(ICON_PATH)
    command = [sys.executable, "-X", "utf8", str(main_script), *arguments]
    heading("Run")
    row("Working folder", link(working))
    row("Command", subprocess.list2cmdline(command))
    # Flushed first: the app writes into the same window, and redirected output is buffered.
    print(style(" " + "─" * 70, "90"), flush=True)
    started = time.monotonic()
    # The app runs like `python main.py` in the chosen folder; this window waits and reports how it ended.
    process = subprocess.Popen(command, cwd=str(working), env=env)  # noqa: S603
    while True:
        try:
            code = process.wait()
            break
        except KeyboardInterrupt:  # Ctrl+C reaches the app too; wait for it to end
            _interrupted.append(True)
    seconds = time.monotonic() - started
    print(style(" " + "─" * 70, "90"))
    if code == 0:
        print(style(f" OK  {program} ended after {seconds:.1f} s.", "1;32"))
    else:
        print(style(f" EXIT CODE {code}  {program} ended after {seconds:.1f} s.", "1;31"))
    return code


if __name__ == "__main__":
    # "Start without launcher.cmd" waits after a failure itself (also when this file cannot even
    # start); then only a success waits here. Removed first, so the app does not inherit it.
    batch_pauses_on_failure = os.environ.pop("PYAPP_BATCH_PAUSES_ON_FAILURE", "") == "1"
    exit_code = 1
    try:
        exit_code = main()
    finally:
        # Double-clicked, the window would close before anything could be read. After Ctrl+C the batch file
        # is too late: cmd first asks whether to terminate it, and "Y" closes the window.
        if (
            os.name == "nt"
            and sys.stdin.isatty()
            and not (exit_code != 0 and batch_pauses_on_failure and not _interrupted)
        ):
            with contextlib.suppress(EOFError, KeyboardInterrupt):
                input(style("\n Press Enter to close this window.", "90"))
    sys.exit(exit_code)
