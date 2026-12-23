"""``SidebarWindow`` for apps that show a live image."""

import logging
from collections.abc import Callable
from pathlib import Path

import numpy as np
from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget
from src.gui.widgets.base import refresh_widget_style
from src.gui.widgets.saved_profile import SavedProfile
from src.gui.widgets.splitters import horizontal_splitter, vertical_splitter
from src.gui.widgets.windows import SidebarWindow

log = logging.getLogger(__name__)


class ImageWindow(SidebarWindow):
    """SidebarWindow that shows a live image.

    Subclasses implement ``get_image`` (the newest RGB image or None) and
    ``_repaint_image``; ``get_image`` is polled every 16 ms and ``_repaint_image`` runs
    when a new image object arrives.

    Parameters
    ----------
    image_widget
        The image view, e.g. a QGraphicsView with overlays.
    side_widget
        Shown next to the image without a splitter (e.g. a power bar).
    side_widget_position
        "left" (between the sidebar and the image) or "right".

    The other parameters are those of `SidebarWindow`.
    """

    def __init__(
        self,
        image_widget: QWidget,
        side_widget: QWidget | None = None,
        side_widget_position: str = "right",
        *,
        title: str = "",
        icon_path: str | Path | None = None,
        default_width: float = 1920 / 2,
        default_height: float = 1080 / 2,
        default_sidebar_width: int = 200,
        sidebar_max_width: int = 400,
        default_sidebar_expanded_state: bool = True,
        open_profile: Callable[[], SavedProfile | None] | None = None,
        add_output_terminal: bool = True,
    ) -> None:
        self._theme_event_types = {
            QEvent.Type.ThemeChange,
            QEvent.Type.ApplicationPaletteChange,
            QEvent.Type.PaletteChange,
        }  # first: Qt sends them from inside __init__ already
        super().__init__(
            title=title,
            icon_path=icon_path,
            default_width=default_width,
            default_height=default_height,
            default_sidebar_width=default_sidebar_width,
            sidebar_max_width=sidebar_max_width,
            default_sidebar_expanded_state=default_sidebar_expanded_state,
            open_profile=open_profile,
            add_output_terminal=add_output_terminal,
        )
        self.current_image: np.ndarray | None = None
        self._last_image_id: int | None = None

        self._image_update_timer = QTimer(self)
        self._image_update_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._image_update_timer.timeout.connect(self.update_image)
        # 16 ms allows the panel to keep up with ~60 Hz camera output.
        self._image_update_timer.start(16)

        self.image = image_widget
        image_box = QWidget()
        QVBoxLayout(image_box).addWidget(self.image)
        main_box = vertical_splitter()  # allows user to change size between elements
        main_box.setObjectName("main_image_splitter")
        main_box.addWidget(image_box)
        self.content_horizontal_splitter = horizontal_splitter()
        self.content_horizontal_splitter.setObjectName("content_horizontal_splitter")
        self.content_horizontal_splitter.addWidget(main_box)

        self.main_widget = QWidget()
        main_layout = QVBoxLayout(self.main_widget)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)
        content_row = QHBoxLayout()
        content_row.setContentsMargins(0, 0, 0, 0)
        content_row.setSpacing(0)
        if side_widget is not None and side_widget_position == "left":
            content_row.addWidget(side_widget, 0)
        content_row.addWidget(self.content_horizontal_splitter, 1)
        if side_widget is not None and side_widget_position != "left":
            content_row.addWidget(side_widget, 0)
        main_layout.addLayout(content_row, 1)

        self._queue_theme_refresh()

    def update_image(self) -> None:
        try:
            new_image = self.get_image()
            if new_image is None or id(new_image) == self._last_image_id:
                return
            self._last_image_id = id(new_image)
            self.current_image = new_image
            self._repaint_image()
        except Exception:
            log.exception("Could not show the image")

    def get_image(self) -> np.ndarray | None:
        raise NotImplementedError(f"{type(self).__name__} must implement get_image()")

    def _repaint_image(self) -> None:
        raise NotImplementedError(
            f"{type(self).__name__} must implement _repaint_image()"
        )

    def event(self, event: QEvent) -> bool:
        result = super().event(event)
        if event.type() in self._theme_event_types:
            self._queue_theme_refresh()
        return result

    def _queue_theme_refresh(self) -> None:
        if self._theme_refresh_pending:
            return
        self._theme_refresh_pending = True
        QTimer.singleShot(0, self, self._apply_theme_refresh)

    def _apply_theme_refresh(self) -> None:
        self._theme_refresh_pending = False
        for widget in (self, *self.findChildren(QWidget)):
            refresh_widget_style(widget)
