"""Splitters with the usual orientation names."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QSplitter


def horizontal_splitter() -> QSplitter:
    return QSplitter(Qt.Orientation.Horizontal)


def vertical_splitter() -> QSplitter:
    return QSplitter(Qt.Orientation.Vertical)
