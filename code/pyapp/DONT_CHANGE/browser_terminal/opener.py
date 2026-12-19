"""Bind the page's port and open the page in the browser; cheap to import.

A program can call these before it imports the host (host.py and the modules it loads take a
while), so the browser starts in the meantime; run(config, command, listener) then serves the page
on that socket. Connections that arrive before the server runs wait in the socket's queue.
Standard library only, Python 3.8+.
"""

from __future__ import annotations

import os
import socket
from typing import Tuple

# Connections that wait until the server accepts them. A page opens about ten at once, and Windows
# refuses what does not fit: a refused script leaves the page blank.
REQUEST_QUEUE_SIZE = 128


def listen(port: int) -> socket.socket:
    """A listening socket on 127.0.0.1: on port, else the next free of the following 20, else any free port.

    A fixed port keeps a bookmarked address valid; a second instance of the same program then
    gets the next one.
    """
    candidates = list(range(port, min(port + 21, 65536))) if port else []
    for candidate in [*candidates, 0]:
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            listener.bind(("127.0.0.1", candidate))
        except OSError:  # in use
            listener.close()
            continue
        listener.listen(REQUEST_QUEUE_SIZE)
        return listener
    raise OSError("No free port on 127.0.0.1")


def open_browser(url: str, hidden_env_prefixes: Tuple[str, ...] = ()) -> None:
    """Open the page in a new tab of the default browser.

    A browser that was not running yet outlives this run and keeps the environment it was started
    with: variables starting with hidden_env_prefixes are left out of it.
    """
    hidden = tuple(prefix.upper() for prefix in hidden_env_prefixes)
    removed = {key: value for key, value in os.environ.items() if hidden and key.upper().startswith(hidden)}
    # The browser starts through the Windows shell, which takes no environment of its own; the
    # variables leave this process's environment for that moment (the command's environment was
    # copied before, or is copied after this returns).
    for key in removed:
        del os.environ[key]
    try:
        opened = _open_url(url)
    finally:
        os.environ.update(removed)
    if not opened:
        raise RuntimeError("No browser found to open the terminal page.")


# --- Private helpers ---


def _open_url(url: str) -> bool:
    # webbrowser.open tries "windows-default" (os.startfile) first unless BROWSER is set, but its
    # import and its search for other browsers on PATH take a few hundred milliseconds.
    if os.name == "nt" and not os.environ.get("BROWSER"):
        try:
            os.startfile(url)  # noqa: S606 - the page's own http:// address, opened by the shell
            return True
        except OSError:
            pass  # e.g. no default browser: let webbrowser try the others
    import webbrowser

    return webbrowser.open(url, new=2)  # 2: a new tab
