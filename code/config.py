"""Camaconda settings.

Change values here and restart. Everything you set in the GUI (widgets, pixel size, exposure,
...) is remembered on its own and doesn't need to be set here.
"""

from pathlib import Path

APP_NAME = "Camaconda"


# ════════════════════════════════════════════════════════════════════════════════════════
#  Measurement
# ════════════════════════════════════════════════════════════════════════════════════════

# "TOO MUCH POWER" banner above this. The camera defines 0 % and 100 %
# (FLIR Boson: 0 % ≈ background, 100 % = maximum allowed power).
MAX_POWER_ALLOWED_PERCENT = 100.0

RUN_SELF_CORRECTION_EVERY_S = 120  # camera's own bg correction (Boson FFC); 0 = off


# ════════════════════════════════════════════════════════════════════════════════════════
#  Files
# ════════════════════════════════════════════════════════════════════════════════════════

CODE_DIR = Path(__file__).resolve().parent

CAPTURES_DIR = CODE_DIR.parent / "captures"  # for relative capture paths

# this computer's data (not in git): GUI state, backgrounds and dead pixels per camera type
LOCAL_DATA_DIR = CODE_DIR / "local_data"
GUI_STATE_PATH = LOCAL_DATA_DIR / "gui_state.ini"
BACKGROUND_DIR = LOCAL_DATA_DIR / "backgrounds"  # one float32 TIFF per camera type
DEAD_PIXELS_PATH = LOCAL_DATA_DIR / "dead_pixels.json"
ICON_PATH = CODE_DIR / "gui" / "icon.png"


# ════════════════════════════════════════════════════════════════════════════════════════
#  Look
# ════════════════════════════════════════════════════════════════════════════════════════

DEFAULT_COLORMAP = "Jet + Gray"  # start value of the color map dropdown
POWER_BAR_WIDTH_PX = 64

GRID_COLOR = "gray"
GRID_ALPHA = 0.5  # 0 = invisible, 1 = solid
RULER_TARGET_FRACTION = 0.2  # scale bar length ≈ this fraction of the image width

SIMULATED_TEXT = "SIMULATED"  # stamped on images from test sources
SIMULATED_BAR_COLOR = "#ff69b4"  # power bar color while a test source runs

# fit ellipse: dashed line in two colors
FIT_ELLIPSE_COLORS = ("black", "white")
FIT_ELLIPSE_THICKNESS = 2
FIT_ELLIPSE_DASH_PERIOD = 20
FIT_ELLIPSE_ALPHA = 0.9
# fit error text color: (from this error in %, color)
FIT_ERROR_THRESHOLDS = (5.0, 10.0, 15.0)  # yellow, orange, red [%]
FIT_ERROR_COLORS = ("white", "#ffdf38", "#ff9b42", "#ff4b4b")
FIT_LIMIT_CENTER_MARGIN_PX = 0.5
FIT_LIMIT_WIDTH_MARGIN = 0.01  # fraction of a diameter limit

# ROI rectangle
ROI_RECT_COLORS = ("red", "white")
ROI_RECT_THICKNESS = 2
ROI_RECT_DASH_PERIOD = 20
ROI_EDGE_GRAB_MARGIN_PX = 12  # how close to an edge/corner a click resizes the ROI
ROI_CORNER_GRAB_MARGIN_PX = 20
ROI_VIEW_SUPERSAMPLE_BELOW_PX = 150  # ROIs smaller than this are shown with ...
ROI_VIEW_SUPERSAMPLE_FACTOR = 3  # ... pixels repeated this many times (sharper lines)

X_MARKER_SIZE_PX = 24
CIRCLE_MARKER_DIAMETER_PX = 36
X_MARKER_THICKNESS = 2


# ════════════════════════════════════════════════════════════════════════════════════════
#  Camera connection
# ════════════════════════════════════════════════════════════════════════════════════════

WAIT_AFTER_OPEN_S = 0.1  # before checking that a camera works
WARN_AFTER_NO_FRAMES_S = 1.0
RECONNECT_AFTER_NO_FRAMES_S = 5.0  # e.g. after the USB cable was pulled


# ════════════════════════════════════════════════════════════════════════════════════════
#  Speed (only change if the GUI is too slow or too jumpy)
# ════════════════════════════════════════════════════════════════════════════════════════

# fit
FIT_MAX_RATE_HZ = 10.0
FIT_MAX_DIMENSION_PX = 160  # larger crops are shrunk before fitting
FIT_MAX_EVALUATIONS = 50

# metrics over time
METRICS_COLLECT_PERIOD_S = 0.1
METRICS_MAX_HISTORY_S = 999  # longest selectable "History [s]"
METRICS_HISTORY_LENGTH = round(METRICS_MAX_HISTORY_S / METRICS_COLLECT_PERIOD_S)
METRICS_PLOT_REFRESH_S = 0.25  # refresh interval for the Metrics tab
METRICS_FIT_FRESHNESS_S = 0.75  # older fits don't count
METRICS_FIT_WARMUP_S = 0.25

# screen updates
PROFILE_PLOT_REFRESH_S = 0.2  # a Matplotlib redraw costs ~20-50 ms
HEIGHT_MAP_REFRESH_S = 0.25  # live 3D surface refresh interval
STATUS_UPDATE_PERIOD_S = 0.05  # title bar and power bar
IMAGE_VIEW_FIT_REFRESH_MS = 16
INTERACTIVE_DISPLAY_REFRESH_S = 1 / 30  # main image while dragging something
INTERACTIVE_SIDE_PANEL_REFRESH_S = 0.25  # side panels while dragging something
INTERACTION_HOLD_S = 0.25  # "dragging" lasts this long after the last movement
MINIMIZED_SLEEP_S = 0.25

# averaging of the shown frame rates
FPS_AVERAGING_FRAMES = 60
FIT_FPS_AVERAGING_FITS = 30

# recording
RECORDING_QUEUE_FRAMES = 300  # frames waiting for the disk before frames get dropped
