import builtins
import functools
import json
import math
import os
import re
import sys
import time
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from datetime import datetime
from decimal import Decimal
from html import escape
from pathlib import Path
from typing import (
    Any,
    ClassVar,
    Concatenate,
    Generic,
    ParamSpec,
    Protocol,
    TypeVar,
    runtime_checkable,
)

from src.core.log import PROBLEM, message_text
from src.core.utils import disguise_as_print, print_is_suppressed
from src.gui.saved_state import (
    SavedProfile,
    decode_object,
    decode_value,
    encode_value,
    open_saved_profile,
)

# Keep Matplotlib on the same Qt binding as the rest of the app.
os.environ["QT_API"] = "pyside6"

import logging

import numpy as np
from PySide6.QtCore import (
    QByteArray,
    QEvent,
    QIODevice,
    QObject,
    QPoint,
    QRect,
    QSaveFile,
    QSignalBlocker,
    QSize,
    Qt,
    QThread,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QColor,
    QContextMenuEvent,
    QDesktopServices,
    QFocusEvent,
    QFont,
    QIcon,
    QImage,
    QIntValidator,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPalette,
    QPen,
    QPolygon,
    QResizeEvent,
    QTextCursor,
    QTextDocumentFragment,
    QValidator,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QAbstractSpinBox,
    QBoxLayout,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDockWidget,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLayout,
    QLayoutItem,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QSplitter,
    QStyle,
    QStyleOptionSpinBox,
    QTabWidget,
    QTextBrowser,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

log = logging.getLogger(__name__)

# --- Splitters ---


def vertical_splitter() -> QSplitter:
    return QSplitter(Qt.Orientation.Vertical)


def horizontal_splitter() -> QSplitter:
    return QSplitter(Qt.Orientation.Horizontal)


# --- Threads ---


class LoopThread:
    """Calls ``step`` over and over in its own QThread until ``quit``.

    Parameters
    ----------
    step
        Called in the thread; a result other than None goes to ``on_output``.
    on_output
        Receives the results in the GUI thread (queued signal).
    start_running
        False: paused until ``start``.
    """

    def __init__(
        self,
        step: Callable[[], object],
        on_output: Callable[[object], object] | None = None,
        start_running: bool = True,
    ) -> None:
        self._thread = QThread()
        self._worker = _LoopWorker(step)
        self._worker.moveToThread(self._thread)
        if on_output is not None:
            self._worker.data_out_signal.connect(on_output)
        self._thread.started.connect(self._worker.run)
        self._worker.paused = not start_running
        self._thread.start()

    def start(self) -> None:
        self._worker.paused = False

    def pause(self) -> None:
        self._worker.paused = True

    def quit(self) -> None:
        self._worker.exit_signal = True
        self._thread.quit()
        self._thread.wait()


# --- Widget building blocks ---


def refresh_widget_style(widget: QWidget) -> None:
    style = widget.style()
    if style is not None:
        style.unpolish(widget)
        style.polish(widget)
    widget.update()


def _place_label(
    owner: QWidget,
    widget: QWidget,
    label: str | QWidget | None = "",
    label_pos: str = "left",
    *,
    align: str | None = None,
) -> QLabel | None:
    """Lay out ``widget`` with ``label`` in ``owner``; returns a label made from text.

    Parameters
    ----------
    owner
        The composite widget; gets the layout.
    widget
        The input widget.
    label
        Text (becomes a word-wrapping QLabel), a widget, or ""/None for none.
    label_pos
        "left", "right", "top" or "bottom" of ``widget``.
    align
        Side ("left"/"right") a side-by-side pair keeps to; None lets ``widget`` expand.
    """
    layout = QVBoxLayout()
    layout.setContentsMargins(0, 0, 0, 0)
    made = QLabel(label) if isinstance(label, str) and label else None
    shown = made if made is not None else label
    if not isinstance(shown, QWidget):
        layout.addWidget(widget)
    elif label_pos in ("left", "right"):
        row = QHBoxLayout()
        if align is None:
            widget.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
            )
        if align == "right":
            row.addStretch()
        if isinstance(shown, QLabel):
            shown.setWordWrap(True)  # a narrow sidebar wraps it instead of cutting
        pair = (shown, widget) if label_pos == "left" else (widget, shown)
        for item in pair:
            row.addWidget(item)
        if align == "left":
            row.addStretch()
        layout.addLayout(row)
    else:
        if label_pos == "top":
            layout.addWidget(shown)
        layout.addWidget(widget)
        if label_pos == "bottom":
            layout.addWidget(shown)
    owner.setLayout(layout)
    return made


def _fit_spin_box_width(
    spin_box: QAbstractSpinBox, texts: list[str], *, padding: int, minimum: int
) -> None:
    """Size a number field for the numbers it will hold.

    Limits longer than 8 characters (e.g. ±1e9 meaning "no limit") don't count: the
    field fits the current value and short limits, plus room for 2 more digits.
    """
    current = texts[-1]
    expected = [text for text in texts[:-1] if len(text) <= 8] + [current + "00"]
    prefix_suffix = (
        spin_box.prefix() + spin_box.suffix()
        if isinstance(spin_box, (QSpinBox, QDoubleSpinBox))
        else ""
    )
    special = spin_box.specialValueText()
    metrics = spin_box.fontMetrics()
    width = max(
        metrics.horizontalAdvance(text + prefix_suffix) for text in [*expected, special]
    )
    # styles with wide step buttons (Windows 11) need more than the usual padding
    padding = max(padding, _spin_box_chrome(spin_box) + 12)
    spin_box.setFixedWidth(max(minimum, int(width + padding)))


def _spin_box_chrome(spin_box: QAbstractSpinBox) -> int:
    """Width of a spin box's frame and step buttons: all but its text field."""
    option = QStyleOptionSpinBox()
    spin_box.initStyleOption(option)  # with the field's current size
    field = spin_box.style().subControlRect(
        QStyle.ComplexControl.CC_SpinBox,
        option,
        QStyle.SubControl.SC_SpinBoxEditField,
        spin_box,
    )
    return spin_box.width() - field.width()


V = TypeVar("V")  # the value a ValueWidget holds
W = TypeVar("W", bound=QWidget)  # its input widget
P = ParamSpec("P")
R = TypeVar("R")
S = TypeVar("S", bound="ValueWidget[Any, Any]")
Q = TypeVar("Q", bound=QObject)  # a Qt class looked up by GuiStateStore._named


def _block_widget_signals(
    method: Callable[Concatenate[S, P], R],
) -> Callable[Concatenate[S, P], R]:
    """Run ``method`` with the input widget's signals blocked (no trigger)."""

    @functools.wraps(method)
    def wrapper(self: S, *args: P.args, **kwargs: P.kwargs) -> R:
        blocker = QSignalBlocker(self.widget)
        try:
            return method(self, *args, **kwargs)
        finally:
            del blocker  # ensures unblocking even on exception

    return wrapper


class ValueWidget(QWidget, Generic[V, W]):
    """A labeled input that holds a value of type ``V`` in its ``widget`` (type ``W``).

    The GUI state store finds these to save and restore them; ``trigger_function``
    gets the value whenever the user changes it.
    """

    widget: W
    label: QLabel | None = None
    trigger_function: Callable[[V], object] | None = None

    def __init__(
        self,
        restore_closed_state: bool = True,
        trigger_on_restored_state: bool = True,
        tooltip: str | None = None,
    ) -> None:
        super().__init__()
        self.restore_closed_state = restore_closed_state
        self.trigger_on_restored_state = trigger_on_restored_state
        if tooltip is not None:
            # the child class makes its widget after this
            QTimer.singleShot(0, lambda: self.widget.setToolTip(tooltip))

    def set_and_trigger(self, value: V) -> None:
        self.set(value)
        self.trigger()

    def set(self, value: V) -> None:
        raise NotImplementedError(f"{type(self).__name__} must implement set()")

    def get(self) -> V:
        raise NotImplementedError(f"{type(self).__name__} must implement get()")

    def trigger(self, *_signal_args: object) -> None:
        """Pass the current value to ``trigger_function`` (signal arguments ignored)."""
        if self.trigger_function is not None:
            self.trigger_function(self.get())


# --- Widgets ---

HOLD_SELECTION_S = 10.0  # selected numbers stand still for at most this long


class LiveLabel(QLabel):
    """Label with selectable text that may change often.

    A new text waits while something is selected, at most `HOLD_SELECTION_S`.
    """

    def __init__(self, text: str = "") -> None:
        super().__init__(text)
        self._waiting: str | None = None
        self._pressed = False
        self._release_timer = QTimer(self)
        self._release_timer.setSingleShot(True)
        self._release_timer.timeout.connect(self._release)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

    def setText(self, text: str) -> None:
        if self._pressed or self.hasSelectedText():
            self._waiting = text
            return
        self._waiting = None
        super().setText(text)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self._pressed = event.button() == Qt.MouseButton.LeftButton
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        super().mouseReleaseEvent(event)
        self._pressed = False
        if self.hasSelectedText():
            self._release_timer.start(round(HOLD_SELECTION_S * 1000))
        else:
            self._release()

    def focusOutEvent(self, event: QFocusEvent) -> None:
        super().focusOutEvent(event)
        if event.reason() != Qt.FocusReason.PopupFocusReason:  # its own menu
            self._release()

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        if self.hasSelectedText():
            super().contextMenuEvent(event)
        else:
            event.ignore()  # the menu of the panel it is in

    def _release(self) -> None:
        """Deselect and show the latest text."""
        self._release_timer.stop()
        self._pressed = False
        if self.hasSelectedText():
            self.setSelection(0, 0)
        if self._waiting is not None:
            self.setText(self._waiting)


class ColoredProgressBar(QWidget):
    # Internal scale factor: map float range to integers with this precision
    _SCALE = 10000
    label: None | QLabel

    def __init__(
        self,
        label_text: str = "",
        unit: str = "",
        min_val: float = 0.0,
        max_val: float = 100.0,
        label: bool = True,
        label_right: bool = True,
    ) -> None:
        super().__init__()

        self.min_val = float(min_val)
        self.max_val = float(max_val)
        self._current_float_val = self.min_val
        self._override_color: str | QColor | None = None
        self._last_style_key: str | None = None
        self.progress = _TickedProgressBar()
        # Map float range to integer range using scale factor
        self.progress.setRange(
            int(self.min_val * self._SCALE), int(self.max_val * self._SCALE)
        )
        self.progress.setValue(int(self.min_val * self._SCALE))
        self.progress.value_scale = self._SCALE
        self.progress.setTextVisible(False)  # hide default text inside bar

        layout = QHBoxLayout()
        self.label_text = label_text
        self.unit = unit
        if label:
            self.label = QLabel(f"{label_text} {unit}")
            if label_right:
                layout.addWidget(self.progress)
                layout.addWidget(self.label)
            else:
                layout.addWidget(self.label)
                layout.addWidget(self.progress)
        else:
            layout.addWidget(self.progress)
            self.label = None
        self.setLayout(layout)

    def set(self, value: float) -> None:
        value = float(value)
        self._current_float_val = value
        scaled = int(np.clip(value, self.min_val, self.max_val) * self._SCALE)
        if self._override_color is not None:  # e.g. marks a simulated source
            self.progress.set_fill(scaled)
            self._update_frame_style()
            self.progress.set_chunk_color(QColor(self._override_color))
            return
        # Clamped: the bar stops at the top/bottom while the label shows the real value.
        self.progress.set_fill(scaled)
        if self.label is not None:
            display = round(value, 2) if value != int(value) else int(value)
            self.label.setText(f"{self.label_text}{display}{self.unit}")
        self._update_color()

    def get(self) -> float:
        return self._current_float_val

    def get_fill_percent(self) -> float:
        lo = float(self.progress.minimum())
        hi = float(self.progress.maximum())
        v = float(self.progress.fill_value)
        if hi <= lo:
            return 0.0
        return float(np.clip((v - lo) / (hi - lo) * 100.0, 0.0, 100.0))

    def set_markers(self, markers: Iterable[Sequence[Any]]) -> None:
        """Marks on the bar: list of (value, color[, label]) in the bar's units."""
        self.progress.set_markers(
            [
                (int(np.clip(v, self.min_val, self.max_val) * self._SCALE), c, *label)
                for v, c, *label in markers
            ]
        )

    def set_override_color(self, color: str | QColor | None = None) -> None:
        """Fixed bar color instead of the value-dependent one (``None`` = normal)."""
        self._override_color = color
        self.set(self._current_float_val)

    def _jet_colormap(self, frac: float) -> QColor:
        """Return QColor from 0..1 using jet colormap"""
        frac = max(frac, 0)
        frac = min(frac, 1)

        if frac < 0.25:  # blue → cyan
            r = 0
            g = int(4 * frac * 255)
            b = 255
        elif frac < 0.5:  # cyan → green
            r = 0
            g = 255
            b = int((1 - 4 * (frac - 0.25)) * 255)
        elif frac < 0.75:  # green → yellow
            r = int(4 * (frac - 0.5) * 255)
            g = 255
            b = 0
        else:  # yellow → red
            r = 255
            g = int((1 - 4 * (frac - 0.75)) * 255)
            b = 0

        return QColor(r, g, b)

    def _update_color(self) -> None:
        frac = (self._current_float_val - self.min_val) / max(
            1e-9, self.max_val - self.min_val
        )
        self._update_frame_style()
        # The chunk is painted by the bar itself: changing a style sheet on every value
        # re-styles the widget each time, which made the whole GUI sluggish.
        self.progress.set_chunk_color(self._jet_colormap(frac))

    def _update_frame_style(self) -> None:
        palette = self.progress.palette()
        window_color = palette.color(QPalette.ColorRole.Window)
        text_color = palette.color(QPalette.ColorRole.WindowText)
        border_color = _blend_qcolors(
            window_color, text_color, 0.4 if window_color.value() < 128 else 0.22
        )
        border_css = _qcolor_to_css(border_color)
        if border_css == self._last_style_key:
            return
        self.setStyleSheet(f"""
            QProgressBar {{
                border: 1px solid {border_css};
                border-radius: 3px;
                text-align: center;
            }}
            QProgressBar::chunk {{
                background-color: transparent;
            }}
        """)
        self._last_style_key = border_css


