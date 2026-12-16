"""Settings of the simulated test beam (powers in % of the 0-100 % span, sizes in pixels)."""

WIDTH = 640
HEIGHT = 512
FPS = 30.0
SEED = 0  # change for a different noise pattern

SCENARIO_LENGTH_S = 24.0
MAIN_BEAM_PERCENT = 60.0
MAIN_BEAM_DIAMETER_PX = 40.0  # 1/e² diameter
MOVING_DIAMETER_RANGE_PX = (30.0, 55.0)
MOVING_MAX_ELLIPTICITY = 1.8  # long / short diameter
MOVING_PATH_FRACTION = (0.30, 0.25)  # amplitude of the path as fraction of width/height
RAMP_PEAK_PERCENT = 125.0
SMALL_BEAM_DIAMETER_PX = 6.0
SMALL_BEAM_PERCENT = 50.0
GHOST_PERCENT = 18.0  # 30 % of the main beam
GHOST_OFFSET_PX = (90.0, -40.0)
WEAK_BEAM_PERCENT = 8.0

TEMPORAL_NOISE_PERCENT = 1.0  # standard deviation, changes every frame
FIXED_NOISE_PERCENT = 0.4  # standard deviation of the fixed per-pixel pattern
GRADIENT_PERCENT = (5.0, 2.5)  # background change left->right, top->bottom
SPOT_COUNT = 6  # large warm/cold background spots
SPOT_MAX_PERCENT = 1.5
VIGNETTE_PERCENT = 1.0  # darker corners
HOT_PIXEL_COUNT = 12
HOT_PIXEL_PERCENT = 35.0
DRIFT_PERCENT = 0.6  # slow background drift over one scenario loop

# Power warning threshold in camera-scaled percent.
MAX_POWER_ALLOWED_PERCENT = 99.0
POWER_WARNING_ENABLED = True  # red banner, red window and system alert
POWER_MESSAGES_ENABLED = True  # "Power above ... %" messages in the output
