"""On-demand comparisons independent of the active Diff reference and camera."""

from pathlib import Path

from pyapp.DONT_CHANGE.toolkit.choices import Dropdown
from PySide6.QtCore import QIODevice, QSaveFile, Qt, QThreadPool, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)
from src.core.comparison_report import comparison_report


class ComparisonDialog(QDialog):
    finished_report = Signal(str, str)

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setWindowTitle("Compare saved measurements")
        self.resize(990, 820)
        self._pool = QThreadPool(self)
        self._paths: list[Path | None] = [None, None]
        self._html = ""
        layout = QVBoxLayout(self)
        self.files = []
        for i, name in enumerate(("Reference TIFF…", "Current TIFF…")):
            button = QPushButton(name)
            button.clicked.connect(lambda checked=False, index=i: self._choose(index))
            label = QLabel("Select a Camaconda snapshot or grayscale TIFF")
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            self.files.append(label)
            row = QHBoxLayout()
            row.addWidget(button)
            row.addWidget(label, 1)
            layout.addLayout(row)
        # a Dropdown ignores the mouse wheel: scrolling never changes the mode
        mode = Dropdown(
            ["Peak-normalized", "Absolute counts"], restore_closed_state=False
        )
        self.mode = mode.widget
        self.register = QCheckBox("Align centroids for plots")
        self.mode.setToolTip(
            "Peak-normalized divides each image by its own peak. Absolute counts keep signal differences."
        )
        self.register.setToolTip(
            "Shift the plotted images to align their centroids. Measurements use the original coordinates."
        )
        self.run = QPushButton("Compare")
        self.export = QPushButton("Save HTML…")
        self.export.setToolTip(
            "Includes saved camera metadata, which may contain a device serial number."
        )
        self.run.clicked.connect(self._compare)
        self.export.clicked.connect(self._save)
        row = QHBoxLayout()
        for widget in (mode, self.register, self.run, self.export):
            row.addWidget(widget)
        layout.addLayout(row)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.preview = QTextBrowser()
        self.preview.setOpenLinks(False)
        layout.addWidget(self.preview, 1)
        self.mode.currentIndexChanged.connect(self._invalidate)
        self.register.toggled.connect(self._invalidate)
        self.finished_report.connect(self._show_result)
        self._invalidate()

    def select_file(self, index: int, path: Path) -> None:
        self._paths[index] = path
        self.files[index].setText(path.name)
        self.files[index].setToolTip(str(path))
        self._invalidate()

    def _choose(self, index: int) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select measurement",
            str(self._paths[index] or self._paths[0] or ""),
            "TIFF images (*.tif *.tiff)",
        )
        if path:
            self.select_file(index, Path(path))

    def _invalidate(self) -> None:
        self._html = ""
        self.preview.clear()
        self.export.setEnabled(False)
        self.run.setEnabled(all(self._paths))
        self.status.setText(
            "Compare full frames. Saved ROIs are ignored. Alignment leaves the measured center shift intact."
        )

    def _compare(self) -> None:
        reference, current = self._paths
        if reference is None or current is None:
            return
        self._invalidate()
        self.status.setText("Analyzing saved frames…")
        self.setEnabled(False)
        normalized = self.mode.currentIndex() == 0
        register = self.register.isChecked()

        def render() -> None:
            try:
                html = comparison_report(
                    reference, current, normalized=normalized, register=register
                )
            except Exception as error:  # noqa: BLE001 - decoder and plotting failures must reach the dialog
                self.finished_report.emit("", str(error))
            else:
                self.finished_report.emit(html, "")

        self._pool.start(render)

    @Slot(str, str)
    def _show_result(self, html: str, error: str) -> None:
        self.setEnabled(True)
        self._html = html
        self.preview.setHtml(html)
        self.status.setText(
            error
            or "Report includes saved metadata. Check device identifiers before sharing."
        )
        self.export.setEnabled(bool(html))

    def _save(self) -> None:
        if not self._html:
            return
        selected, _ = QFileDialog.getSaveFileName(
            self, "Save comparison report", "comparison.html", "HTML report (*.html)"
        )
        if not selected:
            return
        path = Path(selected)
        if path.suffix.lower() not in (".html", ".htm"):
            self.status.setText("Choose a filename ending in .html or .htm.")
            return
        file = QSaveFile(str(path))
        data = self._html.encode("utf-8")
        if (
            not file.open(QIODevice.OpenModeFlag.WriteOnly)
            or file.write(data) != len(data)
            or not file.commit()
        ):
            self.status.setText(f"Could not save report — {file.errorString()}")
            return
        self.status.setText(f"Saved {path}")