class IntSelector(ValueWidget[int, "_IntSpinBox"]):
    """Integer field that commits on Enter or focus change and clamps to its limits."""

    def __init__(
        self,
        on_change: Callable[[int], object] | None = None,
        start_value: int = 0,
        min_int: int = -(2**31),
        max_int: int = 2**31 - 1,
        step: int = 1,
        label: str = "",
        label_pos: str = "left",
        restore_closed_state: bool = True,
        trigger_on_restored_state: bool = True,
    ) -> None:
        super().__init__(
            restore_closed_state=restore_closed_state,
            trigger_on_restored_state=trigger_on_restored_state,
        )
        self.widget = _IntSpinBox()

        self.trigger_function = on_change

        self.label = _place_label(self, self.widget, label, label_pos, align="left")

        self.set_maximum(max_int)
        self.set_minimum(min_int)
        self.set(start_value)
        # Connect after the limits: clamping the spin box's initial 0 to them would
        # otherwise call on_change before the owner finished building.
        self.widget.valueChanged.connect(self.trigger)

        self.widget.setSingleStep(step)
        self.widget.setWrapping(False)
        self.widget.setReadOnly(False)
        self.widget.setKeyboardTracking(False)  # commit on finish
        self.widget.setCorrectionMode(
            QAbstractSpinBox.CorrectionMode.CorrectToNearestValue
        )
        self.widget.lineEdit().installEventFilter(self)

        self.widget.valueChanged.connect(self._deselect_later)

        self.widget.lineEdit().setValidator(
            QIntValidator(-2147483648, 2147483647, self.widget)
        )
        self.widget.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.widget.valueChanged.connect(self._update_compact_min_width)
        self._update_compact_min_width()

    def _update_compact_min_width(self, *_signal_args: object) -> None:
        texts = [str(self.get_minimum()), str(self.get_maximum()), str(self.get())]
        # room for text, line-edit paddings, and spin buttons
        _fit_spin_box_width(self.widget, texts, padding=48, minimum=64)

    def set_maximum(self, value: int | None) -> None:
        if value is None:
            value = 2**31 - 1
        self.widget.setMaximum(value)
        self._update_compact_min_width()

    def set_minimum(self, value: int | None) -> None:
        if value is None:
            value = -(2**31)
        self.widget.setMinimum(value)
        self._update_compact_min_width()

    def get_maximum(self) -> int:
        return self.widget.maximum()

    def get_minimum(self) -> int:
        return self.widget.minimum()

    @_block_widget_signals
    def set(self, value: int) -> None:
        self.widget.setValue(int(value))
        self._update_compact_min_width()

    def get(self) -> int:
        return self.widget.value()

    def _deselect_later(self, *_signal_args: object) -> None:
        QTimer.singleShot(0, self.widget.lineEdit().deselect)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        """Deselect the number when the increment buttons are pressed."""
        if event.type() in (QEvent.Type.FocusIn, QEvent.Type.MouseButtonPress):
            QTimer.singleShot(0, self.widget.lineEdit().deselect)
        return super().eventFilter(obj, event)


