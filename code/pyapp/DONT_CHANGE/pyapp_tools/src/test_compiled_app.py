"""Build one program with each compiler and use everything the launcher adds to compiled apps.

    test_compiled_app.bat                both compilers
    test_compiled_app.bat pyinstaller    only this one (faster)

Each program is a single .exe without a console, started without Python and uv on PATH. It checks its
version details, a module loaded by name, worker processes, the log, the license texts, installing and
deleting a package, the crash messages of a Python error and of an interpreter crash, and uninstalling.

Windows opens for a moment and the checks answer them: leave the PC alone for that minute. The program has
a unique name; its files in Documents, in AppData and in the Recycle Bin are removed afterwards.
Needs the internet for the package. Nuitka needs a C compiler or downloads one.
"""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from ctypes import wintypes
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import _ui
from _paths import CODE_DIR, VENV_PYTHON
from test_compilation_presets import copy_launcher

sys.path.insert(0, str(CODE_DIR))
from pyapp.DONT_CHANGE.scripts.dev_tools import build_parts, compilation
from pyapp.DONT_CHANGE.scripts.dev_tools.named_modules import OPTIONS, named_modules
from pyapp.DONT_CHANGE.scripts.standalone.app_logs import CRASH_LOGS, LOGS, data_folder
from pyapp.DONT_CHANGE.scripts.standalone.processes import terminate_tree

PRESETS = {"pyinstaller": "pyinstaller-exe", "nuitka": "nuitka-exe"}
VERSION = "1.2.3"
PACKAGE = "iniconfig"  # small, without dependencies
MAIN = f'''"""Does what PYAPP_EXE_TEST says and writes what it found into PYAPP_EXE_RESULT."""
import importlib
import json
import multiprocessing
import os
import time
from pathlib import Path

import pyapp_api

PLUGIN = "plugins.by_name"


def work(number):
    return number * 2


def package_in_worker(_):
    return importlib.import_module("{PACKAGE}").__name__


def use_features():
    info = pyapp_api.runtime_info()
    found = {{"name": info.app_name, "version": info.app_version, "build": info.build}}
    found["module"] = importlib.import_module(PLUGIN).VALUE
    print("a printed line")
    with multiprocessing.Pool(2) as pool:
        found["workers"] = pool.map(work, [1, 2])
    found["installed"] = pyapp_api.add_packages("{PACKAGE}")
    found["package"] = importlib.import_module("{PACKAGE}").__name__
    return found


def use_package_again():
    with multiprocessing.Pool(1) as pool:
        found = {{"worker": pool.map(package_in_worker, [0])[0], "size": pyapp_api.added_packages_size() > 0}}
    found["deleted"] = pyapp_api.delete_added_packages()
    return {{**found, "left": pyapp_api.added_packages_size()}}


def main():
    task = os.environ["PYAPP_EXE_TEST"]
    found = {{}}
    if task == "features":
        found = use_features()
    elif task == "package":
        found = use_package_again()
    elif task == "error":
        raise RuntimeError("an error on purpose")
    elif task == "crash":
        import faulthandler

        faulthandler._sigsegv()
    elif task == "next start":
        time.sleep(10)  # the message comes while the program runs
    elif task == "uninstall":
        found = {{"agreed": pyapp_api.uninstall([os.environ["PYAPP_EXE_SETTINGS"]])}}
    Path(os.environ["PYAPP_EXE_RESULT"]).write_text(json.dumps(found), encoding="utf-8")


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
'''
RUN_TIMEOUT_SECONDS = 240  # the first start of a new .exe is scanned; installing downloads uv and Python
FIRST_BUTTON, MESSAGE_BOX_OK = 1000, 2  # control numbers of text_dialog.py and of Windows


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("compilers", nargs="*", help="pyinstaller, nuitka (default: both)")
    compilers = parser.parse_args(argv).compilers or list(PRESETS)
    unknown = [name for name in compilers if name not in PRESETS]
    if unknown:
        parser.error(f"unknown compiler: {', '.join(unknown)}")
    _ui.heading("Test compiled apps")
    _ui.fields([("Compilers", ", ".join(compilers)), ("Python", VENV_PYTHON)])
    if not VENV_PYTHON.is_file():
        _ui.error("The app's environment is missing. Run Setup first.")
        return 2
    results: List[Tuple[str, str, str]] = []
    for backend in compilers:
        with tempfile.TemporaryDirectory(prefix="pyapp_exe_") as folder:
            # Unique: the program writes into the real Documents and AppData.
            name = f"PyApp exe test {uuid.uuid4().hex[:8]}"
            app = _App(name, Path(folder).resolve())
            try:
                _ui.step(f"Building with {compilation.BACKENDS[backend][1]} ...")
                _build(app, backend)
                results += [(backend, check, result) for check, result in _check(app)]
            except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                results.append((backend, "build", f"failed: {error}"))
            finally:
                app.clean_up()
    _ui.heading("Result")
    _ui.table(("compiler", "check", "result"), results)
    _ui.blank_line()
    if any(result != "passed" for _, _, result in results):
        _ui.error("Compiled apps do not work as documented.")
        return 1
    _ui.success("Compiled apps work with both compilers." if len(compilers) > 1 else "Compiled apps work.")
    return 0


