"""Plots: metrics (width, power) over time."""

import matplotlib.ticker
import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import (
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from core.utils import round_significant
from gui.image_view import THEME_REFRESH_EVENT_TYPES
from gui.qt_helpers import (
    apply_matplotlib_palette_theme,
    palette_dialog_button_stylesheet,
    refresh_widget_style,
)


def toggle_button_stylesheet(widget, enabled):
    palette = widget.palette()
    bg = palette.color(QPalette.ColorRole.Button)
    fg = palette.color(QPalette.ColorRole.ButtonText)
    border = palette.color(QPalette.ColorRole.Mid)
    checked_bg = palette.color(QPalette.ColorRole.Highlight)
    checked_fg = palette.color(QPalette.ColorRole.HighlightedText)
    checked_border = palette.color(QPalette.ColorRole.Dark)
    pressed_bg = QColor(bg).darker(108)
    checked_pressed_bg = QColor(checked_bg).darker(112)
    return (
        "QPushButton { "
        f"background-color: {bg.name(QColor.NameFormat.HexRgb)}; "
        f"color: {fg.name(QColor.NameFormat.HexRgb)}; "
        f"border: 1px solid {border.name(QColor.NameFormat.HexRgb)}; "
        "border-radius: 4px; font-weight: 700; padding: 2px 4px; } "
        "QPushButton:pressed { "
        f"background-color: {pressed_bg.name(QColor.NameFormat.HexRgb)}; "
        f"border: 1px solid {checked_border.name(QColor.NameFormat.HexRgb)}; }} "
        "QPushButton:checked { "
        f"background-color: {checked_bg.name(QColor.NameFormat.HexRgb)}; "
        f"color: {checked_fg.name(QColor.NameFormat.HexRgb)}; "
        f"border: 2px solid {checked_border.name(QColor.NameFormat.HexRgb)}; }} "
        "QPushButton:checked:pressed { "
        f"background-color: {checked_pressed_bg.name(QColor.NameFormat.HexRgb)}; "
        f"color: {checked_fg.name(QColor.NameFormat.HexRgb)}; "
        f"border: 2px solid {checked_border.name(QColor.NameFormat.HexRgb)}; }}"
    )


class MetricTimePlot(FigureCanvas):
    def __init__(
        self, title, color, show_xlabel=False, parent=None, width=5, height=2.2, dpi=100
    ):
        self.fig = Figure(figsize=(width, height), dpi=dpi)
        self.axes = self.fig.add_subplot(111)
        self.axes.set_title(title, fontsize=10, pad=3.0)
        self.axes.grid(True, linestyle="--", alpha=0.7)
        self.axes.yaxis.set_major_formatter(
            matplotlib.ticker.FuncFormatter(self._format_y_tick)
        )
        self._show_xlabel = bool(show_xlabel)
        if self._show_xlabel:
            self.axes.set_xlabel("Time [s]", labelpad=2.0)
        else:
            self.axes.tick_params(
                axis="x", which="both", bottom=False, top=False, labelbottom=False
            )
        self.axes.tick_params(axis="y", pad=1.5)
        super().__init__(self.fig)
        self.setParent(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(110 if self._show_xlabel else 72)
        (self.line,) = self.axes.plot([], [], color=color)
        self._pin_value = None
        self._pin_line = None
        # "max"/"min" tracking: highest/lowest value since enabling, as a dashed line
        self._extremes = {kind: _Extreme() for kind in ("max", "min")}
        self._manual_y_min = None
        self._manual_y_max = None
        self.mpl_connect("button_press_event", self._on_mouse_press)
        self._theme_refresh_pending = False
        self._update_axes_layout()
        self._apply_plot_theme()

    @staticmethod
    def _format_y_tick(value, _pos):
        if not np.isfinite(value):
            return ""
        return str(round_significant(float(value), digits=4, return_string=True))

    def _update_axes_layout(self):
        canvas_w = max(1, int(self.width()))
        canvas_h = max(1, int(self.height()))
        left = min(0.18, max(0.10, 40.0 / float(canvas_w)))
        right = max(0.86, 1.0 - min(0.04, max(0.01, 6.0 / float(canvas_w))))
        top = 1.0 - min(0.18, max(0.08, 18.0 / float(canvas_h)))
        bottom_px = 38.0 if self._show_xlabel else 10.0
        bottom_cap = 0.48 if self._show_xlabel else 0.18
        bottom = min(bottom_cap, max(0.06, bottom_px / float(canvas_h)))
        self.fig.subplots_adjust(
            left=left, right=right, top=max(bottom + 0.22, top), bottom=bottom
        )

    def event(self, event):
        result = super().event(event)
        if event is not None and event.type() in THEME_REFRESH_EVENT_TYPES:
            self._queue_plot_theme_refresh()
        return result

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_axes_layout()

    def _queue_plot_theme_refresh(self):
        if not hasattr(self, "_theme_refresh_pending"):
            self._theme_refresh_pending = False
        if self._theme_refresh_pending:
            return
        self._theme_refresh_pending = True
        QTimer.singleShot(0, self._apply_plot_theme)

    def _apply_plot_theme(self):
        if not hasattr(self, "fig") or not hasattr(self, "axes"):
            self._theme_refresh_pending = False
            return
        self._theme_refresh_pending = False
        apply_matplotlib_palette_theme(self, axes_list=(self.axes,))
        self._apply_pin_line_theme()
        self._apply_extreme_line_theme()

    def get_current_value(self):
        y = np.asarray(self.line.get_ydata(), dtype=np.float64)
        if y.size == 0:
            return None
        finite_idx = np.flatnonzero(np.isfinite(y))
        if finite_idx.size == 0:
            return None
        return float(y[finite_idx[-1]])

    def has_pin(self):
        return self._pin_line is not None and self._pin_line.get_visible()

    def set_pin_value(self, value):
        if value is None or not np.isfinite(value):
            return
        self._pin_value = float(value)
        if self._pin_line is None:
            self._pin_line = self.axes.axhline(
                y=self._pin_value,
                color="#202020",
                linestyle=(0, (6, 3)),
                linewidth=1.8,
                alpha=0.98,
                zorder=6,
            )
        else:
            self._pin_line.set_ydata([self._pin_value, self._pin_value])
            self._pin_line.set_visible(True)
        self._apply_pin_line_theme()
        self._apply_current_y_limits()

    def clear_pin(self):
        self._pin_value = None
        if self._pin_line is not None:
            self._pin_line.set_visible(False)
        self._apply_current_y_limits()

    def _update_extremes_from_current(self):
        value = self.get_current_value()
        if value is None or not np.isfinite(value):
            return
        for kind, extreme in self._extremes.items():
            if not extreme.enabled:
                continue
            if extreme.value is not None:
                is_new = (
                    value > extreme.value if kind == "max" else value < extreme.value
                )
                if not is_new:
                    continue
            extreme.value = float(value)
            if extreme.line is None:
                extreme.line = self.axes.axhline(y=extreme.value)
            extreme.line.set_ydata([extreme.value, extreme.value])
            extreme.line.set_visible(True)
        self._apply_extreme_line_theme()

    def set_extreme_tracking_enabled(self, kind, enabled):
        """kind: "max" or "min"."""
        extreme = self._extremes[kind]
        extreme.enabled = bool(enabled)
        extreme.value = None
        if extreme.line is not None:
            extreme.line.set_visible(False)
        self._update_extremes_from_current()
        self._apply_current_y_limits()
        self.draw_idle()

    def reset_history(self):
        self.line.set_data([], [])
        self.clear_pin()
        for extreme in self._extremes.values():
            extreme.value = None
            if extreme.line is not None:
                extreme.line.set_visible(False)
        self.axes.set_xlim(-1.0, 0.0)
        self._apply_current_y_limits()
        self.draw()

    def _apply_pin_line_theme(self):
        if self._pin_line is None:
            return
        axes_face = self.axes.get_facecolor()
        axes_bg = QColor.fromRgbF(
            float(axes_face[0]), float(axes_face[1]), float(axes_face[2])
        )  # type:ignore
        pin_color = QColor("white") if axes_bg.value() < 128 else QColor("black")
        self._pin_line.set_color(pin_color.name(QColor.NameFormat.HexRgb))
        self._pin_line.set_linestyle((0, (6, 3)))
        self._pin_line.set_linewidth(1.8)
        self._pin_line.set_alpha(0.98)
        self._pin_line.set_zorder(6)

    def _apply_extreme_line_theme(self):
        for kind, extreme in self._extremes.items():
            if extreme.line is None:
                continue
            extreme.line.set_color(self.line.get_color())
            extreme.line.set_linestyle((0, (2, 2)) if kind == "max" else (0, (1, 3)))
            extreme.line.set_linewidth(1.6)
            extreme.line.set_alpha(0.92)
            extreme.line.set_zorder(5)

    def _compute_auto_ylim(self):
        y = np.asarray(self.line.get_ydata(), dtype=np.float64)
        finite = np.isfinite(y)
        yv = y[finite] if np.any(finite) else np.asarray([], dtype=np.float64)
        if (
            self.has_pin()
            and self._pin_value is not None
            and np.isfinite(self._pin_value)
        ):
            yv = np.append(yv, self._pin_value)
        for extreme in self._extremes.values():
            if (
                extreme.enabled
                and extreme.value is not None
                and np.isfinite(extreme.value)
            ):
                yv = np.append(yv, extreme.value)
        if yv.size == 0:
            return 0.0, 1.0
        ymin = float(np.min(yv))
        ymax = float(np.max(yv))
        if ymax <= ymin:
            pad = max(1.0, 0.05 * max(abs(ymin), 1.0))
            return ymin - pad, ymax + pad
        pad = 0.03 * (ymax - ymin)
        return ymin - pad, ymax + pad

    def _apply_current_y_limits(self):
        auto_ymin, auto_ymax = self._compute_auto_ylim()
        ymin = auto_ymin if self._manual_y_min is None else float(self._manual_y_min)
        ymax = auto_ymax if self._manual_y_max is None else float(self._manual_y_max)
        if ymax <= ymin:
            span = max(abs(auto_ymax - auto_ymin), 1.0)
            if self._manual_y_min is not None and self._manual_y_max is None:
                ymax = ymin + span
            elif self._manual_y_max is not None and self._manual_y_min is None:
                ymin = ymax - span
            else:
                ymin, ymax = auto_ymin, auto_ymax
        self.axes.set_ylim(float(ymin), float(ymax))

    def _prompt_y_limits(self, clicked_upper_half):
        cur_ymin, cur_ymax = self.axes.get_ylim()
        max_default = (
            float(cur_ymax) if self._manual_y_max is None else float(self._manual_y_max)
        )
        min_default = (
            float(cur_ymin) if self._manual_y_min is None else float(self._manual_y_min)
        )

        dlg = QDialog(self)
        dlg.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.CustomizeWindowHint
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowCloseButtonHint
        )
        dlg.setModal(True)
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        dlg.setSizeGripEnabled(False)
        dlg.setWindowTitle("Change Plot Y-Limits")
        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)

        max_state_text = "Auto" if self._manual_y_max is None else "Set"
        max_label = QLabel(f"Max ({max_state_text})")
        max_edit = QLineEdit(f"{max_default:.4g}")
        max_edit.setMinimumWidth(180)
        max_set_btn = QPushButton("Set")
        max_auto_btn = QPushButton("Auto")

        min_state_text = "Auto" if self._manual_y_min is None else "Set"
        min_label = QLabel(f"Min ({min_state_text})")
        min_edit = QLineEdit(f"{min_default:.4g}")
        min_edit.setMinimumWidth(180)
        min_set_btn = QPushButton("Set")
        min_auto_btn = QPushButton("Auto")

        grid.addWidget(max_label, 0, 0)
        grid.addWidget(max_edit, 0, 1)
        grid.addWidget(max_set_btn, 0, 2)
        grid.addWidget(max_auto_btn, 0, 3)
        grid.addWidget(min_label, 1, 0)
        grid.addWidget(min_edit, 1, 1)
        grid.addWidget(min_set_btn, 1, 2)
        grid.addWidget(min_auto_btn, 1, 3)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)

        row = QHBoxLayout()
        set_both_btn = QPushButton("Set Both")
        auto_both_btn = QPushButton("Auto Both")
        cancel_btn = QPushButton("Cancel")
        for btn in (
            max_set_btn,
            max_auto_btn,
            min_set_btn,
            min_auto_btn,
            set_both_btn,
            auto_both_btn,
            cancel_btn,
        ):
            btn.setStyleSheet(palette_dialog_button_stylesheet(btn))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
        row.addWidget(set_both_btn)
        row.addWidget(auto_both_btn)
        row.addWidget(cancel_btn)
        layout.addLayout(row)

        result = {"action": "cancel", "max_text": "", "min_text": ""}

        def finish(action):
            result["action"] = action
            result["max_text"] = max_edit.text()
            result["min_text"] = min_edit.text()
            dlg.accept()

        max_set_btn.clicked.connect(lambda: finish("set_max"))
        max_auto_btn.clicked.connect(lambda: finish("auto_max"))
        min_set_btn.clicked.connect(lambda: finish("set_min"))
        min_auto_btn.clicked.connect(lambda: finish("auto_min"))
        set_both_btn.clicked.connect(lambda: finish("set_both"))
        auto_both_btn.clicked.connect(lambda: finish("auto_both"))
        cancel_btn.clicked.connect(dlg.reject)
        max_edit.returnPressed.connect(lambda: finish("set_max"))
        min_edit.returnPressed.connect(lambda: finish("set_min"))
        dlg.adjustSize()
        dlg.setFixedSize(dlg.sizeHint())
        focus_edit = max_edit if clicked_upper_half else min_edit
        focus_edit.selectAll()
        focus_edit.setFocus()
        dlg.exec()
        return result

    def _on_mouse_press(self, event):
        # Double-left-click upper y-axis half -> set max.
        # Double-left-click lower y-axis half -> set min.
        # Accepts number or "auto" to clear bound.
        # Double-right-click resets both bounds to auto.
        if not getattr(event, "dblclick", False):
            return

        if event.button == 3:
            self._manual_y_min = None
            self._manual_y_max = None
            self._apply_current_y_limits()
            self.draw()
            return

        if event.button != 1:
            return

        bbox = self.axes.get_window_extent()
        y_margin = 24
        x_margin_left = 36
        x_margin_right = 10
        in_y_axis_band = (bbox.y0 - y_margin <= event.y <= bbox.y1 + y_margin) and (
            bbox.x0 - x_margin_left <= event.x <= bbox.x0 + x_margin_right
        )
        if not in_y_axis_band:
            return

        cur_ymin, cur_ymax = self.axes.get_ylim()
        if event.inaxes == self.axes and event.ydata is not None:
            clicked_upper_half = event.ydata >= 0.5 * (cur_ymin + cur_ymax)
        else:
            y_clamped = min(max(event.y, bbox.y0), bbox.y1)
            mid_y = 0.5 * (bbox.y0 + bbox.y1)
            # Matplotlib display y is bottom-up; upper half => larger y.
            clicked_upper_half = y_clamped >= mid_y

        self._edit_y_limits(clicked_upper_half)

    def contextMenuEvent(self, event):
        """Right click: y-axis limits (easier to find than the double-click)."""
        menu = QMenu(self)
        upper = menu.addAction("Set upper Y limit...")
        lower = menu.addAction("Set lower Y limit...")
        auto = menu.addAction("Automatic Y limits")
        chosen = menu.exec(event.globalPos())
        if chosen is auto:
            self._manual_y_min = None
            self._manual_y_max = None
            self._apply_current_y_limits()
            self.draw_idle()
        elif chosen in (upper, lower):
            self._edit_y_limits(chosen is upper)

    def _edit_y_limits(self, clicked_upper_half):
        result = self._prompt_y_limits(clicked_upper_half)
        action = result["action"]
        if action == "cancel":
            return

        if action == "auto_max":
            self._manual_y_max = None
        elif action == "auto_min":
            self._manual_y_min = None
        elif action == "auto_both":
            self._manual_y_min = None
            self._manual_y_max = None
        elif action == "set_max":
            try:
                self._manual_y_max = float(str(result["max_text"]).strip())
            except ValueError:
                return
        elif action == "set_min":
            try:
                self._manual_y_min = float(str(result["min_text"]).strip())
            except ValueError:
                return
        elif action == "set_both":
            try:
                new_max = float(str(result["max_text"]).strip())
                new_min = float(str(result["min_text"]).strip())
            except ValueError:
                return
            self._manual_y_max = new_max
            self._manual_y_min = new_min
        else:
            return

        self._apply_current_y_limits()
        self.draw()

    def update_plot(self, t_data, y_data, xlim=None, draw=True):
        if len(t_data) == 0:
            return
        t = np.asarray(t_data, dtype=np.float64)
        y = np.asarray(y_data, dtype=np.float64)
        self.line.set_data(t, y)

        if xlim is not None:
            self.axes.set_xlim(float(xlim[0]), float(xlim[1]))
        else:
            x_lo = float(t[0])
            x_hi = float(t[-1])
            if x_hi <= x_lo:
                x_hi = x_lo + 1.0
            margin = max(0.5, 0.03 * (x_hi - x_lo))
            self.axes.set_xlim(x_lo - margin, x_hi + margin)

        self._update_extremes_from_current()

        self._apply_current_y_limits()
        if draw:
            self.draw_idle()


