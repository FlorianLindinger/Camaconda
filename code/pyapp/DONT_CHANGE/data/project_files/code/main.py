"""A small Tkinter app that demonstrates pyapp_api.

Replace this file with your app. Run it from the Setup shortcut or with python main.py.
"""

import threading
import tkinter as tk
from tkinter import ttk

import pyapp_api


def notify_in_background() -> None:
    """Send a notification without freezing the window: the first one can take a second."""
    threading.Thread(
        target=pyapp_api.notify, args=("Title", "Notification"), daemon=True
    ).start()


def main() -> None:
    """Show a window with one button per pyapp_api example."""
    root = tk.Tk()  # The launcher sets the window title and icon.
    root.minsize(300, 0)
    try:
        state = pyapp_api.open_user_state()
    except pyapp_api.UserStateCancelled:
        root.destroy()
        return
    if state is not None and isinstance(geometry := state.values.get("geometry"), str):
        try:
            root.geometry(geometry)
        except tk.TclError:
            state.backup()

    def close() -> None:
        if state is not None:
            state.values["geometry"] = root.geometry()
            state.save()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", close)
    crash_requested = False

    def crash() -> None:
        nonlocal crash_requested
        crash_requested = True
        root.destroy()

    def open_settings() -> None:
        if not pyapp_api.open_settings():
            pyapp_api.message_box("The editable settings file could not be opened.")

    frame = ttk.Frame(root, padding=6)
    frame.pack(fill="both", expand=True)
    for text, command in (
        ("Open Settings", open_settings),
        ("Send a notification", notify_in_background),
        ("Minimize to tray", pyapp_api.minimize_to_tray),
        ("Ask a question", lambda: pyapp_api.ask_yes_no("Example question")),
        ("Show a message", lambda: pyapp_api.message_box("Example message")),
        ("Crash", crash),
    ):
        ttk.Button(frame, text=text, command=command).pack(fill="x", pady=1)

    root.mainloop()
    if crash_requested:
        # Raise outside the Tkinter callback so the launcher sees the failure.
        raise RuntimeError("Deliberate crash from the example app")


if __name__ == "__main__":
    main()
