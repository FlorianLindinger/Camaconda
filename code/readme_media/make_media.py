"""Make the pictures and videos of the README, always with the same simulated beam.

Run it from the ``code`` folder: ``python -m readme_media.make_media <folder>``. It takes
about two minutes, opens Camaconda without taking the keyboard focus and replaces the files in the
folder. The videos show real time, so the noise and the last digits differ from run to run.
"""

import argparse
import math
import subprocess
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from cameras.simulated.camera import Beam
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtWidgets import QWidget
    from src.gui.main_window import MainWindow

VIDEO_FPS = 10
VIDEO_QUALITY = 72  # of WebP, 1-100
LIVE_VIDEO_S = 12.0  # also one round of the moving beam, so that the video loops
ROTATION_VIDEO_S = 8.0


def main(argv: Sequence[str] | None = None) -> int:
    makers: dict[str, Callable[[], QImage | list[QImage]]] = {
        "camaconda.png": _overview,
        "camaconda_3d_profile.png": _surface_picture,
        "camaconda_live_demo.webp": _live_video,
        "camaconda_3d_demo.webp": _surface_video,
    }
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("folder", type=Path, help="an existing folder for the files")
    parser.add_argument("--only", choices=makers, help="make only this file")
    args = parser.parse_args(argv)
    if not args.folder.is_dir():
        parser.error(f"{args.folder} is not a folder")
    if args.only is None:
        # one process each: a second window in the same one has an empty 3D view
        command = [sys.executable, "-m", "readme_media.make_media", str(args.folder)]
        return max(
            subprocess.run([*command, "--only", name], check=False).returncode
            for name in makers
        )

    from pyapp.DONT_CHANGE.toolkit.log import setup_logging
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from src import config

    setup_logging()
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication.instance() or QApplication(sys.argv[:1])
    if isinstance(app, QApplication):
        app.styleHints().setColorScheme(Qt.ColorScheme.Dark)
    with TemporaryDirectory(ignore_cleanup_errors=True) as data:
        # not the user's calibrations, captures and settings
        config.CAPTURES_DIR = config.DATA_DIR = Path(data)
        config.CAMERA_DATA_DIR = Path(data) / "cameras"
        path = args.folder / args.only
        _save(path, makers[args.only]())
        print(f"{path} ({path.stat().st_size / 1e6:.1f} MB)", flush=True)
    return 0


# --- Private helpers ---


class _Stage:
    """Camaconda's window with a simulated beam."""

    def __init__(
        self, size: tuple[int, int], beams: Callable[[float], list["Beam"]]
    ) -> None:
        from cameras.simulated import camera
        from PySide6.QtCore import Qt
        from src.gui.main_window import MainWindow

        def scene(t: float, width: int = 0, height: int = 0) -> list["Beam"]:
            return beams(t)

        camera.scenario_beams = scene
        # less noise: smaller files, and no hot pixels in the peak power and Profile Max
        camera.HOT_PIXEL_PERCENT = 0.0
        camera.TEMPORAL_NOISE_PERCENT = 0.3
        camera.FIXED_NOISE_PERCENT = 0.1
        self.window: MainWindow = MainWindow(open_profile=lambda: None)
        self.window.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.window.resize(*size)
        self.window.show()
        self.window.advanced_controls.simulated_beam_checkbox.set_and_trigger(True)

    def wait_for_fit(self) -> None:
        deadline = time.monotonic() + 30.0
        while self.window.shared.fit_result.get() is None:
            if time.monotonic() > deadline:
                raise TimeoutError("The simulated beam was not fitted within 30 s")
            self.wait(0.1)

    def close(self) -> None:
        self.window.close()
        self.wait(0.5)

    def wait(self, seconds: float) -> None:
        from PySide6.QtWidgets import QApplication

        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            QApplication.processEvents()
            time.sleep(min(left, 0.002))

    def picture(self) -> "QImage":
        image = self.window.grab().toImage()
        self.window.height_map_panel.paint_3d_into(image, self.window)
        return image

    def record(
        self, seconds: float, act: Callable[[float, "QPainter"], None]
    ) -> list["QImage"]:
        """Pictures at ``VIDEO_FPS``; ``act(t, painter)`` moves something and draws on them."""
        from PySide6.QtGui import QPainter

        pictures: list[QImage] = []
        start = time.monotonic()
        for index in range(round(seconds * VIDEO_FPS)):
            t = index / VIDEO_FPS
            self.wait(start + t - time.monotonic())
            picture = self.picture()
            painter = QPainter(picture)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            act(t, painter)
            painter.end()
            pictures.append(picture)
        late = time.monotonic() - start - seconds
        if late > 1.0:
            print(f"This PC was {late:.1f} s too slow: the video runs too fast.")
        return pictures

    def show_beside(self, left: str, right: str, shares: tuple[int, int]) -> None:
        """Show the first tab on the left and the second in the place of the Metrics."""
        from PySide6.QtCore import Qt

        docks, workspace = self.window.docks, self.window.workspace
        workspace.splitDockWidget(
            docks["metrics"], docks[right], Qt.Orientation.Horizontal
        )
        workspace.return_to_tabs(docks["metrics"], show=False)
        docks[left].raise_()
        self.wait(0.5)
        workspace.resizeDocks(
            [docks[left], docks[right]], list(shares), Qt.Orientation.Horizontal
        )
        self.wait(0.5)

    def in_image(self, x: float, y: float) -> "QPoint":
        """Where this pixel of the camera image is in the window."""
        view = self.window.image_view
        return view.viewport().mapTo(self.window, view.mapFromScene(x, y))


