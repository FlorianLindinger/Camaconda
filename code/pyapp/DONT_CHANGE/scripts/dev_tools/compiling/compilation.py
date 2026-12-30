"""App syntax validation and explicit Nuitka or PyInstaller builds using the managed interpreter."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Callable, Dict, List, Optional, Set, Union

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.compiled import extras
from pyapp.DONT_CHANGE.scripts.console_tools import (
    ANSI_BOLD,
    ANSI_CAUTION,
    ANSI_DIM,
    ANSI_GOOD,
    ask,
    finish_tool,
    open_in_editor,
    print_fields,
    print_heading,
    print_info,
    print_success,
    print_warn,
    styled,
    tool_step,
    wait_for_enter,
)
from pyapp.DONT_CHANGE.scripts.dev_tools.common import (
    confirm,
    prepare,
    run_choice_menu,
    run_menu_action,
)
from pyapp.DONT_CHANGE.scripts.dev_tools.compiling import build_hints, build_parts, build_size, compile_presets
from pyapp.DONT_CHANGE.scripts.dev_tools.compiling.build_output import (
    OUTPUT,
    REBUILD_ACTIONS,
    cmd_compilation_rebuild,
    reserve_output,
    select_build_output,
)
from pyapp.DONT_CHANGE.scripts.dev_tools.compiling.build_tools import (
    installed_packages,
    lto_options,
    temporary_compiler,
    wants_lto,
    without_lto,
)
from pyapp.DONT_CHANGE.scripts.dev_tools.named_modules import OPTIONS, named_modules
from pyapp.DONT_CHANGE.scripts.errors import SetupError
from pyapp.DONT_CHANGE.scripts.settings.config import main_script_path, settings
from pyapp.DONT_CHANGE.scripts.settings.settings_validation import validate
from pyapp.DONT_CHANGE.scripts.standalone.app_logs import CRASH_LOGS, VARIABLES
from pyapp.DONT_CHANGE.scripts.standalone.processes import terminate_tree
from pyapp.DONT_CHANGE.scripts.standalone.user_state import installed_directory

START_TEST_SECONDS = 30.0


def _preset_lines(presets: Dict[str, Dict[str, object]], current: str) -> Dict[str, str]:
    """One aligned line per preset: name, build type, console, use; the configured one is marked."""
    width = max((len(name) for name in presets), default=0)
    kinds = {name: compile_presets.build_kind(value) for name, value in presets.items()}
    kind_width = max((len(kind) for kind in kinds.values()), default=0)
    return {
        name: f"{styled('*', ANSI_GOOD) if name == current else ' '} {styled(name.ljust(width), ANSI_BOLD)}  "
        f"{kinds[name]:<{kind_width}}  {styled(value.get('description', ''), ANSI_DIM)}"
        for name, value in presets.items()
    }


def _print_preset_table(presets: Dict[str, Dict[str, object]], current: str, numbered: bool = False) -> None:
    """The lines of _preset_lines, with the app's own presets under a heading."""
    base = compile_presets.base_presets()
    own_heading = f"Your presets (change them in compilation/{compile_presets.CUSTOM_PRESETS.name})"
    for number, (name, line) in enumerate(_preset_lines(presets, current).items(), start=1):
        if own_heading and name not in base:
            print(f"\n  {styled(own_heading, ANSI_BOLD)}")
            own_heading = ""
        print((f"{number:>3}  " if numbered else "  ") + line)


# What each choice behind a preset means: (heading, (choice, advantages, disadvantages), ...).
CHOICES = (
    (
        "Windows launch modes",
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
        (
            "Browser terminal (names with browser)",
            "shows prints and accepts input in the default browser",
            "requires a browser and Windows 10 version 1809 or later",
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
            "starts faster and gave the smallest build in the template benchmark; code is harder to read back",
            "builds take minutes and need a C compiler (downloaded if missing)",
        ),
        (
            "Nuitka optimized (names with optimized)",
            "fastest Python code in the template benchmark (LTO); startup similar to regular Nuitka",
            "builds take about twice as long; a module missing in the build gives only Python's normal error",
        ),
    ),
)


def cmd_compilation_help(_arguments: List[str]) -> None:
    """Compare launch modes, build times, startup, size, and runtime speed."""
    print_heading("Which preset?")
    for title, *choices in CHOICES:
        print()
        print(styled(title, ANSI_BOLD))
        for choice, advantages, disadvantages in choices:
            print(f"  {choice}")
            print(f"    {styled('+', ANSI_GOOD)} {advantages}")
            print(f"    {styled('-', ANSI_DIM)} {disadvantages}")
    print()
    print_info("Try PyInstaller for a quick first build. Choose No console for a GUI that has its own window.")
    print_info("Build time, startup, size, and runtime speed vary with the app and machine.")
    print_fields([("More", compile_presets.FOLDER / "README.md")])


