"""What the widgets share: ``ValueWidget``, labels, styles and colors."""

from __future__ import annotations

import functools
import sys
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Generic, TypeVar

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

if TYPE_CHECKING:  # not in Python 3.8
    from typing import Concatenate, ParamSpec

    P = ParamSpec("P")


_SPI_GETCLIENTAREAANIMATION = 0x1042


def animations_enabled() -> bool:
    """False if animations are off in Windows (Accessibility > Visual effects)."""
    if not QApplication.isEffectEnabled(Qt.UIEffect.UI_General):
        return False  # also without a screen, as in tests
    if sys.platform != "win32":
        return True
    import ctypes

    enabled = ctypes.c_int(1)
    ctypes.windll.user32.SystemParametersInfoW(
        _SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(enabled), 0
    )
    return bool(enabled.value)


def refresh_widget_style(widget: QWidget) -> None:
    style = widget.style()
    if style is not None:
        style.unpolish(widget)
        style.polish(widget)
    QWidget.update(widget)  # lists and tables have their own update(index)


def place_label(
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


V = TypeVar("V")  # the value a ValueWidget holds
W = TypeVar("W", bound=QWidget)  # its input widget


R = TypeVar("R")


S = TypeVar("S", bound="ValueWidget[Any, Any]")


def block_widget_signals(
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

    ``GuiStateStore`` finds these to save and restore them, if they have an ``objectName``.
    Subclasses make ``widget`` and implement ``get`` and ``set``.

    Parameters
    ----------
    restore_closed_state
        False: the value is not saved.
    trigger_on_restored_state
        False: a restored value does not call ``trigger_function``.
    tooltip
        Hover text of ``widget``.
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
            QTimer.singleShot(0, self, lambda: self.widget.setToolTip(tooltip))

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

    def is_being_edited(self) -> bool:
        """The field holds typed text that `trigger` has not passed on yet."""
        return False

    def make_copy(self, label: str) -> ValueWidget[Any, Any] | None:
        """A second control for this setting, for "Recently used" and "Important".

        Override it for your own input: return one that calls ``set_and_trigger`` of this one.
        ``label`` is the text to show. None: it cannot be copied.
        """
        return None

    def refresh_copy(self, copy: QWidget) -> None:
        """Bring a control from `make_copy` up to date with this one."""
        if not isinstance(copy, ValueWidget):
            return
        copy_appearance(self, self.widget, copy, copy.widget)
        if self.label is not None and copy.label is not None:
            copy.label.setText(self.label.text())
        if not self.is_being_edited() and not copy.is_being_edited():
            value = self.get()
            if copy.get() != value:
                copy.set(value)


def copy_appearance(
    owner: QWidget, widget: QWidget, copied_owner: QWidget, copied_widget: QWidget
) -> None:
    """Give the copy of a control its hover texts, and enable it only if the control is."""
    copied_owner.setEnabled(widget.isEnabled())
    for source, target in ((owner, copied_owner), (widget, copied_widget)):
        if target.toolTip() != source.toolTip():
            target.setToolTip(source.toolTip())


def literal_ampersands(text: str) -> str:
    """``text`` for a Qt button or label: shows "&" instead of making a shortcut."""
    return text.replace("&", "&&")


def blend_colors(color_a: QColor | str, color_b: QColor | str, mix: float) -> QColor:
    color_a, color_b = QColor(color_a), QColor(color_b)
    mix = max(0.0, min(1.0, float(mix)))
    inv = 1.0 - mix
    return QColor(
        round(color_a.red() * inv + color_b.red() * mix),
        round(color_a.green() * inv + color_b.green() * mix),
        round(color_a.blue() * inv + color_b.blue() * mix),
    )
