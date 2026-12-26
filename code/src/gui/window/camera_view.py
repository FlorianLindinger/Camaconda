"""What each camera remembers of its image: orientation, ROI, zoom and markers."""

import logging
from functools import partial
from typing import TYPE_CHECKING, Any

from cameras import Camera
from cameras.file_source import FileCamera
from cameras.simulated import BenchmarkCamera
from pyapp.DONT_CHANGE.toolkit.base import ValueWidget
from pyapp.DONT_CHANGE.toolkit.buttons import Button
from pyapp.DONT_CHANGE.toolkit.toolbar import ScrollingRow
from PySide6.QtCore import QObject, QPointF
from PySide6.QtWidgets import QLabel
from src.analysis.processing import ColormapMode, find_peak
from src.gui.image_view import XMarkerItem
from src.gui.panels.alignment import Position
from src.gui.per_camera import mark_per_camera
from src.gui.sidebar.display import START_ZOOM_CHOICES, RoiMode, StartZoom

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow

log = logging.getLogger(__name__)

FULL_IMAGE_TITLE = "Full Image"

ZOOMED_IMAGE_TITLE = "Zoomed Image"  # the image tab's title while zoomed in

IMAGE_VIEW_PREFERENCE = "image_view"  # per camera: ROI, markers and zoom

ALIGNMENT_PREFERENCE = "alignment"  # per camera: target for each image orientation

METRICS_LINES_PREFERENCE = "metrics_lines"  # per camera: max, min and pin lines

IMAGE_SETTINGS_PREFERENCE = "image_settings"  # per camera: orientation, color range

#: set once any camera has its own image settings; until then, the settings of older
#: versions, shared by all cameras, apply to a camera without its own
OWN_IMAGE_SETTINGS_STATE = "camera/own_image_settings"

CAMERA_SETTINGS_PREFERENCE = "settings"  # per camera: object name -> value

OWN_CAMERA_SETTINGS_STATE = "camera/own_settings"  # like OWN_IMAGE_SETTINGS_STATE

START_ZOOM_PREFERENCE = "start_zoom"  # per camera: index in START_ZOOM_CHOICES


def remembers_view(camera: Camera | None) -> bool:
    return camera is not None and not isinstance(camera, (FileCamera, BenchmarkCamera))


