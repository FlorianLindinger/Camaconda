"""Settings that act on the windows the app itself opens, whatever GUI framework made them.

The watchdog follows the app's processes and handles each new top-level window once:
  * always (when started from a shortcut): the shortcut's taskbar identity and relaunch command,
    so windows of child processes group with the pinned shortcut, and pinning a window pins the
    shortcut instead of python.exe.
  * set_app_window_icon: the project icon replaces a framework's default icon (any
    launch mode); an icon the app chose itself is kept.
  * set_app_window_title: program_name replaces a framework's default title
    ("tk", "python", "pygame window", none); a title the app chose itself is kept.
  * remember_app_window_placement: the first window opens where and as large as it was last
    closed (any launch mode).
  * app_window_title_bar: dark or light title bars, or as Windows' app mode says ("windows").
  * app_window_always_on_top: every window stays above other windows. The jump list's
    "always_on_top" switches it on and off while the app runs; its last choice is remembered
    per PC and wins over the setting at the next start.
  * without a terminal: start_maximized / start_minimized act on the first window, and
    have_running_animation_in_taskbar on every window (there is no launcher window for them).
"""

from __future__ import annotations

import ctypes
import json
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple, Union

from pyapp.DONT_CHANGE.scripts.diagnostics import note_ignored

SW_MAXIMIZE = 3
SW_SHOWMINNOACTIVE = 7  # minimized, without taking the focus
WM_GETICON = 0x007F
WM_SETICON = 0x0080
ICON_SMALL, ICON_BIG, ICON_SMALL2 = 0, 1, 2
GCLP_HICON, GCLP_HICONSM = -14, -34
SMTO_ABORTIFHUNG = 0x0002
IDI_APPLICATION = 32512
RENDER_SIZE = 32
SW_SHOWNORMAL, SW_SHOWMINIMIZED, SW_SHOWMAXIMIZED = 1, 2, 3
WPF_RESTORETOMAXIMIZED = 0x0002
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
SWP_FRAME_ONLY = 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020  # NOSIZE, NOMOVE, NOZORDER, NOACTIVATE, FRAMECHANGED
HWND_TOPMOST, HWND_NOTOPMOST = -1, -2
SWP_ORDER_ONLY = 0x0001 | 0x0002 | 0x0010  # NOSIZE, NOMOVE, NOACTIVATE
WS_EX_TOPMOST = 0x00000008

# The shortcut kind (shortcuts.shortcut_definitions) that starts each launch mode.
SHORTCUT_KINDS = {"no_terminal": "no_terminal", "browser": "browser_terminal", "conhost": "terminal", "wt": "terminal"}

WindowAction = Callable[[int, bool], None]


EVENT_OBJECT_CREATE, EVENT_OBJECT_SHOW = 0x8000, 0x8002
WINEVENT_OUTOFCONTEXT, WINEVENT_SKIPOWNPROCESS = 0x0000, 0x0002
GWL_STYLE, GWL_EXSTYLE = -16, -20
WS_CAPTION, WS_CHILD, WS_EX_TOOLWINDOW = 0x00C00000, 0x40000000, 0x00000080
SWP_MOVE_ONLY = 0x0004 | 0x0010  # NOZORDER, NOACTIVATE: move and size, but do not show
PM_REMOVE = 0x0001


