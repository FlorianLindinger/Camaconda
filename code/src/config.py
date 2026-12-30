"""Camaconda settings.

Change values here and restart. Everything you set in the GUI (widgets, pixel size, exposure,
...) is remembered on its own and doesn't need to be set here.
"""

import sys
from pathlib import Path

from PySide6.QtCore import QStandardPaths

APP_NAME = "Camaconda"


# ════════════════════════════════════════════════════════════════════════════════════════
#  Measurement
# ════════════════════════════════════════════════════════════════════════════════════════

CAMERA_RUN_REMINDER_S = 24 * 60 * 60
# wait before sending a camera-rejected exposure or gain again
CAMERA_CONTROL_RETRY_S = 1.0
# while a camera still sends frames from before an exposure or gain change, the next change
# waits for one valid frame, at most this long
CAMERA_CONTROL_HOLD_S = 0.5
# a new connection is measured once the GUI restored its exposure and gain, at the latest
# after this
CAMERA_RESTORE_TIMEOUT_S = 5.0
# connection retries start this often and slow down (doubling) to at most every MAX
CAMERA_RETRY_START_S = 0.1
CAMERA_RETRY_MAX_S = 2.0
# at the start, the camera connects once the search for cameras is over, at the latest
# after this
CAMERA_SEARCH_WAIT_MS = 5000
# read the next frame on a helper thread while one is processed (cameras may opt out)
CAMERA_READ_AHEAD = True
# reconnect when every read raised an error for this long (capped by the camera's
# reconnect_after_no_frames_s)
CAMERA_RECONNECT_AFTER_READ_ERRORS_S = 2.0


# ════════════════════════════════════════════════════════════════════════════════════════
#  Files
# ════════════════════════════════════════════════════════════════════════════════════════

SRC_DIR = Path(__file__).resolve().parent
CODE_DIR = SRC_DIR.parent

COMPILED: bool = getattr(sys, "frozen", False) or "__compiled__" in globals()

# The user's data; Qt also finds a Documents folder in OneDrive. DATA_DIR and CAMERA_DATA_DIR
# are replaced at the start if PyApp uses another folder, see src/gui/saved_state.py.
_location = QStandardPaths.StandardLocation
DATA_DIR = Path(QStandardPaths.writableLocation(_location.DocumentsLocation)) / APP_NAME
CAPTURES_DIR = DATA_DIR  # for relative capture paths
CAMERA_DATA_DIR = DATA_DIR / "cameras"  # calibration of each camera


# ════════════════════════════════════════════════════════════════════════════════════════
#  Look
# ════════════════════════════════════════════════════════════════════════════════════════

DEFAULT_COLORMAP = "Default"
DEFAULT_VISUAL_GAIN = 1.3  # brightness of the shown image, not the camera's gain
PERCENT_PER_KILOPERCENT = 1_000
ROI_SUM_UNIT_TOOLTIP = (
    "Sum of the camera-range percentages for all pixels in the analyzed region. "
    "1 k% (kilopercent) equals 1,000 percentage points, for example 10 pixels at 100%."
)

# sidebar
SIDEBAR_MAX_WIDTH_PX = 400  # wider only spreads the settings out
RECENT_SETTINGS = 5  # copies of the last changed settings in "Recently used" (default)
RECENT_LABELS = 10  # labels for saved files offered again
RECENT_SETTINGS_MAX = 20  # most selectable under Advanced
DEAD_PIXEL_UNDO_STEPS = 20  # changes "Undo Last Change" remembers
COLORMAP_HISTORY_DELAY_MS = 10 * 60 * 1000

GRID_COLOR = "gray"
GRID_ALPHA = 0.5  # 0 = invisible, 1 = solid
RULER_TARGET_FRACTION = 0.2  # scale bar length ≈ this fraction of the image width

SIMULATED_TEXT = "SIMULATED"  # stamped on images from test sources
SIMULATED_BAR_COLOR = "#ff69b4"  # power bar color while a test source runs

# fit ellipse: solid rim color under dashes of the second color (anti-aliased)
FIT_ELLIPSE_COLORS = ("black", "white")
# model-free size overlays (RGB), drawn over a black outline
D4S_OVERLAY_COLOR = (0, 220, 255)  # D4σ ellipse and centroid
D80_OVERLAY_COLOR = (255, 80, 255)  # D80 circle
# pixels at or above the saturation level (Display → Highlight saturated, Saturated at)
SATURATED_COLOR = (255, 255, 255)
# measured beam contours: (fraction of the peak above the baseline, RGB)
BEAM_CONTOURS = ((0.5, (255, 255, 255)), (0.135, (255, 160, 0)))  # FWHM, 1/e²
FIT_CENTER_COLOR_3D = (255, 60, 255)  # the lines of the 3D fit through its center
CONTOUR_LABELS = {0.5: "1/2", 0.135: "1/e²"}  # their marks on the power bar
# Widths of the lines drawn into the image, by the shorter side of its part on screen
# (start values): below this, every pixel is shown doubled, so lines can be half a camera pixel wide
HALF_PIXEL_LINES_BELOW_PX = 100
# from this on, lines are 2 px wide, and wider in proportion
DOUBLE_LINES_FROM_PX = 360
DOUBLE_OUTLINES_FROM_PX = 1440  # beam contours and the fit outline
# images with at least this many pixels are outlined at half resolution (much faster)
CONTOUR_HALF_RESOLUTION_PIXELS = 1_000_000
# only the largest of a level; noise can give thousands of islands
MAX_CONTOURS = 50
# per level of BEAM_CONTOURS: smaller islands are left out [camera px]. After the blur
# even a beam of one pixel has at least this size; a Gaussian's 13.5 % area is 2.9 x as large
MIN_CONTOUR_PIXELS = {0.5: 4, 0.135: 12}
HIGH_SIGNAL_PERCENT = 95.0  # signal near clipping: hints and shading in Metrics
# marks of the signal statistics on the power bar and on saved color images
STATISTIC_COLORS = {
    "min": "#4f8fff",
    "low": "#7cf2c8",  # 5th percentile
    "median": "#ff8ad8",  # white and orange are the beam contours
    "mean": "#9454ed",
    "high": "#ffda44",  # 95th percentile
    "peak": "#ff3b30",
}
# levels of the histogram beside the power bar: two camera values each in 8 bit, so every
# level holds equally many
POWER_HISTOGRAM_BINS = 128
# crosshairs across the image: RGB and dash length in px (0 = solid)
CROSSHAIR_STYLES = {
    "peak": ((255, 60, 60), 0),
    "centroid": (D4S_OVERLAY_COLOR, 12),
    "fit": ((255, 255, 255), 3),
}
# fit error text color: (from this error in %, color)
FIT_ERROR_THRESHOLDS = (5.0, 10.0, 15.0)  # yellow, orange, red [%]
FIT_ERROR_COLORS = ("white", "#ffdf38", "#ff9b42", "#ff4b4b")

