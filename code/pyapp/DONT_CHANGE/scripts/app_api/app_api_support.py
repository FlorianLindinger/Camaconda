"""The machinery behind app_api.py ("import pyapp_api"): windows, the taskbar, restarts, forwarded starts.

Not part of the public contract: app_api.py is what apps use, and only its names are protected.
Standard library only, Python 3.8+, because it runs in the app's own Python.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
import threading
import time
import traceback
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Deque, Dict, List, Optional, Sequence, Set, Tuple

DONT_CHANGE = Path(__file__).resolve().parents[2]
# Forwarded starts: a listener file per running app, and one small JSON file per forwarded start.
FORWARD_DIR = DONT_CHANGE / "tmp" / "forwarded"
# Taskbar progress states of ITaskbarList3 (TBPF_*).
PROGRESS_STATES = {"none": 0, "indeterminate": 1, "normal": 2, "error": 4, "paused": 8}


_noted_failures: Set[str] = set()  # note_failure
_shutdown_thread: Optional[threading.Thread] = None
_shutdown_folder: Optional[Path] = None
_shutdown_done = threading.Event()


def listen_for_shutdown(stop_request: str, callback: Callable[[], None]) -> None:
    """Watch this run for a stop request without blocking the main thread."""
    global _shutdown_thread
    if _shutdown_thread is not None:
        raise RuntimeError("Only one shutdown callback can be registered.")
    request = Path(stop_request)
    ready = request.with_name("shutdown-ready")

    def listen() -> None:
        global _shutdown_folder
        # A forced stop also writes this marker. Only a cooperative request starts work.
        while True:
            if request.is_file():
                with contextlib.suppress(OSError):
                    reason = request.read_text(encoding="utf-8")
                    if reason == "cleanup":
                        break
                    if reason == "stop":
                        _shutdown_done.set()
                        return
            time.sleep(0.05)
        try:
            _shutdown_folder = request.parent
            (_shutdown_folder / "shutdown-active").touch()
            callback()
        except BaseException:
            traceback.print_exc()
            finish_shutdown()

    ready.touch()
    _shutdown_thread = threading.Thread(target=listen, name="PyApp shutdown", daemon=True)
    _shutdown_thread.start()


def shutdown_status(message: str) -> None:
    """Progress is advisory; losing an update must not interrupt cleanup."""
    if _shutdown_folder is not None and not _shutdown_done.is_set():
        with contextlib.suppress(OSError):
            (_shutdown_folder / "shutdown-status").write_text(message[:500], encoding="utf-8")


def finish_shutdown() -> None:
    """Signal completion even when the callback delegated work to another thread."""
    if _shutdown_folder is not None and not _shutdown_done.is_set():
        with contextlib.suppress(OSError):
            (_shutdown_folder / "shutdown-done").touch()
        _shutdown_done.set()


def wait_for_shutdown() -> None:
    """Keep the interpreter alive if main returns while cleanup is running."""
    if _shutdown_thread is not None:
        from pyapp.DONT_CHANGE.pyapp_settings import SHUTDOWN_CLEANUP_SECONDS

        _shutdown_done.wait(SHUTDOWN_CLEANUP_SECONDS)


def direct_app_identity() -> Tuple[str, str]:
    """Use the project's identity even when it has no installed distribution."""
    try:
        from pyapp import developer_settings
        from pyapp.DONT_CHANGE.scripts.settings.config import app_version_text

        return developer_settings.program_name, app_version_text(developer_settings)
    except Exception:
        # A broken settings file must not prevent diagnostics during development.
        return Path(sys.argv[0] if sys.argv else "").stem or "Python", ""


def installed_packages() -> Dict[str, str]:
    """List distributions visible to this interpreter without importing their modules."""
    from importlib import metadata

    versions: Dict[str, str] = {}
    for distribution in metadata.distributions():
        try:
            name = distribution.metadata["Name"]
            version = distribution.version
            if name and version:
                versions.setdefault(name, version)
        except (OSError, ValueError, KeyError):
            continue
    return dict(sorted(versions.items()))