class FloatSelector(ValueWidget[float, "_FloatSpinBox"]):
    """Float variant of IntSelector with the same compact behavior."""

    def __init__(
        self,
        on_change: Callable[[float], object] | None = None,
        start_value: float = 0.0,
        min_float: float = -1e12,
        max_float: float = 1e12,
        step: float = 0.1,
        decimals: int = 2,
        label: str = "",
        label_pos: str = "left",
        restore_closed_state: bool = True,
        trigger_on_restored_state: bool = True,
        empty_at_minimum: bool = False,
        select_all_on_focus: bool = False,
        compact: bool = False,
        significant_digits: int | None = None,
    ) -> None:
        super().__init__(
            restore_closed_state=restore_closed_state,
            trigger_on_restored_state=trigger_on_restored_state,
        )
        self._select_all_on_focus = select_all_on_focus
        self._compact = compact  # a narrow field without trailing zeros
        self.significant_digits = significant_digits
        self.has_step_buttons = False
        self.slider: _NoWheelSlider | None = None  # see add_slider
        self._slider_range: tuple[float, float] | None = None
        self._slider_log = False
        self._slider_steps = 1000
        self._widest_slider_text = ""  # longest text of any slider position
        self.widget = _FloatSpinBox(
            empty_at_minimum=empty_at_minimum,
            trim_zeros=compact,
            significant_digits=significant_digits,
        )

        self.trigger_function = on_change

        self.label = _place_label(self, self.widget, label, label_pos, align="left")

        self.widget.setDecimals(int(decimals))
        self.set_maximum(max_float)
        self.set_minimum(min_float)
        self.set(start_value)
        # Connected after the limits for the same reason as in IntSelector.
        self.widget.valueChanged.connect(self.trigger)

        self.widget.setSingleStep(float(step))
        self.widget.setWrapping(False)
        self.widget.setReadOnly(False)
        self.widget.setKeyboardTracking(False)
        self.widget.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.widget.setCorrectionMode(
            QAbstractSpinBox.CorrectionMode.CorrectToNearestValue
        )
        self.widget.lineEdit().installEventFilter(self)

        self.widget.valueChanged.connect(self._deselect_later)

        self.widget.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.widget.valueChanged.connect(self._update_compact_min_width)
        self._update_compact_min_width()

    def add_slider(
        self, steps: int = 1000, *, inline: bool = False
    ) -> "_NoWheelSlider":
        """A slider hidden until ``set_slider_range`` gives it a range.

        With a side label, ``inline`` puts the slider between the label and value.
        Dragging changes the value at once; the field still takes exact values."""
        slider = self.slider = _NoWheelSlider(Qt.Orientation.Horizontal)
        self._slider_steps = int(steps)
        slider.setRange(0, self._slider_steps)
        slider.valueChanged.connect(self._on_slider_moved)
        slider.hide()
        layout = self.layout()
        assert isinstance(layout, QVBoxLayout)  # made by _place_label
        item = layout.itemAt(0) if inline else None
        row = item.layout() if item is not None else None
        if isinstance(row, QHBoxLayout):
            row.insertWidget(1, slider, 1)
        else:
            self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
            self.setStyleSheet(
                "FloatSelector { border: 1px solid palette(mid); border-radius: 4px; }"
            )
            layout.setContentsMargins(6, 4, 6, 4)
            layout.setSpacing(4)
            layout.addWidget(slider)
        self.widget.valueChanged.connect(self._sync_slider)
        return slider

    def set_slider_range(
        self,
        limits: tuple[float, float] | None,
        logarithmic: bool = False,
        steps: int | None = None,
    ) -> None:
        """Set what the slider covers.

        Parameters
        ----------
        limits
            Lowest and highest value; None hides the slider.
        logarithmic
            Equal slider distances are equal factors (good for exposure times).
        steps
            Number of slider steps if only their values are possible; the buttons and
            arrow keys then move by one. None keeps the fine steps of ``add_slider``.
        """
        if self.slider is None:
            raise RuntimeError("call add_slider first")
        self._slider_log = logarithmic
        low, high = limits if limits is not None else (0.0, 0.0)
        if not high > low or (logarithmic and low <= 0):
            self._slider_range = None
            self.slider.hide()
            return
        self._slider_range = (float(low), float(high))
        with QSignalBlocker(self.slider):
            self.slider.setRange(0, steps or self._slider_steps)
            self.slider.setPageStep(max(1, self.slider.maximum() // 10))
        self.widget.step_function = self.step_by if steps else None
        if self._compact:
            positions = range(self.slider.maximum() + 1)
            self._widest_slider_text = max(
                (self._display_text(self._value_at(p)) for p in positions), key=len
            )
            self._update_compact_min_width()
        self.slider.show()
        self._sync_slider()

    def add_step_buttons(self, on_step: Callable[[int], object] | None = None) -> None:
        """Small − and + buttons around the field; holding one repeats the step.

        ``on_step`` gets -1 or 1 instead of `step_by` (for a copy of another field).
        """
        layout = self.layout()
        assert isinstance(layout, QVBoxLayout)  # made by _place_label
        index = layout.indexOf(self.widget)
        if index >= 0:  # alone in its line: make room beside it
            row = QHBoxLayout()
            layout.removeWidget(self.widget)
            row.addWidget(self.widget)
            row.addStretch()
            layout.insertLayout(index, row)
        else:
            item = layout.itemAt(0)
            side_row = item.layout() if item is not None else None
            assert isinstance(side_row, QHBoxLayout)
            row = side_row
        row.setSpacing(2)
        position = row.indexOf(self.widget)
        for text, direction, offset in (("−", -1, 0), ("+", 1, 2)):
            button = QToolButton()
            button.setText(text)
            button.setAutoRepeat(True)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setAccessibleName("Decrease" if direction < 0 else "Increase")
            button.setToolTip(button.accessibleName())
            button.clicked.connect(
                functools.partial(self._on_step_button, on_step, direction)
            )
            row.insertWidget(position + offset, button)
        self.has_step_buttons = True

    def step_by(self, direction: int) -> None:
        """One step up (1) or down (-1).

        On a logarithmic slider 20 %, but at least one slider position; else the step.
        """
        value = self.get()
        if self._slider_log and value > 0:
            # at least one unit of the last decimal, else small values never change
            factor = 1.2
            if self.slider is not None and self._slider_range is not None:
                low, high = self._slider_range
                factor = max(factor, (high / low) ** (1 / self.slider.maximum()))
            change = max((factor - 1) * value, 10.0 ** -self.widget.decimals())
            new = value + change if direction > 0 else value - change / factor
        else:
            new = value + direction * self.widget.effective_step(direction)
        if self._slider_range is not None:  # but a typed value may lie beyond it
            low, high = self._slider_range
            new = min(max(new, min(low, value)), max(high, value))
        self.set_and_trigger(new)

    def _on_step_button(
        self,
        on_step: Callable[[int], object] | None,
        direction: int,
        _checked: bool = False,
    ) -> None:
        (on_step or self.step_by)(direction)

    def _on_slider_moved(self, position: int) -> None:
        if self._slider_range is not None:
            self.set_and_trigger(self._value_at(position))

    def _value_at(self, position: int) -> float:
        """Value of a slider position."""
        assert self.slider is not None and self._slider_range is not None
        low, high = self._slider_range
        fraction = position / self.slider.maximum()
        if self._slider_log:
            return low * (high / low) ** fraction
        return low + (high - low) * fraction

    def _sync_slider(self, *_signal_args: object) -> None:
        if self.slider is None or self._slider_range is None:
            return
        low, high = self._slider_range
        value = min(max(self.get(), low), high)
        if self._slider_log:
            fraction = math.log(value / low) / math.log(high / low)
        else:
            fraction = (value - low) / (high - low)
        blocker = QSignalBlocker(self.slider)
        self.slider.setValue(round(fraction * self.slider.maximum()))
        del blocker

    def trigger(self, *_signal_args: object) -> None:
        if self.significant_digits is not None:
            value = self.get()
            rounded = float(format(value, f".{self.significant_digits}g"))
            if self._slider_range is not None:
                low, high = self._slider_range
                # Keep values selected within the slider range within both limits.
                if low <= value <= high:
                    rounded = min(max(rounded, low), high)
            if rounded != value:
                self.set(rounded)
        super().trigger()

    def _display_text(self, value: float) -> str:
        return self.widget.textFromValue(float(value))

    def _update_compact_min_width(self, *_signal_args: object) -> None:
        texts = [
            self._display_text(self.get_minimum()),
            self._display_text(self.get_maximum()),
            self._display_text(self.get()),
        ]
        if self._compact:
            # as wide as with all decimals: the width stays while the slider moves
            if self.significant_digits is None:
                texts[-1] = f"{self.get():.{self.widget.decimals()}f}"
            suffix = self.widget.suffix()
            text_width = max(
                self.widget.fontMetrics().horizontalAdvance(text + suffix)
                for text in (texts[-1], self._widest_slider_text)
            )
            # the rest: the margins and cursor of the text field
            self.widget.setFixedWidth(text_width + _spin_box_chrome(self.widget) + 14)
            return
        _fit_spin_box_width(self.widget, texts, padding=24, minimum=48)

    def set_maximum(self, value: float) -> None:
        self.widget.setMaximum(float(value))
        self._update_compact_min_width()

    def set_minimum(self, value: float) -> None:
        self.widget.setMinimum(float(value))
        self._update_compact_min_width()

    def get_maximum(self) -> float:
        return self.widget.maximum()

    def get_minimum(self) -> float:
        return self.widget.minimum()

    @_block_widget_signals
    def set(self, value: float) -> None:
        self.widget.setValue(float(value))
        self._update_compact_min_width()
        self._sync_slider()

    def get(self) -> float:
        return float(self.widget.value())

    def _deselect_later(self, *_signal_args: object) -> None:
        QTimer.singleShot(0, self.widget.lineEdit().deselect)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() in (QEvent.Type.FocusIn, QEvent.Type.MouseButtonPress):
            editor = self.widget.lineEdit()
            select = editor.selectAll if self._select_all_on_focus else editor.deselect
            QTimer.singleShot(0, select)
        elif event.type() == QEvent.Type.FontChange:
            QTimer.singleShot(0, self._update_compact_min_width)
        return super().eventFilter(obj, event)


def message_color(line: str) -> str | None:
    """Errors red, warnings and problems orange, None: the normal text color."""
    lowered = line.strip().lower()
    if re.match(r"(\[error\]|error\b|traceback|\w+(error|exception)\b:)", lowered):
        return _ERROR_COLOR
    if re.match(r"(\[warning\]|\[problem\]|warning\b)", lowered):
        return _WARNING_COLOR
    return None


class OutputTerminal(QWidget):
    """Display messages and optionally mirror print calls."""

    # signal for thread safety for external log call
    _append_log_signal = Signal(str, bool)
    message_changed = Signal(str)

    def __init__(
        self,
        label: str = "",
        label_pos: str = "left",
        copy_prints_to_log: bool = True,
        max_history: int = 10_000,
        min_lines: int = 8,
    ) -> None:
        super().__init__()

        self.enable_logging = True
        self.min_lines = min_lines

        self.widget = QTextBrowser()
        self.widget.setReadOnly(True)
        self._follow_messages = True
        scrollbar = self.widget.verticalScrollBar()
        scrollbar.valueChanged.connect(self._on_message_scroll)
        scrollbar.rangeChanged.connect(self._on_message_range_changed)
        self._update_minimum_height()
        self.widget.setOpenExternalLinks(False)
        self.widget.setOpenLinks(False)
        self.widget.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
            | Qt.TextInteractionFlag.LinksAccessibleByMouse
        )
        self.widget.anchorClicked.connect(self._on_anchor_clicked)

        self.max_history = max_history  # number of lines to keep
        self._in_error_block = False

        self.clear_button = QToolButton()
        self.clear_button.setText("Clear")
        self.clear_button.setToolTip("Clear the messages")
        self.clear_button.setAutoRaise(True)
        self.clear_button.clicked.connect(self.clear)
        self.wrap_button = QToolButton()
        self.wrap_button.setText("Wrap")
        self.wrap_button.setToolTip(
            "Wrap long messages onto the next line (off: scroll sideways)"
        )
        self.wrap_button.setAutoRaise(True)
        self.wrap_button.setCheckable(True)
        self.wrap_button.toggled.connect(self.set_line_wrap)
        self.set_line_wrap(False)

        self.label = _place_label(self, self.widget, label, label_pos)
        layout = self.layout()
        assert isinstance(layout, QVBoxLayout)  # made by _place_label
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.addWidget(QLabel("Messages"))
        header.addStretch(1)
        header.addWidget(self.wrap_button)
        header.addWidget(self.clear_button)
        layout.insertLayout(0, header)

        # signal for thread safety for external log call
        self._append_log_signal.connect(
            self._append_log, type=Qt.ConnectionType.QueuedConnection
        )

        self._print_hook: Callable[..., None] | None = None
        self.builtins_original_print = builtins.print
        if copy_prints_to_log:

            def _print_and_log(
                *args: object, **kwargs: Any
            ) -> None:  # print's keywords
                if print_is_suppressed():
                    return
                sep = kwargs.pop("sep", " ")
                end = kwargs.pop("end", "\n")
                file = kwargs.pop("file", None)
                fl = kwargs.pop("flush", False)
                self.log(
                    *args,
                    sep=" " if sep is None else sep,
                    end="\n" if end is None else end,
                    stream=sys.stdout if file is None else file,
                )
                self.builtins_original_print(
                    *args, sep=sep, end=end, file=file, flush=fl
                )

            disguise_as_print(_print_and_log)
            self._print_hook = _print_and_log
            builtins.print = self._print_hook
        # the app's messages (logging); print() above still catches other output
        self._log_handler = _TerminalLogHandler(self)
        root = logging.getLogger()
        root.addHandler(self._log_handler)
        if root.getEffectiveLevel() > logging.INFO:
            root.setLevel(logging.INFO)

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._update_minimum_height()

    def set_line_wrap(self, wrap: bool) -> None:
        """Wrap long lines at the widget's width, or keep them on one line."""
        self.widget.setLineWrapMode(
            QTextEdit.LineWrapMode.WidgetWidth
            if wrap
            else QTextEdit.LineWrapMode.NoWrap
        )
        if self.wrap_button.isChecked() != wrap:
            self.wrap_button.setChecked(wrap)

    def height_for_lines(self, lines: int) -> int:
        """Height of the whole terminal (title row included) showing ``lines`` lines."""
        header = self.clear_button.sizeHint().height()
        layout = self.layout()
        spacing = max(0, layout.spacing()) if layout is not None else 0
        return header + spacing + self._text_height(lines)

    def _update_minimum_height(self) -> None:
        """Reserve full text lines even when the horizontal scrollbar appears."""
        self.widget.setMinimumHeight(self._text_height(self.min_lines))

    def _text_height(self, lines: int) -> int:
        line = self.widget.fontMetrics().lineSpacing()
        frame = 2 * self.widget.frameWidth() + 2 * int(
            self.widget.document().documentMargin()
        )
        scrollbar = self.widget.horizontalScrollBar().sizeHint().height()
        return line * lines + frame + scrollbar

    def _on_message_scroll(self, value: int) -> None:
        self._follow_messages = value == self.widget.verticalScrollBar().maximum()

    def _on_message_range_changed(self, low: int, high: int) -> None:
        if low == high:
            self._follow_messages = True
        if self._follow_messages:
            self.widget.verticalScrollBar().setValue(high)

    def _append_log(self, html: str, show_in_status: bool) -> None:
        # runs on GUI thread
        self.widget.append(html)
        if show_in_status:
            message = QTextDocumentFragment.fromHtml(html).toPlainText().strip()
            if message:
                self.message_changed.emit(message)
        document = self.widget.document()
        if self.max_history and document.blockCount() > self.max_history:
            # Removing lines at the top lays out the whole text again (slow), so a tenth
            # goes at once instead of one line per new one.
            extra = document.blockCount() - self.max_history + self.max_history // 10
            cursor = QTextCursor(document)
            cursor.movePosition(
                QTextCursor.MoveOperation.NextBlock,
                QTextCursor.MoveMode.KeepAnchor,
                extra,
            )
            cursor.removeSelectedText()

    def _on_anchor_clicked(self, url: QUrl) -> None:
        try:
            # Open local files directly on Windows; otherwise let Qt handle the link.
            local_path = url.toLocalFile()
            if local_path and sys.platform == "win32":
                os.startfile(local_path)
                return
            QDesktopServices.openUrl(url)
        except OSError:
            return  # keep the GUI stable if the file can't be opened

    def log(
        self,
        *parts: object,
        sep: str = " ",
        end: str = "\n",
        color: str | None = None,
        bold: bool = False,
        bg: str | None = None,
        warn: bool = False,
        stream: object = None,
    ) -> None:
        if not self.enable_logging:
            return

        text = str(sep).join([str(part) for part in parts]) + str(end)

        if warn:
            if color is None:
                color = "white"
            if bg is None:
                bg = "red"

        prefix, postfix = _print_affixes(stream)
        lines = text.split("\n")
        show_in_status = True
        for i, line in enumerate(lines):
            if i == len(lines) - 1 and line == "":
                break
            style = ""
            line_color = color or self._auto_color(line)
            if line_color:
                style += f"color: {line_color};"
            if bg:
                style += f"background-color: {bg};"
            line_end = postfix if i < len(lines) - 1 else ""
            html = f"<span style='{style}'>{prefix}{line}{line_end}</span>"
            if bold:
                html = f"<b>{html}</b>"

            if i == len(lines) - 1:
                html += "<br>"
            has_text = bool(line.strip())
            self._append_log_signal.emit(html, show_in_status and has_text)
            if has_text:
                show_in_status = False

    def clear(self) -> None:
        self.widget.clear()
        self.message_changed.emit("")

    def _auto_color(self, line: str) -> str | None:
        """The color of `message_color`; a traceback block stays red."""
        color = message_color(line)
        if color == _ERROR_COLOR:
            self._in_error_block = True
        elif self._in_error_block and (line.startswith((" ", "=")) or not line.strip()):
            color = _ERROR_COLOR
        else:
            self._in_error_block = False
        return color

    def closeEvent(self, event: QCloseEvent) -> None:
        logging.getLogger().removeHandler(self._log_handler)
        if builtins.print is self._print_hook:
            builtins.print = self.builtins_original_print
        super().closeEvent(event)


class Dropdown(ValueWidget[str, "_PopupComboBox"]):
    def __init__(
        self,
        values: Iterable[str] = (),
        on_select_function: Callable[[str], object] | None = None,
        label: str = "",
        label_pos: str = "left",
        restore_closed_state: bool = True,
        trigger_on_restored_state: bool = True,
    ) -> None:
        super().__init__(
            restore_closed_state=restore_closed_state,
            trigger_on_restored_state=trigger_on_restored_state,
        )

        self.trigger_function = on_select_function

        self.widget = _PopupComboBox()
        self.widget.setEditable(False)
        # as wide as the space allows, down to a few characters (long entries elide)
        self.widget.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.widget.setMinimumContentsLength(6)
        self.widget.addItems(list(values))
        if on_select_function is not None:
            self.widget.currentTextChanged.connect(on_select_function)

        self.label = _place_label(self, self.widget, label, label_pos)

    def refresh_values_on_open(self, get_values: Callable[[], Iterable[str]]) -> None:
        self.widget.before_popup = lambda: self.set_values(get_values())

    def preview_on_highlight(self, callback: Callable[[str], object]) -> None:
        self.widget.textHighlighted.connect(callback)

    @_block_widget_signals
    def set(self, value: str) -> None:
        self.widget.setCurrentText(value)

    def get(self) -> str:
        return self.widget.currentText()

    @_block_widget_signals
    def set_values(self, values: Iterable[str]) -> None:
        current = self.get()
        self.widget.clear()
        self.widget.addItems(list(values))
        self.widget.setCurrentText(current)


class SourceDropdown(ValueWidget[str, "_PopupComboBox"]):
    """Dropdown whose entries come from ``list_function() -> [(key, description), ...]``,
    refreshed each time it opens (e.g. connected cameras). ``get()`` returns the key."""

    def __init__(
        self,
        list_function: Callable[[], Iterable[tuple[str, str]]],
        on_change: Callable[[str], object] | None = None,
        empty_text: str = "Nothing selected",
        label: str = "",
    ) -> None:
        super().__init__()
        self.list_function = list_function
        self.trigger_function = on_change
        self.empty_text = empty_text
        self._last_triggered: str | None = None
        self.widget = _PopupComboBox()
        self.widget.setMaxVisibleItems(20)
        self.widget.activated.connect(self.trigger)
        self.widget.before_popup = self._list_entries
        self.set("")
        self.label = _place_label(self, self.widget, label, "top")

    @_block_widget_signals
    def set(self, value: str | None) -> None:
        value = str(value or "")
        self.widget.clear()
        self.widget.addItem(self.empty_text, "")
        if value:
            descriptions = dict(self._entries())
            self.widget.addItem(descriptions.get(value, f"{value} (not found)"), value)
            self.widget.setCurrentIndex(1)

    def get(self) -> str:
        return str(self.widget.currentData() or "")

    def forget_last_trigger(self) -> None:
        """The next pick triggers even if it is the same entry as last time."""
        self._last_triggered = None

    def trigger(self, *_signal_args: object) -> None:
        value = self.get()
        if value != self._last_triggered:
            self._last_triggered = value
            if self.trigger_function is not None:
                self.trigger_function(value)

    def _entries(self) -> list[tuple[str, str]]:
        try:
            return list(self.list_function())
        except Exception:
            log.exception("Could not list the entries")
            return []

    def _list_entries(self) -> None:
        """Fill the list with the current entries (when it opens)."""
        current = self.get()
        entries = self._entries()  # slow: the old entries stay meanwhile
        if current and current not in dict(entries):
            # dropping the selection would make the copies of this setting reset the
            # open list
            entries.append((current, f"{current} (not found)"))
        self.widget.blockSignals(True)
        self.widget.clear()
        self.widget.addItem(self.empty_text, "")
        for key, description in entries:
            self.widget.addItem(description, key)
            if key == current:
                self.widget.setCurrentIndex(self.widget.count() - 1)
        self.widget.blockSignals(False)


class CollapsibleSection(ValueWidget[bool, QToolButton]):
    """Titled group of widgets that folds away with a click. ``get()`` = expanded.

    Nested in another section, a group of at most `FIXED_MAX_ENTRIES` entries stays
    open (folding so few settings away saves no room) unless ``foldable``.
    """

    FIXED_MAX_ENTRIES = 3

    def __init__(
        self,
        title: str,
        *widgets: QWidget | QLayout,
        expanded: bool = True,
        tooltip: str | None = None,
        foldable: bool = False,
    ) -> None:
        super().__init__(trigger_on_restored_state=False)
        self.setObjectName(f"section_{title}")
        self._foldable = foldable  # stays foldable however few entries it has
        self.title = title
        self.toggle = QToolButton()
        self.toggle.setText(literal_ampersands(title))
        self.toggle.setCheckable(True)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._style_header(nested=False)
        self.toggle.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        if tooltip:
            self.toggle.setToolTip(tooltip)
        self.toggle.toggled.connect(self._apply_expanded)
        # only for the user's clicks, and once the opened content has its size
        self.toggle.clicked.connect(
            lambda: QTimer.singleShot(0, self, self._scroll_into_view)
        )
        self.widget = self.toggle
        self.fixed = False  # always open, see the class docstring
        self.content = QWidget()
        self.content.setObjectName("section_content")
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(6, 0, 0, 2)
        self.content_layout.setSpacing(2)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        layout.addWidget(self.toggle)
        layout.addWidget(self.content)
        self.add(*widgets)
        self.set(expanded)

    def add(self, *widgets: QWidget | QLayout) -> None:
        for widget in widgets:
            if isinstance(widget, CollapsibleSection):
                widget._nest()
            if isinstance(widget, QWidget):
                self.content_layout.addWidget(widget)
            else:
                self.content_layout.addLayout(widget)

    def set(self, value: bool | str) -> None:
        expanded = (
            str(value).lower() in ("true", "1")
            if isinstance(value, str)
            else bool(value)
        )
        if self.fixed:
            expanded = True
        self.toggle.setChecked(expanded)
        self._apply_expanded(expanded)

    def get(self) -> bool:
        return self.fixed or self.toggle.isChecked()

    def _nest(self) -> None:
        """Style as a group inside another section; few entries stay open."""
        self._style_header(nested=True)
        # a line along the left edge shows which settings belong to the group
        self.content.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.content.setStyleSheet(
            "QWidget#section_content { border-left: 2px solid palette(mid); }"
        )
        self.content_layout.setContentsMargins(8, 2, 0, 4)
        if self._foldable or self.content_layout.count() > self.FIXED_MAX_ENTRIES:
            return
        self.fixed = True
        self.set(True)
        self.toggle.setCheckable(False)
        self.toggle.setArrowType(Qt.ArrowType.NoArrow)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.toggle.setStyleSheet(
            "QToolButton { background: transparent; color: palette(window-text); "
            "border: none; font-weight: 600; padding: 4px 0 0 0; text-align: left; }"
        )

    def _style_header(self, *, nested: bool) -> None:
        background = "window" if nested else "midlight"
        weight = 500 if nested else 700
        self.toggle.setStyleSheet(
            f"QToolButton {{ background: palette({background}); color: palette(window-text); "
            f"border: 1px solid palette(mid); border-radius: 3px; font-weight: {weight}; "
            "padding: 2px 5px; text-align: left; }"
            "QToolButton:hover { background: palette(highlight); "
            "color: palette(highlighted-text); }"
        )

    def _apply_expanded(self, expanded: bool) -> None:
        if not self.fixed:
            self.toggle.setArrowType(
                Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow
            )
        self.content.setVisible(bool(expanded))

    def _scroll_into_view(self) -> None:
        """Scroll down to show the start of the opened content if it is out of sight."""
        area = self.parentWidget()
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area is None or not self.content.isVisible():
            return
        viewport = area.viewport()
        top = self.content.mapTo(viewport, QPoint(0, 0)).y()
        # a little is enough to see that it opened: the header stays near the mouse
        shown = min(self.content.height(), round(0.4 * viewport.height()))
        bar = area.verticalScrollBar()
        bar.setValue(bar.value() + max(0, top + shown - viewport.height()))


class Button(QWidget):
    """Push button with an optional label and a "running" look for long actions."""

    def __init__(
        self,
        on_click_function: Callable[[], object],
        text: str,
        label: str = "",
        label_pos: str = "left",
        tooltip: str | None = None,
    ) -> None:
        super().__init__()

        self.on_click_function = on_click_function
        self._idle_text = str(text)
        self._running = False
        self._enabled_before_running = True
        self._stylesheet_before_running = ""

        self.widget = QPushButton(text)
        self.widget.clicked.connect(self._on_clicked)

        if tooltip is not None:
            self.widget.setToolTip(tooltip)

        self.label = _place_label(self, self.widget, label, label_pos)

    def _on_clicked(self, _checked: bool) -> None:
        self.on_click_function()

    def set_running_appearance(self, text: str | None = None) -> None:
        if self._running:
            if text is not None:
                self.widget.setText(str(text))
            return
        self._running = True
        self._enabled_before_running = self.widget.isEnabled()
        self._stylesheet_before_running = self.widget.styleSheet()
        self.widget.setText(str(text) if text is not None else f"{self._idle_text}...")
        self.widget.setStyleSheet(_palette_running_button_stylesheet(self.widget))
        self.widget.setEnabled(False)
        refresh_widget_style(self.widget)

    def stop_running_appearance(self) -> None:
        if not self._running:
            return
        self._running = False
        self.widget.setText(self._idle_text)
        self.widget.setStyleSheet(self._stylesheet_before_running)
        self.widget.setEnabled(self._enabled_before_running)
        refresh_widget_style(self.widget)

    def start_running_appearance(self, text: str | None = None) -> None:
        self.set_running_appearance(text=text)


class RadioButtons(ValueWidget[int | None, QWidget]):
    """Exclusive choice; the value is the index of the checked button."""

    def __init__(
        self,
        on_change: Callable[[int | None], object] | None = None,
        button_labels: Sequence[object] | None = None,
        rows: int = 1,
        columns: int = 1,
        start_value: int | None = None,
        label: str = "",
        label_pos: str = "left",
        restore_closed_state: bool = True,
        trigger_on_restored_state: bool = True,
    ) -> None:
        super().__init__(
            restore_closed_state=restore_closed_state,
            trigger_on_restored_state=trigger_on_restored_state,
        )
        if button_labels is None:
            raise ValueError("button_labels is required")

        self.rows = int(rows)
        self.columns = int(columns)
        self.button_labels = [str(elem) for elem in button_labels]
        if self.rows <= 0 or self.columns <= 0:
            raise ValueError("rows and columns must be positive integers")
        if len(self.button_labels) == 0:
            raise ValueError("button_labels must contain at least one label")
        if len(self.button_labels) > self.rows * self.columns:
            raise ValueError("button_labels contains more entries than rows * columns")

        self.trigger_function = on_change

        self.widget = QWidget()
        self.widget.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )
        layout: FlowLayout | QGridLayout
        if self.rows == 1:
            layout = FlowLayout(self.widget, spacing=10)  # wraps in a narrow sidebar
            preferred = QSizePolicy.Policy.Preferred
            policy = QSizePolicy(preferred, preferred)
            policy.setHeightForWidth(True)  # Fixed would keep the height of one row
            self.widget.setSizePolicy(policy)
        else:
            layout = QGridLayout(self.widget)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setHorizontalSpacing(12)
            layout.setVerticalSpacing(4)

        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: list[QRadioButton] = []
        self.buttons_by_id: dict[int, QRadioButton] = {}
        for flat_idx, button_label in enumerate(self.button_labels):
            button_id = flat_idx
            button = QRadioButton(button_label)
            button.toggled.connect(self._on_button_toggled)
            if isinstance(layout, QGridLayout):
                row, column = divmod(flat_idx, self.columns)
                layout.addWidget(button, row, column)
            else:
                layout.addWidget(button)
            self.group.addButton(button, button_id)
            self.buttons.append(button)
            self.buttons_by_id[button_id] = button

        if start_value is None:
            start_value = 0
        self.set(start_value)

        self.label = _place_label(self, self.widget, label, label_pos)

    def _on_button_toggled(self, checked: bool) -> None:
        if checked:
            self.trigger()

    def get(self) -> int | None:
        checked_id = self.group.checkedId()
        return None if checked_id == -1 else checked_id

    def get_text(self) -> str:
        button = self.group.checkedButton()
        return button.text() if button is not None else ""

    def set(self, value: int | str | None) -> None:
        if value is None:
            return
        try:
            button = self.buttons_by_id.get(int(value))
        except (TypeError, ValueError):
            return
        if button is None:
            return
        blockers = [QSignalBlocker(elem) for elem in self.buttons]
        try:
            button.setChecked(True)
        finally:
            del blockers


