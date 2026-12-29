"""The camera list on the image while no camera is selected."""

from pyapp.DONT_CHANGE.toolkit.choices import SourceDropdown
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QWidget


class CameraChooser(QObject):
    """A copy of the sidebar's camera list over the image, below the message there.

    Parameters
    ----------
    original
        The sidebar's list; it handles the choice.
    view
        The image view to place it on.
    """

    WIDTH = 300  # px, less in a narrow view
    HEIGHT = 34  # px
    TOP = 0.75  # upper edge as a part of the view's height

    def __init__(self, original: SourceDropdown, view: QWidget) -> None:
        super().__init__(view)
        self._original = original
        self._view = view
        self.dropdown = SourceDropdown(
            original.list_function,
            self._on_chosen,
            "Choose camera…",
            describe=original.describe,
        )
        self.dropdown.on_open = original.on_open
        self.dropdown.setToolTip(original.toolTip())
        self.dropdown.widget.setAccessibleName("Choose camera")
        # a frame in the accent color: the list is nearly as dark as the picture
        self.dropdown.setObjectName("image_camera_chooser")
        self.dropdown.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.dropdown.setStyleSheet(
            "#image_camera_chooser { background: palette(window); border-radius: 6px; "
            "border: 2px solid palette(highlight); }"
        )
        self.dropdown.hide()
        self.dropdown.setParent(view)
        view.installEventFilter(self)

    def set_shown(self, shown: bool) -> None:
        self._place()
        self.dropdown.setVisible(shown)
        self.dropdown.raise_()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self._view and event.type() == QEvent.Type.Resize:
            self._place()
        return super().eventFilter(watched, event)

    def _on_chosen(self, key: str) -> None:
        # Back to "Choose camera…" first: an installation entry or a declined question
        # selects no camera, and the same entry can then be chosen again.
        self.dropdown.set("")
        self.dropdown.forget_last_trigger()
        if key:
            self._original.set_and_trigger(key)

    def _place(self) -> None:
        width = min(self.WIDTH, max(0, self._view.width() - 20))
        self.dropdown.widget.setFixedHeight(self.HEIGHT)
        self.dropdown.setGeometry(
            (self._view.width() - width) // 2,
            round(self._view.height() * self.TOP),
            width,
            self.dropdown.sizeHint().height(),
        )
