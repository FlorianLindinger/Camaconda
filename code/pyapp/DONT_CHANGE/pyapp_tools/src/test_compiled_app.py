"""Build one program with each compiler and use everything the launcher adds to compiled apps.

    test_compiled_app.bat                both compilers
    test_compiled_app.bat pyinstaller    only this one (faster)

Each program is a single .exe without a console, started without Python and uv on PATH. It checks its
version details, a module loaded by name, worker processes, the log, the license texts, installing and
deleting a package, pyapp_api, the taskbar menu, the restart after a crash, launcher and EXE settings parity,
the crash messages of a Python error and of an interpreter crash, and uninstalling. A second program with
a console checks its window, the prefixes, the working directory, the end of every kind of run (exit
codes, time limit, Ctrl+C) and how an update replaces the .exe.

Its windows open on a desktop nobody sees and the checks answer them there. Set PYAPP_TEST_VISIBLE_WINDOWS=1
to watch them; only then does the check know a taskbar and tray. The program has a unique name; its disposable data folder and its files in AppData and in the Recycle Bin are removed afterwards.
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
import threading
import time
import uuid
from ctypes import wintypes
from pathlib import Path
from types import SimpleNamespace
from typing import Callable, Dict, List, Optional, Sequence, Tuple
from unittest import mock

import _background
import _defender
import _ui
from _hidden_desktop import hidden, is_hidden
from _paths import CODE_DIR, DONT_CHANGE_DIR, VENV_PYTHON
from test_compilation_presets import copy_launcher

sys.path.insert(0, str(CODE_DIR))
from pyapp.DONT_CHANGE.browser_terminal.pseudoconsole import PseudoConsole
from pyapp.DONT_CHANGE.scripts.compiled import update
from pyapp.DONT_CHANGE.scripts.dev_tools.compiling import (
    build_jump_list,
    build_output,
    build_parts,
    build_tools,
    compilation,
    compile_presets,
)
from pyapp.DONT_CHANGE.scripts.dev_tools.named_modules import OPTIONS, named_modules
from pyapp.DONT_CHANGE.scripts.standalone import app_uninstall
from pyapp.DONT_CHANGE.scripts.standalone.app_logs import CRASH_LOGS, LOGS
from pyapp.DONT_CHANGE.scripts.standalone.processes import terminate_tree
from pyapp.DONT_CHANGE.scripts.standalone.user_state import locations, open_state

PRESETS = {"pyinstaller": "pyinstaller-exe", "nuitka": "nuitka-exe"}
VERSION = "1.2.3"
PACKAGE = "iniconfig"  # small, without dependencies
RUN_TIMEOUT_SECONDS = 240  # first start is scanned; installing downloads uv and Python
MAIN = f'''"""Does what EXE_PROBE_TEST says and writes what it found into EXE_PROBE_RESULT."""
import importlib
import json
import multiprocessing
import os
import sys
import threading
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


def observe(window, predicate, seconds):
    deadline = time.monotonic() + seconds
    while not predicate() and time.monotonic() < deadline:
        window.update()
        time.sleep(0.05)
    return bool(predicate())


def shows_project_icon(hwnd):
    import pyapp_build
    from pyapp.DONT_CHANGE.scripts.desktop.app_window_settings import _load_icon, _render, _window_icon

    icon = _window_icon(hwnd)
    project_icon = str(Path(pyapp_build.__file__).with_name("app.ico"))
    return bool(icon) and _render(icon) == _render(_load_icon(project_icon, 11, 12))  # SM_C?ICON


def window_probe(result, check_tray):
    import ctypes
    from ctypes import wintypes
    import tkinter as tk

    from pyapp.DONT_CHANGE.scripts.app_api.app_api_support import own_gui_window

    window = tk.Tk()
    window.update()
    user = ctypes.WinDLL("user32")
    hwnd = wintypes.HWND(own_gui_window())
    from pyapp.DONT_CHANGE.scripts.desktop.app_window_settings import _window_title

    titled = observe(window, lambda: _window_title(hwnd) == os.environ["PROGRAM_NAME"], 4)
    window.title("Compiled window probe")
    with_icon = observe(window, lambda: shows_project_icon(hwnd), 4)
    if check_tray:
        started = pyapp_api.minimize_to_tray(notify=False)
        hidden = started and observe(window, lambda: not user.IsWindowVisible(hwnd), 4)
        window.destroy()
        return {{"started": started, "hidden_in_tray": hidden}}

    presses = []

    def allow_close():
        presses.append("close")
        return len(presses) > 1

    closed = []
    window.protocol("WM_DELETE_WINDOW", lambda: closed.append(True))
    if not pyapp_api.on_close(allow_close):
        raise RuntimeError("The EXE close callback could not be installed.")
    window.iconify()
    if not observe(window, lambda: user.IsIconic(hwnd), 4):
        raise RuntimeError("The probe window could not minimize.")
    forwarded = []
    if not pyapp_api.on_new_start(lambda args, folder: forwarded.append([args, folder])):
        raise RuntimeError("The EXE could not register for forwarded starts.")
    result.with_suffix(".ready").touch()
    checked = result.with_suffix(".checked")
    restored = observe(window, lambda: checked.exists() and not user.IsIconic(hwnd) and forwarded, {RUN_TIMEOUT_SECONDS + 30})
    user.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE, as if the user clicked X
    vetoed = observe(window, lambda: len(presses) == 1, 4) and not closed
    user.PostMessageW(hwnd, 0x0010, 0, 0)
    accepted = observe(window, lambda: closed, 4)
    window.destroy()
    return {{"restored": restored, "vetoed": vetoed, "closed": accepted, "titled": titled, "with_icon": with_icon, "forwarded": forwarded}}


def use_api():
    """The functions that need the launcher's parts of the build."""
    import tkinter as tk
    import webbrowser

    from pyapp.DONT_CHANGE.scripts.app_api.app_api_support import own_gui_window

    opened = []
    webbrowser.open = lambda address, *_: opened.append(address) or True
    print("a line for the report")
    try:
        raise ValueError("handled on purpose")
    except ValueError:
        crash_log = pyapp_api.report_error(note="probe")
    with pyapp_api.keep_awake():
        found = {{"instances": pyapp_api.instance_count(), "title": pyapp_api.set_title("x")}}
    found["report"] = Path(crash_log).read_text(encoding="utf-8")
    Path(crash_log).unlink()
    found["issue"] = pyapp_api.report_issue("bug", attach=None) and opened[0]
    window = tk.Tk()
    window.update()
    hwnd = own_gui_window()
    found["close to tray"] = pyapp_api.close_to_tray(notify=False)
    closed = []
    window.protocol("WM_DELETE_WINDOW", lambda: closed.append(True))
    import ctypes

    ctypes.WinDLL("user32").PostMessageW(ctypes.c_void_p(hwnd), 0x0010, 0, 0)
    observe(window, lambda: closed, 2)
    found["stayed open"] = not closed
    window.destroy()
    return found


