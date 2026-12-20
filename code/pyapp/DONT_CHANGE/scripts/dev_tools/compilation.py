"""App syntax validation and explicit Nuitka or PyInstaller builds using the managed interpreter."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Callable, Dict, Generator, List, NamedTuple, Optional, Sequence, Tuple, Union

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.config import main_script_path, settings, validate
from pyapp.DONT_CHANGE.scripts.console_tools import (
    ANSI_BOLD,
    ANSI_CAUTION,
    ANSI_DIM,
    ANSI_GOOD,
    ask,
    open_in_editor,
    print_choices,
    print_error,
    print_fields,
    print_heading,
    print_info,
    print_success,
    print_warn,
    styled,
    wait_for_enter,
)
from pyapp.DONT_CHANGE.scripts.dev_tools import build_parts
from pyapp.DONT_CHANGE.scripts.dev_tools.common import confirm, normalized, prepare, run_choice_menu, run_menu_action
from pyapp.DONT_CHANGE.scripts.dev_tools.named_modules import OPTIONS, named_modules
from pyapp.DONT_CHANGE.scripts.env.uv import run_uv
from pyapp.DONT_CHANGE.scripts.errors import SetupError
from pyapp.DONT_CHANGE.scripts.standalone.app_logs import CRASH_LOGS, data_folder
from pyapp.DONT_CHANGE.scripts.standalone.file_tools import FileLock, atomic_json
from pyapp.DONT_CHANGE.scripts.standalone.processes import terminate_tree

FOLDER = Path(paths.BACKEND_DIR) / "compilation"
PRESETS = FOLDER / "presets.json"
# The app's own presets. Both files also have the settings for all builds of a platform (the two keys
# below); the values in this one win.
CUSTOM_PRESETS = FOLDER / "modifiable_presets.json"
WINDOWS_SETTINGS = "all-windows-builds"
LINUX_SETTINGS = "all-linux-builds"
# The settings files of launchers before 1.2.0. An app that still has one keeps using it.
CONFIG = FOLDER / "settings.json"
LINUX_CONFIG = FOLDER / "linux_settings.json"
# The shipped presets, used when the project's presets.json is missing.
DEFAULT_PRESETS = Path(paths.DATA_DIR) / "compilation_presets.json"
# The builds: compilation/output/<platform>/<preset> (ignored by Git).
OUTPUT = FOLDER / "output"
FALLBACK_PRESET = "nuitka-folder-console"  # when the settings name none
MARKER = ".pyapp-compilation"
REBUILD_POLICY = Path(paths.GENERATED_DIR) / "compilation-rebuild.json"
REBUILD_ACTIONS = ("prompt", "replace", "number", "cancel")
REBUILD_LABELS = {"prompt": "Ask each time", "replace": "Replace", "number": "Add a number"}
START_TEST_SECONDS = 30.0
BUILD_PACKAGES = ("nuitka", "ordered-set", "zstandard")
# The compilers a preset can choose ("backend"): the packages each needs and its display name.
BACKENDS = {"nuitka": (BUILD_PACKAGES, "Nuitka"), "pyinstaller": (("pyinstaller",), "PyInstaller")}
# Options compile-app sets itself, per backend; extra_args must not contain them.
RESERVED = {
    "nuitka": (
        "--output-dir",
        "--output-filename",
        "--report",
        "--remove-output",
        "--mode",
        "--standalone",
        "--onefile",
        "--windows-console-mode",
        "--disable-console",
        "--run",
    ),
    "pyinstaller": (
        "--distpath",
        "--workpath",
        "--specpath",
        "--name",
        "--onefile",
        "--onedir",
        "--console",
        "--nowindowed",
        "--windowed",
        "--noconsole",
        "--icon",
        "--noconfirm",
        "-F",
        "-D",
        "-c",
        "-w",
        "-n",
        "-i",
        "-y",
    ),
}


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
    packages, name = BACKENDS[backend]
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
    if not _wants_lto(extra) or "-flto" in env.get("CCFLAGS", "") + env.get("CFLAGS", ""):
        return extra, env
    if not _nuitka_uses_zig(python, extra, env):
        return extra, env
    print_info("LTO with the zig compiler: the app's code is optimized as a whole, zig's C runtime is not.")
    return _without_lto(extra), {**env, "CCFLAGS": f"{env.get('CCFLAGS', '')} -emit-llvm".strip()}


class BuildOptions(NamedTuple):
    """Validated configuration after preset, settings and command-line overrides."""

    preset: str
    mode: str
    variant: str
    extra_args: List[str]
    backend: str = "nuitka"
    jump_list: bool = False  # give the program a taskbar menu (Windows)
    logs: bool = True  # let the program write logs and crash logs (Windows)
    also_folder: bool = False  # --release: a single .exe also as a folder
    start_test: bool = True  # --release: start the finished program once


def _object(path: Path) -> Dict[str, object]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise SetupError(f"Cannot read compilation configuration {path}: {error}") from error
    if not isinstance(value, dict):
        raise SetupError(f"{path}: expected a JSON object.")
    return {str(key): item for key, item in value.items()}


def _strings(value: object, setting: str) -> List[str]:
    if not isinstance(value, list):
        raise SetupError(f"{setting} must be a list of strings.")
    result: List[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise SetupError(f"{setting} must contain nonempty strings.")
        result.append(item)
    return result


def settings_source(config: Optional[Path] = None) -> str:
    """Where the build settings are, for messages; ``config`` as in load_options."""
    path = CONFIG if config is None else config
    key = _settings_key(path)
    return str(path) if key is None or path.is_file() else f'"{key}" in {CUSTOM_PRESETS}'


def load_options(
    preset: Optional[str], mode: Optional[str], variant: Optional[str], config: Optional[Path] = None
) -> BuildOptions:
    """Resolve command line > build settings > preset into the build options.

    ``config`` is CONFIG (Windows, the default), LINUX_CONFIG or another settings file.
    """
    data = _build_settings(config)
    known = {
        "preset",
        "backend",
        "mode",
        "variant",
        "jobs",
        "unbuffered",
        "extra_args",
        "plugins",
        "include_packages",
        "include_package_data",
        "include_data_files",
        "include_data_dirs",
        "jump_list",
        "logs",
        "also_folder",
        "start_test",
    }
    unknown = set(data) - known
    if unknown:
        raise SetupError("Unknown compilation settings: " + ", ".join(sorted(unknown)))
    selected = preset if preset is not None else data.get("preset", FALLBACK_PRESET)
    presets = _base_presets()
    if isinstance(selected, str) and selected not in presets:
        presets.update(_custom_presets(presets))
    if not isinstance(selected, str) or selected not in presets:
        raise SetupError(f"Unknown compilation preset {selected!r}. Choose: {', '.join(presets)}")
    definition = presets[selected]
    if not isinstance(definition, dict):
        raise SetupError(f"Preset {selected}: expected a JSON object.")
    chosen_mode = mode if mode is not None else data.get("mode")
    if chosen_mode is None:
        chosen_mode = definition.get("mode")
    chosen_variant = variant if variant is not None else data.get("variant")
    if chosen_variant is None:
        chosen_variant = definition.get("variant")
    if not isinstance(chosen_mode, str) or chosen_mode not in ("standalone", "onefile"):
        raise SetupError("Compilation mode must be standalone or onefile.")
    if not isinstance(chosen_variant, str) or chosen_variant not in ("terminal", "no_terminal"):
        raise SetupError("Compilation variant must be terminal or no_terminal.")
    backend = data.get("backend") or definition.get("backend") or "nuitka"
    if backend not in BACKENDS:
        raise SetupError("Compilation backend must be nuitka or pyinstaller.")
    name = BACKENDS[str(backend)][1]
    extra = _strings(definition.get("extra_args", []), f"Preset {selected} extra_args")
    jobs = data.get("jobs")
    if jobs is not None:
        if isinstance(jobs, bool) or not isinstance(jobs, int) or jobs < 1:
            raise SetupError("Compilation jobs must be null (automatic) or a positive integer.")
        if backend == "nuitka":
            extra.append(f"--jobs={jobs}")  # PyInstaller does not compile C, so it has no jobs option
    unbuffered = data.get("unbuffered")
    if unbuffered is None:
        unbuffered = definition.get("unbuffered", False)
    if not isinstance(unbuffered, bool):
        raise SetupError("Compilation unbuffered must be true, false or null (preset default).")
    if unbuffered:
        if backend != "nuitka":
            raise SetupError("unbuffered is a Nuitka option; set it to false or null for PyInstaller presets.")
        extra.append("--python-flag=unbuffered")
    for key in ("plugins", "include_packages", "include_package_data", "include_data_files", "include_data_dirs"):
        for item in _strings(data.get(key, []), key):
            if key in ("include_data_files", "include_data_dirs") and ("=" not in item or not all(item.split("=", 1))):
                raise SetupError(f"{key} entries must be source=destination mappings.")
            extra.append(_nuitka_option(key, item) if backend == "nuitka" else _pyinstaller_option(key, item))
    own_arguments = _strings(data.get("extra_args", []), "extra_args")
    if backend == "pyinstaller":  # it would look for the picture in the build folder
        code = Path(paths.PYTHON_SCRIPTS_DIR)
        own_arguments = [
            f"--splash={code / arg[len('--splash=') :]}" if arg.startswith("--splash=") else arg
            for arg in own_arguments
        ]
    extra += own_arguments
    if any(arg.startswith(RESERVED[str(backend)]) for arg in extra):
        raise SetupError(
            f"Extra arguments must be {name} options; mode, console, name, icon and output paths are reserved."
        )
    jump_list = data.get("jump_list", True)
    if not isinstance(jump_list, bool):
        raise SetupError("Compilation jump_list must be true or false.")
    switches = {"logs": True, "also_folder": False, "start_test": True}
    for key, default in switches.items():
        switch = data.get(key, default)
        if not isinstance(switch, bool):
            raise SetupError(f"Compilation {key} must be true or false.")
        switches[key] = switch
    # Preset names also form an output-directory component.
    if not selected or any(character not in "abcdefghijklmnopqrstuvwxyz0123456789-_" for character in selected):
        raise SetupError("Preset names must use lowercase letters, numbers, hyphens or underscores.")
    # Nuitka's single file runs from a temporary folder: Windows would keep a new, useless menu for each start.
    jump_list = jump_list and not (backend == "nuitka" and chosen_mode == "onefile")
    return BuildOptions(selected, chosen_mode, chosen_variant, extra, str(backend), jump_list, **switches)


def _presets() -> Dict[str, Dict[str, object]]:
    """List the base and custom presets, keeping the base list available for repairs."""
    presets = _base_presets()
    try:
        presets.update(_custom_presets(presets))
    except SetupError as error:
        print_warn(error)
    return {name: value if isinstance(value, dict) else {} for name, value in presets.items()}


def configured_preset(config: Optional[Path] = None) -> str:
    """The preset configured for this build platform."""
    try:
        return str(_build_settings(config).get("preset") or FALLBACK_PRESET)
    except SetupError:
        return FALLBACK_PRESET


def _console_text(variant: object) -> str:
    return "no console (GUI)" if variant == "no_terminal" else "console"


def _build_kind(preset: Dict[str, object]) -> str:
    """What a preset builds, e.g. "exe, no console"."""
    build = "exe" if preset.get("mode") == "onefile" else "folder"
    return f"{build}, {'no console' if preset.get('variant') == 'no_terminal' else 'console'}"


def preset_menu_groups() -> List[Tuple[str, List[Tuple[str, str]]]]:
    """The presets for the compilation menu: (title, [(preset, line)]); the default preset is marked."""
    presets = _presets()
    default = configured_preset()
    lines = _preset_lines(presets, default)
    base = sorted(_base_presets(), key=lambda name: name != default)  # the default first, else in their order
    single = [name for name in base if presets[name].get("mode") == "onefile"]
    folder = [name for name in base if name not in single]
    order = [f"custom-{name}" for name in single + folder]  # the copies in the order of their originals
    own = [name for name in presets if name not in base]
    own.sort(key=lambda name: order.index(name) if name in order else len(order))
    groups = (
        ("Build a single .exe for Windows (* = default)", single),
        ("Build an app folder for Windows", folder),
        (f"Your Windows builds (change them in compilation/{CUSTOM_PRESETS.name})", own),
    )
    return [(title, [(name, lines[name]) for name in names]) for title, names in groups if names]


def _preset_lines(presets: Dict[str, Dict[str, object]], current: str) -> Dict[str, str]:
    """One aligned line per preset: name, build type, console, use; the configured one is marked."""
    width = max((len(name) for name in presets), default=0)
    kinds = {name: _build_kind(value) for name, value in presets.items()}
    kind_width = max((len(kind) for kind in kinds.values()), default=0)
    return {
        name: f"{styled('*', ANSI_GOOD) if name == current else ' '} {styled(name.ljust(width), ANSI_BOLD)}  "
        f"{kinds[name]:<{kind_width}}  {styled(value.get('description', ''), ANSI_DIM)}"
        for name, value in presets.items()
    }


def _print_preset_table(presets: Dict[str, Dict[str, object]], current: str, numbered: bool = False) -> None:
    """The lines of _preset_lines, with the app's own presets under a heading."""
    base = _base_presets()
    own_heading = f"Your presets (change them in compilation/{CUSTOM_PRESETS.name})"
    for number, (name, line) in enumerate(_preset_lines(presets, current).items(), start=1):
        if own_heading and name not in base:
            print(f"\n  {styled(own_heading, ANSI_BOLD)}")
            own_heading = ""
        print((f"{number:>3}  " if numbered else "  ") + line)


