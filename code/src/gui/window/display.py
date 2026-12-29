"""Drawing the image, 3D view, profiles and Metrics, and their settings."""

import time
from collections.abc import Collection
from dataclasses import replace
from typing import TYPE_CHECKING

import numpy as np
from cameras.file_source import FileCamera
from numpy.typing import ArrayLike
from PySide6.QtCore import QObject, QRectF, QTimer
from PySide6.QtGui import QImage, QPixmap
from src import config
from src.analysis.processing import (
    COLORMAPS,
    ColormapMode,
    beam_contours,
    colormap_limits,
    gaussian_image,
)
from src.gui.bottom_bar import BarPlacement
from src.gui.panels.metric_names import SIZE_PLOT_LABELS
from src.gui.panels.metrics import MaxOnExposure
from src.gui.sidebar.display import RoiMode

if TYPE_CHECKING:
    from src.gui.main_window import MainWindow

FIT_METRIC_PLOTS = {"width", "fit_x", "fit_y", "fit_d_short", "fit_d_long", "fit_angle"}

# panels that show the full image's scene (the image view itself and its previews)
SCENE_DOCKS = ("full",)


class Drawing(QObject):
    """Drawing the image, 3D view, profiles and Metrics, and their settings."""

    def __init__(self, window: "MainWindow") -> None:
        super().__init__()
        self.window = window
        self._committed_colormap: str | None = None
        self._colormap_preview_changed = False
        self._recent_colormaps: list[str] = []
        self._grid_lines = 0
        self._last_interaction_display_t = 0.0
        self._last_interaction_aux_t = 0.0
        self._last_profile_plot_t: dict[str, float] = {}
        self._last_height_map_t = 0.0
        self._last_metrics_plot_draw_t = 0.0
        self._metrics_fps: float | None = None
        self._metrics_fps_shown_t = 0.0
        self._metrics_draws = 0  # redraws since the shown rate was measured

    def load_state(self) -> None:
        """Read the recent colormaps, once the window has its settings."""
        self._recent_colormaps = [
            name
            for name in self.window.gui_state.string_list(
                "display/recent_colormaps", []
            )
            if name in COLORMAPS
        ]
        self._colormap_history_timer = QTimer(self.window, singleShot=True)
        self._colormap_history_timer.setInterval(config.COLORMAP_HISTORY_DELAY_MS)
        self._colormap_history_timer.timeout.connect(self.commit_recent_colormap)

    def on_colormap_change(self, name: str) -> None:
        if name not in COLORMAPS:
            return
        self.window.settings.colormap = name
        if name != self._committed_colormap:
            self._committed_colormap = name
            self._colormap_history_timer.start()

    def preview_colormap(self, name: str) -> None:
        if (
            self.window.display_controls.colormap_dropdown.widget.view().isVisible()
            and name in COLORMAPS
            and name != self.window.settings.colormap
        ):
            self.window.settings.colormap = name
            self._colormap_preview_changed = True
            self._colormap_history_timer.stop()

    def finish_colormap_preview(self, selected: str) -> None:
        self.on_colormap_change(selected)
        if self._colormap_preview_changed:
            self._colormap_preview_changed = False
            self._colormap_history_timer.start()

    def colormap_entries(self):
        return list(
            dict.fromkeys(
                (config.DEFAULT_COLORMAP, *self._recent_colormaps, *COLORMAPS)
            )
        )

    def commit_recent_colormap(self):
        name = self._committed_colormap
        if name in (None, config.DEFAULT_COLORMAP):
            return
        self._recent_colormaps = list(dict.fromkeys((name, *self._recent_colormaps)))
        if not self.window.gui_state.do_not_save_on_next_close:
            self.window.gui_state.setValue(
                "display/recent_colormaps", self._recent_colormaps
            )
            self.window.gui_state.sync()

    def sync_fit_demand(self, *_signal_args: object) -> None:
        if not self.window.state.ui_built:
            return
        settings = self.window.settings
        visible = (
            set() if settings.window_minimized else self.window.state.visible_docks
        )
        settings.image_shown = bool(visible.intersection((*SCENE_DOCKS, "roi")))
        image_overlay = bool(visible.intersection(("full", "roi"))) and (
            settings.show_fit
            or settings.show_fit_minor
            or settings.show_fit_major
            or settings.show_fit_center
            or settings.crosshair_fit
        )
        profile_overlay = any(
            key in visible and panel.show_fit.get()
            for key, panel in self.window.profile_panels.items()
        )
        fit_plot = settings.metrics_history_active and any(
            self.window.metrics_controls.metric_checkboxes[key].get()
            for key in (*FIT_METRIC_PLOTS, "fit_error")
        )
        fit_readout = not settings.window_minimized and (
            self.window.bars.bottom_requires_fit_error()
            or self.window.bar_controls.readout_places["fit_error"].get()
            != BarPlacement.OFF
        )
        demand = (
            image_overlay
            or ("height_map" in visible and self.window.height_map_panel.show_fit.get())
            or profile_overlay
            or fit_plot
            or fit_readout
            or ("alignment" in visible and self.window.alignment_panel.uses_fit)
            or (
                "stability" in self.window.state.active_operations
                and any(key.startswith("fit_") for key in settings.stability_quantities)
            )
        )
        if settings.fit_enabled != demand:
            settings.fit_enabled = demand
            self.invalidate_fit()

    def invalidate_fit(self):
        self.window.shared.invalidate_fit()
        self.window.state.last_status = replace(
            self.window.state.last_status,
            fit_summary=None,
            fit_limits=(),
            fitted_beam_px=None,
            fit_fps=None,
        )
        self.window.bars.refresh_bottom_bar()

    def on_normalize_d80(self, enabled: bool) -> None:
        self.window.roi_metrics_plot_widget.set_d80_normalized(enabled)
        self.window.bars.refresh_bottom_bar()

    def on_metrics_max_choice(self, choice: int | None) -> None:
        self.window.roi_metrics_plot_widget.max_on_exposure = MaxOnExposure(choice or 0)

    def on_metrics_average_line(self, *_: object) -> None:
        controls = self.window.metrics_controls
        shown = controls.average_line_checkbox.get()
        self.window.roi_metrics_plot_widget.set_average_window(
            controls.average_line_selector.get() if shown else 0.0
        )

    def on_metrics_history_change(self, seconds: float) -> None:
        self.window.settings.metrics_history_s = float(seconds)
        if self.window.state.ui_built:
            self.window.roi_metrics_plot_widget.set_history_window(seconds)

    def restart_metrics_plot(self) -> None:
        """Draw Metrics at the next chance and measure its redraw rate anew."""
        self._last_metrics_plot_draw_t = 0.0
        self._metrics_fps = None
        self.show_metrics_fps()

    def show_metrics_fps(self, *, drawn: bool = False) -> None:
        """The Metrics redraw rate in its tab and next to its limit in the sidebar.

        ``drawn``: count a redraw; the rate shown is the mean since the last update,
        at the bars' update rate. Without it the rate is unknown again (a reset).
        """
        now = time.monotonic()
        if not drawn:
            self._metrics_draws = 0
            self._metrics_fps_shown_t = now
        else:
            self._metrics_draws += 1
            elapsed = now - self._metrics_fps_shown_t
            if elapsed < 1 / self.window.bar_controls.rate.get():
                return  # each update repaints its widgets
            self._metrics_fps = self._metrics_draws / elapsed
            self._metrics_draws = 0
            self._metrics_fps_shown_t = now
        if self.window.state.ui_built:
            self.window.roi_metrics_plot_widget.show_redraw_rate(self._metrics_fps)
            self.window.metrics_controls.show_redraw_rate(self._metrics_fps)

    def on_metrics_background_change(self, active: bool) -> None:
        was_collecting = self.window.settings.metrics_history_active
        self.window.settings.metrics_in_background = active
        self.on_metrics_visibility(was_collecting)
        self.sync_fit_demand()

    def on_metrics_visibility(self, was_collecting: bool | None = None) -> None:
        if was_collecting is None:
            was_collecting = self.window.settings.metrics_history_active
        self.window.settings.metrics_enabled = (
            "metrics" in self.window.state.visible_docks
            or self.window.settings.metrics_in_background
        )
        if was_collecting and not self.window.settings.metrics_history_active:
            self.window.metrics_loop.pause_history()

    def set_metric_visible(self, key: str, visible: bool) -> None:
        if key != "fit_error":
            self.window.roi_metrics_plot_widget.set_metric_visible(key, visible)
        if key in FIT_METRIC_PLOTS or key == "fit_error":
            self.sync_required_fit_error_plot()
            self.sync_fit_demand()
        if key in SIZE_PLOT_LABELS or key == "d4s_angle":
            selected = self.window.settings.size_plots
            self.window.settings.size_plots = (
                selected | {key} if visible else selected - {key}
            )

    def _processing_notes(self) -> str:
        """How the Metrics values are made, for the hover text of the plot titles."""
        settings = self.window.settings
        if self.window.display_controls.roi_mode_radio.get() == RoiMode.ROI:
            region = "the red ROI rectangle"
        else:
            region = (
                "the visible part"
                if self.window.camera_views.zoomed_in()
                else "the full image"
            )
        notes = [f"Analyzed region: {region}."]
        if settings.two_photon_correction:
            notes.append("Two-photon correction (square root) is on.")
        if settings.camera_average_frames > 1:
            notes.append(f"Camera frames averaged: {settings.camera_average_frames}.")
        if settings.metrics_average_frames > 1:
            notes.append(
                "Further averaging of power, peak position, D4σ and D80: "
                f"{settings.metrics_average_frames} frames."
            )
        if settings.d4s_binning:
            notes.append("D4σ measured on averages of 2 × 2 pixels.")
        return "\n".join(notes)

    def sync_required_fit_error_plot(self):
        # only when chosen: fit plots no longer pull the fit error plot in
        checkbox = self.window.metrics_controls.metric_checkboxes["fit_error"]
        self.window.roi_metrics_plot_widget.set_metric_visible(
            "fit_error", checkbox.get()
        )

    def on_two_photon_change(self, enabled: bool) -> None:
        if enabled != self.window.settings.two_photon_correction:
            self.window.settings.two_photon_correction = enabled
            self.invalidate_fit()
            self.window.metrics_loop.request_reset()
            self.window.roi_metrics_plot_widget.reset_history()
            for panel in self.window.profile_panels.values():
                panel.reset_history()
        self.sync_display_modes()

    def on_log_colors_change(self, enabled: bool) -> None:
        self.window.settings.colormap_log = enabled
        self.sync_display_modes()

    def sync_display_modes(self) -> None:
        """Banner and Active modes section for the display modes that are on."""
        if not self.window.state.ui_built:
            return  # _finish_build calls it once the widgets exist
        self.window.active_modes.sync()
        warning_disabled = (
            not self.window.status_reports.power_warning_enabled()
            and not isinstance(self.window.state.camera, FileCamera)
        )
        modes = [
            text
            for on, text in (
                (
                    self.window.settings.two_photon_correction,
                    "TWO-PHOTON CORRECTION ON: values show √power",
                ),
                (
                    isinstance(self.window.state.camera, FileCamera),
                    "OFFLINE · Saved TIFF",
                ),
                (
                    self.window.settings.colormap_log,
                    "LOG COLORS ON: 1000:1 color range",
                ),
                (warning_disabled, "HIGH POWER BANNER DISABLED"),
            )
            if on
        ]
        self.window.mode_banner.setText("     ·     ".join(modes))
        self.window.mode_banner.setToolTip(
            "Re-enable the high power banner under Advanced → Warnings."
            if warning_disabled
            else "Switch the modes off under Active modes, atop the sidebar."
        )
        self.window.mode_banner.setVisible(bool(modes))

    def repaint_image(self):
        if self.window.current_image is None:
            return
        now = time.perf_counter()
        interacting = self.window.ui_interaction_active()
        # dragging the 3D view: its redraws come first, so only a visible full image
        # updates, and rarely (side panels redrawing in between made the drag stutter)
        dragging_3d = self.window.height_map_panel.dragging
        if dragging_3d and (
            "full" not in self.window.state.visible_docks
            or now - self._last_interaction_display_t < config.DRAG_3D_IMAGE_REFRESH_S
        ):
            return
        if (
            interacting
            and now - self._last_interaction_display_t
            < config.INTERACTIVE_DISPLAY_REFRESH_S
        ):
            return
        self._last_interaction_display_t = now
        rgb = self.window.current_image
        rows, columns, ch = rgb.shape
        frame = self.window.shared.display_frame.get()
        if frame is None:  # a message like "No Camera Selected" replaces the image
            if self.window.state.camera_image_shown:
                self.window.camera_views.save_camera_view()
            self.window.image_view.set_message_shown(True)
        # small images come with every pixel doubled, for finer lines
        doubled = frame is not None and (rows, columns) == (
            2 * frame.shape[0],
            2 * frame.shape[1],
        )
        scale = 2 if doubled else 1
        h, w = rows // scale, columns // scale
        # a hidden image needs no new pixmap, unless its size (the ROI's frame) changes
        if self.window.state.visible_docks.intersection(
            SCENE_DOCKS
        ) or self.window.image_view.sceneRect() != QRectF(0.0, 0.0, float(w), float(h)):
            pixmap = QPixmap.fromImage(
                QImage(
                    rgb.data, columns, rows, ch * columns, QImage.Format.Format_RGB888
                )
            )
            pixmap.setDevicePixelRatio(scale)
            self.window.image_view.setPixmap(pixmap)
        self.window.state.camera_image_shown = frame is not None and frame.shape[
            :2
        ] == (
            h,
            w,
        )
        if self.window.state.camera_image_shown:
            pending = self.window.state.camera_view_pending
            self.window.image_view.set_message_shown(False, keep_zoom=not pending)
            if pending:
                self.window.camera_views.restore_camera_view()
        self.window.camera_views.sync_image_title()
        visible = self.window.image_view.visible_image_rect()
        self.window.settings.visible_shape = (
            int(visible.height()),
            int(visible.width()),
        )
        mode = self.window.display_controls.roi_mode_radio.get()
        if mode == RoiMode.ROI:
            roi = self.window.image_view.current_roi()
        elif mode == RoiMode.ZOOMED and self.window.camera_views.zoomed_in():
            roi = visible
        else:
            roi = QRectF(0.0, 0.0, float(w), float(h))
        rect = (int(roi.x()), int(roi.y()), int(roi.width()), int(roi.height()))
        if rect != self.window.settings.roi_rect:
            self.window.settings.roi_rect = rect
            if self.window.settings.use_roi and self.window.settings.fit_enabled:
                self.invalidate_fit()
        self.window.settings.roi_image_shape = (
            (h, w) if self.window.state.camera_image_shown else (0, 0)
        )

        # Refresh the selected panel less often during layout interaction.
        if dragging_3d or (
            interacting
            and now - self._last_interaction_aux_t
            < (
                config.ZOOM_SIDE_PANEL_REFRESH_S
                if now < self.window.state.view_moving_until
                else config.INTERACTIVE_SIDE_PANEL_REFRESH_S
            )
        ):
            return
        self._last_interaction_aux_t = now
        visible = self.window.state.visible_docks
        if "roi" in visible:
            self._update_roi_view(rgb[::scale, ::scale])
        profiles = {
            key
            for key in visible & self.window.profile_panels.keys()
            if now - self._last_profile_plot_t.get(key, 0.0)
            >= _redraw_period(self.window.profile_panels[key].redraw_rate.get())
        }
        if profiles:
            for key in self._update_profile_plots(profiles):
                self._last_profile_plot_t[key] = now
        if (
            "metrics" in visible
            and not self.window.roi_metrics_plot_widget.is_resizing()
            and now - self._last_metrics_plot_draw_t
            >= _redraw_period(self.window.metrics_controls.redraw_rate.get())
        ):
            series = self.window.shared.metrics_series.get()
            if series is not None and len(series["t"]):
                if self._last_metrics_plot_draw_t:
                    self.show_metrics_fps(drawn=True)
                self._last_metrics_plot_draw_t = now
                self.window.roi_metrics_plot_widget.set_fit_angle_dimmed(
                    self.window.settings.symmetric_fit
                )
                self.window.roi_metrics_plot_widget.set_processing(
                    self.window.shared.background_subtracted.get(),
                    self._processing_notes(),
                    part_of_image=mode == RoiMode.ROI
                    or self.window.camera_views.zoomed_in(),
                )
                self.window.roi_metrics_plot_widget.update_plot(
                    series,
                    seconds_back=self.window.metrics_controls.metrics_seconds_selector.get(),
                    pixel_size_um=self.window.settings.pixel_size_um,
                )
        period = _redraw_period(self.window.height_map_panel.rate_selector.get())
        if (
            "height_map" in visible
            and self.window.height_map_panel.ready_for_frame
            and now - self._last_height_map_t >= period
        ):
            # Counted from when it was due, not from now: images come at their own
            # times, and waiting a full period after each would miss the set rate.
            self._last_height_map_t = max(
                self._last_height_map_t + period, now - period
            )
            self._update_height_map()

    def _update_height_map(self):
        frame = self.window.shared.display_frame.get()
        if frame is None or self.window.settings.roi_rect is None:
            return
        x, y, w, h = self.window.settings.roi_rect
        x, y = max(0, x), max(0, y)
        crop = frame[y : y + h, x : x + w]
        if not crop.size:
            return
        panel = self.window.height_map_panel
        same_colors = panel.match_full_colors.get()
        limits = colormap_limits(
            frame if same_colors else crop,
            self.window.settings.colormap_mode
            if same_colors
            else ColormapMode.RELATIVE,
            self.window.shared.power_scale.get(),
            self.window.shared.background_subtracted.get(),
            self.window.settings.colormap_custom_percent,
            digital_gain=self.window.settings.digital_gain,
        )
        fit = self.window.shared.fit_result.get() if panel.show_fit.get() else None
        panel.update_map(
            crop,
            limits,
            self.window.settings.colormap,
            self._to_percent,
            fit=fit,
            origin=(x, y),
            contours=self._height_map_contours(crop, frame),
        )

    def _height_map_contours(
        self, region: np.ndarray, frame: np.ndarray
    ) -> list[tuple[tuple[int, int, int], np.ndarray]]:
        """(color, outline) of the beam contours that are on, for the 3D view."""
        levels = [
            level
            for level in config.BEAM_CONTOURS
            if level[0] in self.window.settings.shown_contours
        ]
        if not levels or not self.window.height_map_panel.show_contours.get():
            return []
        own_levels = (
            region.shape == frame.shape or self.window.settings.contours_of_region
        )
        found = beam_contours(
            region,
            [fraction for fraction, _color in levels],
            reference=None if own_levels else frame,
        )
        return [
            (color, outline)
            for (_fraction, color), outlines in zip(levels, found)
            for outline in outlines
        ]

    def _update_roi_view(self, rgb: np.ndarray) -> None:
        self.window.roi_view_image.update_view(
            rgb,
            same_colors=self.window.display_controls.roi_same_cmap_checkbox.get(),
            grid_lines=self._grid_lines,
            edge_numbers=self.window.display_controls.edge_numbers_checkbox.get(),
            ruler=self.window.display_controls.ruler_checkbox.get(),
        )

    def _update_profile_plots(self, profiles: Collection[str]):
        sample = self.window.shared.profiles.get()
        if sample is None:
            return ()
        (x1, y1, x2, y2), values = sample
        fit = (
            self.window.shared.fit_result.get()
            if self.window.settings.fit_enabled
            else None
        )
        model = None
        updated = profiles & values.keys()
        for key in updated:
            panel = self.window.profile_panels[key]
            shown_fit = offset = None
            if fit is not None and panel.show_fit.get():
                if model is None:
                    model = gaussian_image(fit, x1, y1, x2 - x1, y2 - y1)
                shown_fit = model
                offset = float(fit[6])
            horizontal, vertical = values[key]
            panel.show_profiles(
                horizontal, vertical, shown_fit, self._to_percent, offset
            )
        return updated

    def on_colormap_mode_change(self, value: int | None) -> None:
        mode = ColormapMode(value or 0)
        custom = mode == ColormapMode.CUSTOM
        for widget in (
            self.window.display_controls.cmap_min_selector,
            self.window.display_controls.cmap_max_selector,
        ):
            widget.setEnabled(custom)
        self.on_custom_range_change()
        self.window.settings.colormap_mode = mode

    def on_custom_range_change(self):
        self.window.settings.colormap_custom_percent = (
            float(self.window.display_controls.cmap_min_selector.get()),
            float(self.window.display_controls.cmap_max_selector.get()),
        )

    def use_current_range(self, *, roi: bool = False) -> None:
        status = self.window.state.last_status
        image_range = status.roi_range_percent if roi else status.image_range_percent
        if image_range is not None:
            self.window.display_controls.cmap_min_selector.set(image_range[0])
            self.window.display_controls.cmap_max_selector.set(image_range[1])
        self.window.display_controls.cmap_radio.set_and_trigger(ColormapMode.CUSTOM)

    def set_image_overlay(self, key: str, visible: bool) -> None:
        """Switch an image annotation (a ``Settings`` flag) on or off."""
        setattr(self.window.settings, key, visible)
        self.sync_fit_demand()  # the fit crosshair needs the fit

    def toggle_x_marker(self, state: bool) -> None:
        self.window.image_view.set_x_marker_visible(state)

    def toggle_ruler(self, state: bool) -> None:
        self.window.image_view.set_ruler(state, self.window.settings.pixel_size_um)

    def set_grid_lines(self, value: int) -> None:
        self._grid_lines = max(0, value)
        self.window.image_view.set_grid_line_count(self._grid_lines)

    def _to_percent(self, raw: ArrayLike) -> np.ndarray:
        scale = self.window.shared.power_scale.get()
        return scale.to_percent(raw, self.window.shared.background_subtracted.get())


# --- Private helpers ---


def _redraw_period(fps: float | None) -> float:
    return 1 / fps if fps else 0.0
