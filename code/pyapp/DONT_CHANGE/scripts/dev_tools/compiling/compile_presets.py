"""The compilation presets and build settings: read, validate and list them (compilation.py builds)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Dict, Iterable, List, NamedTuple, Optional, Tuple

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.console_tools import print_warn
from pyapp.DONT_CHANGE.scripts.errors import SetupError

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
FALLBACK_PRESET = "pyinstaller-exe"
LINUX_FALLBACK_PRESET = "nuitka-folder-console"
WINDOWS_VARIANTS = ("terminal", "no_terminal", "browser")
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


class BuildOptions(NamedTuple):
    """Validated configuration after preset, settings and command-line overrides."""

    preset: str
    mode: str
    variant: str
    extra_args: List[str]
    backend: str = "nuitka"
    jump_list: bool = False  # give the program a taskbar menu (Windows)
    logs: bool = True  # let the program write logs and crash logs (Windows)
    start_test: bool = True  # --release: start the finished program once
    open_folder: bool = True  # show the finished build in Explorer


def read_object(path: Path) -> Dict[str, object]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise SetupError(f"Cannot read compilation configuration {path}: {error}") from error
    if not isinstance(value, dict):
        raise SetupError(f"{path}: expected a JSON object.")
    return {str(key): item for key, item in value.items()}


def settings_source(config: Optional[Path] = None) -> str:
    """Where the build settings are, for messages; ``config`` as in load_options."""
    path = CONFIG if config is None else config
    key = settings_key(path)
    return str(path) if key is None or path.is_file() else f'"{key}" in {CUSTOM_PRESETS}'


def load_options(
    preset: Optional[str], mode: Optional[str], variant: Optional[str], config: Optional[Path] = None
) -> BuildOptions:
    """Resolve command line > build settings > preset into the build options.

    ``config`` is CONFIG (Windows, the default), LINUX_CONFIG or another settings file.
    """
    data = build_settings(config)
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
        "also_folder",  # ignored for compatibility with existing settings files
        "start_test",
        "open_folder",
    }
    unknown = set(data) - known
    if unknown:
        raise SetupError("Unknown compilation settings: " + ", ".join(sorted(unknown)))
    selected = preset if preset is not None else data.get("preset", _fallback_preset(config))
    presets = base_presets()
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
    if not isinstance(chosen_variant, str) or chosen_variant not in WINDOWS_VARIANTS:
        raise SetupError("Compilation variant must be terminal, no_terminal or browser.")
    if chosen_variant == "browser" and chosen_mode != "onefile":
        raise SetupError("A browser terminal build requires onefile mode.")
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
    switches = {"logs": True, "start_test": True, "open_folder": True}
    for key, default in switches.items():
        switch = data.get(key, default)
        if not isinstance(switch, bool):
            raise SetupError(f"Compilation {key} must be true or false.")
        switches[key] = switch
    # Preset names also form an output-directory component.
    if not selected or any(character not in "abcdefghijklmnopqrstuvwxyz0123456789-_" for character in selected):
        raise SetupError("Preset names must use lowercase letters, numbers, hyphens or underscores.")
    return BuildOptions(selected, chosen_mode, chosen_variant, extra, str(backend), jump_list, **switches)


def all_presets() -> Dict[str, Dict[str, object]]:
    """List the base and custom presets, keeping the base list available for repairs."""
    presets = base_presets()
    try:
        presets.update(_custom_presets(presets))
    except SetupError as error:
        print_warn(error)
    return {name: value if isinstance(value, dict) else {} for name, value in presets.items()}


def windows_presets() -> Dict[str, Dict[str, object]]:
    return {name: preset for name, preset in all_presets().items() if preset.get("mode") == "onefile"}


def configured_preset(config: Optional[Path] = None) -> str:
    """The preset configured for this build platform."""
    try:
        return str(build_settings(config).get("preset") or _fallback_preset(config))
    except SetupError:
        return _fallback_preset(config)


def console_text(variant: object) -> str:
    return {"no_terminal": "no console (GUI)", "browser": "browser terminal"}.get(str(variant), "console")


def build_kind(preset: Dict[str, object]) -> str:
    """What a preset builds, e.g. "exe, no console"."""
    build = "exe" if preset.get("mode") == "onefile" else "folder"
    return f"{build}, {console_text(preset.get('variant'))}"


def preset_menu_groups() -> List[Tuple[str, List[Tuple[str, str, str]]]]:
    """Group Windows builds by launch mode, with preset and custom choices in each.

    A copy the app has not changed is left out: it builds the same as the preset next to it.
    """
    presets = windows_presets()
    base = base_presets()
    variants = {"terminal": "Console", "no_terminal": "No console", "browser": "Browser"}
    settings: Dict[str, object]
    try:
        settings = build_settings()
    except SetupError:
        settings = {}  # keep the edit and help options reachable
    groups: Dict[Tuple[str, bool], List[Tuple[str, str, str]]] = {
        (variant, custom): [] for variant in variants for custom in (False, True)
    }
    configured = configured_preset()
    unchanged = {name for name, copy in custom_copies(base).items() if presets.get(name) == copy} - {configured}
    for name in menu_order((name for name in presets if name not in unchanged), base):
        preset = presets[name]
        original_variant = str(preset.get("variant", ""))
        variant = str(settings.get("variant") or original_variant)
        if variant not in variants:
            continue
        custom = name not in base
        label = menu_label(name, base)
        if variant != original_variant and original_variant in variants:
            label += f" ({variants[original_variant]})"
        description = str(preset.get("description", ""))
        override = settings.get("backend")
        if isinstance(override, str) and override in BACKENDS and override != preset.get("backend", "nuitka"):
            description = f"Uses {BACKENDS[override][1]} from the Windows build settings."
        groups[variant, custom].append((name, label, description))
    return [
        (f"Windows {variants[variant]} · {'Custom' if custom else 'Presets'}", rows)
        for (variant, custom), rows in groups.items()
        if rows
    ]


def menu_order(presets: Iterable[str], base: Iterable[str]) -> List[str]:
    """Standard presets first, then their editable copies in the same order, then the app's other presets."""
    names, standard = list(presets), list(base)
    ordered = [name for name in standard if name in names]
    ordered += [f"custom-{name}" for name in standard if f"custom-{name}" in names]
    return ordered + [name for name in names if name not in ordered]