class ChoiceRow(ValueWidget[int, QWidget]):
    """A label and one untitled radio button per column; the value is the column.

    Rows stacked under a ``ChoiceHeader`` with the same ``choices`` form a table, e.g.
    where each of several items is shown.

    Parameters
    ----------
    on_change
        Gets the chosen column index.
    choices
        Column titles: the buttons' tooltips and accessible names.
    label
        Text left of the buttons.
    start_value
        Column chosen at first.
    """

    CELL_WIDTH = 48  # px per column, shared with ChoiceHeader so the columns line up

    def __init__(
        self,
        on_change: Callable[[int], object] | None,
        choices: Sequence[str],
        label: str,
        start_value: int = 0,
    ) -> None:
        super().__init__()
        self.choices = list(choices)
        self.widget = QWidget()
        cells = QHBoxLayout(self.widget)
        cells.setContentsMargins(0, 0, 0, 0)
        cells.setSpacing(0)
        self.group = QButtonGroup(self)
        self.buttons: list[QRadioButton] = []
        for index, choice in enumerate(self.choices):
            button = QRadioButton()
            button.setToolTip(choice)
            button.setAccessibleName(f"{label}: {choice}")
            button.toggled.connect(self._on_button_toggled)
            cell = QWidget()
            cell.setFixedWidth(self.CELL_WIDTH)
            cell_layout = QHBoxLayout(cell)
            cell_layout.setContentsMargins(0, 0, 0, 0)
            cell_layout.addWidget(button, 0, Qt.AlignmentFlag.AlignHCenter)
            cells.addWidget(cell)
            self.group.addButton(button, index)
            self.buttons.append(button)
        self.set(start_value)
        self.trigger_function = on_change
        self.label = QLabel(label)
        self.label.setWordWrap(True)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        row.addWidget(self.label, 1)
        row.addWidget(self.widget)

    def _on_button_toggled(self, checked: bool) -> None:
        if checked:
            self.trigger()

    def get(self) -> int:
        return max(0, self.group.checkedId())

    def set(self, value: int | str) -> None:
        try:
            button = self.buttons[int(value)]
        except (IndexError, TypeError, ValueError):
            return
        blockers = [QSignalBlocker(button) for button in self.buttons]
        try:
            button.setChecked(True)
        finally:
            del blockers


class ChoiceHeader(QWidget):
    """Column titles above ``ChoiceRow`` rows with the same choices."""

    def __init__(self, choices: Sequence[str]) -> None:
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addStretch(1)
        for choice in choices:
            title = QLabel(choice)
            title.setAlignment(Qt.AlignmentFlag.AlignCenter)
            title.setFixedWidth(ChoiceRow.CELL_WIDTH)
            row.addWidget(title)


class Checkbox(ValueWidget[bool, QCheckBox]):
    def __init__(
        self,
        on_change: Callable[[bool], object] | None = None,
        label: str = "",
        label_pos: str = "right",
        align: str | None = "left",
        start_value: bool = False,
        restore_closed_state: bool = True,
        trigger_on_restored_state: bool = True,
    ) -> None:
        super().__init__(
            restore_closed_state=restore_closed_state,
            trigger_on_restored_state=trigger_on_restored_state,
        )
        self.widget = QCheckBox()
        self.widget.stateChanged.connect(self.trigger)
        self.set(start_value)

        self.trigger_function = on_change

        self.label = _place_label(self, self.widget, label, label_pos, align=align)

    @_block_widget_signals
    def set(self, value: bool | str) -> None:
        checked = (
            value.strip().lower() in ("true", "1")
            if isinstance(value, str)
            else bool(value)
        )
        self.widget.setChecked(checked)

    def get(self) -> bool:
        return bool(self.widget.isChecked())


class FilePathSelector(ValueWidget[str, QPushButton]):
    """A path field with a button that opens a file dialog."""

    def __init__(
        self,
        start_value: str | Path | None = None,
        label: str = "Select File",
        box_pos: str = "bottom",
        read_only_textbox: bool = False,
        placeholder_text: str = "",
        trigger_function: Callable[[str], object] | None = None,
        restore_closed_state: bool = True,
        trigger_on_restored_state: bool = True,
    ) -> None:
        super().__init__(
            restore_closed_state=restore_closed_state,
            trigger_on_restored_state=trigger_on_restored_state,
        )

        self._dialog_title = label
        self.trigger_function = trigger_function

        self.widget = QPushButton(label)
        self.widget.clicked.connect(self._on_open_file_path_menu)

        self.path_box = QLineEdit()
        self.path_box.setPlaceholderText(placeholder_text)
        if read_only_textbox:
            self.path_box.setReadOnly(True)
        if trigger_function is not None:
            self.path_box.textChanged.connect(trigger_function)

        if start_value is not None:
            self.set(start_value)

        _place_label(self, self.widget, label=self.path_box, label_pos=box_pos)

    def _on_open_file_path_menu(self, _checked: bool) -> None:
        path, _ = QFileDialog.getOpenFileName(self, self._dialog_title)
        if path:  # empty if the dialog was cancelled
            self.path_box.setText(path)

    def set(self, value: str | Path) -> None:
        self.path_box.setText(str(value))

    def get(self) -> str:
        return self.path_box.text()


# --- Layouts, sidebar, settings store and windows ---


def complete_order(saved: Iterable[str], keys: Iterable[str]) -> list[str]:
    """Restore known entries in order and append any newly available entries."""
    keys = list(keys)
    return list(dict.fromkeys([*(key for key in saved if key in keys), *keys]))


def edit_item_order(
    parent: QWidget,
    title: str,
    labels: Mapping[str, str],
    order: Iterable[str],
    checked: Collection[str] | None = None,
) -> list[str] | None:
    """Return a reordered list of keys, or None if the dialog was cancelled.

    ``checked``: the items get check boxes (these keys checked) and only the checked
    keys are returned.
    """
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.resize(420 if checked is not None else 340, 480)
    items = QListWidget()
    items.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
    for key in order:
        item = QListWidgetItem(labels[key], items)
        item.setData(Qt.ItemDataRole.UserRole, key)
        if checked is not None:
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked if key in checked else Qt.CheckState.Unchecked
            )
    items.setCurrentRow(0)
    layout = QVBoxLayout(dialog)
    layout.addWidget(
        QLabel(
            "Check the items to show and drag them to reorder."
            if checked is not None
            else "Drag items to reorder them."
        )
    )
    layout.addWidget(items)
    controls = QHBoxLayout()

    def move(offset: int) -> None:
        row = items.currentRow()
        target = row + offset
        if row >= 0 and 0 <= target < items.count():
            items.insertItem(target, items.takeItem(row))
            items.setCurrentRow(target)

    for text, offset in (("Move up", -1), ("Move down", 1)):
        button = QPushButton(text)
        button.clicked.connect(lambda _checked=False, offset=offset: move(offset))
        controls.addWidget(button)
    layout.addLayout(controls)
    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
    )
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    if dialog.exec() == QDialog.DialogCode.Accepted:
        return [
            items.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(items.count())
            if checked is None or items.item(i).checkState() == Qt.CheckState.Checked
        ]
    return None


class DockArea(QMainWindow):
    """Embedded dock layout that permits movement within the owning window.

    ``tabs=False``: panels can only be placed beside each other, never stacked as tabs.
    """

    def __init__(self, tabs: bool = True) -> None:
        super().__init__()
        self.setWindowFlags(Qt.WindowType.Widget)
        options = QMainWindow.DockOption.AllowNestedDocks
        if tabs:
            options |= QMainWindow.DockOption.AllowTabbedDocks
        self.setDockOptions(options)
        self.setTabPosition(
            Qt.DockWidgetArea.AllDockWidgetAreas, QTabWidget.TabPosition.North
        )

    def createPopupMenu(self) -> QMenu | None:
        return None  # The default menu can hide docks.

    def add_panel(
        self,
        name: str,
        title: str,
        widget: QWidget,
        area: Qt.DockWidgetArea = Qt.DockWidgetArea.LeftDockWidgetArea,
    ) -> QDockWidget:
        dock = QDockWidget(title, self)
        dock.setObjectName(name)
        dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable)
        dock.setWidget(widget)
        self.addDockWidget(area, dock)
        return dock


