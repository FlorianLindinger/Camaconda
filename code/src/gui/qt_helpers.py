import base64
import builtins
import functools
import json
import math
import os
import re
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import ClassVar, Literal

from src.core.utils import print_is_suppressed

# Keep Matplotlib on the same Qt binding as the rest of the app.
os.environ["QT_API"] = "pyside6"

import numpy as np
from PySide6.QtCore import (
    QByteArray,
    QEvent,
    QIODevice,
    QObject,
    QPoint,
    QRect,
    QSaveFile,
    QSettings,
    QSignalBlocker,
    QSize,
    Qt,
    QThread,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QDesktopServices,
    QFont,
    QIcon,
    QImage,
    QIntValidator,
    QPainter,
    QPalette,
    QPen,
    QPixmap,
    QPolygon,
    QTextCursor,
    QTextDocumentFragment,
    QValidator,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QAbstractSpinBox,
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
    QLabel,
    QLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QSplitter,
    QTabBar,
    QTabWidget,
    QTextBrowser,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

################################################
# user interaction with GUI


def popup(
    self=None,
    text="",
    appearance="info",
    buttons=None,
    title=None,
    wait_for_answer=None,
    on_click_function=None,
):
    msg = QMessageBox()

    if appearance.lower() in ["info", "information"]:
        if buttons is None:
            buttons = ["Ok"]
        if title is None:
            title = "Info"
        if wait_for_answer is None:
            wait_for_answer = False
        msg.setIcon(QMessageBox.Icon.Information)
    if appearance.lower() in ["warning"]:
        if buttons is None:
            buttons = ["Ok"]
        if title is None:
            title = "Warning"
        if wait_for_answer is None:
            wait_for_answer = False
        msg.setIcon(QMessageBox.Icon.Warning)
    if appearance.lower() in ["critical", "error"]:
        if buttons is None:
            buttons = ["Continue"]
        if title is None:
            title = "Critical"
        if wait_for_answer is None:
            wait_for_answer = True
        msg.setIcon(QMessageBox.Icon.Critical)
    if appearance.lower() in ["question", "decision"]:
        if buttons is None:
            buttons = ["Yes", "No"]
        if title is None:
            title = "Question"
        if wait_for_answer is None:
            wait_for_answer = True
        msg.setIcon(QMessageBox.Icon.Question)

    msg.setWindowTitle(title)  # type:ignore
    msg.setText(text)
    msg.setMinimumSize(800, 300)

    if self is not None:
        if hasattr(self, "_message_boxes"):
            self._message_boxes.append(msg)
        else:
            self._message_boxes = [msg]

    buttons_dict = {}
    for name in buttons:  # type:ignore
        btn = msg.addButton(
            name, QMessageBox.ButtonRole.AcceptRole
        )  # or RejectRole etc.
        buttons_dict[btn] = name

    if wait_for_answer == True:
        msg.exec()
        if on_click_function is None:
            return buttons_dict[msg.clickedButton()]
        else:
            return on_click_function(buttons_dict[msg.clickedButton()])
    else:
        if on_click_function is not None:
            msg.buttonClicked.connect(on_click_function)
        msg.show()
        return msg


################################################
# Q element generator


def vertical_splitter():
    return QSplitter(Qt.Orientation.Vertical)


def horizontal_splitter():
    return QSplitter(Qt.Orientation.Horizontal)


def horizontal_line(height_pxl=2):
    line = QFrame()
    line.setFrameShape(QFrame.Shape.HLine)
    line.setFrameShadow(QFrame.Shadow.Sunken)
    line.setFixedHeight(height_pxl)  # line size
    # so no change in space taken:
    line.setMaximumHeight(line.sizeHint().height())
    return line


def vertical_line(width_pxl=2):
    line = QFrame()
    line.setFrameShape(QFrame.Shape.VLine)
    line.setFrameShadow(QFrame.Shadow.Sunken)
    line.setLineWidth(width_pxl)
    # so no change in space taken:
    line.setMaximumHeight(line.sizeHint().height())
    return line


################################
# threading related


class SingleRunThread(QObject):
    _data_out = Signal(object)

    def __init__(self, parent_self, function, connected_function, *args):
        super().__init__()
        self._function = function
        self._connected_function = connected_function
        self._args = args

        self._thread = QThread()
        self.moveToThread(self._thread)
        self._data_out.connect(self._connected_function)
        self._thread.started.connect(self._run)
        self._thread.finished.connect(self.deleteLater)
        self._thread.start()
        # not thread safe probably actually:
        if hasattr(parent_self, "_single_execution_threads"):
            parent_self._single_execution_threads.append(self)
        else:
            parent_self._single_execution_threads = [self]

    def _run(self):
        result = self._function(*self._args)
        self._data_out.emit(result)
        self._thread.quit()
        self._thread.wait()


class LoopThread:
    def __init__(
        self,
        parent_self=None,
        looped_function=None,
        on_output_ready_function=None,
        start_running=True,
    ):
        self._thread = QThread()
        self._worker = _LoopWorker(looped_function=looped_function)
        self._worker.moveToThread(self._thread)
        if on_output_ready_function is not None:
            self._worker.data_out_signal.connect(on_output_ready_function)
        self._thread.started.connect(self._worker.run)
        if start_running == True:
            self._worker.paused = False
        else:
            self._worker.paused = True
        self._thread.start()

        if parent_self is not None:
            parent_self.threads.append(self)

    def set_running_state(self, running_state):
        if running_state == True:
            self._worker.paused = False
        else:
            self._worker.paused = True

    def get_running_state(self):
        return not self._worker.paused

    def start(self):
        self._worker.paused = False

    def pause(self):
        self._worker.paused = True

    def quit(self):
        self._worker.exit_signal = True
        self._thread.quit()
        self._thread.wait()


################################
# support code for GUI element coding


def refresh_widget_style(widget):
    style = widget.style()
    if style is not None:
        style.unpolish(widget)
        style.polish(widget)
    widget.update()


def _place_label(self, label="", label_pos="left", moveable=False, align=None):
    """helper to handle label positioning"""
    layout = QVBoxLayout()
    layout.setContentsMargins(0, 0, 0, 0)
    if label in ["", None]:
        layout.addWidget(self.widget)
    else:
        if isinstance(label, str):
            self.label = QLabel(label)
            label = self.label
        if label_pos == "top":
            layout.addWidget(label)
        if label_pos in ["left", "right"]:
            if moveable == True:
                widget_line = QSplitter(Qt.Orientation.Horizontal)
            else:
                widget_line = QHBoxLayout()
                if align is None:
                    self.widget.setSizePolicy(
                        QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
                    )
                if align == "right":
                    widget_line.addStretch()
            if isinstance(label, QLabel):
                label.setWordWrap(True)  # a narrow sidebar wraps it instead of cutting
            if label_pos == "left":
                widget_line.addWidget(label)
                widget_line.addWidget(self.widget)
            else:
                widget_line.addWidget(self.widget)
                widget_line.addWidget(label)
            if moveable == True:
                layout.addWidget(widget_line)  # type:ignore
            else:
                if align == "left":
                    widget_line.addStretch()  # type:ignore
                layout.addLayout(widget_line)  # type:ignore
        else:
            layout.addWidget(self.widget)
        if label_pos == "bottom":
            layout.addWidget(label)
    self.setLayout(layout)


def _fit_spin_box_width(spin_box, texts, *, padding, minimum):
    """Size a number field for the numbers it will hold.

    Limits longer than 8 characters (e.g. ±1e9 meaning "no limit") don't count: the
    field fits the current value and short limits, plus room for 2 more digits.
    """
    current = texts[-1]
    expected = [text for text in texts[:-1] if len(text) <= 8] + [current + "00"]
    prefix_suffix = spin_box.prefix() + spin_box.suffix()
    special = spin_box.specialValueText()
    metrics = spin_box.fontMetrics()
    width = max(
        metrics.horizontalAdvance(text + prefix_suffix) for text in [*expected, special]
    )
    spin_box.setFixedWidth(max(minimum, int(width + padding)))


def _block_widget_signals(method):
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        blocker = QSignalBlocker(self.widget)
        try:
            return method(self, *args, **kwargs)
        finally:
            del blocker  # ensures unblocking even on exception

    return wrapper


class ValueWidget(QWidget):
    # helper parent class to define common methods and make child classes searchable
    def __init__(
        self, restore_closed_state=True, trigger_on_restored_state=True, tooltip=None
    ):
        super().__init__()
        self.restore_closed_state = restore_closed_state
        self.trigger_on_restored_state = trigger_on_restored_state

        if tooltip is not None:
            QTimer.singleShot(0, lambda: self.widget.setToolTip(tooltip))  # type:ignore

    def set_and_trigger(self, value):
        self.set(value)  # must bedefined by child class
        self.trigger()

    def set(self, value):
        # must be defined in child class
        raise NotImplementedError(
            'Child classes with parent "ValueWidget"" must implement "set" method.'
        )

    def get(self):
        # must be defined in child class
        raise NotImplementedError(
            'Child classes with parent "ValueWidget"" must implement "get" method.'
        )

    def trigger(self):
        if getattr(self, "trigger_function", None) is not None:
            self.trigger_function(self.get())


##########################
# GUI elements


class ColoredProgressBar(QWidget):
    # Internal scale factor: map float range to integers with this precision
    _SCALE = 10000
    label: None | QLabel

    def __init__(
        self,
        label_text="",
        unit="",
        min_val: float = 0.0,
        max_val: float = 100.0,
        label=True,
        label_right=True,
    ):
        super().__init__()

        self.min_val = float(min_val)
        self.max_val = float(max_val)
        self._current_float_val = self.min_val
        self._override_color = None
        self._last_style_key = None
        self.progress = _TickedProgressBar()
        # Map float range to integer range using scale factor
        self.progress.setRange(
            int(self.min_val * self._SCALE), int(self.max_val * self._SCALE)
        )
        self.progress.setValue(int(self.min_val * self._SCALE))
        self.progress.setTextVisible(False)  # hide default text inside bar

        layout = QHBoxLayout()
        if label == True:
            self.label_text = label_text
            self.unit = unit
            self.label = QLabel(f"{label_text} {unit}")
            if label_right == True:
                layout.addWidget(self.progress)
                layout.addWidget(self.label)
            else:
                layout.addWidget(self.label)
                layout.addWidget(self.progress)
        else:
            layout.addWidget(self.progress)
            self.label = None
        self.setLayout(layout)

    def set(self, value):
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

    def get(self):
        return self._current_float_val

    def get_fill_percent(self):
        lo = float(self.progress.minimum())
        hi = float(self.progress.maximum())
        v = float(self.progress.fill_value)
        if hi <= lo:
            return 0.0
        return float(np.clip((v - lo) / (hi - lo) * 100.0, 0.0, 100.0))

    def set_markers(self, markers):
        """Marks on the bar: list of (value, color[, label]) in the bar's units."""
        self.progress.set_markers(
            [
                (int(np.clip(v, self.min_val, self.max_val) * self._SCALE), c, *label)
                for v, c, *label in markers
            ]
        )

    def set_override_color(self, color=None):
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

    def _update_color(self):
        frac = (self._current_float_val - self.min_val) / max(
            1e-9, self.max_val - self.min_val
        )
        self._update_frame_style()
        # The chunk is painted by the bar itself: changing a style sheet on every value
        # re-styles the widget each time, which made the whole GUI sluggish.
        self.progress.set_chunk_color(self._jet_colormap(frac))

    def _update_frame_style(self):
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


class IntSelector(ValueWidget):
    """does not select the value when changed and changes the value to max_int/min_int value instead of preventing to enter it. Commits value on change"""

    def __init__(
        self,
        on_change=None,
        start_value=0,
        min_int=-(2**31),
        max_int=2**31 - 1,
        step=1,
        label="",
        label_pos="left",
        restore_closed_state=True,
        trigger_on_restored_state=True,
    ):
        super().__init__(
            restore_closed_state=restore_closed_state,
            trigger_on_restored_state=trigger_on_restored_state,
        )
        self.widget = _IntSpinBox()
        self.widget.valueChanged.connect(self.trigger)

        self.trigger_function = on_change

        _place_label(self, label, label_pos, align="left")

        self.set_maximum(max_int)
        self.set_minimum(min_int)
        self.set(start_value)

        self.widget.setSingleStep(step)
        self.widget.setWrapping(False)
        self.widget.setReadOnly(False)
        self.widget.setKeyboardTracking(False)  # commit on finish
        self.widget.setCorrectionMode(
            QAbstractSpinBox.CorrectionMode.CorrectToNearestValue
        )
        self.widget.lineEdit().installEventFilter(self)

        self.widget.valueChanged.connect(
            lambda _: QTimer.singleShot(0, self.widget.lineEdit().deselect)
        )

        self.widget.lineEdit().setValidator(
            QIntValidator(-2147483648, 2147483647, self.widget)
        )
        self.widget.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.widget.valueChanged.connect(self._update_compact_min_width)
        self._update_compact_min_width()

    def _update_compact_min_width(self):
        texts = [str(self.get_minimum()), str(self.get_maximum()), str(self.get())]
        # room for text, line-edit paddings, and spin buttons
        _fit_spin_box_width(self.widget, texts, padding=48, minimum=64)

    def set_maximum(self, value):
        if value is None:
            value = 2**31 - 1
        self.widget.setMaximum(value)
        self._update_compact_min_width()

    def set_minimum(self, value):
        if value is None:
            value = -(2**31)
        self.widget.setMinimum(value)
        self._update_compact_min_width()

    def get_maximum(self):
        return self.widget.maximum()

    def get_minimum(self):
        return self.widget.minimum()

    @_block_widget_signals
    def set(self, value):
        self.widget.setValue(int(value))
        self._update_compact_min_width()

    def get(self):
        return self.widget.value()

    def eventFilter(self, obj, event):
        """needed to deselect number when pressing increment buttons"""
        if event.type() in (QEvent.Type.FocusIn, QEvent.Type.MouseButtonPress):
            QTimer.singleShot(0, self.widget.lineEdit().deselect)
        return super().eventFilter(obj, event)


class FloatSelector(ValueWidget):
    """Float variant of IntSelector with the same compact behavior."""

    def __init__(
        self,
        on_change=None,
        start_value=0.0,
        min_float=-1e12,
        max_float=1e12,
        step=0.1,
        decimals=2,
        label="",
        label_pos="left",
        restore_closed_state=True,
        trigger_on_restored_state=True,
        empty_at_minimum=False,
        select_all_on_focus=False,
    ):
        super().__init__(
            restore_closed_state=restore_closed_state,
            trigger_on_restored_state=trigger_on_restored_state,
        )
        self._select_all_on_focus = select_all_on_focus
        self.widget = _FloatSpinBox(empty_at_minimum=empty_at_minimum)
        self.widget.valueChanged.connect(self.trigger)

        self.trigger_function = on_change

        _place_label(self, label, label_pos, align="left")

        self.widget.setDecimals(int(decimals))
        self.set_maximum(max_float)
        self.set_minimum(min_float)
        self.set(start_value)

        self.widget.setSingleStep(float(step))
        self.widget.setWrapping(False)
        self.widget.setReadOnly(False)
        self.widget.setKeyboardTracking(False)
        self.widget.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.widget.setCorrectionMode(
            QAbstractSpinBox.CorrectionMode.CorrectToNearestValue
        )
        self.widget.lineEdit().installEventFilter(self)

        self.widget.valueChanged.connect(
            lambda _: QTimer.singleShot(0, self.widget.lineEdit().deselect)
        )

        self.widget.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.widget.valueChanged.connect(self._update_compact_min_width)
        self._update_compact_min_width()

    def add_slider(self, steps=1000, *, inline=False):
        """A slider hidden until ``set_slider_range`` gives it a range.

        With a side label, ``inline`` puts the slider between the label and value.
        Dragging changes the value at once; the field still takes exact values."""
        self.slider = _NoWheelSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, int(steps))
        self.slider.valueChanged.connect(self._on_slider_moved)
        self.slider.hide()
        self._slider_range: tuple[float, float] | None = None
        self._slider_log = False
        layout = self.layout()
        row = layout.itemAt(0).layout() if inline else None
        if isinstance(row, QHBoxLayout):
            row.insertWidget(1, self.slider, 1)
        else:
            self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
            self.setStyleSheet(
                "FloatSelector { border: 1px solid palette(mid); border-radius: 4px; }"
            )
            layout.setContentsMargins(6, 4, 6, 4)
            layout.setSpacing(4)
            layout.addWidget(self.slider)
        self.widget.valueChanged.connect(self._sync_slider)

    def set_slider_range(self, limits, logarithmic=False):
        """``limits`` = (low, high) or None (hides the slider). Logarithmic: equal slider
        distances are equal factors (good for exposure times)."""
        low, high = limits if limits is not None else (0.0, 0.0)
        if not high > low or (logarithmic and low <= 0):
            self._slider_range = None
            self.slider.hide()
            return
        self._slider_range = (float(low), float(high))
        self._slider_log = logarithmic
        self.slider.show()
        self._sync_slider()

    def _on_slider_moved(self, position):
        if self._slider_range is None:
            return
        low, high = self._slider_range
        fraction = position / self.slider.maximum()
        if self._slider_log:
            value = low * (high / low) ** fraction
        else:
            value = low + (high - low) * fraction
        self.set_and_trigger(value)

    def _sync_slider(self, *_):
        if getattr(self, "slider", None) is None or self._slider_range is None:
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

    def _display_text(self, value):
        return self.widget.textFromValue(float(value))

    def _update_compact_min_width(self):
        texts = [
            self._display_text(self.get_minimum()),
            self._display_text(self.get_maximum()),
            self._display_text(self.get()),
        ]
        _fit_spin_box_width(self.widget, texts, padding=24, minimum=48)

    def set_maximum(self, value):
        self.widget.setMaximum(float(value))
        self._update_compact_min_width()

    def set_minimum(self, value):
        self.widget.setMinimum(float(value))
        self._update_compact_min_width()

    def get_maximum(self):
        return self.widget.maximum()

    def get_minimum(self):
        return self.widget.minimum()

    @_block_widget_signals
    def set(self, value):
        self.widget.setValue(float(value))
        self._update_compact_min_width()
        self._sync_slider()

    def get(self):
        return float(self.widget.value())

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Type.FocusIn, QEvent.Type.MouseButtonPress):
            editor = self.widget.lineEdit()
            select = editor.selectAll if self._select_all_on_focus else editor.deselect
            QTimer.singleShot(0, select)
        return super().eventFilter(obj, event)


