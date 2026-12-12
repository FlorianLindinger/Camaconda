"""Run the browser terminal page's own tests with Node.js; a missing Node.js is a failure here.

    test_browser_page.bat

The regression tests run the same file but skip it without Node.js, so a full check would pass
without ever testing the page. Install Node.js (https://nodejs.org) to run it.
"""

from __future__ import annotations

import shutil
import subprocess

import _ui
from _paths import DONT_CHANGE_DIR

TESTS = DONT_CHANGE_DIR / "browser_terminal" / "tests" / "test_web.cjs"


def main() -> int:
    _ui.heading("Browser page tests")
    node = shutil.which("node")
    if not node:
        _ui.error("Node.js is not installed, so the browser page was not tested. Install it from https://nodejs.org.")
        return 1
    _ui.fields([("Node.js", node), ("Tests", TESTS)])
    # Node's own test runner on the page's fixed test file.
    code = subprocess.run([node, "--test", str(TESTS)], stdin=subprocess.DEVNULL, check=False).returncode  # noqa: S603
    _ui.blank_line()
    if code:
        _ui.error("The browser page tests failed.")
        return 1
    _ui.success("The browser page tests passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(_ui.run(main))
