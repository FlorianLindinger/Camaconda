"""All parts of the toolkit in one window, with the code of each example to copy.

Run this file with any Python that has PySide6 and NumPy, for example in the app's ``code`` folder::

    pyapp\\generated\\.venv\\Scripts\\python.exe pyapp\\DONT_CHANGE\\toolkit\\demo.py

It does not save its settings. In your app, import from ``pyapp.DONT_CHANGE.toolkit`` instead of ``.``.
"""

from __future__ import annotations

import inspect
import logging
import math
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QColor, QFontDatabase, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QColorDialog,
    QLabel,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

if not __package__:  # Run as a file: the imports with a dot need to know the package.
    folder = Path(__file__).resolve().parent
    sys.path[0] = str(folder.parent)
    __package__ = folder.name

from .base import ValueWidget, place_label
from .buttons import Button, FilePathSelector
from .choices import (
    Checkbox,
    ChoiceHeader,
    ChoiceRow,
    Dropdown,
    RadioButtons,
    SourceDropdown,
)
from .docks import DockWorkspace
from .files import SafeFiles, unique_path
from .freeze_recorder import FreezeRecorder
from .image_window import ImageWindow
from .item_order import complete_order, edit_item_order
from .layouts import DockArea, FlowLayout
from .level_bar import ColoredProgressBar
from .live_label import LiveLabel
from .log import PROBLEM, hide_harmless_qt_messages, setup_logging
from .number_fields import FloatSelector, IntSelector
from .report_dialog import ReportDialog
from .sidebar import CollapsibleSection
from .splitters import horizontal_splitter, vertical_splitter
from .text_field import TextField
from .threads import LoopThread, run_once
from .toolbar import ButtonsOrMenu, ScrollingRow, add_control_to_menu
from .utils import LockedValue, suppress_print
from .windows import SidebarWindow

log = logging.getLogger(__name__)


class DemoWindow(SidebarWindow):
    """Settings in the sidebar, the other parts in tabs, messages below the sidebar."""

    def __init__(self) -> None:
        super().__init__(
            title="Toolkit demo",
            default_width=1300,
            default_height=760,
            default_sidebar_width=330,
            recent_settings=3,  # copies of the last changed settings
            important_settings=["gain"],  # and of these, until the user chooses others
        )
        self.sidebar.add(numbers(), text_and_files(), choices(), table(), own_input())
        # "Recently used" needs names. In your app, give each setting its own, as "gain" has.
        for number, setting in enumerate(self.sidebar.findChildren(ValueWidget)):
            if not setting.objectName():
                setting.setObjectName(f"setting_{number}")
        self.level = LiveLabel()  # updated by background_work
        self.bottom_widget = bottom_bar(self)
        self.workspace = DockWorkspace()
        self.main_widget = self.workspace
        for name, title, example in EXAMPLE_TABS:
            self.workspace.add_tab(name, title, example(self))
        # beside the others at first; the user can drag every tab elsewhere
        right = Qt.DockWidgetArea.RightDockWidgetArea
        self.workspace.add_tab("code", "Code", code_viewer(), area=right)
        self.title_widget = theme_choice()


def main() -> int:
    setup_logging()
    hide_harmless_qt_messages()
    app = QApplication(sys.argv)
    window = DemoWindow()
    window.show()
    recorder = FreezeRecorder()  # logs what the app does if the window hangs
    recorder.start()
    exit_code = app.exec()
    recorder.stop()
    return exit_code


# --- Settings: `on_change` gets the new value ---


def numbers() -> CollapsibleSection:
    gain = FloatSelector(show("Gain"), 2.5, 0, 10, label="Gain")
    gain.setObjectName("gain")  # an app saves the widgets that have a name
    gain.add_slider(inline=True)
    gain.set_slider_range((0, 10))
    distance = FloatSelector(show("Distance"), 10, 0, 100, step=0.5, label="Distance")
    distance.add_step_buttons()
    averages = IntSelector(show("Averages"), 10, 1, 99, label="Averages")
    return CollapsibleSection("Numbers", gain, distance, averages)


def text_and_files() -> CollapsibleSection:
    return CollapsibleSection(
        "Text and files",
        TextField(show("Name"), label="Name", placeholder_text="Name of the sample"),
        FilePathSelector(show("Data"), label="Open Data", file_filter="Data (*.csv)"),
        FilePathSelector(show("Folder"), label="Select Folder", mode="folder"),
    )


