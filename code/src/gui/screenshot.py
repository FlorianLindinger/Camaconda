"""Annotated screenshots: the visible panels with the measurement written below."""

from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter
from src import config
from src.analysis.processing import strip_html
from src.core.saving import timestamp
from src.core.state import Settings, Status


def screenshot_lines(
    status: Status,
    settings: Settings,
    camera: str,
    x_marker: tuple[float, float] | None = None,
    circle: tuple[float, float, float] | None = None,
    exposure: str = "",
) -> list[str]:
    """The text below a screenshot: app, time, camera, fit and the main settings.

    ``x_marker`` (x, y) and ``circle`` (x, y, diameter) are in image pixels, as shown
    in the app; None: not shown. ``exposure`` has its unit; empty: unknown.
    """
    pixel = settings.pixel_size_um
    scale, unit = (pixel, "µm") if pixel else (1.0, "px")
    markers = []
    if x_marker is not None:
        x, y = (f"{value * scale:.1f}" for value in x_marker)
        markers.append(f"X marker: H {x}, V {y} {unit}")
    if circle is not None:
        x, y, diameter = (f"{value * scale:.1f}" for value in circle)
        markers.append(f"Circle: H {x}, V {y}, diameter {diameter} {unit}")
    pixel_text = "unset" if pixel is None else f"{pixel:g} µm"
    lines = [
        f"{config.APP_NAME}   {timestamp()}   {camera}   {settings.label}".rstrip(),
        strip_html(status.fit_texts[0]) or "Fit: off",
        (
            f"Max shown: {status.image_range_percent[1]:.1f} %"
            if status.image_range_percent is not None
            else ""
        ),
        "   ".join(markers),
        (
            f"{f'Exposure: {exposure}   ' if exposure else ''}"
            f"FPS: {status.fps}   Background subtracted: "
            f"{settings.subtract_background}   Avgs. camera/fit: "
            f"{settings.camera_average_frames}/"
            f"{settings.analysis_average_frames}   Pixel size: {pixel_text}"
        ),
    ]
    return [line for line in lines if line]


def annotate(shot: QImage, lines: list[str], font: QFont) -> QImage:
    """``shot`` with ``lines`` written below it on a dark strip (11 pt ``font``)."""
    font = QFont(font)
    font.setPointSize(11)
    metrics = QFontMetrics(font)
    footer_h = metrics.lineSpacing() * len(lines) + 16
    image = QImage(shot.width(), shot.height() + footer_h, QImage.Format.Format_RGB32)
    image.fill(QColor("#101418"))
    painter = QPainter(image)
    painter.drawImage(0, 0, shot)
    painter.setFont(font)
    painter.setPen(QColor("white"))
    y = shot.height() + 8 + metrics.ascent()
    for line in lines:
        painter.drawText(10, y, line)
        y += metrics.lineSpacing()
    painter.end()
    return image
