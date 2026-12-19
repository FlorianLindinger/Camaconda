"""App syntax validation and explicit Nuitka or PyInstaller builds using the managed interpreter."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Dict, Generator, List, NamedTuple, Optional, Sequence

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.config import main_script_path, settings, validate
from pyapp.DONT_CHANGE.scripts.console_tools import (
    ANSI_BOLD,
    ANSI_DIM,
    ANSI_GOOD,
    ask,
    print_fields,
    print_heading,
    print_info,
    print_success,
    styled,
)
from pyapp.DONT_CHANGE.scripts.dev_tools import build_jump_list
from pyapp.DONT_CHANGE.scripts.dev_tools.common import normalized, prepare
from pyapp.DONT_CHANGE.scripts.env.uv import run_uv
from pyapp.DONT_CHANGE.scripts.errors import SetupError

# The editable settings: code/pyapp/compilation.
FOLDER = Path(paths.BACKEND_DIR) / "compilation"
CONFIG = FOLDER / "settings.json"
PRESETS = FOLDER / "presets.json"
LINUX_CONFIG = FOLDER / "linux_settings.json"
# The shipped presets, used when the project's presets.json is missing.
DEFAULT_PRESETS = Path(paths.DATA_DIR) / "compilation_presets.json"
# The builds: compilation/output/<platform>/<preset> (ignored by Git).
OUTPUT = FOLDER / "output"
MARKER = ".pyapp-compilation"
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


class BuildOptions(NamedTuple):
    """Validated configuration after preset, settings and command-line overrides."""

    preset: str
    mode: str
    variant: str
    extra_args: List[str]
    backend: str = "nuitka"
    jump_list: bool = False  # give the program a taskbar menu (Windows)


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


def load_options(
    preset: Optional[str], mode: Optional[str], variant: Optional[str], config: Optional[Path] = None
) -> BuildOptions:
    """Resolve command line > settings.json > preset into the build options."""
    source = CONFIG if config is None else config
    data = _object(source) if source.is_file() else {}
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
    }
    unknown = set(data) - known
    if unknown:
        raise SetupError("Unknown compilation settings: " + ", ".join(sorted(unknown)))
    selected = preset if preset is not None else data.get("preset", "standalone")
    presets = _object(PRESETS if PRESETS.is_file() else DEFAULT_PRESETS)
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
    extra += _strings(data.get("extra_args", []), "extra_args")
    if any(arg.startswith(RESERVED[str(backend)]) for arg in extra):
        raise SetupError(
            f"Extra arguments must be {name} options; mode, console, name, icon and output paths are reserved."
        )
    jump_list = data.get("jump_list", True)
    if not isinstance(jump_list, bool):
        raise SetupError("Compilation jump_list must be true or false.")
    # Preset names also form an output-directory component.
    if not selected or any(character not in "abcdefghijklmnopqrstuvwxyz0123456789-_" for character in selected):
        raise SetupError("Preset names must use lowercase letters, numbers, hyphens or underscores.")
    # Nuitka's single file runs from a temporary folder: Windows would keep a new, useless menu for each start.
    jump_list = jump_list and not (backend == "nuitka" and chosen_mode == "onefile")
    return BuildOptions(selected, chosen_mode, chosen_variant, extra, str(backend), jump_list)


def _presets() -> Dict[str, Dict[str, object]]:
    """The presets (the project's presets.json, else the bundled one); an invalid entry becomes {}."""
    source = PRESETS if PRESETS.is_file() else DEFAULT_PRESETS
    return {name: value if isinstance(value, dict) else {} for name, value in _object(source).items()}


def _configured_preset() -> str:
    """The preset settings.json chooses (compile-app uses it without --preset)."""
    try:
        return str(_object(CONFIG).get("preset") or "standalone") if CONFIG.is_file() else "standalone"
    except SetupError:
        return "standalone"


def _console_text(variant: object) -> str:
    return "no console (GUI)" if variant == "no_terminal" else "console"


def _print_preset_table(presets: Dict[str, Dict[str, object]], current: str, numbered: bool = False) -> None:
    """One aligned line per preset: name, build type, console, use; the configured one is marked."""
    width = max((len(name) for name in presets), default=0)
    for number, (name, value) in enumerate(presets.items(), start=1):
        marker = styled("*", ANSI_GOOD) if name == current else " "
        build = "single .exe" if value.get("mode") == "onefile" else "folder"
        kind = f"{build}, {_console_text(value.get('variant'))}"
        if value.get("backend") == "pyinstaller":
            kind += ", PyInstaller"
        prefix = f"{number:>3}  " if numbered else "  "
        print(
            f"{prefix}{marker} {styled(name.ljust(width), ANSI_BOLD)}  {kind:<41}  {styled(value.get('description', ''), ANSI_DIM)}"
        )


def cmd_compilation_presets(_arguments: List[str]) -> None:
    """Show the build presets (folder, single file, GUI) and which one is used."""
    print_heading("Compilation presets")
    current = _configured_preset()
    _print_preset_table(_presets(), current)
    print()
    print_info('* = used by compile-app ("preset" in settings.json). Other choices: compile-app --preset NAME.')
    source = PRESETS if PRESETS.is_file() else DEFAULT_PRESETS
    print_fields([("Settings", CONFIG), ("Presets", source), ("Output", OUTPUT)])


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


def output_folder(build: BuildOptions, platform: str = "windows", keep: bool = False) -> Path:
    """compilation/output/<platform>/<preset>; a changed mode or console is added to the name, so it never
    overwrites the preset's normal build. keep=True adds the date and time: a copy that stays."""
    definition = _presets().get(build.preset, {})
    name = build.preset
    if definition.get("mode", build.mode) != build.mode:
        name += "-" + build.mode
    if platform == "windows" and definition.get("variant", build.variant) != build.variant:
        name += "-" + build.variant
    if keep:
        name += "-" + time.strftime("%Y-%m-%d_%H-%M-%S")
    return OUTPUT / platform / name


def reserve_output(target: Path) -> None:
    """Mark OUTPUT as ours and empty the target folder, so no file of an older build remains."""
    root = _resolved_output()
    if root not in target.resolve().parents:
        raise SetupError(f"Compilation build folder resolves outside {root}: {target}")
    if OUTPUT.exists() and not (OUTPUT / MARKER).is_file():
        raise SetupError(f"Refusing to reuse an unowned output folder: {OUTPUT}")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / MARKER).write_text("PyApp compilation output\n", encoding="utf-8")
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)


