"""What is drawn over an image: ruler, edge numbers and grid, and their texts."""

import math

import numpy as np
from PySide6.QtCore import QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from src import config
from src.analysis.processing import parse_color_to_rgb


def draw_image_ruler(
    painter: QPainter,
    rect: QRectF,
    um_per_screen_px: float,
    unit: str = "µm",
    pixel_size_um: float | None = None,
):
    """Draw a scale bar whose marked tick centers delimit the labeled length.

    ``unit``: "µm" (shown as mm from 1000 µm), or e.g. "px" with image pixels per
    screen pixel in ``um_per_screen_px``. ``pixel_size_um`` adds the length in camera
    pixels to a µm label.
    """
    if rect.isEmpty() or not um_per_screen_px:
        return
    length_um = _nice_length(
        config.RULER_TARGET_FRACTION * rect.width() * um_per_screen_px
    )
    start = QPointF(
        rect.left() + 0.04 * rect.width(), rect.bottom() - max(9, 0.05 * rect.height())
    )
    end = start + QPointF(length_um / um_per_screen_px, 0)
    if unit != "µm":
        label = f"{length_um:g} {unit}"
    elif length_um >= 1000:
        label = f"{length_um / 1000:g} mm"
    else:
        label = f"{length_um:g} µm"
    if unit == "µm" and pixel_size_um:
        label += f" = {length_um / pixel_size_um:.3g} px"
    painter.save()
    for color, width in ((QColor(0, 0, 0, 200), 6), (QColor("white"), 3)):
        pen = QPen(color)
        pen.setWidth(width)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        painter.setPen(pen)
        painter.drawLine(start, end)
        painter.drawLine(start - QPointF(0, 6), start + QPointF(0, 6))
        painter.drawLine(end - QPointF(0, 6), end + QPointF(0, 6))
    font = QFont(painter.font())
    font.setBold(True)
    painter.setFont(font)
    text_pos = QPointF(start.x(), start.y() - 10)
    painter.setPen(QColor(0, 0, 0, 220))
    painter.drawText(text_pos + QPointF(1, 1), label)
    painter.setPen(QColor("white"))
    painter.drawText(text_pos, label)
    painter.restore()


def draw_edge_numbers(
    painter: QPainter,
    screen: QRectF,
    image: QRectF,
    pixel_size_um: float | None = None,
    image_height: float | None = None,
):
    """Coordinates along the bottom and left edges of ``screen``.

    ``image`` is the part of the image (in image pixels) that ``screen`` shows.
    With ``pixel_size_um`` the numbers are distances from the image origin in µm,
    or in mm once the spacing reaches 1 mm; else image pixels.
    ``image_height`` (whole image, pixels): the origin is the bottom-left corner and
    vertical values grow upward; None counts from the top of ``image``'s frame.
    """
    if screen.isEmpty() or image.isEmpty():
        return
    painter.save()
    font = QFont(painter.font())
    font.setPointSize(7)
    painter.setFont(font)
    # the layout only changes with the view, so repaints reuse it (it takes most of
    # the time when computed for every frame)
    device = painter.device()
    key = (
        screen.getRect(),
        image.getRect(),
        pixel_size_um,
        image_height,
        font.key(),
        device.logicalDpiX() if device is not None else 0,
    )
    labels = _edge_label_cache.get(key)
    if labels is None:
        labels = _edge_labels(
            painter.fontMetrics(), screen, image, pixel_size_um, image_height
        )
        if len(_edge_label_cache) >= _EDGE_LABEL_CACHE_SIZE:
            _edge_label_cache.clear()
        _edge_label_cache[key] = labels
    shadow, white = QColor(0, 0, 0, 200), QColor("white")
    for text, shadow_point, point, tick in labels:
        painter.setPen(shadow)
        painter.drawText(shadow_point, text)
        painter.setPen(white)
        painter.drawText(point, text)
        painter.drawLine(*tick)
    painter.restore()


