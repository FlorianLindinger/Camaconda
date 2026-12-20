"""What a build gets from the launcher: logs, the splash screen, license texts and the taskbar menu.

A compiled app runs without the launcher, so these parts come as a small package (PACKAGE) that the
program starts before its main script. The parts themselves are in scripts/standalone.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import subprocess
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Dict, List, NamedTuple, Sequence, Union

from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.console_tools import print_info, print_warn
from pyapp.DONT_CHANGE.scripts.dev_tools.build_jump_list import DATA_FOLDER, LICENSES, SYSTEM, menu_entries
from pyapp.DONT_CHANGE.scripts.standalone.app_jump_list import Entry
from pyapp.DONT_CHANGE.scripts.standalone.file_tools import sanitize_filename

PACKAGE = "pyapp_build"
# Own splash screens in extra_args win.
SPLASH_OPTIONS = {"nuitka": "--onefile-windows-splash-screen-image", "pyinstaller": "--splash"}

START_CODE = f"""try:
    import {PACKAGE}
    {PACKAGE}.start()
except Exception:
    pass
"""
PACKAGE_CODE = '''"""Started before the main script of this program; written by PyApp-Template's compile-app."""

import os
import shutil
import sys
from pathlib import Path

NAME = {name!r}
INFO = {info!r}  # read by pyapp_api
FOLDER = Path()


def start():
    global FOLDER
    if "PYAPP_UNINSTALL" in os.environ and "--multiprocessing-fork" not in sys.argv:
        _finish_uninstall()
    try:
        _packages()  # worker processes need them too
    except Exception:
        pass
    if "--multiprocessing-fork" in sys.argv:
        return
    from .app_logs import data_folder

    FOLDER = data_folder({folder!r})
    for part in (_logs, _splash, _icon, _licenses, _menu, _updates):
        try:
            part()
        except Exception:  # an extra must not stop the program
            pass


def uninstall(places):
    """pyapp_api.uninstall: the program's files and the given ones."""
    from .app_uninstall import uninstall as ask

    local = Path(os.environ["LOCALAPPDATA"], {folder!r})
    own = [*local.glob("packages*"), local / "update_check.json"]
    own += [FOLDER / name for name in ("logs", "crash logs", {licenses!r})]
    return ask(NAME, [*own, *places], [local, FOLDER], {single_file!r})


def _finish_uninstall():
    from .app_splash import start as close_splash
    from .app_uninstall import finish

    close_splash(0)
    finish(NAME)


def _packages():
    from .app_packages import start

    start(str(Path(os.environ["LOCALAPPDATA"], {folder!r}, "packages")), {built_with!r})


def _logs():
    if {logs!r}:
        from .app_logs import start

        start(NAME, str(FOLDER), {version!r}, console={console!r}, report_url={report_url!r}, build={build!r})


def _updates():
    if {update_repository!r}:
        from .app_update_hint import start

        state = Path(os.environ["LOCALAPPDATA"], {folder!r}, "update_check.json")
        start(NAME, {version!r}, {update_repository!r}, str(state))


def _splash():
    from .app_splash import start

    start()


def _icon():
    from .app_icon import start

    start()


def _licenses():
    # Beside the logs: a single-file program unpacks this package into a temporary folder.
    source, target = Path(__file__).with_name({licenses!r}), FOLDER / {licenses!r}
    if source.is_file() and (not target.is_file() or source.read_bytes() != target.read_bytes()):
        shutil.copyfile(source, target)


def _menu():
    from urllib.parse import quote

    from .app_jump_list import start
    from .app_logs import system_line

    texts = {{{marker!r}: str(FOLDER), {system!r}: quote(system_line(NAME, {version!r}, {build!r}))}}
    entries = []
    for title, kind, address, icon in {entries!r}:
        for marker, text in texts.items():
            address = address.replace(marker, text)
        entries.append((title, kind, address, icon))
    start(entries, str(Path(__file__).parent))
