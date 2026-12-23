"""The browser terminal host: run a command in a Windows pseudoconsole and show it in a browser.

Usually started through the package (python <folder of this package> [options] -- <command>, see
README.md); run(config, command) is the same from Python. It
  * creates a pseudoconsole (ConPTY, Windows 10 1809+) and starts the command in it, so the
    command sees a real console: input(), Ctrl+C, colors, titles and cursor movement work as in
    the classic console, and console tools (GetConsoleWindow, AttachConsole) keep working;
  * serves the page in web/ (xterm.js, bundled, so it works offline) from 127.0.0.1, behind a
    secret key in the address, and streams the console over a WebSocket. Host name, port and key
    can be fixed (config "host_name", "port", "key"), so the address can be bookmarked;
  * opens the page in a new tab of the default browser and brings that browser to the front.

By default, closing the page ends the command after a short grace period (so reloads do not).
confirm_on_close can request a browser prompt or keep the command running without a page.
When the command ends, the page closes itself.

Window icon and color changes cannot pass through a pseudoconsole: processes in the console ask
for them through a JSON-lines file instead (see ui.py). Standard library only, Python 3.8+, and
nothing outside this folder, so the folder can be copied into other projects.

This module holds the settings and the run itself; pseudoconsole.py the Windows side,
web_server.py the page and its WebSocket, terminal_session.py the session between them.
"""

from __future__ import annotations

import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Set

# Imported as a package (python -m, an embedding program) or the folder run as a script (__main__.py).
# Type checkers see only the package imports: both branches bind the same classes.
if TYPE_CHECKING:
    from . import terminal_session, ui
    from .opener import open_browser
    from .pseudoconsole import MB_ICONERROR, PseudoConsole, kernel32, user32
    from .terminal_session import OPENABLE, Session
    from .web_server import make_handler, start_server
else:
    try:
        from . import terminal_session, ui
        from .opener import open_browser
        from .pseudoconsole import MB_ICONERROR, PseudoConsole, kernel32, user32
        from .terminal_session import OPENABLE, Session
        from .web_server import make_handler, start_server
    except ImportError:
        import terminal_session
        import ui
        from opener import open_browser
        from pseudoconsole import MB_ICONERROR, PseudoConsole, kernel32, user32
        from terminal_session import OPENABLE, Session
        from web_server import make_handler, start_server

# The built-in value and type of every setting in settings.py. A setting missing there, or of
# another type (a typo, text instead of a number), falls back to this; the shipped settings.py
# has exactly these values (tests/test_host.py checks it).
SETTING_DEFAULTS: Dict[str, Any] = {
    "FONT_FAMILY": '"Cascadia Mono", Consolas, "Courier New", monospace',
    "FONT_SIZE": 15,
    "CURSOR_STYLE": "block",
    "CURSOR_BLINK": True,
    "COLORS": {},
    "MIN_FONT_SIZE": 6,
    "MAX_FONT_SIZE": 72,
    "ZOOM_STEP_PERCENT": 15,
    "PINCH_ZOOM_SPEED": 1.0,
    "SCROLL_LINES": 5,
    "FAST_SCROLL_FACTOR": 5,
    "SCROLLBACK_LINES": 9001,
    "WRAP_OUTPUT": True,
    "BUTTONS": [
        "search",
        "wrap",
        "save",
        "clear",
        "settings",
        "logs",
        "crash_logs",
        "code",
        "info",
        "view",
        "bookmark",
    ],
    "HIGHLIGHT_NEW_OUTPUT": True,
    "FOLLOW_NEW_OUTPUT": True,
    "FRONT_ON_INPUT": False,
    "NOTIFY_EVERY_MIN_SECONDS": 1.0,
    "SHOW_RESOURCES": False,
    "RESOURCES_EVERY_SECONDS": 2.0,
    "FOCUS_OPENED_WINDOWS": True,
    "FOCUS_WAIT_SECONDS": 10.0,
}
CURSOR_STYLES = ("block", "underline", "bar")


def load_settings(module: Any = None) -> Dict[str, Any]:
    """settings.py's values (or module's), each checked against its built-in default (see SETTING_DEFAULTS)."""
    if module is None:
        try:
            try:
                from . import settings as module
            except ImportError:
                import settings as module  # the folder run as a script
        except Exception:  # a syntax error in the file the user edits must not stop the terminal
            report_ignored("browser terminal: settings.py could not be loaded; using the built-in settings")
            module = None
    values: Dict[str, Any] = {}
    for name, default in SETTING_DEFAULTS.items():
        value = getattr(module, name, default)
        if isinstance(default, bool):
            ok = isinstance(value, bool)
        elif isinstance(default, (int, float)):
            ok = isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0
        else:
            ok = isinstance(value, type(default))
        values[name] = value if ok else default
    if values["CURSOR_STYLE"] not in CURSOR_STYLES:
        values["CURSOR_STYLE"] = SETTING_DEFAULTS["CURSOR_STYLE"]
    if values["MIN_FONT_SIZE"] > values["MAX_FONT_SIZE"]:
        values["MIN_FONT_SIZE"], values["MAX_FONT_SIZE"] = (
            SETTING_DEFAULTS["MIN_FONT_SIZE"],
            SETTING_DEFAULTS["MAX_FONT_SIZE"],
        )
    return values


