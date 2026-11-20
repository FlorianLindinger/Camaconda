import builtins
import functools
import os
import re
import time
import traceback
from datetime import datetime
from typing import Literal

from core.utils import print_is_suppressed

# Keep Matplotlib on the same Qt binding as the rest of the app.
os.environ["QT_API"] = "pyside6"

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator
from PySide6.QtCore import (
    QEvent,
    QObject,
    QSettings,
    QSignalBlocker,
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
    QTextCursor,
)
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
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
# code interaction with GUI


def qt_print(*args, **kwargs):
    """prints to the Qt terminal in current app in addition to normal print"""
    current_app = QApplication.instance()
    if current_app:
        output_terminal = getattr(current_app, "output_terminal", None)
        try:
            output_terminal.log(*args, **kwargs)  # type:ignore
        except Exception:
            pass
    sep = kwargs.pop("sep", " ")
    end = kwargs.pop("end", "\n")
    file = kwargs.pop("file", None)
    flush = kwargs.pop("flush", False)
    builtins.print(*args, sep=sep, end=end, file=file, flush=flush)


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
        """Marks on the bar: list of (value, color) in the bar's units."""
        self.progress.set_markers(
            [
                (int(np.clip(v, self.min_val, self.max_val) * self._SCALE), c)
                for v, c in markers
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

        _place_label(self, label, label_pos)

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
        self.widget.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self._update_compact_min_width()

    def _update_compact_min_width(self):
        fm = self.widget.fontMetrics()
        candidates = [str(self.get_minimum()), str(self.get_maximum()), str(self.get())]
        text_w = max(fm.horizontalAdvance(s) for s in candidates)
        # room for text, line-edit paddings, and spin buttons
        min_w = text_w + 34
        self.widget.setMinimumWidth(max(52, int(min_w)))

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
        self.widget.setValue(value)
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
    ):
        super().__init__(
            restore_closed_state=restore_closed_state,
            trigger_on_restored_state=trigger_on_restored_state,
        )
        self.widget = _FloatSpinBox()
        self.widget.valueChanged.connect(self.trigger)

        self.trigger_function = on_change

        _place_label(self, label, label_pos)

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

        self.widget.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self._update_compact_min_width()

    def _display_text(self, value):
        return self.widget.textFromValue(float(value))

    def _update_compact_min_width(self):
        fm = self.widget.fontMetrics()
        candidates = [
            self._display_text(self.get_minimum()),
            self._display_text(self.get_maximum()),
            self._display_text(self.get()),
        ]
        text_w = max(fm.horizontalAdvance(s) for s in candidates)
        min_w = text_w + 38
        self.widget.setMinimumWidth(max(62, int(min_w)))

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

    def get(self):
        return float(self.widget.value())

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Type.FocusIn, QEvent.Type.MouseButtonPress):
            QTimer.singleShot(0, self.widget.lineEdit().deselect)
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
        c = QColor(c)
        h, s, v, a = c.getHsv()
        if h == -1:
            h = 0
        dc = QColor()
        dc.setHsv(h, int(s * sat), int(v * val), a)
        return dc

    def _bright_color(self, c: str, factor=130) -> QColor:
        # factor > 100 → lighter; try 170-200 for strong glow
        c = QColor(c)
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
        self.slider = QSlider(Qt.Orientation.Horizontal)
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
    """Meant for output only. Use CommandLine for input.

    if replace_print==True (default) it will replace the global print funcatin such that all prints land in the terminal. original_print will be available and act as old print.
    """

    # signal for thread safety for external log call
    _append_log_signal = Signal(str)

    def __init__(
        self, label="", label_pos="left", copy_prints_to_log=True, max_history=10_000
    ):
        super().__init__()

        self.enable_logging = True

        self.widget = QTextBrowser()
        self.widget.setReadOnly(True)
        self.widget.setLineWrapMode(QTextEdit.LineWrapMode.NoWrap)
        self.widget.setMinimumHeight(20 * 3)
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

        if copy_prints_to_log == True:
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

            builtins.print = _print_and_log

    def _append_log(self, html):
        # runs on GUI thread
        self.widget.append(html)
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
        except Exception:
            # Keep UI stable even if shell open fails.
            return

    def log(
        self,
        *text,
        sep=" ",
        end="\n",
        color=None,
        bold=False,
        bg=None,
        warn=False,
        # flush=None,
        # file=None,
    ):
        """flush and file args are for compatibility with print"""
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

            if i != len(lines) - 1:
                self._append_log_signal.emit(html)
            else:
                self._append_log_signal.emit(html + "<br>")

    def clear(self):
        self.widget.clear()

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
        if hasattr(builtins, "original_print"):
            builtins.print = builtins.original_print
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
        self.widget.addItems(values)
        self.widget.currentTextChanged.connect(self.on_select_function)

        _place_label(self, label, label_pos)

    @_block_widget_signals
    def set(self, value):
        self.widget.setCurrentText(value)

    def get(self):
        return self.widget.currentText()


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
        self.toggle.setStyleSheet("QToolButton { border: none; font-weight: 700; }")
        self.toggle.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        if tooltip:
            self.toggle.setToolTip(tooltip)
        self.toggle.toggled.connect(self._apply_expanded)
        self.widget = self.toggle
        self.content = QWidget()
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(8, 0, 0, 4)
        self.content_layout.setSpacing(4)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        layout.addWidget(self.toggle)
        layout.addWidget(self.content)
        self.add(*widgets)
        self.set(expanded)

    def add(self, *widgets):
        for widget in widgets:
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

    def set(self, value: Literal[0, 1]):
        button = self.group.button(value)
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
            row = flat_idx // self.columns
            col = flat_idx % self.columns
            layout.addWidget(button, row, col)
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
        value = bool(value)
        self.widget.setChecked(value)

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