class Bulb(QWidget):
    def __init__(self, color="green", on=False, label="", label_pos="left"):
        super().__init__()
        self.widget = QWidget()
        _place_label(self, label, label_pos)

        self._on = on
        self._color = color
        self.setFixedSize(30, 30)

    def set_state(self, state):
        self._on = state
        self.update()

    def get_state(self):
        return self._on

    def toggle(self):
        self._on = not self._on
        self.update()

    def set_color(self, color):
        color = QColor(color)
        if color.isValid():
            self._color = color
            self.update()

    def get_color(self):
        return self._color

    def _dim_color(self, c: str, sat=0.35, val=0.55) -> QColor:
        h, s, v, a = QColor(c).getHsv()
        if h == -1:
            h = 0
        dc = QColor()
        dc.setHsv(h, int(s * sat), int(v * val), a)
        return dc

    def _bright_color(self, c: str, factor=130) -> QColor:
        # factor > 100 → lighter; try 170-200 for strong glow
        return QColor(c).lighter(factor)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().adjusted(6, 6, -6, -6)
        r = min(rect.width(), rect.height())
        x = rect.center().x() - r // 2
        y = rect.center().y() - r // 2
        if self._on == True:
            fill = self._bright_color(self._color)
        else:
            fill = self._dim_color(self._color)

        p.setBrush(QBrush(fill))
        p.setPen(QPen(QColor(60, 60, 60), 2))
        p.drawEllipse(x, y, r, r)
        p.end()


class Slider(ValueWidget):
    def __init__(
        self,
        min_val=0,
        max_val=100,
        start_val=None,
        on_change=None,
        set_to_edge_for_out_of_range_setbox=True,
        allow_scroll=False,
        setbox_pos="top right",
        label="",
        label_pos="top left",
        restore_closed_state=True,
        trigger_on_restored_state=True,
    ):
        super().__init__(
            restore_closed_state=restore_closed_state,
            trigger_on_restored_state=trigger_on_restored_state,
        )

        self.on_change_function = on_change
        self.set_to_edge_for_out_of_range_setbox = set_to_edge_for_out_of_range_setbox
        self.trigger_function = self.on_change_function

        if setbox_pos is None:
            setbox_pos = ""
        if label_pos is None:
            label_pos = ""
        if (
            ("top" in setbox_pos or "bottom" in setbox_pos)
            and "left" not in setbox_pos
            and "right" not in setbox_pos
        ):
            setbox_pos += "right"
        if (
            ("top" in label_pos or "bottom" in label_pos)
            and "left" not in label_pos
            and "right" not in label_pos
        ):
            label_pos += "left"

        self.min_val = min_val
        self.max_val = max_val

        # slider
        self.slider = _NoWheelSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(self.min_val, self.max_val)
        self.slider.valueChanged.connect(self.trigger)

        # setbox
        self.setbox = QLineEdit()
        self.setbox.editingFinished.connect(self._on_line_edit_finished)

        if start_val is not None:
            self.set(start_val)

        # label
        label = QLabel(label)

        # top line
        top_line = QHBoxLayout()
        if "top" in label_pos and "left" in label_pos:
            top_line.addWidget(label)
        if "top" in setbox_pos and "left" in setbox_pos:
            top_line.addWidget(self.setbox)
        if "top" in label_pos and "right" in label_pos:
            top_line.addWidget(label)
        if "top" in setbox_pos and "right" in setbox_pos:
            top_line.addWidget(self.setbox)

        # slider line
        slider_line = QSplitter(Qt.Orientation.Horizontal)
        if "top" not in label_pos and "bottom" not in label_pos and "left" in label_pos:
            slider_line.addWidget(label)
        if (
            "top" not in setbox_pos
            and "bottom" not in setbox_pos
            and "left" in setbox_pos
        ):
            slider_line.addWidget(self.setbox)
        slider_line.addWidget(self.slider)
        if (
            "top" not in label_pos
            and "bottom" not in label_pos
            and "right" in label_pos
        ):
            slider_line.addWidget(label)
        if (
            "top" not in setbox_pos
            and "bottom" not in setbox_pos
            and "right" in setbox_pos
        ):
            slider_line.addWidget(self.setbox)

        # bottom line
        bottom_line = QHBoxLayout()
        if "bottom" in label_pos and "left" in label_pos:
            bottom_line.addWidget(label)
        if "bottom" in setbox_pos and "left" in setbox_pos:
            bottom_line.addWidget(self.setbox)
        if "bottom" in label_pos and "right" in label_pos:
            bottom_line.addWidget(label)
        if "bottom" in setbox_pos and "right" in setbox_pos:
            bottom_line.addWidget(self.setbox)

        # vertically stack lines
        layout = QVBoxLayout()
        if top_line.count() > 0:
            layout.addLayout(top_line)
        layout.addWidget(slider_line)
        if bottom_line.count() > 0:
            layout.addLayout(bottom_line)
        self.setLayout(layout)

        if allow_scroll == False:

            def wheelEvent(event):
                event.ignore()

            self.slider.wheelEvent = wheelEvent

    def set(self, value):
        self.slider.setValue(round(float(value)))
        self.setbox.setText(str(value))

    def get(self):
        return self.setbox.text()

    def _on_line_edit_finished(self):
        try:
            val = round(float(self.setbox.text()))
            if self.min_val <= val <= self.max_val:
                self.slider.setValue(val)
            else:
                if self.set_to_edge_for_out_of_range_setbox == True:
                    if val > self.max_val:
                        self.slider.setValue(self.max_val)
                        self.setbox.setText(str(self.max_val))
                    else:
                        self.slider.setValue(self.min_val)
                        self.setbox.setText(str(self.min_val))
                else:
                    # reset to current slider value if out of range
                    self.setbox.setText(str(self.slider.value()))
            self.trigger()
        except ValueError:
            # reset to current slider value if invalid input
            self.setbox.setText(str(self.slider.value()))


