"""Buttons and a path field for files and folders."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Literal

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QFileDialog, QLineEdit, QPushButton, QWidget

from .base import (
    ValueWidget,
    blend_colors,
    copy_appearance,
    place_label,
    refresh_widget_style,
)


class Button(QWidget):
    """Push button with an optional label and a "running" look for long actions.

    Parameters
    ----------
    on_click_function
        Called without arguments on a click.
    text
        Text on the button.
    label
        Text next to the button.
    label_pos
        "left", "right", "top" or "bottom" of the control.
    tooltip
        Hover text.
    """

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
        self._idle_text = text
        self._running = False
        self._enabled_before_running = True
        self._stylesheet_before_running = ""

        self.widget = QPushButton(text)
        self.widget.clicked.connect(self._on_clicked)

        if tooltip is not None:
            self.widget.setToolTip(tooltip)

        self.label = place_label(self, self.widget, label, label_pos)

    def _on_clicked(self, _checked: bool) -> None:
        self.on_click_function()

    def set_running_appearance(self, text: str | None = None) -> None:
        if self._running:
            if text is not None:
                self.widget.setText(text)
            return
        self._running = True
        self._enabled_before_running = self.widget.isEnabled()
        self._stylesheet_before_running = self.widget.styleSheet()
        self.widget.setText(text if text is not None else f"{self._idle_text}...")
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

    def make_copy(self, _label: str) -> Button:
        """A second button for the same action, for "Important"."""
        label = self.label.text() if self.label is not None else ""
        return Button(self.widget.click, self.widget.text(), label)

    def refresh_copy(self, copy: QWidget) -> None:
        """Bring a button from `make_copy` up to date with this one."""
        if not isinstance(copy, Button):
            return
        copy_appearance(self, self.widget, copy, copy.widget)
        if copy.widget.text() != self.widget.text():
            copy.widget.setText(self.widget.text())
        if copy.widget.styleSheet() != self.widget.styleSheet():
            copy.widget.setStyleSheet(self.widget.styleSheet())


class FilePathSelector(ValueWidget[str, QPushButton]):
    """A path field with a button that opens a file dialog.

    Parameters
    ----------
    on_change
        Gets the path after the user changed it, in the field or with the dialog.
    start_value
        The path at first; None: empty.
    label
        Text of the button and title of the dialog.
    box_pos
        Side of the button that the field is on.
    read_only_textbox
        The path can only be changed with the dialog.
    placeholder_text
        Shown while the field is empty.
    restore_closed_state, trigger_on_restored_state
        See `ValueWidget`.
    mode
        What the dialog asks for: an existing file ("open"), a file to write ("save",
        asks before replacing one) or a "folder".
    file_filter
        File types to offer, e.g. "Images (*.png *.tif);;All files (*)".
    """

    def __init__(
        self,
        on_change: Callable[[str], object] | None = None,
        start_value: str | Path | None = None,
        label: str = "Select File",
        box_pos: str = "bottom",
        read_only_textbox: bool = False,
        placeholder_text: str = "",
        restore_closed_state: bool = True,
        trigger_on_restored_state: bool = True,
        mode: Literal["open", "save", "folder"] = "open",
        file_filter: str = "",
    ) -> None:
        if mode not in ("open", "save", "folder"):
            raise ValueError('mode must be "open", "save" or "folder"')
        super().__init__(
            restore_closed_state=restore_closed_state,
            trigger_on_restored_state=trigger_on_restored_state,
        )

        self._mode: Literal["open", "save", "folder"] = mode
        self._file_filter = file_filter
        self._dialog_title = label
        self._box_pos = box_pos
        self.trigger_function = on_change
        self._committed = ""

        self.widget = QPushButton(label)
        self.widget.clicked.connect(self._on_open_file_path_menu)

        self.path_box = QLineEdit()
        self.path_box.setPlaceholderText(placeholder_text)
        if read_only_textbox:
            self.path_box.setReadOnly(True)
        self.path_box.editingFinished.connect(self._commit)

        if start_value is not None:
            self.set(start_value)

        place_label(self, self.widget, label=self.path_box, label_pos=box_pos)

    def _on_open_file_path_menu(self, _checked: bool) -> None:
        title, start = self._dialog_title, self.get()
        if self._mode == "folder":
            path = QFileDialog.getExistingDirectory(self, title, start)
        elif self._mode == "save":
            path, _ = QFileDialog.getSaveFileName(self, title, start, self._file_filter)
        else:
            path, _ = QFileDialog.getOpenFileName(self, title, start, self._file_filter)
        if path:  # empty if the dialog was cancelled
            self.path_box.setText(path)
            self._commit()

    def _commit(self) -> None:
        # Qt also reports the end of editing if nothing was changed
        if self.get() != self._committed:
            self._committed = self.get()
            self.trigger()

    def set(self, value: str | Path) -> None:
        self.path_box.setText(str(value))
        self._committed = self.get()

    def get(self) -> str:
        return self.path_box.text()

    def is_being_edited(self) -> bool:
        return self.get() != self._committed

    def make_copy(self, label: str) -> FilePathSelector:
        return FilePathSelector(
            self.set_and_trigger,
            self.get(),
            label,
            self._box_pos,
            self.path_box.isReadOnly(),
            self.path_box.placeholderText(),
            mode=self._mode,
            file_filter=self._file_filter,
        )


# --- Private helpers ---


def _palette_running_button_stylesheet(widget: QWidget) -> str:
    palette = widget.palette()
    highlight = palette.color(QPalette.ColorRole.Highlight)
    window = palette.color(QPalette.ColorRole.Window)
    is_dark_theme = window.value() < 128
    running_bg = blend_colors(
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
