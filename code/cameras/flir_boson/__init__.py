"""FLIR Boson: video over USB, camera commands (FFC, serial number) over the COM port."""

from cameras.flir_boson.camera import (
    FULL_SCALE,
    ZERO_LEVEL,
    BosonCamera,
    find_video_index,
)

__all__ = ["FULL_SCALE", "ZERO_LEVEL", "BosonCamera", "find_video_index"]