@contextmanager
def _stage(
    size: tuple[int, int], beams: Callable[[float], list["Beam"]]
) -> Iterator[_Stage]:
    """A window that shows the beam, closed at the end of the ``with`` block."""
    stage = _Stage(size, beams)
    try:
        stage.wait_for_fit()
        yield stage
    finally:
        stage.close()


def _tilted_beams(t: float) -> list["Beam"]:
    """A tilted beam that breathes slowly, with a weak second spot on its long axis."""
    from cameras.simulated.camera import Beam

    x = 312 + 4 * math.sin(2 * math.pi * t / 9.0)
    y = 260 + 3 * math.sin(2 * math.pi * t / 6.0)
    power = 70 + 6 * math.sin(2 * math.pi * t / 5.5)
    size = 1 + 0.03 * math.sin(2 * math.pi * t / 8.0)
    return [
        Beam(power, x, y, 110 * size, 66 * size, -0.52),
        Beam(12.0, x + 42, y - 30, 40, 36),
    ]


def _moving_beam(t: float) -> list["Beam"]:
    from cameras.simulated.camera import Beam

    turn = 2 * math.pi * t / LIVE_VIDEO_S
    size = 68 + 14 * math.sin(2 * turn)
    x, y = 320 + 90 * math.sin(turn), 256 + 60 * math.sin(2 * turn)
    stretch = 1.35 + 0.25 * math.cos(turn)
    return [Beam(50.0, x, y, size * stretch, size, turn / 2)]


def _two_beams(_t: float) -> list["Beam"]:
    from cameras.simulated.camera import Beam

    return [
        Beam(72.0, 270, 250, 190, 150, 0.4),
        Beam(14.0, 470, 160, 110, 110),
    ]