def use_menu(result):
    """Shows a window until the taskbar menu's Stop; the test starts the tasks of the menu itself."""
    import ctypes
    import tkinter as tk

    from pyapp.DONT_CHANGE.scripts.app_api.app_api_support import own_gui_window
    from pyapp.DONT_CHANGE.scripts.desktop.app_window_settings import is_topmost
    from pyapp_build import jump_list

    write = jump_list.set_tasks

    def record(app_id, tasks):
        write(app_id, tasks)
        staging = result.with_suffix(".writing")
        staging.write_text(json.dumps({{"id": app_id, "tasks": [task._asdict() for task in tasks]}}), encoding="utf-8")
        staging.replace(result.with_suffix(".menu"))

    jump_list.set_tasks = record
    window = tk.Tk()
    window.title("Compiled menu probe")
    window.update()
    hwnd = own_gui_window()
    user = ctypes.WinDLL("user32")
    seen = {{}}
    # "starts" counts the runs: the menu's Restart ends this one and starts another.
    starts = result.with_suffix(".starts")
    with starts.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(sys.argv[1:]) + "\\n")

    def look():
        # The first run of the entry turns it on, a hidden window means the tray.
        for name, now in (("topmost", is_topmost(hwnd)), ("hidden", not user.IsWindowVisible(ctypes.c_void_p(hwnd)))):
            if now and name not in seen:
                seen[name] = True
                result.with_suffix("." + name).touch()
        window.after(100, look)

    look()
    window.mainloop()
    return seen


def main():
    task = os.environ["EXE_PROBE_TEST"]
    result = Path(os.environ["EXE_PROBE_RESULT"])
    found = {{}}
    if task == "parity restart":
        marker = result.with_suffix(".restarting")
        if not marker.exists():
            marker.write_text(json.dumps({{"arguments": sys.argv[1:], "directory": os.getcwd()}}), encoding="utf-8")
            sys.argv[1:] = ["changed after startup"]
            os.chdir(result.parent / "program")
            pyapp_api.restart()
            raise RuntimeError("restart returned")
        found = {{"arguments": sys.argv[1:], "directory": os.getcwd()}}
    elif task in ("parity focus", "parity tray"):
        found = window_probe(result, task == "parity tray")
    elif task == "parity duplicate":
        found = {{"duplicate ran": True}}
    elif task == "parity launch":
        found = {{
            "args": sys.argv[1:],
            "environment": os.environ.get("EXE_PROBE_CONFIG"),
            "name": os.environ.get("PROGRAM_NAME"),
        }}
    elif task == "parity stop":
        import tkinter as tk

        from pyapp_build import STOP_REQUEST

        window = tk.Tk()
        window.title("Compiled Stop probe")
        window.protocol("WM_DELETE_WINDOW", window.destroy)

        def cleanup():
            result.with_suffix(".cleanup").touch()
            pyapp_api.shutdown_complete()

        pyapp_api.on_shutdown_requested(cleanup)
        pyapp_api.on_stop(lambda: result.with_suffix(".stopped").touch())
        result.with_suffix(".ready").write_text(STOP_REQUEST, encoding="utf-8")
        window.mainloop()
        found = {{"closed": True}}
    elif task == "parity reload":
        settings = importlib.import_module("settings")
        path = Path(settings.__file__)
        initial = path.read_bytes()
        changed = threading.Event()
        if not pyapp_api.on_settings_changed(changed.set):
            raise RuntimeError("settings watcher did not start")
        try:
            path.write_bytes(initial.replace(b"installed", b"refreshed"))
            if not changed.wait(8):
                raise RuntimeError("settings watcher did not report the save")
            found = {{"value": settings.PROBE_VALUE}}
        finally:
            path.write_bytes(initial)
    elif task == "parity reset":
        found = {{"reset": pyapp_api.reset_settings()}}
    elif task.startswith("parity "):
        state = pyapp_api.open_user_state()
        settings = importlib.import_module("settings")
        found = {{
            "settings": str(Path(settings.__file__).resolve()),
            "setting": settings.PROBE_VALUE,
            "profile": str(state.path.resolve()),
            "geometry": state.values.get("geometry"),
            "launcher": pyapp_api.launched(),
        }}
        if task == "parity save":
            state.values["geometry"] = "480x240+10+20"
            state.save()
    elif task == "features":
        found = use_features()
    elif task == "package":
        found = use_package_again()
    elif task == "api":
        found = use_api()
    elif task == "menu":
        found = use_menu(result)
    elif task == "error":
        raise RuntimeError("an error on purpose")
    elif task == "crash":
        import faulthandler

        faulthandler._sigsegv()
    elif task == "next start":
        time.sleep(10)  # the message comes while the program runs
    elif task == "uninstall":
        found = {{"agreed": pyapp_api.uninstall([os.environ["EXE_PROBE_SETTINGS"]])}}
    staging = result.with_suffix(".tmp")
    staging.write_text(json.dumps(found), encoding="utf-8")
    staging.replace(result)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
