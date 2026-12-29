"""Ready-made tests for apps that use the toolkit: ``check_window`` tries the whole window."""

from __future__ import annotations

import gc
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import traceback
from collections import Counter
from collections.abc import Callable, Generator, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import TracebackType
from typing import TYPE_CHECKING, Any

import numpy as np
from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QEventLoop,
    QObject,
    QPoint,
    QRect,
    QSize,
    Qt,
    QTimer,
)
from PySide6.QtGui import QColor, QFont, QFontDatabase, QImage, QPainter, QPalette
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QCheckBox,
    QDockWidget,
    QLabel,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QSplashScreen,
    QTabWidget,
    QToolButton,
    QWidget,
)
from shiboken6 import isValid

from .base import ValueWidget
from .saved_profile import SavedProfile, encode_value
from .sidebar import CollapsibleSection
from .state_store import GuiStateStore
from .windows import SidebarWindow

if TYPE_CHECKING:
    from numpy.typing import NDArray

WINDOW_CHECKS = ("start", "contents", "themes", "small_screen", "saved", "memory")


def check_window(
    make_window: Callable[[Callable[[], SavedProfile]], SidebarWindow],
    *,
    checks: Iterable[str] = WINDOW_CHECKS,
    screen: tuple[int, int] = (960, 500),
    ignore: Iterable[str] = (),
    before_delete: Callable[[SidebarWindow], object] | None = None,
) -> None:
    """Open the app's window several times, without a display, and look for common mistakes.

    An error in a function that Qt calls also fails the check.

    Parameters
    ----------
    make_window
        Gets an ``open_profile`` for ``SidebarWindow`` and returns the new window, not shown yet.
    checks
        Which of ``WINDOW_CHECKS`` to run, see the notes; all by default.
    screen
        Room for the window in the check "small_screen" [px]; by default that of a
        1920 x 1080 screen at 200 % scaling.
    ignore
        Leaves out the problems whose text contains one of these, e.g. the name of a widget.
    before_delete
        Gets the closed window before it is deleted, to delete what is not in its widget tree.

    Raises
    ------
    AssertionError
        Lists every problem found.

    Notes
    -----
    - "start": no other window flashes up while the window opens.
    - "contents": every tab opens, and every section of the sidebar.
    - "themes": texts and icons stay visible after a change between light and dark.
    - "small_screen": the window fits the screen, and no text on it is cut off. A label with
      the size policy ``Ignored`` may be.
    - "saved": every setting in the sidebar is saved and comes back at the next start.
    - "memory": closed windows leave no widgets and threads behind.
    """

    def check_small_screen(opener: _Opener) -> list[str]:
        return _check_small_screen(opener, QSize(*screen))

    tests: dict[str, Callable[[_Opener], list[str]]] = {
        "start": _check_start,
        "contents": _check_contents,
        "themes": _check_themes,
        "small_screen": check_small_screen,
        "saved": _check_saved,
        "memory": _check_memory,
    }
    checks = list(checks)
    if unknown := set(checks) - tests.keys():
        raise ValueError(f"Unknown checks: {', '.join(sorted(unknown))}")
    opener = _Opener(make_window, before_delete)
    problems: list[str] = []
    with _font_of_windows(_application()):
        for name in checks:
            with _errors_in_callbacks() as errors:
                found = tests[name](opener)
            problems += [f"{name}: {text}" for text in dict.fromkeys([*found, *errors])]
    ignored = list(ignore)
    problems = [text for text in problems if not any(part in text for part in ignored)]
    if problems:
        raise AssertionError("\n".join(["Problems of the window:", *problems]))


def check_lazy_imports(module: str, packages: Iterable[str]) -> None:
    """Fail if importing ``module`` already loads one of ``packages``, which slows the start.

    It uses a new Python process with the import path of this one.
    """
    packages = list(packages)
    code = (
        "import importlib, sys; importlib.import_module(sys.argv[1]); "
        "print('loaded:', *[name for name in sys.argv[2:] if name in sys.modules])"
    )
    done = subprocess.run(
        [sys.executable, "-c", code, module, *packages],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={
            **os.environ,
            "PYTHONPATH": os.pathsep.join(sys.path),
            "PYTHONUTF8": "1",
            "QT_QPA_PLATFORM": "offscreen",
        },
        timeout=120,
        check=False,
    )
    if done.returncode:
        raise AssertionError(f"Importing {module} failed:\n{done.stderr}")
    if loaded := done.stdout.rpartition("loaded:")[2].split():
        raise AssertionError(f"Importing {module} loads {', '.join(loaded)}.")