def _overview() -> "QImage":
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QPainter

    with _stage((1536, 880), _tilted_beams) as stage:
        window = stage.window
        window.image_view.zoom_by(2.4)
        stage.wait(22.0)  # fills the plots
        picture = stage.picture()
        beam = _tilted_beams(0.0)[0]
        # the ends of the tilted beam's long axis, a little outside of its contour
        along = np.array([math.cos(beam.angle_rad), math.sin(beam.angle_rad)])
        first = stage.in_image(*(np.array([beam.x, beam.y]) - along * 0.62 * beam.d_x))
        second = stage.in_image(*(np.array([beam.x, beam.y]) + along * 0.72 * beam.d_x))
        source = _shown_copy(window, "Camera source")
        painter = QPainter(picture)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        power = window.power_column
        metrics = window.docks["metrics"]
        for number, place in enumerate(
            (
                source.mapTo(window, QPoint(source.width() - 45, source.height() // 2)),
                power.mapTo(window, QPoint(power.width() - 8, 78)),
                first,
                second,
                metrics.mapTo(window, QPoint(75, 10)),
            ),
            start=1,
        ):
            _draw_number(painter, number, place)
        painter.end()
        return picture


def _surface_picture() -> "QImage":
    with _stage((1536, 880), _two_beams) as stage:
        stage.show_beside("height_map", "profile", (720, 460))
        stage.wait(4.0)
        return stage.picture()


def _live_video() -> list["QImage"]:
    from PySide6.QtWidgets import QAbstractButton

    with _stage((1360, 750), _moving_beam) as stage:
        window = stage.window
        gain = window.camera_controls.gain_selector
        stage.wait(2 * LIVE_VIDEO_S)  # fills the plots
        middle = stage.in_image(320, 256)
        copy = _shown_copy(window, "Camera gain")
        buttons = {
            button.text(): button.mapTo(window, button.rect().center())
            for button in copy.findChildren(QAbstractButton)
        }
        # single steps: each one restarts the fit
        steps: dict[float, Callable[[], object]] = {
            1.0: lambda: window.image_view.zoom_by(1.3),
            1.3: lambda: window.image_view.zoom_by(1.3),
            3.8: lambda: gain.set_and_trigger(1.25),
            4.8: lambda: gain.set_and_trigger(1.5),
            7.5: lambda: gain.set_and_trigger(1.0),
            10.0: lambda: window.image_view.zoom_by(1 / 1.3),
            10.3: lambda: window.image_view.zoom_by(1 / 1.3),
        }

        def act(t: float, painter: "QPainter") -> None:
            if t in steps:
                steps[t]()
            to_plus = _smooth((t - 2.4) / 1.0)
            to_minus = _smooth((t - 6.2) / 0.8)
            back = _smooth((t - 8.6) / 1.0)
            place = middle + (buttons["+"] - middle) * (to_plus - back)
            place += (buttons["−"] - buttons["+"]) * (to_minus - back)
            pressed = any(0 <= t - step < 0.35 for step in steps)
            _draw_mouse(painter, place, pressed)

        return stage.record(LIVE_VIDEO_S, act)


def _surface_video() -> list["QImage"]:
    from PySide6.QtCore import QPoint

    with _stage((1060, 640), _two_beams) as stage:
        window = stage.window
        window.sidebar.toggle_button.click()
        stage.show_beside("height_map", "profile_max", (520, 480))
        panel = window.height_map_panel
        stage.wait(4.0)
        elevation, azimuth = panel.view_angles
        canvas = panel.canvas
        middle = canvas.mapTo(window, canvas.rect().center())

        def act(t: float, painter: "QPainter") -> None:
            turn = math.sin(2 * math.pi * t / ROTATION_VIDEO_S)
            tilt = math.sin(4 * math.pi * t / ROTATION_VIDEO_S)
            panel._set_view(elevation + 8 * tilt, azimuth - 70 * turn)
            _draw_mouse(
                painter, middle + QPoint(round(90 * turn), round(20 * tilt)), True
            )

        return stage.record(ROTATION_VIDEO_S, act)


def _shown_copy(window: "MainWindow", caption: str) -> "QWidget":
    """The setting with this caption in the sidebar's Important section."""
    from PySide6.QtWidgets import QLabel

    for copy in window.important.copies:
        if any(label.text().startswith(caption) for label in copy.findChildren(QLabel)):
            return copy
    raise LookupError(f"{caption} is not in the Important section")


def _smooth(fraction: float) -> float:
    """From 0 to 1 with a soft start and end."""
    fraction = min(max(fraction, 0.0), 1.0)
    return fraction * fraction * (3 - 2 * fraction)


def _draw_mouse(painter: "QPainter", place: "QPoint", pressed: bool) -> None:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QColor, QPen, QPolygon

    if pressed:
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor("#ffb347"), 2))
        painter.drawEllipse(place, 10, 10)
    arrow = ((0, 0), (0, 17), (4, 13), (7, 19), (10, 18), (7, 12), (12, 12))
    painter.setPen(QPen(Qt.GlobalColor.black, 1))
    painter.setBrush(Qt.GlobalColor.white)
    painter.drawPolygon(QPolygon([place + QPoint(x, y) for x, y in arrow]))


def _draw_number(painter: "QPainter", number: int, place: "QPoint") -> None:
    """A numbered circle that the README's caption refers to."""
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QColor, QPen

    painter.setPen(QPen(Qt.GlobalColor.white, 2))
    painter.setBrush(QColor("#1d3557"))
    painter.drawEllipse(place, 13, 13)
    font = painter.font()
    font.setPixelSize(15)
    font.setBold(True)
    painter.setFont(font)
    area = QRect(place.x() - 13, place.y() - 13, 26, 26)
    painter.drawText(area, Qt.AlignmentFlag.AlignCenter, str(number))


def _pixels(picture: "QImage") -> np.ndarray:
    """The picture as an 8-bit BGRA array, as OpenCV saves it."""
    from PySide6.QtGui import QImage

    shown = picture.convertToFormat(QImage.Format.Format_RGB32)
    pixels = np.frombuffer(shown.constBits(), np.uint8)
    pixels = pixels.reshape(shown.height(), shown.width(), 4).copy()
    pixels[..., 3] = 255
    return pixels


def _save(path: Path, made: "QImage | list[QImage]") -> None:
    import cv2

    if isinstance(made, list):
        animation = cv2.Animation()
        animation.frames = [_pixels(picture) for picture in made]
        animation.durations = [1000 // VIDEO_FPS] * len(made)
        options = [cv2.IMWRITE_WEBP_QUALITY, VIDEO_QUALITY]
        saved = cv2.imwriteanimation(str(path), animation, options)
    else:
        saved = made.save(str(path))
    if not saved:
        raise OSError(f"{path} could not be saved")


if __name__ == "__main__":
    raise SystemExit(main())