'''
CONSOLE_MAIN = """import json
import os
import sys
import time
from pathlib import Path

task = sys.argv[1]
print(f"runs {task}")
print("folder " + os.getcwd())
if task == "exit code":
    raise SystemExit(3)
if task == "sys.exit":
    sys.exit(4)
if task == "error":
    secret_value = 42
    raise ValueError("an error on purpose")
if task in ("hang", "interrupt"):
    print("waiting")
    while True:
        time.sleep(0.1)
if task == "updated":
    Path(sys.argv[2]).write_text(json.dumps([sys.executable, os.getcwd()]), encoding="utf-8")
print("last line")
"""
TIME_LIMIT_SECONDS = 25  # longer than the other checks of the console program need
CLOSE_PROMPT = "Press Enter to close this window."
REPO_START = """import json
import subprocess
import sys
from types import SimpleNamespace

from pyapp.DONT_CHANGE.scripts.actions import start_program
from pyapp.DONT_CHANGE.scripts.standalone.processes import terminate_tree

# Use the interpreter that already runs the test. The probe itself needs no extra packages.
start_program.ensure_environment = lambda **kwargs: SimpleNamespace(exe=sys.executable, flags=())
acknowledge = start_program.wait_for_watchdog


def wait(child, run_dir, mode, until_window=False):
    code = acknowledge(child, run_dir, mode, until_window)
    try:
        child.wait(timeout=90)
        result = run_dir / 'result.json'
        outcome = json.loads(result.read_text(encoding="utf-8")) if result.is_file() else {}
        if status := outcome.get("wrapper_exit_code"):
            print(outcome.get("summary", ""))
            return status
        return code
    except subprocess.TimeoutExpired:
        terminate_tree(child.pid)
        raise


start_program.wait_for_watchdog = wait
raise SystemExit(start_program.main())
"""
DEFAULT_SETTINGS = "PROBE_VALUE = 'default'\n"
FIRST_BUTTON = 1000  # first button in text_dialog.py


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("compilers", nargs="*", help="pyinstaller, nuitka (default: both)")
    parser.add_argument(
        "--parity-only",
        action="store_true",
        help="check settings, profiles and window lifecycle without the other checks",
    )
    parser.add_argument("--console-only", action="store_true", help="check only the program with a console")
    arguments = parser.parse_args(argv)
    compilers = arguments.compilers or list(PRESETS)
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
            # Unique: the package installer and uninstaller use AppData and the Recycle Bin.
            name = f"PyApp exe test {uuid.uuid4().hex[:8]}"
            app = _App(name, Path(folder).resolve(), backend)
            try:
                (app.source / "plugins").mkdir(parents=True)
                copy_launcher(app.source)
                if not arguments.console_only:
                    _ui.step(f"Building with {compile_presets.BACKENDS[backend][1]} ...")
                    _build(app, backend)
                    results += [(backend, check, result) for check, result in _check(app, arguments.parity_only)]
                if not arguments.parity_only:
                    results += [(backend, check, result) for check, result in _check_console_program(app)]
            except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                results.append((backend, "build", _problem(app, error)))
            finally:
                app.clean_up()
    _ui.heading("Result")
    _ui.table(
        ("compiler", "check", "result"),
        [(backend, title, _ui.check_result(result)) for backend, title, result in results],
    )
    _ui.blank_line()
    problems = [result for _, _, result in results if result != "passed"]
    if any(result.startswith(_defender.BLOCKED) for result in problems):
        _ui.warn(_defender.EXPLANATION)
    if problems:
        blocked = all(result.startswith(_defender.BLOCKED) for result in problems)
        _ui.error("Not tested completely." if blocked else "Compiled apps do not work as documented.")
        return 1
    if arguments.parity_only:
        _ui.success("Settings, GUI profile and compiled lifecycle checks passed.")
    else:
        _ui.success("Compiled apps work with both compilers." if len(compilers) > 1 else "Compiled apps work.")
    return 0


# --- Private helpers ---


def _problem(app: _App, error: BaseException) -> str:
    """The result of a check that ended with this error."""
    return _defender.describe(f"failed: {error}", app.work, error)


class _App:
    """The program under test and the places it writes to."""

    def __init__(self, name: str, work: Path, backend: str) -> None:
        self.name, self.work, self.backend = name, work, backend
        self.program = work / "program" / f"{name}.exe"
        self.source = work / "app"
        self.local = work / "AppData" / name
        self.documents = work / "installed"
        self.settings = self.local / "settings.json"
        self.measurement = self.documents / "measurement.txt"

    def run(
        self,
        task: str,
        dialogs: Sequence[Tuple[str, Optional[int]]] = (),
        *,
        repository: bool = False,
        arguments: Sequence[str] = (),
    ) -> Tuple[int, Dict[str, object], List[str]]:
        """Start it and answer the given dialogs in order. None dismisses a notification window.

        Returns the exit code, what the program found and the texts of the dialogs.
        """
        result = self.work / f"{task}.json"
        result.unlink(missing_ok=True)
        process = self.start(task, result, repository=repository, arguments=arguments)
        end = time.monotonic() + RUN_TIMEOUT_SECONDS
        waiting = list(dialogs)
        texts: List[str] = []
        try:
            while waiting or process.poll() is None:
                # The uninstall helper opens its final dialog after the original process exits.
                if waiting and not texts and process.poll() is not None:
                    raise RuntimeError(
                        f"{task}: exited with code {process.returncode} before showing {waiting[0][0]!r}"
                    )
                if time.monotonic() > end:
                    missing = f'the window "{waiting[0][0]}" did not open' if waiting else "the program did not end"
                    raise RuntimeError(f"{missing} within {RUN_TIMEOUT_SECONDS} s")
                if task.startswith("parity "):
                    fatal = _find_window(self.name)
                    if fatal:
                        problem = _window_text(fatal)
                        _click(fatal, FIRST_BUTTON)
                        raise RuntimeError(f"{task}: {problem}")
                window = _find_window(waiting[0][0]) if waiting else 0
                if window:
                    texts.append(_window_text(window))
                    _click(window, waiting.pop(0)[1])
                elif not waiting or waiting[0][0] != f"{self.name} \u2014 Settings":
                    conflict = _find_window(f"{self.name} \u2014 Settings")
                    if conflict:
                        raise RuntimeError(f"{task}: unexpected storage prompt: {_window_text(conflict)}")
                time.sleep(0.2)
        finally:
            if process.poll() is None:
                terminate_tree(process.pid)
        found = json.loads(result.read_text(encoding="utf-8")) if result.is_file() else {}
        return process.returncode, found, texts

    def start(
        self, task: str, result: Path, *, repository: bool = False, arguments: Sequence[str] = ()
    ) -> subprocess.Popen[bytes]:
        system = str(Path(os.environ["SYSTEMROOT"], "System32"))
        env = {**os.environ, "PATH": system, "EXE_PROBE_TEST": task, "EXE_PROBE_RESULT": str(result)}
        env.update(EXE_PROBE_SETTINGS=str(self.settings), LOCALAPPDATA=str(self.local.parent))
        env = {key: value for key, value in env.items() if not key.upper().startswith(("PYTHON", "VIRTUAL_ENV"))}
        command = [str(self.program)]
        if repository:
            command = [str(VENV_PYTHON), "-B", str(self.source / "parity_start.py"), ""]
            env.update(PYAPP_LAUNCH_MODE="no_terminal", PYAPP_BATCH_ARGUMENTS="1")
        return subprocess.Popen([*command, *arguments], env=env, cwd=self.work)  # noqa: S603 - test fixture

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
    source = app.source
    main_script = source / "main.py"
    launcher = source / "pyapp" / "DONT_CHANGE"
    data = launcher / "data"
    data.mkdir()
    shutil.copyfile(DONT_CHANGE_DIR / "data" / "developer_settings_default.py", data / "developer_settings_default.py")
    (source / "parity_start.py").write_text(REPO_START, encoding="utf-8")
    (source / "pyapp" / "developer_settings.py").write_text(
        f"program_name = {app.name!r}\napp_version = {VERSION!r}\n"
        f"user_state_id = {app.name!r}\nuser_data_folder = {str(app.documents)!r}\n"
        "user_state_mode = 'prompt_installed'\nuser_settings_path = '../settings.py'\n"
        "show_splash_screen_for_no_terminal_start = False\n"
        "main_args = ['configured argument']\nmain_environment = {'EXE_PROBE_CONFIG': 'from settings'}\n"
        "enable_log_for_no_terminal_start = False\nenable_crash_log = False\non_failure = [\x27close\x27]\n",
        encoding="utf-8",
    )
    defaults = source / "pyapp" / "default_settings.py"
    defaults.write_text(DEFAULT_SETTINGS, encoding="utf-8")
    main_script.write_text(MAIN, encoding="utf-8")
    (source / "plugins" / "__init__.py").touch()
    (source / "plugins" / "by_name.py").write_text('VALUE = "loaded by name"\n', encoding="utf-8")
    build = compile_presets.load_options(PRESETS[backend], None, None, config=app.work / "no_settings.json")
    output, package = app.work / "output", app.work / "parts"
    package.mkdir()
    python = str(VENV_PYTHON)
    versions = [f"{name}=={version}" for name, version in sorted(build_tools.installed_packages(python).items())]
    settings = SimpleNamespace(
        program_name=app.name,
        app_version=VERSION,
        github_repository="",
        user_data_folder=str(app.documents),
        user_state_id=app.name,
        main_args=["configured argument"],
        main_environment={"EXE_PROBE_CONFIG": "from settings"},
        instance_policy="focus",
        restart_after_crash=1,
        log_path="run %Y-%m-%d.txt",
    )
    actions = ("logs", "crash_logs", "minimize_to_tray", "always_on_top", "restart", "stop")
    menu = SimpleNamespace(program_name=app.name, github_repository="", taskbar_jump_list=dict.fromkeys(actions, "on"))
    recovery = source / "recover.py"
    recovery.write_text(
        "import os, sys\nfrom pathlib import Path\n"
        "Path(os.environ['EXE_PROBE_RESULT']).with_suffix('.recovered').write_text(sys.argv[-1])\n",
        encoding="utf-8",
    )
    parts = build_parts.parts_for(settings, "no_terminal", jump_list=False, compiler=backend)._replace(
        splash=True,
        built_with=versions,
        user_settings_file=source / "settings.py",
        user_settings_defaults=defaults,
        recovery_script=recovery,
        entries=build_jump_list.menu_entries(menu, licenses=True, logs=True, crash_logs=True),
        issues={
            "github_repository": "example/app",
            "problem_reports": True,
            "feature_requests": True,
            "issue_log_lines": 20,
        },
    )
    named = [
        OPTIONS[backend] + name for name in named_modules(main_script, [main_script, *source.glob("plugins/*.py")])
    ]
    _compile(app, main_script, parts, package, output, [*build.extra_args, *named])


def _compile(
    app: _App, main_script: Path, parts: build_parts.Parts, package: Path, output: Path, extra: List[str]
) -> None:
    """Build app.program with the launcher's parts, as compile-app does."""
    python, backend = str(VENV_PYTHON), app.backend
    with build_tools.temporary_compiler(python, backend, fallback_dir=app.work) as env:
        extra += build_parts.add_to_build(parts, package, python, backend, env, extra)
        if backend == "nuitka":
            extra += ["--assume-yes-for-downloads", "--jobs=2", "--enable-plugin=tk-inter"]
        command = compilation.build_command(
            python, main_script, parts.console, extra, output, backend, build_parts.file_name(app.name)
        ) + build_parts.end_scripts(package, backend)
        # The app's Python runs the compiler with the preset's options.
        built = subprocess.run(  # noqa: S603
            command,
            cwd=main_script.parent,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=False,
        )
    _ui.info("\n".join(built.stdout.decode("utf-8", "replace").splitlines()))
    programs = [path for path in build_output.built_programs(output) if path.name == app.program.name]
    if built.returncode or not programs:
        raise RuntimeError(f"the build failed (exit code {built.returncode})")
    app.program.parent.mkdir(exist_ok=True)
    # Nuitka leaves the folder a single file was made from beside it: the outer one is the result.
    shutil.copyfile(str(min(programs, key=lambda path: len(path.parts))), str(app.program))


def _check(app: _App, parity_only: bool) -> List[Tuple[str, str]]:
    """Every check in order, also after a failed one: (what, "passed" or the problem)."""
    checks: Tuple[Tuple[str, Callable[[_App], None]], ...] = (
        ("settings, profile, focus and restart", _check_parity),
        ("details, module, workers, install", _check_features),
        ("installed package, delete it", _check_package),
        ("pyapp_api functions", _check_api),
        ("taskbar menu", _check_menu),
        ("restart and message after a Python error", _check_error),
        ("message after a crash", _check_crash),
        ("uninstall", _check_uninstall),
    )
    results = []
    for title, check in checks[:1] if parity_only else checks:
        _ui.step(title)
        try:
            check(app)
            results.append((title, "passed"))
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
            results.append((title, _problem(app, error)))
    return results


def _check_parity(app: _App) -> None:
    app.documents.mkdir()
    installed = app.documents / "settings.py"
    installed.write_text("PROBE_VALUE = 'installed'\n", encoding="utf-8")
    code, saved, _ = app.run("parity save", repository=True)
    _expect("repo exit code", code, 0)
    _expect(
        "repo settings and profile",
        saved,
        {
            "settings": str(installed.resolve()),
            "setting": "installed",
            "profile": str(app.documents / "gui-state.json"),
            "geometry": None,
            "launcher": True,
        },
    )
    code, found, _ = app.run("parity restore")
    _expect("EXE exit code", code, 0)
    _expect("EXE settings and profile", found, {**saved, "launcher": False, "geometry": "480x240+10+20"})

    for repository in (True, False):
        code, launch, _ = app.run("parity launch", repository=repository, arguments=["extra"])
        _expect("launch exit code", code, 0)
        _expect(
            "launch arguments and environment",
            launch,
            {"args": ["configured argument", "extra"], "environment": "from settings", "name": app.name},
        )
        code, changed, _ = app.run("parity reload", repository=repository)
        _expect("settings reload exit code", code, 0)
        _expect("settings reloaded in the running process", changed, {"value": "refreshed"})
        _check_reset(app, installed, repository)
    _check_focus_and_restart(app)
    _check_stop(app)

    # Each launch has its own portable copy. Give both copies a different profile and settings.
    title = f"{app.name} \u2014 Settings"
    for repository, folder in ((True, app.source), (False, app.program.parent)):
        portable = folder / "settings.py"
        portable.write_text("PROBE_VALUE = 'portable'\n", encoding="utf-8")
        generated = folder / ("pyapp/generated" if repository else "generated")
        paths = locations(app.name, "portable", generated, app.documents)
        local = open_state(paths, 1, VERSION, None, None, lambda *_: 1)
        local.values["geometry"] = "640x320+20+40"
        local.save()
        try:
            code, found, texts = app.run("parity local", [(title, FIRST_BUTTON + 1)], repository=repository)
            _expect("conflict exit code", code, 0)
            _expect("conflict title and content", "GUI state:" in texts[0], True)
            _expect("selected settings path", found.get("settings"), str(portable.resolve()))
            _expect("selected settings value", found.get("setting"), "portable")
            _expect("selected GUI state", found.get("geometry"), "640x320+20+40")
        finally:
            portable.unlink(missing_ok=True)
            paths.portable_file.unlink(missing_ok=True)


def _check_reset(app: _App, installed: Path, repository: bool) -> None:
    """reset_settings() writes the shipped defaults and keeps the old file; puts everything back."""
    before = installed.read_bytes()
    backups = app.documents / "settings backups"
    try:
        code, found, _ = app.run("parity reset", repository=repository)
        _expect("reset exit code", code, 0)
        _expect("settings reset", found, {"reset": True})
        _expect("settings after the reset", installed.read_text(encoding="utf-8"), DEFAULT_SETTINGS)
        _expect("backup of the old settings", [path.read_bytes() for path in backups.glob("*.py")], [before])
    finally:
        installed.write_bytes(before)
        shutil.rmtree(str(backups), ignore_errors=True)


def _check_focus_and_restart(app: _App) -> None:
    result = app.work / "focus.json"
    first = app.start("parity focus", result)
    try:
        _wait_for_file(result.with_suffix(".ready"))
        code, duplicate, _ = app.run("parity duplicate", arguments=["file to open"])
        _expect("duplicate exit code", code, 0)
        _expect("duplicate skipped main", duplicate, {})
        result.with_suffix(".checked").touch()
        _expect("first instance exit code", first.wait(timeout=20), 0)
        found = json.loads(result.read_text(encoding="utf-8"))
        _expect("first instance restored", found["restored"], True)
        _expect("default GUI named after app", found["titled"], True)
        _expect("default GUI has the project's icon", found["with_icon"], True)
        _expect("second start forwarded", found["forwarded"], [[["file to open"], str(app.work)]])
        _expect("first close vetoed", found["vetoed"], True)
        _expect("second close accepted", found["closed"], True)
    finally:
        if first.poll() is None:
            terminate_tree(first.pid)

    code, tray, _ = app.run("parity tray")
    _expect("tray exit code", code, 0)
    _expect("tray controller started", tray.get("started"), True)
    _ui.info(
        "Verified the native tray transition."
        if tray.get("hidden_in_tray")
        else "The tray controller started. Explorer did not hide the window in this session."
    )

    arguments = ["", "with spaces", 'with "quotes"', "trail\\", "& literal"]
    result = app.work / "parity restart.json"
    code, _, _ = app.run("parity restart", arguments=arguments)
    _expect("original process exit code", code, 0)
    _wait_for_file(result)
    original = json.loads(result.with_suffix(".restarting").read_text(encoding="utf-8"))
    arguments = ["configured argument", *arguments]
    if app.backend == "nuitka" and original["arguments"] == [arguments[0], *arguments[2:]]:
        _ui.warn("The Nuitka one-file bootloader dropped the empty argument before Python started.")
    else:
        _expect("original command line", original["arguments"], arguments)
    _expect("original directory", original["directory"], str(app.work))
    _expect(
        "restored command line and directory",
        json.loads(result.read_text(encoding="utf-8")),
        original,
    )


def _wait_for_file(path: Path) -> None:
    until = time.monotonic() + 30
    while not path.is_file() and time.monotonic() < until:
        time.sleep(0.1)
    if not path.is_file():
        raise RuntimeError(f"The probe did not create {path.name}.")


def _check_stop(app: _App) -> None:
    result = app.work / "stop.json"
    process = app.start("parity stop", result)
    try:
        ready = result.with_suffix(".ready")
        _wait_for_file(ready)
        request = Path(ready.read_text(encoding="utf-8"))
        request.write_text("cleanup", encoding="utf-8")
        _wait_for_file(request.with_name("shutdown-done"))
        _expect("cooperative cleanup ran", result.with_suffix(".cleanup").is_file(), True)
        request.write_text("stop", encoding="utf-8")
        _expect("compiled Stop exit code", process.wait(timeout=20), 0)
        _expect("on_stop ran", result.with_suffix(".stopped").is_file(), True)
        _expect("window closed on Stop", json.loads(result.read_text(encoding="utf-8")), {"closed": True})
    finally:
        if process.poll() is None:
            terminate_tree(process.pid)


def _check_features(app: _App) -> None:
    folder = app.documents / LOGS
    previous_logs = set(folder.glob("*.txt"))
    code, found, _ = app.run("features")
    _expect("exit code", code, 0)
    expected = {"name": app.name, "version": VERSION, "module": "loaded by name", "workers": [2, 4]}
    for key, value in {**expected, "installed": True, "package": PACKAGE}.items():
        _expect(key, found.get(key), value)
    logs = [path.read_text(encoding="utf-8") for path in set(folder.glob("*.txt")) - previous_logs]
    _expect("number of logs", len(logs), 1)  # workers write none
    _expect("the print is in the log", "a printed line" in logs[0], True)
    licenses = (app.documents / "licenses.txt").read_text(encoding="utf-8")
    _expect("first line of licenses.txt", licenses.startswith(f"{app.name} {VERSION} ("), True)


def _check_package(app: _App) -> None:
    code, found, _ = app.run("package")
    _expect("exit code", code, 0)
    _expect("package", found, {"worker": PACKAGE, "size": True, "deleted": "deleted", "left": 0})


def _check_api(app: _App) -> None:
    code, found, _ = app.run("api")
    _expect("exit code", code, 0)
    report, issue = str(found.pop("report")), str(found.pop("issue"))
    for part in ("a line for the report", "(the program kept running): probe", "handled on purpose"):
        _expect(f"{part!r} in the crash log", part in report, True)
    _expect("the report's address", issue.startswith("https://github.com/example/app/issues/new?"), True)
    _expect("the report has the output", "a%20line%20for%20the%20report" in issue, True)
    _expect("functions", found, {"instances": 1, "title": False, "close to tray": True, "stayed open": True})
    logs = [path.name for path in (app.documents / LOGS).glob("*.txt")]
    _expect("configured log names", all(name.startswith("run 2") for name in logs) and bool(logs), True)


def _check_menu(app: _App) -> None:
    result = app.work / "menu.json"
    first = app.start("menu", result)
    second = None
    try:
        _wait_for_file(result.with_suffix(".menu"))
        menu = json.loads(result.with_suffix(".menu").read_text(encoding="utf-8"))
        _ui.info(f"AppUserModelID: {menu['id'] or 'none, found by the .exe file'}")
        tasks = {task["title"]: task for task in menu["tasks"] if task["title"]}
        names = ["Logs", "Crash Logs", "Minimize to tray", "Always on top (on/off)", "Restart", "Stop"]
        _expect("menu", list(tasks)[: len(names)], names)
        for name in names:
            icon = Path(tasks[name]["icon"])
            _expect(f"permanent icon of {name}", (icon.is_file(), app.local in icon.parents), (True, True))
        _expect("the menu starts the user's file", Path(tasks["Restart"]["program"]), app.program)
        for name, seen in (("Always on top (on/off)", "topmost"), ("Minimize to tray", "hidden")):
            if seen == "hidden" and is_hidden():
                _ui.info("Minimize to tray was not checked: the hidden desktop has no taskbar.")
                continue
            _run_task(tasks[name])
            _wait_for_file(result.with_suffix("." + seen))
        choice = json.loads((app.documents / "always_on_top.json").read_text(encoding="utf-8"))
        _expect("remembered choice", choice, {"windows": True})
        result.with_suffix(".menu").unlink()
        # Replaces the running copy, although the instance policy would only show it.
        second = app.start("menu", result, arguments=[tasks["Restart"]["arguments"]])
        first.wait(timeout=30)
        _wait_for_file(result.with_suffix(".menu"))
        starts = result.with_suffix(".starts").read_text(encoding="utf-8").splitlines()
        _expect("arguments of both starts", starts, ['["configured argument"]'] * 2)
        _run_task(tasks["Stop"])
        _expect("exit code after Stop", second.wait(timeout=30), 0)
    finally:
        for process in (first, second):
            if process is not None and process.poll() is None:
                terminate_tree(process.pid)
        (app.documents / "always_on_top.json").unlink(missing_ok=True)


def _run_task(task: Dict[str, str]) -> None:
    """What Windows does for a click in the menu."""
    minimized = subprocess.STARTUPINFO()
    minimized.dwFlags, minimized.wShowWindow = subprocess.STARTF_USESHOWWINDOW, 7
    command = f'"{task["program"]}" {task["arguments"]}'
    subprocess.run(command, startupinfo=minimized, timeout=30, check=False)  # noqa: S603 - the program's own menu


def _check_error(app: _App) -> None:
    close = 2  # follows Open the crash log and Copy traceback
    code, _, texts = app.run("error", [(app.name, FIRST_BUTTON + close)])
    _expect("the program failed", code != 0, True)
    _expect("the message names the error", "an error on purpose" in texts[0], True)
    files = list((app.documents / CRASH_LOGS).glob("*.txt"))
    values = [path for path in files if path.stem.endswith("_variables")]
    logs = [path for path in files if path not in values]
    _expect("crash logs of the start and the restart", len(logs), 2)
    named = {path.name.replace("_variables", "") for path in values}
    _expect("each has its variable values", {path.name for path in logs} <= named, True)
    _expect("the crash log has the traceback", "Traceback" in logs[0].read_text(encoding="utf-8"), True)


def _check_crash(app: _App) -> None:
    code, _, _ = app.run("crash")
    _expect("the program crashed", code != 0, True)
    recovered = app.work / "crash.recovered"
    try:
        _wait_for_file(recovered)
    except RuntimeError as error:
        logs = (app.local.parent / "PyApp" / "recovery" / app.name).glob("*.log")
        details = "\n".join(log.read_text(encoding="utf-8") for log in logs)
        raise RuntimeError(f"Recovery did not finish after exit code {code}. {details}") from error
    _expect("the recovery script received the crash argument", recovered.read_text(), "crashed")
    # The interpreter could show nothing then, so the next start does.
    _, _, texts = app.run("next start", [(app.name, FIRST_BUTTON + 2)])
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
    _, found, texts = app.run("uninstall", [(title, agree), (title, None)])
    _expect("answer after Uninstall", found, {"agreed": True})
    _expect("uninstall completion message", f"{app.name} was uninstalled." in texts[1], True)
    for path in (app.program, app.settings, app.documents / LOGS):
        _expect(f"the question names {path.name}", str(path) in texts[0], True)
        _expect(f"{path.name} still exists", path.exists(), False)
    _expect("the folder in AppData still exists", app.local.exists(), False)
    _expect("the person's own file is still there", app.measurement.exists(), True)


def _check_console_program(windowed: _App) -> List[Tuple[str, str]]:
    """Build a small program with a console and check what only such a program has."""
    app = _App(windowed.name + " console", windowed.work / "console", windowed.backend)
    try:
        _ui.step("Building a console program ...")
        _build_console(app, windowed.source)
        checks: Sequence[Tuple[str, Callable[[_App], None]]] = (
            ("console window, prefixes, folder", _check_console_window),
            ("exit codes, time limit and Ctrl+C", _check_console_ends),
            ("variable values of a crash", _check_console_crash),
            ("update from the menu, new .exe", _check_console_update),
        )
        results = []
        for title, check in checks:
            _ui.step(title)
            try:
                check(app)
                results.append((title, "passed"))
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
                results.append((title, _problem(app, error)))
        return results
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        return [("console build", _problem(app, error))]
    finally:
        app.clean_up()


def _build_console(app: _App, source: Path) -> None:
    """``source`` has the copy of the launcher, which the compilers find beside the main script."""
    package, output = app.work / "parts", app.work / "output"
    for folder in (package, app.program.parent / "data"):
        folder.mkdir(parents=True)
    script = source / "console_main.py"
    script.write_text(CONSOLE_MAIN, encoding="utf-8")
    settings = SimpleNamespace(
        program_name=app.name,
        app_version=VERSION,
        github_repository="example/app",
        check_for_app_updates=True,
        user_data_folder=str(app.documents),
        user_state_id=app.name,
        working_directory="data",
        execution_timeout_seconds=TIME_LIMIT_SECONDS,
        stop_timeout_seconds=2.0,
        show_program_name_banner=True,
        print_prefix="[P] ",
        close_after_keyboard_interrupt=True,
        terminal_title_after_failure="It failed with {exit_code}",
        taskbar_jump_list={"check_for_updates": "on"},
    )
    parts = build_parts.parts_for(settings, "terminal", jump_list=True, compiler=app.backend)
    build = compile_presets.load_options(PRESETS[app.backend], None, None, config=app.work / "no_settings.json")
    _compile(app, script, parts, package, output, list(build.extra_args))


class _Console:
    """The program in a console of its own, which nobody sees."""

    def __init__(self, app: _App, *arguments: str) -> None:
        env = {key: value for key, value in os.environ.items() if not key.upper().startswith(("PYTHON", "VIRTUAL_ENV"))}
        env["LOCALAPPDATA"] = str(app.local.parent)
        self.started = time.monotonic()
        self.console = PseudoConsole([str(app.program), *arguments], env, 160, 60, str(app.work))
        self.output = b""
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def close(self) -> None:
        if self.console.wait(0) is None:
            terminate_tree(self.console.pid)
        self.console.close()

    def wait_for(self, text: str) -> str:
        """The output once ``text`` is in it."""
        end = time.monotonic() + RUN_TIMEOUT_SECONDS
        while text not in self.output.decode("utf-8", "replace"):
            if self.console.wait(0) is not None:
                # After raise SystemExit() a second start shows the result a moment later.
                end = min(end, time.monotonic() + 15)
            if time.monotonic() > end:
                state = f"exit code {self.console.wait(0)}, {time.monotonic() - self.started:.0f} s after the start"
                raise RuntimeError(f"{text!r} did not appear ({state}). Last output: {self.output[-400:]!r}")
            time.sleep(0.1)
        return self.output.decode("utf-8", "replace")

    def exit_code(self) -> int:
        code = self.console.wait(RUN_TIMEOUT_SECONDS)
        if code is None:
            raise RuntimeError(f"The program did not end: {self.output!r}")
        return code

    def _read(self) -> None:
        data = self.console.read()
        while data:
            self.output += data
            data = self.console.read()


def _check_console_window(app: _App) -> None:
    with contextlib.closing(_Console(app, "end")) as run:
        shown = run.wait_for(CLOSE_PROMPT)
        for text in (
            "[P] runs end",
            f"[P] folder {app.program.parent / 'data'}",
            f"v{VERSION}",
            "finished successfully",
        ):
            _expect(f"{text!r} in the window", text in shown, True)
        _expect("the end message has the prefix", f"[P] {app.name}" in shown, False)
        _expect("the window stays open", run.console.wait(1), None)
        run.console.write(b"\r")
        _expect("exit code", run.exit_code(), 0)
    # In a script or another program's console nothing waits, and the output is only the app's.
    piped = _run_piped(app, "end")
    _expect("piped exit code", piped.returncode, 0)
    lines = piped.stdout.decode("utf-8", "replace").splitlines()
    _expect("piped output", (lines[0], lines[-1]), ("[P] runs end", "[P] last line"))


def _check_console_ends(app: _App) -> None:
    for task, code in (("exit code", 3), ("sys.exit", 4)):
        _expect(f"exit code of {task} in a pipe", _run_piped(app, task).returncode, code)
        with contextlib.closing(_Console(app, task)) as run:
            shown = run.wait_for(CLOSE_PROMPT)
            _expect(f"message after {task}", f"ended with exit code {code}." in shown, True)
            _expect(f"title after {task}", f"It failed with {code}" in shown, True)
            run.console.write(b"\r")
            _expect(f"exit code of {task}", run.exit_code(), code)
    with contextlib.closing(_Console(app, "hang")) as run:
        run.wait_for("execution_timeout_seconds")
        elapsed = time.monotonic() - run.started
        _expect("stopped at the time limit", TIME_LIMIT_SECONDS <= elapsed < 2 * TIME_LIMIT_SECONDS, True)
        run.wait_for(CLOSE_PROMPT)
        run.console.write(b"\r")
        _expect("the time limit is a failure", run.exit_code() != 0, True)
    with contextlib.closing(_Console(app, "interrupt")) as run:
        run.wait_for("[P] waiting")
        run.console.write(b"\x03")
        run.exit_code()
        _expect("on_ctrl_c closes the window", CLOSE_PROMPT in run.output.decode("utf-8", "replace"), False)


def _check_console_crash(app: _App) -> None:
    _expect("exit code", _run_piped(app, "error").returncode, 1)
    (values,) = (app.documents / CRASH_LOGS).glob("*_variables.txt")
    text = values.read_text(encoding="utf-8")
    _expect("the value is in the file", "secret_value = 42" in text and "an error on purpose" in text, True)


def _check_console_update(app: _App) -> None:
    env = {**os.environ, "LOCALAPPDATA": str(app.local.parent)}
    asked = subprocess.Popen([str(app.program), update.ARGUMENT], cwd=app.work, env=env)  # noqa: S603 - built here
    try:
        end = time.monotonic() + 60
        while not _find_window(app.name) and time.monotonic() < end:
            time.sleep(0.2)
        window = _find_window(app.name)
        # example/app has no releases, and a PC without internet cannot ask.
        text = _window_text(window) if window else ""
        _expect("the menu entry tells the result", "Could not look for a newer version" in text, True)
        _click(window, FIRST_BUTTON + 1)
        _expect("the main script did not start", asked.wait(timeout=20), 0)
    finally:
        if asked.poll() is None:
            terminate_tree(asked.pid)
    # The same program with a few more bytes is a different file that still runs.
    old = app.program.read_bytes()
    new = app.local / "update" / "v2" / app.program.name
    new.parent.mkdir(parents=True)
    new.write_bytes(old + bytes(16))
    result = app.work / "updated.json"
    with contextlib.closing(_Console(app, "hang")) as running:
        running.wait_for("[P] waiting")
        with mock.patch.dict(os.environ, LOCALAPPDATA=str(app.local.parent)):  # where the running copy is registered
            updating = update.start_update(new, app.program, ("updated", str(result)), str(app.work))
        try:
            _wait_for_file(result)
        except RuntimeError as error:
            window = _find_window(app.name)
            shown = _window_text(window) if window else "no message"
            raise RuntimeError(f"The update did not finish ({shown}): {running.output[-600:]!r}") from error
        finally:
            if updating.poll() is None:
                terminate_tree(updating.pid)
        _expect("the updated program ended", app_uninstall._wait(app.program), True)
        _expect("the running copy was closed", running.console.wait(5) is not None, True)
    _expect("the .exe is the new one", app.program.read_bytes() == old + bytes(16), True)
    _expect("nothing else is beside it", [path.name for path in app.program.parent.glob("*.exe")], [app.program.name])


def _run_piped(app: _App, task: str) -> subprocess.CompletedProcess[bytes]:
    env = {**os.environ, "LOCALAPPDATA": str(app.local.parent)}
    return subprocess.run(  # noqa: S603 - the program that was just built
        [str(app.program), task],
        cwd=app.work,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=RUN_TIMEOUT_SECONDS,
        check=False,
    )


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


def _click(window: int, button: Optional[int]) -> None:
    user = ctypes.WinDLL("user32")
    handle = wintypes.HWND(window)
    if button is None:
        message, value, action = 0x10, 0, "dismissing the notification"  # WM_CLOSE
    else:
        user.GetDlgItem.argtypes = [wintypes.HWND, ctypes.c_int]
        user.GetDlgItem.restype = wintypes.HWND
        if not user.GetDlgItem(handle, button):
            raise RuntimeError(f"The dialog does not have button {button}.")
        message, value, action = 0x111, button, f"clicking button {button}"  # WM_COMMAND
    if not user.PostMessageW(handle, message, value, 0):
        raise RuntimeError(f"Windows rejected the request for {action}.")
    end = time.monotonic() + 10
    while user.IsWindow(handle) and time.monotonic() < end:
        time.sleep(0.1)  # the next dialog can have the same title
    if user.IsWindow(handle):
        raise RuntimeError(f"The dialog stayed open after {action}.")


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
    _background.stay_in_background()
    raise SystemExit(_ui.run(hidden(main)))
