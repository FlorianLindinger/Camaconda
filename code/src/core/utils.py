"""Small helpers shared by the whole app."""


def flip_y(y: float | None, height: float | None) -> float | None:
    """Pixel row ``y`` (0 at the top) as a height above the bottom row (0 at the bottom).

    Shown positions count upward from the image's bottom-left corner; arrays and
    overlays keep rows from the top. None passes through; ``height`` None keeps ``y``.
    """
    if y is None or height is None:
        return y
    return height - 1 - y


def com_port_sort_key(device: str) -> tuple[str, int]:
    """Sort key for port names: "COM2" before "COM10", also works for "/dev/ttyUSB0"."""
    prefix = device.rstrip("0123456789")
    number = device[len(prefix) :]
    return (prefix, int(number) if number else -1)