class FlowLayout(QLayout):
    """Row of widgets that wraps onto more rows when the space gets narrow.

    Parameters
    ----------
    spacing
        Gap between widgets and between rows [px].
    align_right
        Push each row to the right edge, like a row that starts with a stretch.
    """

    def __init__(
        self, parent: QWidget | None = None, spacing: int = 8, align_right: bool = False
    ) -> None:
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self._gap = spacing
        self._align_right = align_right
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int) -> QLayoutItem | None:
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._arrange(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._arrange(rect, apply=True)

    def sizeHint(self) -> QSize:
        hints = [item.sizeHint() for item in self._shown()]
        margins = self.contentsMargins()
        width = sum(h.width() for h in hints) + self._gap * max(0, len(hints) - 1)
        height = max((h.height() for h in hints), default=0)
        return QSize(
            width + margins.left() + margins.right(),
            height + margins.top() + margins.bottom(),
        )

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._shown():
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return size + QSize(
            margins.left() + margins.right(), margins.top() + margins.bottom()
        )

    def _shown(self) -> list[QLayoutItem]:
        return [item for item in self._items if not item.isEmpty()]

    def _arrange(self, rect: QRect, *, apply: bool) -> int:
        """Place the items (if ``apply``) and return the height they need."""
        margins = self.contentsMargins()
        area = rect.adjusted(
            margins.left(), margins.top(), -margins.right(), -margins.bottom()
        )
        rows: list[list[QLayoutItem]] = []
        row: list[QLayoutItem] = []
        used = 0
        for item in self._shown():
            width = item.sizeHint().width()
            if row and used + width > area.width():
                rows.append(row)
                row = []
                used = 0
            row.append(item)
            used += width + self._gap
        if row:
            rows.append(row)
        y = area.y()
        for row in rows:
            hints = [item.sizeHint() for item in row]
            height = max(h.height() for h in hints)
            widths = [min(h.width(), area.width()) for h in hints]
            free = area.width() - sum(widths) - self._gap * (len(row) - 1)
            x = area.x() + (max(0, free) if self._align_right else 0)
            for item, hint, width in zip(row, hints, widths):
                if apply:
                    top = y + (height - hint.height()) // 2
                    item.setGeometry(QRect(x, top, width, hint.height()))
                x += width + self._gap
            y += height + self._gap
        content = y - area.y() - (self._gap if rows else 0)
        return content + margins.top() + margins.bottom()


class ButtonsOrMenu(QWidget):
    """Buttons side by side, or one button with them in its menu when space is short.

    In a ``ScrollingRow``, the row picks the form: buttons when all its controls fit.

    Parameters
    ----------
    title
        Text of the menu button.
    actions
        (label, callback, tooltip) per button, in order.
    """

    def __init__(
        self, title: str, actions: Iterable[tuple[str, Callable[[], object], str]]
    ) -> None:
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        # push buttons, like the other tab controls (tool buttons look different)
        self.menu_button = QPushButton(literal_ampersands(title))
        menu = QMenu(self.menu_button)
        menu.setToolTipsVisible(True)
        self.menu_button.setMenu(menu)
        layout.addWidget(self.menu_button)
        self.buttons: dict[str, QPushButton] = {}
        for label, callback, tooltip in actions:
            button = QPushButton()
            button.setText(label)
            button.setToolTip(tooltip)
            button.clicked.connect(lambda _checked=False, call=callback: call())
            layout.addWidget(button)
            self.buttons[label] = button
            action = menu.addAction(label, button.click)
            action.setToolTip(tooltip)
        self.set_expanded(False)

    def is_expanded(self) -> bool:
        return self.menu_button.isHidden()

    def set_expanded(self, expanded: bool) -> None:
        """Show the separate buttons (True) or the menu button (False)."""
        if expanded == self.is_expanded():
            return
        self.menu_button.setVisible(not expanded)
        for button in self.buttons.values():
            button.setVisible(expanded)

    def expanded_width(self) -> int:
        """Width with separate buttons (also while the menu button shows)."""
        layout = self.layout()
        spacing = layout.spacing() if layout is not None else 0
        widths = [button.sizeHint().width() for button in self.buttons.values()]
        return sum(widths) + spacing * max(0, len(widths) - 1)


class ScrollingRow(QScrollArea):
    """One compact row of controls that scrolls sideways when the space is too narrow.

    Parameters
    ----------
    align_right
        Push the controls to the right edge while they fit.
    spacing
        Gap between the controls [px].
    more_menu
        Offer hidden optional controls in a "More" menu at the end of the row.
    """

    def __init__(
        self, align_right: bool = False, spacing: int = 6, more_menu: bool = True
    ) -> None:
        super().__init__()
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setWidgetResizable(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        content = self._content = QWidget()
        self.row = QHBoxLayout(content)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(spacing)
        if align_right:
            self.row.addStretch()
        self.setWidget(content)
        content.installEventFilter(self)  # controls shown/hidden: fit the height again
        self._optional: list[QWidget] = []
        self._more_menu = more_menu
        self.more_button: QPushButton | None = None  # made for the first optional one

    def addWidget(self, widget: QWidget, *, optional: bool = False) -> None:
        """Add a control; an ``optional`` one hides while the row is too narrow.

        The last optional control hides first.
        """
        self.row.addWidget(widget)
        if optional:
            self._optional.append(widget)
            if self._more_menu and self.more_button is None:
                button = self.more_button = QPushButton("More")
                button.setToolTip("Controls without room in this row")
                menu = QMenu(button)
                menu.setToolTipsVisible(True)
                menu.aboutToShow.connect(lambda: self._fill_more_menu(menu))
                button.setMenu(menu)
                button.hide()
        if self.more_button is not None:  # stays behind the last control
            self.row.removeWidget(self.more_button)
            self.row.addWidget(self.more_button)

    def minimumSizeHint(self) -> QSize:
        return QSize(40, self._height())

    def sizeHint(self) -> QSize:
        return QSize(self._content.sizeHint().width(), self._height())

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self._content and event.type() == QEvent.Type.LayoutRequest:
            QTimer.singleShot(0, self._content, self._fit_height)  # if it still exists
        return super().eventFilter(watched, event)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit_height()

    def _height(self) -> int:
        content = self._content
        height = content.sizeHint().height()
        if content.minimumWidth() > self.width():  # the scroll bar shows
            height += self.horizontalScrollBar().sizeHint().height()
        return height

    def _fit_height(self) -> None:
        content = self._content
        self._choose_button_forms()
        # scroll instead of squeezing the controls (labels would wrap and be cut)
        content.setMinimumWidth(self.row.sizeHint().width())
        height = self._height()
        if self.height() != height:
            self.setFixedHeight(height)

    def _choose_button_forms(self) -> None:
        """Separate buttons when the whole row fits with them, else menus.

        If the menus are not enough, optional controls hide.
        """
        groups = [
            group
            for group in self._content.findChildren(ButtonsOrMenu)
            if not group.isHidden()
        ]
        if not groups and not self._optional:
            return
        spacing = self.row.spacing()
        optional = [
            (widget, widget.sizeHint().width() + spacing) for widget in self._optional
        ]
        more = self.more_button
        more_width = 0 if more is None else more.sizeHint().width() + spacing
        # the row's width with every group expanded and every optional control,
        # whatever their current form
        needed = self.row.sizeHint().width() + sum(
            group.expanded_width() - group.sizeHint().width() for group in groups
        )
        needed += sum(width for widget, width in optional if widget.isHidden())
        if more is not None and not more.isHidden():
            needed -= more_width
        # Collapse the rightmost groups first, keeping earlier actions visible.
        for group in reversed(groups):
            expanded = needed <= self.width()
            if not expanded:
                needed -= group.expanded_width() - group.menu_button.sizeHint().width()
            group.set_expanded(expanded)
        if needed > self.width():
            needed += more_width
        for widget, width in reversed(optional):
            fits = needed <= self.width()
            widget.setVisible(fits)
            if not fits:
                needed -= width
        if more is not None:
            more.setVisible(any(widget.isHidden() for widget in self._optional))

    def _fill_more_menu(self, menu: QMenu) -> None:
        menu.clear()
        for widget in self._optional:
            if not widget.isHidden():
                continue
            if isinstance(widget, (Button, QPushButton)):
                button = widget.widget if isinstance(widget, Button) else widget
                action = menu.addAction(button.text(), button.click)
                action.setEnabled(button.isEnabled())
            elif isinstance(widget, (Checkbox, Dropdown, FloatSelector, IntSelector)):
                label = widget.label.text() if widget.label is not None else ""
                action = add_control_to_menu(menu, label or widget.toolTip(), widget)
                if isinstance(widget, (FloatSelector, IntSelector)):
                    action.setText(f"{label}: {widget.widget.text()}…")
            else:
                continue
            action.setToolTip(widget.toolTip())


class Sidebar(QScrollArea):
    """Scrollable settings column with a search box above it (``search``)."""

    _wheel_controls = (QComboBox, QAbstractSpinBox, QSlider)
    WHEEL_SPEED = 0.8  # of Qt's default scroll step per wheel notch

    def __init__(
        self,
        window: "SidebarWindow",
        expanded_state: bool = True,
        start_width: int = 200,
        max_width: int = 400,
        button_label: str = "☰",
        spacing: int = 4,
        minimum_width: int = 50,
    ) -> None:
        super().__init__()

        self._add_line_before_next_add = False
        self._drag_edge: QWidget | None = None  # see collapse_by_dragging

        self.setMinimumWidth(minimum_width)

        self._window = window

        self._widget = QWidget()

        self._layout = QVBoxLayout()
        self._layout.setSpacing(spacing)
        self._layout.setContentsMargins(4, 4, 4, 4)
        self._layout.addStretch(10)
        self._stretch_at_end = True

        self._widget.setLayout(self._layout)
        self.setWidget(self._widget)
        self.setWidgetResizable(True)
        bar = self.verticalScrollBar()
        bar.setSingleStep(max(1, round(bar.singleStep() * self.WHEEL_SPEED)))

        # search box: stays above the scrolling settings
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search settings")
        self.search.setClearButtonEnabled(True)
        self.search.setToolTip(
            "Shows only the settings whose name or tooltip contains all typed words"
        )
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(150)
        self._search_timer.timeout.connect(
            lambda: self._filter_settings(self.search.text())
        )
        self.search.textChanged.connect(self._schedule_search)
        self._search_hidden: set[QWidget] = set()
        self._search_expanded: dict[CollapsibleSection, bool] = {}
        self._unsearched: QWidget | None = None

        # Toggle button
        self.toggle_button = QPushButton(button_label)
        self.toggle_button.setFixedSize(30, 30)
        self.toggle_button.clicked.connect(self.toggle_expanded)

        self.column = QWidget()
        self.column_layout = QVBoxLayout(self.column)
        self.column_layout.setContentsMargins(0, 0, 0, 0)
        self.column_layout.addWidget(self.search)
        self.column_layout.addWidget(self, 1)
        self.column.setMaximumWidth(max_width)  # wider only spreads the settings out
        self.column.setVisible(expanded_state)
        self._expanded_width = start_width  # also remembered while hidden
        QTimer.singleShot(0, self._set_start_width)

    @property
    def parent_splitter(self) -> QSplitter:
        return self._window.sidebar_main_splitter

    def set_expanded_state(self, expanded_state: bool) -> None:
        if expanded_state == self.is_expanded():
            return
        if not expanded_state:
            self._expanded_width = self.get_expanded_width()
        self.column.setVisible(expanded_state)
        if expanded_state:
            self.set_width(self._expanded_width)

    def collapse_by_dragging(self) -> None:
        """Hide the sidebar when its edge is dragged below half its minimum width."""
        splitter = self.parent_splitter
        splitter.setCollapsible(0, True)  # Qt snaps it to zero width there
        self._drag_edge = splitter.handle(1)
        self._drag_edge.installEventFilter(self)

    def toggle_expanded(self, *_signal_args: object) -> None:
        self.set_expanded_state(not self.is_expanded())

    def is_expanded(self) -> bool:
        return not self.column.isHidden()

    def set_width(self, width: int) -> None:
        # a width of 0 was saved while the sidebar was hidden
        width = self._expanded_width = int(width) or self._expanded_width
        total_frame_width = sum(self.parent_splitter.sizes())
        self.parent_splitter.setSizes([width, max(1, total_frame_width - width)])

    def set_expanded_width(self, width: int) -> None:
        self.set_width(width)

    def get_expanded_width(self) -> int:
        return self.parent_splitter.sizes()[0] or self._expanded_width

    def add_line(self, height: int = 2) -> None:
        divider = QFrame()
        divider.setFixedHeight(height)
        divider.setStyleSheet("background-color: palette(mid); border: none;")
        self._layout.insertWidget(self._layout.count() - self._stretch_at_end, divider)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if isinstance(event, QWheelEvent) and isinstance(obj, self._wheel_controls):
            self.wheelEvent(event)
            return True
        if obj is self._drag_edge:
            if event.type() == QEvent.Type.MouseButtonPress:
                self._expanded_width = self.get_expanded_width()
            elif (
                event.type() == QEvent.Type.MouseButtonRelease
                and not self.parent_splitter.sizes()[0]
            ):
                # after the handle's own release: hiding the sidebar hides the handle
                QTimer.singleShot(0, lambda: self.set_expanded_state(False))
        return super().eventFilter(obj, event)

    def add(
        self, *widgets_or_layouts: QWidget | QLayout, line_after: bool = True
    ) -> None:
        """Add settings to the end of the column; ``line_after`` puts a divider after."""
        if self._add_line_before_next_add:
            self.add_line()
        # add elements
        for elem in widgets_or_layouts:
            if isinstance(elem, QWidget):
                if isinstance(elem, OutputTerminal):
                    stretch = self._layout.takeAt(self._layout.count() - 1)
                    del stretch
                    self._stretch_at_end = False
                elif not isinstance(elem, CollapsibleSection):
                    elem.setMaximumHeight(elem.sizeHint().height())
                self._layout.insertWidget(
                    self._layout.count() - self._stretch_at_end, elem
                )
            elif isinstance(elem, (QHBoxLayout, QVBoxLayout)):
                self._layout.insertLayout(
                    self._layout.count() - self._stretch_at_end, elem
                )
        for control in self._widget.findChildren(QWidget):
            if isinstance(control, self._wheel_controls):
                control.installEventFilter(self)
        # add line on next add
        self._add_line_before_next_add = line_after

    def set_section_order(self, sections: Sequence[QWidget]) -> None:
        for section in sections:
            self._layout.removeWidget(section)
        for index, section in enumerate(sections):
            self._layout.insertWidget(index, section)

    def _set_start_width(self) -> None:
        self.set_width(self._expanded_width)

    def set_unsearched(self, section: QWidget) -> None:
        """Leave out ``section`` while searching, e.g. copies of other settings."""
        self._unsearched = section

    def _schedule_search(self, text: str) -> None:
        if text.strip():
            self._search_timer.start()
        else:
            # Closing the window clears the search just before saving the layout.
            self._search_timer.stop()
            self._filter_settings("")

    def _filter_settings(self, text: str) -> None:
        words = text.casefold().split()
        hidden: set[QWidget] = set()
        expanded: set[CollapsibleSection] = set()
        if words:
            for index in range(self._layout.count()):
                item = self._layout.itemAt(index)
                section = item.widget() if item is not None else None
                if not isinstance(section, CollapsibleSection):
                    continue
                if section.isHidden() and section not in self._search_hidden:
                    continue
                if section is self._unsearched or not self._filter_section(
                    section, words, False, hidden, expanded
                ):
                    hidden.add(section)

        # Revealing the entire sidebar between queries lays out hundreds of widgets.
        # Collapse groups before restoring their rows, and open only matching groups.
        for widget in hidden - self._search_hidden:
            widget.hide()
        for section in self._search_expanded.keys() - expanded:
            original = self._search_expanded.pop(section)
            if isValid(section):
                section.set(original)
        for widget in self._search_hidden - hidden:
            if isValid(widget):  # copies of settings may have been replaced
                widget.show()
        self._search_hidden = hidden
        for section in expanded:
            self._search_expanded.setdefault(section, section.get())
            if not section.get():
                section.set(True)
        if words:
            self.verticalScrollBar().setValue(0)

    def _filter_section(
        self,
        section: CollapsibleSection,
        words: list[str],
        title_matched: bool,
        hidden: set[QWidget],
        expanded: set[CollapsibleSection],
    ) -> bool:
        """Collect the rows to hide and groups to expand. Return whether any matched."""
        title_matched = title_matched or _matches_words(section.title, words)
        found = False
        header: ChoiceHeader | None = None  # the column titles of the rows below it
        layout = section.content_layout
        for index in range(layout.count()):
            item = layout.itemAt(index)
            child = item.widget() if item is not None else None
            if child is None or (child.isHidden() and child not in self._search_hidden):
                continue  # hidden by the app (e.g. the other unit): leave it
            if isinstance(child, ChoiceHeader):
                header = child
            if isinstance(child, CollapsibleSection):
                matched = self._filter_section(
                    child, words, title_matched, hidden, expanded
                )
            else:
                matched = title_matched or _matches_words(_search_text(child), words)
            if not matched:
                hidden.add(child)
            elif isinstance(child, ChoiceRow) and header is not None:
                hidden.discard(header)  # a matching row keeps its column titles
            found = found or matched
        if found:
            expanded.add(section)
        return found


class GuiStateStore(QObject):
    """Saves widget states on close and restores them on the next start.

    Only widgets with an ``objectName`` are saved, so that every value has a stable key.
    ValueWidgets (``get``/``set``), QSplitters, the sidebar and widgets with
    ``get_saved_state``/``restore_saved_state`` are supported.

    Parameters
    ----------
    open_profile
        Opens the saved profile; again if another instance changed it. None from it:
        nothing is saved.
    window
        The window whose widgets are saved.
    """

    _PENDING_PROFILE = "profile/pending"
    _PROFILE_FORMAT = "camaconda-gui-settings"
    _SAVE_DELAY_MS = 500  # collects the changes made together, e.g. while dragging

    def __init__(
        self, open_profile: Callable[[], SavedProfile | None], window: "SidebarWindow"
    ) -> None:
        super().__init__(window)
        self._window = window
        self._open_profile = open_profile
        self._profile = open_profile()
        self._values = dict(self._profile.values) if self._profile else {}
        # keys changed since the last save (None: removed), applied again if another
        # instance saved in between
        self._changes: dict[str, object] = {}
        self._cleared = False
        self._save_failed = False
        self._save_timer = QTimer(self, singleShot=True, interval=self._SAVE_DELAY_MS)
        self._save_timer.timeout.connect(self.sync)
        self.do_not_save_on_next_close = False
        pending = self.value(self._PENDING_PROFILE, "", type=str)
        if isinstance(pending, str) and pending:
            try:
                values = self._decode_profile(pending)
            except (TypeError, ValueError) as error:
                log.warning(f"Could not load GUI settings: {error}")
                self.remove(self._PENDING_PROFILE)
            else:
                self.clear()
                for key, value in values.items():
                    self.setValue(key, value)
            self.sync()

    @property
    def path(self) -> Path | None:
        """The profile's file; None if nothing is saved."""
        return self._profile.path if self._profile else None

    def allKeys(self) -> list[str]:
        return sorted(self._values)

    def contains(self, key: str) -> bool:
        return key in self._values

    def value(
        self, key: str, default: object = None, type: builtins.type | None = None
    ) -> Any:  # what a widget or the camera code saved under this key
        """A copy of a saved value; ``type`` also converts the text of imported INI files."""
        if key not in self._values:
            return default
        value = decode_value(self._values[key])
        if type is None or isinstance(value, type):
            return value
        if type is bool:
            return str(value).lower() in ("true", "1")
        if type is list:
            return [value]
        return type(value)

    def setValue(self, key: str, value: object) -> None:
        """Save a copy of ``value`` within a second; None removes the key."""
        if value is None:
            self.remove(key)
            return
        encoded = encode_value(value)
        if key in self._values and self._values[key] == encoded:
            return
        self._values[key] = self._changes[key] = encoded
        self._save_timer.start()

    def remove(self, key: str) -> None:
        if self._values.pop(key, None) is not None:
            self._changes[key] = None
            self._save_timer.start()

    def clear(self) -> None:
        self._values.clear()
        self._changes.clear()
        self._cleared = True
        self._save_timer.start()

    def sync(self) -> bool:
        """Write the changes; False if that failed (also logged, once)."""
        self._save_timer.stop()
        if self._profile is None:
            return False
        if not self._changes and not self._cleared:
            return True
        try:
            self._replace_profile_values(self._profile)
            try:
                self._profile.save()
            except RuntimeError:  # another instance saved: keep its other changes
                profile = self._open_profile()
                if profile is None:
                    return False
                if not self._cleared:
                    self._values = dict(profile.values)
                    for key, value in self._changes.items():
                        if value is None:
                            self._values.pop(key, None)
                        else:
                            self._values[key] = value
                self._profile = profile
                self._replace_profile_values(profile)
                profile.save()
        except (OSError, RuntimeError, ValueError) as error:
            if not self._save_failed:
                log.warning(f"Could not save the GUI settings: {error}")
            self._save_failed = True
            return False
        self._changes.clear()
        self._cleared = self._save_failed = False
        return True

    def reset(self) -> None:
        """Forget the saved state; the next start uses the defaults."""
        self.do_not_save_on_next_close = True
        self.clear()
        log.info("The GUI starts with default settings next time.")

    def string_list(self, key: str, default: Sequence[str] = ()) -> list[str]:
        """A saved list of strings; ``default`` if it is missing or not a list."""
        value = self.value(key, list(default))
        if isinstance(value, str):  # an imported INI file has a one-item list as text
            return [value]
        return [str(item) for item in value] if isinstance(value, list) else [*default]

    def save_state(self) -> None:
        if self.do_not_save_on_next_close:
            # Device settings and reminders can be written directly after Reset.
            pending = self.value(self._PENDING_PROFILE)
            self.clear()
            if pending:
                self.setValue(self._PENDING_PROFILE, pending)
            self.sync()
            return
        for key, value in self._widget_state().items():
            self.setValue(key, value)
        self.sync()

    def export_profile(self, path: Path) -> None:
        """Write the current GUI preferences and layouts as a portable JSON profile."""
        values = {
            key: value
            for key, value in self._values.items()
            if key != self._PENDING_PROFILE
        }
        for key, value in self._widget_state().items():
            values[key] = encode_value(value)
        document = {"format": self._PROFILE_FORMAT, "version": 1, "settings": values}
        encoded = (
            json.dumps(
                document,
                ensure_ascii=False,
                indent=2,
            ).encode("utf-8")
            + b"\n"
        )
        file = QSaveFile(str(path))
        if (
            not file.open(QIODevice.OpenModeFlag.WriteOnly)
            or file.write(encoded) != len(encoded)
            or not file.commit()
        ):
            raise OSError(f"Could not save {path.name}: {file.errorString()}")

    def load_profile(self, path: Path) -> None:
        """Validate and queue a portable GUI profile for the next start."""
        document = path.read_text(encoding="utf-8-sig")
        self._decode_profile(document)
        self.setValue(self._PENDING_PROFILE, document)
        if not self.sync():
            raise OSError("Could not queue GUI settings for the next start.")

    def _widget_state(self) -> dict[str, object]:
        values: dict[str, object] = {
            "window/geometry": self._window.saveGeometry(),
            "window/state": self._window.saveState(),
        }
        for widget in self._named(QSplitter):
            values[f"splitter/{widget.objectName()}"] = widget.saveState()
        for widget in self._named(ValueWidget):
            if widget.restore_closed_state:
                values[f"value/{widget.objectName()}"] = widget.get()
        for widget in self._named(QWidget):
            if isinstance(widget, _SavesState):
                values[f"custom/{widget.objectName()}"] = widget.get_saved_state()
        sidebar = self._window.sidebar
        values["sidebar/expanded"] = sidebar.is_expanded()
        values["sidebar/width"] = sidebar.get_expanded_width()
        return values

    @classmethod
    def _decode_profile(cls, document: str) -> dict[str, object]:
        profile: object = json.loads(document, object_hook=decode_object)
        if (
            not isinstance(profile, dict)
            or profile.get("format") != cls._PROFILE_FORMAT
            or profile.get("version") != 1
            or not isinstance(values := profile.get("settings"), dict)
        ):
            raise ValueError("Choose a Camaconda GUI settings JSON file.")
        if not {"window/geometry", "window/state"} <= values.keys():
            raise ValueError("The GUI profile is missing its window layout.")
        if cls._PENDING_PROFILE in values or any(
            not isinstance(value, QByteArray)
            for key, value in values.items()
            if key in {"window/geometry", "window/state"} or key.startswith("splitter/")
        ):
            raise ValueError("Invalid Camaconda GUI settings.")
        selection = values.get("camera/source_selection")
        if selection is not None and (
            not isinstance(selection, dict)
            or not all(
                isinstance(selection.get(key), str) for key in ("active", "last_camera")
            )
        ):
            raise ValueError("Invalid saved camera selection.")
        return values

    def restore_state(self) -> None:
        if (geometry := self.value("window/geometry")) is not None:
            self._window.restoreGeometry(geometry)
        if (state := self.value("window/state")) is not None:
            self._window.restoreState(state)
        for widget in self._named(QSplitter):
            if (state := self.value(f"splitter/{widget.objectName()}")) is not None:
                widget.restoreState(state)
        for widget in self._named(ValueWidget):
            value = self.value(f"value/{widget.objectName()}")
            if value is None or not widget.restore_closed_state:
                continue
            try:
                if widget.trigger_on_restored_state:
                    widget.set_and_trigger(value)
                else:
                    widget.set(value)
            except (TypeError, ValueError) as e:
                log.warning(f"Could not restore {widget.objectName()}: {e}")
        for widget in self._named(QWidget):
            if isinstance(widget, _RestoresState):
                value = self.value(f"custom/{widget.objectName()}")
                if value is not None:
                    try:
                        widget.restore_saved_state(value)
                    except (KeyError, TypeError, ValueError) as error:
                        log.warning(f"Could not restore {widget.objectName()}: {error}")
        sidebar = self._window.sidebar
        if (expanded := self.value("sidebar/expanded")) is not None:
            sidebar.set_expanded_state(str(expanded).lower() in ("true", "1"))
        if (width := self.value("sidebar/width")) is not None:
            sidebar.set_width(int(width))

    def _replace_profile_values(self, profile: SavedProfile) -> None:
        profile.values.clear()
        profile.values.update(self._values)

    def _named(self, cls: type[Q]) -> list[Q]:
        return [w for w in self._window.findChildren(cls) if w.objectName()]


class SidebarWindow(QMainWindow):
    """Main window with a collapsible settings sidebar, a title bar and a main area.

    Subclasses add settings with ``self.sidebar.add(widget, ...)`` and may replace
    ``self.title_widget`` and ``self.main_widget``. Widget states are saved on close and
    restored on start (see ``GuiStateStore``). A subclass ``closeEvent`` must call
    ``super().closeEvent(event)``.

    Parameters
    ----------
    title
        Window title.
    icon_path
        Window icon file; None keeps Qt's default.
    default_width, default_height
        Size before a saved geometry is restored [px].
    default_sidebar_width
        Sidebar width before a saved one is restored [px].
    sidebar_max_width
        Widest the sidebar gets [px].
    default_sidebar_expanded_state
        Show the sidebar at the first start.
    open_profile
        Opens the profile with the saved widget states (see ``GuiStateStore``).
    add_output_terminal
        Show printed messages below the sidebar.
    """

    def __init__(
        self,
        title: str = "",
        icon_path: str | Path | None = None,
        default_width: float = 1920 / 2,
        default_height: float = 1080 / 2,
        default_sidebar_width: int = 200,
        sidebar_max_width: int = 400,
        default_sidebar_expanded_state: bool = True,
        open_profile: Callable[[], SavedProfile | None] = open_saved_profile,
        add_output_terminal: bool = True,
    ) -> None:
        # Qt sends theme and layout events from inside __init__ already
        self._theme_refresh_pending = False
        self._title_widget: QWidget | None = None
        super().__init__()
        self.resize(int(default_width), int(default_height))

        self.gui_state = GuiStateStore(open_profile, self)
        # restore after the subclass __init__, once its widgets exist
        QTimer.singleShot(0, self.gui_state.restore_state)

        self.setWindowTitle(title)
        if icon_path is not None:
            self.setWindowIcon(QIcon(str(icon_path)))
        self.threads: list[LoopThread] = []  # stopped on close
        self.output_terminal: OutputTerminal | None = None

        # --- banner (hidden by default) ---
        self.top_banner = QLabel()
        self.top_banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.top_banner.setContentsMargins(0, 0, 0, 0)
        self.top_banner.setWordWrap(False)
        self.top_banner.setMinimumWidth(0)
        self.top_banner.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        font = QFont(self.top_banner.font())
        font.setBold(True)
        font.setPointSize(28)
        self.top_banner.setFont(font)
        self.top_banner.setMinimumHeight(84)
        self.top_banner.hide()
        self.set_banner_colors("#ff0000", "#ffffff")

        # --- sidebar, title bar and main area ---
        self.sidebar = Sidebar(
            self,
            expanded_state=default_sidebar_expanded_state,
            start_width=default_sidebar_width,
            max_width=sidebar_max_width,
        )
        # title bar: sidebar toggle button (no stretch) + title widget (stretch 1)
        self.title_bar_layout = QHBoxLayout()
        self.title_bar_layout.setSpacing(0)
        self.title_bar_layout.setContentsMargins(0, 0, 0, 0)
        self.title_bar_layout.addWidget(self.sidebar.toggle_button, 0)
        placeholder = QLabel("Change by setting self.title_widget (QWidget)")
        placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_widget = placeholder

        placeholder = QLabel("Change by setting self.main_widget (QWidget)")
        placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._main_widget: QWidget = placeholder
        main_area = QWidget()
        self.main_area_layout = QVBoxLayout(main_area)
        self.main_area_layout.setSpacing(0)
        self.main_area_layout.setContentsMargins(0, 0, 0, 0)
        # the banner sits above the main area only: showing it never moves the sidebar
        self.main_area_layout.addWidget(self.top_banner)
        self.main_area_layout.addWidget(self._main_widget, 1)

        # sidebar | everything else
        self.sidebar_main_splitter = horizontal_splitter()
        self.sidebar_main_splitter.setObjectName("sidebar_main_splitter")
        self.sidebar_main_splitter.addWidget(self.sidebar.column)
        self.sidebar_main_splitter.addWidget(main_area)
        self.sidebar_main_splitter.setStretchFactor(0, 0)
        self.sidebar_main_splitter.setStretchFactor(1, 1)
        self.sidebar_main_splitter.setChildrenCollapsible(False)
        self.sidebar.collapse_by_dragging()

        frame = QWidget()
        # title bar above sidebar | main area (subclasses may add full-width rows)
        frame_layout = self.frame_layout = QVBoxLayout(frame)
        frame_layout.setSpacing(0)
        frame_layout.addLayout(self.title_bar_layout)
        frame_layout.addWidget(self.sidebar_main_splitter, 1)
        self.setCentralWidget(frame)

        if add_output_terminal:
            self._add_output_terminal()

    @property
    def title_widget(self) -> QWidget:
        """The widget right of the sidebar button; assign to replace it."""
        assert self._title_widget is not None  # set in __init__
        return self._title_widget

    @title_widget.setter
    def title_widget(self, widget: QWidget) -> None:
        self._title_widget = _replace_widget(
            self.title_bar_layout, self._title_widget, widget
        )

    @property
    def main_widget(self) -> QWidget:
        """The area right of the sidebar; assign to replace it."""
        return self._main_widget

    @main_widget.setter
    def main_widget(self, widget: QWidget) -> None:
        self._main_widget = _replace_widget(
            self.main_area_layout, self._main_widget, widget
        )

    def set_banner_colors(self, background: str, foreground: str) -> None:
        style = (
            "QLabel { "
            f"background-color: {background}; color: {foreground}; "
            "border: none; border-radius: 0px; padding: 18px 24px; "
            "}"
        )
        if style != self.top_banner.styleSheet():
            self.top_banner.setStyleSheet(style)

    def set_banner_text(self, text: object) -> None:
        text = str(text)
        if text != self.get_banner_text():
            self.top_banner.setText(text)

    def get_banner_text(self) -> str:
        return self.top_banner.text()

    def set_banner_showing_state(self, state: bool) -> None:
        if self.get_banner_showing_state() != state:
            self.top_banner.setVisible(state)

    def get_banner_showing_state(self) -> bool:
        return not self.top_banner.isHidden()

    def closeEvent(self, event: QCloseEvent) -> None:
        self.sidebar.search.clear()  # save the sections as they are without search
        self.gui_state.save_state()
        for thread in self.threads:
            thread.quit()
        if self.output_terminal is not None:
            self.output_terminal.close()
        event.accept()

    def _add_output_terminal(self) -> None:
        self.output_terminal = OutputTerminal(min_lines=1)
        splitter = vertical_splitter()
        splitter.setObjectName("sidebar_messages_splitter")
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(self.sidebar)
        splitter.addWidget(self.output_terminal)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        self.sidebar.column_layout.addWidget(splitter, 1)
        splitter.setSizes([650, self.output_terminal.height_for_lines(3)])


class ImageWindow(SidebarWindow):
    """SidebarWindow that shows a live image.

    Subclasses implement ``get_image`` (the newest RGB image or None) and
    ``_repaint_image``; ``get_image`` is polled every 16 ms and ``_repaint_image`` runs
    when a new image object arrives.

    Parameters
    ----------
    image_widget
        The image view, e.g. a QGraphicsView with overlays.
    side_widget
        Shown next to the image without a splitter (e.g. a power bar).
    side_widget_position
        "left" (between the sidebar and the image) or "right".

    The other parameters are those of `SidebarWindow`.
    """

    def __init__(
        self,
        image_widget: QWidget,
        side_widget: QWidget | None = None,
        side_widget_position: str = "right",
        *,
        title: str = "",
        icon_path: str | Path | None = None,
        default_width: float = 1920 / 2,
        default_height: float = 1080 / 2,
        default_sidebar_width: int = 200,
        sidebar_max_width: int = 400,
        default_sidebar_expanded_state: bool = True,
        open_profile: Callable[[], SavedProfile | None] = open_saved_profile,
        add_output_terminal: bool = True,
    ) -> None:
        self._theme_event_types = {
            QEvent.Type.ThemeChange,
            QEvent.Type.ApplicationPaletteChange,
            QEvent.Type.PaletteChange,
        }  # first: Qt sends them from inside __init__ already
        super().__init__(
            title=title,
            icon_path=icon_path,
            default_width=default_width,
            default_height=default_height,
            default_sidebar_width=default_sidebar_width,
            sidebar_max_width=sidebar_max_width,
            default_sidebar_expanded_state=default_sidebar_expanded_state,
            open_profile=open_profile,
            add_output_terminal=add_output_terminal,
        )
        self.current_image: np.ndarray | None = None
        self._last_image_id: int | None = None

        self._image_update_timer = QTimer(self)
        self._image_update_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._image_update_timer.timeout.connect(self.update_image)
        # 16 ms allows the panel to keep up with ~60 Hz camera output.
        self._image_update_timer.start(16)

        self.image = image_widget
        image_box = QWidget()
        QVBoxLayout(image_box).addWidget(self.image)
        main_box = vertical_splitter()  # allows user to change size between elements
        main_box.setObjectName("main_image_splitter")
        main_box.addWidget(image_box)
        self.content_horizontal_splitter = horizontal_splitter()
        self.content_horizontal_splitter.setObjectName("content_horizontal_splitter")
        self.content_horizontal_splitter.addWidget(main_box)

        self.main_widget = QWidget()
        main_layout = QVBoxLayout(self.main_widget)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)
        content_row = QHBoxLayout()
        content_row.setContentsMargins(0, 0, 0, 0)
        content_row.setSpacing(0)
        if side_widget is not None and side_widget_position == "left":
            content_row.addWidget(side_widget, 0)
        content_row.addWidget(self.content_horizontal_splitter, 1)
        if side_widget is not None and side_widget_position != "left":
            content_row.addWidget(side_widget, 0)
        main_layout.addLayout(content_row, 1)

        self._queue_theme_refresh()

    def update_image(self) -> None:
        try:
            new_image = self.get_image()
            if new_image is None or id(new_image) == self._last_image_id:
                return
            self._last_image_id = id(new_image)
            self.current_image = new_image
            self._repaint_image()
        except Exception:
            log.exception("Could not show the image")

    def get_image(self) -> np.ndarray | None:
        raise NotImplementedError(f"{type(self).__name__} must implement get_image()")

    def _repaint_image(self) -> None:
        raise NotImplementedError(
            f"{type(self).__name__} must implement _repaint_image()"
        )

    def event(self, event: QEvent) -> bool:
        result = super().event(event)
        if event.type() in self._theme_event_types:
            self._queue_theme_refresh()
        return result

    def _queue_theme_refresh(self) -> None:
        if self._theme_refresh_pending:
            return
        self._theme_refresh_pending = True
        QTimer.singleShot(0, self, self._apply_theme_refresh)

    def _apply_theme_refresh(self) -> None:
        self._theme_refresh_pending = False
        for widget in (self, *self.findChildren(QWidget)):
            refresh_widget_style(widget)


def add_control_to_menu(
    menu: QMenu,
    label: str,
    control: "Checkbox | Dropdown | IntSelector | FloatSelector",
) -> QAction:
    """Offer ``control`` in ``menu``: a check mark, a submenu or a dialog for numbers."""
    if isinstance(control, Checkbox):
        action = menu.addAction(label)
        action.setCheckable(True)
        action.setChecked(control.get())
        action.triggered.connect(control.set_and_trigger)
    elif isinstance(control, Dropdown):
        choices = menu.addMenu(label)
        action = choices.menuAction()
        box = control.widget
        for index in range(box.count()):
            choice = choices.addAction(box.itemText(index))
            choice.setCheckable(True)
            choice.setChecked(index == box.currentIndex())
            choice.triggered.connect(functools.partial(box.setCurrentIndex, index))
    else:
        action = menu.addAction(f"{label}…")
        action.triggered.connect(
            lambda: _edit_numeric_control(menu.parentWidget(), label, control)
        )
    action.setEnabled(control.isEnabled())
    return action


def literal_ampersands(text: str) -> str:
    """``text`` for a Qt button or label: shows "&" instead of making a shortcut."""
    return text.replace("&", "&&")


# --- Private helpers ---


def _edit_numeric_control(
    parent: QWidget | None, label: str, control: IntSelector | FloatSelector
) -> None:
    current, low, high = control.get(), control.get_minimum(), control.get_maximum()
    if isinstance(control, IntSelector) or control.widget.decimals() == 0:
        number, ok = QInputDialog.getInt(
            parent, label, label, int(current), int(low), int(high)
        )
        if ok:
            control.set_and_trigger(number)
        return
    value, ok = QInputDialog.getDouble(
        parent, label, label, current, low, high, control.widget.decimals()
    )
    if ok:
        control.set_and_trigger(value)


@runtime_checkable
class _SavesState(Protocol):
    """A widget with its own saved state (``custom/<objectName>`` in the store)."""

    def get_saved_state(self) -> object: ...


@runtime_checkable
class _RestoresState(Protocol):
    def restore_saved_state(self, state: object) -> None: ...


def _replace_widget(
    layout: QBoxLayout, current: QWidget | None, widget: QWidget
) -> QWidget:
    """Put ``widget`` where ``current`` is in ``layout`` (stretch 1); returns ``widget``."""
    if widget is current:
        return widget
    if current is not None:
        index = layout.indexOf(current)
        if index != -1:
            layout.takeAt(index)
        current.hide()
        current.setParent(None)
        if index != -1:
            layout.insertWidget(index, widget, 1)
            return widget
    layout.addWidget(widget, 1)
    return widget


def _print_affixes(stream: object) -> tuple[str, str]:
    """Read PyApp's console print formats from the stream when it supplies them."""
    prefix = getattr(stream, "print_timestamp_format", "") or ""
    postfix = getattr(stream, "print_postfix", "") or ""
    if not (prefix or postfix):
        return "", ""
    now = datetime.now().astimezone()
    return escape(now.strftime(prefix)), escape(now.strftime(postfix))


class _TerminalLogHandler(logging.Handler):
    """Shows log messages in an `OutputTerminal`, colored by level (any thread)."""

    def __init__(self, terminal: "OutputTerminal") -> None:
        super().__init__()
        self._terminal = terminal

    def emit(self, record: logging.LogRecord) -> None:
        if print_is_suppressed():
            return
        if record.levelno >= logging.ERROR:
            color = _ERROR_COLOR
        elif record.levelno >= PROBLEM:
            color = _WARNING_COLOR
        else:
            color = None
        self._terminal.log(message_text(record), color=color, stream=sys.stdout)


class _PopupComboBox(QComboBox):
    """QComboBox that calls ``before_popup`` (e.g. to refresh its entries) when opened."""

    def __init__(self) -> None:
        super().__init__()
        self.before_popup: Callable[[], object] | None = None

    def showPopup(self) -> None:
        if self.before_popup is not None:
            self.before_popup()
        super().showPopup()

    def wheelEvent(self, event: QWheelEvent) -> None:
        event.ignore()  # scrolling past it must never change the choice


class _NoWheelSlider(QSlider):
    """Ignores the mouse wheel, so scrolling the sidebar never moves it by accident."""

    def wheelEvent(self, event: QWheelEvent) -> None:
        event.ignore()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        directions = {
            Qt.Key.Key_Left.value: -1,
            Qt.Key.Key_Down.value: -1,
            Qt.Key.Key_Right.value: 1,
            Qt.Key.Key_Up.value: 1,
        }
        direction = directions.get(event.key())
        if direction is None or event.modifiers() != Qt.KeyboardModifier.ShiftModifier:
            super().keyPressEvent(event)
            return
        if self.invertedControls() != (
            event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right) and self.isRightToLeft()
        ):
            direction = -direction
        self.setValue(self.value() + direction * self.singleStep() * 10)
        event.accept()


