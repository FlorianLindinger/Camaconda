"""The browser terminal's session: the running command, the connected pages and their requests.

Session passes output to the pages and their input to the command, and applies the icon, color
and status requests of the processes in the console (see ui.py). The open functions show a
file or folder the page asks for: an editor, never the file's Windows association.
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Dict, Optional, Set, Tuple

# Imported as a package, or the folder run as a script; type checkers see the package (see host.py).
if TYPE_CHECKING:
    from .pseudoconsole import PseudoConsole, bring_to_front, user32, window_of_program, window_with_title_containing
    from .resources import ResourceSampler
    from .web_server import ICON_TYPES, WebSocket
else:
    try:
        from .pseudoconsole import (
            PseudoConsole,
            bring_to_front,
            user32,
            window_of_program,
            window_with_title_containing,
        )
        from .resources import ResourceSampler
        from .web_server import ICON_TYPES, WebSocket
    except ImportError:
        from pseudoconsole import PseudoConsole, bring_to_front, user32, window_of_program, window_with_title_containing
        from resources import ResourceSampler
        from web_server import ICON_TYPES, WebSocket

# What a page that (re)connects receives first: the end of the output so far. ConPTY repaints the
# visible screen on the next resize, so this only has to cover the scrollback.
HISTORY_LIMIT = 2_000_000


def _print_ignored(context: str) -> None:
    print(f"browser terminal: ignored error ({context}):", file=sys.stderr)
    traceback.print_exc()


# Called inside an except block for an error the host ignores on purpose (cosmetic steps).
# host.run() sets it to host.report_ignored, the hook an embedding program replaces.
report_ignored: Callable[[str], None] = _print_ignored

# Editors started with the "code" command (bin\code.cmd sits one folder below the executable).
VSCODE_EXECUTABLES = ("Code.exe", "Code - Insiders.exe", "VSCodium.exe", "Cursor.exe")


def open_in_editor(path: str, line: Optional[int] = None) -> None:
    """Open a file clicked in the output: VS Code at the line, else Notepad.

    Never with the file's Windows association: for a .py file that would run it.
    """
    file = Path(path)
    if not file.is_file():
        return
    editor = _vscode()
    env = {key: value for key, value in os.environ.items() if key.upper() != "ELECTRON_RUN_AS_NODE"}
    if editor:
        target = f"{file}:{line}" if line else str(file)
        # The user's editor, with the clicked path as one argument.
        subprocess.Popen([editor, "--goto", target], env=env)  # noqa: S603
        focus_when_shown(file.name, VSCODE_EXECUTABLES)
    else:
        notepad = os.environ.get("WINDIR", "C:\\Windows") + "\\System32\\notepad.exe"
        subprocess.Popen([notepad, str(file)], env=env)  # noqa: S603
        focus_when_shown(file.name, ("notepad.exe",))


# The page's buttons that open a file or folder, and the config setting that names each. The
# page only sends which one; the path never comes from the page.
OPENABLE = {"code": "code_file", "settings": "settings_file", "logs": "log_path", "crash_logs": "crash_log_path"}


def open_path(path: str) -> None:
    """A file in the editor (as open_in_editor), a folder in Explorer; nothing if it is neither."""
    target = Path(path)
    if target.is_file():
        open_in_editor(str(target))
    elif target.is_dir():
        explorer = os.environ.get("WINDIR", "C:\\Windows") + "\\explorer.exe"
        subprocess.Popen([explorer, str(target)])  # noqa: S603
        # Explorer's title is the folder's name, or its full path if set so in Explorer.
        focus_when_shown(target.name or str(target), ("explorer.exe",))


def select_in_explorer(path: str) -> None:
    """Open the file's folder in Explorer with the file selected."""
    target = Path(path)
    explorer = os.environ.get("WINDIR", "C:\\Windows") + "\\explorer.exe"
    # Explorer reads "/select," and the path as one argument, so the command line is built here.
    subprocess.Popen(f'"{explorer}" /select,"{target}"')  # noqa: S603 - a path the program itself named
    focus_when_shown(target.parent.name or str(target.parent), ("explorer.exe",))


# How long an opened editor or folder window is looked for (a cold VS Code start takes seconds);
# settings.py FOCUS_WAIT_SECONDS. 0: opened windows are left where Windows puts them.
FOCUS_WAIT_SECONDS = 0.0
# settings.py RESOURCES_EVERY_SECONDS: how often the CPU/memory/I/O line is measured while shown.
RESOURCES_EVERY_SECONDS = 2.0