def menu_label(name: str, base: Iterable[str]) -> str:
    """The compiler of a standard preset or its copy; other presets keep the name from the settings file."""
    standard = set(base)
    original = name[len("custom-") :] if name not in standard and name.startswith("custom-") else name
    if original not in standard:
        return name
    compiler = "PyInstaller" if original.startswith("pyinstaller") else "Nuitka"
    return compiler + (" optimized" if "-optimized" in original else "")


def base_presets() -> Dict[str, object]:
    return _without_settings(read_object(base_presets_file()))


def base_presets_file() -> Path:
    return PRESETS if PRESETS.is_file() else DEFAULT_PRESETS


def build_settings(config: Optional[Path] = None) -> Dict[str, object]:
    """The settings for all builds of a platform: the app's own values over the standard ones.

    An unreadable file is an error, never a build without its settings.
    """
    path = CONFIG if config is None else config
    if path.is_file():
        return read_object(path)
    key = settings_key(path)
    merged: Dict[str, object] = {}
    for source in (base_presets_file(), CUSTOM_PRESETS):
        if key is None or not source.is_file():
            continue
        values = read_object(source).get(key, {})
        if not isinstance(values, dict):
            raise SetupError(f"{source}, {key}: expected a JSON object.")
        merged.update({str(name): value for name, value in values.items()})
    return merged


def custom_copies(base: Dict[str, object]) -> Dict[str, Dict[str, object]]:
    """The editable presets that a new custom preset file starts with."""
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


# --- Private helpers ---


def _strings(value: object, setting: str) -> List[str]:
    if not isinstance(value, list):
        raise SetupError(f"{setting} must be a list of strings.")
    result: List[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise SetupError(f"{setting} must contain nonempty strings.")
        result.append(item)
    return result


def _fallback_preset(config: Optional[Path]) -> str:
    return LINUX_FALLBACK_PRESET if config == LINUX_CONFIG else FALLBACK_PRESET


def _without_settings(presets: Dict[str, object]) -> Dict[str, object]:
    return {name: value for name, value in presets.items() if name not in (WINDOWS_SETTINGS, LINUX_SETTINGS)}


def settings_key(config: Path) -> Optional[str]:
    """The key in CUSTOM_PRESETS that replaces this settings file."""
    return {CONFIG: WINDOWS_SETTINGS, LINUX_CONFIG: LINUX_SETTINGS}.get(config)


def _custom_presets(base: Dict[str, object]) -> Dict[str, object]:
    path = CUSTOM_PRESETS
    if not path.is_file():
        return {}
    custom = _without_settings(read_object(path))
    duplicates = sorted(base.keys() & custom.keys())
    if duplicates:
        joined = ", ".join(duplicates)
        raise SetupError(f"{path}: choose new names for custom presets: {joined}.")
    for name, definition in custom.items():
        if not isinstance(definition, dict):
            raise SetupError(f"{path}, preset {name}: expected a JSON object.")
    return custom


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