# Size of the pseudoconsole if a connected page does not report its own within FIRST_SIZE_SECONDS
# (the classic console's default). Normally the command starts at the page's size: output printed
# at another size is partly overwritten when the pseudoconsole is resized to the page, because
# it repaints its screen then.
INITIAL_COLUMNS, INITIAL_ROWS = 120, 30
FIRST_SIZE_SECONDS = 5
# The browser must connect within this time, or the program is ended (nobody could see it).
CONNECT_TIMEOUT_SECONDS = 60
# A page that disconnects gets this long to come back (a reload) before the program is ended.
RECONNECT_GRACE_SECONDS = 5
# A pseudoconsole's processes get a CTRL_CLOSE_EVENT when it closes, and Windows ends them about
# 5 s later; the host waits a little longer than that for the command to end.
CLOSE_WAIT_SECONDS = 10


# Called inside an except block for an error the host ignores on purpose (cosmetic steps); an
# embedding program can replace it before run(), e.g. to write its own log.
report_ignored: Callable[[str], None] = terminal_session.report_ignored


# ---------------------------------------------------------------- browser


# ---------------------------------------------------------------- main


def complete_config(config: Dict[str, Any], command: List[str]) -> Dict[str, Any]:
    """The configuration with every missing setting filled in. All settings are optional:

    title             page title until the command sets its own (default: the command's name)
    confirm_on_close  "close" (default), "prompt" (browser leave-page dialog), or "hide"
                      (keep running when no tabs are connected; reopen the address to reconnect)
    cwd               working folder of the command (default: the current one)
    icon              .ico or .png file shown as the page's icon
    theme, font       xterm.js theme (default: the classic console's palette) and {"family", "size"}
    scroll            lines per mouse wheel step, as a multiple of the browser's (default 5; Alt+wheel: 5x more)
    start_link        a link that starts the program (e.g. "my-tool://start"), offered by the page's
                      bookmark hint; the program that registers it fills it in (default: none)
    host_name         name in the address (default 127.0.0.1); a name ending in .localhost, e.g.
                      "my-tool.localhost", reaches this PC in Edge, Chrome and Firefox
    port              port to try first (default: any free one); when it is taken, the next free
                      one of the following 20, else any
    key               secret part of the address (default: a new random one per run); fix it, with
                      host_name and port, to make the address stable enough for a bookmark
    state_dir         folder for the files below (default: a new temporary folder)
    ui_file           the file of icon/color requests (ui.py); its path is in the variable ui_env_var
    window_file       where the handle of the browser window is written once it is found
    ui_env_var        name of that variable (default ui.ENV_VAR)
    hidden_env_prefixes   variables with these prefixes are not passed on to the browser
    ready_env_var     start the command at once, while the browser opens (default "": once the page
                      reported its size); the command gets the path of a file in this variable
                      and must write nothing until that file exists, i.e. the console has the page's size
    options           the page's behavior (zoom, scrollback, cursor, the gear menu's defaults);
                      default: from settings.py, which also gives theme, font and scroll their defaults
    wrap_output       initial live Wrap lines preference (default: settings.py WRAP_OUTPUT);
                      off uses a horizontally scrollable 1,000-column terminal
    info              [label, text] pairs the page's info panel lists (default: the command line
                      and the working folder); the start and end times are added to them
    code_file, settings_file, log_path, crash_log_path
                      a file or folder that a button of the page opens: a file in VS Code or
                      Notepad, a folder in Explorer (default: none, and no button)
    """
    config = dict(config)
    config.setdefault("confirm_on_close", "close")
    if config["confirm_on_close"] not in ("close", "prompt", "hide"):
        raise ValueError('confirm_on_close must be "close", "prompt" or "hide" for the browser terminal')
    if not config.get("state_dir"):
        import tempfile

        config["state_dir"] = tempfile.mkdtemp(prefix="browser-terminal-")
    state = Path(config["state_dir"])
    config.setdefault("title", Path(command[0]).stem if command else "Terminal")
    # Shown as the page's first title, until find_window() has found the browser window by it.
    config.setdefault("marker", f"{config['title']} [{secrets.token_hex(5)}]")
    config.setdefault("ui_file", str(state / "browser-ui.jsonl"))
    config.setdefault("window_file", str(state / "browser-window.json"))
    config.setdefault("ui_env_var", ui.ENV_VAR)
    config.setdefault("hidden_env_prefixes", [])
    config.setdefault("ready_env_var", "")
    config.setdefault("icon", "")
    config.setdefault("host_name", "127.0.0.1")
    config.setdefault("port", 0)
    if not config.get("key"):
        config["key"] = secrets.token_urlsafe(24)
    chosen = load_settings()
    config.setdefault("wrap_output", chosen["WRAP_OUTPUT"])
    config.setdefault("prefix_controls", False)
    config.setdefault("buttons", chosen["BUTTONS"])
    allowed_buttons = SETTING_DEFAULTS["BUTTONS"]
    if not isinstance(config["buttons"], list) or any(name not in allowed_buttons for name in config["buttons"]):
        raise ValueError("buttons must be a list of supported toolbar button names")
    config["theme"] = {**ui.DEFAULT_THEME, **chosen["COLORS"], **(config.get("theme") or {})}
    font = {"family": chosen["FONT_FAMILY"], "size": chosen["FONT_SIZE"]}
    config["font"] = {**font, **(config.get("font") or {})}
    config.setdefault("windowsBuild", sys.getwindowsversion().build)
    config.setdefault("scroll", chosen["SCROLL_LINES"])
    # The rest of settings.py, for the page.
    config.setdefault(
        "options",
        {
            "cursorStyle": chosen["CURSOR_STYLE"],
            "cursorBlink": chosen["CURSOR_BLINK"],
            "minFont": chosen["MIN_FONT_SIZE"],
            "maxFont": chosen["MAX_FONT_SIZE"],
            "zoomStep": 1 + chosen["ZOOM_STEP_PERCENT"] / 100,
            "pinchSpeed": chosen["PINCH_ZOOM_SPEED"],
            "fastScroll": chosen["FAST_SCROLL_FACTOR"],
            "scrollback": int(chosen["SCROLLBACK_LINES"]),
            "highlight": chosen["HIGHLIGHT_NEW_OUTPUT"],
            "follow": chosen["FOLLOW_NEW_OUTPUT"],
            "frontOnInput": chosen["FRONT_ON_INPUT"],
            "notifyEveryMs": int(chosen["NOTIFY_EVERY_MIN_SECONDS"] * 1000),
            "resources": chosen["SHOW_RESOURCES"],
        },
    )
    wait = float(chosen["FOCUS_WAIT_SECONDS"]) if chosen["FOCUS_OPENED_WINDOWS"] else 0.0
    terminal_session.FOCUS_WAIT_SECONDS = wait
    terminal_session.RESOURCES_EVERY_SECONDS = max(0.5, float(chosen["RESOURCES_EVERY_SECONDS"]))
    config.setdefault("start_link", "")
    for key in OPENABLE.values():
        config[key] = str(config.get(key) or "")
    info = config.get("info") or [
        ["Command", subprocess.list2cmdline(command)],
        ["Working folder", str(Path(config.get("cwd") or Path.cwd()).absolute())],
    ]
    config["info"] = [[str(label), str(text)] for label, text in info]
    return config


