"""The M² tab: beam quality from widths captured along the beam."""

import logging
import time
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from pyapp.DONT_CHANGE.toolkit.buttons import Button
from pyapp.DONT_CHANGE.toolkit.choices import Checkbox
from pyapp.DONT_CHANGE.toolkit.live_label import LiveLabel
from pyapp.DONT_CHANGE.toolkit.log import PROBLEM
from pyapp.DONT_CHANGE.toolkit.number_fields import FloatSelector, IntSelector
from pyapp.DONT_CHANGE.toolkit.toolbar import ScrollingRow
from PySide6.QtCore import Qt, QTimer, Slot
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QFileDialog,
    QMessageBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from src.analysis import m2
from src.analysis.second_moments import second_moment_widths
from src.core.acquisition import AcquisitionLoop
from src.core.capture_requests import FrameCapture, FrameCaptureResult
from src.core.session import captures_folder
from src.core.state import Settings
from src.gui.panels.empty_hint import EmptyHint
from src.gui.panels.live_plot import LivePlot

log = logging.getLogger(__name__)


class M2Panel(QWidget):
    """M² caustic measurement: enter the position, capture, repeat, read off M².

    Each capture averages ``Frames`` new frames (background-subtracted and oriented like
    the image) and takes the ISO 11146 D4σ diameters inside the ROI; the TIFF of a point
    holds exactly the averaged frames. Points and fit are saved after every change in
    ``captures/m2/<session>/``.
    """

    COLUMNS = ("Position [mm]", "D4σ 1", "D4σ 2", "Angle [°]", "Image", "Notes")
    NOTES_COLUMN = 5
    COLORS = ("#d627cf", "#17becf")
    #: the fitted curves continue this fraction of the measured range on both sides
    CURVE_MARGIN = 0.15
    #: a point whose raw peak inside the ROI reaches this is refused (clipped widths)
    SATURATION_PERCENT = 99.0
    CAPTURE_TIMEOUT_S = 10.0  # plus twice the expected averaging time

    def __init__(self, settings: Settings, acquisition: AcquisitionLoop) -> None:
        super().__init__()
        self._settings = settings
        self._acquisition = acquisition
        self.points: list[m2.M2Point] = []
        self.fits: dict[str, m2.CausticFit | None] = dict.fromkeys(m2.IMAGE_AXES)
        self.beam_angle_deg: float | None = None  # common axis angle in beam-axes mode
        self._session_dir: Path | None = None
        self._session_name = "m2.csv"
        self._imported = False
        self._pending: FrameCapture | None = None  # being collected
        self._pending_context: _CaptureContext | None = None
        self._capture_deadline = 0.0
        self._watchdog = QTimer(self, interval=100)
        self._watchdog.timeout.connect(self._check_capture)
        acquisition.signals.frame_capture_finished.connect(self.on_capture_finished)

        self.position_selector = FloatSelector(
            None, start_value=0.0, min_float=-1e5, max_float=1e5, step=0.1, decimals=3,
            label="Position [mm]",
        )  # fmt: skip
        self.position_selector.setObjectName("m2_position_mm")
        self.position_selector.setToolTip(
            "Position of the camera along the beam. Enter captures a point."
        )
        self.position_selector.widget.lineEdit().returnPressed.connect(self.capture)
        self.step_selector = FloatSelector(
            None, start_value=0.0, min_float=-1e4, max_float=1e4, step=0.1, decimals=3,
            label="Step [mm]",
        )  # fmt: skip
        self.step_selector.setObjectName("m2_step_mm")
        self.step_selector.setToolTip(
            "Added to the position after each capture (0 = keep the position)"
        )
        self.wavelength_selector = FloatSelector(
            None, start_value=1030.0, min_float=1.0, max_float=1e6, step=1,
            decimals=1, label="Wavelength [nm]",
        )  # fmt: skip
        self.wavelength_selector.setObjectName("m2_wavelength_nm")
        # set after construction: the start value would refit before the table exists
        self.wavelength_selector.trigger_function = self._refit
        self.frames_selector = IntSelector(
            start_value=10, min_int=1, max_int=1000, label="Frames"
        )
        self.frames_selector.setObjectName("m2_average_frames")
        self.frames_selector.setToolTip(
            "Frames averaged for each point (also what the saved image holds)"
        )
        self.save_image_checkbox = Checkbox(label="Save image", start_value=True)
        self.save_image_checkbox.setObjectName("m2_save_image")
        self.save_image_checkbox.setToolTip(
            "Save a TIFF (color, raw and raw minus background) of the averaged frames"
        )
        self.beam_axes_checkbox = Checkbox(self._refit, "Beam axes", start_value=False)
        self.beam_axes_checkbox.setObjectName("m2_beam_axes")
        self.beam_axes_checkbox.setToolTip(
            "For tilted elliptical beams: measure along the beam's own principal axes "
            "(one common angle for all points) instead of horizontal/vertical"
        )
        self.capture_button = Button(self.capture, "Capture Point")
        self.capture_button.setToolTip(
            "Measure the D4σ diameters at the entered position (inside the ROI if used). "
            "Wait until the button is free again before moving the camera."
        )
        self.remove_button = Button(self.remove_selected, "Remove Selected")
        self.remove_button.setToolTip(
            "Delete the selected points from this measurement and recalculate the fit."
        )
        self.wavelength_selector.setToolTip(
            "Laser wavelength in vacuum, in nm. Changing it recalculates and saves M²."
        )
        self.save_as_button = Button(self.save_as, "Save As…")
        self.save_as_button.setToolTip(
            "Save the points, fit and plot as a new session and continue editing that copy."
        )
        self.calibrate_button = Button(self.apply_calibration, "Apply pixel size…")
        self.calibrate_button.setToolTip(
            "Apply the current pixel size only to points without a saved calibration."
        )
        self.clear_button = Button(self.clear, "New Measurement")
        self.clear_button.setToolTip("Forget all points and start a new session folder")
        self.open_button = Button(self.open_session, "Open…")
        self.open_button.setToolTip(
            "Continue a saved measurement. Edits update the selected CSV, fit and plot."
        )

        self.results_label = LiveLabel()
        self.results_label.setWordWrap(True)
        self.results_label.setFont(QFont("Consolas", 8))
        self.results_label.setToolTip(
            "ISO 11146 hyperbola fit of the D4σ diameters: d0 = waist diameter, "
            "z0 = waist position, zR = Rayleigh length, Θ = full divergence angle, "
            "≤zR/≥2zR = points near the waist / in the far field. "
            f"ISO asks for at least {m2.ISO_MIN_POINTS} points, about half within one "
            "zR of the waist and half beyond 2 zR."
        )
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setToolTip("Double-click a position to correct it")
        self.table.itemChanged.connect(self._on_item_changed)
        self.plot = LivePlot(x_label="Position [mm]", y_label="D4σ diameter")
        self._legend = self.plot.addLegend(offset=(5, 5))
        self.residual_plot = LivePlot(x_label="Position [mm]", y_label="Fit residual")
        self.residual_plot.setXLink(self.plot)
        for plot in (self.plot, self.residual_plot):  # same width: z axes line up
            plot.getAxis("left").setWidth(56)
        self.residual_plot.addLine(y=0, pen=pg.mkPen("#888888", width=1))
        self._markers: list[pg.PlotDataItem] = []
        self._residuals: list[pg.PlotDataItem] = []
        self._curves: list[pg.PlotDataItem] = []
        self._zr_regions: list[pg.LinearRegionItem] = []
        self._waists: list[pg.PlotDataItem] = []
        for symbol, color in zip(("o", "t"), self.COLORS, strict=True):
            style = {"pen": None, "symbol": symbol, "symbolSize": 8,
                     "symbolPen": None, "symbolBrush": color}  # fmt: skip
            self._markers.append(self.plot.plot([], [], **style))
            self._residuals.append(self.residual_plot.plot([], [], **style))
            self._curves.append(self.plot.plot([], [], pen=pg.mkPen(color, width=1.5)))
            region = pg.LinearRegionItem(
                movable=False, brush=pg.mkBrush(QColor(color).red(),
                QColor(color).green(), QColor(color).blue(), 28),
                pen=pg.mkPen(None),
            )  # fmt: skip
            region.setZValue(-10)
            region.setToolTip("Waist ± Rayleigh length of this axis")
            region.hide()
            self.plot.addItem(region)
            self._zr_regions.append(region)
            waist = self.plot.plot(
                [], [], pen=None, symbol="star", symbolSize=14,
                symbolPen=pg.mkPen("k", width=0.5), symbolBrush=color,
            )  # fmt: skip
            self._waists.append(waist)
        self.plots = QSplitter(Qt.Orientation.Vertical)
        self.plots.setObjectName("m2_plot_splitter")
        self.plots.setMinimumSize(120, 150)  # also the size of the saved m2_plot.png
        self.plots.addWidget(self.plot)
        self.plots.addWidget(self.residual_plot)
        self.plots.setStretchFactor(0, 3)
        self.plots.setStretchFactor(1, 1)

        controls = ScrollingRow()  # one row saves height
        for widget in (
            self.position_selector, self.step_selector, self.capture_button,
            self.wavelength_selector, self.frames_selector, self.save_image_checkbox,
            self.beam_axes_checkbox, self.remove_button, self.clear_button,
            self.open_button, self.save_as_button, self.calibrate_button,
        ):  # fmt: skip
            needed = widget in (self.position_selector, self.capture_button)
            controls.addWidget(widget, optional=not needed)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setObjectName("m2_splitter")
        splitter.addWidget(self.table)
        splitter.addWidget(self.plots)
        splitter.setStretchFactor(1, 2)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(controls)
        layout.addWidget(self.results_label)
        layout.addWidget(splitter, 1)
        self._results_area = splitter
        self.hint = EmptyHint(
            "Move the camera along the beam and capture its size at each position.\n"
            "Start above: type the first Position, then press Capture Point."
        )
        layout.addWidget(self.hint, 1)
        self._refresh()

    @property
    def capturing(self) -> bool:
        return self._pending is not None

    def capture(self) -> None:
        """Start averaging frames for a point at the entered position."""
        if self.capturing or not self.capture_button.isEnabled():
            return
        if not self._acquisition.camera.connected:
            log.log(PROBLEM, "Connect a camera first")
            return
        settings = self._settings
        orientation = (settings.rotation_deg % 360, settings.mirror)
        if self.points and any(
            (p.rotation_deg, p.mirror) != orientation for p in self.points
        ):
            log.log(
                PROBLEM,
                "M² point not taken: rotation/mirror changed since the first "
                "point (horizontal/vertical would swap). Change it back or start a new "
                "measurement.",
            )
            return
        z = self.position_selector.get()
        same = self._point_number_at(z)
        if same and not self._confirm(
            "Same position",
            f"Point {same} is already at {z:g} mm. Did you move the camera?\n\n"
            "Capture anyway (a repeated measurement)?",
        ):
            return
        if self._session_dir is None:
            try:
                self._session_dir = _new_m2_folder()
            except OSError as error:
                log.log(PROBLEM, f"Could not create the M² measurement folder: {error}")
                return
        path = (
            self._session_dir / f"z_{z:+.3f}mm"
            if self.save_image_checkbox.get()
            else None
        )
        frames = self.frames_selector.get()
        camera = self._acquisition.camera.camera
        self._pending_context = _CaptureContext(
            z,
            settings.roi_rect if settings.use_roi else None,
            settings.pixel_size_um,
            *orientation,
            exposure=settings.exposure,
            exposure_unit=getattr(camera, "exposure_unit", None) or "",
            gain=settings.gain,
            gain_unit=getattr(camera, "gain_unit", None) or "",
        )
        self._pending = self._acquisition.request_frame_capture(frames, path)
        fps = self._acquisition.fps or 1.0
        self._capture_deadline = (
            time.monotonic() + self.CAPTURE_TIMEOUT_S + 2 * frames / fps
        )
        self.capture_button.start_running_appearance("Capturing...")
        self._watchdog.start()

    def cancel_capture(self, reason: str = "") -> None:
        if self._pending is None:
            return
        self._acquisition.cancel_frame_capture()
        self._end_capture()
        if reason:
            log.log(PROBLEM, f"M² capture cancelled: {reason}")

    def remove_selected(self) -> None:
        rows = {index.row() for index in self.table.selectionModel().selectedRows()}
        if not rows:
            return
        self.points = [p for i, p in enumerate(self.points) if i not in rows]
        self._refresh(save=True)

    def clear(self) -> None:
        """Forget all points; the next capture starts a new session folder."""
        if self.points and not self._confirm(
            "New M² measurement",
            f"Forget the {len(self.points)} points shown? "
            "They stay saved in the session folder.",
        ):
            return
        self.cancel_capture()
        self.points = []
        self._session_dir = None
        self._session_name = "m2.csv"
        self._imported = False
        self._refresh()

    def open_session(self, path: str | Path | None = None) -> None:
        """Load a saved ``m2.csv``; new points are added to that session."""
        if path is None:
            if self.points and not self._confirm(
                "Open M² measurement", "Replace the points shown?"
            ):
                return
            start = captures_folder() / "m2"
            path, _ = QFileDialog.getOpenFileName(
                self, "Open M² measurement", str(start), "M² points (*.csv)"
            )
            if not path:
                return
        path = Path(path)
        try:
            points, wavelength = m2.load_csv(path)
            beam_axes = m2.saved_beam_axes(path)
        except (OSError, ValueError, KeyError) as error:
            log.log(PROBLEM, f"Could not open {path}: {error}")
            return
        self.cancel_capture()
        self.points = sorted(points, key=lambda p: p.z_mm)
        self._session_dir = path.parent
        self._session_name = path.name
        self._imported = True
        if beam_axes is not None:
            self.beam_axes_checkbox.set(beam_axes)
        if wavelength is not None:
            self.wavelength_selector.set(wavelength)
        self._refresh()

    def save_as(self) -> None:
        """Continue editing a separate copy of the current measurement."""
        name, _ = QFileDialog.getSaveFileName(
            self,
            "Save M² measurement as",
            str((self._session_dir or captures_folder()) / "m2_copy.csv"),
            "M² points (*.csv)",
        )
        if not name:
            return
        path = Path(name)
        if path.suffix.lower() != ".csv":
            path = path.with_name(path.name + ".csv")
            if path.exists() and not self._confirm(
                "Replace measurement", f"Replace {path.name}?"
            ):
                return
        if any(
            path.with_name(path.stem + suffix).exists()
            for suffix in ("_fit.csv", "_plot.png")
        ) and not self._confirm(
            "Replace companion files",
            f"Replace the existing fit or plot for {path.name}?",
        ):
            return
        if self._save(path):
            self._session_dir = path.parent
            self._session_name = path.name

    def apply_calibration(self) -> None:
        """Fill only missing scales after confirming the proposed calibration."""
        pitch = self._settings.pixel_size_um
        if not pitch:
            log.log(PROBLEM, "Set a pixel size in the camera sidebar first.")
            return
        camera = self._acquisition.camera.camera
        source = camera.description if camera else "current camera settings"
        if self._confirm(
            "Apply pixel size",
            f"Use {pitch:g} µm/px from {source} for all uncalibrated points?",
        ):
            self.points = [
                p if p.pixel_size_um else replace(p, pixel_size_um=pitch)
                for p in self.points
            ]
            self._refresh(save=True)

    def refresh(self) -> None:
        """Redraw, e.g. after the pixel size changed."""
        self._refresh(save=bool(self.points) and not self._imported)

    @Slot(object)
    def on_capture_finished(self, result: FrameCaptureResult) -> None:
        if result.request is not self._pending:
            return  # cancelled or from an older capture
        context = self._pending_context
        self._end_capture()
        if context is None or result.frame is None or result.raw_peak is None:
            log.log(PROBLEM, f"M² point not taken: {result.error}")
            return
        crop = _roi_crop(result.frame, context.roi)
        peak = _roi_crop(result.raw_peak, context.roi)
        moments = (
            second_moment_widths(crop)
            if crop is not None and np.isfinite(crop).all()
            else None
        )
        if (
            crop is None
            or peak is None
            or moments is None
            or not (moments.d_x > 0 and moments.d_y > 0)
        ):
            log.log(PROBLEM, "M² point not taken: no beam found in the ROI")
            return
        peak_percent = float(result.scale.to_percent(float(np.max(peak))))
        if peak_percent >= self.SATURATION_PERCENT:
            log.log(
                PROBLEM,
                f"M² point not taken: saturated ({peak_percent:.1f} % in the "
                "ROI). Reduce exposure or incident light.",
            )
            return
        z = context.z
        notes = m2.aperture_notes(moments, crop.shape)
        if not result.background_subtracted:
            notes.append("no background subtracted")
        same = self._point_number_at(z)
        if same:
            notes.append(f"same z as point {same}")
        if result.error:
            notes.append(result.error)
        point = m2.M2Point(
            z,
            moments.d_x,
            moments.d_y,
            context.pixel_size_um or self._settings.pixel_size_um,
            result.path.name if result.path is not None else "",
            context.rotation_deg,
            context.mirror,
            "; ".join(notes),
            d_major_px=moments.d_major,
            d_minor_px=moments.d_minor,
            angle_deg=float(np.rad2deg(moments.angle_rad)),
            exposure=context.exposure
            if result.controls is None
            else result.controls.get("exposure"),
            exposure_unit=context.exposure_unit,
            gain=context.gain
            if result.controls is None
            else result.controls.get("gain"),
            gain_unit=context.gain_unit,
            roi=" ".join(map(str, context.roi)) if context.roi else "",
            background_subtracted=result.background_subtracted,
            raw_peak_percent=peak_percent,
        )
        if notes:
            log.warning(f"M² point at {z:g} mm: {point.notes}")
        self.points.append(point)
        self.points.sort(key=lambda p: p.z_mm)
        step = self.step_selector.get()
        if step and self.position_selector.get() == z:
            self.position_selector.set(z + step)
        self._refresh(save=True)

    # --- capturing ---

    def _check_capture(self) -> None:
        if not self._acquisition.camera.connected:
            self.cancel_capture("the camera disconnected")
        elif time.monotonic() > self._capture_deadline:
            self.cancel_capture("not enough camera frames")

    def _end_capture(self) -> None:
        self._pending = None
        self._pending_context = None
        self._watchdog.stop()
        self.capture_button.stop_running_appearance()

    def _point_number_at(self, z: float) -> int | None:
        """Table row number (from 1) of a point at ``z``, None if there is none."""
        return next(
            (row for row, p in enumerate(self.points, 1) if abs(p.z_mm - z) < 1e-9),
            None,
        )

    def _confirm(self, title: str, text: str) -> bool:
        answer = QMessageBox.question(self, title, text)
        return answer == QMessageBox.StandardButton.Yes

    # --- results ---

    def _refit(self, *_):
        self._refresh(save=bool(self.points))

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if item.column() != 0 or item.row() >= len(self.points):
            return
        try:
            z = float(item.text().replace(",", "."))
        except ValueError:
            z = None
        if z is None or not np.isfinite(z):
            self._refresh()
            return
        self.points[item.row()] = replace(self.points[item.row()], z_mm=z)
        self.points.sort(key=lambda p: p.z_mm)
        self._refresh(save=True)

    def _refresh(self, save: bool = False) -> None:
        pixel_size = self._settings.pixel_size_um
        if pixel_size and not self._imported:  # points captured in this session
            self.points = [
                p if p.pixel_size_um else replace(p, pixel_size_um=pixel_size)
                for p in self.points
            ]
        points = self.points
        self.hint.setVisible(not points)
        for widget in (self.results_label, self._results_area):
            widget.setVisible(bool(points))
        in_um = bool(points) and all(p.pixel_size_um for p in points)
        unit = "µm" if in_um else "px"
        z = np.array([p.z_mm for p in points], dtype=np.float64)
        axes, widths_px = self._axis_widths()
        scale = np.array(
            [p.pixel_size_um if in_um else 1.0 for p in points], dtype=np.float64
        )
        diameters = {axis: w * scale for axis, w in zip(axes, widths_px, strict=True)}
        wavelength = self.wavelength_selector.get()
        self.fits = {
            axis: m2.fit_caustic(z, d, wavelength) if in_um else None
            for axis, d in diameters.items()
        }
        self._fill_table(z, diameters, axes, unit)
        self._draw_plot(z, diameters, axes, unit)
        self.results_label.setText(self._results(z, diameters, in_um, wavelength))
        self.calibrate_button.setEnabled(any(not p.pixel_size_um for p in points))
        if save and self._session_dir is not None:
            self._save(self._session_dir / self._session_name)

    def _save(self, path: Path) -> bool:
        try:
            m2.save_csv(
                path,
                self.points,
                self.fits,
                self.wavelength_selector.get(),
                beam_axes=self.beam_axes_checkbox.get(),
            )
        except OSError as error:
            log.error(f"Could not save the M² data: {error}")
            return False
        plot = path.with_name(path.stem + "_plot.png")
        if not self.plots.grab().save(str(plot)):
            log.error(f"Saved {path.name} but could not save the plot to {plot}")
        return True

    def _axis_widths(self) -> tuple[tuple[str, str], list[np.ndarray]]:
        """Axis names and D4σ [px] per point along them (image or beam axes)."""
        points = self.points
        self.beam_angle_deg = (
            m2.beam_axis_angle(points) if self.beam_axes_checkbox.get() else None
        )
        angle = self.beam_angle_deg
        if angle is None:
            return m2.IMAGE_AXES, [
                np.array([p.d_x_px for p in points], dtype=np.float64),
                np.array([p.d_y_px for p in points], dtype=np.float64),
            ]
        pairs = np.array([m2.diameters_along(p, angle) for p in points]).reshape(-1, 2)
        names = (f"Axis {angle:.1f}°", f"Axis {(angle + 90 + 90) % 180 - 90:.1f}°")
        return names, [pairs[:, 0], pairs[:, 1]]

    def _fill_table(
        self,
        z: np.ndarray,
        diameters: dict[str, np.ndarray],
        axes: tuple[str, str],
        unit: str,
    ) -> None:
        self.table.blockSignals(True)
        self.table.setHorizontalHeaderLabels(
            ("Position [mm]", *(f"D4σ {name}" for name in axes), *self.COLUMNS[3:])
        )
        self.table.setRowCount(len(self.points))
        for row, p in enumerate(self.points):
            angle = "" if p.angle_deg is None else f"{p.angle_deg:.1f}"
            for column, text in enumerate(
                (
                    f"{z[row]:g}",
                    *(f"{diameters[axis][row]:.4g} {unit}" for axis in axes),
                    angle,
                    p.image,
                    p.notes,
                )
            ):
                item = QTableWidgetItem(text)
                if column:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if column == self.NOTES_COLUMN:
                    item.setToolTip(text)
                self.table.setItem(row, column, item)
        self.table.resizeColumnsToContents()
        self.table.blockSignals(False)

    def _draw_plot(
        self,
        z: np.ndarray,
        diameters: dict[str, np.ndarray],
        axes: tuple[str, str],
        unit: str,
    ) -> None:
        self.plot.setLabel("left", f"D4σ diameter [{unit}]")
        self.residual_plot.setLabel("left", f"Residual [{unit}]")
        self._legend.clear()
        span = np.empty(0)
        if z.size:
            low, high = float(z.min()), float(z.max())
            margin = self.CURVE_MARGIN * max(high - low, 1e-3)
            span = np.linspace(low - margin, high + margin, 300)
        for index, axis in enumerate(axes):
            d, fit = diameters[axis], self.fits[axis]
            self._markers[index].setData(z, d)
            self._legend.addItem(self._markers[index], axis)
            region, waist = self._zr_regions[index], self._waists[index]
            if fit is None or not span.size:
                self._curves[index].setData([], [])
                self._residuals[index].setData([], [])
                waist.setData([], [])
                region.hide()
                continue
            self._curves[index].setData(span, fit.diameter_um(span))
            self._residuals[index].setData(z, d - fit.diameter_um(z))
            z0, z_r = fit.waist_position_mm, fit.rayleigh_length_mm
            waist.setData([z0], [fit.waist_diameter_um])
            waist.setToolTip(
                f"{axis} waist: d0 = {fit.waist_diameter_um:.4g} µm at z0 = {z0:.4g} mm"
            )
            region.setRegion((z0 - z_r, z0 + z_r))
            region.show()

    def _results(
        self,
        z: np.ndarray,
        diameters: dict[str, np.ndarray],
        in_um: bool,
        wavelength: float,
    ) -> str:
        points = self.points
        if not points:
            return ""  # the hint is shown
        if not in_um:
            return "Set the camera pixel size, then choose Apply pixel size to calibrate missing points."
        if self.beam_axes_checkbox.get() and self.beam_angle_deg is None:
            if any(p.angle_deg is None for p in points):
                return (
                    "Beam axes need the principal axes of every point (points from "
                    "older files have none). Showing horizontal/vertical.\n"
                    + m2.results_text(self.fits, z, len(points), diameters)
                )
            prefix = "The beam is round: horizontal/vertical shown.\n"
        elif self.beam_angle_deg is not None:
            prefix = f"Beam axes at {self.beam_angle_deg:.1f}° (counter-clockwise).\n"
            twist = m2.axis_twist_deg(points, self.beam_angle_deg)
            if twist > m2.AXIS_TWIST_WARNING_DEG:
                prefix += (
                    f"The axes turn by up to {twist:.0f}° along z (general "
                    "astigmatism?): one common angle is only approximate.\n"
                )
        else:
            prefix = ""
        notes = m2.outlier_notes(self.fits, z, diameters, wavelength)
        return "\n".join(
            [prefix + m2.results_text(self.fits, z, len(points), diameters), *notes]
        )


