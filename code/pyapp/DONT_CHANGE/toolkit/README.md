# Toolkit for PySide6 apps

Optional building blocks for a GUI: a window with a settings sidebar, widgets that remember their values,
dockable tabs, background threads and messages. Copied from
[Camaconda](https://github.com/FlorianLindinger/Camaconda), which uses them.

<img src="https://raw.githubusercontent.com/FlorianLindinger/PyApp-Template/media/toolkit.png" width="820" alt="An example window: a level bar at the top, a searchable sidebar with number fields, a slider, a list and foldable sections, messages below it, and three tabs beside it.">

Everything here except the plot comes from the toolkit.

- An app that does not import the toolkit is not affected by it and needs no extra packages.
- It needs `PySide6` and `numpy` and runs on Python 3.8 and newer, as far as PySide6 supports your Python. On
  Python 3.8 you get PySide6 6.6, the last one for it. The launcher itself never loads the toolkit.
- `update-launcher` replaces this folder: never edit it in an app. See [Change a widget](#change-a-widget).
- It is new: names can still change in a minor version. Its [changelog](CHANGELOG.md) says what to write instead.

## What it offers

**See it running:** the demo shows every widget and dialog, and its *Code* tab shows the code of each example to copy.
Once `PySide6` and `numpy` are installed in the app, start it in PowerShell in the `code` folder:

```powershell
.\pyapp\generated\.venv\Scripts\python.exe pyapp\DONT_CHANGE\toolkit\demo.py
```

The *Run* button of your editor works too, with any Python that has both packages.

Look here before you write a widget, a dialog or a thread. The names are classes and functions; the docstring of each
one explains its parameters, and `demo.py` has an example.

| You need | Use | File |
| --- | --- | --- |
| **Window** | | |
| A main window with a settings sidebar, a title bar, a bottom bar, a banner and messages | `SidebarWindow` | `windows.py` |
| The same with a live image | `ImageWindow` | `image_window.py` |
| Foldable groups of settings; the search above them is built in | `CollapsibleSection`, `Sidebar` | `sidebar.py` |
| Copies of the last used settings on top of the sidebar | `RecentSettings` with `SidebarWindow(recent_settings=5)` | `recent_settings.py` |
| Copies of the settings that the user needs often | `ImportantSettings` with `SidebarWindow(important_settings=["gain"])` | `recent_settings.py` |
| Tabs to move, hide and show again | `DockWorkspace` with `add_tab` | `docks.py` |
| Panels beside each other without tabs | `DockArea` | `layouts.py` |
| A divider that the user can drag | `horizontal_splitter`, `vertical_splitter` | `splitters.py` |
| Widgets that wrap to the next line in a narrow window | `FlowLayout` | `layouts.py` |
| **Settings that remember their value** | | |
| A number, also with a slider (`add_slider`) or +/- buttons (`add_step_buttons`) | `FloatSelector`, `IntSelector` | `number_fields.py` |
| Text | `TextField` | `text_field.py` |
| A file to open or save, or a folder | `FilePathSelector` | `buttons.py` |
| Yes or no | `Checkbox` | `choices.py` |
| One of several choices | `Dropdown`, `RadioButtons` | `choices.py` |
| A choice from a list that changes, e.g. connected devices; `in_background=True` if finding them is slow | `SourceDropdown` | `choices.py` |
| Your own list box; use it instead of `QComboBox` | `PopupComboBox` | `choices.py` |
| A table with one choice per row | `ChoiceRow` below a `ChoiceHeader` | `choices.py` |
| Your own input that is saved like these | `ValueWidget` | `base.py` |
| Whether Windows allows animations, for your own | `animations_enabled` | `base.py` |
| **Other controls and dialogs** | | |
| A button that shows that its action still runs | `Button` | `buttons.py` |
| A compact row of controls that moves what does not fit into a menu | `ScrollingRow`, `ButtonsOrMenu` | `toolbar.py` |
| A setting in a menu | `add_control_to_menu` | `toolbar.py` |
| A level bar with colors, marks and arrows to drag | `ColoredProgressBar` | `level_bar.py` |
| Text that changes often but can be selected and copied | `LiveLabel` | `live_label.py` |
| A dialog to reorder or select items | `edit_item_order`, `complete_order` | `item_order.py` |
| A dialog that runs a test and shows a report to copy | `ReportDialog` | `report_dialog.py` |
| **Background work** | | |
| One slow task, then its result or error | `run_once` | `threads.py` |
| A step that repeats, e.g. reading a device | `LoopThread` | `threads.py` |
| Threads of your own without the rare freeze by Python's cleanup | `collect_garbage_in_gui_thread` | `threads.py` |
| A value shared between threads | `LockedValue`, `WatchedValue` | `utils.py` |
| Heavy work in another process | `prepare_worker_process`, `call_by_name`, `clean_sys_path` | `utils.py` |
| **Files** | | |
| Saving files that are complete or not there at all, without replacing others | `SafeFiles` | `files.py` |
| The next free name for a file written bit by bit | `unique_path` | `files.py` |
| **Messages** | | |
| What the app was doing when its window did not respond | `FreezeRecorder` | `freeze_recorder.py` |
| `logging` messages in the console and below the sidebar | `setup_logging`, `OutputTerminal` | `log.py`, `terminal.py` |
| Less noise from Qt or a chatty library | `hide_harmless_qt_messages`, `suppress_print` | `log.py`, `utils.py` |
| **Tests of your app** | | |
| Ready-made tests of the whole window: tabs, themes, small screens, saved settings | `check_window` | `testing.py` |
| A test that the start does not load slow packages | `check_lazy_imports` | `testing.py` |
| Settings for a test, without a file | `MemoryProfile` | `testing.py` |
| Letting Qt work in a test, for a time or until something happens | `run_events_for`, `run_events_until` | `testing.py` |
| **Saved settings** | | |
| Saving other values, export, import and reset (`window.gui_state`) | `GuiStateStore` | `state_store.py` |

Everything else in the files is a helper of these.

## Good to know

- **Saving:** only widgets with an `objectName` are saved; the others are skipped without a message. Each name needs to be
  unique: if two settings share one, only one value is saved, and the log warns at the start. Restored values call your
  `on_change` functions at the start, so that the app matches the window.
- **"Recently used" and "Important"** list only widgets with an `objectName` in the sidebar. Your own `ValueWidget` needs
  a `make_copy`, see `ColorField` in `demo.py`. After adding settings later, call `window.watch_settings()`.
- **`set()` never calls `on_change`**, unlike the setters of Qt. Use `set_and_trigger()` for that. Fields that you type
  in call it on Enter or when they lose the focus, not on every key.
- **The mouse wheel** scrolls the sidebar and never changes a field in it.
- **Values that do not fit:** numbers are moved into the limits and unknown `Dropdown` choices are ignored, both
  without a message.
- **Light and dark:** the window follows the theme of Windows while it runs. To switch it in the app, see `theme_choice`
  in `demo.py`.
- **Closing the window** waits for the current step of each `LoopThread`, so keep the steps short.
- **Python frees unused objects in the GUI thread** once you use `LoopThread` or `run_once`, from a timer. In a worker
  thread this could freeze the app. For other threads, call `collect_garbage_in_gui_thread` first.
- **`print`:** importing the toolkit replaces it with one that `suppress_print` can silence per thread. Otherwise it
  prints as before.

## Start an app with it

1. Add `PySide6` and `numpy` to `packages` in `code/pyapp/developer_settings.py`.
2. Start with this `code/main.py`:

```python
import math
import sys
import time

import pyapp_api
from pyapp.DONT_CHANGE.toolkit.log import hide_harmless_qt_messages, setup_logging
from pyapp.DONT_CHANGE.toolkit.number_fields import FloatSelector
from pyapp.DONT_CHANGE.toolkit.sidebar import CollapsibleSection
from pyapp.DONT_CHANGE.toolkit.state_store import GuiStateStore
from pyapp.DONT_CHANGE.toolkit.threads import LoopThread
from pyapp.DONT_CHANGE.toolkit.utils import LockedValue
from pyapp.DONT_CHANGE.toolkit.windows import SidebarWindow
from PySide6.QtWidgets import QApplication, QLabel


class StateStore(GuiStateStore):
    APP_NAME = "My App"
    PROFILE_FORMAT = "my-app-settings"


class MainWindow(SidebarWindow):
    state_store_type = StateStore

    def __init__(self) -> None:
        super().__init__(title="My App", open_profile=pyapp_api.open_user_state)
        self.interval_s = LockedValue(0.2)
        self.interval = FloatSelector(
            self.interval_s.set, 0.2, 0.05, 2, label="Interval [s]"
        )
        self.interval.setObjectName("interval")  # only named widgets are saved
        self.sidebar.add(CollapsibleSection("Reading", self.interval))
        self.reading = QLabel("–")
        self.main_widget = self.reading
        self.threads.append(LoopThread(self.read, self.show_reading))

    def read(self) -> float:
        """Runs in its own thread: never touch a widget here."""
        time.sleep(self.interval_s.get())
        return math.sin(time.monotonic())

    def show_reading(self, reading: float) -> None:
        """Runs in the GUI thread."""
        self.reading.setText(f"{reading:+.2f}")


def main() -> int:
    setup_logging()
    hide_harmless_qt_messages()
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
```

Renaming a widget's object name forgets its saved value.

## Run a slow task

Anything that takes longer than about 0.1 s freezes the window if it runs in a button's function. Run it in the
background instead:

```py
def analyze(self) -> None:
    self.button.start_running_appearance()
    run_once(
        self,
        lambda: load_and_fit(
            "data.csv"
        ),  # in the background: never touch a widget here
        on_result=self.show_fit,
        on_error=lambda error: self.status.setText(f"Failed: {error}"),
        on_end=self.button.stop_running_appearance,
    )
```

`run_once` is in `threads.py`. For work that repeats, use `LoopThread` as in the app above.

## Keep the PC awake

These two are in `pyapp_api`, so that apps without a window have them too. For a measurement that starts and ends with
buttons, enter and close `keep_awake` yourself, both in the GUI thread:

```py
def start(self) -> None:
    self.awake = contextlib.ExitStack()
    self.awake.enter_context(pyapp_api.keep_awake(display=True))  # no sleep, screen on


def stop(self) -> None:
    self.awake.close()  # Windows may sleep again
```

`pyapp_api.on_battery()` tells whether the computer runs on its battery, e.g. to redraw a plot less often. Ask again
every few seconds with a `QTimer`.

## Save files safely

```py
with SafeFiles(folder / "scan.csv", folder / "scan.png") as files:  # from files.py
    data, picture = files.drafts  # write to these
    data.write_text(text)
    pixmap.save(str(picture))
self.status.setText(f"Saved {files.paths[0].name}")
```

After an error in the block there are no new files. If a name is taken, both files get the same number, e.g.
`scan_0.csv` and `scan_0.png`. `overwrite=True` replaces them instead.

## Find out why the window hangs

```py
window.show()
recorder = FreezeRecorder()  # from freeze_recorder.py
recorder.start()
exit_code = app.exec()
recorder.stop()
return exit_code
```

If the window does not respond for 2 s, the console and the log of the launcher list what each thread was doing. The
usual fix is to move the slow step into `run_once`.

## Add tabs

```py
self.workspace = DockWorkspace()  # from docks.py
self.workspace.setObjectName("workspace")  # saves which tabs are shown, and where
self.workspace.add_tab("signal", "Signal", self.signal_plot)
self.workspace.add_tab("table", "Table", self.table, tooltip="All readings")
right = Qt.DockWidgetArea.RightDockWidgetArea
self.workspace.add_tab("fit", "Fit", self.fit_plot, area=right)  # beside the others
self.main_widget = self.workspace
```

## Test your window

This file, `code/tests/test_window.py`, tries the whole window without showing it. It takes a few seconds and needs
`pytest`, which `run-tests` adds if `code/pyproject.toml` has a `[tool.pytest.ini_options]` section:

```py
import pytest
from main import MainWindow
from pyapp.DONT_CHANGE.toolkit.testing import WINDOW_CHECKS, check_window


@pytest.mark.parametrize("check", WINDOW_CHECKS)
def test_window(check: str) -> None:
    check_window(
        lambda open_profile: MainWindow(open_profile=open_profile), checks=[check]
    )
```

`MainWindow` must pass `open_profile` on to `SidebarWindow`, so that the test does not touch your saved settings:

```py
def __init__(self, open_profile=pyapp_api.open_user_state) -> None:
    super().__init__(title="My App", open_profile=open_profile)
```

| Check | What it finds |
| --- | --- |
| `start` | Parts that open as a window of their own for a moment |
| `contents` | Errors when a tab or section opens |
| `themes` | Texts and icons that disappear after a change between light and dark |
| `small_screen` | A window too large for 1920 x 1080 at 200 % scaling, and texts that are cut off there |
| `saved` | Settings without a name, two with the same name, and values that change at the next start |
| `memory` | Widgets and threads that stay after the window is closed |

`ignore=["name"]` leaves out what you do on purpose. It does not replace a look at the real window: Windows draws some
things differently.

## Change a widget

Subclass it in your app and use your class instead. The toolkit still gets updates:

```py
from pyapp.DONT_CHANGE.toolkit.windows import SidebarWindow
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QMessageBox


class MyWindow(SidebarWindow):
    """Asks before it closes."""

    def closeEvent(self, event: QCloseEvent) -> None:
        answer = QMessageBox.question(self, "Close", "Close the app?")
        if answer == QMessageBox.StandardButton.Yes:
            super().closeEvent(event)  # saves the widgets and stops the threads
        else:
            event.ignore()
```

Names that start with `_` can change in any update, so avoid them in your class.

If that is not enough, copy this folder to `code/toolkit` and import `toolkit.windows` and so on. You can edit the
copy freely, but it no longer gets updates. Fix bugs in PyApp-Template instead, so that every app gets the fix.

## Working on it (PyApp-Template only)

Import only the standard library, PySide6, NumPy and, relatively, files in this folder.
`pyapp_tools/checks/single/test_toolkit.bat` runs its tests on Python 3.8 and 3.13 and Pyrefly, with
temporary packages. `verify_launcher.bat` runs Ruff.