def run(
    config: Dict[str, Any],
    command: List[str],
    listener: Optional[socket.socket] = None,
    *,
    child_env: Optional[Dict[str, str]] = None,
) -> int:
    """Run command in a pseudoconsole shown in the browser; returns its exit code.

    listener: a socket from opener.listen() whose page the caller has already opened in the
    browser, with the host_name and key that config holds; the page is then not opened again.
    """
    # The other modules report through terminal_session, so an embedding program's hook reaches them.
    terminal_session.report_ignored = report_ignored
    config = complete_config(config, command)
    ui_file = Path(config["ui_file"])
    env = dict(os.environ if child_env is None else child_env)
    env[config["ui_env_var"]] = str(ui_file)
    session = Session(config)
    hosts: Set[str] = set()
    server = start_server(int(config["port"]), make_handler(session, config["key"], hosts), listener)
    port = server.server_address[1]
    hosts.update({f"{config['host_name']}:{port}", f"127.0.0.1:{port}"})
    threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Thread(target=session.follow_ui_requests, args=(ui_file,), daemon=True).start()
    early: Optional[PseudoConsole] = None
    ready_file = Path(config["state_dir"]) / "console-ready"
    if config["ready_env_var"]:
        # The command starts now, while the browser opens, and waits for ready_file before it
        # writes anything; the pseudoconsole gets the page's size before that file appears.
        env[config["ready_env_var"]] = str(ready_file)
        early = PseudoConsole(command, env, INITIAL_COLUMNS, INITIAL_ROWS, config.get("cwd"))
        threading.Thread(target=session.pump_output, args=(early,), daemon=True).start()
    if listener is None:
        open_browser(f"http://{config['host_name']}:{port}/{config['key']}/", tuple(config["hidden_env_prefixes"]))
    # The command starts at the page's size (see INITIAL_COLUMNS).
    started = time.monotonic()
    connected_at = 0.0
    while not session.size_known.wait(0.1):
        if session.ever_connected.is_set():
            connected_at = connected_at or time.monotonic()
            if time.monotonic() - connected_at > FIRST_SIZE_SECONDS:
                break
        elif time.monotonic() - started > CONNECT_TIMEOUT_SECONDS:
            if early is not None:
                _end_unseen(early)
            server.shutdown()
            user32.MessageBoxW(
                None,
                "The browser did not open the terminal page in time, so the program was not started.",
                config["title"],
                MB_ICONERROR,
            )
            return 1
    columns, rows = session.first_size or (INITIAL_COLUMNS, INITIAL_ROWS)
    if early is None:
        console = PseudoConsole(command, env, columns, rows, config.get("cwd"))
    else:
        console = early
        console.resize(columns, rows)
        ready_file.write_bytes(b"")
    session.console = console
    session.started_at = int(time.time() * 1000)
    session.broadcast({"t": "started", "at": session.started_at})
    if early is None:
        threading.Thread(target=session.pump_output, args=(console,), daemon=True).start()
    threading.Thread(target=session.report_resources, args=(console.pid,), daemon=True).start()
    code: Optional[int] = None
    while code is None:
        code = console.wait(0.25)
        if code is not None:
            break
        with session.lock:
            connected = bool(session.clients)
            last_disconnect = session.last_disconnect
        if (
            config["confirm_on_close"] != "hide"
            and not connected
            and time.monotonic() - last_disconnect > RECONNECT_GRACE_SECONDS
        ):
            # The window was closed: end the program like a closed console window does.
            _end_unseen(console)
            return 1
    # The command ended. Closing the pseudoconsole flushes its last output; then the pages hear about it.
    session.exit_code = code
    session.ended_at = int(time.time() * 1000)
    console.close()
    session.output_done.wait(5)
    session.read_ui_requests(ui_file)
    session.broadcast({"t": "exit", "code": code, "at": session.ended_at})
    _close_pages(session)
    server.shutdown()
    return code


