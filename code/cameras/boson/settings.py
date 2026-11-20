"""FLIR Boson settings."""

# Raw values are Kelvin * 100. 0 % and 100 % of the power scale:
MAX_ALLOWED_TEMP_C = 140  # according to FLIR for normal use (high gain)
ZERO_FRACTION = 0.634  # raw value of 0 %, as fraction of the maximum (≈ background)
FULL_FRACTION = 0.80  # raw value of 100 %

WIDTH, HEIGHT = 640, 512  # Boson 640; use 320, 256 for a Boson 320
PIXEL_SIZE_UM = 12.0

# video device names that belong to a Boson (lower case)
DEVICE_NAME_HINTS = ("boson", "flir video")
# without a matching name, this many video devices are probed for 16-bit video
MAX_PROBED_DEVICES = 6