'''
NUITKA_PLUGIN = f"""from nuitka.plugins.PluginBase import NuitkaPluginBase


class PyAppBuild(NuitkaPluginBase):
    plugin_name = "pyapp-build"
    plugin_desc = "Starts the launcher's parts before the main script."

    @staticmethod
    def createPreModuleLoadCode(module):
        if module.getFullName() == "__main__":
            return {START_CODE!r}, "Logs, splash screen and taskbar menu."
"""
# PyInstaller runs hook files itself. Its splash screen is a fixed picture, so this one adds the
# moving loading bar to the script that shows it; without it the picture still shows.
PYINSTALLER_HOOK = """try:
    from PyInstaller.building.splash import Splash

    if not hasattr(Splash, "pyapp_original"):
        Splash.pyapp_original = Splash.generate_script
        Splash.generate_script = lambda self: self.pyapp_original() + {script!r}
except Exception:
    pass
"""


class Parts(NamedTuple):
    """What one build gets."""

    name: str  # the app's name, also the .exe's
    version: str = ""
    entries: Sequence[Entry] = ()  # the taskbar menu
    logs: bool = False
    console: bool = False
    splash: bool = False
    report_url: str = ""  # where the crash message reports a problem
    update_repository: str = ""  # "owner/name" to look for newer releases
    copyright: str = ""  # for the file's details in Explorer
    build: str = ""  # how it was built, for logs and problem reports
    help_url: str = ""  # what pyapp_api.open_help opens
    github_page: str = ""  # what pyapp_api.open_github_page opens
    built_with: Sequence[str] = ()  # "name==version" of the app's packages


def file_name(program_name: str) -> str:
    """The .exe's name without its ending, and that of its folder in Documents."""
    return sanitize_filename(program_name, max_length=100)


def parts_for(
    s: Union[ModuleType, SimpleNamespace],
    mode: str,
    variant: str,
    jump_list: bool = True,
    logs: bool = True,
    compiler: str = "",
) -> Parts:
    """What a build with these options gets, from the developer settings.

    GitHub addresses need an explicit github_repository, like in the taskbar menu (build_jump_list).
    """
    from pyapp.DONT_CHANGE.scripts.config import help_target
    from pyapp.DONT_CHANGE.scripts.github.issues import github_page, new_issue_url, update_repository

    console = variant == "terminal"
    version = (getattr(s, "app_version", None) or "").strip()
    named = bool((s.github_repository or "").strip())
    help_address = help_target(s)
    updates = named and version and getattr(s, "check_for_app_updates", False)
    return Parts(
        name=s.program_name,
        version=version,
        entries=menu_entries(s, True, logs and not console, logs) if jump_list else (),
        logs=logs,
        console=console,
        splash=splash_wanted(s, mode, variant),
        report_url=new_issue_url(s, "bug") if named and logs else "",
        # A console program may run in scripts: no message that waits for a click.
        update_repository=update_repository(s) if updates and not console else "",
        copyright=_copyright(),
        # Only a web address: the project's files are not part of the build.
        help_url=help_address if re.match(r"https?://", help_address) else "",
        github_page=github_page(s) if named else "",
        build=", ".join(
            part
            for part in (
                compiler,
                "one folder" if mode == "standalone" else "single file",
                "with console" if console else "no console",
            )
            if part
        ),
    )


def add_to_build(
    parts: Parts, folder: Path, python: str, backend: str, mode: str, env: Dict[str, str], extra_args: Sequence[str]
) -> List[str]:
    """Write the package into ``folder``, put it on the compiler's import path; returns the compiler options.

    Parameters
    ----------
    parts
        What the build gets.
    folder
        An existing folder that stays until the compiler finished.
    python
        The app's Python: the license texts are those of its packages.
    backend
        "nuitka" or "pyinstaller".
    mode
        "standalone" or "onefile". A single file unpacks into a temporary folder, so its menu has
        the program's icon instead of separate ones.
    env
        The compiler's environment; changed here.
    extra_args
        The other compiler options: a splash screen of the app's own replaces this one.
    """
    package = folder / PACKAGE
    package.mkdir()
    modules = ["app_logs.py", "leak_patterns.py", "app_splash.py", "app_icon.py", "app_packages.py"]
    modules += ["app_uninstall.py", "text_dialog.py"]
    modules += ["app_jump_list.py", "jump_list.py", "com_tools.py"]
    if parts.update_repository:
        modules.append("app_update_hint.py")  # only then: it needs the network modules
    for name in modules:
        shutil.copyfile(Path(paths.SCRIPTS_DIR) / "standalone" / name, package / name)
    code = PACKAGE_CODE.format(
        name=parts.name,
        folder=file_name(parts.name),
        logs=parts.logs,
        version=parts.version,
        console=parts.console,
        report_url=parts.report_url,
        update_repository=parts.update_repository,
        licenses=LICENSES,
        entries=list(parts.entries),
        marker=DATA_FOLDER,
        system=SYSTEM,
        build=parts.build,
        built_with=list(parts.built_with),
        single_file=mode == "onefile",
        info={
            "version": parts.version,
            "build": parts.build,
            "help": parts.help_url,
            "github": parts.github_page,
        },
    )
    (package / "__init__.py").write_text(code, encoding="utf-8")
    env["PYTHONPATH"] = str(folder) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    data: List[Path] = []
    if _write_licenses(folder / LICENSES, python):
        # The file that people open from the taskbar menu also tells them what they have.
        texts = (folder / LICENSES).read_text(encoding="utf-8")
        title = f"{parts.name} {parts.version}".strip() + (f" ({parts.build})" if parts.build else "")
        (folder / LICENSES).write_text(f"{title}\n\n{texts}", encoding="utf-8")
        data.append(folder / LICENSES)
    if mode == "standalone":
        from pyapp.DONT_CHANGE.scripts.desktop.shortcuts import jump_list_icon

        for name in (icon for _, _, _, icon in parts.entries if icon):
            picture = jump_list_icon(name, "")  # the app's own one when there is one
            if picture:
                data.append(folder / f"{name}.ico")
                shutil.copyfile(picture, data[-1])
    own_splash = any(argument.startswith(SPLASH_OPTIONS[backend]) for argument in extra_args)
    options = _splash_options(parts, folder, backend) if parts.splash and not own_splash else []
    options += _details_options(parts, folder, backend, extra_args)
    if backend == "pyinstaller":
        if parts.splash or own_splash:
            options.append("--hidden-import=pyi_splash")  # closes it, see app_splash.py
        hook = folder / "start_pyapp_build.py"
        hook.write_text(START_CODE, encoding="utf-8")
        return [
            f"--runtime-hook={hook}",
            f"--hidden-import={PACKAGE}",
            *(f"--add-data={path}{os.pathsep}{PACKAGE}" for path in data),
            *options,
        ]
    plugin = folder / "nuitka_plugin.py"
    plugin.write_text(NUITKA_PLUGIN, encoding="utf-8")
    return [
        f"--user-plugin={plugin}",
        f"--include-package={PACKAGE}",
        *(f"--include-data-files={path}={PACKAGE}/{path.name}" for path in data),
        *options,
    ]


def splash_wanted(s: Union[ModuleType, SimpleNamespace], mode: str, variant: str) -> bool:
    """A single .exe without a console shows the splash while it unpacks, if normal starts show it too."""
    shown = getattr(s, "show_splash_screen_for_no_terminal_start", False)
    return mode == "onefile" and variant == "no_terminal" and bool(shown)


# --- Private helpers ---


def _copyright() -> str:
    """The first copyright line of the app's license file; "" without one."""
    for path in sorted(Path(paths.SHORTCUT_OUTPUT_DIR).glob("LICEN[CS]E*")):
        with contextlib.suppress(OSError):
            match = re.search(r"(?mi)^\W*(Copyright\b.*\d{4}.*)$", path.read_text(encoding="utf-8", errors="replace"))
            if match:
                return match.group(1).strip()
    return ""


def _details_options(parts: Parts, folder: Path, backend: str, extra_args: Sequence[str]) -> List[str]:
    """Name, version and copyright for Explorer's Properties > Details; own options in extra_args win."""
    numbers = re.match(r"\d+(?:\.\d+){0,3}", parts.version.lstrip("v"))
    four = ([int(part) for part in numbers.group().split(".")] + [0, 0, 0])[:4] if numbers else [0, 0, 0, 0]
    if backend == "nuitka":
        own = ("--product-", "--file-version", "--file-description", "--copyright", "--company-name")
        # Nuitka needs a version for any of them.
        if not numbers or max(four) > 65535 or any(argument.startswith(own) for argument in extra_args):
            return []
        version = ".".join(str(part) for part in four)
        return [
            f"--product-name={parts.name}",
            f"--file-description={parts.name}",
            f"--product-version={version}",
            f"--file-version={version}",
            *([f"--copyright={parts.copyright}"] if parts.copyright else []),
        ]
    if max(four) > 65535 or any(argument.startswith("--version-file") for argument in extra_args):
        return []
    texts = {
        "FileDescription": parts.name,
        "ProductName": parts.name,
        "OriginalFilename": file_name(parts.name) + ".exe",
        "FileVersion": parts.version,
        "ProductVersion": parts.version,
        "LegalCopyright": parts.copyright,
    }
    values = ", ".join(f"StringStruct({key!r}, {value!r})" for key, value in texts.items() if value)
    details = folder / "version_details.txt"
    details.write_text(
        f"VSVersionInfo(ffi=FixedFileInfo(filevers={tuple(four)}, prodvers={tuple(four)}), kids=["
        f"StringFileInfo([StringTable('040904B0', [{values}])]), "
        "VarFileInfo([VarStruct('Translation', [1033, 1200])])])\n",
        encoding="utf-8",
    )
    return [f"--version-file={details}"]


def _splash_options(parts: Parts, folder: Path, backend: str) -> List[str]:
    """Draw the splash screen of a normal start as a picture; [] when this PC cannot (e.g. without Tk)."""
    from pyapp.DONT_CHANGE.scripts.config import settings
    from pyapp.DONT_CHANGE.scripts.desktop.splash import picture_command

    picture = folder / "splash.png"
    # PyInstaller's window has no half-transparent pixels, so no glow around the card.
    command = picture_command(settings(), str(picture), flat=backend == "pyinstaller")
    # Fixed helper, separate literal arguments.
    drawn = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", check=False)  # noqa: S603
    if drawn.returncode or not picture.is_file():
        reason = ((drawn.stderr or "").strip().splitlines() or ["unknown error"])[-1]
        print_warn(f"The splash screen could not be drawn, so {parts.name} starts without one ({reason}).")
        return []
    options = [f"{SPLASH_OPTIONS[backend]}={picture}"]
    if backend == "pyinstaller":
        hooks = folder / "hooks"
        hooks.mkdir()
        (hooks / f"hook-{PACKAGE}.py").write_text(PYINSTALLER_HOOK.format(script=drawn.stdout), encoding="utf-8")
        options.append(f"--additional-hooks-dir={hooks}")
    return options


def _write_licenses(target: Path, python: str) -> bool:
    """Collect the license texts of Python and of every package in the app's environment."""
    worker = Path(__file__).with_name("license_texts.py")
    command = [python, "-X", "utf8", str(worker), str(target), str(Path(paths.DATA_DIR) / "licenses")]
    # The app's Python runs the launcher's own script.
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", check=False)  # noqa: S603
    if result.returncode:
        reason = ((result.stderr or "").strip().splitlines() or ["unknown error"])[-1]
        print_warn(f"The license texts of the packages could not be collected ({reason}).")
        return False
    print_info(result.stdout.strip())
    return True
