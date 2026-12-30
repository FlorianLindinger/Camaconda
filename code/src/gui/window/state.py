"""What the window parts share: the state of the window that is not in a widget."""

from dataclasses import dataclass, field

from cameras import Camera, Source
from src.core.state import Status


@dataclass
class WindowState:
    """Values that several window parts read or change, all on the GUI thread.

    A part only needs a window with this object and the widgets it uses, so tests can
    run one without the full window. Values of a single part stay in that part.
    """

    #: False while the window is built: handlers that Qt or restored settings call then
    #: skip their widget updates
    ui_built: bool = False
    camera: Camera | None = None  # the connected one
    last_status: Status = field(default_factory=Status)
    #: found by the last search, by source key
    camera_sources: dict[str, Source] = field(default_factory=dict)
    recent_cameras: list[str] = field(default_factory=list)  # newest first
    disconnected_source: str | None = None  # the chosen camera, after it was lost
    paused_source: str = ""  # to connect again after "Disconnect"
    restore_background_on_connect: bool = False
    camera_image_shown: bool = False  # else: a message like "No Camera Selected"
    camera_view_pending: bool = (
        False  # the camera's saved view waits for its first frame
    )
    active_operations: set[str] = field(default_factory=set)  # they need the camera
    quality: tuple[str, str] | None = None  # quality problems: short text, details
    visible_docks: set[str] = field(default_factory=set)
    recent_labels: list[str] = field(default_factory=list)  # of saved files
    last_bottom_update: float = float("-inf")  # time.monotonic()
    last_range_update: float = float("-inf")  # time.monotonic()
    view_moving_until: float = 0.0  # time.perf_counter()
