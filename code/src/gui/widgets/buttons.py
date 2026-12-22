"""Buttons and a file path field."""

from collections.abc import Callable
from pathlib import Path

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QFileDialog, QLineEdit, QPushButton, QWidget
from src.gui.widgets.base import (
    ValueWidget,
    blend_colors,
    place_label,
    refresh_widget_style,
)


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

        self.label = place_label(self, self.widget, label, label_pos)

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

        place_label(self, self.widget, label=self.path_box, label_pos=box_pos)

    def _on_open_file_path_menu(self, _checked: bool) -> None:
        path, _ = QFileDialog.getOpenFileName(self, self._dialog_title)
        if path:  # empty if the dialog was cancelled
            self.path_box.setText(path)

    def set(self, value: str | Path) -> None:
        self.path_box.setText(str(value))

    def get(self) -> str:
        return self.path_box.text()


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