# What each choice behind a preset means: (heading, (choice, advantages, disadvantages), ...).
CHOICES = (
    (
        "Folder or single .exe",
        (
            "Single .exe (names with exe)",
            "one file to send and to start",
            "starts slower, because it unpacks itself each time; virus scanners complain more often",
        ),
        (
            "Folder (names with folder)",
            "starts fast; fewer virus scanner false alarms",
            "many files: people must copy or extract the whole folder",
        ),
    ),
    (
        "With or without a console",
        (
            "No console",
            "only the app's own window",
            "prints go only into the log; input() fails",
        ),
        (
            "Console (names with console)",
            "shows prints and errors; input() works",
            "a black window beside a GUI",
        ),
    ),
    (
        "Nuitka or PyInstaller",
        (
            "PyInstaller (names with pyinstaller)",
            "builds in seconds; works with most packages without extra settings",
            "not faster than Python; the code is easy to extract",
        ),
        (
            "Nuitka (names with nuitka)",
            "starts faster; the code is harder to read back",
            "builds take minutes and need a C compiler (downloaded if missing)",
        ),
        (
            "Nuitka optimized (names with optimized)",
            "a little faster for calculations (LTO)",
            "builds take about twice as long; a module missing in the build gives only Python's normal error",
        ),
    ),
)


