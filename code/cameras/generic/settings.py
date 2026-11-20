"""Generic OpenCV camera settings (webcams, UVC cameras, capture cards)."""

BIT_DEPTH = (
    None  # what 100 % means: None = from the data type (255 / 65535), or e.g. 12
)
BACKEND = None  # None = DirectShow on Windows, else automatic; or e.g. cv2.CAP_MSMF