def _move_new_windows(
    rect: Tuple[int, int, int, int],
    process_ids: Callable[[], Set[int]],
    running: Callable[[], bool],
    timeout: float,
    own_process: bool,
) -> None:
    """RememberedPlacement.place_early: the hook and its message loop, on their own thread."""
    try:
        user = ctypes.WinDLL("user32", use_last_error=True)  # own instance: own argtypes
        callback_type = ctypes.WINFUNCTYPE(
            None,
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.HWND,
            wintypes.LONG,
            wintypes.LONG,
            wintypes.DWORD,
            wintypes.DWORD,
        )
        user.SetWinEventHook.restype = wintypes.HANDLE
        user.SetWinEventHook.argtypes = [
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.HMODULE,
            callback_type,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.DWORD,
        ]
        user.UnhookWinEvent.argtypes = [wintypes.HANDLE]
        user.GetWindowLongW.restype = ctypes.c_long
        user.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND] + [ctypes.c_int] * 4 + [wintypes.UINT]
        user.PeekMessageW.argtypes = [
            ctypes.POINTER(wintypes.MSG),
            wintypes.HWND,
            wintypes.UINT,
            wintypes.UINT,
            wintypes.UINT,
        ]
        done = threading.Event()
        known_ids: List[Set[int]] = [set()]
        refreshed = [0.0]

        def app_ids() -> Set[int]:
            # The job query costs more than an event: refreshed at most every 50 ms.
            if time.monotonic() - refreshed[0] > 0.05:
                known_ids[0], refreshed[0] = process_ids(), time.monotonic()
            return known_ids[0]

        def on_event(_hook: int, event: int, hwnd: int, object_id: int, child: int, _thread: int, _time: int) -> None:
            if done.is_set() or object_id != 0 or child != 0 or not hwnd:
                return  # only windows themselves, not their parts
            style = user.GetWindowLongW(hwnd, GWL_STYLE)
            if (
                style & WS_CHILD
                or (style & WS_CAPTION) != WS_CAPTION
                or user.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW
            ):
                return
            owner = wintypes.DWORD()
            user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if owner.value not in app_ids():
                return
            if event == EVENT_OBJECT_SHOW:
                done.set()  # the first window is on screen: restore() takes over
                return
            left, top, right, bottom = rect
            user.SetWindowPos(hwnd, None, left, top, right - left, bottom - top, SWP_MOVE_ONLY)

        callback = callback_type(on_event)  # kept referenced while the hook exists
        hook = user.SetWinEventHook(
            EVENT_OBJECT_CREATE,
            EVENT_OBJECT_SHOW,
            None,
            callback,
            0,
            0,
            WINEVENT_OUTOFCONTEXT | (0 if own_process else WINEVENT_SKIPOWNPROCESS),
        )
        if not hook:
            return
        try:
            message = wintypes.MSG()
            deadline = time.monotonic() + timeout
            while not done.is_set() and time.monotonic() < deadline and running():
                while user.PeekMessageW(ctypes.byref(message), None, 0, 0, PM_REMOVE):
                    user.TranslateMessage(ctypes.byref(message))
                    user.DispatchMessageW(ctypes.byref(message))
                time.sleep(0.005)
        finally:
            user.UnhookWinEvent(hook)
    except Exception:
        note_ignored("move the app window to its remembered place early")


def manage_app_windows(
    s: Union[ModuleType, SimpleNamespace],
    launch_mode: str,
    process_ids: Callable[[], Set[int]],
    running: Callable[[], bool],
    poll_seconds: float = 0.5,
    app_id: str = "",
    on_first_window: Optional[Callable[[], None]] = None,
    *,
    compiled_icon: str = "",
    compiled_placement: str = "",
) -> None:
    """Apply the window settings to the app's windows as they appear, until the app ends; never raises.

    Parameters
    ----------
    s
        The developer settings.
    launch_mode
        "no_terminal", "conhost", "wt" or "browser"; the start state and animation need "no_terminal".
    process_ids
        The app's current processes (its job), asked again on each poll.
    running
        False once the app has ended.
    poll_seconds
        How often new windows are looked for.
    app_id
        The taskbar identity the starting shortcut passed; "" for none (then no identity is set).
    on_first_window
        Called once the app's first window shows, after the settings were applied to it; None: not called.
    """
    from pyapp.DONT_CHANGE.scripts.desktop import taskbar_status, windows_focus

    # So a later start can find the window again after it was hidden, e.g. into the system tray.
    actions: List[WindowAction] = [lambda hwnd, _first: windows_focus.mark_shown(hwnd)]
    pollers: List[Callable[[], None]] = []
    if app_id:
        actions.append(TaskbarIdentity(s, launch_mode, app_id).apply)
    if s.set_app_window_icon:
        actions.append(ProjectIcon(compiled_icon).apply)
    if s.set_app_window_title:
        actions.append(ProgramNameTitle(s.program_name).apply)
    if s.app_window_title_bar:
        dark = windows_uses_dark_mode() if s.app_window_title_bar == "windows" else s.app_window_title_bar == "dark"
        actions.append(lambda hwnd, _first: set_title_bar_theme(hwnd, dark))
    topmost = s.app_window_always_on_top if compiled_placement else on_top_at_start(s.app_window_always_on_top)
    if topmost:

        def keep_on_top(hwnd: int, _first: bool) -> None:
            set_topmost(hwnd, True)

        actions.append(keep_on_top)
    placement = RememberedPlacement(compiled_placement) if s.remember_app_window_placement else None
    if placement:
        placement.place_early(process_ids, running, own_process=bool(compiled_placement))
        actions.append(placement.restore)  # before the start state, which may then minimize or maximize
        pollers.append(placement.record)
        if compiled_placement:
            import atexit

            atexit.register(placement.save)
    no_terminal = launch_mode == "no_terminal"
    start_state = SW_MAXIMIZE if s.start_maximized else SW_SHOWMINNOACTIVE if s.start_minimized else 0
    if no_terminal and start_state:
        actions.append(lambda hwnd, first: show_window(hwnd, start_state) if first else None)
    animate = no_terminal and s.have_running_animation_in_taskbar
    if animate:
        actions.append(taskbar_status.animate_app_window)
    if on_first_window is not None:
        notify = on_first_window
        actions.append(lambda _hwnd, first: notify() if first else None)
    try:
        seen = follow_app_windows(process_ids, running, actions, poll_seconds, pollers)
        if animate:
            taskbar_status.clear_app_windows(seen)
        if placement and not compiled_placement:
            placement.save()
    except Exception:
        note_ignored("settings for the app's windows")