class ProfilePlot(FigureCanvas):
    """Real-time plot widget using matplotlib FigureCanvas"""

    def __init__(self, parent=None, width=5, height=4, dpi=100):
        self.fig = Figure(figsize=(width, height), dpi=dpi)
        self.axes = self.fig.add_subplot(111)
        self.axes.set_title("Mean Intensity Profile in ROI")
        self.axes.set_xlabel("Relative Pixel Index")
        # self.axes.set_ylabel("Mean Intensity") # removed ylabel
        self.axes.grid(True, linestyle="--", alpha=0.7)
        self.axes.xaxis.set_major_locator(MaxNLocator(integer=True))

        super().__init__(self.fig)
        self.setParent(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        # Initial empty lines
        (self.line_x,) = self.axes.plot([], [], label="Hori.", color="#1f77b4")
        (self.line_y,) = self.axes.plot([], [], label="Vert.", color="#ff7f0e")
        self._pin_enabled = False
        self._pin_x_value = None
        self._pin_y_value = None
        self._pin_x_line = None
        self._pin_y_line = None
        self._max_tracking_enabled = False
        self._max_x_value = None
        self._max_y_value = None
        self._max_x_line = None
        self._max_y_line = None
        self._manual_y_min = None
        self._manual_y_max = None
        self.axes.legend()
        self.mpl_connect("button_press_event", self._on_mouse_press)
        self._theme_refresh_pending = False
        self._update_axes_layout()
        self._apply_plot_theme()

    def _update_axes_layout(self):
        canvas_w = max(1, int(self.width()))
        canvas_h = max(1, int(self.height()))
        left = min(0.16, max(0.09, 40.0 / float(canvas_w)))
        right = max(0.88, 1.0 - min(0.04, max(0.01, 8.0 / float(canvas_w))))
        top = 1.0 - min(0.04, max(0.01, 6.0 / float(canvas_h)))
        bottom = min(0.18, max(0.08, 30.0 / float(canvas_h)))
        self.fig.subplots_adjust(left=left, right=right, top=top, bottom=bottom)

    def event(self, event):
        result = super().event(event)
        if event is not None and event.type() in _QT_THEME_EVENT_TYPES:
            self._queue_plot_theme_refresh()
        return result

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_axes_layout()

    def _queue_plot_theme_refresh(self):
        if not hasattr(self, "_theme_refresh_pending"):
            self._theme_refresh_pending = False
        if self._theme_refresh_pending:
            return
        self._theme_refresh_pending = True
        QTimer.singleShot(0, self._apply_plot_theme)

    def _apply_plot_theme(self):
        if not hasattr(self, "fig") or not hasattr(self, "axes"):
            self._theme_refresh_pending = False
            return
        self._theme_refresh_pending = False
        apply_matplotlib_palette_theme(self, axes_list=(self.axes,))
        self._apply_pin_line_theme()
        self._apply_max_line_theme()

    def _apply_pin_line_theme(self):
        if self._pin_x_line is not None:
            pin_x_color = _theme_adjusted_reference_qcolor(
                self, self.line_x.get_color()
            )
            self._pin_x_line.set_color(_qcolor_to_css(pin_x_color))
            self._pin_x_line.set_linestyle((0, (6, 3)))
            self._pin_x_line.set_linewidth(1.8)
            self._pin_x_line.set_alpha(0.98)
            self._pin_x_line.set_zorder(6)
        if self._pin_y_line is not None:
            pin_y_color = _theme_adjusted_reference_qcolor(
                self, self.line_y.get_color()
            )
            self._pin_y_line.set_color(_qcolor_to_css(pin_y_color))
            self._pin_y_line.set_linestyle((0, (6, 3)))
            self._pin_y_line.set_linewidth(1.8)
            self._pin_y_line.set_alpha(0.98)
            self._pin_y_line.set_zorder(6)

    def _apply_max_line_theme(self):
        if self._max_x_line is not None:
            max_x_color = _theme_adjusted_reference_qcolor(
                self, self.line_x.get_color()
            )
            self._max_x_line.set_color(_qcolor_to_css(max_x_color))
            self._max_x_line.set_linestyle((0, (2, 2)))
            self._max_x_line.set_linewidth(1.6)
            self._max_x_line.set_alpha(0.92)
            self._max_x_line.set_zorder(5)
        if self._max_y_line is not None:
            max_y_color = _theme_adjusted_reference_qcolor(
                self, self.line_y.get_color()
            )
            self._max_y_line.set_color(_qcolor_to_css(max_y_color))
            self._max_y_line.set_linestyle((0, (2, 2)))
            self._max_y_line.set_linewidth(1.6)
            self._max_y_line.set_alpha(0.92)
            self._max_y_line.set_zorder(5)

    def _current_line_peak(self, line):
        y = np.asarray(line.get_ydata(), dtype=np.float64)
        finite = np.isfinite(y)
        if not np.any(finite):
            return None
        return float(np.max(y[finite]))

    def _update_max_tracking_line(self, peak_value, value_attr, line_attr, color):
        if peak_value is None or not np.isfinite(peak_value):
            return False
        tracked_value = getattr(self, value_attr)
        if (
            tracked_value is not None
            and np.isfinite(tracked_value)
            and peak_value <= tracked_value
        ):
            line = getattr(self, line_attr)
            if line is not None:
                line.set_visible(True)
            return False

        tracked_value = float(peak_value)
        setattr(self, value_attr, tracked_value)
        line = getattr(self, line_attr)
        if line is None:
            line = self.axes.axhline(
                y=tracked_value,
                color=color,
                linestyle=(0, (2, 2)),
                linewidth=1.6,
                alpha=0.92,
                zorder=5,
            )
            setattr(self, line_attr, line)
        else:
            line.set_ydata([tracked_value, tracked_value])
            line.set_visible(True)
        return True

    def capture_pin_lines_from_current(self):
        x_peak = self._current_line_peak(self.line_x)
        y_peak = self._current_line_peak(self.line_y)
        if x_peak is not None:
            self._pin_x_value = x_peak
            if self._pin_x_line is None:
                self._pin_x_line = self.axes.axhline(
                    y=x_peak,
                    color=self.line_x.get_color(),
                    linestyle=(0, (6, 3)),
                    linewidth=1.8,
                    alpha=0.98,
                    zorder=6,
                )
            else:
                self._pin_x_line.set_ydata([x_peak, x_peak])
                self._pin_x_line.set_visible(True)
        if y_peak is not None:
            self._pin_y_value = y_peak
            if self._pin_y_line is None:
                self._pin_y_line = self.axes.axhline(
                    y=y_peak,
                    color=self.line_y.get_color(),
                    linestyle=(0, (6, 3)),
                    linewidth=1.8,
                    alpha=0.98,
                    zorder=6,
                )
            else:
                self._pin_y_line.set_ydata([y_peak, y_peak])
                self._pin_y_line.set_visible(True)
        self._apply_pin_line_theme()

    def track_max_lines_from_current(self):
        changed = False
        changed = (
            self._update_max_tracking_line(
                self._current_line_peak(self.line_x),
                "_max_x_value",
                "_max_x_line",
                self.line_x.get_color(),
            )
            or changed
        )
        changed = (
            self._update_max_tracking_line(
                self._current_line_peak(self.line_y),
                "_max_y_value",
                "_max_y_line",
                self.line_y.get_color(),
            )
            or changed
        )
        self._apply_max_line_theme()
        return changed

    def set_pin_lines_enabled(self, enabled):
        self._pin_enabled = bool(enabled)
        if self._pin_enabled:
            self.capture_pin_lines_from_current()
        else:
            if self._pin_x_line is not None:
                self._pin_x_line.set_visible(False)
            if self._pin_y_line is not None:
                self._pin_y_line.set_visible(False)
            self._pin_x_value = None
            self._pin_y_value = None
            # Hidden pin lines must not influence autoscale.
            self._apply_current_y_limits()
        self.draw()

    def set_max_tracking_enabled(self, enabled):
        self._max_tracking_enabled = bool(enabled)
        self._max_x_value = None
        self._max_y_value = None
        if self._max_x_line is not None:
            self._max_x_line.set_visible(False)
        if self._max_y_line is not None:
            self._max_y_line.set_visible(False)
        if self._max_tracking_enabled:
            self.track_max_lines_from_current()
        self._apply_current_y_limits()
        self.draw()

    def reset_history(self):
        self.line_x.set_data([], [])
        self.line_y.set_data([], [])
        self._pin_x_value = None
        self._pin_y_value = None
        self._max_x_value = None
        self._max_y_value = None
        if self._pin_x_line is not None:
            self._pin_x_line.set_visible(False)
        if self._pin_y_line is not None:
            self._pin_y_line.set_visible(False)
        if self._max_x_line is not None:
            self._max_x_line.set_visible(False)
        if self._max_y_line is not None:
            self._max_y_line.set_visible(False)
        self.axes.set_xlim(-1.0, 1.0)
        self._apply_current_y_limits()
        self.draw()

    def _compute_auto_ylim(self):
        yx = np.asarray(self.line_x.get_ydata(), dtype=np.float64)
        yy = np.asarray(self.line_y.get_ydata(), dtype=np.float64)
        yv = np.concatenate([yx[np.isfinite(yx)], yy[np.isfinite(yy)]])
        pin_vals = []
        if self._pin_enabled:
            if (
                self._pin_x_line is not None
                and self._pin_x_line.get_visible()
                and self._pin_x_value is not None
            ):
                pin_vals.append(float(self._pin_x_value))
            if (
                self._pin_y_line is not None
                and self._pin_y_line.get_visible()
                and self._pin_y_value is not None
            ):
                pin_vals.append(float(self._pin_y_value))
        if self._max_tracking_enabled:
            if (
                self._max_x_line is not None
                and self._max_x_line.get_visible()
                and self._max_x_value is not None
            ):
                pin_vals.append(float(self._max_x_value))
            if (
                self._max_y_line is not None
                and self._max_y_line.get_visible()
                and self._max_y_value is not None
            ):
                pin_vals.append(float(self._max_y_value))
        if len(pin_vals) > 0:
            yv = np.concatenate([yv, np.asarray(pin_vals, dtype=np.float64)])
        if yv.size == 0:
            return 0.0, 1.0
        ymin = float(np.min(yv))
        ymax = float(np.max(yv))
        if ymax <= ymin:
            pad = max(1.0, 0.05 * max(abs(ymin), 1.0))
            return ymin - pad, ymax + pad
        pad = 0.03 * (ymax - ymin)
        return ymin - pad, ymax + pad

    def _apply_current_y_limits(self):
        auto_ymin, auto_ymax = self._compute_auto_ylim()
        ymin = auto_ymin if self._manual_y_min is None else float(self._manual_y_min)
        ymax = auto_ymax if self._manual_y_max is None else float(self._manual_y_max)
        if ymax <= ymin:
            span = max(abs(auto_ymax - auto_ymin), 1.0)
            if self._manual_y_min is not None and self._manual_y_max is None:
                ymax = ymin + span
            elif self._manual_y_max is not None and self._manual_y_min is None:
                ymin = ymax - span
            else:
                ymin, ymax = auto_ymin, auto_ymax
        self.axes.set_ylim(float(ymin), float(ymax))

    def _prompt_y_limits(self, clicked_upper_half):
        cur_ymin, cur_ymax = self.axes.get_ylim()
        max_default = (
            float(cur_ymax) if self._manual_y_max is None else float(self._manual_y_max)
        )
        min_default = (
            float(cur_ymin) if self._manual_y_min is None else float(self._manual_y_min)
        )

        dlg = QDialog(self)
        dlg.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.CustomizeWindowHint
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowCloseButtonHint
        )
        dlg.setModal(True)
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        dlg.setSizeGripEnabled(False)
        dlg.setWindowTitle("Change Plot Y-Limits")
        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)

        max_state_text = "Auto" if self._manual_y_max is None else "Set"
        max_label = QLabel(f"Max ({max_state_text})")
        max_edit = QLineEdit(f"{max_default:.4g}")
        max_edit.setMinimumWidth(180)
        max_set_btn = QPushButton("Set")
        max_auto_btn = QPushButton("Auto")

        min_state_text = "Auto" if self._manual_y_min is None else "Set"
        min_label = QLabel(f"Min ({min_state_text})")
        min_edit = QLineEdit(f"{min_default:.4g}")
        min_edit.setMinimumWidth(180)
        min_set_btn = QPushButton("Set")
        min_auto_btn = QPushButton("Auto")

        grid.addWidget(max_label, 0, 0)
        grid.addWidget(max_edit, 0, 1)
        grid.addWidget(max_set_btn, 0, 2)
        grid.addWidget(max_auto_btn, 0, 3)
        grid.addWidget(min_label, 1, 0)
        grid.addWidget(min_edit, 1, 1)
        grid.addWidget(min_set_btn, 1, 2)
        grid.addWidget(min_auto_btn, 1, 3)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)

        row = QHBoxLayout()
        set_both_btn = QPushButton("Set Both")
        auto_both_btn = QPushButton("Auto Both")
        cancel_btn = QPushButton("Cancel")
        for btn in (
            max_set_btn,
            max_auto_btn,
            min_set_btn,
            min_auto_btn,
            set_both_btn,
            auto_both_btn,
            cancel_btn,
        ):
            btn.setStyleSheet(palette_dialog_button_stylesheet(btn))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
        row.addWidget(set_both_btn)
        row.addWidget(auto_both_btn)
        row.addWidget(cancel_btn)
        layout.addLayout(row)

        result = {"action": "cancel", "max_text": "", "min_text": ""}

        def finish(action):
            result["action"] = action
            result["max_text"] = max_edit.text()
            result["min_text"] = min_edit.text()
            dlg.accept()

        max_set_btn.clicked.connect(lambda: finish("set_max"))
        max_auto_btn.clicked.connect(lambda: finish("auto_max"))
        min_set_btn.clicked.connect(lambda: finish("set_min"))
        min_auto_btn.clicked.connect(lambda: finish("auto_min"))
        set_both_btn.clicked.connect(lambda: finish("set_both"))
        auto_both_btn.clicked.connect(lambda: finish("auto_both"))
        cancel_btn.clicked.connect(dlg.reject)
        max_edit.returnPressed.connect(lambda: finish("set_max"))
        min_edit.returnPressed.connect(lambda: finish("set_min"))
        dlg.adjustSize()
        dlg.setFixedSize(dlg.sizeHint())
        focus_edit = max_edit if clicked_upper_half else min_edit
        focus_edit.selectAll()
        focus_edit.setFocus()
        dlg.exec()
        return result

    def _on_mouse_press(self, event):
        if not getattr(event, "dblclick", False):
            return

        if event.button == 3:
            self._manual_y_min = None
            self._manual_y_max = None
            self._apply_current_y_limits()
            self.draw()
            return

        if event.button != 1:
            return

        bbox = self.axes.get_window_extent()
        y_margin = 24
        x_margin_left = 36
        x_margin_right = 10
        in_y_axis_band = (bbox.y0 - y_margin <= event.y <= bbox.y1 + y_margin) and (
            bbox.x0 - x_margin_left <= event.x <= bbox.x0 + x_margin_right
        )
        if not in_y_axis_band:
            return

        cur_ymin, cur_ymax = self.axes.get_ylim()
        if event.inaxes == self.axes and event.ydata is not None:
            clicked_upper_half = event.ydata >= 0.5 * (cur_ymin + cur_ymax)
        else:
            y_clamped = min(max(event.y, bbox.y0), bbox.y1)
            mid_y = 0.5 * (bbox.y0 + bbox.y1)
            clicked_upper_half = y_clamped >= mid_y

        self._edit_y_limits(clicked_upper_half)

    def contextMenuEvent(self, event):
        """Right click: y-axis limits (easier to find than the double-click)."""
        menu = QMenu(self)
        upper = menu.addAction("Set upper Y limit...")
        lower = menu.addAction("Set lower Y limit...")
        auto = menu.addAction("Automatic Y limits")
        chosen = menu.exec(event.globalPos())
        if chosen is auto:
            self._manual_y_min = None
            self._manual_y_max = None
            self._apply_current_y_limits()
            self.draw_idle()
        elif chosen in (upper, lower):
            self._edit_y_limits(chosen is upper)

    def _edit_y_limits(self, clicked_upper_half):
        result = self._prompt_y_limits(clicked_upper_half)
        action = result["action"]
        if action == "cancel":
            return

        if action == "auto_max":
            self._manual_y_max = None
        elif action == "auto_min":
            self._manual_y_min = None
        elif action == "auto_both":
            self._manual_y_min = None
            self._manual_y_max = None
        elif action == "set_max":
            try:
                self._manual_y_max = float(str(result["max_text"]).strip())
            except ValueError:
                return
        elif action == "set_min":
            try:
                self._manual_y_min = float(str(result["min_text"]).strip())
            except ValueError:
                return
        elif action == "set_both":
            try:
                new_max = float(str(result["max_text"]).strip())
                new_min = float(str(result["min_text"]).strip())
            except ValueError:
                return
            self._manual_y_max = new_max
            self._manual_y_min = new_min
        else:
            return
        self._apply_current_y_limits()
        self.draw()

    def set_fit_curves(self, x_values=None, y_values=None):
        """Dashed profiles of the fitted Gaussian on top of the data (None hides them)."""
        for name, values, data_line in (
            ("_fit_x_line", x_values, self.line_x),
            ("_fit_y_line", y_values, self.line_y),
        ):
            line = getattr(self, name, None)
            if values is None:
                if line is not None:
                    line.set_visible(False)
                continue
            indices = np.arange(len(values)) - len(values) // 2
            if line is None:
                (line,) = self.axes.plot(
                    [],
                    [],
                    linestyle=(0, (4, 2)),
                    linewidth=1.5,
                    color=data_line.get_color(),
                )
                setattr(self, name, line)
            line.set_data(indices, values)
            line.set_visible(True)

    def update_plot(self, x_data, y_data, ymin=None, ymax=None):
        """Update plot with new data vectors, centered at 0"""
        if x_data is None or y_data is None:
            return None

        # Update X data (mean along X axis, so index is X coordinate)
        w = len(x_data)
        indices_x = np.arange(w) - w // 2
        self.line_x.set_data(indices_x, x_data)

        # Update Y data (mean along Y axis, so index is Y coordinate)
        h = len(y_data)
        indices_y = np.arange(h) - h // 2
        self.line_y.set_data(indices_y, y_data)

        # Always set x-axis limits explicitly from the actual pixel index range
        x_lo = min(indices_x[0], indices_y[0])
        x_hi = max(indices_x[-1], indices_y[-1])
        margin = max(1, (x_hi - x_lo) * 0.03)
        self.axes.set_xlim(x_lo - margin, x_hi + margin)

        # Re-scale axes
        self.axes.relim(visible_only=True)

        if self._max_tracking_enabled:
            self.track_max_lines_from_current()

        if ymin is not None and ymax is not None:
            self.axes.set_ylim(ymin, ymax)
        else:
            self._apply_current_y_limits()

        if self._pin_enabled and (
            (self._pin_x_line is None or not self._pin_x_line.get_visible())
            or (self._pin_y_line is None or not self._pin_y_line.get_visible())
        ):
            self.capture_pin_lines_from_current()

        # Refresh canvas. draw_idle: Qt merges several requests into one redraw and keeps
        # the GUI responsive (a full matplotlib draw takes tens of ms).
        self.draw_idle()
        return self.axes.get_ylim()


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
        ):
            if event.key() == Qt.Key.Key_Escape:
                self._cancel_rename()
                return True

        # Click anywhere outside editor
        if self._editor and event.type() == QEvent.Type.MouseButtonPress:
            if not self._editor.geometry().contains(
                self._editor.mapFromGlobal(event.globalPos())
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


class Sidebar(QScrollArea):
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

        # Toggle button
        self.toggle_button = QPushButton(button_label)
        self.toggle_button.setFixedSize(30, 30)
        self.toggle_button.clicked.connect(self.toggle_expanded)

        try:
            self.previous_expanded_width = self.get_expanded_width()
        except Exception:
            self.previous_expanded_width = 200

        self.set_expanded_state(expanded_state)

        self._start_width = start_width
        QTimer.singleShot(0, self._set_start_width)

    @property
    def parent_splitter(self):
        return self.parent_self.sidebar_main_splitter

    def expand(self):
        if self.is_expanded() == False:
            self.show()

    def collapse(self):
        if self.is_expanded() == True:
            self.hide()

    def set_expanded_state(self, expanded_state):
        if self.is_expanded() != expanded_state:
            self.toggle_expanded()

    def toggle_expanded(self):
        if self.is_expanded():
            self.hide()
        else:
            self.show()

    def is_expanded(self):
        return self.isVisible()

    def set_width(self, width):
        width = int(width)
        total_frame_width = sum(self.parent_splitter.sizes())
        self.parent_splitter.setSizes([width, max(1, total_frame_width - width)])
        if width > 0:
            self.expand()

    def set_expanded_width(self, width):
        self.set_width(width)

    def get_expanded_width(self):
        return self.parent_splitter.sizes()[0]

    def add_line(self, height=2):
        self._layout.insertWidget(
            self._layout.count() - self._strech_at_end, horizontal_line(height)
        )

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
        # add line on next add
        self._add_line_before_next_add = line_after

    def _set_start_width(self):
        self.set_width(self._start_width)


class GuiStateStore(QSettings):
    """Saves widget states on close and restores them on the next start (INI file).

    Only widgets with an ``objectName`` are saved, so that every value has a stable key.
    ValueWidgets (``get``/``set``), QSplitters, the sidebar and widgets with
    ``get_saved_state``/``restore_saved_state`` are supported.
    """

    def __init__(self, path, window):
        super().__init__(str(path), QSettings.Format.IniFormat)
        self.window = window
        self.do_not_save_on_next_close = False

    def reset(self):
        """Forget the saved state; the next start uses the defaults."""
        self.do_not_save_on_next_close = True
        self.clear()
        print("The GUI starts with default settings next time.")

    def save_state(self):
        if self.do_not_save_on_next_close:
            return
        self.setValue("window/geometry", self.window.saveGeometry())
        self.setValue("window/state", self.window.saveState())
        for widget in self._named(QSplitter):
            self.setValue(f"splitter/{widget.objectName()}", widget.saveState())
        for widget in self._named(ValueWidget):
            if widget.restore_closed_state:
                self.setValue(f"value/{widget.objectName()}", widget.get())
        for widget in self._named(QWidget):
            if hasattr(widget, "get_saved_state"):
                self.setValue(f"custom/{widget.objectName()}", widget.get_saved_state())
        sidebar = self.window.sidebar
        self.setValue("sidebar/expanded", sidebar.is_expanded())
        self.setValue("sidebar/width", sidebar.get_expanded_width())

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
                    widget.restore_saved_state(value)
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

        # modify top banner from SidebarWindow parent class
        bg_qcolor = QColor("#ff0000")
        fg_qcolor = QColor("#ffffff")
        self.top_banner.setStyleSheet(
            "QLabel { "
            f"background-color: {bg_qcolor.name(QColor.NameFormat.HexRgb)}; "
            f"color: {fg_qcolor.name(QColor.NameFormat.HexRgb)}; "
            "border: none; "
            "border-radius: 0px; "
            "padding: 18px 24px; "
            "}"
        )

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
        self._main_widget = placehoder_widget

        self.title_bar_and_main_widget_widget = QWidget()
        self.title_bar_and_main_widget_layout = QVBoxLayout(
            self.title_bar_and_main_widget_widget
        )
        self.title_bar_and_main_widget_layout.setSpacing(0)  # remove space
        self.title_bar_and_main_widget_layout.addWidget(self.top_banner)
        self.title_bar_and_main_widget_layout.setContentsMargins(
            0, 0, 0, 0
        )  # remove space
        self.title_bar_and_main_widget_layout.addLayout(
            self.toggle_button_and_title_widget_layout, 0
        )  # 0 stretch so not expanding vertically
        self.title_bar_and_main_widget_layout.addWidget(
            self._main_widget, 1
        )  # >0 stretch so expanding vertically

        # Main splitter (sidebar | everything else)
        self.sidebar_main_splitter = horizontal_splitter()
        self.sidebar_main_splitter.setObjectName("sidebar_main_splitter")
        self.sidebar_main_splitter.addWidget(self.sidebar)
        self.sidebar_main_splitter.addWidget(self.title_bar_and_main_widget_widget)
        self.sidebar_main_splitter.setStretchFactor(0, 0)
        self.sidebar_main_splitter.setStretchFactor(1, 1)
        self.sidebar_main_splitter.setChildrenCollapsible(
            False
        )  # to avoid manual scroll collapse:

        # frame layout

        self.sidebar_and_title_bar_and_main_widget = QWidget()
        frame_layout = QHBoxLayout(self.sidebar_and_title_bar_and_main_widget)
        frame_layout.addWidget(self.sidebar_main_splitter)
        self.setCentralWidget(self.sidebar_and_title_bar_and_main_widget)

        if add_output_terminal:
            QTimer.singleShot(0, self._add_output_terminal)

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

        self.gui_state.save_state()

        self.on_close_function()
        for thread in self.threads:
            try:
                thread.quit()
            except Exception:
                pass

    def _add_output_terminal(self):
        self.output_terminal = OutputTerminal()
        self.sidebar.add(self.output_terminal)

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

        # self.main_widget=self.content_horizontal_splitter
        self.main_widget = QWidget()
        self.main_widget_layout = QVBoxLayout(self.main_widget)
        self.main_widget_layout.setContentsMargins(0, 0, 0, 0)
        self.main_widget_layout.setSpacing(0)
        # side_widget (e.g. a power bar) sits right of the panels, without a splitter handle
        content_row = QHBoxLayout()
        content_row.setContentsMargins(0, 0, 0, 0)
        content_row.setSpacing(0)
        content_row.addWidget(self.content_horizontal_splitter, 1)
        if side_widget is not None:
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
        except Exception as e:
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
            try:
                style = widget.style()
                if style is not None:
                    style.unpolish(widget)
                    style.polish(widget)
            except Exception:
                pass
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


class _FloatSpinBox(QDoubleSpinBox):
    def __init__(self):
        super().__init__()

        self.setKeyboardTracking(False)
        self.setCorrectionMode(QAbstractSpinBox.CorrectionMode.CorrectToNearestValue)
        self.lineEdit().setAlignment(Qt.AlignmentFlag.AlignRight)
        self.editingFinished.connect(self._snap_and_to_end)
        self.editingFinished.connect(lambda: QTimer.singleShot(0, self._to_end))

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
            # pick ONE action:
            # self.clearFocus()            # just leave the field
            # self.window().close()        # close window
            # QApplication.instance().quit() # exit app
            e.accept()
            return
        super().keyPressEvent(e)


class _TickedProgressBar(QProgressBar):
    def __init__(self):
        super().__init__()
        self._show_ticks = False
        self._tick_count = 11
        self._overlay_text = ""
        self._chunk_color = None
        self._fill = None
        self._markers = []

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
        """Horizontal marks: list of (value in bar units, color)."""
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
        if self._chunk_color is not None and span > 0:
            frac = min(1.0, max(0.0, (self.fill_value - self.minimum()) / span))
            if self.orientation() == Qt.Orientation.Vertical:
                fill_h = round(frac * r.height())
                chunk = r.adjusted(0, r.height() - fill_h, 0, 0)
            else:
                chunk = r.adjusted(0, 0, -(r.width() - round(frac * r.width())), 0)
            if not chunk.isEmpty():
                painter.fillRect(chunk, self._chunk_color)
        for value, color in self._markers if span > 0 else ():
            frac = min(1.0, max(0.0, (value - self.minimum()) / span))
            painter.setPen(QPen(QColor(0, 0, 0, 200), 4))
            if self.orientation() == Qt.Orientation.Vertical:
                y = round(r.bottom() - frac * r.height())
                painter.drawLine(r.left(), y, r.right(), y)
                painter.setPen(QPen(QColor(color), 2))
                painter.drawLine(r.left(), y, r.right(), y)
            else:
                x = round(r.left() + frac * r.width())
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
                except Exception:
                    print(f"[Error] in {self.looped_function.__name__}:")
                    print(traceback.format_exc(), end="")
                    time.sleep(0.5)
                    continue
                if output is not None:
                    self.data_out_signal.emit(output)


_ERROR_COLOR = "#e5484d"
_WARNING_COLOR = "#f5a524"


def _qcolor_to_css(color):
    if not isinstance(color, QColor):
        color = QColor(color)
    return color.name(QColor.NameFormat.HexRgb)


def _qcolor_to_mpl_rgb(color):
    if not isinstance(color, QColor):
        color = QColor(color)
    return (color.redF(), color.greenF(), color.blueF())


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


_QT_THEME_EVENT_TYPES = {
    event_type
    for event_type in (
        getattr(QEvent.Type, "ThemeChange", None),
        getattr(QEvent.Type, "ApplicationPaletteChange", None),
        getattr(QEvent.Type, "PaletteChange", None),
    )
    if event_type is not None
}


# app = QApplication.instance()
# palette = app.palette() if app is not None else canvas.palette()


def apply_matplotlib_palette_theme(canvas, axes_list=None):
    app = QApplication.instance()
    if app is not None:
        palette = app.palette()
    else:
        palette = canvas.palette()
    window_color = palette.color(QPalette.ColorRole.Window)
    base_color = palette.color(QPalette.ColorRole.Base)
    text_qcolor = palette.color(QPalette.ColorRole.WindowText)

    # Some Qt styles keep Base bright even in dark mode; prefer Window when Base is lighter.
    axes_qcolor = (
        base_color if base_color.value() <= window_color.value() else window_color
    )
    is_dark_theme = window_color.value() < 128
    edge_qcolor = _blend_qcolors(
        axes_qcolor, text_qcolor, 0.45 if is_dark_theme else 0.25
    )
    grid_qcolor = _blend_qcolors(
        axes_qcolor, text_qcolor, 0.3 if is_dark_theme else 0.18
    )

    figure_bg = _qcolor_to_mpl_rgb(window_color)
    axes_bg = _qcolor_to_mpl_rgb(axes_qcolor)
    text_color = _qcolor_to_mpl_rgb(text_qcolor)
    grid_color = _qcolor_to_mpl_rgb(grid_qcolor)
    edge_color = _qcolor_to_mpl_rgb(edge_qcolor)

    if axes_list is None:
        axes_list = tuple(canvas.fig.axes)

    # setStyleSheet below sends the canvas a palette/style change event, which asks for this
    # theme again. Without this check that loops forever: endless full matplotlib redraws
    # of every plot, which made the whole GUI sluggish.
    theme_key = (
        window_color.rgba(),
        axes_qcolor.rgba(),
        text_qcolor.rgba(),
        tuple(id(ax) for ax in axes_list),
    )
    if getattr(canvas, "_applied_theme_key", None) == theme_key:
        return
    canvas._applied_theme_key = theme_key

    canvas.fig.patch.set_facecolor(figure_bg)
    canvas.setStyleSheet(f"background-color: {_qcolor_to_css(window_color)};")

    for ax in axes_list:
        ax.set_facecolor(axes_bg)
        ax.title.set_color(text_color)
        ax.xaxis.label.set_color(text_color)
        ax.yaxis.label.set_color(text_color)
        for axis in (ax.xaxis, ax.yaxis):
            formatter = axis.get_major_formatter()
            if hasattr(formatter, "set_useOffset"):
                formatter.set_useOffset(False)
            offset_text = axis.get_offset_text()
            if offset_text is not None:
                offset_text.set_color(text_color)
        ax.tick_params(axis="both", colors=text_color)
        for spine in ax.spines.values():
            spine.set_color(edge_color)
        ax.grid(
            True,
            linestyle="--",
            linewidth=0.8,
            alpha=0.85 if is_dark_theme else 0.65,
            color=grid_color,
        )

        legend = ax.get_legend()
        if legend is not None:
            frame = legend.get_frame()
            frame.set_facecolor(axes_bg)
            frame.set_edgecolor(edge_color)
            for text in legend.get_texts():
                text.set_color(text_color)

    canvas.draw_idle()


def _theme_adjusted_reference_qcolor(widget, base_color):
    palette = widget.palette()
    window_color = palette.color(QPalette.ColorRole.Window)
    text_color = palette.color(QPalette.ColorRole.WindowText)
    highlight_color = palette.color(QPalette.ColorRole.Highlight)
    if not isinstance(base_color, QColor):
        base_color = QColor(base_color)
    is_dark_theme = window_color.value() < 128
    target = QColor("white") if is_dark_theme else QColor("black")
    adjusted = _blend_qcolors(base_color, target, 0.4 if is_dark_theme else 0.18)
    adjusted = _blend_qcolors(
        adjusted,
        highlight_color if is_dark_theme else text_color,
        0.18 if is_dark_theme else 0.08,
    )
    return adjusted


def palette_dialog_button_stylesheet(widget):
    palette = widget.palette()
    bg = palette.color(QPalette.ColorRole.Button)
    fg = palette.color(QPalette.ColorRole.ButtonText)
    border = palette.color(QPalette.ColorRole.Mid)
    highlight = palette.color(QPalette.ColorRole.Highlight)
    window = palette.color(QPalette.ColorRole.Window)
    is_dark_theme = window.value() < 128
    hover_bg = _blend_qcolors(bg, highlight, 0.18 if is_dark_theme else 0.10)
    pressed_bg = QColor(hover_bg).darker(108 if is_dark_theme else 104)
    focus_border = _blend_qcolors(border, highlight, 0.65 if is_dark_theme else 0.45)
    return (
        "QPushButton { "
        f"background-color: {bg.name(QColor.NameFormat.HexRgb)}; "
        f"color: {fg.name(QColor.NameFormat.HexRgb)}; "
        f"border: 1px solid {border.name(QColor.NameFormat.HexRgb)}; "
        "border-radius: 4px; padding: 4px 10px; } "
        "QPushButton:hover { "
        f"background-color: {hover_bg.name(QColor.NameFormat.HexRgb)}; "
        f"border: 1px solid {focus_border.name(QColor.NameFormat.HexRgb)}; "
        "} "
        "QPushButton:pressed { "
        f"background-color: {pressed_bg.name(QColor.NameFormat.HexRgb)}; "
        f"border: 1px solid {focus_border.name(QColor.NameFormat.HexRgb)}; "
        "} "
        "QPushButton:focus { "
        f"border: 1px solid {focus_border.name(QColor.NameFormat.HexRgb)}; "
        "}"
    )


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