# --- Private helpers ---


class _App:
    """The program under test and the places it writes to."""

    def __init__(self, name: str, work: Path) -> None:
        self.name, self.work = name, work
        self.program = work / "program" / f"{name}.exe"
        self.local = Path(os.environ["LOCALAPPDATA"], name)
        self.documents = data_folder(name)
        self.settings = self.local / "settings.json"
        self.measurement = self.documents / "measurement.txt"

    def run(self, task: str, dialogs: Sequence[Tuple[str, int]] = ()) -> Tuple[int, Dict[str, object], List[str]]:
        """Start it and answer its dialogs, given as (title, button number), in this order.

        Returns the exit code, what the program found and the texts of the dialogs.
        """
        result = self.work / f"{task}.json"
        system = str(Path(os.environ["SYSTEMROOT"], "System32"))
        env = {**os.environ, "PATH": system, "PYAPP_EXE_TEST": task, "PYAPP_EXE_RESULT": str(result)}
        env.update(PYAPP_EXE_SETTINGS=str(self.settings))
        env = {key: value for key, value in env.items() if not key.upper().startswith(("PYTHON", "VIRTUAL_ENV"))}
        process = subprocess.Popen([str(self.program)], env=env, cwd=self.work)  # noqa: S603 - the program just built
        end = time.monotonic() + RUN_TIMEOUT_SECONDS
        waiting = list(dialogs)
        texts: List[str] = []
        try:
            while waiting or process.poll() is None:
                if time.monotonic() > end:
                    missing = f'the window "{waiting[0][0]}" did not open' if waiting else "the program did not end"
                    raise RuntimeError(f"{missing} within {RUN_TIMEOUT_SECONDS} s")
                window = _find_window(waiting[0][0]) if waiting else 0
                if window:
                    texts.append(_window_text(window))
                    _click(window, waiting.pop(0)[1])
                time.sleep(0.2)
        finally:
            if process.poll() is None:
                terminate_tree(process.pid)
        found = json.loads(result.read_text(encoding="utf-8")) if result.is_file() else {}
        return process.returncode, found, texts

    def clean_up(self) -> None:
        for folder in (self.local, self.documents, Path(tempfile.gettempdir(), f"uninstall {self.name}")):
            for _ in range(20):
                shutil.rmtree(str(folder), ignore_errors=True)
                if not folder.exists():
                    break
                time.sleep(0.5)  # the program's last process is still ending
        for drive in {self.work.drive, self.local.drive, self.documents.drive}:
            _empty_recycle_bin(drive, self.name)


def _build(app: _App, backend: str) -> None:
    source = app.work / "app"
    (source / "plugins").mkdir(parents=True)
    copy_launcher(source)
    main_script = source / "main.py"
    main_script.write_text(MAIN, encoding="utf-8")
    (source / "plugins" / "__init__.py").touch()
    (source / "plugins" / "by_name.py").write_text('VALUE = "loaded by name"\n', encoding="utf-8")
    build = compilation.load_options(PRESETS[backend], None, None, config=app.work / "no_settings.json")
    output, package = app.work / "output", app.work / "parts"
    package.mkdir()
    python = str(VENV_PYTHON)
    versions = [f"{name}=={version}" for name, version in sorted(compilation.installed_packages(python).items())]
    parts = build_parts.Parts(
        app.name, VERSION, logs=True, splash=True, build=f"{backend}, single file", built_with=versions
    )
    with compilation.temporary_compiler(python, backend, fallback_dir=app.work) as env:
        extra = [
            *build.extra_args,
            *(
                OPTIONS[backend] + name
                for name in named_modules(main_script, [main_script, *source.glob("plugins/*.py")])
            ),
        ]
        extra += build_parts.add_to_build(parts, package, python, backend, build.mode, env, extra)
        if backend == "nuitka":
            extra += ["--assume-yes-for-downloads", "--jobs=2"]
        command = compilation.build_command(
            python, main_script, build.mode, False, extra, output, backend, build_parts.file_name(app.name)
        )
        # The app's Python runs the compiler with the preset's options.
        built = subprocess.run(  # noqa: S603
            command,
            cwd=source,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=False,
        )
    _ui.info("\n".join(built.stdout.decode("utf-8", "replace").splitlines()))
    programs = [path for path in compilation.built_programs(output) if path.name == app.program.name]
    if built.returncode or not programs:
        raise RuntimeError(f"the build failed (exit code {built.returncode})")
    app.program.parent.mkdir()
    # Nuitka leaves the folder a single file was made from beside it: the outer one is the result.
    shutil.copyfile(str(min(programs, key=lambda path: len(path.parts))), str(app.program))


def _check(app: _App) -> List[Tuple[str, str]]:
    """Every check in order, also after a failed one: (what, "passed" or the problem)."""
    checks: Tuple[Tuple[str, Callable[[_App], None]], ...] = (
        ("details, module, workers, install", _check_features),
        ("installed package, delete it", _check_package),
        ("message after a Python error", _check_error),
        ("message after a crash", _check_crash),
        ("uninstall", _check_uninstall),
    )
    results = []
    for title, check in checks:
        _ui.step(title)
        try:
            check(app)
            results.append((title, "passed"))
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
            results.append((title, f"failed: {error}"))
    return results