def _end_unseen(console: PseudoConsole) -> None:
    """End a program nobody can see: close its console and wait for its processes to react."""
    console.close()
    if console.wait(CLOSE_WAIT_SECONDS) is None:
        kernel32.TerminateProcess(console.process, 1)


def _close_pages(session: Session) -> None:
    """Give the pages a moment to close their tabs themselves (window.close()) before the server stops."""
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        with session.lock:
            if not session.clients:
                return
        time.sleep(0.05)


def main(argv: Optional[List[str]] = None, listener: Optional[socket.socket] = None) -> int:
    """Command line: [--config FILE] [--title TEXT] [--cwd DIR] [--host-name NAME] [--port N] [--key TEXT] [-- COMMAND ...].

    listener: an already opened page's socket, passed on to run().
    """
    import argparse

    arguments = list(sys.argv[1:] if argv is None else argv)
    command: List[str] = []
    if "--" in arguments:
        index = arguments.index("--")
        arguments, command = arguments[:index], arguments[index + 1 :]
    parser = argparse.ArgumentParser(
        prog="browser_terminal",
        description="Run a console program in a terminal in the browser (default: the command prompt).",
        epilog="Example: python browser_terminal --title Python -- python -i",
    )
    parser.add_argument("--config", help="JSON file with settings (see complete_config in host.py)")
    parser.add_argument("--title", help="page title until the program sets its own")
    parser.add_argument("--cwd", help="working folder of the program")
    parser.add_argument("--host-name", help='name in the address, e.g. "my-tool.localhost" (default 127.0.0.1)')
    parser.add_argument("--port", type=int, help="port to use if free (default: any free port)")
    parser.add_argument("--key", help="secret part of the address (default: a new random one)")
    options = parser.parse_args(arguments)
    config: Dict[str, Any] = {}
    if options.config:
        config = json.loads(Path(options.config).read_text(encoding="utf-8"))
    for key in ("title", "cwd", "host_name", "port", "key"):
        if getattr(options, key):
            config[key] = getattr(options, key)
    command = command or [os.environ.get("COMSPEC", "cmd.exe")]
    try:
        return run(config, command, listener)
    except Exception:
        traceback.print_exc()
        user32.MessageBoxW(
            None,
            "The browser terminal failed:\n\n" + traceback.format_exc(limit=3),
            config.get("title") or "Browser terminal",
            MB_ICONERROR,
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