def draw_image_grid(
    painter: QPainter,
    image_rect: QRectF,
    count: int,
    visible_rect: QRectF | None = None,
    subdivisions: int = 1,
):
    """Draw a square grid with one-device-pixel lines inside the image.

    One line of each direction runs through the image center. ``count`` lines span the
    longer side (an even number gets one more, for the same number on both sides of the
    center); ``subdivisions`` splits each cell further (zoomed in), keeping the coarse
    lines in place.
    """
    if count <= 0:
        return
    draw_rect = (
        image_rect if visible_rect is None else visible_rect.intersected(image_rect)
    )
    if draw_rect.isEmpty():
        return
    subdivisions = max(1, subdivisions)
    spacing = max(image_rect.width(), image_rect.height()) / (count + 1)
    spacing /= subdivisions
    r, g, b = parse_color_to_rgb(config.GRID_COLOR)
    alpha = int(np.clip(config.GRID_ALPHA, 0.0, 1.0) * 255)
    pen = QPen(QColor(r, g, b, alpha))
    pen.setCosmetic(True)
    pen.setWidth(1)
    painter.save()
    painter.setPen(pen)
    # only the indices inside the drawn part (many lines when zoomed in)
    lines: list[QLineF] = []
    for axis in ("x", "y"):
        center, half, low, high = (
            (
                image_rect.center().x(),
                image_rect.width() / 2,
                draw_rect.left(),
                draw_rect.right(),
            )
            if axis == "x"
            else (
                image_rect.center().y(),
                image_rect.height() / 2,
                draw_rect.top(),
                draw_rect.bottom(),
            )
        )
        last = math.ceil(half / spacing - 1e-6) - 1  # the image edges get no line
        first = max(-last, math.ceil((low - center) / spacing))
        stop = min(last, math.floor((high - center) / spacing))
        for i in range(first, stop + 1):
            value = center + i * spacing
            if axis == "x":
                lines.append(QLineF(value, draw_rect.top(), value, draw_rect.bottom()))
            else:
                lines.append(QLineF(draw_rect.left(), value, draw_rect.right(), value))
    painter.drawLines(lines)  # one call: much faster than one per line
    painter.restore()


def distance_text(dx: float, dy: float, pixel_size_um: float | None) -> str:
    """ "123.4 px (Δx 100, Δy 72)", with µm values when the pixel size is known."""
    length = float(np.hypot(dx, dy))
    text = f"{length:.1f} px (Δx {abs(dx):.1f}, Δy {abs(dy):.1f})"
    if pixel_size_um:
        um = pixel_size_um
        text = (
            f"{length_text(length * um)} (Δx {length_text(abs(dx) * um)}, "
            f"Δy {length_text(abs(dy) * um)}) · " + text
        )
    return text


def length_text(um: float) -> str:
    """A length in µm with a fitting unit."""
    return f"{um / 1000:.3g} mm" if um >= 1000 else f"{um:.4g} µm"


# --- Private helpers ---


_EDGE_LABEL_CACHE_SIZE = 8  # edge number layouts kept (one per view and size)
# text, shadow and text position, tick
_EdgeLabel = tuple[str, QPointF, QPointF, tuple[QPointF, QPointF]]
_edge_label_cache: dict[tuple[object, ...], list[_EdgeLabel]] = {}


def _edge_labels(
    metrics: QFontMetrics,
    screen: QRectF,
    image: QRectF,
    pixel_size_um: float | None,
    image_height: float | None,
) -> list[_EdgeLabel]:
    """Text, shadow and text position, and tick of each ``draw_edge_numbers`` label."""
    labels: list[_EdgeLabel] = []
    um = pixel_size_um or 1.0
    # from here on in µm (or px without a pixel size); "scale": screen px per unit
    image = QRectF(
        image.x() * um, image.y() * um, image.width() * um, image.height() * um
    )
    # vertical value = top_value - scene y (top_value None: value = scene y)
    top_value = image_height * um if image_height is not None else None
    scale = screen.width() / image.width()
    # about one number per 70 screen pixels, at round pixel values
    step = _nice_length(70 / scale)
    if not pixel_size_um:
        step = max(step if scale < 70 else 1.0, 1.0)  # whole pixels
    divisor, suffix = (1000.0, " mm") if pixel_size_um and step >= 1000 else (1.0, "")
    if pixel_size_um and not suffix:
        suffix = " µm"
    for axis in ("x", "y"):
        if axis == "x":
            low, high = image.left(), image.right()
        elif top_value is None:
            low, high = image.top(), image.bottom()
        else:
            low, high = top_value - image.bottom(), top_value - image.top()
        value = np.ceil(low / step) * step
        first = True
        while value <= high:
            # the unit once per axis, on its first number
            text = f"{round(value / divisor, 9):g}" + (suffix if first else "")
            first = False
            if axis == "x":
                x = screen.left() + (value - image.left()) * scale
                point = QPointF(
                    x - metrics.horizontalAdvance(text) / 2,
                    screen.bottom() - metrics.descent() - 4,
                )
                tick = (QPointF(x, screen.bottom()), QPointF(x, screen.bottom() - 3))
            else:
                scene_y = value if top_value is None else top_value - value
                y = screen.top() + (scene_y - image.top()) * scale
                point = QPointF(screen.left() + 5, y + metrics.ascent() / 2 - 1)
                tick = (QPointF(screen.left(), y), QPointF(screen.left() + 3, y))
            labels.append((text, point + QPointF(1, 1), point, tick))
            value += step
    return labels


def _nice_length(value: float) -> float:
    """Largest 1, 2 or 5 times a power of ten that is <= value."""
    if value <= 0:
        return 1.0
    magnitude = 10 ** np.floor(np.log10(value))
    for step in (5, 2, 1):
        if step * magnitude <= value:
            return float(step * magnitude)
    return float(magnitude)
