"""The window with a live image."""

from __future__ import annotations

import inspect
from typing import Any

import numpy as np
import pytest
from numpy.typing import NDArray
from PySide6.QtCore import QEvent
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QLabel

from ..image_window import ImageWindow
from ..testing import run_events_for, run_events_until
from ..windows import SidebarWindow


class Window(ImageWindow):
    def __init__(self, side: str = "right") -> None:
        self.newest: NDArray[Any] | None = None
        self.shown: list[NDArray[Any]] = []
        self.side = QLabel("side")
        super().__init__(QLabel("image"), self.side, side, title="Test")

    def get_image(self) -> NDArray[Any] | None:
        return self.newest

    def _repaint_image(self) -> None:
        assert self.current_image is not None
        self.shown.append(self.current_image)


def test_each_new_image_is_shown_once(qapp: QApplication):
    window = Window()
    run_events_for(0.05)
    assert not window.shown
    images = [np.zeros((2, 2, 3), np.uint8) for _ in range(2)]
    for count, image in enumerate(images, 1):
        window.newest = image
        run_events_until(lambda count=count: len(window.shown) == count)
        run_events_for(0.05)
    assert [id(image) for image in window.shown] == [id(image) for image in images]
    window.close()


def test_it_takes_every_parameter_of_a_sidebar_window(qapp: QApplication):
    def parameters(window: type[SidebarWindow]) -> dict[str, object]:
        found = inspect.signature(window.__init__).parameters
        return {name: parameter.default for name, parameter in found.items()}

    own, expected = parameters(ImageWindow), parameters(SidebarWindow)
    assert {name: own.get(name) for name in expected} == expected

    class NoImage(ImageWindow):
        def get_image(self) -> None:
            return None

    window = NoImage(QLabel(), recent_settings=5, important_settings=["gain"])
    assert window.recent_settings is not None and window.important_settings is not None
    window.close()


def test_a_failing_image_source_does_not_stop_the_window(
    qapp: QApplication,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
):
    window = Window()

    def fail() -> None:
        raise OSError("no camera")

    with monkeypatch.context() as patch:
        patch.setattr(window, "get_image", fail)
        window.update_image()
    assert "Could not show the image" in caplog.text
    window.newest = np.zeros((2, 2, 3), np.uint8)
    window.update_image()
    assert len(window.shown) == 1
    window.close()


@pytest.mark.parametrize("side", ["left", "right"])
def test_the_side_widget_is_next_to_the_image(qapp: QApplication, side: str):
    window = Window(side)
    window.show()
    run_events_for(0.05)
    window_x = [
        widget.mapTo(window, widget.rect().center()).x()
        for widget in (window.side, window.image)
    ]
    assert (window_x[0] < window_x[1]) == (side == "left")
    window.close()


def test_a_theme_change_refreshes_the_widgets_once(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
):
    window = Window()
    run_events_for(0.05)
    dark = QPalette(window.palette())
    dark.setColor(QPalette.ColorRole.Window, QColor("#102030"))
    refreshed: list[object] = []
    monkeypatch.setattr(
        f"{SidebarWindow.__module__}.refresh_widget_style", refreshed.append
    )
    window.setPalette(dark)
    for _ in range(3):
        QApplication.sendEvent(window, QEvent(QEvent.Type.ThemeChange))
    run_events_for(0.05)
    assert refreshed.count(window) == 1 and window.side in refreshed
    window.close()
