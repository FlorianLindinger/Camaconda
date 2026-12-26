"""Number inputs: ``IntSelector`` and ``FloatSelector``."""

from __future__ import annotations

import functools
import math
from collections.abc import Callable
from decimal import Decimal

import numpy as np
from PySide6.QtCore import QEvent, QObject, QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QFocusEvent, QIntValidator, QKeyEvent, QValidator, QWheelEvent
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStyle,
    QStyleOptionSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .base import ValueWidget, block_widget_signals, place_label


class IntSelector(ValueWidget[int, "_IntSpinBox"]):
    """Integer field that commits on Enter or focus change and clamps to its limits.

    Parameters
    ----------
    on_change
        Gets the number after the user changed it.
    start_value
        The number at first.
    min_int, max_int
        Limits.
    step
        Change per arrow key or arrow button.
    label
        Text next to the field.
    label_pos
        "left", "right", "top" or "bottom" of the control.
    restore_closed_state, trigger_on_restored_state
        See `ValueWidget`.
    """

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

        self.label = place_label(self, self.widget, label, label_pos, align="left")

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

    @block_widget_signals
    def set(self, value: int | str) -> None:
        self.widget.setValue(int(value))  # text: from an imported INI file
        self._update_compact_min_width()

    def get(self) -> int:
        return self.widget.value()

    def make_copy(self, label: str) -> IntSelector:
        copy = IntSelector(
            self.set_and_trigger,
            self.get(),
            self.get_minimum(),
            self.get_maximum(),
            self.widget.singleStep(),
            label,
        )
        copy.widget.setSpecialValueText(self.widget.specialValueText())
        copy.widget.setPrefix(self.widget.prefix())
        copy.widget.setSuffix(self.widget.suffix())
        return copy

    def refresh_copy(self, copy: QWidget) -> None:
        if isinstance(copy, IntSelector):
            limits = self.get_minimum(), self.get_maximum()
            if limits != (copy.get_minimum(), copy.get_maximum()):
                with QSignalBlocker(copy.widget):  # new limits can change its number
                    copy.set_minimum(limits[0])
                    copy.set_maximum(limits[1])
        super().refresh_copy(copy)

    def _deselect_later(self, *_signal_args: object) -> None:
        QTimer.singleShot(0, self.widget, self.widget.lineEdit().deselect)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        """Deselect the number when the increment buttons are pressed."""
        if event.type() in (QEvent.Type.FocusIn, QEvent.Type.MouseButtonPress):
            QTimer.singleShot(0, self.widget, self.widget.lineEdit().deselect)
        return super().eventFilter(obj, event)


class FloatSelector(ValueWidget[float, "_FloatSpinBox"]):
    """Number field that commits on Enter or focus change and clamps to its limits.

    ``add_slider`` and ``add_step_buttons`` add other ways to change the number.

    Parameters
    ----------
    on_change
        Gets the number after the user changed it.
    start_value
        The number at first.
    min_float, max_float
        Limits.
    step
        Change per arrow key.
    decimals
        Digits after the decimal point.
    label
        Text next to the field.
    label_pos
        "left", "right", "top" or "bottom" of the control.
    restore_closed_state, trigger_on_restored_state
        See `ValueWidget`.
    empty_at_minimum
        Show nothing at the lowest value, e.g. for "no limit"; an emptied field means it.
    select_all_on_focus
        Select the number on a click, so that typing replaces it.
    compact
        A narrow field without trailing zeros.
    significant_digits
        Round to this many digits; the arrow keys then change the last one.
    """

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
        self._empty_at_minimum = empty_at_minimum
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

        self.label = place_label(self, self.widget, label, label_pos, align="left")

        self.widget.setDecimals(decimals)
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

    def add_slider(self, steps: int = 1000, *, inline: bool = False) -> _NoWheelSlider:
        """A slider hidden until ``set_slider_range`` gives it a range.

        With a side label, ``inline`` puts the slider between the label and value.
        Dragging changes the value at once; the field still takes exact values."""
        slider = self.slider = _NoWheelSlider(Qt.Orientation.Horizontal)
        self._slider_steps = steps
        slider.setRange(0, self._slider_steps)
        slider.valueChanged.connect(self._on_slider_moved)
        slider.hide()
        layout = self.layout()
        assert isinstance(layout, QVBoxLayout)  # made by place_label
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
        assert isinstance(layout, QVBoxLayout)  # made by place_label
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

    @block_widget_signals
    def set(self, value: float) -> None:
        self.widget.setValue(float(value))
        self._update_compact_min_width()
        self._sync_slider()

    def get(self) -> float:
        return float(self.widget.value())

    def make_copy(self, label: str) -> FloatSelector:
        """The field with its step buttons, but without a slider."""
        copy = FloatSelector(
            self.set_and_trigger,
            self.get(),
            self.get_minimum(),
            self.get_maximum(),
            self.widget.singleStep(),
            self.widget.decimals(),
            label,
            empty_at_minimum=self._empty_at_minimum,
            select_all_on_focus=self._select_all_on_focus,
            compact=self._compact,
            significant_digits=self.significant_digits,
        )
        copy.widget.setSpecialValueText(self.widget.specialValueText())
        copy.widget.setPrefix(self.widget.prefix())
        copy.widget.setSuffix(self.widget.suffix())

        def step(change: Callable[[int], object], direction: int) -> None:
            copy.widget.interpretText()  # a typed number counts first
            change(direction)
            self.refresh_copy(copy)

        copy.widget.step_function = functools.partial(step, self.widget.stepBy)
        if self.has_step_buttons:
            copy.add_step_buttons(functools.partial(step, self.step_by))
        return copy

    def refresh_copy(self, copy: QWidget) -> None:
        if isinstance(copy, FloatSelector):
            field, copied = self.widget, copy.widget
            with QSignalBlocker(copied):  # new limits can change its number
                if copied.decimals() != field.decimals():
                    copied.setDecimals(field.decimals())
                if copied.minimum() != field.minimum():
                    copy.set_minimum(field.minimum())
                if copied.maximum() != field.maximum():
                    copy.set_maximum(field.maximum())
        super().refresh_copy(copy)

    def _deselect_later(self, *_signal_args: object) -> None:
        QTimer.singleShot(0, self.widget, self.widget.lineEdit().deselect)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() in (QEvent.Type.FocusIn, QEvent.Type.MouseButtonPress):
            editor = self.widget.lineEdit()
            select = editor.selectAll if self._select_all_on_focus else editor.deselect
            QTimer.singleShot(0, self.widget, select)
        elif event.type() == QEvent.Type.FontChange:
            QTimer.singleShot(0, self, self._update_compact_min_width)
        return super().eventFilter(obj, event)


# --- Private helpers ---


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
    spin_box.setFixedWidth(max(minimum, width + padding))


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
        point = self.locale().decimalPoint()
        if self._trim_zeros and point in text:
            text = text.rstrip("0").rstrip(point)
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
            magnitude = float(np.nextafter(magnitude, 0))  # math's needs Python 3.9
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
        QTimer.singleShot(0, self, self._to_end)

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
        QTimer.singleShot(0, self, self._to_end)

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
