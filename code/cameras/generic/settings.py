"""Generic OpenCV camera settings (webcams, UVC cameras, capture cards)."""

BIT_DEPTH = (
    None  # what 100 % means: None = from the data type (255 / 65535), or e.g. 12
)
# shortest DirectShow exposure (log2 of seconds: -13 = 1/8192 s), used the first time a
# camera type is seen; cameras that can't go this low use their own minimum
DIRECTSHOW_MIN_EXPOSURE = -13
BACKEND = None  # None = DirectShow on Windows, else automatic; or e.g. cv2.CAP_MSMF
