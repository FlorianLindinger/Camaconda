# Toolkit changelog

What changed for apps that use the toolkit. The versions are those of the launcher, which contains it: `update-launcher`
updates both. Renamed and removed parts come first, with what to write instead.

## unreleased

## 2.6.0 - 2026-12-30

- **Fixed: an app with background threads could freeze**, very rarely, when Python freed closed windows or menus in one of
  them. `LoopThread` and `run_once` now let Python do this only in the GUI thread. If you start threads in another way, call
  the new `collect_garbage_in_gui_thread` in `threads.py` first.
- **Sidebar sections slide open and closed** when you click them, and `animations_enabled` in `base.py` tells whether
  Windows allows animations. Without them, sections open at once.
- **Lists fade in** on Windows. With Qt's own animation, an empty list showed for a moment, so that lists seemed to open
  twice. Without animations in Windows, they open at once.
- New: `PopupComboBox` in `choices.py`. Use it instead of `QComboBox` in your own widgets for the same fade. It also
  ignores the mouse wheel, so scrolling past it never changes the choice.
- `SourceDropdown.refresh_if_open` leaves an open list alone when its entries are the same, and shows new ones without
  dropping down a second time. It calls `list_function` only once.
- New: `SourceDropdown(..., in_background=True)` calls a slow `list_function` in its own thread, so the window keeps
  responding. The function must not use widgets then.

## 2.5.0 - 2026-12-29

- `check_window` no longer reports a text as cut off by chance if it changed right before the check, for example a live
  value.

## 2.4.0 - 2026-12-28

- New: `SidebarWindow(recent_settings=5, important_settings=["gain"])` shows copies of settings on top of the sidebar.
  Your own `ValueWidget` needs a `make_copy` for it. `on_copy` can mark the copies, and `ImportantSettings.leave_out` hides
  those that your app shows elsewhere.
- New: `SafeFiles` and `unique_path` in `files.py`, `FreezeRecorder` in `freeze_recorder.py`.
- `FreezeRecorder` sets the window titles again after a freeze, because Windows can leave "(Not Responding)" in them.
- New: [ready-made tests for your window](README.md#test-your-window) in `testing.py`. `check_window` finds tabs that fail
  to open, icons that disappear in the dark theme, texts that are cut off, settings that are not saved and more.
- **Windows open faster**, by about 0.4 s in Camaconda: the sidebar no longer opens as a window of its own for a moment,
  its button is drawn instead of the character ☰, and widgets are styled again only after a change of the colors.
  `Sidebar(button_label=...)` still takes a text. Tip: avoid other special characters such as 📌 on widgets that are there
  from the start. The first one makes Windows load its replacement fonts, which takes about 0.3 s.
- **A failing setting no longer costs the others their values.** If an `on_change` failed at the start, for example because
  a device was off, all later settings were reset. Now the error is logged with its traceback, and the rest is restored.
  A value that cannot be saved is skipped in the same way, and closing always stops the threads.
- **New warning at the start** if two settings, splitters or widgets with their own saved state have the same object name.
  Only the value of one of them is saved. Give each its own name with `setObjectName`.
- A window that is closed immediately after it was made no longer replaces the saved settings with the defaults.
- `ImageWindow` accepts `recent_settings` and `important_settings` too.
- Lists and tables no longer stop the change between light and dark with PySide6 6.6 (Python 3.8).
- `Sidebar.set_unsearched` accepts several sections.

## 2.3.0 - 2026-12-26

**First version**, made from the widgets of [Camaconda](https://github.com/FlorianLindinger/Camaconda).
[What it offers](README.md#what-it-offers) lists every part, and the demo shows them.

If your app has a copy of Camaconda's `code/toolkit`, these parts differ:

- `Dropdown`: `on_select_function` is now `on_change`.
- `FilePathSelector`: `on_change` is the first argument. It calls it when the path is complete, not on every key, and can
  also ask for a file to save or a folder (`mode`).
- `DockArea` and `DockWorkspace` show thin lines between panels that are beside or above each other.
- New: `SidebarWindow.bottom_widget`, `run_once` for a slow task, `TextField`, `DockWorkspace.add_tab`, whose `area` starts a tab beside the others.
- `LoopThread` calls every `on_output` function in the GUI thread. Before, one that was not a method of a widget ran in
  the background thread and could crash the app.
- `SidebarWindow` follows a change between light and dark while the app runs, as `ImageWindow` did.
  Checked boxes stay visible too, which PySide6 6.12 gets wrong.
- `ButtonsOrMenu` no longer shows its menu button and its buttons together in a narrow window.
- `ColoredProgressBar` accepts any range, and its label is right before the first value and with a fixed color.
- `FloatSelector` steps correctly on Python 3.8 and shortens numbers with a decimal comma correctly.
