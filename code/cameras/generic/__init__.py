"""Any camera OpenCV can open: webcams, UVC/USB cameras, capture cards."""

from cameras.generic.camera import GenericCamera

__all__ = ["GenericCamera"]