def follow_app_windows(
    process_ids: Callable[[], Set[int]],
    running: Callable[[], bool],
    actions: List[WindowAction],
    poll_seconds: float,
    pollers: Sequence[Callable[[], None]] = (),
) -> Set[int]:
    """Call each action(hwnd, first) once for every new window of the app while it runs; the windows seen.

    Each poller is called once per poll, e.g. to record the state of a window.
    """
    from pyapp.DONT_CHANGE.scripts.desktop.windows_focus import app_windows

    seen: Set[int] = set()
    while running():
        for hwnd in app_windows(process_ids()):
            if hwnd in seen:
                continue
            first = not seen
            seen.add(hwnd)
            for action in actions:
                try:
                    action(hwnd, first)
                except Exception:
                    note_ignored("an action on a new app window")
        for poller in pollers:
            try:
                poller()
            except Exception:
                note_ignored("follow an app window")
        time.sleep(poll_seconds)
    return seen


def show_window(hwnd: int, command: int) -> None:
    _user32().ShowWindow(hwnd, command)


def windows_uses_dark_mode() -> bool:
    """Whether Windows' "Choose your default app mode" is dark."""
    import winreg

    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        ) as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False  # older Windows, or the value was never set: light


def set_title_bar_theme(hwnd: int, dark: bool) -> None:
    """A dark or light title bar (Windows 10 20H1 and newer; older ones keep theirs)."""
    dwm = ctypes.WinDLL("dwmapi", use_last_error=True)
    dwm.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    enabled = ctypes.c_int(1 if dark else 0)
    dwm.DwmSetWindowAttribute(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, ctypes.byref(enabled), ctypes.sizeof(enabled))
    # Repaint the frame now; otherwise it changes only when the window is next activated.
    _user32().SetWindowPos(hwnd, None, 0, 0, 0, 0, SWP_FRAME_ONLY)


def set_topmost(hwnd: int, on: bool) -> bool:
    """Keep a window above other windows, or end that, without activating it; False if Windows refused.

    Works for any window, also another process's (Tk, Qt, wx, pygame, a console), at the same or a
    lower privilege level.
    """
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    after = wintypes.HWND(HWND_TOPMOST if on else HWND_NOTOPMOST)
    return bool(user.SetWindowPos(hwnd, after, 0, 0, 0, 0, SWP_ORDER_ONLY))


ON_TOP_PARTS = ("windows", "terminal")


def on_top_at_start(setting: bool, part: str = "windows") -> bool:
    """Whether the app's windows or its terminal start on top.

    The jump list's last choice for that part on this PC counts; without one, the setting.

    Parameters
    ----------
    setting
        app_window_always_on_top for "windows", terminal_always_on_top for "terminal".
    part
        "windows" (the app's own windows) or "terminal".
    """
    remembered = remembered_on_top(part)
    return setting if remembered is None else remembered


def remembered_on_top(part: str = "windows") -> Optional[bool]:
    """The jump list's last "Always on top (on/off)" choice for part on this PC; None if none."""
    value = _on_top_state().get(part)
    return value if isinstance(value, bool) else None


