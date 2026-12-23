"""Camera back ends. Importing this package registers all of them.

A video device goes to the type whose ``device_name_hints`` match its name; the type with
``is_fallback = True`` (``generic``) takes every device nobody else claimed.
To add a camera type, see README.md "Adding or changing a camera".
"""

# One folder per camera type (camera.py + settings.py). Add new ones to this list.
from cameras import (  # noqa: F401
    allied_vision,
    basler,
    dataray_wincam,
    file_source,
    flir_boson,
    flir_pointgrey,
    generic,
    genicam_gentl,
    hikmicro_mini2,
    ids_industrial,
    pylablib_scientific,
    seek_thermal_compactpro,
    simulated,
    thorlabs_scientific,
)
from cameras.aravis import AravisCamera
from cameras.base import (
    Camera,
    Source,
    camera_types,
    create_camera,
    discovery_errors,
    list_network_sources,
    list_sources,
    register_camera,
    usb_camera_name,
)

__all__ = [
    "AravisCamera",
    "Camera",
    "Source",
    "camera_types",
    "create_camera",
    "discovery_errors",
    "list_network_sources",
    "list_sources",
    "register_camera",
    "usb_camera_name",
]