def cmd_compilation_help(_arguments: List[str]) -> None:
    """Compare the build presets: advantages and disadvantages of each choice."""
    print_heading("Which preset?")
    for title, *choices in CHOICES:
        print()
        print(styled(title, ANSI_BOLD))
        for choice, advantages, disadvantages in choices:
            print(f"  {choice}")
            print(f"    {styled('+', ANSI_GOOD)} {advantages}")
            print(f"    {styled('-', ANSI_DIM)} {disadvantages}")
    print()
    print_info("Not sure? Use a pyinstaller preset first. They build in seconds.")
    print_info("To hand over a GUI app as one file, use pyinstaller-exe or nuitka-exe.")
    print_fields([("More", FOLDER / "README.md")])


def cmd_compilation_presets(_arguments: List[str]) -> None:
    """Show the build presets (folder, single file, GUI) and which one is used."""
    print_heading("Compilation presets")
    current = configured_preset()
    _print_preset_table(_presets(), current)
    print()
    print_info('* = used by compile-app ("preset" in the Windows settings). Other choices: compile-app --preset NAME.')
    print_fields(
        [
            ("Windows settings", settings_source()),
            ("Linux settings", settings_source(LINUX_CONFIG)),
            ("Presets", _base_presets_file()),
            ("Your presets", CUSTOM_PRESETS),
            ("Output", OUTPUT),
        ]
    )