def remember_on_top(on: bool, parts: Sequence[str] = ON_TOP_PARTS) -> None:
    """Keep the jump list's choice for these parts for the next start (generated/, not committed)."""
    from pyapp.DONT_CHANGE.pyapp_settings import ALWAYS_ON_TOP_STATE_PATH

    state = {key: value for key, value in _on_top_state().items() if key in ON_TOP_PARTS}
    state.update(dict.fromkeys(parts, on))
    try:
        Path(ALWAYS_ON_TOP_STATE_PATH).parent.mkdir(parents=True, exist_ok=True)
        Path(ALWAYS_ON_TOP_STATE_PATH).write_text(json.dumps(state) + "\n", encoding="utf-8")
    except OSError:
        note_ignored("remember always on top")


def is_topmost(hwnd: int) -> bool:
    """Whether the window stays above other windows."""
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    return bool(user.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOPMOST)


def reset_requested(path: Path) -> bool:
    """Whether the placement file holds the marker pyapp_api.reset_window_placement() writes."""
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("reset") is True
    except (OSError, ValueError, AttributeError):
        return False


class RememberedPlacement:
    """The first app window opens where, and as large as, it was when the app last ran.

    Its position is recorded on every poll while it is open (an app's window cannot be watched
    as it closes) and saved when the app ends. A saved position no screen shows any more, e.g.
    after unplugging a monitor, is not restored.
    """

    def __init__(self, path: str = "") -> None:
        from pyapp.DONT_CHANGE.pyapp_settings import APP_WINDOW_PLACEMENT_PATH

        self.path = Path(path or APP_WINDOW_PLACEMENT_PATH)
        self.window = 0
        self.recorded: Optional[Dict[str, object]] = None

    def saved(self) -> Optional[Tuple[Tuple[int, int, int, int], bool]]:
        """(rect, maximized) from the last run; None when nothing usable is saved."""
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            left, top, right, bottom = (int(value) for value in saved["rect"])
            maximized = saved.get("maximized") is True
        except (OSError, ValueError, KeyError, TypeError):
            return None  # nothing saved yet, or an unreadable file
        rect = (left, top, right, bottom)
        if right - left < 50 or bottom - top < 50 or not _on_screen(rect):
            return None  # too small, or off every screen
        return rect, maximized

    def restore(self, hwnd: int, first: bool) -> None:
        """For the first visible window: the saved place, size and maximized state."""
        if not first:
            return
        self.window = hwnd
        saved = self.saved()
        if saved:
            _set_placement(hwnd, saved[0], SW_SHOWMAXIMIZED if saved[1] else SW_SHOWNORMAL)

    def place_early(
        self,
        process_ids: Callable[[], Set[int]],
        running: Callable[[], bool],
        timeout: float = 60.0,
        *,
        own_process: bool = False,
    ) -> None:
        """Move the app's first window to the saved place while Windows creates it, before it is shown.

        restore() acts only once a window is visible, so the window would first appear where the
        GUI framework put it and then jump. A WinEvent hook hears of each new window of the app as
        it is created; until the first one is shown, every captioned top-level window is moved
        (frameworks make hidden helper windows first, e.g. Tk's taskbar handler). restore() then
        still sets the maximized state. Gives up after ``timeout`` seconds or when the app ends.
        """
        saved = self.saved()
        if saved is None or not hasattr(ctypes, "WINFUNCTYPE"):
            return
        threading.Thread(
            target=_move_new_windows,
            args=(saved[0], process_ids, running, timeout, own_process),
            name="PyApp window placement",
            daemon=True,
        ).start()

    def record(self) -> None:
        current = _get_placement(self.window) if self.window else None
        if current is None:
            return  # closed, or not open yet
        rect, show, flags = current
        # Minimized: the window comes back maximized if WPF_RESTORETOMAXIMIZED is set.
        maximized = show == SW_SHOWMAXIMIZED or (show == SW_SHOWMINIMIZED and bool(flags & WPF_RESTORETOMAXIMIZED))
        self.recorded = {"rect": list(rect), "maximized": maximized}

    def save(self) -> None:
        if self.recorded is None:
            return
        if reset_requested(self.path):
            # pyapp_api.reset_window_placement() during this run: forget it instead of saving it.
            try:
                self.path.unlink()
            except OSError:
                note_ignored("forget the app window's position")
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.recorded), encoding="utf-8")
        except OSError:
            note_ignored("save the app window's position")


