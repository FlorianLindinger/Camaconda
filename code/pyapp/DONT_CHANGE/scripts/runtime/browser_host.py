"""Run the browser terminal (DONT_CHANGE/browser_terminal) for the launcher.

Usage: python -I -S -X utf8 browser_host.py --config <file> -- <command> [arguments]

The browser_terminal package is self-contained so it can be copied into other projects; this
wrapper connects it to the launcher: errors it ignores go to the launcher's diagnostics log.
"""

from __future__ import annotations

import json
import socket
import sys
import threading
from pathlib import Path
from typing import List, Optional

# Last, so app modules named like standard-library modules (code/random.py, ...) cannot shadow them.
sys.path.append(str(Path(__file__).resolve().parents[4]))
from pyapp.DONT_CHANGE.browser_terminal import opener

# Before the browser thread below: pyapp_settings reads PYAPP_* variables while it is imported,
# and opener.open_browser hides them from this process while the browser starts.
from pyapp.DONT_CHANGE.scripts.diagnostics import note_ignored


class EarlyPage:
    """The page's port, bound now, and the browser opening it while the host's modules load."""

    def __init__(self, arguments: List[str]) -> None:
        options = arguments[: arguments.index("--")] if "--" in arguments else arguments
        config = json.loads(Path(options[options.index("--config") + 1]).read_text(encoding="utf-8"))
        if not config.get("key") or not config.get("host_name"):
            raise ValueError("no fixed address in the browser terminal settings")
        self.listener = opener.listen(int(config.get("port") or 0))
        self.url = f"http://{config['host_name']}:{self.listener.getsockname()[1]}/{config['key']}/"
        self.hidden = tuple(config.get("hidden_env_prefixes") or ())
        self.opened = False
        self.thread = threading.Thread(target=self._open, daemon=True)
        self.thread.start()

    def _open(self) -> None:
        try:
            opener.open_browser(self.url, self.hidden)
            self.opened = True
        except Exception:
            note_ignored("browser terminal: open the page before the host is loaded")

    def result(self) -> Optional[socket.socket]:
        """The listening socket once the browser opened the page, else None (the host then tries itself)."""
        # Also before the host copies the environment, which open_browser changes for a moment.
        self.thread.join()
        if self.opened:
            return self.listener
        self.listener.close()
        return None


def open_page_early(arguments: List[str]) -> Optional[EarlyPage]:
    """Start opening the page before the host's imports; None if that is not possible."""
    try:
        return EarlyPage(arguments)
    except Exception:
        note_ignored("browser terminal: bind the page's port before the host is loaded")
        return None


if __name__ == "__main__":
    early = open_page_early(sys.argv[1:])
    from pyapp.DONT_CHANGE.browser_terminal import host

    host.report_ignored = note_ignored
    sys.exit(host.main(listener=early.result() if early else None))