def focus_when_shown(title_part: str, images: Tuple[str, ...]) -> None:
    """Bring the window that opens for a clicked file or folder to the front, in the background.

    The editor or Explorer is started by this hidden host, not by the browser the user clicked
    in, so Windows would only let its window flash in the taskbar. The window is recognized by
    its program and a title containing the file's or folder's name.
    """

    if not FOCUS_WAIT_SECONDS:
        return

    def wait_and_focus() -> None:
        wanted = {image.lower() for image in images}
        deadline = time.monotonic() + FOCUS_WAIT_SECONDS
        while time.monotonic() < deadline:
            hwnd = window_of_program(title_part, wanted)
            if hwnd:
                bring_to_front(hwnd)
                return
            time.sleep(0.1)

    def guarded() -> None:
        try:
            wait_and_focus()
        except Exception:
            report_ignored("browser terminal: bring an opened window to the front")

    threading.Thread(target=guarded, daemon=True).start()


class Session:
    """The running command, the connected pages and what a newly connected page needs to know."""

    def __init__(self, config: Dict[str, Any]) -> None:
        self.config = config
        # Wall-clock times (ms since 1970, as JavaScript counts) for the page's info panel.
        self.started_at: Optional[int] = None
        self.ended_at: Optional[int] = None
        self.console: Optional[PseudoConsole] = None  # started once the first page reported its size
        self.first_size: Optional[Tuple[int, int]] = None
        self.size_known = threading.Event()
        self.lock = threading.Lock()
        self.clients: Set[WebSocket] = set()
        self.history = bytearray()
        self.output_end = 0  # bytes of output so far, also those no longer in the history
        self.ever_connected = threading.Event()
        self.last_disconnect = time.monotonic()
        self.output_done = threading.Event()
        self.exit_code: Optional[int] = None
        self.icon_path: str = config.get("icon", "")
        self.icon_version = 0
        self.colors: Dict[str, str] = {}
        self.window_ready = threading.Event()
        self.window = 0  # the browser window of the page, once found (find_window)
        self.front_on_input = False  # the page's switch "bring to front when input is needed"
        self.show_resources = False  # the page's switch "show CPU, memory and I/O"
        self._ui_lock = threading.Lock()
        self._ui_offset = 0
        self._ui_pending = b""  # an incomplete last line

    # -- output

    def pump_output(self, console: PseudoConsole) -> None:
        """Copy the pseudoconsole's output to every page and into the history, until it closes."""
        try:
            while True:
                data = console.read()
                if not data:
                    break
                with self.lock:
                    self.history.extend(data)
                    self.output_end += len(data)
                    end = self.output_end
                    if len(self.history) > HISTORY_LIMIT:
                        # Cut after a line break, so the replay does not start inside an escape sequence.
                        cut = self.history.find(b"\n", len(self.history) - HISTORY_LIMIT)
                        del self.history[: cut + 1 if cut >= 0 else len(self.history) - HISTORY_LIMIT]
                    clients = list(self.clients)
                for client in clients:
                    self._send(client, lambda c=client, d=data, e=end: c.send_output(d, e))
        finally:
            self.output_done.set()

    def replay(self) -> Tuple[bytes, int]:
        """The history and the position where it ends, for a page that fell behind."""
        with self.lock:
            return bytes(self.history), self.output_end

    def broadcast(self, message: Dict[str, Any]) -> None:
        with self.lock:
            clients = list(self.clients)
        for client in clients:
            self._send(client, lambda c=client: c.send_json(message))

    def _send(self, client: WebSocket, action: Callable[[], None]) -> None:
        try:
            action()
        except OSError:
            self.disconnect(client)
            client.close()

    # -- resources

    def report_resources(self, pid: int) -> None:
        """Send the command's CPU, memory and I/O use to the pages, while one of them shows it.

        Nothing is measured while the switch is off or no page is connected; a new sampler
        after a pause keeps the first rate from averaging over the pause.
        """
        sampler: Optional[ResourceSampler] = None
        try:
            while self.exit_code is None:
                time.sleep(RESOURCES_EVERY_SECONDS)
                with self.lock:
                    wanted = self.show_resources and bool(self.clients)
                if not wanted:
                    sampler = None
                    continue
                sampler = sampler or ResourceSampler(pid)
                usage = sampler.sample()
                if usage is None or self.exit_code is not None:
                    return
                self.broadcast({"t": "resources", **usage})
        except Exception:
            report_ignored("browser terminal: measure CPU and memory")

    # -- pages

    def connect(self, client: WebSocket) -> None:
        """Bring a new page up to date: settings, the output so far, and whether its window is known."""
        hello: Dict[str, Any] = {
            "t": "hello",
            "status": self.config.get("run_status", "running"),
            "iconVersion": self.icon_version,
            "colors": self.colors,
            "ready": self.window_ready.is_set(),
            "started": self.started_at,
            "info": self.config["info"],
            "title": self.config["title"],
        }
        with self.lock:
            client.send_json(hello)
            if self.history:
                client.send(0x2, bytes(self.history))
            self.clients.add(client)
            first = not self.ever_connected.is_set()
            self.ever_connected.set()
        if self.exit_code is not None and self.output_done.is_set():
            client.send_json({"t": "exit", "code": self.exit_code, "at": self.ended_at})
        if first:
            threading.Thread(target=self.find_window, daemon=True).start()

    def disconnect(self, client: WebSocket) -> None:
        with self.lock:
            if client in self.clients:
                self.clients.discard(client)
                self.last_disconnect = time.monotonic()

    def page_settings(self) -> Dict[str, Any]:
        """What the page is served with: the config it needs and which open buttons to show."""
        settings = {
            key: self.config[key]
            for key in (
                "title",
                "marker",
                "theme",
                "font",
                "windowsBuild",
                "scroll",
                "options",
                "confirm_on_close",
                "wrap_output",
                "buttons",
                "prefix_controls",
            )
        }
        settings["startLink"] = self.config["start_link"]
        settings["info"] = self.config["info"]
        # Which open buttons to show, with their paths for the tooltips.
        settings["opens"] = {what: self.config[key] for what, key in OPENABLE.items() if self.config[key]}
        return settings

    def receive(self, opcode: int, payload: bytes) -> None:
        """A message from a page (see handle_message); a malformed one is reported and ignored."""
        try:
            self.handle_message(opcode, payload)
        except ValueError:  # also UnicodeDecodeError
            report_ignored("browser terminal: message from the page")

    def handle_message(self, opcode: int, payload: bytes) -> None:
        """Keyboard input, pastes and size changes from a page."""
        if opcode != 0x1:
            return
        message = json.loads(payload.decode("utf-8"))
        kind = message.get("t")
        console = self.console  # None until the command runs: typing before that is dropped
        if kind == "i" and isinstance(message.get("d"), str) and console:
            console.write(message["d"].encode("utf-8"))
        elif kind == "b" and isinstance(message.get("d"), str) and console:
            # xterm.js's binary input (some mouse reports): one character per byte.
            console.write(message["d"].encode("latin-1", errors="replace"))
        elif kind == "r":
            columns, rows = message.get("c"), message.get("r")
            if isinstance(columns, int) and isinstance(rows, int):
                if console:
                    console.resize(columns, rows)
                elif not self.size_known.is_set():
                    self.first_size = (columns, rows)
                    self.size_known.set()
        elif kind == "p":
            # The page's preferences that the host acts on.
            self.front_on_input = message.get("frontOnInput") is True
            self.show_resources = message.get("resources") is True
            if self.config.get("prefix_controls"):
                values = {
                    key: message[key] for key in ("printPrefix", "inputPrefix") if isinstance(message.get(key), bool)
                }
                if values:
                    path = Path(self.config["ui_file"]).with_suffix(".preferences.json")
                    with self._ui_lock:
                        temporary = path.with_suffix(".tmp")
                        temporary.write_text(json.dumps(values), encoding="utf-8")
                        temporary.replace(path)
        elif kind == "front" and self.window:
            # A click on one of the page's notifications: the page can switch to its tab, but
            # only this host can raise the browser window above the others.
            try:
                bring_to_front(self.window)
            except Exception:
                report_ignored("browser terminal: bring the page to the front from a notification")
        elif kind == "open" and message.get("what") in OPENABLE:
            # A button of the page: code, settings, logs, or crash logs.
            path = self.config.get(OPENABLE[message["what"]]) or ""
            # Logs: the folder, with this run's log selected once the program named it (ui log_file).
            log_file = (self.config.get("log_file") or "") if message["what"] == "logs" else ""
            try:
                if log_file and Path(log_file).is_file():
                    select_in_explorer(log_file)
                elif path:
                    open_path(path)
            except Exception:
                report_ignored("browser terminal: open " + message["what"])
        elif kind == "clear":
            # The output so far is forgotten, so that a reloaded page does not show it again, and
            # every open page clears its view.
            with self.lock:
                self.history.clear()
            self.broadcast({"t": "clear"})
        elif kind == "o" and isinstance(message.get("path"), str):
            # A clicked file path in the output (e.g. a traceback line).
            line = message.get("line")
            try:
                open_in_editor(message["path"], line if isinstance(line, int) and line > 0 else None)
            except Exception:
                report_ignored("browser terminal: open a file from the output")

    # -- the browser window

    def find_window(self) -> None:
        """Find the page's top-level window by the unique title it shows first.

        The new tab's browser window is brought to the front, and its handle is written to
        config "window_file" for other programs (e.g. to bring it to the front later). Then the
        page is told to show the real title.
        """
        marker = self.config["marker"]
        deadline = time.monotonic() + 20
        found = 0
        while not found and time.monotonic() < deadline:
            found = window_with_title_containing(marker)
            if not found:
                time.sleep(0.05)
        if found:
            self.window = found
            if self.config.get("start_maximized"):
                user32.ShowWindow(found, 3)
            try:
                bring_to_front(found)
            except Exception:
                report_ignored("browser terminal: bring the browser to the front")
            try:
                Path(self.config["window_file"]).write_text(json.dumps({"hwnd": found}), encoding="utf-8")
            except OSError:
                report_ignored("browser terminal: write the window handle")
        self.window_ready.set()
        self.broadcast({"t": "ready"})

    # -- side channel from the launcher processes in the console

    def follow_ui_requests(self, path: Path) -> None:
        """Apply the icon and color requests that console_tools appends to the UI file, until the end."""
        while not self.output_done.is_set():
            time.sleep(0.15)
            self.read_ui_requests(path)

    def read_ui_requests(self, path: Path) -> None:
        """Apply the requests added since the last call (also called once more at the end, so none is lost)."""
        with self._ui_lock:
            try:
                with path.open("rb") as stream:
                    stream.seek(self._ui_offset)
                    data = stream.read()
            except OSError:  # not created yet
                return
            self._ui_offset += len(data)
            *lines, self._ui_pending = (self._ui_pending + data).split(b"\n")
            for line in lines:
                try:
                    self._apply_ui_request(json.loads(line.decode("utf-8")))
                except (ValueError, AttributeError):
                    report_ignored("browser terminal: UI request")

    def _apply_ui_request(self, request: Dict[str, Any]) -> None:
        status = request.get("status")
        if status in ("running", "success", "failure", "keyboard_interrupt"):
            self.config["run_status"] = status
            self.broadcast({"t": "status", "status": status})
        title = request.get("title")
        if isinstance(title, str):
            self.config["title"] = title
            self.broadcast({"t": "title", "title": title})
        log_file = request.get("log_file")
        if isinstance(log_file, str):
            self.config["log_file"] = log_file
        info = request.get("info")
        if isinstance(info, dict) and all(
            isinstance(label, str) and isinstance(text, str) for label, text in info.items()
        ):
            # Applications own the labels and values; the terminal only merges and displays them.
            updated = dict(self.config["info"])
            updated.update(info)
            self.config["info"] = [[label, text] for label, text in updated.items()]
            self.broadcast({"t": "info", "info": self.config["info"]})
        icon = request.get("icon")
        if isinstance(icon, str) and Path(icon).suffix.lower() in ICON_TYPES:
            self.icon_path = icon
            self.icon_version += 1
            message: Dict[str, Any] = {"t": "icon", "v": self.icon_version}
            try:
                # Keep the final favicon usable after the local server shuts down.
                encoded = base64.b64encode(Path(icon).read_bytes()).decode("ascii")
                message["url"] = f"data:{ICON_TYPES[Path(icon).suffix.lower()]};base64,{encoded}"
            except OSError:
                report_ignored("browser terminal: read icon")
            self.broadcast(message)
        colors = request.get("colors")
        if isinstance(colors, dict):
            self.colors = {key: value for key, value in colors.items() if key in ("background", "foreground")}
            self.broadcast({"t": "colors", "colors": self.colors})
        if request.get("foreground") is True:
            self.broadcast({"t": "front"})
            if self.window:
                try:
                    bring_to_front(self.window)
                except Exception:
                    report_ignored("browser terminal: foreground request")
        if request.get("input") is True:
            # The program waits for input: the page shows it, and comes to the front if wanted.
            self.broadcast({"t": "input"})
            if self.front_on_input and self.window:
                try:
                    bring_to_front(self.window)
                except Exception:
                    report_ignored("browser terminal: bring the page to the front for input")
        notify = request.get("notify")
        if isinstance(notify, str) and notify:
            # The page shows it if notifications are on and nobody is looking at it.
            self.broadcast({"t": "notify", "text": notify[:300], "failed": bool(request.get("failed"))})


# --- Private helpers ---


def _vscode() -> Optional[str]:
    """VS Code (or a fork) found through the "code" command, as its .exe (no cmd.exe parsing of paths)."""
    import shutil

    found = shutil.which("code")
    if not found:
        return None
    if found.lower().endswith((".cmd", ".bat")):
        folder = Path(found).resolve().parent.parent
        for name in VSCODE_EXECUTABLES:
            if (folder / name).is_file():
                return str(folder / name)
        return None
    return found