class ProjectIcon:
    """Gives windows that still show a default icon the project's icon.ico.

    A default is no icon at all, Windows' generic application icon, or an icon of the program or
    a DLL next to it that owns the window (python.exe, Tk's feather in tcl*tk*.dll). They are
    compared by their pixels, so it works for any framework. The icon handles live as long as
    this process, the watchdog, which outlives the app's windows.
    """

    def __init__(self, path: str = "") -> None:
        from pyapp.DONT_CHANGE.pyapp_settings import ICON_PATH

        self.path = path or ICON_PATH
        self._icons: Optional[Tuple[int, int]] = None  # (small, big), loaded on first use
        self._defaults: Dict[str, Set[bytes]] = {}  # per program file

    def apply(self, hwnd: int, _first: bool) -> None:
        if not Path(self.path).is_file() or not self.shows_default_icon(hwnd):
            return
        if self._icons is None:
            self._icons = (_load_icon(self.path, 49, 50), _load_icon(self.path, 11, 12))  # SM_C?SMICON, SM_C?ICON
        small, big = self._icons
        _send(hwnd, WM_SETICON, ICON_SMALL, small)
        _send(hwnd, WM_SETICON, ICON_BIG, big)

    def shows_default_icon(self, hwnd: int) -> bool:
        icon = _window_icon(hwnd)
        if not icon:
            return True  # Windows draws its generic icon
        program = _program_of_window(hwnd)
        if program not in self._defaults:
            from pyapp.DONT_CHANGE.pyapp_settings import APP_PYTHON_DIR

            files = [Path(program), *Path(program).parent.glob("DLLs/*tk*.dll"), *Path(program).parent.glob("*tk*.dll")]
            if Path(program).parent == Path(APP_PYTHON_DIR):  # a copy of the python.exe that also runs this process
                home = Path(sys.executable).parent
                files += [*home.glob("DLLs/*tk*.dll"), *home.glob("*tk*.dll")]
            # A compiled single .exe unpacks its modules and DLLs into a temporary folder.
            files += Path(__file__).parents[4].glob("*tk*.dll")
            defaults = {_render(handle) for file in files for handle in _file_icons(file)}
            defaults.add(_render(_user32().LoadIconW(None, ctypes.c_void_p(IDI_APPLICATION))))
            self._defaults[program] = defaults
        return _render(icon) in self._defaults[program]


class TaskbarIdentity:
    """The starting shortcut's taskbar identity on every window of the app, with its relaunch command.

    The app's main process already has the identity (script_wrapper.py), but a window of another
    process (multiprocessing, a second program) would get its own taskbar button. The relaunch
    properties make "Pin to taskbar" on a window pin the shortcut's command, also when no Start
    Menu shortcut carries the identity.
    """

    def __init__(self, s: Union[ModuleType, SimpleNamespace], launch_mode: str, app_id: str) -> None:
        import os

        from pyapp.DONT_CHANGE.pyapp_settings import BROWSER_APP_ID_SUFFIX, CONHOST_EXE, NO_TERMINAL_APP_ID_SUFFIX
        from pyapp.DONT_CHANGE.scripts.desktop.shortcuts import CONHOST_HEADLESS, HEADLESS_KINDS, shortcut_definitions
        from pyapp.DONT_CHANGE.scripts.standalone import com_tools as com

        kind = SHORTCUT_KINDS.get(launch_mode, "terminal")
        suffix = {"no_terminal": NO_TERMINAL_APP_ID_SUFFIX, "browser_terminal": BROWSER_APP_ID_SUFFIX}.get(kind, "")
        # Started in a mode whose shortcut is switched off (a batch entry point): the identity only.
        row = next((row for row in shortcut_definitions(s, app_id) if row[0] == kind), None)
        self.values = {"System.AppUserModel.ID": (com.PKEY_APP_USER_MODEL_ID, app_id + suffix)}
        if row:  # what pinning a window stores
            _kind, name, icon, launcher, args, _window_id, _description = row
            parts = [f'"{CONHOST_EXE}"', *([CONHOST_HEADLESS] if kind in HEADLESS_KINDS else [])]
            parts += [f'"{os.fspath(part)}"' for part in (launcher, args) if part]
            command = " ".join(parts)
            self.values.update(
                {
                    "System.AppUserModel.RelaunchCommand": (com.PKEY_RELAUNCH_COMMAND, command),
                    "System.AppUserModel.RelaunchIconResource": (com.PKEY_RELAUNCH_ICON, f"{icon},0"),
                    "System.AppUserModel.RelaunchDisplayNameResource": (com.PKEY_RELAUNCH_DISPLAY_NAME, name),
                }
            )

    def apply(self, hwnd: int, _first: bool) -> None:
        from pyapp.DONT_CHANGE.scripts.standalone import com_tools as com

        com.set_window_strings(hwnd, self.values)