class MemoryProfile:
    """Saved settings for tests: ``open_profile=MemoryProfile().open`` writes no file.

    Parameters
    ----------
    **values
        Saved values at the start, as `GuiStateStore.setValue` takes them; use
        ``**{"value/gain": 2}`` for the setting with the object name ``gain``.
    """

    def __init__(self, **values: object) -> None:
        self.path = Path("not-a-file.json")
        self.values = {key: encode_value(value) for key, value in values.items()}
        self._saved = json.dumps(self.values)

    def open(self) -> MemoryProfile:
        """This profile with the values of the last `save`, as the next start reads it."""
        self.values = json.loads(self._saved)
        return self

    def save(self) -> None:
        self._saved = json.dumps(self.values, allow_nan=False)


def run_events_for(seconds: float) -> None:
    """Let Qt handle its events, timers and signals for this long."""
    loop = QEventLoop()
    QTimer.singleShot(int(seconds * 1000), loop.quit)
    loop.exec()


def run_events_until(condition: Callable[[], bool], seconds: float = 10) -> None:
    """Let Qt handle its events until ``condition`` holds; fails after ``seconds``."""
    deadline = time.monotonic() + seconds
    while not condition():
        if time.monotonic() >= deadline:
            raise AssertionError(f"Still waiting after {seconds} s.")
        run_events_for(0.01)


# --- Private helpers ---


_SETTLE_S = 0.15  # lets timers of 0 s and the layouts finish
_VISIBLE_DIFFERENCE = (
    60  # of 255 in one color channel, between a text and what is behind it
)
_ROUNDS = 3  # windows opened and closed to see whether something adds up


class _Opener:
    """Opens the app's window and removes it again completely."""

    def __init__(
        self,
        make_window: Callable[[Callable[[], SavedProfile]], SidebarWindow],
        before_delete: Callable[[SidebarWindow], object] | None,
    ) -> None:
        self._make_window = make_window
        self._before_delete = before_delete

    @contextmanager
    def window(
        self, profile: MemoryProfile | None = None, size: QSize | None = None
    ) -> Generator[SidebarWindow, None, None]:
        window = self._make_window((profile or MemoryProfile()).open)
        try:
            window.show()
            run_events_for(_SETTLE_S)  # restores the saved state, see SidebarWindow
            if size is not None:
                window.resize(size)
                run_events_for(_SETTLE_S)
            yield window
        finally:
            window.close()
            QCoreApplication.processEvents()  # calls that still wait for the window
            if self._before_delete is not None:
                self._before_delete(window)
            window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _check_start(opener: _Opener) -> list[str]:
    shown = _ShownWindows()
    application = _application()
    application.installEventFilter(shown)
    try:
        with opener.window() as window:
            return [
                f"{name} opened as a window of its own for a moment. Hide it, or show "
                "it only after it has a parent or is in a layout."
                for widget, name in shown.found
                if widget is not window
                and not (isValid(widget) and widget.isWindow() and widget.isVisible())
            ]
    finally:
        application.removeEventFilter(shown)


def _check_contents(opener: _Opener) -> list[str]:
    with opener.window() as window:
        for _place in _places(window):
            window.grab()
    return []  # what goes wrong is an error in a function that Qt calls


def _check_themes(opener: _Opener) -> list[str]:
    application = _application()
    before = application.palette()
    problems: list[str] = []
    dark = before.color(QPalette.ColorRole.Window).lightness() < 128
    try:
        # large: what is scrolled out of view cannot be checked
        with opener.window(size=QSize(2400, 4000)) as window:
            for change_to_dark in (not dark, dark):
                application.setPalette(_palette(dark=change_to_dark))
                run_events_for(_SETTLE_S)
                theme = "dark" if change_to_dark else "light"
                checked: set[QWidget] = set()
                for place in _places(window):
                    problems += [
                        f"{_name(widget)}{place}: its {part} cannot be seen after a change to {theme}."
                        for widget, part in _invisible(window, checked)
                    ]
    finally:
        application.setPalette(before)
    return problems


