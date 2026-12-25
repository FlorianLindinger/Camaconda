# Toolkit

The reusable part of Camaconda: a window with a settings sidebar, widgets that remember their values,
dockable tabs, background threads and messages. It knows nothing about cameras or beams.

```
code/
  pyapp/      launcher (PyApp-Template)
  toolkit/    this folder: copy it, keep it free of app code
  src/        the app itself: write your own
  main.py     starts the app: write your own
```

`toolkit` must not import from `src`, `cameras` or `pyapp_api`. Its own tests in `toolkit/tests` check
this. They need PySide6, NumPy and pytest, and run together with the app's tests.

## Start an app with it

1. Create a repository from [PyApp-Template](https://github.com/FlorianLindinger/PyApp-Template). Add
   `PySide6` and `numpy` to `packages` and set `user_state_id` in `code/pyapp/developer_settings.py`.
2. Copy `code/toolkit`. Camaconda's MIT license applies to it, so copy its `LICENSE` into `toolkit` too.
3. Add this to `code/pyproject.toml`, so that `run-tests`, the Git hooks and GitHub find both test
   folders:

   ```toml
   [tool.pytest.ini_options]
   testpaths = ["tests", "toolkit/tests"]
   pythonpath = ["."]
   markers = ["smoke: quick checks for development pushes"]
   ```
4. Start with this `code/main.py`. Move the parts into `code/src` as it grows.

```python
import math
import sys
import time

import pyapp_api
from PySide6.QtWidgets import QApplication, QLabel
from toolkit.log import hide_harmless_qt_messages, setup_logging
from toolkit.number_fields import FloatSelector
from toolkit.sidebar import CollapsibleSection
from toolkit.state_store import GuiStateStore
from toolkit.threads import LoopThread
from toolkit.utils import LockedValue
from toolkit.windows import SidebarWindow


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

    def show_reading(self, reading: object) -> None:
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

Renaming a widget's object name forgets its saved value. For a live image, start from `ImageWindow` in
`image_window.py`. For tabs that can be moved and hidden, see `DockWorkspace` in `docks.py`.