def choices() -> CollapsibleSection:
    def find_devices() -> list[tuple[str, str]]:  # (value, text) for each
        return [("com3", "Laser on COM3"), ("com5", "Stage on COM5")]

    return CollapsibleSection(
        "Choices",
        Checkbox(show("Grid"), "Show grid", start_value=True),
        Dropdown(["Viridis", "Gray", "Jet"], show("Colors"), label="Colors"),
        RadioButtons(show("Scale"), ["Linear", "Log"], label="Scale"),
        SourceDropdown(find_devices, show("Device"), label="Device"),
    )


def table() -> CollapsibleSection:
    places = ["Left", "Right", "Hide"]
    return CollapsibleSection(
        "Table of choices",
        ChoiceHeader(places),
        ChoiceRow(show("Signal"), places, "Signal"),
        ChoiceRow(show("Spectrum"), places, "Spectrum", start_value=1),
        ChoiceRow(show("Residuals"), places, "Residuals", start_value=2),
    )


class ColorField(ValueWidget[str, QPushButton]):
    """Your own input: ``get``, ``set`` and a call of ``trigger``. It is saved too."""

    def __init__(
        self, on_change: Callable[[str], object], start_value: str, label: str
    ) -> None:
        super().__init__()
        self.trigger_function = on_change
        self.widget = QPushButton(start_value)
        self.widget.clicked.connect(self._choose)
        self.label = place_label(self, self.widget, label)

    def get(self) -> str:
        return self.widget.text()

    def set(self, value: str) -> None:
        self.widget.setText(value)

    def make_copy(self, label: str) -> ColorField:
        """Only for the copies in "Recently used" and "Important"."""
        return ColorField(self.set_and_trigger, self.get(), label)

    def _choose(self) -> None:
        color = QColorDialog.getColor(QColor(self.get()), self)
        if color.isValid():
            self.set_and_trigger(color.name())


def own_input() -> CollapsibleSection:
    return CollapsibleSection(
        "Your own input", ColorField(show("Line color"), "#2f81f7", "Line color")
    )


# --- Tabs ---


def background_work(window: DemoWindow) -> QWidget:
    interval_s = LockedValue(0.05)  # set in the GUI, read in the thread
    level = ColoredProgressBar("Level ", " %")
    reading = LiveLabel()

    def read() -> float:  # in its own thread: never touch a widget here
        time.sleep(interval_s.get())
        return 50 + 45 * math.sin(time.monotonic())

    def show_reading(value: float) -> None:  # in the GUI thread
        level.set(value)
        reading.setText(f"Reading: {value:.1f} (select it to copy it)")
        window.level.setText(f"Level: {value:.0f} %")

    thread = LoopThread(read, show_reading)
    window.threads.append(thread)  # ends with the window

    def pause(paused: bool) -> None:
        if paused:
            thread.pause()
        else:
            thread.start()

    def slow_task() -> str:  # in the background too
        time.sleep(2)
        return "Slow task: done"

    def start() -> None:
        button.start_running_appearance()
        run_once(
            window,
            slow_task,
            on_result=log.info,
            on_error=lambda error: log.error(f"Failed: {error}"),
            on_end=button.stop_running_appearance,
        )

    button = Button(start, "Start a slow task")
    return column(
        level,
        reading,
        FloatSelector(interval_s.set, 0.05, 0.01, 1, label="Interval [s]"),
        Checkbox(pause, "Pause"),
        button,
    )


def bottom_bar(window: DemoWindow) -> QWidget:
    bar = ScrollingRow(spacing=16)
    bar.addWidget(window.level)
    bar.addWidget(QLabel("Laser: on"))
    bar.row.addStretch()  # the rest keeps to the right
    bar.addWidget(QLabel("Bottom bar: window.bottom_widget"), optional=True)
    bar.addWidget(Button(lambda: log.info("Saved the data"), "Save"))
    return bar