def _check_small_screen(opener: _Opener, screen: QSize) -> list[str]:
    problems: list[str] = []
    largest = screen
    reported: set[QWidget] = set()
    with opener.window(size=screen) as window:
        for place in _places(window):
            window.resize(screen)
            size = window.size()
            if largest.expandedTo(size) != largest:
                largest = largest.expandedTo(size)
                wide = size.width() > screen.width()
                problems.append(
                    f"The window{place} needs {size.width()} x {size.height()} px and does not fit "
                    f"{screen.width()} x {screen.height()} px. The {'widest' if wide else 'highest'}"
                    f" part is {_largest_part(window, wide=wide)}."
                )
            for widget, has, needs in _cut_off(window):
                if widget not in reported:
                    reported.add(widget)
                    problems.append(
                        f"{_name(widget)}{place}: its text is cut off ({has} of {needs} px)."
                    )
    return problems


def _check_saved(opener: _Opener) -> list[str]:
    problems: list[str] = []
    profile = MemoryProfile()
    with opener.window(profile) as window:
        before = _saved_settings(window)
        names = Counter(name for name, _widget in before)
        problems += [
            f'{count} settings have the object name "{name}": only one of them is saved.'
            for name, count in names.items()
            if count > 1
        ]
        problems += [
            f"{_name(widget)} is not saved: give it a name with setObjectName, or make it "
            "with restore_closed_state=False."
            for widget in window.sidebar.findChildren(ValueWidget)
            if not widget.objectName() and widget.restore_closed_state
        ]
        for name, widget in before:
            try:
                encode_value(widget.get())
            except (TypeError, ValueError) as error:
                problems.append(f'The value of "{name}" cannot be saved: {error}')
        if problems:
            return problems  # closing the window would only repeat them as errors
        values = {name: encode_value(widget.get()) for name, widget in before}
    with _logged_warnings(GuiStateStore.__module__) as warnings, opener.window(
        profile
    ) as window:
        for name, widget in _saved_settings(window):
            value = encode_value(widget.get())
            if name in values and value != values[name]:
                problems.append(
                    f'"{name}" was {values[name]!r} and is {value!r} after the next start.'
                )
    return [*warnings, *problems]


def _check_memory(opener: _Opener) -> list[str]:

    def open_once() -> None:
        with opener.window():
            pass

    open_once()  # what is made once and kept is no leak
    gc.collect()
    widgets = Counter(type(widget).__name__ for widget in QApplication.allWidgets())
    threads = set(threading.enumerate())
    for _round in range(_ROUNDS):
        open_once()
    gc.collect()
    problems: list[str] = []
    left = Counter(type(widget).__name__ for widget in QApplication.allWidgets())
    left.subtract(widgets)
    # fewer than one for each window is a cache, e.g. of the last menu
    if kept := {name: n for name, n in left.most_common() if n >= _ROUNDS}:
        shown = ", ".join(f"{n} {name}" for name, n in list(kept.items())[:5])
        problems.append(
            f"{_ROUNDS} closed windows leave {sum(kept.values())} widgets behind: {shown}."
        )
    if running := [t.name for t in threading.enumerate() if t not in threads]:
        problems.append(f"Threads still run after closing: {', '.join(running)}.")
    return problems


class _ShownWindows(QObject):
    """Notes every window that opens, also for a moment only."""

    def __init__(self) -> None:
        super().__init__()
        self.found: list[tuple[QWidget, str]] = []

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if (
            event.type() == QEvent.Type.Show
            and isinstance(watched, QWidget)
            and watched.isWindow()
            and not isinstance(watched, QSplashScreen)
        ):
            self.found.append((watched, _name(watched)))
        return False


def _application() -> QApplication:
    application = QApplication.instance()
    if application is None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        application = QApplication([])
    if not isinstance(application, QApplication):
        raise TypeError("The tests need a QApplication, not a QCoreApplication.")
    return application


@contextmanager
def _font_of_windows(application: QApplication) -> Generator[None, None, None]:
    """Use the font that users see: without a display, Qt draws only boxes, which are wider."""
    font_file = Path(os.environ.get("SYSTEMROOT", ""), "Fonts", "segoeui.ttf")
    before = application.font()
    if application.platformName() == "offscreen" and font_file.is_file():
        added = QFontDatabase.addApplicationFont(str(font_file))
        if families := QFontDatabase.applicationFontFamilies(added):
            application.setFont(QFont(families[0], 9))
    try:
        yield
    finally:
        application.setFont(before)


