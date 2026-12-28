"""Base of the dialogs that run a test and show a report to copy."""

from __future__ import annotations

from PySide6.QtGui import QCloseEvent, QFontDatabase, QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class ReportDialog(QDialog):
    """An introduction, a report that fills while the test runs, and its buttons.

    Subclasses implement ``start_test`` and ``stop_test`` and call ``set_running``.
    Closing the dialog stops a running test.

    Parameters
    ----------
    parent
        Window that the dialog belongs to.
    title
        Title of the dialog.
    introduction
        What the test does, shown above the report.
    """

    def __init__(self, parent: QWidget, title: str, introduction: str) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)  # nothing else changes settings meanwhile
        self.resize(760, 480)
        self.running = False
        self.introduction = QLabel(introduction)
        self.introduction.setWordWrap(True)
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setFont(
            QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        )
        self.start_button = QPushButton("Start")
        self.start_button.clicked.connect(self._on_start)
        self.copy_button = QPushButton("Copy Report")
        self.copy_button.setToolTip("To paste it into a bug report or your notes")
        self.copy_button.setEnabled(False)
        self.copy_button.clicked.connect(
            lambda: QGuiApplication.clipboard().setText(self.report.toPlainText())
        )
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.close)
        self.buttons = QHBoxLayout()
        self.buttons.addWidget(self.start_button)
        self.buttons.addStretch()
        self.buttons.addWidget(self.copy_button)
        self.buttons.addWidget(self.close_button)
        self.content = QVBoxLayout(self)
        self.content.addWidget(self.introduction)
        self.content.addWidget(self.report, 1)
        self.content.addLayout(self.buttons)

    def start_test(self) -> None:
        raise NotImplementedError

    def stop_test(self) -> None:
        """End a running test early; it still puts everything back."""
        raise NotImplementedError

    def set_running(self, running: bool) -> None:
        self.running = running
        self.start_button.setEnabled(not running)
        self.copy_button.setEnabled(not running)
        self.close_button.setText("Cancel" if running else "Close")

    def add_line(self, text: str) -> None:
        self.report.appendPlainText(text)

    def reject(self) -> None:  # also Escape
        if self.running:
            self.stop_test()
        super().reject()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.running:
            self.stop_test()
        super().closeEvent(event)

    def _on_start(self) -> None:
        self.report.clear()
        self.start_test()
