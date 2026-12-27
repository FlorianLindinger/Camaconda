# Toolkit changelog

What changed for apps that use the toolkit. The versions are those of the launcher, which contains it: `update-launcher`
updates both. Renamed and removed parts come first, with what to write instead.

## unreleased

- New: `SidebarWindow(recent_settings=5, important_settings=["gain"])` shows copies of settings on top of the sidebar.
  Your own `ValueWidget` needs a `make_copy` for it. `on_copy` can mark the copies, and `ImportantSettings.leave_out` hides
  those that your app shows elsewhere.
- New: `SafeFiles` and `unique_path` in `files.py`, `FreezeRecorder` in `freeze_recorder.py`.
- **Windows open faster**, by about 0.4 s in Camaconda: the sidebar no longer opens as a window of its own for a moment,
  its button is drawn instead of the character ☰, and widgets are styled again only after a change of the colors.
  `Sidebar(button_label=...)` still takes a text. Tip: avoid other special characters such as 📌 on widgets that are there
  from the start. The first one makes Windows load its replacement fonts, which takes about 0.3 s.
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