class InputLine(QWidget):
    def __init__(
        self,
        label="",
        label_pos="left",
        start_text=None,
        placeholder_text="",
        on_enter_function=lambda _: None,
        on_change=lambda _: None,
    ):
        super().__init__()

        self.on_enter_function = on_enter_function
        self.on_change_function = on_change

        self.widget = QLineEdit()
        self.widget.setPlaceholderText(placeholder_text)
        self.widget.returnPressed.connect(self.trigger)
        self.widget.textEdited.connect(self.on_change_function)
        if start_text is not None:
            self.set_and_trigger(start_text)

        _place_label(self, label, label_pos)

    def trigger(self):
        self.on_enter_function(self.get())

    @_block_widget_signals
    def set(self, value):
        self.widget.setText(value)

    def get(self):
        return self.widget.text()

    def set_and_trigger(self, value):
        self.set(str(value))
        self.trigger()


class OutputLine(QWidget):
    def __init__(self, label="", label_pos="left", placeholder_text=""):
        super().__init__()

        self.widget = QLineEdit()
        self.widget.setPlaceholderText(placeholder_text)
        self.widget.setReadOnly(True)

        _place_label(self, label, label_pos)


class CommandLine(QWidget):
    def __init__(
        self,
        on_enter_function,
        placeholder_text="",
        clear_command="clear",
        output=None,
        label="",
        label_pos="left",
    ):
        super().__init__()

        self.clear_command = clear_command
        self.output = output
        self.on_enter_function = on_enter_function

        self.widget = QLineEdit()
        self.history = []
        self.history_index = -1
        self.widget.returnPressed.connect(self._handle_enter)
        self.widget.setPlaceholderText(placeholder_text)
        self.widget_original_keyPressEvent = self.widget.keyPressEvent
        self.widget.keyPressEvent = self.new_keyPressEvent

        _place_label(self, label, label_pos)

    def _handle_enter(self):
        text = self.widget.text().strip()
        if text:
            self.history.append(text)
            self.history_index = -1
            if text == self.clear_command and self.output is not None:
                self.output.clear()
            else:
                if self.output is not None:
                    self.output.log(text)
                self.on_enter_function(text)
            self.widget.clear()

    def new_keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            # Let the base class handle it and emit returnPressed
            self.widget_original_keyPressEvent(event)
            return
        elif event.key() == Qt.Key.Key_Up:
            if self.history:
                if self.history_index == -1:
                    self.history_index = len(self.history)
                if self.history_index > 0:
                    self.history_index -= 1
                    self.widget.setText(self.history[self.history_index])
            return
        elif event.key() == Qt.Key.Key_Down:
            if self.history:
                if self.history_index == -1:
                    # Already on cleared line, do nothing
                    pass
                elif self.history_index < len(self.history) - 1:
                    self.history_index += 1
                    self.widget.setText(self.history[self.history_index])
                else:
                    self.history_index = -1
                    self.widget.clear()
            return
        self.widget_original_keyPressEvent(event)


class OutputTerminal(QWidget):
    """Display messages and optionally mirror print calls."""

    # signal for thread safety for external log call
    _append_log_signal = Signal(str, bool)
    message_changed = Signal(str)

    def __init__(
        self,
        label="",
        label_pos="left",
        copy_prints_to_log=True,
        max_history=10_000,
        min_lines=8,
    ):
        super().__init__()

        self.enable_logging = True
        self.min_lines = min_lines

        self.widget = QTextBrowser()
        self.widget.setReadOnly(True)
        self.widget.setLineWrapMode(QTextEdit.LineWrapMode.NoWrap)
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

        _place_label(self, label, label_pos)
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.addWidget(QLabel("Messages"))
        header.addStretch(1)
        header.addWidget(self.clear_button)
        self.layout().insertLayout(0, header)

        # signal for thread safety for external log call
        self._append_log_signal.connect(
            self._append_log, type=Qt.ConnectionType.QueuedConnection
        )

        self._print_hook = None
        if copy_prints_to_log:
            self.builtins_original_print = builtins.print

            def _print_and_log(*args, **kwargs):
                if print_is_suppressed():
                    return
                sep = kwargs.pop("sep", " ")
                end = kwargs.pop("end", "\n")
                file = kwargs.pop("file", None)
                fl = kwargs.pop("flush", False)
                self.log(*args, sep=sep, end=end)
                self.builtins_original_print(
                    *args, sep=sep, end=end, file=file, flush=fl
                )

            self._print_hook = _print_and_log
            builtins.print = self._print_hook

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._update_minimum_height()

    def _update_minimum_height(self):
        """Reserve full text lines even when the horizontal scrollbar appears."""
        line = self.widget.fontMetrics().lineSpacing()
        frame = 2 * self.widget.frameWidth() + 2 * int(
            self.widget.document().documentMargin()
        )
        scrollbar = self.widget.horizontalScrollBar().sizeHint().height()
        self.widget.setMinimumHeight(line * self.min_lines + frame + scrollbar)

    def _on_message_scroll(self, value):
        self._follow_messages = value == self.widget.verticalScrollBar().maximum()

    def _on_message_range_changed(self, low, high):
        if low == high:
            self._follow_messages = True
        if self._follow_messages:
            self.widget.verticalScrollBar().setValue(high)

    def _append_log(self, html, show_in_status):
        # runs on GUI thread
        self.widget.append(html)
        if show_in_status:
            message = QTextDocumentFragment.fromHtml(html).toPlainText().strip()
            if message:
                self.message_changed.emit(message)
        if self.max_history:
            doc = self.widget.document()
            while doc.blockCount() > self.max_history:
                cursor = self.widget.textCursor()
                cursor.movePosition(QTextCursor.MoveOperation.Start)
                cursor.select(QTextCursor.SelectionType.LineUnderCursor)
                cursor.removeSelectedText()
                cursor.deleteChar()

    def _on_anchor_clicked(self, url):
        try:
            # Handle local files directly on Windows; fallback to Qt handler.
            local_path = url.toLocalFile() if hasattr(url, "toLocalFile") else ""
            if local_path:
                os.startfile(local_path)  # type: ignore[attr-defined]
                return
            QDesktopServices.openUrl(url)
        except OSError:
            return  # keep the GUI stable if the file can't be opened

    def log(
        self,
        *text,
        sep=" ",
        end="\n",
        color=None,
        bold=False,
        bg=None,
        warn=False,
    ):
        if self.enable_logging == False:
            return

        text = str(sep).join([str(t) for t in text]) + str(end)

        if warn == True:
            if color is None:
                color = "white"
            if bg is None:
                bg = "red"
            if bold is None:
                bold = True

        lines = text.split("\n")
        show_in_status = True
        for i, line in enumerate(lines):
            if i == len(lines) - 1 and line == "":
                break
            style = ""
            line_color = color or self._auto_color(line)
            if re.match(r"\[(error|warning|problem)\]", line.strip().lower()):
                line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {line}"
            if line_color:
                style += f"color: {line_color};"
            if bg:
                style += f"background-color: {bg};"
            html = f"<span style='{style}'>{line}</span>"
            if bold:
                html = f"<b>{html}</b>"

            if i == len(lines) - 1:
                html += "<br>"
            has_text = bool(line.strip())
            self._append_log_signal.emit(html, show_in_status and has_text)
            if has_text:
                show_in_status = False

    def clear(self):
        self.widget.clear()
        self.message_changed.emit("")

    def _auto_color(self, line):
        """Errors red, warnings/problems orange; a traceback block stays red."""
        lowered = line.strip().lower()
        if re.match(r"(\[error\]|error\b|traceback|\w+(error|exception)\b:)", lowered):
            self._in_error_block = True
            return _ERROR_COLOR
        if self._in_error_block and (line.startswith((" ", "=")) or not lowered):
            return _ERROR_COLOR
        self._in_error_block = False
        if re.match(r"(\[warning\]|\[problem\]|warning\b)", lowered):
            return _WARNING_COLOR
        return None

    def closeEvent(self, event):
        if builtins.print is self._print_hook:
            builtins.print = self.builtins_original_print
        super().closeEvent(event)


class Dropdown(ValueWidget):
    def __init__(
        self,
        values=(),
        on_select_function=None,
        label="",
        label_pos="left",
        restore_closed_state=True,
        trigger_on_restored_state=True,
    ):
        super().__init__(
            restore_closed_state=restore_closed_state,
            trigger_on_restored_state=trigger_on_restored_state,
        )

        self.on_select_function = on_select_function
        self.trigger_function = self.on_select_function

        self.widget = QComboBox()
        self.widget.setEditable(False)
        # as wide as the space allows, down to a few characters (long entries elide)
        self.widget.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.widget.setMinimumContentsLength(6)
        self.widget.addItems(values)
        self.widget.currentTextChanged.connect(self.on_select_function)

        _place_label(self, label, label_pos)

    def refresh_values_on_open(self, get_values):
        show_popup = self.widget.showPopup

        def refresh_and_show():
            self.set_values(get_values())
            show_popup()

        self.widget.showPopup = refresh_and_show

    def preview_on_highlight(self, callback):
        self.widget.textHighlighted.connect(callback)

    @_block_widget_signals
    def set(self, value):
        self.widget.setCurrentText(value)

    def get(self):
        return self.widget.currentText()

    @_block_widget_signals
    def set_values(self, values):
        current = self.get()
        self.widget.clear()
        self.widget.addItems(values)
        self.widget.setCurrentText(current)


class SourceDropdown(ValueWidget):
    """Dropdown whose entries come from ``list_function() -> [(key, description), ...]``,
    refreshed each time it opens (e.g. connected cameras). ``get()`` returns the key."""

    def __init__(
        self, list_function, on_change=None, empty_text="Nothing selected", label=""
    ):
        super().__init__()
        self.list_function = list_function
        self.trigger_function = on_change
        self.empty_text = empty_text
        self._last_triggered = None
        self.widget = QComboBox()
        self.widget.setMaxVisibleItems(20)
        self.widget.activated.connect(lambda _index: self.trigger())
        self._original_show_popup = self.widget.showPopup
        self.widget.showPopup = self._show_popup
        self.set("")
        _place_label(self, label, "top")

    @_block_widget_signals
    def set(self, value):
        value = str(value or "")
        self.widget.clear()
        self.widget.addItem(self.empty_text, "")
        if value:
            descriptions = dict(self._entries())
            self.widget.addItem(descriptions.get(value, f"{value} (not found)"), value)
            self.widget.setCurrentIndex(1)

    def get(self):
        return self.widget.currentData() or ""

    def forget_last_trigger(self):
        """The next pick triggers even if it is the same entry as last time."""
        self._last_triggered = None

    def trigger(self):
        value = self.get()
        if value != self._last_triggered:
            self._last_triggered = value
            if self.trigger_function is not None:
                self.trigger_function(value)

    def _entries(self):
        try:
            return list(self.list_function())
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            return []

    def _show_popup(self):
        current = self.get()
        self.widget.blockSignals(True)
        self.widget.clear()
        self.widget.addItem(self.empty_text, "")
        for key, description in self._entries():
            self.widget.addItem(description, key)
            if key == current:
                self.widget.setCurrentIndex(self.widget.count() - 1)
        self.widget.blockSignals(False)
        self._original_show_popup()