def toolbar(_window: DemoWindow) -> QWidget:
    row = ScrollingRow()
    row.addWidget(
        ButtonsOrMenu(
            "Export",
            [
                ("Copy", lambda: log.info("Copy"), "To the clipboard"),
                ("Save", lambda: log.info("Save"), "To a file"),
            ],
        )
    )
    grid = Checkbox(show("Grid"), "Grid")
    row.addWidget(grid, optional=True)
    smoothing = IntSelector(show("Smoothing"), 3, 1, 9, label="Smoothing")
    row.addWidget(smoothing, optional=True)
    row.addWidget(Dropdown(["Lines", "Points"], show("Style")), optional=True)

    plot = QLabel("Right-click here for the same settings in a menu")
    plot.setAlignment(Qt.AlignmentFlag.AlignCenter)
    plot.setMinimumHeight(120)

    def open_menu(position: QPoint) -> None:
        menu = QMenu(plot)
        add_control_to_menu(menu, "Grid", grid)
        add_control_to_menu(menu, "Smoothing", smoothing)
        menu.exec(plot.mapToGlobal(position))

    plot.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
    plot.customContextMenuRequested.connect(open_menu)
    return column(
        QLabel("Make the window narrow: the row moves into menus."), row, plot
    )


def dialogs(window: DemoWindow) -> QWidget:
    columns = {"time": "Time", "signal": "Signal", "noise": "Noise"}
    order = complete_order(["signal"], columns)  # a saved order, then the new columns

    def choose_columns() -> None:
        chosen = edit_item_order(window, "Columns", columns, order, checked=order)
        if chosen is not None:  # not cancelled
            log.info(f"Columns: {', '.join(chosen)}")

    return column(
        Button(choose_columns, "Choose and reorder columns"),
        Button(lambda: SelfTest(window).exec(), "Run a self-test"),
        Button(lambda: LiveImage(window).show(), "Open a window with a live image"),
    )


