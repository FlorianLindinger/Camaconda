"""A small app to start your own GUI from: sidebar, saved settings and one worker.

It shows a simulated reading. Replace ``Worker.step`` with your device or calculation.
"""

import logging
import math
import random
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget
from src.core.log import PROBLEM, hide_harmless_qt_messages, setup_logging
from src.core.utils import LockedValue
from src.gui.widgets.buttons import Button
from src.gui.widgets.choices import Checkbox, Dropdown
from src.gui.widgets.number_fields import FloatSelector
from src.gui.widgets.saved_profile import SavedProfile, json_file_profile
from src.gui.widgets.sidebar import CollapsibleSection
from src.gui.widgets.state_store import GuiStateStore
from src.gui.widgets.threads import LoopThread
from src.gui.widgets.windows import SidebarWindow

SETTINGS_FILE = Path(__file__).with_name("saved_settings.json")

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Settings:
    """What the worker needs from the sidebar. Frozen: the threads share it safely."""

    interval_s: float = 0.2
    signal: str = "Sine"


class Worker:
    """Takes the readings. It runs in its own thread, so it must not touch widgets."""

    def __init__(self, settings: LockedValue[Settings]) -> None:
        self._settings = settings

    def step(self) -> float:
        """One reading; called again and again. Closing the window waits for its end."""
        settings = self._settings.get()
        time.sleep(settings.interval_s)
        if settings.signal == "Noise":
            return random.uniform(-1, 1)
        return math.sin(time.monotonic())


class StateStore(GuiStateStore):
    APP_NAME = "Small GUI"
    PROFILE_FORMAT = "small-gui-settings"


class MainWindow(SidebarWindow):
    state_store_type = StateStore

    def __init__(self, open_profile: Callable[[], SavedProfile | None]) -> None:
        super().__init__(
            title="Small GUI", default_sidebar_width=260, open_profile=open_profile
        )
        self.settings = LockedValue(Settings())
        self.highest: float | None = None
        self._above_limit = False

        # Sidebar. An object name makes the store save the value under this name.
        self.signal = Dropdown(["Sine", "Noise"], self._set_signal, label="Signal")
        self.signal.setObjectName("signal")
        self.interval = FloatSelector(
            self._set_interval, 0.2, 0.05, 2, label="Interval [s]"
        )
        self.interval.setObjectName("interval")
        self.limit = FloatSelector(None, 1, -1, 1, label="Warn above")
        self.limit.setObjectName("limit")
        self.running = Checkbox(self._set_running, label="Running", start_value=True)
        self.running.setObjectName("running")
        self.sidebar.add(
            CollapsibleSection("Reading", self.running, self.signal, self.interval)
        )
        self.sidebar.add(
            CollapsibleSection(
                "Evaluation", self.limit, Button(self.reset_highest, "Reset highest")
            )
        )

        # Main area
        self.title_widget = QLabel("Small GUI", alignment=Qt.AlignmentFlag.AlignCenter)
        self.value_label = QLabel("–", alignment=Qt.AlignmentFlag.AlignCenter)
        self.value_label.setStyleSheet("font-size: 48px;")
        self.highest_label = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.main_widget = QWidget()
        layout = QVBoxLayout(self.main_widget)
        layout.addWidget(self.value_label, 1)
        layout.addWidget(self.highest_label)
        self.reset_highest()

        # Threads in self.threads stop when the window closes. show_reading runs in the
        # GUI thread because it is a method of a widget.
        self.reader = LoopThread(Worker(self.settings).step, self.show_reading)
        self.threads.append(self.reader)

    def show_reading(self, reading: object) -> None:
        if not isinstance(reading, float):
            return
        self.value_label.setText(f"{reading:+.2f}")
        self.highest = reading if self.highest is None else max(self.highest, reading)
        self.highest_label.setText(f"Highest: {self.highest:+.2f}")
        above = reading > self.limit.get()
        if above and not self._above_limit:  # once each time, not for every reading
            log.log(PROBLEM, f"The reading {reading:+.2f} is above the limit.")
        self._above_limit = above

    def reset_highest(self) -> None:
        self.highest = None
        self.highest_label.setText("Highest: –")

    def _set_signal(self, signal: str) -> None:
        self.settings.set(replace(self.settings.get(), signal=signal))

    def _set_interval(self, seconds: float) -> None:
        self.settings.set(replace(self.settings.get(), interval_s=seconds))

    def _set_running(self, running: bool) -> None:
        if running:
            self.reader.start()
        else:
            self.reader.pause()


def main() -> int:
    setup_logging()
    hide_harmless_qt_messages()
    app = QApplication(sys.argv)
    # In your own app, let PyApp choose the folder: MainWindow(pyapp_api.open_user_state).
    # Here that would be the folder with Camaconda's settings.
    window = MainWindow(json_file_profile(SETTINGS_FILE))
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