class CollapsibleSection(ValueWidget):
    """Titled group of widgets that folds away with a click. ``get()`` = expanded."""

    def __init__(self, title, *widgets, expanded=True, tooltip=None):
        super().__init__(trigger_on_restored_state=False)
        self.setObjectName(f"section_{title}")
        self.toggle = QToolButton()
        self.toggle.setText(title)
        self.toggle.setCheckable(True)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._style_header(nested=False)
        self.toggle.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        if tooltip:
            self.toggle.setToolTip(tooltip)
        self.toggle.toggled.connect(self._apply_expanded)
        self.widget = self.toggle
        self.content = QWidget()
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

    def add(self, *widgets):
        for widget in widgets:
            if isinstance(widget, CollapsibleSection):
                widget._style_header(nested=True)
            if isinstance(widget, QWidget):
                self.content_layout.addWidget(widget)
            else:
                self.content_layout.addLayout(widget)

    def set(self, value):
        expanded = (
            str(value).lower() in ("true", "1")
            if isinstance(value, str)
            else bool(value)
        )
        self.toggle.setChecked(expanded)
        self._apply_expanded(expanded)

    def get(self):
        return self.toggle.isChecked()

    def _style_header(self, *, nested):
        background = "window" if nested else "midlight"
        weight = 500 if nested else 700
        self.toggle.setStyleSheet(
            f"QToolButton {{ background: palette({background}); color: palette(window-text); "
            f"border: 1px solid palette(mid); border-radius: 3px; font-weight: {weight}; "
            "padding: 2px 5px; text-align: left; }"
            "QToolButton:hover { background: palette(highlight); "
            "color: palette(highlighted-text); }"
        )

    def _apply_expanded(self, expanded):
        self.toggle.setArrowType(
            Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow
        )
        self.content.setVisible(bool(expanded))


class Button(QWidget):
    def __init__(
        self, on_click_function, text, label="", label_pos="left", tooltip=None
    ):
        super().__init__()

        self.on_click_function = on_click_function
        self._idle_text = str(text)
        self._running = False
        self._enabled_before_running = True
        self._stylesheet_before_running = ""

        self.widget = QPushButton(text)
        # lambda needed because the Qt binding passes the button bool to the callback
        self.widget.clicked.connect(lambda _: self.on_click_function())

        if tooltip is not None:
            self.widget.setToolTip(tooltip)

        _place_label(self, label, label_pos)

    def set_running_appearance(self, text=None):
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

    def stop_running_appearance(self):
        if not self._running:
            return
        self._running = False
        self.widget.setText(self._idle_text)
        self.widget.setStyleSheet(self._stylesheet_before_running)
        self.widget.setEnabled(self._enabled_before_running)
        refresh_widget_style(self.widget)

    def start_running_appearance(self, text=None):
        self.set_running_appearance(text=text)


class Switch(ValueWidget):
    def __init__(
        self,
        start_value: Literal[0, 1],
        left_text: str,
        right_text: str,
        on_change=None,
        label="",
        label_pos="top left",
        restore_closed_state=True,
        trigger_on_restored_state=True,
    ) -> None:
        super().__init__(
            restore_closed_state=restore_closed_state,
            trigger_on_restored_state=trigger_on_restored_state,
        )
        self.trigger_function = on_change

        self.left_button = QPushButton(left_text)
        self.right_button = QPushButton(right_text)

        self.left_button.setCheckable(True)
        self.right_button.setCheckable(True)
        self.left_button.clicked.connect(lambda _checked=False: self.trigger())
        self.right_button.clicked.connect(lambda _checked=False: self.trigger())

        if start_value == 0:
            self.left_button.setChecked(True)
        else:
            self.right_button.setChecked(True)

        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.group.addButton(self.left_button, 0)
        self.group.addButton(self.right_button, 1)

        standard_button_height = 22
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.widget = QWidget()
        self.widget.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )
        layout = QHBoxLayout(self.widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.left_button.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.right_button.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.left_button.setFixedHeight(standard_button_height)
        self.right_button.setFixedHeight(standard_button_height)
        self.widget.setFixedHeight(standard_button_height)
        layout.addWidget(self.left_button)
        layout.addWidget(self.right_button)

        button_style = """
            QPushButton {
                padding: 0px 14px;
                border: 1px solid #666666;
                background-color: #2b2b2b;
                color: #dcdcdc;
                font-weight: 500;
                min-width: 80px;
                outline: none;
            }
            QPushButton:hover {
                background-color: #353535;
            }
            QPushButton:checked {
                background-color: #4a90e2;
                color: white;
            }
            QPushButton:pressed {
                background-color: #3b78c2;
            }
            QPushButton:focus {
                outline: none;
                border-color: #6aa9ff;
            }
            QPushButton:disabled {
                background-color: #1f1f1f;
                color: #7a7a7a;
                border-color: #4d4d4d;
            }
            QPushButton:checked:disabled {
                background-color: #44576f;
                color: #c7d3df;
                border-color: #55697f;
            }
        """

        self.left_button.setStyleSheet(
            button_style
            + """
            QPushButton {
                border-right: none;
                border-top-left-radius: 8px;
                border-bottom-left-radius: 8px;
            }
            """
        )

        self.right_button.setStyleSheet(
            button_style
            + """
            QPushButton {
                border-top-right-radius: 8px;
                border-bottom-right-radius: 8px;
            }
            """
        )

        self.left_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.right_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        helper_label_pos = str(label_pos or "").lower()
        if "top" in helper_label_pos:
            helper_label_pos = "top"
        elif "bottom" in helper_label_pos:
            helper_label_pos = "bottom"
        elif "right" in helper_label_pos:
            helper_label_pos = "right"
        else:
            helper_label_pos = "left"
        _place_label(self, label, helper_label_pos)

    def get(self) -> Literal[0, 1]:
        return self.group.checkedId()  # type:ignore

    def get_text(self) -> str:
        button = self.group.checkedButton()
        return button.text() if button is not None else ""

    def set(self, value: Literal[0, 1] | str):
        button = self.group.button(int(value))
        if button is not None:
            button.setChecked(True)

    def setEnabled(self, enabled):
        super().setEnabled(enabled)
        self.widget.setEnabled(bool(enabled))
        self.left_button.setEnabled(bool(enabled))
        self.right_button.setEnabled(bool(enabled))
        refresh_widget_style(self.left_button)
        refresh_widget_style(self.right_button)
        refresh_widget_style(self.widget)


class RadioButtons(ValueWidget):
    def __init__(
        self,
        on_change=None,
        button_labels=None,
        rows=1,
        columns=1,
        start_value=None,
        label="",
        label_pos="left",
        restore_closed_state=True,
        trigger_on_restored_state=True,
    ):
        super().__init__(
            restore_closed_state=restore_closed_state,
            trigger_on_restored_state=trigger_on_restored_state,
        )
        assert button_labels is not None, "Must define button_labels parameter"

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
        self.buttons = []
        self.buttons_by_id = {}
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

        _place_label(self, label, label_pos)

    def _on_button_toggled(self, checked):
        if checked:
            self.trigger()

    def get(self):
        checked_id = self.group.checkedId()
        return None if checked_id == -1 else checked_id

    def get_text(self):
        button = self.group.checkedButton()
        return button.text() if button is not None else ""

    def set(self, value):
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


class Checkbox(ValueWidget):
    def __init__(
        self,
        on_change=None,
        label="",
        label_pos="right",
        align="left",
        start_value=False,
        restore_closed_state=True,
        trigger_on_restored_state=True,
    ):
        super().__init__(
            restore_closed_state=restore_closed_state,
            trigger_on_restored_state=trigger_on_restored_state,
        )
        self.widget = QCheckBox()
        self.widget.stateChanged.connect(self.trigger)
        self.set(start_value)  # was ignored before

        self.trigger_function = on_change

        _place_label(self, label, label_pos, align=align)

    @_block_widget_signals
    def set(self, value):
        checked = (
            value.strip().lower() in ("true", "1")
            if isinstance(value, str)
            else bool(value)
        )
        self.widget.setChecked(checked)

    def get(self):
        return bool(self.widget.isChecked())


class FilePathSelector(ValueWidget):
    def __init__(
        self,
        start_value=None,
        label="Select File",
        box_pos="bottom",
        read_only_textbox=False,
        placeholder_text="",
        trigger_function=None,
        restore_closed_state=True,
        trigger_on_restored_state=True,
    ):
        super().__init__(
            restore_closed_state=restore_closed_state,
            trigger_on_restored_state=trigger_on_restored_state,
        )

        self.label = label
        self.trigger_function = trigger_function

        self.widget = QPushButton(label)
        self.widget.clicked.connect(self._on_open_file_path_menu)

        self.path_box = QLineEdit()
        self.path_box.setPlaceholderText(placeholder_text)
        if read_only_textbox:
            self.path_box.setReadOnly(True)
        if self.trigger_function is not None:
            self.path_box.textChanged.connect(self.trigger_function)

        if start_value is not None:
            self.set(start_value)

        _place_label(self, label=self.path_box, label_pos=box_pos)

    def _on_open_file_path_menu(self):
        path, _ = QFileDialog.getOpenFileName(self, self.label)
        if path:  # empty if the dialog was cancelled
            self.path_box.setText(path)

    def set(self, value):
        self.path_box.setText(str(value))

    def get(self):
        return self.path_box.text()


class FolderPathSelector(ValueWidget):
    def __init__(
        self,
        label="Select Folder",
        box_pos="bottom",
        read_only_textbox=False,
        placeholder_text="",
        trigger_function=None,
        restore_closed_state=True,
        trigger_on_restored_state=True,
    ):
        super().__init__(
            restore_closed_state=restore_closed_state,
            trigger_on_restored_state=trigger_on_restored_state,
        )

        self.label = label

        self.trigger_function = trigger_function

        self.widget = QPushButton(label)
        self.widget.clicked.connect(self._on_open_path_menu)

        self.path_box = QLineEdit()
        self.path_box.setPlaceholderText(placeholder_text)
        if read_only_textbox:
            self.path_box.setReadOnly(True)
        if self.trigger_function is not None:
            self.path_box.textChanged.connect(self.trigger_function)

        _place_label(self, label=self.path_box, label_pos=box_pos)

    def _on_open_path_menu(self):
        path = QFileDialog.getExistingDirectory(self, self.label)
        if path:  # empty if the dialog was cancelled
            self.path_box.setText(path)

    def set(self, value):
        self.path_box.setText(value)

    def get(self):
        return self.path_box.text()


################################################
# big special classes


class Tabs(QWidget):
    def __init__(
        self,
        tab_widget_class=None,
        moveable=True,
        closeable=True,
        allow_new_tab=True,
        renamable=True,
        allow_remove_last_tab=True,
    ):
        super().__init__()

        self.allow_remove_last_tab = allow_remove_last_tab
        self.closeable = closeable
        self.tab_widget_class = tab_widget_class

        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.tabs.setMovable(moveable)
        layout.addWidget(self.tabs)
        self._theme_event_types = {
            event_type
            for event_type in (
                getattr(QEvent.Type, "ThemeChange", None),
                getattr(QEvent.Type, "ApplicationPaletteChange", None),
                getattr(QEvent.Type, "PaletteChange", None),
            )
            if event_type is not None
        }
        self._apply_theme_styles()

        # State for renaming
        self._editor = None
        self._rename_index = None
        if renamable == True:
            # Signals
            self.tabs.tabBarDoubleClicked.connect(self._start_rename)
            # Event filter for all clicks and key events
            self.installEventFilter(self)

        # Add "+" button
        if allow_new_tab == True:
            self.add_tab_button = QToolButton()
            self.add_tab_button.setText("+")
            self.add_tab_button.setAutoRaise(True)
            font = QFont()
            font.setPointSize(14)
            font.setBold(True)
            self.add_tab_button.setFont(font)
            self.add_tab_button.clicked.connect(self.add_tab)
            self.tabs.setCornerWidget(self.add_tab_button, Qt.Corner.TopRightCorner)
            self._apply_add_tab_button_style()

        self.tabs.currentChanged.connect(self._update_close_buttons)

        self.placeholder = None

        self.tabs.tabBar().tabBarClicked.connect(self._on_tab_click)

        # Start with one tab
        self.add_tab()

    def add_tab(self, *_, widget_class=None, title="New Tab"):
        if widget_class is None:
            if self.tab_widget_class is None:
                widget = QLabel("No content")
                widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
            else:
                widget = self.tab_widget_class()
        else:
            widget = widget_class()

        index = self.tabs.addTab(widget, title)
        self.set_current_index(index)
        if self.closeable == True:
            self._update_close_buttons()

        if self.tabs.indexOf(self.placeholder) != -1:
            self.tabs.removeTab(self.tabs.indexOf(self.placeholder))

        return index

    def set_current_index(self, index):
        self.tabs.setCurrentIndex(index)

    def get_current_index(self):
        return self.tabs.currentIndex()

    def set_tab_widget(self, widget: QWidget, index=None):
        # Get the existing tab widget
        if index is None:
            index = self.get_current_index()
        tab = self.tabs.widget(index)
        # Remove all old widgets from the layout
        layout = tab.layout()
        if layout is None:
            layout = QVBoxLayout(tab)
            tab.setLayout(layout)
        else:
            while layout.count():
                child = layout.takeAt(0)
                if child.widget():
                    child.widget().setParent(None)

        # Add the new widget
        layout.addWidget(widget)

    def close_tab(self, index=None):
        if index is None:
            index = self.get_current_index()
        if self.tabs.count() == 1:
            self._add_placeholder_tab()
            self.tabs.removeTab(index)
        else:
            self.tabs.removeTab(index)
            if self.closeable == True:
                self._update_close_buttons()

    def eventFilter(self, obj, event):
        # ESC in editor
        if (
            self._editor
            and obj is self._editor
            and event.type() == QEvent.Type.KeyPress
            and event.key() == Qt.Key.Key_Escape
        ):
            self._cancel_rename()
            return True

        # Click anywhere outside editor
        if (
            self._editor
            and event.type() == QEvent.Type.MouseButtonPress
            and not self._editor.geometry().contains(
                self._editor.mapFromGlobal(event.globalPos())
            )
        ):
            self._commit_rename()

        return super().eventFilter(obj, event)

    def event(self, event):
        result = super().event(event)
        if event is not None and event.type() in getattr(
            self, "_theme_event_types", ()
        ):
            self._apply_theme_styles()
        return result

    def _apply_theme_styles(self):
        palette = self.tabs.palette()
        inactive_bg = _qcolor_to_css(palette.color(QPalette.ColorRole.Button))
        inactive_fg = _qcolor_to_css(palette.color(QPalette.ColorRole.ButtonText))
        active_bg = _qcolor_to_css(palette.color(QPalette.ColorRole.Highlight))
        active_fg = _qcolor_to_css(palette.color(QPalette.ColorRole.HighlightedText))
        self.tabs.setStyleSheet(f"""
            QTabBar::tab {{
                qproperty-alignment: AlignCenter;
                padding: 2px 3px;
                margin: 2px;
                min-width: 10px;
                background: {inactive_bg};
                color: {inactive_fg};
                border-top-left-radius: 3px;
                border-top-right-radius: 3px;
            }}

            QTabBar::tab:selected {{
                background: {active_bg};
                color: {active_fg};
            }}
        """)
        self._apply_add_tab_button_style()
        self._refresh_close_button_styles()

    def _apply_add_tab_button_style(self):
        if hasattr(self, "add_tab_button"):
            accent = _qcolor_to_css(self.palette().color(QPalette.ColorRole.Highlight))
            self.add_tab_button.setStyleSheet(f"color: {accent};")

    def _close_button_stylesheet(self):
        close_color = _qcolor_to_css(
            self.palette().color(QPalette.ColorRole.HighlightedText)
        )
        return f"""
            QPushButton {{
                color: {close_color};
                font-weight: bold;
                font-size: 16px;
                border: none;
                background: transparent;
            }}
        """

    def _refresh_close_button_styles(self):
        tab_bar = self.tabs.tabBar()
        for i in range(self.tabs.count()):
            btn = tab_bar.tabButton(i, QTabBar.ButtonPosition.RightSide)
            if isinstance(btn, QPushButton):
                btn.setStyleSheet(self._close_button_stylesheet())

    def _on_tab_click(self, index):
        if index == self.tabs.indexOf(self.placeholder):
            self.add_tab()

    def _add_placeholder_tab(self):
        self.placeholder = QPushButton()
        self.placeholder.clicked.connect(self.add_tab)
        placeholder_layout = QVBoxLayout()
        placeholder_text = QLabel("Click to add tab")
        placeholder_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        placeholder_layout.addWidget(placeholder_text)
        self.placeholder.setLayout(placeholder_layout)
        self.tabs.addTab(self.placeholder, "+")

    def _add_close_button(self, index):
        if self.tabs.count() > 1 or self.allow_remove_last_tab == True:
            btn = QPushButton("x")
            btn.setFixedSize(15, 15)
            btn.setStyleSheet(self._close_button_stylesheet())
            btn.clicked.connect(lambda _, i=index: self.close_tab(i))
            self.tabs.tabBar().setTabButton(
                index, QTabBar.ButtonPosition.RightSide, btn
            )

    def _remove_close_button(self, index):
        self.tabs.tabBar().setTabButton(index, QTabBar.ButtonPosition.RightSide, None)

    def _update_close_buttons(self):
        for i in range(self.tabs.count()):
            if i == self.tabs.currentIndex():
                if i != self.tabs.indexOf(self.placeholder):
                    self._add_close_button(i)
            else:
                self._remove_close_button(i)

    def _start_rename(self, index):
        if index < 0:
            return
        if self._editor:
            self._commit_rename()

        rect = self.tabs.tabBar().tabRect(index)
        editor = QLineEdit(self.tabs.tabText(index), self.tabs.tabBar())
        editor.setGeometry(rect)
        editor.setFocus()
        editor.selectAll()
        editor.returnPressed.connect(self._commit_rename)
        editor.installEventFilter(self)

        self._editor = editor
        self._rename_index = index
        editor.show()

    def _commit_rename(self):
        if self._editor and self._rename_index is not None:
            new_name = self._editor.text()
            if new_name:
                self.tabs.setTabText(self._rename_index, new_name)
            self._editor.deleteLater()
        self._editor = None
        self._rename_index = None

    def _cancel_rename(self):
        if self._editor:
            self._editor.deleteLater()
        self._editor = None
        self._rename_index = None


def complete_order(saved, keys):
    """Restore known entries in order and append any newly available entries."""
    return list(dict.fromkeys([*(key for key in saved if key in keys), *keys]))


def edit_item_order(parent, title, labels, order):
    """Return a reordered list of keys, or None if the dialog was cancelled."""
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.resize(340, 440)
    items = QListWidget()
    items.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
    for key in order:
        item = QListWidgetItem(labels[key], items)
        item.setData(Qt.ItemDataRole.UserRole, key)
    items.setCurrentRow(0)
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel("Drag items to reorder them."))
    layout.addWidget(items)
    controls = QHBoxLayout()

    def move(offset):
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
            items.item(i).data(Qt.ItemDataRole.UserRole) for i in range(items.count())
        ]
    return None


