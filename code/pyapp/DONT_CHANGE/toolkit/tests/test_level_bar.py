"""What the level bar paints, and its draggable arrows."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from ..level_bar import ColoredProgressBar


@pytest.fixture
def bar(qapp: QApplication) -> ColoredProgressBar:
    """A vertical bar from 0 to 100 without a label, large enough to look at."""
    bar = ColoredProgressBar("Power ", " %", label=False)
    bar.progress.setOrientation(Qt.Orientation.Vertical)
    bar.progress.setFixedSize(60, 202)
    return bar


def color_at(bar: ColoredProgressBar, percent: float, x: int = 30) -> str:
    """The painted color at this height of a vertical bar."""
    image = bar.progress.grab().toImage()
    ratio = image.devicePixelRatio()
    y = 200 - percent / 100 * 199
    return image.pixelColor(round(x * ratio), round(y * ratio)).name()


def test_the_bar_is_filled_up_to_its_value(bar: ColoredProgressBar):
    empty = color_at(bar, 50)
    bar.set(75)
    assert color_at(bar, 50) == color_at(bar, 70) != empty
    assert color_at(bar, 80) == empty
    colors = []
    for value in (0, 25, 50, 75, 100):  # blue, cyan, green, yellow, red
        bar.set(value)
        colors.append(QColor(bar.progress._chunk_color or "").name())
    assert colors == ["#0000ff", "#00ffff", "#00ff00", "#ffff00", "#ff0000"]


def test_the_label_shows_the_value_beyond_the_range(qapp: QApplication):
    bar = ColoredProgressBar("Power ", " %")
    assert bar.label is not None
    assert bar.label.text() == "Power 0 %"  # also before the first value
    for value, text in ((130, "Power 130 %"), (12.345, "Power 12.35 %")):
        bar.set(value)
        assert bar.label.text() == text
    assert bar.get_fill_percent() == pytest.approx(12.345)
    bar.set_override_color("#123456")
    bar.set(20)
    assert bar.label.text() == "Power 20 %"


@pytest.mark.parametrize("top", [1e-6, 5, 1e9])
def test_the_bar_fits_any_range(qapp: QApplication, top: float):
    bar = ColoredProgressBar(max_val=top)
    bar.set(top / 4)
    assert bar.get_fill_percent() == pytest.approx(25, abs=0.01)


def test_a_fixed_color_replaces_the_one_of_the_value(bar: ColoredProgressBar):
    bar.set(75)
    normal = color_at(bar, 50)
    bar.set_override_color("#123456")
    assert color_at(bar, 50) == "#123456"
    bar.set_override_color(None)
    assert color_at(bar, 50) == normal


def test_an_image_fills_the_bar_up_to_its_value(bar: ColoredProgressBar):
    image = QImage(1, 1, QImage.Format.Format_RGB32)
    image.fill(QColor("#aa5500"))
    bar.progress.set_fill_image(image)
    bar.set(40)
    assert color_at(bar, 30) == "#aa5500" != color_at(bar, 50)


@pytest.mark.parametrize("orientation", list(Qt.Orientation))
def test_markers_ticks_and_text_are_painted(
    qapp: QApplication, orientation: Qt.Orientation
):
    bar = ColoredProgressBar(label=False)
    bar.progress.setOrientation(orientation)
    bar.progress.setFixedSize(200, 200)
    images = [bar.progress.grab().toImage()]
    for change in (
        lambda: bar.set_markers([(50, "#ff00ff"), (95, "#00ffff", "Upper\nlimit")]),
        lambda: bar.progress.set_tick_overlay(tick_count=5),
        lambda: bar.progress.set_overlay_text("No\nsignal"),
    ):
        change()
        images.append(bar.progress.grab().toImage())
        assert images[-1] != images[-2]
    ratio = images[1].devicePixelRatio()
    vertical = orientation == Qt.Orientation.Vertical
    middle = [round(value * ratio) for value in ((20, 100) if vertical else (100, 20))]
    colors = {
        images[1].pixelColor(middle[0] + dx, middle[1] + dy).name()
        for dx in (-1, 0, 1)
        for dy in (-1, 0, 1)
    }
    assert "#ff00ff" in colors


def test_arrows_can_be_dragged_within_the_bar(bar: ColoredProgressBar):
    moved: list[tuple[str, float]] = []
    reminders: list[float] = []
    progress = bar.progress

    def note(key: str, level: float) -> None:
        moved.append((key, level))

    progress.level_moved.connect(note)
    progress.level_changed.connect(reminders.append)
    progress.set_draggable_level(0.5)
    progress.set_draggable_level(0.9, "exposure")

    def y_of(level: float) -> QPoint:
        return QPoint(30, round(200 - level * 199))

    left = Qt.MouseButton.LeftButton
    QTest.mousePress(progress, left, pos=y_of(0.2))  # no arrow is near
    QTest.mouseRelease(progress, left, pos=y_of(0.3))
    assert not moved

    QTest.mousePress(progress, left, pos=y_of(0.5))
    before = progress.grab().toImage()
    QTest.mouseMove(progress, y_of(0.7))
    QApplication.processEvents()
    progress.set_draggable_level(0.1)  # must not move it away from the mouse
    assert progress.draggable_level() == pytest.approx(0.7, abs=0.01)
    assert progress.grab().toImage() != before
    QTest.mouseRelease(progress, left, pos=y_of(0.75))
    assert reminders == [pytest.approx(0.75, abs=0.01)]

    QTest.mousePress(progress, left, pos=y_of(0.9))
    QTest.mouseRelease(progress, left, pos=QPoint(30, -50))
    assert moved[1:] == [("exposure", 1.0)] and len(reminders) == 1

    progress.set_draggable_level(None)
    progress.set_draggable_level(None, "exposure")
    assert progress.draggable_level() is None and not progress.hasMouseTracking()


def test_the_arrow_under_the_mouse_is_highlighted(bar: ColoredProgressBar):
    progress = bar.progress
    progress.set_draggable_level(0.5)
    bar.show()
    normal = progress.grab().toImage()
    QTest.mouseMove(progress, QPoint(30, 100))
    QApplication.processEvents()
    assert progress.cursor().shape() == Qt.CursorShape.SizeVerCursor
    assert progress.grab().toImage() != normal
    QApplication.sendEvent(progress, QEvent(QEvent.Type.Leave))
    assert progress.grab().toImage() == normal
    bar.close()