@contextmanager
def _errors_in_callbacks() -> Generator[list[str], None, None]:
    """Collect the errors that Qt only prints: those in slots and event handlers."""
    errors: list[str] = []

    def note(
        kind: type[BaseException], error: BaseException, trace: TracebackType | None
    ) -> None:
        text = "".join(traceback.format_exception(kind, error, trace))
        errors.append(f"Error in a function called by Qt:\n{text}")

    before = sys.excepthook
    sys.excepthook = note
    try:
        yield errors
    finally:
        sys.excepthook = before


@contextmanager
def _logged_warnings(logger_name: str) -> Generator[list[str], None, None]:
    messages: list[str] = []

    class Collector(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            messages.append(record.getMessage())

    logger = logging.getLogger(logger_name)
    handler = Collector(logging.WARNING)
    logger.addHandler(handler)
    try:
        yield messages
    finally:
        logger.removeHandler(handler)


def _places(window: SidebarWindow) -> Iterator[str]:
    """Show one part of the window after the other; yields its name as " in ..."."""
    for section in window.findChildren(CollapsibleSection):
        section.set(True)
    run_events_for(_SETTLE_S)
    yield ""
    for dock in window.findChildren(QDockWidget):
        dock.show()
        dock.raise_()
        run_events_for(0.02)
        yield f' in "{dock.windowTitle()}"'
        yield from _pages(dock)
    for tabs in window.findChildren(QTabWidget):
        if _parent_dock(tabs) is None:
            yield from _pages(tabs)


def _pages(part: QWidget) -> Iterator[str]:
    """Show the pages of the tab widgets in ``part``, also of ``part`` itself."""
    found = [part] if isinstance(part, QTabWidget) else part.findChildren(QTabWidget)
    for tabs in found:
        for index in range(tabs.count()):
            if tabs.isTabEnabled(index) and index != tabs.currentIndex():
                tabs.setCurrentIndex(index)
                run_events_for(0.02)
                yield f' in "{tabs.tabText(index)}"'


def _parent_dock(widget: QWidget) -> QDockWidget | None:
    parent = widget.parentWidget()
    while parent is not None and not isinstance(parent, QDockWidget):
        parent = parent.parentWidget()
    return parent


def _palette(*, dark: bool) -> QPalette:
    """The colors that Qt derives from a window and a button color, as in a new theme."""
    if dark:
        palette = QPalette(QColor("#3c3c3c"), QColor("#202020"))
        palette.setColor(QPalette.ColorRole.Base, QColor("#1a1a1a"))
        return palette
    return QPalette(QColor("#fdfdfd"), QColor("#f3f3f3"))


def _invisible(window: QWidget, checked: set[QWidget]) -> list[tuple[QWidget, str]]:
    """Texts and icons in the color of what is behind them, with "text" or "icon".

    It skips the widgets in ``checked`` and adds the others.
    """
    picture = window.grab().toImage()
    found: list[tuple[QWidget, str]] = []
    for widget in _shown_texts(window):
        inner = widget.contentsRect().adjusted(2, 2, -2, -2)
        if (
            widget in checked
            or inner.isEmpty()
            or not widget.visibleRegion().contains(inner)
        ):
            continue  # partly behind something else or scrolled out of view
        checked.add(widget)
        ratio = picture.devicePixelRatio()
        corner = widget.mapTo(window, inner.topLeft())
        pixels = _pixels(
            picture.copy(
                QRect(QPoint(0, 0), inner.size() * ratio).translated(corner * ratio)
            )
        )
        background = _most_common_color(pixels)
        if isinstance(widget, QAbstractButton) and not widget.icon().isNull():
            image = widget.icon().pixmap(widget.iconSize()).toImage()
            behind = QImage(image.size(), QImage.Format.Format_RGB32)
            behind.setDevicePixelRatio(image.devicePixelRatio())
            behind.fill(QColor(*(int(value) for value in background[::-1])))
            painter = QPainter(behind)
            painter.drawImage(0, 0, image)
            painter.end()
            if not _stands_out(_pixels(behind), background):
                found.append((widget, "icon"))
        elif not _stands_out(pixels, background):
            found.append((widget, "text"))
    return found


def _stands_out(pixels: NDArray[Any], background: NDArray[Any]) -> bool:
    difference = np.abs(pixels.astype(int) - background.astype(int))
    return bool(difference.size and difference.max() >= _VISIBLE_DIFFERENCE)


def _most_common_color(pixels: NDArray[Any]) -> NDArray[Any]:
    codes = pixels.reshape(-1, 3).astype(int) @ (1, 256, 65536)
    values, counts = np.unique(codes, return_counts=True)
    code = int(values[counts.argmax()])
    return np.array([code & 255, code >> 8 & 255, code >> 16])


def _pixels(image: QImage) -> NDArray[Any]:
    """Blue, green and red of each pixel."""
    image = image.convertToFormat(QImage.Format.Format_RGB32)
    data = np.frombuffer(image.constBits(), np.uint8)
    rows = data.reshape(image.height(), image.bytesPerLine())
    return rows[:, : image.width() * 4].reshape(image.height(), -1, 4)[..., :3].copy()


def _shown_texts(window: QWidget) -> Iterator[QLabel | QAbstractButton]:
    """Visible, enabled labels and buttons with a text or an icon."""
    for label in window.findChildren(QLabel):
        if label.isVisibleTo(window) and label.isEnabled() and label.text().strip():
            yield label
    for button in window.findChildren(QAbstractButton):
        if (
            isinstance(button, _TEXT_BUTTONS)
            and button.isVisibleTo(window)
            and button.isEnabled()
            and (button.text().strip() or not button.icon().isNull())
        ):
            yield button


_TEXT_BUTTONS = (QPushButton, QToolButton, QCheckBox, QRadioButton)


def _cut_off(window: QWidget) -> Iterator[tuple[QWidget, int, int]]:
    """Widgets that are narrower than their text, with both widths."""
    # A text that just changed, e.g. a live value, gets its room only with this event.
    QCoreApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
    for widget in _shown_texts(window):
        text = widget.text()
        if isinstance(widget, QLabel):
            shrinks = (
                widget.sizePolicy().horizontalPolicy() == QSizePolicy.Policy.Ignored
            )
            if shrinks or widget.wordWrap() or re.search(r"<\w[^>]*>", text):
                continue
            has = widget.contentsRect().width()
        elif isinstance(widget, QToolButton) and (
            widget.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
            and not widget.icon().isNull()
        ):
            continue
        else:
            has = widget.width()
        flags = Qt.TextFlag.TextShowMnemonic.value
        needs = widget.fontMetrics().size(flags, text).width()
        if has < needs:
            yield widget, has, needs


def _largest_part(window: SidebarWindow, *, wide: bool) -> str:
    """Follows the child that needs the most room, as long as it needs most of its parent's."""

    def needed(widget: QWidget) -> int:
        size = widget.minimumSizeHint().expandedTo(widget.minimumSize())
        return size.width() if wide else size.height()

    part: QWidget = window  # its central widget and docks are its children
    while True:
        children = [
            child
            for child in part.findChildren(
                QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly
            )
            if child.isVisibleTo(part) and not child.isWindow()
        ]
        largest = max(children, key=needed, default=None)
        if largest is None or 2 * needed(largest) < needed(part):
            return f"{_name(part)} with {needed(part)} px"
        part = largest


def _saved_settings(
    window: SidebarWindow,
) -> list[tuple[str, ValueWidget[object, QWidget]]]:
    return [
        (widget.objectName(), widget)
        for widget in window.findChildren(ValueWidget)
        if widget.objectName() and widget.restore_closed_state
    ]


def _name(widget: QWidget) -> str:
    """How a problem calls the widget: its type with its object name or text."""
    text = widget.objectName() or widget.windowTitle()
    if not text and isinstance(widget, ValueWidget) and widget.label is not None:
        text = widget.label.text()
    if not text and isinstance(widget, (QLabel, QAbstractButton)):
        text = widget.text() or widget.toolTip()
    parent = widget.parentWidget()
    if not text and parent is not None:
        return f"{type(widget).__name__} in {_name(parent)}"
    return f'{type(widget).__name__} "{text[:60]}"' if text else type(widget).__name__
