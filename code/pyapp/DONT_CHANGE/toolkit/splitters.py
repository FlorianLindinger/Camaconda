"""Splitters with the usual orientation names."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QSplitter


def horizontal_splitter() -> QSplitter:
    """Widgets side by side, with dividers that the user can drag."""
    return QSplitter(Qt.Orientation.Horizontal)


def vertical_splitter() -> QSplitter:
    """Widgets above each other, with dividers that the user can drag."""
    return QSplitter(Qt.Orientation.Vertical)
