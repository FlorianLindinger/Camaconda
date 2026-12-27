"""The drawn symbols of buttons."""

from collections.abc import Callable

import pytest
from PySide6.QtGui import QColor, QPainter, QPalette
from PySide6.QtWidgets import QApplication, QPushButton
from src.gui import icons


@pytest.mark.parametrize(
    "draw", [icons.draw_pin, icons.draw_flag, icons.draw_target, icons.draw_bolt]
)
def test_a_symbol_follows_the_text_color(
    qapp: QApplication, draw: Callable[[QPainter], object]
):
    button = QPushButton()
    icons.set_symbol(button, draw)
    for color in ("#ff0000", "#0000ff"):
        palette = QPalette(button.palette())
        palette.setColor(QPalette.ColorRole.ButtonText, QColor(color))
        button.setPalette(palette)
        image = button.icon().pixmap(64).toImage()
        drawn = {
            image.pixelColor(x, y).name()
            for x in range(image.width())
            for y in range(image.height())
            if image.pixelColor(x, y).alpha() == 255
        }
        assert drawn == {color}