class CameraViews(QObject):
    """What each camera remembers of its image: orientation, ROI, zoom and markers."""

    def __init__(self, window: "MainWindow") -> None:
        super().__init__()
        self.window = window
        #: setting -> default, of those saved together for each camera
        self._camera_settings: dict[ValueWidget[Any, Any], object] = {}

    def mark_camera_settings(self) -> None:
        """Show which settings belong to the camera. Call before settings are restored."""
        camera = self.window.camera_controls
        display = self.window.display_controls
        fit = self.window.fit_controls
        advanced = self.window.advanced_controls
        # in the order to restore: a unit or level comes before what depends on it
        self._camera_settings = {
            setting: setting.get()
            for setting in (
                camera.camera_avg_selector,
                camera.two_photon_checkbox,
                camera.auto_exposure_checkbox,
                camera.auto_exposure_level,
                camera.auto_exposure_target,
                *fit.fit_width_fields,
                fit.fit_intensity_unit,
                *(f for fields in fit.fit_intensity_fields.values() for f in fields),
            )
        }
        mark_per_camera(
            *self._camera_settings,
            camera.exposure_selector,
            camera.gain_selector,
            camera.bit_depth_dropdown,
            camera.pixel_size_selector,
            camera.correction_interval_selector,
            camera.max_fps_selector,
            camera.rotation_radio,
            camera.mirror_checkbox,
            camera.zero_level_selector,
            camera.full_scale_selector,
            display.cmap_radio,
            display.cmap_min_selector,
            display.cmap_max_selector,
            display.start_zoom_dropdown,
            advanced.max_power_selector,
            advanced.disable_power_warning_checkbox,
            advanced.disable_power_messages_checkbox,
        )

    def build_start_zoom_banner(self) -> ScrollingRow:
        """Strip above the panels that asks about a camera that starts zoomed in."""
        banner = ScrollingRow()
        banner.setObjectName("start_zoom_banner")
        self._start_zoom_label = QLabel()
        self._start_zoom_label.setStyleSheet("color: #f5a524; font-weight: 700;")
        banner.addWidget(self._start_zoom_label)
        for text, tip, choice, zoom_out in (
            ("Zoom out", "Show the whole image now", None, True),
            ("Keep", "Stay zoomed in; ask again next time", None, False),
            (
                "Always zoom out",
                "Start this camera with the whole image from now on",
                StartZoom.ZOOM_OUT,
                True,
            ),
            (
                "Never warn again",
                "Keep the zoom of this camera without asking from now on",
                StartZoom.KEEP,
                False,
            ),
        ):
            if choice is not None:
                tip += " (change it under Display → Zoomed in at start)"
            answer = partial(self._answer_start_zoom, choice, zoom_out)
            banner.addWidget(Button(answer, text, tooltip=tip))
        banner.row.addStretch()
        banner.hide()
        self.window.main_area_layout.insertWidget(2, banner)
        return banner

    def set_roi_mode(self, mode: int | None) -> None:
        mode = RoiMode(mode if mode is not None else RoiMode.ROI)
        use_roi = mode != RoiMode.FULL
        if self.window.settings.use_roi != use_roi:
            self.window.settings.use_roi = use_roi
            if self.window._ui_built:
                self.window.drawing.invalidate_fit()
        view = self.window.image_view
        if (mode == RoiMode.ZOOMED) != view.zoom_enabled:
            view.set_zoom_enabled(mode == RoiMode.ZOOMED, view.current_roi())
        view.set_roi_visible(
            mode == RoiMode.ROI and self.window.display_controls.show_roi_checkbox.get()
        )
        self.window.display_controls.show_roi_checkbox.setEnabled(mode == RoiMode.ROI)
        self.window.display_controls.roi_same_cmap_checkbox.setEnabled(
            mode != RoiMode.FULL
        )
        self.sync_image_title()
        roi_dock = self.window.docks.get("roi")
        if roi_dock is not None:
            if mode == RoiMode.ROI:
                if roi_dock in self.window.workspace.mode_hidden:
                    self.window.workspace.mode_hidden.discard(roi_dock)
                    roi_dock.show()
            else:
                self.window.workspace.mode_hidden.add(roi_dock)
                roi_dock.hide()
            if all(dock.isHidden() for dock in self.window.docks.values()):
                self.window.docks["full"].show()
        if self.window._ui_built:
            self.window.bars.refresh_bottom_bar()  # the zoom buttons depend on the mode

    def zoomed_in(self) -> bool:
        """Whether the Zoomed mode shows only a part of the image."""
        return self.window.image_view.zoomed_in

    def sync_image_title(self) -> None:
        dock = self.window.docks.get("full")
        title = ZOOMED_IMAGE_TITLE if self.zoomed_in() else FULL_IMAGE_TITLE
        if dock is not None and dock.windowTitle() != title:
            dock.setWindowTitle(title)

    def check_start_zoom(self) -> None:
        """Once per new camera: warn about or undo a zoom its first image starts with."""
        if not self.zoomed_in():
            self.window.start_zoom_banner.hide()
        camera = self.window._camera
        if (
            not self.window._start_zoom_pending
            or self.window._camera_view_pending
            or camera is None
            or self.window._last_status.max_percent
            is None  # no frame of this camera yet
        ):
            return
        self.window._start_zoom_pending = False
        if not self.zoomed_in():
            return
        choice = self._start_zoom_choice(camera)
        if choice == StartZoom.ZOOM_OUT:
            self.window.image_view.reset_zoom()
            self.sync_image_title()
        elif choice == StartZoom.ASK:
            shown = 100 * self.window.image_view.visible_fraction()
            self._start_zoom_label.setText(
                f"Zoomed in: only {shown:.0f} % of the camera image is shown and analyzed."
            )
            self.window.start_zoom_banner.show()

    def _start_zoom_choice(self, camera: Camera) -> StartZoom:
        value = self.window.camera_preferences.get(camera, START_ZOOM_PREFERENCE, 0.0)
        try:
            return StartZoom(int(value or 0))
        except ValueError:
            return StartZoom.ASK

    def set_start_zoom_choice(self, choice: int) -> None:
        if self.window._camera is not None:
            self.window.camera_preferences.set(
                self.window._camera, START_ZOOM_PREFERENCE, choice
            )

    def _answer_start_zoom(self, choice: StartZoom | None, zoom_out: bool) -> None:
        self.window.start_zoom_banner.hide()
        if zoom_out:
            self.window.image_view.reset_zoom()
            self.sync_image_title()
        if choice is not None:
            self.set_start_zoom_choice(choice)
            self.window.display_controls.start_zoom_dropdown.set(
                START_ZOOM_CHOICES[choice]
            )

    def zoom_region(self, factor: float) -> None:
        """Zoom in (``factor`` > 1) or out: the ROI in ROI mode, the view in Zoomed."""
        view = self.window.image_view
        mode = RoiMode(self.window.display_controls.roi_mode_radio.get())
        if mode == RoiMode.ZOOMED:
            view.zoom_by(factor)
        elif mode == RoiMode.ROI:
            bounds = view.img_item.sceneBoundingRect()
            roi = view.current_roi()
            center = roi.center()
            width = min(max(2.0, round(roi.width() / factor)), bounds.width())
            height = min(max(2.0, round(roi.height() / factor)), bounds.height())
            x = min(
                max(bounds.left(), round(center.x() - width / 2)),
                bounds.right() - width,
            )
            y = min(
                max(bounds.top(), round(center.y() - height / 2)),
                bounds.bottom() - height,
            )
            view.set_roi_rect((x, y, width, height))
            view.viewport().update()

    def center_on_peak(self) -> None:
        """Move the ROI (ROI mode) or the zoomed view to the brightest pixel.

        Searched in the whole image: the beam may have left the analyzed region.
        """
        frame = self.window.shared.display_frame.get()
        if frame is None or not self.window._camera_image_shown:
            return
        view = self.window.image_view
        x, y = find_peak(frame, self.window.settings.peak_blur_px)
        peak = QPointF(x + 0.5, y + 0.5)  # the middle of the pixel
        mode = RoiMode(self.window.display_controls.roi_mode_radio.get())
        if mode == RoiMode.ZOOMED:
            view.center_on(peak)
        elif mode == RoiMode.ROI:
            height, width = frame.shape
            roi = view.current_roi()
            left = round(peak.x() - roi.width() / 2)
            top = round(peak.y() - roi.height() / 2)
            view.set_roi_rect(
                (
                    max(0, min(left, width - roi.width())),
                    max(0, min(top, height - roi.height())),
                    roi.width(),
                    roi.height(),
                )
            )
            view.viewport().update()

    def save_camera_view(self) -> None:
        """Remember orientation, colors, ROI, zoom, ... for the connected camera."""
        camera = self.window._camera
        if camera is None or not remembers_view(camera):
            return
        self.window.camera_preferences.set_state(
            camera,
            IMAGE_SETTINGS_PREFERENCE,
            {
                "rotation": self.window.camera_controls.rotation_radio.get(),
                "mirror": self.window.camera_controls.mirror_checkbox.get(),
                "colormap_mode": self.window.display_controls.cmap_radio.get(),
                "colormap_min": self.window.display_controls.cmap_min_selector.get(),
                "colormap_max": self.window.display_controls.cmap_max_selector.get(),
            },
        )
        if not self.window.gui_state.do_not_save_on_next_close:
            self.window.gui_state.setValue(OWN_IMAGE_SETTINGS_STATE, True)
            self.window.gui_state.setValue(OWN_CAMERA_SETTINGS_STATE, True)
        self.window.camera_preferences.set_state(
            camera,
            CAMERA_SETTINGS_PREFERENCE,
            {w.objectName(): w.get() for w in self._camera_settings},
        )
        self.window.camera_preferences.set_state(
            camera,
            METRICS_LINES_PREFERENCE,
            self.window.roi_metrics_plot_widget.get_lines_state(),
        )
        if self.window._camera_view_pending or not self.window._camera_image_shown:
            return  # the view belongs to another image
        self.window.camera_preferences.set_state(
            camera,
            IMAGE_VIEW_PREFERENCE,
            {
                "positions": self.window.image_view.get_saved_state(),
                "zoom": self.window.image_view.get_zoom_state(),
            },
        )

    def load_image_settings(self, camera: Camera) -> None:
        """Orientation and color range of ``camera``, or the defaults if it is new."""
        state = self.window.camera_preferences.get_state(
            camera, IMAGE_SETTINGS_PREFERENCE
        )
        if not state and not self.window.gui_state.value(
            OWN_IMAGE_SETTINGS_STATE, False, type=bool
        ):
            return

        def number(name: str, default: float) -> float:
            value = state.get(name)
            return value if isinstance(value, (int, float)) else default

        before = self.window.settings.rotation_deg
        self.window.camera_controls.rotation_radio.set_and_trigger(
            int(number("rotation", 0))
        )
        self.window.camera_controls.mirror_checkbox.set_and_trigger(
            bool(state.get("mirror"))
        )
        colors = self.window.display_controls
        colors.cmap_min_selector.set(number("colormap_min", 0.0))
        colors.cmap_max_selector.set(number("colormap_max", 100.0))
        colors.cmap_radio.set_and_trigger(
            int(number("colormap_mode", ColormapMode.ABSOLUTE))
        )
        self.window._camera_turned = self.window.settings.rotation_deg != before

    def load_camera_settings(self, camera: Camera) -> None:
        """The other settings of ``camera``, or the defaults if it is new."""
        saved = self.window.camera_preferences.get_state(
            camera, CAMERA_SETTINGS_PREFERENCE
        )
        if not saved and not self.window.gui_state.value(
            OWN_CAMERA_SETTINGS_STATE, False, type=bool
        ):
            return
        average = self.window.camera_controls.camera_avg_selector
        for setting, default in self._camera_settings.items():
            value = saved.get(setting.objectName(), default)
            try:
                if setting is average:
                    # The last frame can be of another camera: the camera thread
                    # checks the memory limit with the next one.
                    average.set(int(str(value)))
                    self.window.settings.camera_average_frames = average.get()
                else:
                    setting.set_and_trigger(value)
            except (TypeError, ValueError) as error:
                log.warning(f"Could not restore {setting.objectName()}: {error}")

    def restore_camera_view(self) -> None:
        """Once a new camera's image is shown: its ROI, markers and zoom."""
        if self.window._camera is None or self.window._last_status.max_percent is None:
            return  # no frame of this camera yet
        if self.window._camera_turned:
            # an image of the former rotation would move the ROI and end the zoom
            info = self.window.acquisition.frame_info
            frame = self.window.shared.display_frame.get()
            if (
                info is None
                or frame is None
                or info.rotation != self.window.settings.rotation_deg
                or info.image_shape[:2] != frame.shape[:2]
            ):
                return
            self.window._camera_turned = False
        self.window._camera_view_pending = False
        view = self.window.camera_preferences.get_state(
            self.window._camera, IMAGE_VIEW_PREFERENCE
        )
        if view:
            self.window.image_view.restore_saved_state(view.get("positions", ""))
            self.window.image_view.restore_zoom_state(str(view.get("zoom", "")))

    def load_start_zoom(self, camera: Camera | None) -> None:
        live = camera is not None and not isinstance(camera, FileCamera)
        dropdown = self.window.display_controls.start_zoom_dropdown
        dropdown.setEnabled(live)
        self.window.start_zoom_banner.hide()
        self.window._start_zoom_pending = False
        if camera is None or not live:
            return
        dropdown.set(START_ZOOM_CHOICES[self._start_zoom_choice(camera)])
        # not again after a reconnection: the zoom is the user's choice by then
        self.window._start_zoom_pending = (
            camera.calibration_key not in self.window._start_zoom_checked
        )
        self.window._start_zoom_checked.add(camera.calibration_key)

    def marker_position(self, marker: XMarkerItem) -> Position:
        """Its center like measured positions: whole numbers at pixel centers.

        y counts up from the image's bottom row.
        """
        center = marker.center_in_image()
        # the scene starts at the image's top left corner, half a pixel before the
        # center of the first pixel, and its y runs down
        height = self.window.image_view.img_item.sceneBoundingRect().height()
        return center.x() - 0.5, height - 0.5 - center.y()

    def orientation_key(self) -> str:
        return f"{self.window.settings.rotation_deg}_{self.window.settings.mirror}"

    def load_alignment_target(self) -> Position | None:
        camera = self.window._camera
        if camera is None or not remembers_view(camera):
            return None
        saved = self.window.camera_preferences.get_state(camera, ALIGNMENT_PREFERENCE)
        try:
            x, y = map(float, str(saved[self.orientation_key()]).split())
        except (KeyError, ValueError):
            return None
        return x, y

    def save_alignment_target(self, target: Position) -> None:
        camera = self.window._camera
        if camera is None or not remembers_view(camera):
            return
        saved = self.window.camera_preferences.get_state(camera, ALIGNMENT_PREFERENCE)
        saved[self.orientation_key()] = f"{target[0]} {target[1]}"
        self.window.camera_preferences.set_state(camera, ALIGNMENT_PREFERENCE, saved)