def program_name() -> str:
    """The app's name: PROGRAM_NAME from the launcher, else the script's file name."""
    return os.environ.get("PROGRAM_NAME") or Path(sys.argv[0] or "Python").stem


# ------------------------------------------------------------------ the app's window


def own_window() -> int:
    """This app's taskbar window: its own visible top-level window, else the classic console window."""
    if os.name != "nt":
        return 0
    found = own_gui_window()
    if found:
        return found
    import ctypes
    from ctypes import wintypes

    user = ctypes.WinDLL("user32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetConsoleWindow.restype = wintypes.HWND
    console = kernel.GetConsoleWindow() or 0
    name = ctypes.create_unicode_buffer(64)
    user.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    if console and user.GetClassNameW(console, name, 64) and name.value == "ConsoleWindowClass":
        return console
    return 0


def own_gui_window() -> int:
    """This process's own visible, unowned top-level window (not a console), or 0."""
    if os.name != "nt":
        return 0
    import ctypes
    from ctypes import wintypes

    from ..desktop.windows_focus import NOT_THE_APPS

    user = ctypes.WinDLL("user32", use_last_error=True)
    pid = os.getpid()
    found: List[int] = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    user.GetWindow.argtypes = [wintypes.HWND, ctypes.c_uint]
    user.GetWindow.restype = wintypes.HWND

    def check(hwnd: int, _parameter: int) -> bool:
        # EnumWindows calls this for every top-level window; returning False stops the search.
        owner = wintypes.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user.IsWindowVisible(hwnd) and not user.GetWindow(hwnd, 4):  # GW_OWNER
            name = ctypes.create_unicode_buffer(64)
            user.GetClassNameW(hwnd, name, 64)
            if name.value not in NOT_THE_APPS:
                found.append(hwnd)
                return False
        return True

    user.EnumWindows(callback_type(check), 0)
    return found[0] if found else 0


def note_failure(context: str) -> None:
    """Record why a pyapp_api function returns its neutral value: once per context, in diagnostics.log.

    A compiled program has no such log.
    """
    if context in _noted_failures or "pyapp_build" in sys.modules:
        return
    _noted_failures.add(context)  # e.g. set_progress in a loop must not fill the log
    from pyapp.DONT_CHANGE.scripts.diagnostics import note_ignored

    note_ignored("pyapp_api: " + context)


def with_taskbar(action: Callable[[Any, Any, int], None]) -> bool:
    """Run action(taskbar, interface, hwnd) with Windows' ITaskbarList3; False if not possible.

    ITaskbarList3 is the Windows (COM) interface behind taskbar progress and badges. COM objects
    are reached through a table of function pointers (the "vtable"), declared below in its fixed
    order; only the methods used here get a real signature.
    """
    hwnd = own_window()
    if not hwnd:
        return False
    try:
        import ctypes
        from ctypes import wintypes

        from pyapp.DONT_CHANGE.scripts.standalone import com_tools as com

        class Taskbar(ctypes.Structure):
            pass

        pointer = ctypes.POINTER(Taskbar)

        class VTable(ctypes.Structure):
            # ITaskbarList3 methods in their fixed order, up to SetOverlayIcon.
            _fields_ = (
                ("QueryInterface", com.UNUSED_METHOD),
                ("AddRef", com.UNUSED_METHOD),
                ("Release", com.METHOD(ctypes.c_ulong, pointer)),
                ("HrInit", com.METHOD(com.HRESULT, pointer)),
                ("AddTab", com.UNUSED_METHOD),
                ("DeleteTab", com.UNUSED_METHOD),
                ("ActivateTab", com.UNUSED_METHOD),
                ("SetActiveAlt", com.UNUSED_METHOD),
                ("MarkFullscreenWindow", com.UNUSED_METHOD),
                (
                    "SetProgressValue",
                    com.METHOD(com.HRESULT, pointer, wintypes.HWND, ctypes.c_ulonglong, ctypes.c_ulonglong),
                ),
                ("SetProgressState", com.METHOD(com.HRESULT, pointer, wintypes.HWND, ctypes.c_int)),
                ("RegisterTab", com.UNUSED_METHOD),
                ("UnregisterTab", com.UNUSED_METHOD),
                ("SetTabOrder", com.UNUSED_METHOD),
                ("SetTabActive", com.UNUSED_METHOD),
                ("ThumbBarAddButtons", com.UNUSED_METHOD),
                ("ThumbBarUpdateButtons", com.UNUSED_METHOD),
                ("ThumbBarSetImageList", com.UNUSED_METHOD),
                ("SetOverlayIcon", com.METHOD(com.HRESULT, pointer, wintypes.HWND, wintypes.HICON, wintypes.LPCWSTR)),
            )

        Taskbar._fields_ = [("vtable", ctypes.POINTER(VTable))]
        ole = ctypes.WinDLL("ole32", use_last_error=True)
        ole.CoCreateInstance.argtypes = [
            ctypes.POINTER(com.GUID),
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(com.GUID),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        ole.CoCreateInstance.restype = com.HRESULT
        clsid = com.guid("56FDF344-FD6D-11D0-958A-006097C9A090")  # the TaskbarList class
        iid = com.guid("EA1AFB91-9E28-4B86-90E9-9E9F8A5EEFAF")  # its ITaskbarList3 interface
        initialized = com.co_initialize()
        try:
            raw = ctypes.c_void_p()
            com.check_hresult(
                ole.CoCreateInstance(ctypes.byref(clsid), None, 1, ctypes.byref(iid), ctypes.byref(raw)),
                "CoCreateInstance(ITaskbarList3)",
            )
            taskbar = ctypes.cast(raw, pointer)
            interface = taskbar.contents.vtable.contents
            try:
                com.check_hresult(interface.HrInit(taskbar), "ITaskbarList3.HrInit")
                action(taskbar, interface, hwnd)
            finally:
                interface.Release(taskbar)
        finally:
            com.co_uninitialize(initialized)
        return True
    except Exception:
        note_failure("taskbar progress or badge")
        return False


def load_icon(icon_path: str) -> int:
    """A 16 px icon handle from an .ico file, for the taskbar badge."""
    import ctypes
    from ctypes import wintypes

    user = ctypes.WinDLL("user32", use_last_error=True)
    user.LoadImageW.restype = wintypes.HANDLE
    user.LoadImageW.argtypes = [
        wintypes.HINSTANCE,
        wintypes.LPCWSTR,
        ctypes.c_uint,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint,
    ]
    icon = user.LoadImageW(None, icon_path, 1, 16, 16, 0x10) or 0  # IMAGE_ICON, LR_LOADFROMFILE
    if not icon:
        raise OSError(f"Cannot load icon: {icon_path}")
    return icon


# ------------------------------------------------------------------ system tray

_tray_controller: Any = None


def tray_controller(hwnd: int, name: str, icon_path: str, notify: bool = True) -> Any:
    """The tray controller for this window (one per app), started on first use.

    It is the launcher's own minimize-to-tray code (scripts/standalone/system_tray.py): while it runs, minimizing
    the window moves it into the tray; clicking the icon restores it; right-click offers Restore and
    Stop, and Stop asks the window to close as its X would.
    """
    global _tray_controller
    if _tray_controller is None or _tray_controller.target != hwnd:
        from pyapp.DONT_CHANGE.scripts.diagnostics import note_ignored
        from pyapp.DONT_CHANGE.scripts.standalone.system_tray import MinimizeToTray

        def close_window() -> None:
            import ctypes

            _really_close.set()  # past close_to_tray, if it is on
            ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE, like the window's X

        controller = MinimizeToTray(hwnd, name, icon_path, close_window, note_ignored)
        controller.start()
        _tray_controller = controller
    _tray_controller.notify = notify  # the last call decides
    return _tray_controller


# The window whose X (WM_CLOSE) this process intercepts, with its window procedure and what the X
# does: "to_tray" (close_to_tray), "callback" (on_close) and "question" (confirm_close). Kept
# referenced, since Windows calls the ctypes callback for as long as the window exists.
_close_hook: Dict[str, Any] = {}
# Set before a close that must really close the window: the tray's Stop.
_really_close = threading.Event()


def close_to_tray(hwnd: int, name: str, icon_path: str, stop_request: str = "", notify: bool = True) -> None:
    """Make the window's X (and Alt+F4) minimize it into the system tray instead of closing it.

    Stop still closes it: the tray's Stop, and the Stop shortcut, which writes ``stop_request``
    before it asks the window to close.
    """
    tray_controller(hwnd, name, icon_path, notify)  # from now on, minimizing moves the window to the tray
    _install_close_hook(hwnd, stop_request)
    _close_hook["to_tray"] = True


def confirm_close(hwnd: int, question: Optional[str], title: str, stop_request: str = "") -> None:
    """Ask ``question`` (Yes/No) before the window closes with its X; None asks no more.

    Stop never asks. With close_to_tray on, the X hides the window instead and nothing is asked.
    """
    _install_close_hook(hwnd, stop_request)
    _close_hook.update(question=question, title=title)


def on_close(hwnd: int, callback: Optional[Callable[[], bool]], stop_request: str = "") -> None:
    """Let ``callback()`` decide whether the window may close with its X (False keeps it open); None removes it."""
    _install_close_hook(hwnd, stop_request)
    _close_hook["on_close"] = callback


def close_behavior() -> Dict[str, Any]:
    """What the X of the hooked window does now: {"to_tray": bool, "on_close": bool, "question": str or None}."""
    return {
        "to_tray": bool(_close_hook.get("to_tray")),
        "on_close": _close_hook.get("on_close") is not None,
        "question": _close_hook.get("question"),
    }


def show_in_explorer(folder: str, select: str = "", *, new_window: bool = False) -> bool:
    """Open ``folder`` in Explorer (created if missing), with the file ``select`` selected if it exists.

    ``new_window``: do not reuse an open Explorer window, which can stay behind the terminal.
    """
    explorer = os.environ.get("WINDIR", "C:\\Windows") + "\\explorer.exe"
    if select and Path(select).is_file():
        # Explorer reads "/select," and the path as one argument, so the command line is built here;
        # both parts are the launcher's own paths.
        import subprocess

        subprocess.Popen(f'"{explorer}" /select,"{select}"')  # noqa: S603
        return True
    if not folder:
        return False
    Path(folder).mkdir(parents=True, exist_ok=True)
    if new_window:
        import subprocess

        subprocess.Popen(f'"{explorer}" /n,"{folder}"')  # noqa: S603 - one argument, as for /select above
        return True
    os.startfile(folder)  # noqa: S606 - the launcher's own log folder
    return True


def instance_count() -> int:
    """How many runs of this app (this project folder) the launcher has registered as running."""
    from pyapp.DONT_CHANGE import pyapp_settings as paths
    from pyapp.DONT_CHANGE.scripts.runtime_state import ProcessRegistry

    records, _stale = ProcessRegistry(paths.PROCESS_REGISTRY_DIR).records()
    return len(records)


# ------------------------------------------------------------------ settings file


def watch_file(path: Path, on_change: Callable[[], None], interval: float = 1.0) -> None:
    """Call on_change() on a background thread whenever the file's modification time changes."""

    def stamp() -> Optional[Tuple[int, int, int]]:
        try:
            entry = path.stat()
        except OSError:
            return None
        return entry.st_mtime_ns, entry.st_size, entry.st_ino

    initial = stamp()

    def watch() -> None:
        last = initial
        while True:
            time.sleep(interval)
            current = stamp()
            if current != last:
                last = current
                try:
                    on_change()
                except Exception:
                    traceback.print_exc()

    threading.Thread(target=watch, name="pyapp-settings-watch", daemon=True).start()


def reload_settings_module(path: Path) -> None:
    """Reload the imported "settings" module if it is this file, so settings.x shows the new values."""
    import importlib

    module = sys.modules.get("settings")
    module_file = getattr(module, "__file__", None)
    if module is not None and module_file and Path(module_file).resolve() == path.resolve():
        importlib.reload(module)


# ------------------------------------------------------------------ restart

SHORTCUT_TARGETS = {"wt": "W.bat", "conhost": "W.bat", "browser": "B.bat", "no_terminal": "N.bat"}

# Runs in a separate, detached Python: waits until the app's process has ended, gives the watchdog
# a moment to unregister the run, then starts the same shortcut target again.
RESTART_HELPER = r"""
import ctypes, subprocess, sys, time
pid, command, folder = int(sys.argv[1]), sys.argv[2], sys.argv[3]
handle = ctypes.windll.kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
if handle:
    ctypes.windll.kernel32.WaitForSingleObject(handle, 0xFFFFFFFF)
    ctypes.windll.kernel32.CloseHandle(handle)
time.sleep(1.5)
subprocess.Popen(command, cwd=folder, creationflags=0x08000000)
"""


def start_after_exit(launch_mode: str, app_id: str, arguments: Sequence[str] = ()) -> None:
    """Start a detached helper that starts the app again (same shortcut target) once this process ended."""
    batch = DONT_CHANGE / "B" / SHORTCUT_TARGETS.get(launch_mode, "W.bat")
    folder = os.environ.get("START_DIR") or str(Path.cwd())
    flags = 0x00000008 | 0x00000200 | 0x01000000  # DETACHED_PROCESS, NEW_PROCESS_GROUP, BREAKAWAY_FROM_JOB
    # A fixed helper with the paths as arguments; the restart runs the launcher's own shortcut target.
    import subprocess

    from pyapp.DONT_CHANGE.scripts.standalone.processes import batch_command

    command = batch_command(str(batch), [app_id])
    subprocess.Popen(  # noqa: S603
        [sys.executable, "-I", "-c", RESTART_HELPER, str(os.getpid()), command, folder],
        env={**os.environ, "PYAPP_RESTART_ARGS": json.dumps(list(arguments))},
        creationflags=flags,
        close_fds=True,
    )


# ------------------------------------------------------------------ forwarded starts


def alive(pid: int) -> bool:
    """True while the process with this ID runs."""
    if os.name != "nt":
        try:
            os.kill(pid, 0)  # signal 0 only checks; on Windows os.kill would end the process
        except OSError:
            return False
        return True
    import ctypes

    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    code = ctypes.c_ulong()
    try:
        ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        return code.value == 259  # STILL_ACTIVE
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)


def listen_for_starts(callback: Callable[[List[str], str], None], folder: Optional[Path] = None) -> None:
    """App side: announce this process as a listener and call back for every forwarded start."""
    directory = folder or FORWARD_DIR
    directory.mkdir(parents=True, exist_ok=True)
    listener = directory / f"listener-{os.getpid()}"
    listener.touch()
    if folder is not None:
        import atexit

        atexit.register(listener.unlink, missing_ok=True)

    def watch() -> None:
        while True:
            for message in sorted(directory.glob(f"{os.getpid()}-*.json")):
                try:
                    data = json.loads(message.read_text(encoding="utf-8"))
                    message.unlink()
                except (OSError, ValueError):
                    continue
                try:
                    callback(list(data.get("arguments", [])), str(data.get("start_folder", "")))
                except Exception:
                    traceback.print_exc()
            time.sleep(0.3)

    threading.Thread(target=watch, name="pyapp-new-start", daemon=True).start()


def forward_start(arguments: List[str], start_folder: str, folder: Optional[Path] = None) -> int:
    """Launcher side: pass a cancelled start's arguments to every running listener; returns how many."""
    directory = folder or FORWARD_DIR
    if not directory.is_dir():
        return 0
    delivered = 0
    for listener in directory.glob("listener-*"):
        try:
            pid = int(listener.name.split("-", 1)[1])
        except ValueError:
            continue
        if not alive(pid):
            with contextlib.suppress(OSError):
                listener.unlink()
            continue
        target = directory / f"{pid}-{time.time_ns()}-{os.urandom(3).hex()}.json"
        # Written under another name first, so the listener never reads a half-written file.
        temporary = target.with_suffix(".tmp")
        temporary.write_text(json.dumps({"arguments": list(arguments), "start_folder": start_folder}), encoding="utf-8")
        temporary.replace(target)
        delivered += 1
    return delivered


# ------------------------------------------------------------------ recent output, for issue reports

# The app's last printed lines (issue_log_lines; empty: not recorded), kept in memory only. Each line
# is cut at OUTPUT_LINE_LIMIT characters, so even a print loop costs at most lines x limit.
OUTPUT_LINE_LIMIT = 1000
_output: Deque[str] = deque(maxlen=0)
_partial_line = [""]


def record_output_lines(lines: int) -> None:
    """Keep the last ``lines`` printed lines from now on (0: none)."""
    global _output
    _output = deque(_output, maxlen=max(0, lines))


def record_output(text: str) -> None:
    """Add printed text to the recent output; an unfinished line waits for its end."""
    if not _output.maxlen or not text:
        return
    *complete, _partial_line[0] = (_partial_line[0] + text).split("\n")
    _output.extend(line.rstrip("\r")[:OUTPUT_LINE_LIMIT] for line in complete)
    _partial_line[0] = _partial_line[0][:OUTPUT_LINE_LIMIT]


def record_printed_output(lines: int) -> None:
    """Keep the last ``lines`` lines that this program prints, for a program without the launcher's wrapper."""
    record_output_lines(lines)
    # Both can be the same log file.
    streams: Dict[int, Any] = {id(stream): stream for stream in (sys.stdout, sys.stderr) if stream is not None}
    for stream in streams.values():

        def write(text: str, original: Callable[[str], int] = stream.write) -> int:
            record_output(text)
            return original(text)

        with contextlib.suppress(AttributeError):  # a stream that cannot be extended
            stream.write = write


def report_issue(
    kind: str,
    title: str,
    description: str,
    include_log: bool,
    attach: Optional[str],
    extra: Dict[str, str],
    launch_mode: str,
    compiled: Any = None,
) -> bool:
    """pyapp_api.report_issue: open the prefilled issue, and copy or save the full cleaned report.

    ``compiled``: the build's package in a compiled program, which has no settings file.
    """
    import webbrowser

    from pyapp.DONT_CHANGE.scripts.github import issues
    from pyapp.DONT_CHANGE.scripts.standalone.leak_patterns import without_hidden

    if compiled is None:
        from pyapp.DONT_CHANGE.scripts.settings.config import settings

        s: Any = settings()
        standard = issues.system_lines(s, launch_mode or "terminal")
    else:
        if not compiled.INFO["issues"]:
            return False
        s = SimpleNamespace(program_name=compiled.NAME, app_version=compiled.INFO["version"], **compiled.INFO["issues"])
        standard = {**issues.system_lines(s), "Started": f"compiled .exe ({compiled.INFO['build']})"}
    system = {"App": standard["App"], **extra, **{k: v for k, v in standard.items() if k != "App"}}
    output = recent_output() if include_log else []
    short = issues.problem_report(kind, system=system, output=output, lines=issues.ISSUE_OUTPUT_LINES)
    fields = {issues.DESCRIPTION_FIELDS[kind]: without_hidden(description)} if description else {}
    if kind != "either":  # its form has one field for everything
        fields[issues.VERSION_FIELD] = issues.version_line(standard)
    if kind != "feature":
        fields["log"] = short  # last: shortened first when the address gets too long
    url = issues.new_issue_url(s, kind, title, fields)
    if not url:
        return False
    if attach and kind != "feature" and output:
        # Only the full report has room for the package versions.
        packages = {"Packages": _package_versions(s)} if compiled is None else {}
        full = issues.problem_report(kind, system={**system, **packages}, output=output)
        if attach == "clipboard":
            from pyapp.DONT_CHANGE.scripts.standalone.clipboard import copy_to_clipboard

            copy_to_clipboard(full)
        else:  # "folder": a file to drag into the issue
            folder = DONT_CHANGE / "tmp" / "reports" if compiled is None else Path(compiled.FOLDER) / "reports"
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / time.strftime("report_%Y-%m-%d_%H-%M-%S.txt")
            path.write_text(full, encoding="utf-8")
            show_in_explorer(str(folder), str(path))
    return webbrowser.open(url)


def open_page(page: str) -> bool:
    """pyapp_api.open_help ("help") and open_github_page ("github"): open it in its usual program."""
    from pyapp.DONT_CHANGE.scripts.github.issues import github_page
    from pyapp.DONT_CHANGE.scripts.settings.config import help_target, settings

    return open_address(help_target(settings()) if page == "help" else github_page(settings()))


def open_address(address: str) -> bool:
    """Open a web address or a file of the app; False without one."""
    if not address:
        return False
    if os.name != "nt":
        import webbrowser

        return webbrowser.open(address)
    os.startfile(address)  # noqa: S606 - the app's own configured address or file
    return True


def recent_output() -> List[str]:
    """The recorded lines, oldest first, with the unfinished last one."""
    return [*list(_output), *([_partial_line[0]] if _partial_line[0] else [])]


# ------------------------------------------------------------------ packages


def change_packages(names: List[str], add: bool, scope: str) -> bool:
    """pyapp_api.add_packages / remove_packages: change the app's environment while the app runs.

    Holds the launcher's environment lock, so a start or dev tool does not change the environment
    at the same time. uv's output is printed (into the log). Packages the app has imported are not
    uninstalled: Windows keeps their files open, and a half-removed package would stay broken.
    """
    from pyapp.DONT_CHANGE import pyapp_settings as paths
    from pyapp.DONT_CHANGE.scripts.standalone.file_tools import FileLock

    python = paths.VENV_PYTHON_EXE
    if not Path(python).is_file():
        print(f"pyapp_api: there is no app environment to change ({python}).", file=sys.stderr)
        return False
    from pyapp.DONT_CHANGE.scripts.env import local_packages

    in_use: List[str] = [] if add or scope == "local" else imported_distributions(names)
    if in_use and scope == "temporary":
        print(f"pyapp_api: not removed, this run has imported {', '.join(in_use)}.", file=sys.stderr)
        return False
    with FileLock(paths.ENVIRONMENT_LOCK_PATH, timeout=600):
        if scope == "local":
            local_packages.change(names, add)
            return True
        if scope == "temporary":
            return _uv(["pip", "install" if add else "uninstall", "--python", python, *names])
        from pyapp.DONT_CHANGE.scripts.env.pyproject import reconcile_pyproject
        from pyapp.DONT_CHANGE.scripts.settings.config import require_editable_packages, settings

        require_editable_packages(settings())

        # Like the add and remove dev tools: uv records the change in pyproject.toml and uv.lock,
        # reconcile_pyproject copies it into developer_settings.py. Installing is a separate step,
        # so a failed install still leaves the change recorded for the next start.
        reconcile_pyproject()
        if not _uv(["add" if add else "remove", "--no-sync", *names]):
            return False
        reconcile_pyproject()
        if add:
            if _uv(["sync", "--locked", "--inexact", "--python", python]):
                local_packages.restore(python)
                return True
            print("pyapp_api: recorded; the next start installs it.", file=sys.stderr)
            return False
        removable = [name for name in names if name not in in_use]
        if in_use:
            print(
                f"pyapp_api: recorded; still installed because this run imported {', '.join(in_use)}."
                ' The "sync" dev tool uninstalls it.',
                file=sys.stderr,
            )
        done = _uv(["pip", "uninstall", "--python", python, *removable]) if removable else True
        local_packages.restore(python)
        return done


def imported_distributions(names: List[str]) -> List[str]:
    """Those of the installed packages ``names`` that have a module in sys.modules."""
    import re
    from importlib import metadata
    from pathlib import PurePosixPath

    loaded = {module.partition(".")[0] for module in list(sys.modules)}
    found: List[str] = []
    for name in names:
        match = re.match(r"[A-Za-z0-9._-]+", name)
        try:
            distribution = metadata.distribution(match.group(0) if match else name)
        except metadata.PackageNotFoundError:
            continue
        modules = set((distribution.read_text("top_level.txt") or "").split())
        for file in distribution.files or []:
            parts = PurePosixPath(str(file)).parts
            if len(parts) and parts[0] != ".." and not parts[0].endswith((".dist-info", ".data")):
                modules.add(parts[0].split(".")[0])  # six.py, _cffi_backend.cp312-win_amd64.pyd, requests/
        if modules & loaded:
            found.append(name)
    return found


def _uv(arguments: List[str]) -> bool:
    """Run uv for the app's environment, print its output and return whether it succeeded."""
    from pyapp.DONT_CHANGE.scripts.env.uv import run_uv_captured

    # Captured and printed, so uv's messages reach the log also when the app has no console.
    code, out, err = run_uv_captured(arguments, check=False)
    for text in (out, err):
        if text.strip():
            print(text.rstrip(), file=sys.stderr if code else sys.stdout)
    return code == 0


# --- Private helpers ---


def _package_versions(s: Any) -> str:
    """The app's own packages (packages, requirements_path) with their installed versions."""
    from importlib import metadata

    from pyapp.DONT_CHANGE.scripts.env import local_packages
    from pyapp.DONT_CHANGE.scripts.errors import SetupError
    from pyapp.DONT_CHANGE.scripts.settings.config import all_packages, requirement_key

    found = []
    try:
        keys = dict.fromkeys(requirement_key(entry) for entry in all_packages(s))
    except Exception:
        return "unknown"  # an unreadable requirements file must not cost the report
    try:
        local: Dict[str, str] = local_packages.read()
    except SetupError:
        local = {}
        found.append("local packages unreadable")
    for key in dict.fromkeys([*keys, *local]):
        label = " (local)" if key in local else ""
        try:
            # With "==": clean_text would take a version such as 4.10.0.84 for an IP address.
            found.append(f"{key}=={metadata.version(key)}{label}")
        except metadata.PackageNotFoundError:
            found.append(f"{key}{label} (not installed)")
    return ", ".join(found) or "none"


def _install_close_hook(hwnd: int, stop_request: str) -> None:
    """Replace the window's procedure once, so this process decides what its X does (see _close_hook).

    Works for any GUI framework: Windows lets a process replace the procedure of its own windows.
    """
    if _close_hook.get("hwnd") == hwnd:
        return
    import ctypes
    from ctypes import wintypes

    user = ctypes.WinDLL("user32", use_last_error=True)
    procedure_type = ctypes.WINFUNCTYPE(
        ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
    )
    user.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
    user.SetWindowLongPtrW.restype = ctypes.c_void_p
    user.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user.CallWindowProcW.restype = ctypes.c_ssize_t

    def procedure(window: int, message: int, wparam: int, lparam: int) -> int:
        stopping = _really_close.is_set() or bool(stop_request and Path(stop_request).exists())
        if message == 0x0010 and not stopping:  # WM_CLOSE
            if _close_hook.get("to_tray"):
                user.ShowWindow(window, 6)  # SW_MINIMIZE: the tray controller then hides it into the tray
                return 0
            if not _callback_allows_close():
                return 0
            question = _close_hook.get("question")
            if question and not _yes(window, question, _close_hook.get("title") or ""):
                return 0
        return user.CallWindowProcW(_close_hook["previous"], window, message, wparam, lparam)

    callback = procedure_type(procedure)
    _close_hook.clear()
    _close_hook.update(hwnd=hwnd, callback=callback)
    previous = user.SetWindowLongPtrW(hwnd, -4, ctypes.cast(callback, ctypes.c_void_p))  # GWLP_WNDPROC
    if not previous:
        _close_hook.clear()
        raise ctypes.WinError(ctypes.get_last_error())
    _close_hook["previous"] = previous


def _yes(owner: int, question: str, title: str) -> bool:
    """A Yes/No dialog in front of the window; whether Yes was chosen."""
    import ctypes
    from ctypes import wintypes

    user = ctypes.WinDLL("user32", use_last_error=True)
    user.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
    return user.MessageBoxW(owner, question, title, 0x24) == 6  # MB_YESNO | MB_ICONQUESTION; IDYES


def _callback_allows_close() -> bool:
    """on_close's answer; True without one. A failing callback is reported and does not trap the user."""
    callback = _close_hook.get("on_close")
    if callback is None:
        return True
    try:
        return callback() is not False
    except Exception:
        traceback.print_exc()
        return True