# ROI rectangle
ROI_RECT_COLORS = ("red", "white")
ROI_RECT_THICKNESS = 2
ROI_RECT_DASH_PERIOD = 20
ROI_EDGE_GRAB_MARGIN_PX = 12  # how close to an edge/corner a click resizes the ROI
ROI_CORNER_GRAB_MARGIN_PX = 20

X_MARKER_SIZE_PX = 24
# zoomed out, markers keep at least this many screen pixels per image pixel of size
MARKER_MIN_SCREEN_SCALE = 1.5
CIRCLE_MARKER_DIAMETER_PX = 36
X_MARKER_THICKNESS = 2


# Camera timing (wait after opening, warn/reconnect without frames) is set per camera
# type: see Camera.wait_after_open_s and the other *_s attributes in cameras/base.py.


# ════════════════════════════════════════════════════════════════════════════════════════
#  Speed (only change if the GUI is too slow or too jumpy)
# ════════════════════════════════════════════════════════════════════════════════════════

# fit
FIT_MAX_RATE_HZ = 10.0
FIT_MAX_DIMENSION_PX = 160  # larger crops are shrunk before fitting
FIT_MAX_EVALUATIONS = 50
# a beam narrower than this in the shrunk image is fitted again in a crop around it: the
# averaged pixels widen it by 0.3 % at 16 px, but by 10 % at 2.5 px
FIT_MIN_BEAM_PX = 16
FIT_WORKER_RESTART_S = 10.0  # pause before the fit process is started again
FIT_WORKER_MAX_FAILURES = 5  # in a row; then fits stay in the app's own process

CONTOUR_MAX_RATE_HZ = 15.0  # beam contours measured per second at most
# beam sizes measured per second at most: they take longest on large images
D4S_MAX_RATE_HZ = 10.0
D80_MAX_RATE_HZ = 5.0

# metrics over time
METRICS_COLLECT_PERIOD_S = 1 / 30
METRICS_DEFAULT_HISTORY_S = 60
METRICS_AVERAGE_LINE_S = 1.0  # default window of the average line in the plots
METRICS_MAX_HISTORY_S = 24 * 3600  # longest selectable "History [s]"
# points kept per metric (~0.3 MB each); longer histories are sampled less often
# (20 min: every 1/30 s, 24 h: every 2.4 s)
METRICS_HISTORY_POINTS = 36_000
METRICS_PLOT_REFRESH_S = 1 / 30  # default refresh interval of the Metrics tab
METRICS_FIT_FRESHNESS_S = 0.75  # older fits don't count

# Threads of OpenCV: with one per core they cost several times the CPU time and are
# hardly faster, because most images are small for them.
OPENCV_THREADS = 4

# screen updates
PROFILE_PLOT_REFRESH_S = 1 / 30  # default redraw limit of the profile tabs
HEIGHT_MAP_REFRESH_S = 1 / 15  # default 3D redraw interval (the 3D tab changes it)
STATUS_UPDATE_PERIOD_S = 0.05  # title bar and power bar
QUALITY_UPDATE_PERIOD_S = 2.0  # measurement quality problems in the bars
INTERACTIVE_DISPLAY_REFRESH_S = 1 / 30  # main image while dragging something
INTERACTIVE_SIDE_PANEL_REFRESH_S = 0.25  # side panels while dragging something
ZOOM_SIDE_PANEL_REFRESH_S = 1.0  # side panels while the image is zoomed or moved
# main image while the 3D view is dragged (other panels wait until it is let go)
DRAG_3D_IMAGE_REFRESH_S = 0.1
INTERACTION_HOLD_S = 0.25  # "dragging" lasts this long after the last movement
BANNER_HOLD_S = 0.5  # a warning banner goes away only after its cause is gone this long
MINIMIZED_SLEEP_S = 0.25
MINIMIZED_CONNECTION_CHECK_S = 5.0  # minimized without reading: check the camera

# averaging of the shown frame rates
FPS_AVERAGING_FRAMES = 60
FIT_FPS_AVERAGING_FITS = 30

# recording
RECORDING_AVERAGE_BYTES = 256 * 1024**2  # rolling inputs and sums
RECORDING_QUEUE_BYTES = 256 * 1024**2  # queued image buffers, at least one frame
RECORDING_RESERVE_BYTES = 512 * 1024**2  # free space that ends a recording
RECORDING_QUEUE_FRAMES = 300  # frames waiting for the disk before frames get dropped
