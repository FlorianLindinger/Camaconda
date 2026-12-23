"""What the widgets share: ``ValueWidget``, labels, styles and colors."""

import functools
from collections.abc import Callable
from typing import Any, Concatenate, Generic, ParamSpec, TypeVar

from PySide6.QtCore import QSignalBlocker, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget


def refresh_widget_style(widget: QWidget) -> None:
    style = widget.style()
    if style is not None:
        style.unpolish(widget)
        style.polish(widget)
    widget.update()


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


P = ParamSpec("P")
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