def app_sources(code: Path) -> List[Path]:
    """App Python sources, excluding the launcher, environments and linked external folders."""
    sources: List[Path] = []
    pending = [code]
    root = code.resolve()
    while pending:
        for path in pending.pop().iterdir():
            if path.is_symlink() or root not in path.resolve().parents:
                continue
            if path.is_dir():
                if (
                    path.name.startswith(".")
                    or path.name in ("pyapp", "__pycache__")
                    or (path / "pyvenv.cfg").is_file()
                ):
                    continue
                pending.append(path)
            elif path.suffix.lower() in (".py", ".pyw"):
                sources.append(path)
    return sorted(sources)


def validate_sources(python: str, sources: List[Path]) -> None:
    """Use the real interpreter's compiler without importing the app or writing .pyc files."""
    program = (
        "import json,sys; from pathlib import Path; "
        "sources=json.load(sys.stdin); "
        "[compile(Path(p).read_bytes(), p, 'exec') for p in sources]; "
        "print(str(len(sources))+' Python files compiled successfully (syntax only).')"
    )
    # Fixed standard-library validation code; paths are JSON data, never shell source.
    result = subprocess.run(  # noqa: S603
        [python, "-E", "-c", program], input=json.dumps([str(p) for p in sources]), text=True, check=False
    )
    if result.returncode:
        raise SetupError("Python syntax validation failed; see the compiler diagnostic above.")


def cmd_validate_syntax(_arguments: List[str]) -> None:
    """Check every Python file of the app for syntax errors, without running it."""
    print_heading("Validate app syntax")
    app = prepare()
    validate_sources(app.exe, app_sources(Path(paths.PYTHON_SCRIPTS_DIR)))


def output_folder(
    build: BuildOptions, platform: str = "windows", keep: bool = False, *, github_group: Optional[str] = None
) -> Path:
    """Choose the output path for the preset, build mode and console variant."""
    if github_group is not None:
        directory = OUTPUT / "github-windows" / github_group
        name = build.mode
    else:
        directory = OUTPUT / platform
        definition = _presets().get(build.preset, {})
        name = build.preset
        if definition.get("mode", build.mode) != build.mode:
            name += "-" + build.mode
        if platform == "windows" and definition.get("variant", build.variant) != build.variant:
            name += "-" + build.variant
    if keep:
        name += "-" + time.strftime("%Y-%m-%d_%H-%M-%S")
    return directory / name


def select_build_output(
    build: BuildOptions,
    action: str,
    *,
    platform: str = "windows",
    keep: bool = False,
    dry_run: bool = False,
    github_group: Optional[str] = None,
) -> Optional[Tuple[Path, bool]]:
    """Choose a destination and whether an existing folder may be replaced."""
    target = output_folder(build, platform, keep, github_group=github_group)
    if dry_run:
        # A preview never prompts, and shows the configured destination if the choice is still pending.
        if action == "prompt" and target.exists() and not keep:
            action = _rebuild_rule(build.preset)
        return (
            _numbered_output(target) if target.exists() and (keep or action == "number") else target,
            action == "replace" and not keep and target.exists(),
        )
    _check_output(target)
    if not target.exists():
        return target, False
    if keep:
        return _numbered_output(target), False
    if action == "prompt":
        action = _rebuild_rule(build.preset)
        if action == "prompt":
            action = _ask_rebuild_action(build.preset, target)
    if action == "cancel":
        print_info(f"Build cancelled. Existing output kept at {target}")
        return None
    if action == "number":
        return _numbered_output(target), False
    return target, True


def cmd_compilation_rebuild(_arguments: List[str]) -> None:
    """View or change what happens when a build already exists for a preset."""
    rules = _read_rebuild_rules()
    presets = list(_presets())
    print_heading("When a build already exists")
    print_info("These local defaults apply only when the selected preset's output folder already exists.")
    print_choices(
        f"{preset:<22} {REBUILD_LABELS.get(str(rules.get(preset)), REBUILD_LABELS['prompt'])}" for preset in presets
    )
    choice = _numbered_choice("Choose a preset (Enter = back):", len(presets))
    if choice is None:
        return
    preset = presets[choice - 1]
    print_heading(f"When a {preset} build already exists")
    print_choices(REBUILD_LABELS.values())
    choice = _numbered_choice("Choose a default (Enter = cancel):", len(REBUILD_LABELS))
    if choice is not None:
        action = tuple(REBUILD_LABELS)[choice - 1]
        _save_rebuild_rule(preset, action)
        print_success(f"{preset}: {REBUILD_LABELS[action]}.")


def cmd_compilation_edit(_arguments: List[str]) -> None:
    """Edit your presets and the settings for all builds (default preset, data files, ...)."""
    path = CUSTOM_PRESETS
    if not path.is_file():
        starter = _object(Path(paths.DATA_DIR) / "project_files/code/pyapp/compilation/modifiable_presets.json")
        custom = {
            # Without the settings an old file still provides: they would have no effect here.
            **{
                key: starter[key]
                for old, key in ((CONFIG, WINDOWS_SETTINGS), (LINUX_CONFIG, LINUX_SETTINGS))
                if not old.is_file()
            },
            **_custom_copies(_base_presets()),
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        # Another picker may have created the file while this one was preparing the copy.
        with contextlib.suppress(FileExistsError), path.open("x", encoding="utf-8") as file:
            file.write(json.dumps(custom, indent=2) + "\n")
    open_in_editor(str(path))
    print_info(f"Opened {path}")
    print_info("Change a custom-... preset or add your own. The all-... entries apply to every build.")
    for old in (CONFIG, LINUX_CONFIG):
        if old.is_file():
            print_info(f"{old} still has the settings for all builds and is used instead of {_settings_key(old)}.")
    wait_for_enter("Save your changes, then press Enter to reload the list.")


def reserve_output(target: Path, *, replace: bool = True) -> None:
    """Prepare a fresh build directory, replacing it only when requested."""
    _check_output(target)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / MARKER).write_text("PyApp compilation output\n", encoding="utf-8")
    if replace and target.exists():
        shutil.rmtree(target)
    try:
        target.mkdir(parents=True)
    except FileExistsError as error:
        raise SetupError(f"Build output already exists: {target}. Choose a new number and retry.") from error