class ProgramNameTitle:
    """Gives windows that still show a default title the program name.

    A default is no title, the owning program's name ("python", which Qt and others use), or a
    framework's fixed one (DEFAULT_TITLES). Compared without case.
    """

    DEFAULT_TITLES = ("tk", "pygame window", "pyglet")

    def __init__(self, program_name: str) -> None:
        self.program_name = program_name

    def apply(self, hwnd: int, _first: bool) -> None:
        if self.shows_default_title(hwnd):
            _set_title(hwnd, self.program_name)

    def shows_default_title(self, hwnd: int) -> bool:
        title = _window_title(hwnd).strip().lower()
        return not title or title in self.DEFAULT_TITLES or title == Path(_program_of_window(hwnd)).stem.lower()


# --- Private helpers ---


def _on_top_state() -> Dict[str, object]:
    from pyapp.DONT_CHANGE.pyapp_settings import ALWAYS_ON_TOP_STATE_PATH

    try:
        state = json.loads(Path(ALWAYS_ON_TOP_STATE_PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def _window_title(hwnd: int) -> str:
    buffer = ctypes.create_unicode_buffer(512)
    # WM_GETTEXT, with a timeout: a hung app must not stop the watchdog.
    copied = _send(hwnd, 0x000D, len(buffer), ctypes.addressof(buffer))
    return buffer.value[:copied]


def _set_title(hwnd: int, title: str) -> None:
    text = ctypes.create_unicode_buffer(title)
    _send(hwnd, 0x000C, 0, ctypes.addressof(text))  # WM_SETTEXT


class _WindowPlacement(ctypes.Structure):
    _fields_ = (
        ("length", wintypes.UINT),
        ("flags", wintypes.UINT),
        ("showCmd", wintypes.UINT),
        ("ptMinPosition", wintypes.POINT),
        ("ptMaxPosition", wintypes.POINT),
        ("rcNormalPosition", wintypes.RECT),
    )


class _BitmapInfoHeader(ctypes.Structure):
    _fields_ = (
        ("biSize", wintypes.DWORD),
        ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    )


def _user32() -> ctypes.WinDLL:
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user.SendMessageTimeoutW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
        wintypes.UINT,
        wintypes.UINT,
        ctypes.POINTER(ctypes.c_size_t),
    ]
    user.GetClassLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    user.GetClassLongPtrW.restype = ctypes.c_size_t
    user.DrawIconEx.argtypes = [
        wintypes.HDC,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
        wintypes.HANDLE,
        wintypes.UINT,
    ]
    user.LoadIconW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
    user.LoadIconW.restype = wintypes.HICON
    user.LoadImageW.argtypes = [
        wintypes.HINSTANCE,
        wintypes.LPCWSTR,
        wintypes.UINT,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    user.LoadImageW.restype = wintypes.HANDLE
    user.GetSystemMetrics.argtypes = [ctypes.c_int]
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user.IsWindow.argtypes = [wintypes.HWND]
    user.GetWindowPlacement.argtypes = [wintypes.HWND, ctypes.c_void_p]
    user.SetWindowPlacement.argtypes = [wintypes.HWND, ctypes.c_void_p]
    user.MonitorFromRect.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    user.MonitorFromRect.restype = wintypes.HANDLE
    user.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    return user


def _get_placement(hwnd: int) -> Optional[Tuple[Tuple[int, int, int, int], int, int]]:
    """(normal rectangle, show command, flags) of a window; None if it is gone."""
    user = _user32()
    placement = _WindowPlacement()
    placement.length = ctypes.sizeof(_WindowPlacement)
    if not user.IsWindow(hwnd) or not user.GetWindowPlacement(hwnd, ctypes.byref(placement)):
        return None
    rect = placement.rcNormalPosition
    return (rect.left, rect.top, rect.right, rect.bottom), placement.showCmd, placement.flags


def _set_placement(hwnd: int, rect: Tuple[int, int, int, int], show: int) -> None:
    user = _user32()
    placement = _WindowPlacement()
    placement.length = ctypes.sizeof(_WindowPlacement)
    if user.GetWindowPlacement(hwnd, ctypes.byref(placement)):
        placement.rcNormalPosition = wintypes.RECT(*rect)
        placement.showCmd = show
        user.SetWindowPlacement(hwnd, ctypes.byref(placement))


def _on_screen(rect: Tuple[int, int, int, int]) -> bool:
    """Whether a monitor shows any part of the rectangle (MONITOR_DEFAULTTONULL)."""
    return bool(_user32().MonitorFromRect(ctypes.byref(wintypes.RECT(*rect)), 0))


def _send(hwnd: int, message: int, wparam: int, lparam: int) -> int:
    """SendMessage that gives up after 200 ms on a hung window; the result, or 0."""
    result = ctypes.c_size_t()
    if not _user32().SendMessageTimeoutW(hwnd, message, wparam, lparam, SMTO_ABORTIFHUNG, 200, ctypes.byref(result)):
        return 0
    return result.value


def _window_icon(hwnd: int) -> int:
    """The icon the window shows: its own (big first), else its window class's; 0 for none."""
    for kind in (ICON_BIG, ICON_SMALL2, ICON_SMALL):
        icon = _send(hwnd, WM_GETICON, kind, 0)
        if icon:
            return icon
    user = _user32()
    return user.GetClassLongPtrW(hwnd, GCLP_HICON) or user.GetClassLongPtrW(hwnd, GCLP_HICONSM)


def _load_icon(path: str, width_metric: int, height_metric: int) -> int:
    user = _user32()
    width, height = user.GetSystemMetrics(width_metric), user.GetSystemMetrics(height_metric)
    handle = user.LoadImageW(None, path, 1, width, height, 0x0010)  # IMAGE_ICON, LR_LOADFROMFILE
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    return handle


def _file_icons(path: Path) -> List[int]:
    """The large icons stored in a program or DLL."""
    shell = ctypes.WinDLL("shell32", use_last_error=True)
    shell.ExtractIconExW.argtypes = [
        wintypes.LPCWSTR,
        ctypes.c_int,
        ctypes.POINTER(wintypes.HICON),
        ctypes.POINTER(wintypes.HICON),
        wintypes.UINT,
    ]
    shell.ExtractIconExW.restype = wintypes.UINT
    icons = []
    for index in range(shell.ExtractIconExW(str(path), -1, None, None, 0)):
        large = wintypes.HICON()
        if shell.ExtractIconExW(str(path), index, ctypes.byref(large), None, 1) and large.value:
            icons.append(large.value)
    return icons


def _render(icon: int) -> bytes:
    """The icon's pixels at RENDER_SIZE, to compare icons whatever their handles."""
    gdi = ctypes.WinDLL("gdi32", use_last_error=True)
    gdi.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi.CreateCompatibleDC.restype = wintypes.HDC
    gdi.CreateDIBSection.argtypes = [
        wintypes.HDC,
        ctypes.c_void_p,
        wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p),
        wintypes.HANDLE,
        wintypes.DWORD,
    ]
    gdi.CreateDIBSection.restype = wintypes.HANDLE
    gdi.SelectObject.argtypes = [wintypes.HDC, wintypes.HANDLE]
    gdi.SelectObject.restype = wintypes.HANDLE
    gdi.DeleteObject.argtypes = [wintypes.HANDLE]
    gdi.DeleteDC.argtypes = [wintypes.HDC]
    size = RENDER_SIZE
    header = _BitmapInfoHeader(ctypes.sizeof(_BitmapInfoHeader), size, -size, 1, 32, 0, 0, 0, 0, 0, 0)
    bits = ctypes.c_void_p()
    dc = gdi.CreateCompatibleDC(None)
    bitmap = gdi.CreateDIBSection(dc, ctypes.byref(header), 0, ctypes.byref(bits), None, 0)
    try:
        previous = gdi.SelectObject(dc, bitmap)
        _user32().DrawIconEx(dc, 0, 0, icon, size, size, 0, None, 3)  # DI_NORMAL
        gdi.SelectObject(dc, previous)
        return ctypes.string_at(bits.value or 0, size * size * 4) if bits.value else b""
    finally:
        gdi.DeleteObject(bitmap)
        gdi.DeleteDC(dc)


def _program_of_window(hwnd: int) -> str:
    """The full path of the program that owns the window ("" if it cannot be read)."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    pid = wintypes.DWORD()
    _user32().GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    handle = kernel.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buffer = ctypes.create_unicode_buffer(size.value)
        return buffer.value if kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)) else ""
    finally:
        kernel.CloseHandle(handle)