# --- Private helpers ---


@dataclass(frozen=True)
class _CaptureContext:
    """Settings when an M² capture started (they may change while it runs)."""

    z: float
    roi: tuple[int, int, int, int] | None
    pixel_size_um: float | None
    rotation_deg: int
    mirror: bool
    exposure: float | None = None
    exposure_unit: str = ""
    gain: float | None = None
    gain_unit: str = ""


def _roi_crop(
    frame: np.ndarray, rect: tuple[int, int, int, int] | None
) -> np.ndarray | None:
    """``frame`` inside the ROI rectangle (x, y, w, h), all of it for ``None``."""
    if rect is None:
        return frame
    x, y, w, h = rect
    height, width = frame.shape[:2]
    x1, y1, x2, y2 = max(0, x), max(0, y), min(width, x + w), min(height, y + h)
    return frame[y1:y2, x1:x2] if x2 > x1 and y2 > y1 else None


def _new_m2_folder() -> Path:
    root = captures_folder() / "m2"
    root.mkdir(parents=True, exist_ok=True)
    name = f"m2_{datetime.now():%Y-%m-%d_%H-%M-%S}"
    folder = root / name
    number = 2
    while True:
        try:
            folder.mkdir()
            return folder
        except FileExistsError:
            folder = root / f"{name}_{number}"
            number += 1