def build_command(
    python: str,
    script: Path,
    mode: str,
    terminal: bool,
    extra: List[str],
    output: Optional[Path] = None,
    backend: str = "nuitka",
    name: Optional[str] = None,
) -> List[str]:
    """The compiler's command; ``name`` is the .exe's without its ending (default: the script's)."""
    if output is None:
        output = OUTPUT / "windows" / "build"
    if backend == "pyinstaller":
        return [
            python,
            "-m",
            "PyInstaller",
            "--noconfirm",
            # No --clean: PyInstaller's cache of analyzed DLLs makes a rebuild much faster. Its work
            # files are in the build folder, which reserve_output empties before every build.
            "--onefile" if mode == "onefile" else "--onedir",
            "--console" if terminal else "--windowed",
            f"--icon={paths.ICON_PATH}",
            f"--name={name or script.stem}",
            f"--distpath={output}",
            # Its work files go into the build folder too, so a rebuild replaces them with the rest.
            f"--workpath={output / 'build'}",
            f"--specpath={output}",
            *extra,
            str(script),
        ]
    return [
        python,
        "-m",
        "nuitka",
        f"--mode={mode}",
        "--windows-console-mode=" + ("force" if terminal else "disable"),
        f"--windows-icon-from-ico={paths.ICON_PATH}",
        f"--output-dir={output}",
        *([f"--output-filename={name}.exe"] if name else []),
        f"--report={output / 'compilation-report.xml'}",
        # In CI (the "compile" GitHub Action) nobody can answer Nuitka's download questions.
        *(["--assume-yes-for-downloads"] if os.environ.get("CI") and "--assume-yes-for-downloads" not in extra else []),
        *extra,
        str(script),
    ]


def choose_build_preset(
    config: Optional[Path] = None, accepts: Optional[Callable[[str], bool]] = None
) -> Optional[str]:
    """Choose a preset by number, optionally filtering to compatible presets."""
    while True:
        current = configured_preset(config)
        print_heading("Choose a build preset")
        presets = _presets()
        if accepts is not None:
            presets = {name: preset for name, preset in presets.items() if accepts(name)}
            if current not in presets:
                current = ""
            print_info("Linux presets use Nuitka in terminal mode.")
        _print_preset_table(presets, current, numbered=True)
        print()
        if accepts is None:
            print("  h = Help")
        print("  r = What to do when a build already exists")
        print(f"  e = Edit your presets: opens compilation/{CUSTOM_PRESETS.name}")
        print()
        question = f"Choose a preset (Enter = {current or 'cancel'}, q = cancel):"
        answer = ask(question).strip().lower()
        while accepts is None and answer in ("h", "help", "?"):
            cmd_compilation_help([])
            print()
            answer = ask(question).strip().lower()
        if answer == "r":
            run_menu_action(lambda: cmd_compilation_rebuild([]))
        elif answer == "e":
            run_menu_action(lambda: cmd_compilation_edit([]))
        else:
            break
    if answer in ("q", "n", "no", "cancel"):
        print_info("Nothing was built.")
        return None
    names = list(presets)
    if answer.isdecimal() and 1 <= int(answer) <= len(names):
        return names[int(answer) - 1]
    return answer or current or None


def cmd_compile_app(arguments: List[str]) -> None:
    """Build a Windows .exe using a preset."""
    parser = argparse.ArgumentParser(description=cmd_compile_app.__doc__)
    parser.add_argument("variant", nargs="?", choices=("terminal", "no_terminal"), default=None)
    parser.add_argument("--mode", choices=("standalone", "onefile"), default=None)
    parser.add_argument("--preset", help="preset name; overrides the Windows build settings")
    parser.add_argument("--dry-run", action="store_true", help="show the build command without running it")
    parser.add_argument("--on-existing", choices=REBUILD_ACTIONS, help="override how an existing build is handled")
    parser.add_argument("--keep", action="store_true", help="build into a new dated folder instead of replacing")
    parser.add_argument(
        "--release", action="store_true", help="use also_folder and start_test from the Windows build settings"
    )
    parser.add_argument("--github", action="store_true", help="build a release with github_compilation_preset")
    parser.add_argument("--choose", action="store_true", help="ask for the preset (the dev menu passes this)")
    options = parser.parse_args(arguments)
    if options.github:
        options.release = True
        _compile_github(options)
    elif options.choose and not options.preset:
        run_choice_menu(choose_build_preset, lambda preset: _compile_selected(options, preset))
    else:
        _compile_selected(options, options.preset)