def cmd_compilation_presets(_arguments: List[str]) -> None:
    """Show the Windows executable presets and which one is used."""
    print_heading("Compilation presets")
    current = compile_presets.configured_preset()
    _print_preset_table(compile_presets.windows_presets(), current)
    print()
    print_info('* = used by compile-app ("preset" in the Windows settings). Other choices: compile-app --preset NAME.')
    print_fields(
        [
            ("Windows settings", compile_presets.settings_source()),
            ("Linux settings", compile_presets.settings_source(compile_presets.LINUX_CONFIG)),
            ("Presets", compile_presets.base_presets_file()),
            ("Your presets", compile_presets.CUSTOM_PRESETS),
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


def cmd_compilation_edit(_arguments: List[str]) -> None:
    """Edit custom presets, platform defaults, and files to bundle."""
    path = compile_presets.CUSTOM_PRESETS
    if not path.is_file():
        starter = compile_presets.read_object(
            Path(paths.DATA_DIR) / "files/code/pyapp/compilation/modifiable_presets.json"
        )
        custom = {
            # Without the settings an old file still provides: they would have no effect here.
            **{
                key: starter[key]
                for old, key in (
                    (compile_presets.CONFIG, compile_presets.WINDOWS_SETTINGS),
                    (compile_presets.LINUX_CONFIG, compile_presets.LINUX_SETTINGS),
                )
                if not old.is_file()
            },
            **compile_presets.custom_copies(compile_presets.base_presets()),
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        # Another picker may have created the file while this one was preparing the copy.
        with contextlib.suppress(FileExistsError), path.open("x", encoding="utf-8") as file:
            file.write(json.dumps(custom, indent=2) + "\n")
    open_in_editor(str(path))
    print_info(f"Opened {path}")
    print_info("Change a custom-... preset or add your own. The all-... entries apply to every build.")
    for old in (compile_presets.CONFIG, compile_presets.LINUX_CONFIG):
        if old.is_file():
            print_info(
                f"{old} still has the settings for all builds and is used instead of {compile_presets.settings_key(old)}."
            )
    wait_for_enter("Save your changes, then press Enter to reload the list.")


def build_command(
    python: str,
    script: Path,
    terminal: bool,
    extra: List[str],
    output: Optional[Path] = None,
    backend: str = "nuitka",
    name: Optional[str] = None,
    *,
    browser: bool = False,
) -> List[str]:
    """The compiler's command; ``name`` is the .exe's without its ending (default: the script's)."""
    if output is None:
        output = OUTPUT / "build"
    if backend == "pyinstaller":
        return [
            python,
            "-m",
            "PyInstaller",
            "--noconfirm",
            # No --clean: PyInstaller's cache of analyzed DLLs makes a rebuild much faster. Its work
            # files are in the build folder, which reserve_output empties before every build.
            "--onefile",
            "--console" if terminal else "--windowed",
            *(["--hide-console=hide-early", "--python-option=u"] if browser else []),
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
        "--mode=onefile",
        "--windows-console-mode=" + ("hide" if browser else "force" if terminal else "disable"),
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
    config: Optional[Path] = None,
    accepts: Optional[Callable[[str], bool]] = None,
    mode: Optional[str] = None,
) -> Optional[str]:
    """Choose a preset by number, optionally filtering to compatible presets."""
    while True:
        current = compile_presets.configured_preset(config)
        print_heading("Choose a build preset")
        if accepts is None:
            presets = compile_presets.windows_presets()
        else:
            presets = {
                name: preset
                for name, preset in compile_presets.all_presets().items()
                if (mode is None or preset.get("mode") == mode) and accepts(name)
            }
            print_info("Linux presets use Nuitka in terminal mode.")
        if current not in presets:
            current = ""
        _print_preset_table(presets, current, numbered=True)
        print()
        if accepts is None:
            print("  h = Help")
        print("  r = What to do when a build already exists")
        print(f"  e = Edit your presets: opens compilation/{compile_presets.CUSTOM_PRESETS.name}")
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
    parser.add_argument("variant", nargs="?", choices=compile_presets.WINDOWS_VARIANTS, default=None)
    parser.add_argument("--mode", choices=("onefile",), default=None)
    parser.add_argument("--preset", help="preset name; overrides the Windows build settings")
    parser.add_argument("--dry-run", action="store_true", help="show the build command without running it")
    parser.add_argument("--on-existing", choices=REBUILD_ACTIONS, help="override how an existing build is handled")
    parser.add_argument("--keep", action="store_true", help="build into a new dated folder instead of replacing")
    parser.add_argument("--release", action="store_true", help="use start_test from the Windows build settings")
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


def start_test(
    program: Path,
    name: str,
    seconds: float = START_TEST_SECONDS,
    *,
    browser: bool = False,
    backend: str = "",
    user_data_folder: str = "",
) -> None:
    """Start the program once; SetupError when it ends with an error or writes a crash log.

    ``name`` is program_name. A program that still runs after ``seconds`` passed and is closed. One that asks for input waits for it.
    With the ``backend`` that built it, the error also says how to add a missing module or file.
    ``user_data_folder`` is the setting: the program writes its crash logs there.
    """
    print_info(f"Starting {program.name} once for up to {seconds:.0f} seconds ...")
    # Installed and portable (user_state_mode): the program decides at its start.
    folders = {installed_directory(name, user_data_folder), program.parent}

    def crash_reports() -> Set[Path]:
        files = (file for folder in folders for file in (folder / CRASH_LOGS).glob("*.txt"))
        return {file for file in files if not file.stem.endswith(VARIABLES)}

    before = crash_reports()

    def check(ended: Optional[int]) -> None:
        new = sorted(crash_reports() - before)
        if new:
            report = _written_text(new[-1])
            advice = _missing_part(report, backend) if backend else ""
            raise SetupError(f"{program.name} crashed at its start:\n{report}" + (f"\n\n{advice}" if advice else ""))
        if ended:
            raise SetupError(f"{program.name} ended with exit code {ended} at its start.")

    # The program this run has just built; its own folder must not be in use afterwards.
    env = {**os.environ, extras.TEST_START: "1"}
    if browser:
        env[build_parts.BROWSER_CHILD] = "1"
    process = subprocess.Popen([str(program)], stdin=subprocess.PIPE, cwd=tempfile.gettempdir(), env=env)  # noqa: S603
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
    print_heading("Build done", style=ANSI_GOOD)
    print_fields([("Preset", preset), ("Compiler", compiler)])
    print()
    print(f"  {styled(label, ANSI_GOOD)}")
    print(f"  {artifact}")


def print_build_size(target: Path, backend: str) -> None:
    """Show the largest packages in a Windows build, and tools that only developers need."""
    try:
        sizes = build_size.package_sizes(target, backend, Path(paths.PYTHON_SCRIPTS_DIR))
    except (OSError, ValueError) as error:  # e.g. a new compiler version; the build itself is fine
        print_info(f"The sizes of the packages could not be read: {error}.")
        return
    print()
    print("  Largest parts, unpacked (the .exe is compressed):")
    for line in build_size.size_lines(sizes):
        print(line)
    tools = build_size.development_tools(sizes)
    if tools:
        print()
        options = [build_size.EXCLUDE_OPTIONS[backend] + tool for tool in tools]
        print_warn(
            f"Usually needed only for development: {', '.join(tools)}\n"
            "Remove the import from your code. If a package imports it and your app works without it, leave it out.\n"
            + build_hints.settings_text("extra_args", options, compile_presets.settings_source())
        )


def _build(
    build: compile_presets.BuildOptions,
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
            build.variant != "no_terminal",
            [*arguments, *(OPTIONS[build.backend] + module for module in named), *extra],
            target,
            build.backend,
            name,
            browser=build.variant == "browser",
        )

    compiler = compile_presets.BACKENDS[build.backend][1]
    parts = build_parts.parts_for(s, build.variant, build.jump_list, build.logs, compiler, build.preset)
    print_heading("Compile app")
    print_fields(
        [
            ("Preset", build.preset),
            ("Compiler", compiler),
            ("Build", "a single .exe file"),
            ("Console", compile_presets.console_text(build.variant)),
            ("Program name", name + ".exe"),
            ("Splash screen", "yes" if parts.splash else "no"),
            ("Logs", f"{'crash logs in ' if parts.console else 'in '}Documents\\{name}" if build.logs else "none"),
            ("Version", " ".join(text for text in (parts.version, parts.copyright) if text) or "none (app_version)"),
            (
                "Updates",
                f"from {parts.update_repository}, "
                + ("once a day and in the menu" if parts.update_hint else "in the menu")
                if parts.update_repository
                else "none",
            ),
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
        extra = build_parts.add_to_build(parts, Path(folder), python, build.backend, env, build.extra_args)
        lto = build.backend == "nuitka" and wants_lto(build.extra_args)
        arguments, build_env = lto_options(python, build.extra_args, env) if lto else (build.extra_args, env)
        after = build_parts.end_scripts(Path(folder), build.backend)
        result = subprocess.run(  # noqa: S603 - configured compiler, no shell
            [*command_with(arguments, extra), *after], cwd=paths.PYTHON_SCRIPTS_DIR, env=build_env, check=False
        )
        if result.returncode and lto and _ask_build_without_lto(build.preset):
            result = subprocess.run(  # noqa: S603 - configured compiler, no shell
                [*command_with(without_lto(build.extra_args), extra), *after],
                cwd=paths.PYTHON_SCRIPTS_DIR,
                env=env,
                check=False,
            )
        if result.returncode:
            raise SetupError(f"{compiler} compilation failed; see the compiler output above.")
        licenses = build_parts.licenses_to_share(parts, Path(folder), target)
    program = target / (name + ".exe")
    if not program.is_file():
        print()
        raise SetupError(f"The compiler finished without the expected executable: {program}")
    print_build_result(build.preset, compiler, "Windows executable to share", program)
    if licenses is not None:
        print()
        print_warn(
            f"This program has no taskbar menu that opens its license texts, so {licenses.name} is beside the .exe.\n"
            "Share both files if a license in it asks for that (most do), unless your app shows the texts."
        )
    print_build_size(target, build.backend)
    print()
    print_info("Test the build on a Windows PC without Python before sharing it.")
    return program


# --- Private helpers ---


def _compile_github(options: argparse.Namespace) -> None:
    s = settings()
    validate(s)
    presets: List[str] = s.github_compilation_preset
    if options.preset is not None:
        presets = [options.preset]
    if not presets:
        print_info("No GitHub compilation presets selected. Skipping compilation.")
        finish_tool("CANCELLED")
        return
    builds = [_windows_options(preset, options.mode, options.variant) for preset in presets]
    for index, build in enumerate(builds, start=1):
        label = re.sub(r"[^a-zA-Z0-9._-]", "-", build.preset).rstrip(".")
        if len(builds) > 1:
            tool_step(index - 1, len(builds))
        if not _compile_build(options, build, github_group=f"{index}-{label}"):
            return
    if not options.dry_run:
        finish_tool("DONE", folder=OUTPUT / "github-windows", open_folder=builds[0].open_folder)


def _compile_selected(options: argparse.Namespace, preset: Optional[str]) -> None:
    _compile_build(options, _windows_options(preset, options.mode, options.variant))


def _windows_options(
    preset: Optional[str], mode: Optional[str], variant: Optional[str]
) -> compile_presets.BuildOptions:
    build = compile_presets.load_options(preset, mode, variant)
    if build.mode != "onefile":
        raise SetupError("Windows compilation only builds a single .exe. Choose a onefile preset or use Make portable.")
    return build


def _compile_build(
    options: argparse.Namespace, build: compile_presets.BuildOptions, github_group: Optional[str] = None
) -> bool:
    if build.backend == "pyinstaller":
        for argument in build.extra_args:
            option, separator, picture = argument.partition("=")
            if option != "--splash" or not separator:
                continue
            if not Path(picture).is_file():
                raise SetupError(
                    f"PyInstaller splash image is missing or is not a file: {Path(picture).resolve()}\n"
                    f"Check --splash in {compile_presets.settings_source()}. Relative paths start in the code folder."
                )
    action = options.on_existing or ("prompt" if options.choose else "replace")
    destination = select_build_output(
        build, action, keep=options.keep, dry_run=options.dry_run, github_group=github_group
    )
    if destination is None:
        return False
    target, replace = destination
    s = settings()
    if options.dry_run:
        validate(s)
        python = paths.VENV_PYTHON_EXE
    else:
        python = prepare(s).exe
    program = _build(build, s, python, target, options.dry_run, replace=replace)
    if program is not None and options.release and build.start_test:
        start_test(
            program,
            s.program_name,
            browser=build.variant == "browser",
            backend=build.backend,
            user_data_folder=getattr(s, "user_data_folder", ""),
        )
    if program is None and not options.dry_run:
        raise SetupError(f"The Windows build did not produce an executable in {target}.")
    if program is not None and github_group is None and not options.dry_run:
        finish_tool("DONE", folder=program, open_folder=build.open_folder)
    return True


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


def _missing_part(report: str, backend: str) -> str:
    places = build_hints.Places(
        Path(paths.PYTHON_SCRIPTS_DIR), Path(main_script_path()), Path(paths.VENV_DIR) / "Lib" / "site-packages"
    )
    return build_hints.missing_part(report, backend, places, compile_presets.settings_source())


def _written_text(file: Path, seconds: float = 3) -> str:
    """The text of a file another process has just created, once it has written it."""
    end = time.monotonic() + seconds
    text = ""
    while time.monotonic() < end:
        before, text = text, file.read_text(encoding="utf-8", errors="replace")
        if text and text == before:
            break
        time.sleep(0.1)
    return text