class _FloatSpinBox(QDoubleSpinBox):
    """Number field that commits on Enter/focus-out, clamps, and ignores the wheel."""

    def __init__(
        self,
        *,
        empty_at_minimum: bool = False,
        trim_zeros: bool = False,
        significant_digits: int | None = None,
    ) -> None:
        super().__init__()
        self._empty_at_minimum = empty_at_minimum
        self._trim_zeros = trim_zeros
        self._significant_digits = significant_digits
        #: replaces the arrow keys' step if set; gets -1 or 1
        self.step_function: Callable[[int], object] | None = None
        if empty_at_minimum:
            self.setSpecialValueText(" ")

        self.setKeyboardTracking(False)
        self.setCorrectionMode(QAbstractSpinBox.CorrectionMode.CorrectToNearestValue)
        self.lineEdit().setAlignment(Qt.AlignmentFlag.AlignRight)
        self.editingFinished.connect(self._snap_and_to_end)
        self.editingFinished.connect(self._to_end_later)

    def validate(self, text: str, pos: int) -> tuple[QValidator.State, str, int]:
        if self._empty_at_minimum and not text.strip():
            return QValidator.State.Acceptable, text, pos
        return super().validate(text, pos)

    def textFromValue(self, val: float) -> str:
        if self._significant_digits is not None:
            # Keep fixed-point notation so the spin box can parse its own text.
            rounded = Decimal(format(val, f".{self._significant_digits}g"))
            return format(rounded, "f").replace(".", self.locale().decimalPoint())
        text = super().textFromValue(val)
        if self._trim_zeros and "." in text:
            text = text.rstrip("0").rstrip(".")
        return text

    def valueFromText(self, text: str) -> float:
        if self._empty_at_minimum and not text.strip():
            return self.minimum()
        return super().valueFromText(text)

    def _snap_and_to_end(self) -> None:
        """Clamp typed values outside the limits and put the cursor at the end."""
        try:
            value = float(self.lineEdit().text())
        except ValueError:
            pass  # the validator and correction mode handle other text
        else:
            if value < self.minimum():
                self.setValue(self.minimum())
            elif value > self.maximum():
                self.setValue(self.maximum())
        self._to_end()

    def effective_step(self, direction: int) -> float:
        value = self.value()
        if self._significant_digits is None or not value:
            return self.singleStep()
        magnitude = abs(value)
        if value * direction < 0:
            magnitude = math.nextafter(magnitude, 0)
        exponent = Decimal(str(magnitude)).adjusted() - self._significant_digits + 1
        return max(self.singleStep(), 10.0**exponent)

    def stepBy(self, steps: int) -> None:
        if self.step_function is not None:
            self.step_function(1 if steps > 0 else -1)
        elif self._significant_digits is None:
            super().stepBy(steps)
        else:
            self.setValue(self.value() + steps * self.effective_step(steps))
        self._to_end()

    def _to_end_later(self) -> None:
        QTimer.singleShot(0, self._to_end)

    def _to_end(self) -> None:
        editor = self.lineEdit()
        QTimer.singleShot(
            0, editor, lambda: editor.setCursorPosition(len(editor.text()))
        )

    def focusOutEvent(self, event: QFocusEvent) -> None:
        super().focusOutEvent(event)
        self._snap_and_to_end()

    def wheelEvent(self, event: QWheelEvent) -> None:
        event.ignore()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.interpretText()
            self._snap_and_to_end()
            event.accept()
            return
        super().keyPressEvent(event)