def start_test(program: Path, name: str, seconds: float = START_TEST_SECONDS) -> None:
    """Start the program once; SetupError when it ends with an error or writes a crash log.

    A program that still runs after ``seconds`` passed and is closed. One that asks for input waits for it.
    """
    print_info(f"Starting {program.name} once for up to {seconds:.0f} seconds ...")
    crash_logs = data_folder(name) / CRASH_LOGS
    before = set(crash_logs.glob("*.txt"))

    def check(ended: Optional[int]) -> None:
        new = sorted(set(crash_logs.glob("*.txt")) - before)
        if new:
            raise SetupError(
                f"{program.name} crashed at its start:\n{new[-1].read_text(encoding='utf-8', errors='replace')}"
            )
        if ended:
            raise SetupError(f"{program.name} ended with exit code {ended} at its start.")

    # The program this run has just built; its own folder must not be in use afterwards.
    process = subprocess.Popen([str(program)], stdin=subprocess.PIPE, cwd=tempfile.gettempdir())  # noqa: S603
    try:
        end = time.monotonic() + seconds
        while process.poll() is None and time.monotonic() < end:
            check(None)
            time.sleep(0.5)
        check(process.returncode)
    finally:
        if process.poll() is None:
            terminate_tree(process.pid)
        process.wait()
    print_success(f"{program.name} starts.")


def print_build_result(preset: str, compiler: str, label: str, artifact: Path) -> None:
    """Show the artifact to share, with its path on a separate line."""
    print_heading("Build complete")
    print_fields([("Preset", preset), ("Compiler", compiler)])
    print()
    print(f"  {styled(label, ANSI_BOLD)}")
    print(f"  {artifact}")


def _build(
    build: BuildOptions,
    s: Union[ModuleType, SimpleNamespace],
    python: str,
    target: Path,
    dry_run: bool,
    *,
    replace: bool,
) -> Optional[Path]:
    """Build once; returns the program, None for a dry run."""
    name = build_parts.file_name(s.program_name)
    sources = app_sources(Path(paths.PYTHON_SCRIPTS_DIR))
    named = named_modules(Path(main_script_path(s)), sources)

    def command_with(arguments: List[str], extra: List[str]) -> List[str]:
        return build_command(
            python,
            Path(main_script_path(s)),
            build.mode,
            build.variant == "terminal",
            [*arguments, *(OPTIONS[build.backend] + module for module in named), *extra],
            target,
            build.backend,
            name,
        )

    compiler = BACKENDS[build.backend][1]
    parts = build_parts.parts_for(s, build.mode, build.variant, build.jump_list, build.logs, compiler)
    print_heading("Compile app")
    print_fields(
        [
            ("Preset", build.preset),
            ("Compiler", compiler),
            ("Build", "one folder (copy all of it)" if build.mode == "standalone" else "a single .exe file"),
            ("Console", _console_text(build.variant)),
            ("Program name", name + ".exe"),
            ("Splash screen", "yes" if parts.splash else "no"),
            ("Logs", f"{'crash logs in ' if parts.console else 'in '}Documents\\{name}" if build.logs else "none"),
            ("Version", " ".join(text for text in (parts.version, parts.copyright) if text) or "none (app_version)"),
            ("Update check", parts.update_repository or "none"),
            ("Taskbar menu", ", ".join(title for title, *_ in parts.entries if title) or "none"),
            ("Main script", main_script_path(s)),
            ("Loaded by name", ", ".join(named) or "no own modules found"),
            ("Output", target),
            ("Replaces", styled("the previous build of this preset", ANSI_CAUTION) if replace else "no existing build"),
        ]
    )
    print(styled("  " + subprocess.list2cmdline(command_with(build.extra_args, [])), ANSI_DIM))
    print()
    if dry_run:
        return None
    validate_sources(python, sources)
    reserve_output(target, replace=replace)
    with temporary_compiler(python, build.backend) as env, tempfile.TemporaryDirectory(prefix="pyapp_build_") as folder:
        # Measured before the build's own packages are added to the import path.
        versions = [f"{package}=={version}" for package, version in sorted(installed_packages(python).items())]
        parts = parts._replace(built_with=versions)
        extra = build_parts.add_to_build(parts, Path(folder), python, build.backend, build.mode, env, build.extra_args)
        lto = build.backend == "nuitka" and _wants_lto(build.extra_args)
        arguments, build_env = lto_options(python, build.extra_args, env) if lto else (build.extra_args, env)
        result = subprocess.run(  # noqa: S603 - configured compiler, no shell
            command_with(arguments, extra), cwd=paths.PYTHON_SCRIPTS_DIR, env=build_env, check=False
        )
        if result.returncode and lto and _ask_build_without_lto(build.preset):
            result = subprocess.run(  # noqa: S603 - configured compiler, no shell
                command_with(_without_lto(build.extra_args), extra), cwd=paths.PYTHON_SCRIPTS_DIR, env=env, check=False
            )
        if result.returncode:
            raise SetupError(f"{compiler} compilation failed; see the compiler output above.")
    # Nuitka leaves the folder a single file was made from beside it: the outer one is the result.
    program = min(
        (path for path in built_programs(target) if path.stem == name), key=lambda path: len(path.parts), default=None
    )
    if program is None or (build.mode == "onefile" and program.parent != target):
        print()
        print_warn(f"The compiler finished, but PyApp could not find the expected {name}.exe output.")
        print_fields([("Output folder", target)])
        return program
    if build.mode == "standalone":
        print_build_result(build.preset, compiler, "Windows app folder to share", program.parent)
        print_fields([("Run from this folder", program.name)])
    else:
        print_build_result(build.preset, compiler, "Windows executable to share", program)
    print()
    print_info("Test the build on a Windows PC without Python before sharing it.")
    return program


def built_programs(target: Path) -> List[Path]:
    """The .exe files of a build in `target`, without the compilers' own work folders."""
    work = ("build",)  # PyInstaller's work folder; Nuitka's is <name>.build
    return sorted(
        path
        for path in target.rglob("*.exe")
        if not any(part in work or part.endswith(".build") for part in path.relative_to(target).parts[:-1])
    )


