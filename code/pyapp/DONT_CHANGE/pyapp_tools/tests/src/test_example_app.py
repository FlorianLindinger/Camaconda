"""The example app every new project starts with (code/main.py): it builds and its buttons work.

The template's own copy in DONT_CHANGE/data/project_files runs, so the test also passes inside an
app whose code/main.py is its own.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from project_location import CODE, DONT_CHANGE

EXAMPLE = DONT_CHANGE / "data" / "project_files" / "code"

# Runs in a fresh interpreter in a folder with the example's main.py and pyapp_api.py; the code
# folder comes after it on sys.path, for the launcher package. The pyapp_api calls behind
# the buttons are replaced (they would show notifications and dialogs), the window never appears
# (withdrawn before Tk draws it), and instead of waiting for the user, mainloop presses every
# button, Crash last. Prints one JSON line.
RUNNER = r"""
import json, sys, threading
sys.path[:0] = sys.argv[1:]
try:
    import tkinter as tk
    from tkinter import ttk
    tk.Tk().destroy()
except Exception as error:
    print(json.dumps({"skip": f"no usable Tk: {error}"}))
    raise SystemExit(0)
import pyapp_api
pyapp_api.open_user_state = lambda: None
calls = []

def record(name):
    on_main = threading.current_thread() is threading.main_thread()
    calls.append(name if on_main else name + " (background)")

for name in ("notify", "minimize_to_tray", "ask_yes_no", "message_box"):
    setattr(pyapp_api, name, lambda *args, _name=name, **kwargs: record(_name))
pyapp_api.open_settings = lambda: record("open_settings") or True
result = {"buttons": [], "calls": calls}

def widgets(widget):
    yield widget
    for child in widget.winfo_children():
        yield from widgets(child)

def press_every_button(root, n=0):
    root.withdraw()
    buttons = [w for w in widgets(root) if isinstance(w, ttk.Button)]
    result["buttons"] = [str(b.cget("text")) for b in buttons]
    for button in sorted(buttons, key=lambda b: str(b.cget("text")) == "Crash"):
        button.invoke()

tk.Tk.mainloop = press_every_button
import main
try:
    main.main()
except RuntimeError as error:
    result["error"] = str(error)
for thread in threading.enumerate():
    if thread is not threading.current_thread():
        thread.join(5)
print(json.dumps(result))
"""


class ExampleAppTests(unittest.TestCase):
    def test_the_example_window_builds_and_every_button_works(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ("main.py", "pyapp_api.py"):
                shutil.copyfile(EXAMPLE / name, Path(folder) / name)
            # Test subprocesses execute fixed fixture/helper code using the local interpreter.
            process = subprocess.run(  # noqa: S603
                [sys.executable, "-c", RUNNER, folder, str(CODE)],
                cwd=folder,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
        self.assertEqual(process.returncode, 0, process.stderr)
        result = json.loads(process.stdout.strip().splitlines()[-1])
        if "skip" in result:
            self.skipTest(result["skip"])
        self.assertEqual(
            result["buttons"],
            ["Open Settings", "Send a notification", "Minimize to tray", "Ask a question", "Show a message", "Crash"],
        )
        # The notification goes to a worker thread: its first call can take a second (see notify()).
        self.assertEqual(
            sorted(result["calls"]),
            sorted(["open_settings", "notify (background)", "minimize_to_tray", "ask_yes_no", "message_box"]),
        )
        # Crash closes the window, then raises outside the Tkinter callback, so the launcher sees it.
        self.assertEqual(result.get("error"), "Deliberate crash from the example app")


if __name__ == "__main__":
    unittest.main()