class SelfTest(ReportDialog):
    """A test in steps; the user can cancel it and copy the report."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent, "Self-test", "Checks three parts, one after another.")
        self.timer = QTimer(self, interval=500)
        self.timer.timeout.connect(self.next_step)
        self.steps: list[str] = []

    def start_test(self) -> None:
        self.steps = ["Camera", "Laser", "Stage"]
        self.set_running(True)
        self.timer.start()

    def next_step(self) -> None:
        self.add_line(f"{self.steps.pop(0)}: OK")
        if not self.steps:
            self.stop_test()

    def stop_test(self) -> None:
        self.timer.stop()
        self.set_running(False)


class LiveImage(ImageWindow):
    """Asks `get_image` for a new image about 60 times per second."""

    def __init__(self, parent: QWidget) -> None:
        self.view = QLabel()
        super().__init__(self.view, title="Live image", add_output_terminal=False)
        self.setParent(parent, Qt.WindowType.Window)  # closes with the demo
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.view.setMinimumSize(100, 100)
        self.width_px = FloatSelector(None, 40, 5, 100, label="Width [px]")
        self.sidebar.add(self.width_px)
        self.title_widget = QLabel("A moving spot")

    def get_image(self) -> NDArray[Any]:
        y, x = np.mgrid[:240, :320]
        center = 160 + 100 * math.sin(time.monotonic())
        distance = (x - center) ** 2 + (y - 120) ** 2
        spot = 255 * np.exp(-2 * distance / self.width_px.get() ** 2)
        return np.repeat(spot.astype(np.uint8)[:, :, None], 3, axis=2)

    def _repaint_image(self) -> None:
        rgb = self.current_image
        if rgb is None:
            return
        height, width, _ = rgb.shape
        image = QImage(
            rgb.tobytes(), width, height, 3 * width, QImage.Format.Format_RGB888
        )
        keep = Qt.AspectRatioMode.KeepAspectRatio
        self.view.setPixmap(QPixmap.fromImage(image).scaled(self.view.size(), keep))


def messages(window: DemoWindow) -> QWidget:
    def show_banner(shown: bool) -> None:
        window.set_banner_text("Laser on")
        window.set_banner_showing_state(shown)

    def quiet_library() -> None:
        with suppress_print():
            print("You never see this")
        print("Printed text appears below the sidebar too")

    return column(
        Button(lambda: log.info("Saved the data"), "Information"),
        Button(lambda: log.log(PROBLEM, "No camera is connected"), "Problem"),
        Button(lambda: log.warning("The signal is too high"), "Warning"),
        Button(lambda: log.error("Could not read the file"), "Error"),
        Button(quiet_library, "Hide what a library prints"),
        Checkbox(show_banner, "Banner"),
    )


def files_and_freezes(_window: DemoWindow) -> QWidget:
    folder = Path(tempfile.gettempdir()) / "Toolkit demo"

    def save(fail: bool) -> None:
        # each click adds scan_0, scan_1, ...; after an error there are no new files
        with SafeFiles(folder / "scan.csv", folder / "scan.txt") as files:
            data, notes = files.drafts
            data.write_text("time,signal\n0,1\n")
            if fail:
                raise OSError("The disk is full")
            notes.write_text("Measured with the demo")
        log.info(f"Saved {' and '.join(path.name for path in files.paths)}")

    def try_to_save() -> None:
        try:
            save(fail=True)
        except OSError as error:
            log.error(f"Not saved: {error}")

    def freeze() -> None:  # a mistake: slow work belongs in run_once
        time.sleep(4)

    recording = unique_path(folder / "recording.bin")  # for a file written bit by bit
    return column(
        Button(lambda: save(fail=False), "Save two files that belong together"),
        Button(try_to_save, "Fail while saving"),
        QLabel(f"Next recording: {recording.name}"),
        Button(freeze, "Freeze the window for 4 s"),
        QLabel("The console then lists what each thread was doing."),
    )


def layouts(_window: DemoWindow) -> QWidget:
    wrapping = QWidget()
    flow = FlowLayout(wrapping)
    for number in range(1, 13):
        flow.addWidget(QPushButton(f"Wraps {number}"))

    panels = DockArea(tabs=False)
    panels.add_panel("left", "Drag this title", QLabel("Panel 1"))
    right = Qt.DockWidgetArea.RightDockWidgetArea
    panels.add_panel("right", "Or this one", QLabel("Panel 2"), right)

    beside = horizontal_splitter()
    beside.addWidget(QLabel("Drag the line between these"))
    beside.addWidget(QLabel("two texts"))

    below = vertical_splitter()
    for part in (wrapping, beside, panels):
        below.addWidget(part)
    return below


# --- Helpers of the demo ---


def show(name: str) -> Callable[[object], None]:
    """An ``on_change`` function that shows the new value in the messages."""
    return lambda value: log.info(f"{name}: {value}")


def column(*widgets: QWidget) -> QWidget:
    box = QWidget()
    layout = QVBoxLayout(box)
    for widget in widgets:
        layout.addWidget(widget)
    layout.addStretch()
    return box


EXAMPLE_TABS: list[tuple[str, str, Callable[[DemoWindow], QWidget]]] = [
    ("background", "Background work", background_work),
    ("toolbar", "Toolbar", toolbar),
    ("dialogs", "Dialogs", dialogs),
    ("messages", "Messages", messages),
    ("files", "Files, freezes", files_and_freezes),
    ("layouts", "Layouts", layouts),
]

EXAMPLES: dict[str, list[Callable[..., object]]] = {
    "Numbers": [numbers],
    "Text and files": [text_and_files],
    "Choices": [choices],
    "Table of choices": [table],
    "Your own input": [ColorField, own_input],
    "Background work": [background_work],
    "Toolbar": [toolbar],
    "Bottom bar": [bottom_bar],
    "Dialogs": [dialogs, SelfTest, LiveImage],
    "Messages": [messages],
    "Files, freezes": [files_and_freezes],
    "Layouts": [layouts],
    "The window": [DemoWindow, main],
}


def code_viewer() -> QWidget:
    text = QPlainTextEdit()
    text.setReadOnly(True)
    text.setMinimumWidth(420)
    text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    text.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))

    def show_code(title: str) -> None:
        text.setPlainText("\n\n".join(map(inspect.getsource, EXAMPLES[title])))

    choice = Dropdown(EXAMPLES, show_code, label="Example")
    show_code(choice.get())
    box = QWidget()
    layout = QVBoxLayout(box)
    layout.addWidget(choice)
    layout.addWidget(text, 1)
    return box


def theme_choice() -> QWidget:
    """Shows the window in the light and the dark theme (Qt 6.8 and newer)."""
    schemes = {
        "Theme of Windows": Qt.ColorScheme.Unknown,
        "Light": Qt.ColorScheme.Light,
        "Dark": Qt.ColorScheme.Dark,
    }
    hints = QApplication.styleHints()
    choice = Dropdown(schemes, lambda name: hints.setColorScheme(schemes[name]))
    choice.setEnabled(hasattr(hints, "setColorScheme"))
    return choice


if __name__ == "__main__":
    sys.exit(main())