class _IntSpinBox(QSpinBox):
    """Integer field that commits on Enter/focus-out, clamps, and ignores the wheel."""

    def __init__(self) -> None:
        super().__init__()
        self.setKeyboardTracking(False)  # commit on Enter/focus-out
        self.setCorrectionMode(QAbstractSpinBox.CorrectionMode.CorrectToNearestValue)
        self.lineEdit().setAlignment(Qt.AlignmentFlag.AlignRight)
        self.editingFinished.connect(self._snap_and_to_end)
        self.editingFinished.connect(self._to_end_later)

    def _snap_and_to_end(self) -> None:
        """Clamp typed values outside the limits and put the cursor at the end."""
        try:
            value = int(self.lineEdit().text())
        except ValueError:
            pass  # the validator and correction mode handle other text
        else:
            if value < self.minimum():
                self.setValue(self.minimum())
            elif value > self.maximum():
                self.setValue(self.maximum())
        self._to_end()

    def stepBy(self, steps: int) -> None:
        super().stepBy(steps)
        self._to_end()

    def _to_end_later(self) -> None:
        QTimer.singleShot(0, self._to_end)

    def _to_end(self) -> None:
        editor = self.lineEdit()
        QTimer.singleShot(
            0, editor, lambda: editor.setCursorPosition(len(editor.text()))
        )

    def focusOutEvent(self, event: QFocusEvent) -> None:
        super().focusOutEvent(event)
        self._snap_and_to_end()

    def wheelEvent(self, event: QWheelEvent) -> None:
        event.ignore()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.interpretText()  # commit the text as value
            self._snap_and_to_end()
            event.accept()
            return
        super().keyPressEvent(event)