class DockArea(QMainWindow):
    """Embedded dock layout that permits movement within the owning window.

    ``tabs=False``: panels can only be placed beside each other, never stacked as tabs.
    """

    def __init__(self, tabs=True):
        super().__init__()
        self.setWindowFlags(Qt.WindowType.Widget)
        options = QMainWindow.DockOption.AllowNestedDocks
        if tabs:
            options |= QMainWindow.DockOption.AllowTabbedDocks
        self.setDockOptions(options)
        self.setTabPosition(
            Qt.DockWidgetArea.AllDockWidgetAreas, QTabWidget.TabPosition.North
        )

    def createPopupMenu(self):
        return None  # The default menu can hide docks.

    def add_panel(self, name, title, widget, area=Qt.DockWidgetArea.LeftDockWidgetArea):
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

    def __init__(self, parent=None, spacing=8, align_right=False):
        super().__init__(parent)
        self._items: list = []
        self._gap = spacing
        self._align_right = align_right
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._arrange(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._arrange(rect, apply=True)

    def sizeHint(self):
        hints = [item.sizeHint() for item in self._shown()]
        margins = self.contentsMargins()
        width = sum(h.width() for h in hints) + self._gap * max(0, len(hints) - 1)
        height = max((h.height() for h in hints), default=0)
        return QSize(
            width + margins.left() + margins.right(),
            height + margins.top() + margins.bottom(),
        )

    def minimumSize(self):
        size = QSize()
        for item in self._shown():
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return size + QSize(
            margins.left() + margins.right(), margins.top() + margins.bottom()
        )

    def _shown(self):
        return [item for item in self._items if not item.isEmpty()]

    def _arrange(self, rect, *, apply):
        """Place the items (if ``apply``) and return the height they need."""
        margins = self.contentsMargins()
        area = rect.adjusted(
            margins.left(), margins.top(), -margins.right(), -margins.bottom()
        )
        rows, row, used = [], [], 0
        for item in self._shown():
            width = item.sizeHint().width()
            if row and used + width > area.width():
                rows.append(row)
                row, used = [], 0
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


class ScrollingRow(QScrollArea):
    """One compact row of controls that scrolls sideways when the space is too narrow.

    Parameters
    ----------
    align_right
        Push the controls to the right edge while they fit.
    spacing
        Gap between the controls [px].
    """

    def __init__(self, align_right=False, spacing=6):
        super().__init__()
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setWidgetResizable(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        content = QWidget()
        self.row = QHBoxLayout(content)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(spacing)
        if align_right:
            self.row.addStretch()
        self.setWidget(content)
        content.installEventFilter(self)  # controls shown/hidden: fit the height again

    def addWidget(self, widget):
        self.row.addWidget(widget)

    def minimumSizeHint(self):
        return QSize(40, self._height())

    def sizeHint(self):
        return QSize(self.widget().sizeHint().width(), self._height())

    def eventFilter(self, watched, event):
        if watched is self.widget() and event.type() == QEvent.Type.LayoutRequest:
            QTimer.singleShot(0, self._fit_height)
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_height()

    def _height(self):
        content = self.widget()
        height = content.sizeHint().height()
        if content.minimumWidth() > self.width():  # the scroll bar shows
            height += self.horizontalScrollBar().sizeHint().height()
        return height

    def _fit_height(self):
        # scroll instead of squeezing the controls (labels would wrap and be cut)
        content = self.widget()
        content.setMinimumWidth(self.row.sizeHint().width())
        height = self._height()
        if self.height() != height:
            self.setFixedHeight(height)


class Sidebar(QScrollArea):
    """Scrollable settings column with a search box above it (``search``)."""

    _wheel_controls = (QComboBox, QAbstractSpinBox, QSlider)
    WHEEL_SPEED = 0.8  # of Qt's default scroll step per wheel notch
    MAX_WIDTH = 400  # wider only spreads the settings out

    def __init__(
        self,
        parent_self,
        expanded_state=True,
        start_width=200,
        button_label="☰",
        spacing=4,
        minimum_width=50,
    ):
        super().__init__()

        self._add_line_before_next_add = False

        self.setMinimumWidth(minimum_width)

        self.parent_self = parent_self

        self._widget = QWidget()

        self._layout = QVBoxLayout()
        self._layout.setSpacing(spacing)
        self._layout.setContentsMargins(4, 4, 4, 4)
        self._layout.addStretch(10)
        self._strech_at_end = True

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
        self.search.textChanged.connect(self._filter_settings)
        self._search_hidden: list[QWidget] = []
        self._search_expanded: dict[CollapsibleSection, bool] = {}

        # Toggle button
        self.toggle_button = QPushButton(button_label)
        self.toggle_button.setFixedSize(30, 30)
        self.toggle_button.clicked.connect(self.toggle_expanded)

        self.column = QWidget()
        self.column_layout = QVBoxLayout(self.column)
        self.column_layout.setContentsMargins(0, 0, 0, 0)
        self.column_layout.addWidget(self.search)
        self.column_layout.addWidget(self, 1)
        self.column.setMaximumWidth(self.MAX_WIDTH)
        self.column.setVisible(expanded_state)
        self._start_width = start_width
        QTimer.singleShot(0, self._set_start_width)

    @property
    def parent_splitter(self):
        return self.parent_self.sidebar_main_splitter

    def set_expanded_state(self, expanded_state):
        self.column.setVisible(expanded_state)

    def toggle_expanded(self):
        self.set_expanded_state(not self.is_expanded())

    def is_expanded(self):
        return not self.column.isHidden()

    def set_width(self, width):
        width = int(width)
        total_frame_width = sum(self.parent_splitter.sizes())
        self.parent_splitter.setSizes([width, max(1, total_frame_width - width)])

    def set_expanded_width(self, width):
        self.set_width(width)

    def get_expanded_width(self):
        return self.parent_splitter.sizes()[0]

    def add_line(self, height=2):
        divider = QFrame()
        divider.setFixedHeight(height)
        divider.setStyleSheet("background-color: palette(mid); border: none;")
        self._layout.insertWidget(self._layout.count() - self._strech_at_end, divider)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Wheel and isinstance(obj, self._wheel_controls):
            self.wheelEvent(event)
            return True
        return super().eventFilter(obj, event)

    def add(self, *widgets_or_layouts, line_after=True):

        assert not isinstance(widgets_or_layouts[0], (tuple, list)), (
            "use sidebar.add(widget1,widget2,...) and not sidebar.add([widget1,widget2,...])"
        )

        # add line
        if self._add_line_before_next_add:
            self.add_line()
        # add elements
        for elem in widgets_or_layouts:
            if isinstance(elem, QWidget):
                if isinstance(elem, OutputTerminal):
                    stretch = self._layout.takeAt(self._layout.count() - 1)
                    del stretch
                    self._strech_at_end = False
                elif not isinstance(elem, CollapsibleSection):
                    elem.setMaximumHeight(elem.sizeHint().height())
                self._layout.insertWidget(
                    self._layout.count() - self._strech_at_end, elem
                )
            elif isinstance(elem, (QHBoxLayout, QVBoxLayout)):
                self._layout.insertLayout(
                    self._layout.count() - self._strech_at_end, elem
                )
        for control in self._widget.findChildren(QWidget):
            if isinstance(control, self._wheel_controls):
                control.installEventFilter(self)
        # add line on next add
        self._add_line_before_next_add = line_after

    def set_section_order(self, sections):
        for section in sections:
            self._layout.removeWidget(section)
        for index, section in enumerate(sections):
            self._layout.insertWidget(index, section)

    def _set_start_width(self):
        self.set_width(self._start_width)

    def _filter_settings(self, text):
        for widget in self._search_hidden:
            widget.show()
        self._search_hidden = []
        for section, expanded in self._search_expanded.items():
            section.set(expanded)
        self._search_expanded = {}
        words = text.casefold().split()
        if not words:
            return
        for index in range(self._layout.count()):
            section = self._layout.itemAt(index).widget()
            if (
                isinstance(section, CollapsibleSection)
                and not section.isHidden()
                and not self._filter_section(section, words, False)
            ):
                section.hide()
                self._search_hidden.append(section)
        self.verticalScrollBar().setValue(0)

    def _filter_section(self, section, words, title_matched):
        """Hide the non-matching settings of ``section``; True if any matched."""
        title_matched = title_matched or _matches_words(section.toggle.text(), words)
        found = False
        layout = section.content_layout
        for index in range(layout.count()):
            child = layout.itemAt(index).widget()
            if child is None or child.isHidden():
                continue  # hidden by the app (e.g. the other unit): leave it
            if isinstance(child, CollapsibleSection):
                matched = self._filter_section(child, words, title_matched)
            else:
                matched = title_matched or _matches_words(_search_text(child), words)
            if not matched:
                child.hide()
                self._search_hidden.append(child)
            found = found or matched
        if found:
            self._search_expanded[section] = section.get()
            section.set(True)
        return found


class GuiStateStore(QSettings):
    """Saves widget states on close and restores them on the next start (INI file).

    Only widgets with an ``objectName`` are saved, so that every value has a stable key.
    ValueWidgets (``get``/``set``), QSplitters, the sidebar and widgets with
    ``get_saved_state``/``restore_saved_state`` are supported.
    """

    _PENDING_PROFILE = "profile/pending"
    _PROFILE_FORMAT = "camaconda-gui-settings"

    def __init__(self, path, window):
        super().__init__(str(path), QSettings.Format.IniFormat)
        self.window = window
        self.do_not_save_on_next_close = False
        pending = self.value(self._PENDING_PROFILE, "", type=str)
        if pending:
            try:
                values = self._decode_profile(pending)
            except (TypeError, ValueError) as error:
                print(f"[Warning] Could not load GUI settings: {error}")
                self.remove(self._PENDING_PROFILE)
            else:
                self.clear()
                for key, value in values.items():
                    self.setValue(key, value)
            self.sync()

    def reset(self):
        """Forget the saved state; the next start uses the defaults."""
        self.do_not_save_on_next_close = True
        self.clear()
        print("The GUI starts with default settings next time.")

    def save_state(self):
        if self.do_not_save_on_next_close:
            return
        for key, value in self._widget_state().items():
            self.setValue(key, value)
        self.sync()

    def export_profile(self, path: Path) -> None:
        """Write the current GUI preferences and layouts as a portable JSON profile."""
        values = {
            key: self.value(key)
            for key in self.allKeys()
            if key != self._PENDING_PROFILE
        }
        values.update(self._widget_state())
        document = {"format": self._PROFILE_FORMAT, "version": 1, "settings": values}
        encoded = (
            json.dumps(
                document,
                default=self._encode_profile_value,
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
        self.sync()
        if self.status() != QSettings.Status.NoError:
            raise OSError("Could not queue GUI settings for the next start.")

    def _widget_state(self) -> dict[str, object]:
        values: dict[str, object] = {
            "window/geometry": self.window.saveGeometry(),
            "window/state": self.window.saveState(),
        }
        for widget in self._named(QSplitter):
            values[f"splitter/{widget.objectName()}"] = widget.saveState()
        for widget in self._named(ValueWidget):
            if widget.restore_closed_state:
                values[f"value/{widget.objectName()}"] = widget.get()
        for widget in self._named(QWidget):
            if hasattr(widget, "get_saved_state"):
                values[f"custom/{widget.objectName()}"] = widget.get_saved_state()
        sidebar = self.window.sidebar
        values["sidebar/expanded"] = sidebar.is_expanded()
        values["sidebar/width"] = sidebar.get_expanded_width()
        return values

    @staticmethod
    def _encode_profile_value(value: object) -> dict[str, str]:
        if isinstance(value, QByteArray):
            return {"$qt_bytes": base64.b64encode(bytes(value)).decode("ascii")}
        raise TypeError(f"Cannot export GUI setting of type {type(value).__name__}")

    @staticmethod
    def _decode_profile_value(
        value: dict[str, object],
    ) -> dict[str, object] | QByteArray:
        if value.keys() == {"$qt_bytes"}:
            payload = value["$qt_bytes"]
            if not isinstance(payload, str):
                raise ValueError("Invalid Qt layout data.")
            return QByteArray(base64.b64decode(payload, validate=True))
        return value

    @classmethod
    def _decode_profile(cls, document: str) -> dict[str, object]:
        profile = json.loads(document, object_hook=cls._decode_profile_value)
        if (
            not isinstance(profile, dict)
            or profile.get("format") != cls._PROFILE_FORMAT
            or profile.get("version") != 1
            or not isinstance(profile.get("settings"), dict)
        ):
            raise ValueError("Choose a Camaconda GUI settings JSON file.")
        values = profile["settings"]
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

    def restore_state(self):
        if (geometry := self.value("window/geometry")) is not None:
            self.window.restoreGeometry(geometry)
        if (state := self.value("window/state")) is not None:
            self.window.restoreState(state)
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
                print(f"[Warning] Could not restore {widget.objectName()}: {e}")
        for widget in self._named(QWidget):
            if hasattr(widget, "restore_saved_state"):
                value = self.value(f"custom/{widget.objectName()}")
                if value is not None:
                    try:
                        widget.restore_saved_state(value)
                    except (KeyError, TypeError, ValueError) as error:
                        print(
                            f"[Warning] Could not restore {widget.objectName()}: {error}"
                        )
        sidebar = self.window.sidebar
        if (expanded := self.value("sidebar/expanded")) is not None:
            sidebar.set_expanded_state(str(expanded).lower() in ("true", "1"))
        if (width := self.value("sidebar/width")) is not None:
            sidebar.set_width(int(width))

    def _named(self, cls):
        return [w for w in self.window.findChildren(cls) if w.objectName()]


class SidebarWindow(QMainWindow):
    """Main window with a collapsible settings sidebar, a title bar and a main area.

    Subclasses add settings with ``self.sidebar.add(widget, ...)`` and may replace
    ``self.title_widget`` and ``self.main_widget``. Widget states are saved on close and
    restored on start (see ``GuiStateStore``). A subclass ``closeEvent`` must call
    ``super().closeEvent(event)``.
    """

    def __init__(
        self,
        title="",
        icon_path=None,
        ask_confirm_closing=False,
        hide_title_bar=False,
        on_close_function=None,
        default_width=1920 / 2,
        default_height=1080 / 2,
        default_sidebar_width=200,
        default_sidebar_expanded_state=True,
        state_file_path="gui_state.ini",
        add_output_terminal=True,
    ):
        super().__init__()

        self.set_size(default_width, default_height)

        ############################################
        # load GUI settings

        self.gui_state = GuiStateStore(state_file_path, self)

        # runs self.settings.restore_state after child class __init__ to set state with present child widgets:
        QTimer.singleShot(0, self.gui_state.restore_state)

        ############################################

        self.set_title(title)
        self.set_icon(icon_path)
        if hide_title_bar:
            self.setWindowFlags(
                Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window
            )
        if on_close_function is None:
            self.on_close_function = lambda: None
        else:
            self.on_close_function = on_close_function
        self.ask_confirm_closing = ask_confirm_closing
        self.threads = []  # LoopThreads, stopped on close
        self.output_terminal = None  # in case not defined in child class
        self.current_image = None
        self._last_image_obj_id = None
        self.zoom = 1
        self._theme_refresh_pending = False
        self._theme_event_types = {
            event_type
            for event_type in (
                getattr(QEvent, "ThemeChange", None),
                getattr(QEvent, "ApplicationPaletteChange", None),
                getattr(QEvent, "PaletteChange", None),
            )
            if event_type is not None
        }

        ############################################
        # banner (hidden by default)

        self.top_banner = QLabel("Set banner text via self.set_banner_text(text)")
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

        ############################################
        # handle main+sidebar widget and layout

        # sidebar
        self.sidebar = Sidebar(
            self,
            expanded_state=default_sidebar_expanded_state,
            start_width=default_sidebar_width,
        )

        # title widget to be changed in child class via self.title_widget = some_widget
        placehoder_widget = QLabel("Change by setting self.title_widget (QWidget)")
        placehoder_widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_widget = placehoder_widget

        # title bar = sidebar toggle button + title widget
        self.toggle_button_and_title_widget_layout = QHBoxLayout()
        self.toggle_button_and_title_widget_layout.setSpacing(0)  # remove space
        self.toggle_button_and_title_widget_layout.setContentsMargins(
            0, 0, 0, 0
        )  # remove space
        self.toggle_button_and_title_widget_layout.addWidget(
            self.sidebar.toggle_button, 0
        )  # 0 stretch so not expanding horizontally
        self.toggle_button_and_title_widget_layout.addWidget(
            self.title_widget, 1
        )  # >0 stretch so expanding horizontally

        # Subclasses can populate this default container via self.main_widget = some_widget
        placehoder_widget = QLabel("Change by setting self.main_widget (QWidget)")
        placehoder_widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._main_widget: QWidget = placehoder_widget

        self.title_bar_and_main_widget_widget = QWidget()
        self.title_bar_and_main_widget_layout = QVBoxLayout(
            self.title_bar_and_main_widget_widget
        )
        self.title_bar_and_main_widget_layout.setSpacing(0)  # remove space
        self.title_bar_and_main_widget_layout.setContentsMargins(
            0, 0, 0, 0
        )  # remove space
        self.title_bar_and_main_widget_layout.addWidget(
            self._main_widget, 1
        )  # >0 stretch so expanding vertically

        # Main splitter (sidebar | everything else)
        self.sidebar_main_splitter = horizontal_splitter()
        self.sidebar_main_splitter.setObjectName("sidebar_main_splitter")
        self.sidebar_main_splitter.addWidget(self.sidebar.column)
        self.sidebar_main_splitter.addWidget(self.title_bar_and_main_widget_widget)
        self.sidebar_main_splitter.setStretchFactor(0, 0)
        self.sidebar_main_splitter.setStretchFactor(1, 1)
        self.sidebar_main_splitter.setChildrenCollapsible(
            False
        )  # to avoid manual scroll collapse:

        # frame layout

        self.sidebar_and_title_bar_and_main_widget = QWidget()
        frame_layout = QVBoxLayout(self.sidebar_and_title_bar_and_main_widget)
        frame_layout.setSpacing(0)
        frame_layout.addWidget(self.top_banner)
        frame_layout.addLayout(self.toggle_button_and_title_widget_layout)
        frame_layout.addWidget(self.sidebar_main_splitter, 1)
        self.setCentralWidget(self.sidebar_and_title_bar_and_main_widget)

        if add_output_terminal:
            self._add_output_terminal()

    ########################################
    # general gethods:
    ########################################

    def log(self, *text, sep=" ", end="\n"):
        if self.output_terminal is not None:
            self.output_terminal.log(*text, sep=sep, end=end)
        else:
            print(*text, sep=sep, end=end)

    def set_size(self, width, height):
        self.resize(int(width), int(height))

    def set_position(self, x, y):
        self.move(int(x), int(y))

    def set_title(self, title=""):
        self.setWindowTitle(title)

    def set_icon(self, path):
        if path is not None:
            self.setWindowIcon(QIcon(path))

    @property  # needed to allow child class to replace title_widget
    def title_widget(self):
        return self._title_widget

    @title_widget.setter  # needed to allow child class to replace title_widget
    def title_widget(self, widget):
        self._set_title_widget(widget)

    @property  # needed to allow child class to replace main_widget
    def main_widget(self):
        return self._main_widget

    @main_widget.setter  # needed to allow child class to replace main_widget
    def main_widget(self, widget):
        self._set_main_widget(widget)

    #######################################

    def set_banner_colors(self, background, foreground):
        style = (
            "QLabel { "
            f"background-color: {background}; color: {foreground}; "
            "border: none; border-radius: 0px; padding: 18px 24px; "
            "}"
        )
        if style != self.top_banner.styleSheet():
            self.top_banner.setStyleSheet(style)

    def set_banner_text(self, text):
        text = str(text)
        if text != self.get_banner_text():
            self.top_banner.setText(text)

    def get_banner_text(self):
        return self.top_banner.text()

    def set_banner_showing_state(self, state: bool):
        if self.get_banner_showing_state() != state:
            self.toggle_banner_showing_state()

    def get_banner_showing_state(self):
        return not self.top_banner.isHidden()

    def toggle_banner_showing_state(self):
        self.top_banner.setVisible(not self.get_banner_showing_state())

    #######################################
    # helpers

    def _set_title_widget(self, widget):
        # needed to allow child class to replace title_widget
        if not isinstance(widget, QWidget):
            raise TypeError("title_widget must be a QWidget instance")

        current_widget = getattr(self, "_title_widget", None)
        if widget is current_widget:
            return

        self._title_widget = widget

        layout = getattr(self, "toggle_button_and_title_widget_layout", None)
        if layout is None:
            return

        if current_widget is not None:
            index = layout.indexOf(current_widget)
            if index != -1:
                item = layout.takeAt(index)
                del item
                current_widget.hide()
                current_widget.setParent(None)
                layout.insertWidget(index, widget, 1)
                return
            current_widget.hide()
            current_widget.setParent(None)

        layout.addWidget(widget, 1)

    def _set_main_widget(self, widget):
        # needed to allow child class to replace main_widget
        if not isinstance(widget, QWidget):
            raise TypeError("main_widget must be a QWidget instance")

        current_widget = getattr(self, "_main_widget", None)
        if widget is current_widget:
            return

        self._main_widget = widget

        layout = getattr(self, "title_bar_and_main_widget_layout", None)
        if layout is None:
            return

        if current_widget is not None:
            index = layout.indexOf(current_widget)
            if index != -1:
                item = layout.takeAt(index)
                del item
                current_widget.hide()
                current_widget.setParent(None)
                layout.insertWidget(index, widget, 1)
                return
            current_widget.hide()
            current_widget.setParent(None)

        layout.addWidget(widget, 1)

    def _execute_close(self):
        self.sidebar.search.clear()  # save the sections as they are without search
        self.gui_state.save_state()

        self.on_close_function()
        for thread in self.threads:
            thread.quit()
        if self.output_terminal is not None:
            self.output_terminal.close()

    def _add_output_terminal(self):
        self.output_terminal = OutputTerminal(min_lines=1)
        splitter = vertical_splitter()
        splitter.setObjectName("sidebar_messages_splitter")
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(self.sidebar)
        splitter.addWidget(self.output_terminal)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        self.sidebar.column_layout.addWidget(splitter, 1)
        splitter.setSizes([650, 155])

    #######################################
    # Q event handlers (aka replacing Q parent class methods)

    def closeEvent(self, event):
        # Optional: ask for confirmation
        if self.ask_confirm_closing:
            reply = QMessageBox.question(
                self,
                "Confirm Exit",
                "Are you sure you want to quit?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.Yes:
                self._execute_close()
                event.accept()  # Close the window
            else:
                event.ignore()  # Ignore the close
        else:
            self._execute_close()
            event.accept()  # Close the window


class ImageWindow(SidebarWindow):
    """SidebarWindow that shows a live image.

    Subclasses implement ``get_image`` (return the newest RGB image or ``None``); it is
    polled every 16 ms and ``_repaint_image`` runs when a new image object arrives.
    """

    def __init__(
        self,
        title="",
        icon_path=None,
        ask_confirm_closing=False,
        hide_title_bar=False,
        on_close_function=None,
        default_width=1920 / 2,
        default_height=1080 / 2,
        default_sidebar_width=200,
        default_sidebar_expanded_state=True,
        state_file_path="gui_state.ini",
        add_output_terminal=True,
        image_widget=None,
        side_widget=None,
        side_widget_position="right",  # "left": between the sidebar and the image
    ):
        super().__init__(
            title=title,
            icon_path=icon_path,
            ask_confirm_closing=ask_confirm_closing,
            hide_title_bar=hide_title_bar,
            on_close_function=on_close_function,
            default_width=default_width,
            default_height=default_height,
            default_sidebar_width=default_sidebar_width,
            default_sidebar_expanded_state=default_sidebar_expanded_state,
            state_file_path=state_file_path,
            add_output_terminal=add_output_terminal,
        )

        ############################################
        # Timer to update image

        self._image_update_timer = QTimer(self)
        self._image_update_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._image_update_timer.timeout.connect(self.update_image)
        # 16 ms allows the panel to keep up with ~60 Hz camera output.
        self._image_update_timer.start(16)

        ############################################
        # Image box setup

        # image_widget: e.g. a QGraphicsView with overlays; default: a scaled QLabel
        if image_widget is None:
            image_widget = QLabel()
            image_widget.setSizePolicy(
                QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored
            )
            image_widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
            image_widget.resizeEvent = self._on_window_resize
        self.image = image_widget

        ############

        self.top_line = QLabel("")
        self.top_line.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top_line_font = QFont(self.top_line.font())
        top_line_font.setBold(True)
        top_line_font.setPointSize(20)
        self.top_line.setFont(top_line_font)
        self.top_line.setMinimumWidth(0)
        self.top_line.setSizePolicy(
            QSizePolicy.Policy.MinimumExpanding, QSizePolicy.Policy.Fixed
        )

        def get():
            return self.top_line.text()

        self.top_line.get = get  # type:ignore

        def set_top_line(text):
            self.top_line.setText(text)

        self.top_line.set = set_top_line  # type:ignore

        self.fps_label = QLabel("FPS: --")
        self.fps_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        fps_font = QFont(self.fps_label.font())
        fps_font.setBold(True)
        fps_font.setPointSize(16)
        self.fps_label.setFont(fps_font)
        self.fps_label.setContentsMargins(0, 0, 10, 0)
        self.fps_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

        self.top_line_layout = QHBoxLayout()
        self.top_line_layout.setContentsMargins(0, 0, 0, 0)
        self.top_line_layout.addWidget(self.top_line, 1)
        self.top_line_layout.addStretch(1)
        self.top_line_layout.addWidget(self.fps_label)

        image_box = QWidget()
        image_box_layout = QVBoxLayout(image_box)
        image_box_layout.addWidget(self.image)

        main_box = vertical_splitter()  # allows user to change size between elements
        main_box.setObjectName("main_image_splitter")
        main_box.addWidget(image_box)

        ############################################
        # Content splitter for all right-side panels
        self.content_horizontal_splitter = horizontal_splitter()
        self.content_horizontal_splitter.setObjectName("content_horizontal_splitter")
        self.content_horizontal_splitter.addWidget(main_box)

        # Main content container spanning all right panels with title bar on top

        # title_widget and main_widget come from parent class SidebarWindow
        self.title_widget = QWidget()
        self.title_widget.setLayout(self.top_line_layout)

        self.main_widget = QWidget()
        self.main_widget_layout = QVBoxLayout(self.main_widget)
        self.main_widget_layout.setContentsMargins(0, 0, 0, 0)
        self.main_widget_layout.setSpacing(0)
        # side_widget (e.g. a power bar) sits left (next to the sidebar) or right of the
        # image, without a splitter handle
        content_row = QHBoxLayout()
        content_row.setContentsMargins(0, 0, 0, 0)
        content_row.setSpacing(0)
        if side_widget is not None and side_widget_position == "left":
            content_row.addWidget(side_widget, 0)
        content_row.addWidget(self.content_horizontal_splitter, 1)
        if side_widget is not None and side_widget_position != "left":
            content_row.addWidget(side_widget, 0)
        self.main_widget_layout.addLayout(content_row, 1)

        self._queue_theme_refresh()

    ########################################
    # general gethods:
    ########################################

    def update_image(self):
        try:
            new_image = self.get_image()
            if new_image is None:
                return
            new_id = id(new_image)
            if new_id == self._last_image_obj_id:
                return
            self._last_image_obj_id = new_id
            self.current_image = new_image
            self._repaint_image()
        except Exception as e:  # noqa: BLE001 - isolate image failures from the GUI timer
            self.log("--------------------")
            self.log(f"[ERROR START] {e}:")
            self.log(traceback.format_exc())
            self.log(f"[ERROR END] {e}:")
            self.log("--------------------")

    def get_image(self):
        raise NotImplementedError(
            "Define get_image method in in child class of ImageWindow"
        )

    #######################################
    # helpers

    def _queue_theme_refresh(self):
        if getattr(self, "_theme_refresh_pending", False):
            return
        self._theme_refresh_pending = True
        QTimer.singleShot(0, self._apply_theme_refresh)

    def _apply_theme_refresh(self):
        self._theme_refresh_pending = False
        self._refresh_widget_theme_tree(self)

    def _refresh_widget_theme_tree(self, root_widget):
        widgets = [root_widget]
        widgets.extend(root_widget.findChildren(QWidget))
        for widget in widgets:
            style = widget.style()
            if style is not None:
                style.unpolish(widget)
                style.polish(widget)
            widget.update()

    def _on_window_resize(self, event):
        self._repaint_image()
        event.accept()  # mark event as handled

    def _repaint_image(self):
        if self.current_image is None:
            return

        rgb_image = self.current_image  # RGB
        h, w, ch = rgb_image.shape
        bytes_per_line = ch * w
        qt_image = QImage(
            rgb_image.data, w, h, bytes_per_line, QImage.Format.Format_RGB888
        )

        pixmap = QPixmap.fromImage(qt_image)

        # Scale pixmap to label size, keeping aspect ratio
        # Use FastTransformation for pixelated look
        scaled_pixmap = pixmap.scaled(
            self.image.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.FastTransformation,
        )
        self.image.setPixmap(scaled_pixmap)

    #######################################
    # Q event handlers (aka replacing Q parent class methods)

    def event(self, event):
        result = super().event(event)
        if event is not None and event.type() in getattr(
            self, "_theme_event_types", ()
        ):
            self._queue_theme_refresh()
        return result


################################################
# backend and helper functions


class _NoWheelSlider(QSlider):
    """Ignores the mouse wheel, so scrolling the sidebar never moves it by accident."""

    def wheelEvent(self, event):
        event.ignore()

    def keyPressEvent(self, event):
        directions = {
            Qt.Key.Key_Left: -1,
            Qt.Key.Key_Down: -1,
            Qt.Key.Key_Right: 1,
            Qt.Key.Key_Up: 1,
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
    def __init__(self, *, empty_at_minimum=False):
        super().__init__()
        self._empty_at_minimum = empty_at_minimum
        if empty_at_minimum:
            self.setSpecialValueText(" ")

        self.setKeyboardTracking(False)
        self.setCorrectionMode(QAbstractSpinBox.CorrectionMode.CorrectToNearestValue)
        self.lineEdit().setAlignment(Qt.AlignmentFlag.AlignRight)
        self.editingFinished.connect(self._snap_and_to_end)
        self.editingFinished.connect(lambda: QTimer.singleShot(0, self._to_end))

    def validate(self, text, pos):
        if self._empty_at_minimum and not text.strip():
            return QValidator.State.Acceptable, text, pos
        return super().validate(text, pos)

    def valueFromText(self, text):
        if self._empty_at_minimum and not text.strip():
            return self.minimum()
        return super().valueFromText(text)

    def _snap_and_to_end(self):
        t = self.lineEdit().text()
        try:
            v = float(t)
            if v < self.minimum():
                self.setValue(self.minimum())
            elif v > self.maximum():
                self.setValue(self.maximum())
        except ValueError:
            pass
        self._to_end()

    def stepBy(self, steps):
        super().stepBy(steps)
        self._to_end()

    def _to_end(self):
        le = self.lineEdit()
        QTimer.singleShot(0, lambda: le.setCursorPosition(len(le.text())))

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self._snap_and_to_end()

    def wheelEvent(self, event):
        event.ignore()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.interpretText()
            self._snap_and_to_end()
            e.accept()
            return
        super().keyPressEvent(e)


class _IntSpinBox(QSpinBox):
    def __init__(self):
        super().__init__()

        self.setKeyboardTracking(False)  # commit on Enter/focus-out
        self.setCorrectionMode(QAbstractSpinBox.CorrectionMode.CorrectToNearestValue)
        self.lineEdit().setAlignment(Qt.AlignmentFlag.AlignRight)
        self.editingFinished.connect(self._snap_and_to_end)

        self.lineEdit().setAlignment(Qt.AlignmentFlag.AlignRight)
        self.editingFinished.connect(lambda: QTimer.singleShot(0, self._to_end))

    def _snap_and_to_end(self):
        # clamp to [min,max] if text is outside
        t = self.lineEdit().text()
        try:
            v = int(t)
            if v < self.minimum():
                self.setValue(self.minimum())
            elif v > self.maximum():
                self.setValue(self.maximum())
        except ValueError:
            pass  # let validator/correction handle non-numeric
        self._to_end()

    def stepBy(self, steps):
        super().stepBy(steps)
        self._to_end()

    def _to_end(self):
        le = self.lineEdit()
        QTimer.singleShot(0, lambda: le.setCursorPosition(len(le.text())))

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self._snap_and_to_end()

    # block changing of values with scroll wheel
    def wheelEvent(self, event):
        event.ignore()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.interpretText()  # commit text → value()
            self._snap_and_to_end()  # clamp and move caret
            e.accept()
            return
        super().keyPressEvent(e)


class _TickedProgressBar(QProgressBar):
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

    def __init__(self):
        super().__init__()
        self._show_ticks = False
        self._tick_count = 11
        self._overlay_text = ""
        self._chunk_color = None
        self._fill = None
        self._markers = []
        self._fill_image = None
        self._levels: dict[str, float] = {}
        self._dragging_level: str | None = None
        self._hover_level: str | None = None

    def set_fill_image(self, image):
        self._fill_image = image
        self.update()

    def set_draggable_level(self, fraction, key="reminder"):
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

    def draggable_level(self, key="reminder"):
        return self._levels.get(key)

    def _level_y(self, rect, fraction):
        return round(rect.bottom() - fraction * max(1, rect.height() - 1))

    def _level_at(self, y) -> str | None:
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

    def _move_level(self, event):
        rect = self.rect().adjusted(1, 1, -1, -1)
        fraction = (rect.bottom() - event.position().y()) / max(1, rect.height() - 1)
        self._levels[self._dragging_level] = min(1.0, max(0.0, fraction))
        self.update()
        event.accept()

    def mousePressEvent(self, event):
        key = self._level_at(event.position().y())
        if key is not None and event.button() == Qt.MouseButton.LeftButton:
            self._dragging_level = key
            self.setCursor(Qt.CursorShape.SizeVerCursor)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._dragging_level is not None:
            self._move_level(event)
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

    def leaveEvent(self, event):
        if self._hover_level is not None:
            self._hover_level = None
            self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        key = self._dragging_level
        if key is not None and event.button() == Qt.MouseButton.LeftButton:
            self._move_level(event)
            self._dragging_level = None
            self.unsetCursor()
            fraction = self._levels[key]
            self.level_moved.emit(key, fraction)
            if key == "reminder":
                self.level_changed.emit(fraction)
        else:
            super().mouseReleaseEvent(event)

    @property
    def fill_value(self):
        return self._fill if self._fill is not None else self.minimum()

    def set_fill(self, value):
        """Like setValue, but only schedules a repaint (QProgressBar.setValue repaints
        synchronously, which cost ~10 ms per update)."""
        if value != self._fill:
            self._fill = value
            self.update()

    def set_markers(self, markers):
        """Horizontal marks: list of (value in bar units, color[, label]).

        A labelled mark is drawn thicker, with edge triangles and its label text.
        """
        if markers != self._markers:
            self._markers = list(markers)
            self.update()

    def set_chunk_color(self, color):
        """Color of the filled part. Painted here instead of via a style sheet (cheap)."""
        color = QColor(color)
        if color != self._chunk_color:
            self._chunk_color = color
            self.update()

    def set_tick_overlay(self, enabled=True, tick_count=11):
        self._show_ticks = bool(enabled)
        self._tick_count = max(2, int(tick_count))
        self.update()

    def set_overlay_text(self, text=""):
        self._overlay_text = str(text) if text is not None else ""
        self.update()

    def paintEvent(self, event):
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
    """looped_function takes as input what was sent to the thread and sends out the output of the function if that is not None"""

    data_out_signal = Signal(
        object
    )  # define here as a function of the class in order to call its method connect later and not in init

    def __init__(self, looped_function):
        super().__init__()
        self.looped_function = looped_function
        self.exit_signal = False
        self.paused = False

    def run(self):
        """start main loop"""
        while True:
            if self.exit_signal == True:
                return
            elif self.paused == True:
                time.sleep(0.1)
            else:
                # An uncaught exception would end this thread for good (e.g. no more camera
                # frames until restart), so report it and keep looping.
                try:
                    output = self.looped_function()
                except Exception:  # noqa: BLE001 - backend failures must leave the worker running
                    print(f"[Error] in {self.looped_function.__name__}:")
                    print(traceback.format_exc(), end="")
                    time.sleep(0.5)
                    continue
                if output is not None:
                    self.data_out_signal.emit(output)


_ERROR_COLOR = "#e5484d"
_WARNING_COLOR = "#f5a524"


def _search_text(widget):
    """Label, button, tooltip texts and the setting name of ``widget`` (for search)."""
    parts = [widget.toolTip(), widget.objectName().replace("_", " ")]
    for item in (widget, *widget.findChildren(QWidget)):
        if isinstance(item, (QLabel, QAbstractButton)):
            parts.append(item.text())
        if item is not widget:
            parts.append(item.toolTip())
    return " ".join(parts)


def _matches_words(text, words):
    folded = text.replace("&", "").casefold()
    return all(word in folded for word in words)


def _qcolor_to_css(color):
    if not isinstance(color, QColor):
        color = QColor(color)
    return color.name(QColor.NameFormat.HexRgb)


def _blend_qcolors(color_a, color_b, mix):
    if not isinstance(color_a, QColor):
        color_a = QColor(color_a)
    if not isinstance(color_b, QColor):
        color_b = QColor(color_b)
    mix = max(0.0, min(1.0, float(mix)))
    inv = 1.0 - mix
    return QColor(
        round(color_a.red() * inv + color_b.red() * mix),
        round(color_a.green() * inv + color_b.green() * mix),
        round(color_a.blue() * inv + color_b.blue() * mix),
    )


def _draw_level_handle(painter, rect, y, fill, outline, *, highlighted=False):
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


def _draw_labelled_marker(painter, rect, y, color, label):
    """Thick horizontal mark at ``y`` with inward edge triangles and a text tag."""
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
    # largest font (7 pt down to 5 pt) that fits the bar; else only the first letter
    for point_size in (7, 6, 5):
        font.setPointSize(point_size)
        painter.setFont(font)
        if painter.fontMetrics().horizontalAdvance(label) + 2 <= rect.width():
            break
    else:
        label = label[:1]
    metrics = painter.fontMetrics()
    height = metrics.height()
    # above the line, or below it when the line is near the top of the bar
    top = y - 4 - height if y - 4 - height >= rect.top() else y + 4
    tag = QRect(rect.left(), top, rect.width(), height)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(0, 0, 0, 190))
    painter.drawRoundedRect(tag, 3, 3)
    painter.setPen(color)
    painter.drawText(tag, Qt.AlignmentFlag.AlignCenter, label)
    painter.restore()


_QT_THEME_EVENT_TYPES = {
    event_type
    for event_type in (
        getattr(QEvent.Type, "ThemeChange", None),
        getattr(QEvent.Type, "ApplicationPaletteChange", None),
        getattr(QEvent.Type, "PaletteChange", None),
    )
    if event_type is not None
}


def _palette_running_button_stylesheet(widget):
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