class MetricsTimePlots(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.splitter = QSplitter(Qt.Orientation.Vertical)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setStyleSheet(
            "QSplitter::handle:vertical { height: 5px; background-color: #dddddd; }"
        )

        self.avg_plot = MetricTimePlot(
            "Avg Width [µm]", color="#d627cf", show_xlabel=False
        )
        self.max_plot = MetricTimePlot(
            "Max Power [%]", color="#1f77b4", show_xlabel=False
        )
        self.mean_plot = MetricTimePlot(
            "Mean Power [%]", color="#ff7f0e", show_xlabel=False
        )
        self.int_plot = MetricTimePlot(
            "Sum Power [%/1000]", color="#2ca02c", show_xlabel=True
        )

        self.splitter.addWidget(self.avg_plot)
        self.splitter.addWidget(self.max_plot)
        self.splitter.addWidget(self.mean_plot)
        self.splitter.addWidget(self.int_plot)
        self.splitter.setSizes([170, 170, 170, 170])

        self.title_label = QLabel("Metrics vs Time")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_label.setWordWrap(False)
        title_font = QFont(self.title_label.font())
        title_font.setBold(True)
        title_font.setPointSize(11)
        self.title_label.setFont(title_font)
        self.title_label.setContentsMargins(2, 2, 2, 2)
        self.title_label.setMinimumWidth(0)
        self.title_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed
        )
        self.pin_button = QPushButton("\U0001f4cc")
        self.pin_button.setCheckable(True)
        self.pin_button.setToolTip("Pin current values as reference lines")
        self.pin_button.setFixedWidth(34)
        self.pin_button.toggled.connect(self._on_pin_toggled)
        self._update_pin_button_style(False)
        self.track_max_button = QPushButton("Max")
        self.track_max_button.setCheckable(True)
        self.track_max_button.setToolTip(
            "Track the highest live value seen after enabling"
        )
        self.track_max_button.setFixedWidth(44)
        self.track_max_button.toggled.connect(self._on_track_max_toggled)
        self._update_track_max_button_style(False)
        self.track_min_button = QPushButton("Min")
        self.track_min_button.setCheckable(True)
        self.track_min_button.setToolTip(
            "Track the lowest live value seen after enabling"
        )
        self.track_min_button.setFixedWidth(44)
        self.track_min_button.toggled.connect(self._on_track_min_toggled)
        self._update_track_max_button_style(False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.addWidget(self.title_label, 1)
        title_row.addWidget(self.track_min_button, 0, Qt.AlignmentFlag.AlignRight)
        title_row.addWidget(self.track_max_button, 0, Qt.AlignmentFlag.AlignRight)
        title_row.addWidget(self.pin_button, 0, Qt.AlignmentFlag.AlignRight)
        layout.addLayout(title_row)
        layout.addWidget(self.splitter)

    def changeEvent(self, event):
        if event.type() in THEME_REFRESH_EVENT_TYPES:
            self._update_pin_button_style(self.pin_button.isChecked())
            self._update_track_max_button_style(self.track_max_button.isChecked())
        super().changeEvent(event)

    def _update_pin_button_style(self, enabled):
        self.pin_button.setStyleSheet(
            toggle_button_stylesheet(self.pin_button, bool(enabled))
        )
        refresh_widget_style(self.pin_button)

    def refresh_button_styles(self):
        self._update_pin_button_style(self.pin_button.isChecked())
        self._update_track_max_button_style()

    def _update_track_max_button_style(self, _enabled=None):
        for button in (self.track_max_button, getattr(self, "track_min_button", None)):
            if button is not None:
                button.setStyleSheet(
                    toggle_button_stylesheet(button, button.isChecked())
                )
                refresh_widget_style(button)

    def _capture_missing_pins_from_current(self):
        changed = False
        for plot in (self.avg_plot, self.max_plot, self.mean_plot, self.int_plot):
            if not plot.has_pin():
                before = plot.has_pin()
                plot.set_pin_value(plot.get_current_value())
                changed = changed or (not before and plot.has_pin())
        return changed

    def _clear_all_pins(self):
        for plot in (self.avg_plot, self.max_plot, self.mean_plot, self.int_plot):
            plot.clear_pin()

    def reset_history(self):
        for plot in (self.avg_plot, self.max_plot, self.mean_plot, self.int_plot):
            plot.reset_history()

    def _on_pin_toggled(self, enabled):
        self._update_pin_button_style(bool(enabled))
        if enabled:
            self._capture_missing_pins_from_current()
        else:
            self._clear_all_pins()
        for plot in (self.avg_plot, self.max_plot, self.mean_plot, self.int_plot):
            plot.draw()

    def _on_track_max_toggled(self, enabled):
        self._update_track_max_button_style(bool(enabled))
        for plot in self.plots:
            plot.set_extreme_tracking_enabled("max", enabled)

    def _on_track_min_toggled(self, enabled):
        self._update_track_max_button_style()
        for plot in self.plots:
            plot.set_extreme_tracking_enabled("min", enabled)

    @property
    def plots(self):
        return (self.avg_plot, self.max_plot, self.mean_plot, self.int_plot)

    def update_plot(self, series, seconds_back=None):
        """``series``: dict of arrays from ``acquisition.MetricsLoop`` (power in %)."""
        t = series["t"]
        if len(t) == 0:
            return
        t_past = t - t[-1]  # negative values in the past, 0 = now
        fixed_xlim = None
        keep = slice(None)
        if seconds_back is not None:
            sb = max(1.0, float(seconds_back))
            keep = t_past >= -sb
            t_past = t_past[keep]
            fixed_xlim = (-sb, 0.0)
        width_data_um = series["width_um"][keep]
        max_data_percent = series["max"][keep]
        mean_data_percent = series["mean"][keep]
        integrated_data_percent = mean_data_percent * series["pixels"][keep] / 1000.0
        # Redraw only one of the four plots per call (round robin): one matplotlib redraw
        # takes tens of ms, four in a row made the GUI stutter.
        plots_and_data = (
            (self.avg_plot, width_data_um),
            (self.max_plot, max_data_percent),
            (self.mean_plot, mean_data_percent),
            (self.int_plot, integrated_data_percent),
        )
        self._next_plot_to_draw = (getattr(self, "_next_plot_to_draw", -1) + 1) % 4
        for i, (plot, data) in enumerate(plots_and_data):
            plot.update_plot(
                t_past, data, xlim=fixed_xlim, draw=i == self._next_plot_to_draw
            )
        if self.pin_button.isChecked():
            if self._capture_missing_pins_from_current():
                for plot in (
                    self.avg_plot,
                    self.max_plot,
                    self.mean_plot,
                    self.int_plot,
                ):
                    plot.draw()


# --- Private helpers ---


class _Extreme:
    def __init__(self):
        self.enabled = False
        self.value = None
        self.line = None