def cmd_clean_compilation(_arguments: List[str]) -> None:
    """Delete every build in compilation/output and keep the compiler caches."""
    target = _resolved_output()
    if not target.exists():
        print_info("No compilation output to remove.")
        return
    if not (target / MARKER).is_file():
        raise SetupError(f"Refusing to delete unowned output: {target}")
    print_heading("Delete all compilation output?", style=ANSI_CAUTION)
    print_fields([("Folder", target)])
    print_info("This permanently removes all builds in this folder. Compiler caches are kept.")
    try:
        confirmed = confirm("Delete this folder?")
    except EOFError:
        confirmed = False
    if not confirmed:
        print_info("No compilation output was removed.")
        return
    if _resolved_output() != target or not (target / MARKER).is_file():
        raise SetupError(f"Compilation output changed before deletion: {target}")
    size = sum(path.stat().st_size for path in target.rglob("*") if path.is_file())
    shutil.rmtree(target)
    print_success(f"Removed the compilation output ({size / 1_000_000:.0f} MB): {target}")


# --- Private helpers ---


def _compile_github(options: argparse.Namespace) -> None:
    s = settings()
    validate(s)
    presets: List[str] = s.github_compilation_preset
    if options.preset is not None:
        presets = [options.preset]
    if not presets:
        print_info("No GitHub compilation presets selected. Skipping compilation.")
        return
    builds = [load_options(preset, options.mode, options.variant) for preset in presets]
    for index, build in enumerate(builds, start=1):
        label = re.sub(r"[^a-zA-Z0-9._-]", "-", build.preset).rstrip(".")
        _compile_build(options, build, github_group=f"{index}-{label}")


def _compile_selected(options: argparse.Namespace, preset: Optional[str]) -> None:
    _compile_build(options, load_options(preset, options.mode, options.variant))


def _compile_build(options: argparse.Namespace, build: BuildOptions, github_group: Optional[str] = None) -> None:
    if build.backend == "pyinstaller":
        for argument in build.extra_args:
            option, separator, picture = argument.partition("=")
            if option != "--splash" or not separator:
                continue
            if not Path(picture).is_file():
                raise SetupError(
                    f"PyInstaller splash image is missing or is not a file: {Path(picture).resolve()}\n"
                    f"Check --splash in {settings_source()}. Relative paths start in the code folder."
                )
    builds = [build]
    if options.release and build.also_folder and build.mode == "onefile":
        builds.append(load_options(build.preset, "standalone", options.variant))
    action = options.on_existing or ("prompt" if options.choose else "replace")
    destinations = []
    for item in builds:
        destination = select_build_output(
            item, action, keep=options.keep, dry_run=options.dry_run, github_group=github_group
        )
        if destination is None:
            return
        destinations.append(destination)
    s = settings()
    if options.dry_run:
        validate(s)
        python = paths.VENV_PYTHON_EXE
    else:
        python = prepare(s).exe
    for item, (target, replace) in zip(builds, destinations):
        program = _build(item, s, python, target, options.dry_run, replace=replace)
        if program is not None and options.release and build.start_test:
            start_test(program, build_parts.file_name(s.program_name))


def _base_presets() -> Dict[str, object]:
    return _without_settings(_object(_base_presets_file()))


def _base_presets_file() -> Path:
    return PRESETS if PRESETS.is_file() else DEFAULT_PRESETS


def _without_settings(presets: Dict[str, object]) -> Dict[str, object]:
    return {name: value for name, value in presets.items() if name not in (WINDOWS_SETTINGS, LINUX_SETTINGS)}


def _settings_key(config: Path) -> Optional[str]:
    """The key in CUSTOM_PRESETS that replaces this settings file."""
    return {CONFIG: WINDOWS_SETTINGS, LINUX_CONFIG: LINUX_SETTINGS}.get(config)


def _build_settings(config: Optional[Path] = None) -> Dict[str, object]:
    """The settings for all builds of a platform: the app's own values over the standard ones.

    An unreadable file is an error, never a build without its settings.
    """
    path = CONFIG if config is None else config
    if path.is_file():
        return _object(path)
    key = _settings_key(path)
    merged: Dict[str, object] = {}
    for source in (_base_presets_file(), CUSTOM_PRESETS):
        if key is None or not source.is_file():
            continue
        values = _object(source).get(key, {})
        if not isinstance(values, dict):
            raise SetupError(f"{source}, {key}: expected a JSON object.")
        merged.update({str(name): value for name, value in values.items()})
    return merged


def _custom_presets(base: Dict[str, object]) -> Dict[str, object]:
    path = CUSTOM_PRESETS
    if not path.is_file():
        return {}
    custom = _without_settings(_object(path))
    duplicates = sorted(base.keys() & custom.keys())
    if duplicates:
        joined = ", ".join(duplicates)
        raise SetupError(f"{path}: choose new names for custom presets: {joined}.")
    for name, definition in custom.items():
        if not isinstance(definition, dict):
            raise SetupError(f"{path}, preset {name}: expected a JSON object.")
    return custom


def _custom_copies(base: Dict[str, object]) -> Dict[str, Dict[str, object]]:
    """The editable copy of each preset that a new custom preset file starts with."""
    copies: Dict[str, Dict[str, object]] = {}
    for preset, definition in base.items():
        if not isinstance(definition, dict):
            continue
        name = f"custom-{preset}"
        index = 2
        while name in base or name in copies:
            name = f"custom-{preset}-{index}"
            index += 1
        copies[name] = dict(definition)
    return copies