def build_command(
    python: str,
    script: Path,
    mode: str,
    terminal: bool,
    extra: List[str],
    output: Optional[Path] = None,
    backend: str = "nuitka",
) -> List[str]:
    """Build the configured application directly; launcher supervision is not bundled."""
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
            f"--name={script.stem}",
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
        f"--report={output / 'compilation-report.xml'}",
        # In CI (the "compile" GitHub Action) nobody can answer Nuitka's download questions.
        *(["--assume-yes-for-downloads"] if os.environ.get("CI") and "--assume-yes-for-downloads" not in extra else []),
        *extra,
        str(script),
    ]


def _ask_preset() -> Optional[str]:
    """From the menu: choose a preset by number; Enter keeps the configured one, q cancels."""
    presets = _presets()
    current = _configured_preset()
    print_heading("Choose a build preset")
    _print_preset_table(presets, current, numbered=True)
    print()
    answer = ask(f"Choose a number (Enter = {current}, q = cancel):").strip().lower()
    if answer in ("q", "n", "no", "cancel"):
        return None
    names = list(presets)
    if answer.isdecimal() and 1 <= int(answer) <= len(names):
        return names[int(answer) - 1]
    return answer or current


def cmd_compile_app(arguments: List[str]) -> None:
    """Build an .exe of the app with Nuitka or PyInstaller, using a preset; --dry-run only shows the command."""
    parser = argparse.ArgumentParser(description=cmd_compile_app.__doc__)
    parser.add_argument("variant", nargs="?", choices=("terminal", "no_terminal"), default=None)
    parser.add_argument("--mode", choices=("standalone", "onefile"), default=None)
    parser.add_argument("--preset", help="preset in compilation/presets.json; overrides settings.json")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--keep", action="store_true", help="build into a new dated folder instead of replacing")
    parser.add_argument("--choose", action="store_true", help="ask for the preset (the dev menu passes this)")
    options = parser.parse_args(arguments)
    if options.choose and not options.preset:
        options.preset = _ask_preset()
        if options.preset is None:
            print_info("Nothing was built.")
            return
    build = load_options(options.preset, options.mode, options.variant)
    s = settings()
    if options.dry_run:
        validate(s)
        python = paths.VENV_PYTHON_EXE
    else:
        python = prepare(s).exe
    target = output_folder(build, keep=options.keep)

    def command_with(extra: List[str]) -> List[str]:
        return build_command(
            python,
            Path(main_script_path(s)),
            build.mode,
            build.variant == "terminal",
            [*build.extra_args, *extra],
            target,
            build.backend,
        )

    menu = build_jump_list.menu_entries(s) if build.jump_list else []
    compiler = BACKENDS[build.backend][1]
    print_heading("Compile app")
    print_fields(
        [
            ("Preset", build.preset),
            ("Compiler", compiler),
            ("Build", "one folder (copy all of it)" if build.mode == "standalone" else "a single .exe file"),
            ("Console", _console_text(build.variant)),
            ("Taskbar menu", ", ".join(title for title, *_ in menu if title) or "none"),
            ("Main script", main_script_path(s)),
            ("Output", target),
            ("Replaces", "nothing (dated copy)" if options.keep else "the previous build of this preset"),
        ]
    )
    print(styled("  " + subprocess.list2cmdline(command_with([])), ANSI_DIM))
    print()
    if options.dry_run:
        return
    validate_sources(python, app_sources(Path(paths.PYTHON_SCRIPTS_DIR)))
    reserve_output(target)
    with temporary_compiler(python, build.backend) as env, tempfile.TemporaryDirectory(
        prefix="pyapp_jump_list_"
    ) as folder:
        extra = build_jump_list.add_to_build(menu, Path(folder), build.backend, build.mode, env) if menu else []
        result = subprocess.run(  # noqa: S603 - configured compiler, no shell
            command_with(extra), cwd=paths.PYTHON_SCRIPTS_DIR, env=env, check=False
        )
        if result.returncode:
            raise SetupError(f"{compiler} compilation failed; see the compiler output above.")
    print_success("Build completed.")
    executables = built_programs(target)
    print_fields([("Folder", target), *(("Program", path) for path in executables[:3])])
    print_info("Test it on a PC without Python before sharing it.")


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
    size = sum(path.stat().st_size for path in target.rglob("*") if path.is_file())
    shutil.rmtree(target)
    print_success(f"Removed the compilation output ({size / 1_000_000:.0f} MB): {target}")


# --- Private helpers ---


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


def _nuitka_option(key: str, item: str) -> str:
    """The Nuitka option for one entry of a structured settings.json list."""
    flags = {
        "plugins": "enable-plugin",
        "include_packages": "include-package",
        "include_package_data": "include-package-data",
        "include_data_files": "include-data-files",
        "include_data_dirs": "include-data-dir",
    }
    return f"--{flags[key]}={item}"


def _pyinstaller_option(key: str, item: str) -> str:
    """The PyInstaller option for one entry of a structured settings.json list."""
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
