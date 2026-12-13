"""Controls for the file source and a second view of the shared ROI scene."""

from pathlib import Path

from cameras.file_source import FileCamera
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)
from src import config
from src.core.state import Settings, SharedData
from src.gui.image_view import ImageView


class OfflinePanel(QWidget):
    open_requested = Signal(str)
    close_requested = Signal()

    def __init__(self, view: ImageView, settings: Settings, shared: SharedData):
        super().__init__()
        self._settings = settings
        self._shared = shared
        self.camera: FileCamera | None = None
        self._folder = config.CAPTURES_DIR
        layout = QVBoxLayout(self)
        header = QHBoxLayout()
        layout.addLayout(header)
        self.open_button = QPushButton("Open TIFF…")
        self.open_button.clicked.connect(self._choose)
        self.close_button = QPushButton("Close file")
        self.close_button.clicked.connect(lambda: self.close_requested.emit())
        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setWordWrap(True)
        header.addWidget(self.open_button)
        header.addWidget(self.title, 1)
        header.addWidget(self.close_button)
        self.details = QLabel()
        self.details.setTextFormat(Qt.TextFormat.PlainText)
        self.details.setWordWrap(True)
        layout.addWidget(self.details)
        self._view = view
        self._live_roi: tuple[float, float, float, float] | None = None
        self._initial_roi = False
        self._preview_size = self.size()
        self.preview = QGraphicsView(view.scene())
        self.preview.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.preview.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout.addWidget(self.preview, 1)
        self.hint = QLabel(
            "Open a Camaconda snapshot or raw TIFF recording.\nThe file replaces the live camera for all analysis tabs."
        )
        self.hint.setTextFormat(Qt.TextFormat.PlainText)
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint, 1)
        self.measurements = QLabel()
        self.measurements.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.measurements.setWordWrap(True)
        layout.addWidget(self.measurements)
        self.corrected = QCheckBox("Use saved background-subtracted image")
        self.corrected.toggled.connect(self._select_plane)
        layout.addWidget(self.corrected)
        self.transport = QWidget()
        row = QHBoxLayout(self.transport)
        row.setContentsMargins(0, 0, 0, 0)
        self.prev = QPushButton("Previous")
        self.prev.setToolTip("Previous frame")
        self.prev.clicked.connect(lambda: self._step(-1))
        self.play = QPushButton("Play")
        self.play.clicked.connect(self._toggle)
        self.next = QPushButton("Next")
        self.next.setToolTip("Next frame")
        self.next.clicked.connect(lambda: self._step(1))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.valueChanged.connect(self._seek)
        self.position = QLabel()
        self.speed = QComboBox()
        for factor in (0.25, 0.5, 1, 2, 4):
            self.speed.addItem(f"{factor}×", factor)
        self.speed.setCurrentIndex(2)
        self.speed.currentIndexChanged.connect(self._speed)
        for widget in (
            self.prev,
            self.play,
            self.next,
            self.slider,
            self.position,
            self.speed,
        ):
            row.addWidget(widget)
        layout.addWidget(self.transport)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.set_camera(None)

    def set_camera(self, camera: FileCamera | None) -> None:
        if camera is not None and self.camera is None:
            self._live_roi = self._view.get_roi_rect()
        elif camera is None and self._live_roi is not None:
            self._view.set_roi_rect(self._live_roi)
            self._live_roi = None
        self._initial_roi = camera is not None
        self.camera = camera
        self.preview.setVisible(camera is not None)
        self.hint.setVisible(camera is None)
        self.close_button.setEnabled(camera is not None)
        self.transport.setVisible(camera is not None and camera.recording)
        self.corrected.setVisible(camera is not None and camera.corrected is not None)
        self.title.clear()
        self.details.clear()
        self.measurements.clear()
        self.timer.stop()
        if camera is None:
            return
        self.title.setText(camera.path.name)
        self.title.setToolTip(str(camera.path))
        self.corrected.setChecked(camera.use_corrected)
        self.slider.blockSignals(True)
        self.slider.setRange(1, camera.count)
        self.slider.blockSignals(False)
        self._speed()
        pitch = (
            f"{camera.pixel_size_um:g} µm/px"
            if camera.pixel_size_um
            else "Pixel size unset"
        )
        kind = f"Raw TIFF · {camera.fps:g} fps" if camera.recording else "Snapshot"
        dead = camera.info.get("dead_pixel_correction")
        correction = "unknown" if dead is None else ("applied" if dead else "off")
        self.details.setText(
            f"{kind} · {pitch} · 0–100% = {camera.zero_level:g}–{camera.full_scale:g} counts\n"
            f"Stored orientation {camera.rotation}°{', mirrored' if camera.mirrored else ''} · "
            f"Dead pixel correction: {correction} · Camera average: {camera.info.get('camera_average_frames', 'unknown')}\n"
            "Single-frame analysis. Live background and camera corrections are bypassed."
            + (" Raw counts only." if camera.corrected is None else "")
        )
        self._preview_size = self.size()
        self.timer.start(50)
        self.refresh()

    def refresh(self) -> None:
        camera = self.camera
        if camera is None:
            return
        rect = self._view.sceneRect()
        if self._initial_roi:
            frame = self._shared.display_frame.get()
            if frame is not None and frame.shape == (rect.height(), rect.width()):
                self._view.set_roi_rect(
                    camera.initial_roi(frame.shape[1], frame.shape[0])
                )
                self._initial_roi = False
        if self.isVisible():
            size = self.preview.viewport().size()
            if self.preview.sceneRect() != rect or self._preview_size != size:
                self._preview_size = size
                self.preview.setSceneRect(rect)
                self.preview.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)
            if camera.playing:
                self.measurements.setText("Pause to compare Gaussian and D4σ diameters")
            else:
                pitch = self._settings.pixel_size_um
                scale = pitch or 1.0
                unit = "µm" if pitch else "px"
                fit = self._shared.fit_result.get()
                sizes = self._shared.beam_sizes.get() or {}
                gaussian = moments = "—"
                if fit is not None:
                    short, long = sorted(fit[3:5])
                    gaussian = f"{short * scale:.4g} × {long * scale:.4g} {unit}"
                if "d4s_minor_px" in sizes:
                    moments = f"{sizes['d4s_minor_px'] * scale:.4g} × {sizes['d4s_major_px'] * scale:.4g} {unit}"
                self.measurements.setText(
                    f"Gaussian   {gaussian}       D4σ   {moments}"
                )
        self.play.setText("Pause" if camera.playing else "Play")
        self.prev.setEnabled(camera.index > 0)
        self.next.setEnabled(camera.index + 1 < camera.count)
        self.position.setText(
            f"Frame {camera.index + 1} / {camera.count}   {camera.index / camera.fps:.3f} s"
        )
        if not self.slider.isSliderDown():
            self.slider.blockSignals(True)
            self.slider.setValue(camera.index + 1)
            self.slider.blockSignals(False)

    def _choose(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Camaconda TIFF", str(self._folder), "TIFF (*.tif *.tiff)"
        )
        if path:
            self._folder = Path(path).parent
            self.open_requested.emit(path)

    def _seek(self, value: int) -> None:
        if self.camera:
            self.camera.seek(value - 1)

    def _step(self, delta: int) -> None:
        if self.camera:
            self.camera.seek(self.camera.index + delta)

    def _toggle(self) -> None:
        if self.camera:
            self.camera.toggle()

    def _speed(self) -> None:
        if self.camera:
            self.camera.speed = float(self.speed.currentData())

    def _select_plane(self, enabled: bool) -> None:
        if self.camera:
            self.camera.use_corrected = enabled
