"""Sidebar "Camera" section: source, exposure, background and signal scale."""

from __future__ import annotations  # MainWindow only in annotations: see TYPE_CHECKING

from typing import TYPE_CHECKING

from pyapp.DONT_CHANGE.toolkit.buttons import Button
from pyapp.DONT_CHANGE.toolkit.choices import (
    Checkbox,
    Dropdown,
    RadioButtons,
    SourceDropdown,
)
from pyapp.DONT_CHANGE.toolkit.number_fields import FloatSelector, IntSelector
from pyapp.DONT_CHANGE.toolkit.sidebar import CollapsibleSection

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow


class CameraControls:
    """Camera choice and settings; changes go to ``window``'s handlers."""

    def __init__(self, window: MainWindow) -> None:
        s = window.settings
        self.source_dropdown = SourceDropdown(
            window.camera_manager.source_entries,
            on_change=window.camera_manager.on_source_selected,
            empty_text="No camera selected",
            describe=window.camera_manager.source_text,
        )
        self.source_dropdown.on_open = window.camera_manager.search_network_cameras
        self.source_dropdown.setObjectName("camera_source")  # for its copies
        self.source_dropdown.restore_closed_state = False
        self.source_dropdown.setToolTip(
            "Camera to use. The type is detected from the device; "
            "a COM port is a FLIR Boson's control port."
        )
        self.correction_interval_selector = FloatSelector(
            lambda value: window.camera_manager.set_camera_limit(
                "run_self_correction_every_s", value
            ),
            start_value=0,
            min_float=0,
            max_float=1e7,
            decimals=1,
            label="Self-correction [s]",
            restore_closed_state=False,
        )
        self.correction_interval_selector.setToolTip(
            "Run the camera's flat-field (self) correction every this many seconds; "
            "0 disables scheduled correction."
        )
        self.correction_interval_selector.hide()
        self.pixel_size_selector = FloatSelector(
            window.camera_manager.on_pixel_size_change, start_value=0.0, min_float=0.0,
            max_float=1000.0, step=0.1, decimals=2, label="Pixel size [µm]",
            select_all_on_focus=True,
        )  # fmt: skip
        self.pixel_size_selector.setObjectName("pixel_size")  # for its copies
        self.pixel_size_selector.widget.setSpecialValueText("Unset")
        self.pixel_size_selector.setEnabled(False)
        self.pixel_size_selector.restore_closed_state = False  # remembered per camera
        self.pixel_size_selector.setToolTip(
            "Connect a camera or open a TIFF in Offline to set its pixel pitch. "
            "Enter 0 to unset it."
        )
        self.exposure_selector = FloatSelector(
            window.camera_manager.on_exposure_change, start_value=0.0,
            min_float=-1e6, max_float=1e7, step=1, decimals=2, label="Camera exposure",
            label_pos="top", significant_digits=3,
        )  # fmt: skip
        self.exposure_selector.setEnabled(False)
        self.exposure_selector.restore_closed_state = False  # remembered per camera
        self.exposure_selector.setObjectName("camera_exposure")  # for its copies
        self.exposure_selector.setToolTip(
            "Connect a camera whose driver supports exposure control to edit this value. "
            "Exposure is shown in time units when the driver reports an exposure time. "
            "A typed value is applied with Enter or when leaving the field; the slider (logarithmic, over "
            "the camera's range) and the arrow keys apply at once."
        )
        self.gain_selector = FloatSelector(
            lambda v: window.camera_manager.on_camera_control("gain", v), start_value=1.0,
            min_float=-100.0, max_float=1000.0, step=0.5, decimals=6, label="Camera gain",
            label_pos="top", significant_digits=3,
        )  # fmt: skip
        self.gain_selector.setEnabled(False)
        self.gain_selector.restore_closed_state = False  # remembered per camera
        self.gain_selector.setObjectName("camera_gain")  # for its copies
        self.gain_selector.setToolTip(
            "Connect a camera whose driver supports gain control to edit this value. "
            "Shown in the camera's own unit."
        )
        # sliders over the camera's range (shown once a camera tells its limits)
        for selector in (self.exposure_selector, self.gain_selector):
            selector.add_slider()
            selector.add_step_buttons()
        self.rotation_radio = RadioButtons(
            on_change=lambda v: setattr(s, "rotation_deg", 90 * (v or 0)),
            button_labels=["0°", "90°", "180°", "270°"],
            columns=4,
            start_value=0,
            label="Rotate",
            label_pos="top",
        )
        self.rotation_radio.setObjectName("rotation")
        self.rotation_radio.setToolTip("Rotate the image (counter-clockwise).")
        self.mirror_checkbox = Checkbox(lambda v: setattr(s, "mirror", v), "Mirror")
        self.mirror_checkbox.setObjectName("mirror")
        self.mirror_checkbox.setToolTip("Mirror the image left-right.")
        self.max_fps_selector = IntSelector(
            window.camera_manager.on_max_fps_change,
            label="Max framerate",
            start_value=s.camera_max_fps,
            min_int=0,
            max_int=10000,
            restore_closed_state=False,
        )
        self.max_fps_selector.setEnabled(False)
        self.max_fps_selector.setObjectName("camera_max_fps")
        self.max_fps_selector.widget.setSpecialValueText("Unlimited")
        self.max_fps_selector.setToolTip(
            "Connect a live camera to limit how many frames per second Camaconda reads. "
            "Enter 0 for unlimited. Exposure and hardware rate stay "
            "unchanged. Measurements, recordings and power warnings sample fewer frames."
        )
        self.camera_avg_selector = IntSelector(
            lambda v: window.camera_manager.set_average("camera_average_frames", v),
            label="Average frames", start_value=1, min_int=1, max_int=1000,
        )  # fmt: skip
        self.camera_avg_selector.setObjectName("camera_average_frames")
        self.camera_avg_selector.setToolTip(
            "Moving average for the image, measurements and saves. "
            "The power bar and warning use the current full camera frame."
        )
        self.connect_button = Button(
            window.camera_manager.toggle_connection, "Disconnect"
        )
        self.connect_button.setToolTip(
            "Stop using the camera (it is released for other programs) or connect again"
        )
        self.bit_depth_dropdown = Dropdown(
            on_change=window.camera_manager.on_bit_depth_selected,
            label="Bit depth",
            restore_closed_state=False,  # its choices come from the camera
        )
        self.bit_depth_dropdown.setObjectName("bit_depth")
        self.bit_depth_dropdown.setToolTip(
            "Bits per pixel the camera sends. More bits resolve weak signals more finely; "
            "8 bit needs less data per frame, which can be faster. Changing this "
            "reconnects the camera and needs a new background."
        )
        self.bit_depth_dropdown.hide()  # until a camera offers a choice
        self.two_photon_checkbox = Checkbox(
            window.drawing.on_two_photon_change, "Two-photon correction (square root)"
        )
        self.two_photon_checkbox.setObjectName("two_photon_correction")
        self.two_photon_checkbox.setToolTip(
            "Use for an unsaturated camera power proportional to excitation squared. "
            "The power bar and raw recordings still use camera data."
        )
        self._build_auto_exposure(window)
        self._build_background(window)
        self._build_power_scale(window)

    def section(self) -> CollapsibleSection:
        return CollapsibleSection(
            "Camera",
            self.source_dropdown,
            self.connect_button,
            self.exposure_selector,
            self.gain_selector,
            self.bit_depth_dropdown,
            self.pixel_size_selector,
            self.correction_interval_selector,
            self.max_fps_selector,
            self.camera_avg_selector,
            CollapsibleSection(
                "Auto exposure",
                self.auto_exposure_checkbox,
                self.auto_exposure_level,
                self.auto_exposure_target,
            ),
            tooltip="A small camera symbol, here and in the other sections, marks "
            "settings that are saved for each camera.",
            expanded=False,  # Important shows the daily ones
        )

    def background_section(self) -> CollapsibleSection:
        return CollapsibleSection(
            "Background",
            self.take_bg_button,
            self.bg_seconds_selector,
            self.bg_checkbox,
        )

    def calibration_section(self) -> CollapsibleSection:
        section = CollapsibleSection(
            "Camera power scale",
            self.zero_level_selector,
            self.full_scale_selector,
            self.power_scale_default_button,
            self.open_camera_folder_button,
            expanded=False,
        )

        section.setObjectName("section_Camera power scale")  # saved layout key
        return section

    def _build_auto_exposure(self, window: MainWindow) -> None:
        self.auto_exposure_checkbox = Checkbox(
            lambda _v: window.status_reports.sync_power_level(),
            "Auto-lower exposure when too bright",
            start_value=False,
        )
        self.auto_exposure_checkbox.setObjectName("auto_lower_exposure")
        self.auto_exposure_checkbox.setToolTip(
            "When the brightest pixel reaches the black arrow on the power bar, shorten "
            "the camera exposure so the peak drops to the target. A message says each "
            "time it happens. Only for cameras with an exposure control."
        )
        self.auto_exposure_level = FloatSelector(
            lambda _v: window.status_reports.sync_power_level(), start_value=90.0, min_float=1.1,
            max_float=100.0, step=1, decimals=1, label="Lower above [%]",
        )  # fmt: skip
        self.auto_exposure_level.setObjectName("auto_lower_exposure_above")
        self.auto_exposure_level.setToolTip("Black arrow on the power bar (drag it)")
        self.auto_exposure_target = FloatSelector(
            None, start_value=70.0, min_float=1.0, max_float=99.0, step=1, decimals=1,
            label="Lower to [%]",
        )  # fmt: skip
        self.auto_exposure_target.setObjectName("auto_lower_exposure_to")
        self.auto_exposure_target.setToolTip(
            "Target peak after reducing exposure. Keep it below Lower above. A saturated image may need several reductions."
        )

    def _build_background(self, window: MainWindow) -> None:
        self.take_bg_button = Button(
            window.captures.on_take_background_click, "Take Background"
        )
        self.take_bg_button.setObjectName("take_background")  # for its copies
        self.take_bg_button.setToolTip(
            "Block the beam! Averages the frames of 'Average over' and saves them as "
            "background of this camera (Ctrl+B)"
        )
        self.bg_seconds_selector = FloatSelector(
            None, start_value=1.0, min_float=0.0, max_float=600.0, step=0.5, decimals=1,
            label="Average over [s]",
        )  # fmt: skip
        self.bg_seconds_selector.setObjectName("background_seconds")
        self.bg_seconds_selector.setToolTip(
            "How long to average the background (min. one frame)"
        )
        self.bg_checkbox = Checkbox(
            window.captures.on_subtract_background_change,
            "Subtract Background",
            restore_closed_state=False,
        )
        self.bg_checkbox.setObjectName("subtract_background")
        self.bg_checkbox.setToolTip(
            "Subtract the saved background. Block the beam first if no background is "
            "saved."
        )

    def _build_power_scale(self, window: MainWindow) -> None:
        self.zero_level_selector = FloatSelector(
            lambda v: window.camera_manager.set_power_scale(zero=v), start_value=0.0, min_float=-1e9,
            max_float=1e9, step=1, decimals=2, label="Raw value at 0 %",
            restore_closed_state=False,
        )  # fmt: skip
        self.full_scale_selector = FloatSelector(
            lambda v: window.camera_manager.set_power_scale(full=v), start_value=255.0, min_float=-1e9,
            max_float=1e9, step=1, decimals=2, label="Raw value at 100 %",
            restore_closed_state=False,
        )  # fmt: skip
        for selector in (self.zero_level_selector, self.full_scale_selector):
            selector.setEnabled(False)
            selector.setToolTip(
                "Camera value shown as 0 % / 100 % on the power bar and in all power "
                "readouts. Stored as limits.json in the camera's folder."
            )
        self.power_scale_default_button = Button(
            window.camera_manager.reset_power_scale, "Use Camera Default"
        )
        self.power_scale_default_button.setToolTip(
            "Restore this camera's original 0% and 100% signal levels."
        )
        self.open_camera_folder_button = Button(
            window.camera_manager.open_camera_folder, "Open Camera Folder"
        )
        self.open_camera_folder_button.setToolTip(
            "This camera's background, dead pixels and limits files"
        )