class _TickedProgressBar(QProgressBar):
    """Progress bar painted by hand: fill, marks, ticks and draggable level arrows."""

    #: the gold "reminder" arrow was dragged to this fraction
    level_changed = Signal(float)
    #: any arrow was dragged: (key, fraction)
    level_moved = Signal(str, float)
    #: arrow colors (fill, outline) by key; unknown keys use the first
    LEVEL_COLORS: ClassVar[dict[str, tuple[str, str]]] = {
        "reminder": ("#ffdd66", "#111111"),
        "exposure": ("#111111", "#f2f2f2"),
    }
    GRAB_PX = 9  # how close (vertically) a press must be to grab an arrow
    value_scale = 1.0  # bar units per shown unit

    def __init__(self) -> None:
        super().__init__()
        self._show_ticks = False
        self._tick_count = 11
        self._overlay_text = ""
        self._chunk_color: QColor | None = None
        self._fill: int | None = None
        self._markers: list[Sequence[Any]] = []  # (value, color[, label])
        self._fill_image: QImage | None = None
        self._levels: dict[str, float] = {}
        self._dragging_level: str | None = None
        self._hover_level: str | None = None

    def paint_colors(self, painter: QPainter, area: QRect) -> None:
        """Fill ``area``, as high as the bar, with the bar's color at each level."""
        if self._fill_image is not None:
            painter.drawImage(area, self._fill_image)
        elif self._chunk_color is not None:
            painter.fillRect(area, self._chunk_color)

    def set_fill_image(self, image: QImage | None) -> None:
        self._fill_image = image
        self.update()

    def set_draggable_level(
        self, fraction: float | None, key: str = "reminder"
    ) -> None:
        """Show arrow ``key`` at ``fraction`` (0..1) of the bar; ``None`` hides it."""
        if fraction is None and self._dragging_level == key:
            self._dragging_level = None
        if self._dragging_level == key or self._levels.get(key) == fraction:
            return
        if fraction is None:
            self._levels.pop(key, None)
        else:
            self._levels[key] = fraction
        self.setMouseTracking(bool(self._levels))
        if not self._levels:
            self.unsetCursor()
        self.update()

    def draggable_level(self, key: str = "reminder") -> float | None:
        return self._levels.get(key)

    def _level_y(self, rect: QRect, fraction: float) -> int:
        return round(rect.bottom() - fraction * max(1, rect.height() - 1))

    def _level_at(self, y: float) -> str | None:
        """Arrow nearest to ``y`` within the grab distance."""
        if self.orientation() != Qt.Orientation.Vertical:
            return None
        rect = self.rect().adjusted(1, 1, -1, -1)
        hits = [
            (abs(y - self._level_y(rect, fraction)), key)
            for key, fraction in self._levels.items()
            if abs(y - self._level_y(rect, fraction)) <= self.GRAB_PX
        ]
        return min(hits)[1] if hits else None

    def _move_level(self, event: QMouseEvent, key: str) -> None:
        rect = self.rect().adjusted(1, 1, -1, -1)
        fraction = (rect.bottom() - event.position().y()) / max(1, rect.height() - 1)
        self._levels[key] = min(1.0, max(0.0, fraction))
        self.update()
        event.accept()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        key = self._level_at(event.position().y())
        if key is not None and event.button() == Qt.MouseButton.LeftButton:
            self._dragging_level = key
            self.setCursor(Qt.CursorShape.SizeVerCursor)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging_level is not None:
            self._move_level(event, self._dragging_level)
            return
        key = self._level_at(event.position().y())
        if key != self._hover_level:
            self._hover_level = key
            self.update()  # the arrow under the mouse is drawn highlighted
        if key is not None:
            self.setCursor(Qt.CursorShape.SizeVerCursor)
        else:
            self.unsetCursor()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        if self._hover_level is not None:
            self._hover_level = None
            self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        key = self._dragging_level
        if key is not None and event.button() == Qt.MouseButton.LeftButton:
            self._move_level(event, key)
            self._dragging_level = None
            self.unsetCursor()
            fraction = self._levels[key]
            self.level_moved.emit(key, fraction)
            if key == "reminder":
                self.level_changed.emit(fraction)
        else:
            super().mouseReleaseEvent(event)

    @property
    def fill_value(self) -> int:
        return self._fill if self._fill is not None else self.minimum()

    def set_fill(self, value: int) -> None:
        """Like setValue, but only schedules a repaint.

        QProgressBar.setValue repaints synchronously, which cost ~10 ms per update.
        """
        if value != self._fill:
            self._fill = value
            self.update()

    def set_markers(self, markers: Iterable[Sequence[Any]]) -> None:
        """Horizontal marks: list of (value in bar units, color[, label]).

        A labelled mark is drawn thicker, with edge triangles and its label text.
        """
        if markers != self._markers:
            self._markers = list(markers)
            self.update()

    def set_chunk_color(self, color: QColor | str) -> None:
        """Color of the filled part. Painted here instead of via a style sheet (cheap)."""
        color = QColor(color)
        if color != self._chunk_color:
            self._chunk_color = color
            self.update()

    def set_tick_overlay(self, enabled: bool = True, tick_count: int = 11) -> None:
        self._show_ticks = bool(enabled)
        self._tick_count = max(2, int(tick_count))
        self.update()

    def set_overlay_text(self, text: str | None = "") -> None:
        self._overlay_text = str(text) if text is not None else ""
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        r = self.rect().adjusted(1, 1, -1, -1)

        span = self.maximum() - self.minimum()
        if span > 0 and (self._chunk_color is not None or self._fill_image is not None):
            frac = min(1.0, max(0.0, (self.fill_value - self.minimum()) / span))
            if self.orientation() == Qt.Orientation.Vertical:
                fill_h = round(frac * r.height())
                chunk = r.adjusted(0, r.height() - fill_h, 0, 0)
            else:
                chunk = r.adjusted(0, 0, -(r.width() - round(frac * r.width())), 0)
            if not chunk.isEmpty():
                if self._fill_image is None:
                    if self._chunk_color is not None:
                        painter.fillRect(chunk, self._chunk_color)
                else:
                    painter.save()
                    painter.setClipRect(chunk)
                    painter.drawImage(r, self._fill_image)
                    painter.restore()
        for value, color, *label in self._markers if span > 0 else ():
            frac = min(1.0, max(0.0, (value - self.minimum()) / span))
            if label and self.orientation() == Qt.Orientation.Vertical:
                y = round(r.bottom() - frac * (r.height() - 1))
                _draw_labelled_marker(painter, r, y, QColor(color), label[0])
                continue
            painter.setPen(QPen(QColor(0, 0, 0, 200), 4))
            if self.orientation() == Qt.Orientation.Vertical:
                y = round(r.bottom() - frac * (r.height() - 1))
                painter.drawLine(r.left(), y, r.right(), y)
                painter.setPen(QPen(QColor(color), 2))
                painter.drawLine(r.left(), y, r.right(), y)
            else:
                x = round(r.left() + frac * (r.width() - 1))
                painter.drawLine(x, r.top(), x, r.bottom())
                painter.setPen(QPen(QColor(color), 2))
                painter.drawLine(x, r.top(), x, r.bottom())

        if self._show_ticks:
            palette = self.palette()
            window_color = palette.color(QPalette.ColorRole.Window)
            text_color = palette.color(QPalette.ColorRole.WindowText)
            tick_color = _blend_qcolors(
                window_color, text_color, 0.5 if window_color.value() < 128 else 0.24
            )
            tick_color.setAlpha(170 if window_color.value() < 128 else 110)
            painter.setPen(QPen(tick_color, 1))
            if self.orientation() == Qt.Orientation.Vertical:
                for i in range(self._tick_count):
                    frac = i / (self._tick_count - 1)
                    y = int(r.bottom() - frac * r.height())
                    painter.drawLine(r.left(), y, r.right(), y)
            else:
                for i in range(self._tick_count):
                    frac = i / (self._tick_count - 1)
                    x = int(r.left() + frac * r.width())
                    painter.drawLine(x, r.top(), x, r.bottom())

        default_colors = next(iter(self.LEVEL_COLORS.values()))
        for key, fraction in self._levels.items():
            fill, outline = self.LEVEL_COLORS.get(key, default_colors)
            _draw_level_handle(
                painter, r, self._level_y(r, fraction), QColor(fill), QColor(outline),
                highlighted=key in (self._hover_level, self._dragging_level),
            )  # fmt: skip
        if self._dragging_level is not None:
            fraction = self._levels[self._dragging_level]
            value = (self.minimum() + fraction * span) / self.value_scale
            _draw_level_value(painter, r, self._level_y(r, fraction), f"{value:.0f}")

        if self._overlay_text:
            overlay_color = self.palette().color(QPalette.ColorRole.Text)
            overlay_color.setAlpha(230)
            painter.setPen(QPen(overlay_color, 1))
            font = painter.font()
            if font.pointSize() > 8:
                font.setPointSize(8)
            painter.setFont(font)
            fm = painter.fontMetrics()
            lines = self._overlay_text.splitlines() or [self._overlay_text]
            total_h = fm.height() * len(lines)
            y = r.top() + (r.height() - total_h) // 2 + fm.ascent()
            for line in lines:
                w = fm.horizontalAdvance(line)
                x = r.left() + (r.width() - w) // 2
                painter.drawText(x, y, line)
                y += fm.height()


class _LoopWorker(QObject):
    """Runs ``step`` in a loop (see `LoopThread`); results other than None are sent."""

    data_out_signal = Signal(object)

    def __init__(self, step: Callable[[], object]) -> None:
        super().__init__()
        self.step = step
        self.exit_signal = False
        self.paused = False

    def run(self) -> None:
        while True:
            if self.exit_signal:
                return
            if self.paused:
                time.sleep(0.1)
            else:
                # An uncaught exception would end this thread for good (e.g. no more camera
                # frames until restart), so report it and keep looping.
                try:
                    output = self.step()
                except Exception:
                    log.exception(f"Error in {getattr(self.step, '__name__', 'loop')}")
                    time.sleep(0.5)
                    continue
                if output is not None:
                    self.data_out_signal.emit(output)


_ERROR_COLOR = "#e5484d"
_WARNING_COLOR = "#f5a524"


def _search_text(widget: QWidget) -> str:
    """Label, button, tooltip texts and the setting name of ``widget`` (for search)."""
    parts = [widget.toolTip(), widget.objectName().replace("_", " ")]
    for item in (widget, *widget.findChildren(QWidget)):
        if isinstance(item, (QLabel, QAbstractButton)):
            parts.append(item.text())
        if item is not widget:
            parts.append(item.toolTip())
    return " ".join(parts)


def _matches_words(text: str, words: Iterable[str]) -> bool:
    folded = text.replace("&", "").casefold()
    return all(word in folded for word in words)


def _qcolor_to_css(color: QColor | str) -> str:
    return QColor(color).name(QColor.NameFormat.HexRgb)


def _blend_qcolors(color_a: QColor | str, color_b: QColor | str, mix: float) -> QColor:
    color_a, color_b = QColor(color_a), QColor(color_b)
    mix = max(0.0, min(1.0, float(mix)))
    inv = 1.0 - mix
    return QColor(
        round(color_a.red() * inv + color_b.red() * mix),
        round(color_a.green() * inv + color_b.green() * mix),
        round(color_a.blue() * inv + color_b.blue() * mix),
    )


def _draw_level_handle(
    painter: QPainter,
    rect: QRect,
    y: int,
    fill: QColor,
    outline: QColor,
    *,
    highlighted: bool = False,
) -> None:
    """Draggable level: a line with a grip tab on the right (ridges = "drag me")."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    width = 3 if highlighted else 2
    tab_w, tab_h = 9, 12 if highlighted else 10
    right = rect.right()
    for pen_color, pen_width in ((outline, width + 3), (fill, width)):
        painter.setPen(QPen(pen_color, pen_width))
        painter.drawLine(rect.left(), y, right - tab_w, y)
    top = min(max(y - tab_h // 2, rect.top()), rect.bottom() - tab_h)
    tab = QPolygon(
        [
            QPoint(right - tab_w - 5, y),  # points into the bar
            QPoint(right - tab_w, top),
            QPoint(right, top),
            QPoint(right, top + tab_h),
            QPoint(right - tab_w, top + tab_h),
        ]
    )
    painter.setPen(QPen(outline, 1.5))
    painter.setBrush(fill)
    painter.drawPolygon(tab)
    painter.setPen(QPen(outline, 1))
    for offset in (-3, 0, 3):  # grip ridges
        ridge_y = top + tab_h // 2 + offset
        painter.drawLine(right - tab_w + 2, ridge_y, right - 2, ridge_y)
    painter.restore()


def _draw_level_value(painter: QPainter, rect: QRect, y: int, text: str) -> None:
    """``text`` on a dark box just above the level at ``y`` (below it near the top)."""
    painter.save()
    font = painter.font()
    font.setBold(True)
    font.setPointSize(9)
    painter.setFont(font)
    height = painter.fontMetrics().height()
    gap = 8  # clears the grip of the arrow
    top = y - gap - height
    if top < rect.top():
        top = y + gap
    box = QRect(rect.left(), top, rect.width(), height)
    painter.fillRect(box, QColor(0, 0, 0, 210))
    painter.setPen(QColor("white"))
    painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
    painter.restore()


def _draw_labelled_marker(
    painter: QPainter, rect: QRect, y: int, color: QColor, label: str
) -> None:
    """Thick horizontal mark at ``y`` with inward edge triangles and a text tag.

    ``label`` may have several lines.
    """
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    for pen_color, width in ((QColor(0, 0, 0, 220), 6), (color, 3)):
        painter.setPen(QPen(pen_color, width))
        painter.drawLine(rect.left(), y, rect.right(), y)
    size = 5
    painter.setPen(QPen(QColor(0, 0, 0, 220), 1))
    painter.setBrush(color)
    for edge, step in ((rect.left(), 1), (rect.right(), -1)):
        painter.drawPolygon(
            QPolygon(
                [
                    QPoint(edge, y - size),
                    QPoint(edge + step * size, y),
                    QPoint(edge, y + size),
                ]
            )
        )
    font = painter.font()
    font.setBold(True)
    # largest font (7 pt down to 5 pt) that fits the bar; else a word's first letter
    lines = label.splitlines()
    for point_size in (7, 6, 5):
        font.setPointSize(point_size)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        if max(map(metrics.horizontalAdvance, lines)) + 2 <= rect.width():
            break
    else:
        label = "\n".join(line if line.isdigit() else line[:1] for line in lines)
    height = painter.fontMetrics().height() * len(lines)
    # above the line, or below it when the line is near the top of the bar
    top = y - 4 - height if y - 4 - height >= rect.top() else y + 4
    tag = QRect(rect.left(), top, rect.width(), height)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(0, 0, 0, 190))
    painter.drawRoundedRect(tag, 3, 3)
    painter.setPen(color)
    painter.drawText(tag, Qt.AlignmentFlag.AlignCenter, label)
    painter.restore()


def _palette_running_button_stylesheet(widget: QWidget) -> str:
    palette = widget.palette()
    highlight = palette.color(QPalette.ColorRole.Highlight)
    window = palette.color(QPalette.ColorRole.Window)
    is_dark_theme = window.value() < 128
    running_bg = _blend_qcolors(
        QColor("#21a35a"), highlight, 0.12 if is_dark_theme else 0.08
    )
    running_border = QColor(running_bg).darker(135)
    running_hover_bg = QColor(running_bg).lighter(106)
    running_pressed_bg = QColor(running_bg).darker(108)
    running_fg = QColor("black") if running_bg.lightness() > 150 else QColor("white")
    return (
        "QPushButton { "
        f"background-color: {running_bg.name(QColor.NameFormat.HexRgb)}; "
        f"color: {running_fg.name(QColor.NameFormat.HexRgb)}; "
        f"border: 1px solid {running_border.name(QColor.NameFormat.HexRgb)}; "
        "border-radius: 4px; padding: 4px 10px; font-weight: 600; } "
        "QPushButton:hover { "
        f"background-color: {running_hover_bg.name(QColor.NameFormat.HexRgb)}; "
        f"border: 1px solid {running_border.name(QColor.NameFormat.HexRgb)}; "
        "} "
        "QPushButton:pressed { "
        f"background-color: {running_pressed_bg.name(QColor.NameFormat.HexRgb)}; "
        f"border: 1px solid {running_border.name(QColor.NameFormat.HexRgb)}; "
        "} "
        "QPushButton:disabled { "
        f"background-color: {running_bg.name(QColor.NameFormat.HexRgb)}; "
        f"color: {running_fg.name(QColor.NameFormat.HexRgb)}; "
        f"border: 1px solid {running_border.name(QColor.NameFormat.HexRgb)}; "
        "}"
    )