def _check_features(app: _App) -> None:
    code, found, _ = app.run("features")
    _expect("exit code", code, 0)
    expected = {"name": app.name, "version": VERSION, "module": "loaded by name", "workers": [2, 4]}
    for key, value in {**expected, "installed": True, "package": PACKAGE}.items():
        _expect(key, found.get(key), value)
    logs = [path.read_text(encoding="utf-8") for path in (app.documents / LOGS).glob("*.txt")]
    _expect("number of logs", len(logs), 1)  # workers write none
    _expect("the print is in the log", "a printed line" in logs[0], True)
    licenses = (app.documents / "licenses.txt").read_text(encoding="utf-8")
    _expect("first line of licenses.txt", licenses.startswith(f"{app.name} {VERSION} ("), True)


def _check_package(app: _App) -> None:
    code, found, _ = app.run("package")
    _expect("exit code", code, 0)
    _expect("package", found, {"worker": PACKAGE, "size": True, "deleted": "deleted", "left": 0})


def _check_error(app: _App) -> None:
    close = 1  # the first button opens the crash log
    code, _, texts = app.run("error", [(app.name, FIRST_BUTTON + close)])
    _expect("the program failed", code != 0, True)
    _expect("the message names the error", "an error on purpose" in texts[0], True)
    logs = list((app.documents / CRASH_LOGS).glob("*.txt"))
    _expect("crash logs", len(logs), 1)
    _expect("the crash log has the traceback", "Traceback" in logs[0].read_text(encoding="utf-8"), True)


def _check_crash(app: _App) -> None:
    code, _, _ = app.run("crash")
    _expect("the program crashed", code != 0, True)
    # The interpreter could show nothing then, so the next start does.
    _, _, texts = app.run("next start", [(app.name, FIRST_BUTTON + 1)])
    _expect("the next start tells about it", "stopped unexpectedly" in texts[0], True)


def _check_uninstall(app: _App) -> None:
    app.local.mkdir(exist_ok=True)
    for path in (app.settings, app.measurement):
        path.write_text("{}", encoding="utf-8")
    title = f"Uninstall {app.name}"
    agree, refuse = FIRST_BUTTON, FIRST_BUTTON + 1
    _, found, _ = app.run("uninstall", [(title, refuse)])
    _expect("answer after Cancel", found, {"agreed": False})
    _expect("the program is still there", app.program.exists(), True)
    _, found, texts = app.run("uninstall", [(title, agree), (title, MESSAGE_BOX_OK)])
    _expect("answer after Uninstall", found, {"agreed": True})
    for path in (app.program, app.settings, app.documents / LOGS):
        _expect(f"the question names {path.name}", str(path) in texts[0], True)
        _expect(f"{path.name} still exists", path.exists(), False)
    _expect("the folder in AppData still exists", app.local.exists(), False)
    _expect("the person's own file is still there", app.measurement.exists(), True)


def _expect(what: str, found: object, expected: object) -> None:
    if found != expected:
        raise RuntimeError(f"{what}: {found!r} instead of {expected!r}")


def _find_window(title: str) -> int:
    """The dialog with this title, once its text is there; 0 without one."""
    user = ctypes.WinDLL("user32")
    user.FindWindowW.restype = wintypes.HWND
    dialog = "#32770"
    return user.FindWindowW(dialog, title) or 0


def _window_text(window: int) -> str:
    """The texts of all controls in a dialog."""
    time.sleep(0.5)  # it fills in its text after opening
    user = ctypes.WinDLL("user32")
    texts: List[str] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(control: int, _data: int) -> bool:
        get_text, size = 0xD, 10000
        text = ctypes.create_unicode_buffer(size)
        user.SendMessageW(wintypes.HWND(control), get_text, size, text)
        texts.append(text.value)
        return True

    user.EnumChildWindows(wintypes.HWND(window), visit, 0)
    return "\n".join(texts)


def _click(window: int, button: int) -> None:
    user, command = ctypes.WinDLL("user32"), 0x111
    user.PostMessageW(wintypes.HWND(window), command, button, 0)
    end = time.monotonic() + 10
    while user.IsWindow(wintypes.HWND(window)) and time.monotonic() < end:
        time.sleep(0.1)  # the next dialog can have the same title


def _empty_recycle_bin(drive: str, name: str) -> None:
    """Delete what came from this test: Windows keeps the original path in $I..., the content in $R...."""
    for info in Path(f"{drive}\\$Recycle.Bin").glob("S-*/$I*"):
        with contextlib.suppress(OSError):
            if name.encode("utf-16-le") not in info.read_bytes():
                continue
            content = info.with_name("$R" + info.name[2:])
            if content.is_dir():
                shutil.rmtree(str(content))
            else:
                content.unlink()
            info.unlink()


if __name__ == "__main__":
    raise SystemExit(_ui.run(main))
