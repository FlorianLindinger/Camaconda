"""The image shown while no camera sends frames: why, and what to do."""

import cv2
import numpy as np

IMAGE_SHAPE = (512, 640, 3)


def no_camera_image(title: str = "No Camera Selected", detail: str = "") -> np.ndarray:
    """Black image with ``title`` and smaller ``detail`` text below it.

    ``detail`` lines (separated by newlines) wrap at word boundaries to fit the image.
    """
    image = np.zeros(IMAGE_SHAPE, dtype=np.uint8)
    font = cv2.FONT_HERSHEY_SIMPLEX
    lines = [(title, 1.6, 4, (255, 255, 255))]
    max_width = image.shape[1] - 40
    for paragraph in detail.splitlines():
        lines += [
            (text, 0.6, 1, (190, 190, 190))
            for text in _wrap_text(paragraph, font, 0.6, 1, max_width)
        ]
    sizes = [
        cv2.getTextSize(text, font, size, width)[0] for text, size, width, _ in lines
    ]
    gap = 14
    y = (image.shape[0] - sum(h for _, h in sizes) - gap * (len(lines) - 1)) // 2
    for (text, size, width, color), (text_w, text_h) in zip(lines, sizes):
        y += text_h
        origin = ((image.shape[1] - text_w) // 2, y)
        cv2.putText(image, text, origin, font, size, color, width, cv2.LINE_AA)
        y += gap if text != title else 2 * gap
    return image


def no_camera_message(
    source: str, was_connected: bool, error: str = ""
) -> tuple[str, str]:
    """Text of the image shown without frames: why there are none, what to do."""
    if not source:
        return (
            "No Camera Selected",
            "Choose a camera below, or press Connect under Camera in the sidebar.",
        )
    reason = f"{error}\n" if error else ""
    if was_connected:
        hint = (
            "Reconnecting automatically when it is back. "
            "Check the cable and that no other program uses the camera."
        )
        return "Camera Disconnected", reason + hint
    hint = (
        "Retrying automatically. Close other programs using the camera, "
        "check the cable, or choose another camera."
    )
    return "Can't Open Camera", reason + hint


# --- Private helpers ---


def _wrap_text(
    text: str, font: int, size: float, width: int, max_width: int
) -> list[str]:
    lines: list[str] = []
    for word in text.split():
        candidate = f"{lines[-1]} {word}" if lines else word
        if lines and cv2.getTextSize(candidate, font, size, width)[0][0] <= max_width:
            lines[-1] = candidate
        else:
            lines.append(word)
    return lines