def _read_rebuild_rules() -> Dict[str, object]:
    return _object(REBUILD_POLICY) if REBUILD_POLICY.is_file() else {}


def _rebuild_rule(preset: str) -> str:
    action = _read_rebuild_rules().get(preset)
    return action if isinstance(action, str) and action in REBUILD_LABELS else "prompt"


def _save_rebuild_rule(preset: str, action: str) -> None:
    with FileLock(REBUILD_POLICY.with_suffix(".lock")):
        rules = _read_rebuild_rules()
        if action == "prompt":
            rules.pop(preset, None)
        else:
            rules[preset] = action
        atomic_json(REBUILD_POLICY, rules)


def _numbered_choice(question: str, count: int) -> Optional[int]:
    while True:
        try:
            answer = ask(question).strip().lower()
        except EOFError:
            return None
        if answer in ("", "q"):
            return None
        if answer.isascii() and answer.isdecimal() and len(answer) <= len(str(count)):
            choice = int(answer)
            if 1 <= choice <= count:
                return choice
        print_error(f"Choose a number from 1 to {count}, or press Enter to go back.")


def _ask_rebuild_action(preset: str, target: Path) -> str:
    print_heading("A build already exists", style=ANSI_CAUTION)
    print_fields([("Preset", preset), ("Folder", target)])
    print_choices(
        (
            "Replace this build",
            "Keep it and add a number",
            "Cancel",
            "Always replace for this preset",
            "Always add a number for this preset",
        ),
        style=ANSI_CAUTION,
    )
    choice = _numbered_choice("Choose an action (Enter = cancel):", 5)
    if choice in (None, 3):
        return "cancel"
    action = "replace" if choice in (1, 4) else "number"
    if choice in (4, 5):
        _save_rebuild_rule(preset, action)
    return action


def _numbered_output(target: Path) -> Path:
    number = 2
    while True:
        candidate = target.with_name(f"{target.name}-{number}")
        if not candidate.exists() and not candidate.is_symlink():
            return candidate
        number += 1


def _check_output(target: Path) -> None:
    root = _resolved_output()
    if root not in target.resolve().parents:
        raise SetupError(f"Compilation build folder resolves outside {root}: {target}")
    if OUTPUT.exists() and not (OUTPUT / MARKER).is_file():
        raise SetupError(
            f"PyApp stopped before building because this output folder is missing the {MARKER} marker:\n"
            f"  {root}\n"
            "To keep the existing files, rename the folder. "
            "Then retry the build. PyApp will create a fresh output folder.\n"
            "This is a one-time step unless the marker goes missing again."
        )


def _resolved_output() -> Path:
    """Resolve the output folder before creating or removing build files."""
    target = OUTPUT.resolve()
    expected = Path(paths.BACKEND_DIR).resolve() / "compilation" / "output"
    if target != expected or OUTPUT.is_symlink():
        raise SetupError(f"Compilation output resolves outside {expected}.")
    return target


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


def _wants_lto(extra: Sequence[str]) -> bool:
    """Whether the options force LTO; Nuitka uses the last --lto."""
    return [argument for argument in extra if argument.startswith("--lto=")][-1:] == ["--lto=yes"]


def _without_lto(extra: Sequence[str]) -> List[str]:
    return [*(argument for argument in extra if not argument.startswith("--lto=")), "--lto=no"]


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


def _ask_build_without_lto(preset: str) -> bool:
    """After a failed build with --lto=yes; True without asking when nobody can answer (GitHub)."""
    print()
    print_warn("The build failed. One possible reason is --lto=yes, which not every C compiler supports.")
    print_info("Without it the app works the same; calculations are only a little slower.")
    print_info(f'To keep it off: use "--lto=auto" in extra_args of the preset {preset}.')
    print_info(
        "To get a compiler that supports it: Visual Studio Installer > Desktop development with C++, "
        "including a Windows SDK."
    )
    try:
        return confirm("Build again without LTO?")
    except EOFError:
        print_info("Nobody can answer here: building again without LTO.")
        return True


def _nuitka_option(key: str, item: str) -> str:
    """The Nuitka option for one entry of a structured settings list."""
    flags = {
        "plugins": "enable-plugin",
        "include_packages": "include-package",
        "include_package_data": "include-package-data",
        "include_data_files": "include-data-files",
        "include_data_dirs": "include-data-dir",
    }
    return f"--{flags[key]}={item}"


def _pyinstaller_option(key: str, item: str) -> str:
    """The PyInstaller option for one entry of a structured settings list."""
    if key == "plugins":
        raise SetupError("plugins are Nuitka plugins; PyInstaller finds its hooks itself. Remove them for this preset.")
    if key == "include_packages":
        return f"--collect-submodules={item}"
    if key == "include_package_data":
        return f"--collect-data={item}"
    source, destination = item.split("=", 1)
    # PyInstaller reads relative sources from its spec folder, so they are made absolute here.
    data = Path(source) if Path(source).is_absolute() else Path(paths.PYTHON_SCRIPTS_DIR) / source
    if key == "include_data_dirs":
        return f"--add-data={data}{os.pathsep}{destination}"
    # Nuitka names the target file; PyInstaller names only its folder and keeps the file name.
    target = Path(destination)
    if target.name != data.name:
        raise SetupError(
            f"include_data_files {item}: PyInstaller keeps the file name; use the same name on both sides."
        )
    return f"--add-data={data}{os.pathsep}{target.parent.as_posix() or '.'}"
