"""Names, help and colors of the metrics that can be shown over time."""

from src import config

SIZE_PLOT_LABELS = {
    "fit_d_short": "Fit minor diameter",
    "fit_d_long": "Fit major diameter",
    "d4s_minor": "D4σ minor width",
    "d4s_major": "D4σ major width",
    "d4s_average": "D4σ average width",
    "d80": "D80",
}

#: long axis angle [°], counter-clockwise from horizontal; hidden until chosen
ANGLE_PLOT_LABELS = {
    "fit_angle": "Fit angle",
    "d4s_angle": "D4σ angle",
}

METRIC_LABELS = {
    "width": "Average fit width",
    "max": "Peak power",
    "mean": "Mean power",
    "sum": "ROI sum [k%]",
    "fit_x": "Fit center horizontal",
    "peak_x": "Peak pixel horizontal",
    "fit_y": "Fit center vertical",
    "peak_y": "Peak pixel vertical",
    "fit_error": "Gaussian fit error",
    **SIZE_PLOT_LABELS,
    **ANGLE_PLOT_LABELS,
}

#: shown at first, below each other: the first gets half of the height
DEFAULT_METRICS = ("max", "sum", "width")

#: related plots, placed next to each other by "Arrange"
METRIC_GROUPS = (
    ("max", "mean", "sum"),
    ("width", "fit_d_short", "fit_d_long"),
    ("d4s_minor", "d4s_major", "d4s_average", "d80"),
    ("fit_x", "fit_y"),
    ("peak_x", "peak_y"),
    ("fit_angle", "d4s_angle"),
    ("fit_error",),
)

#: hover text of the plot titles
METRIC_HELP = {
    "width": "Mean of the Gaussian fit's two 1/e² diameters.",
    "max": "Brightest pixel of the analyzed region.",
    "mean": "Mean of all pixels of the analyzed region.",
    "sum": config.ROI_SUM_UNIT_TOOLTIP,
    "fit_x": "Horizontal center of the Gaussian fit, from the left edge.",
    "fit_y": "Vertical center of the Gaussian fit, from the bottom edge.",
    "peak_x": "Horizontal position of the brightest pixel, from the left edge.",
    "peak_y": "Vertical position of the brightest pixel, from the bottom edge.",
    "fit_error": "Difference between the beam's shape and the Gaussian fit, relative to "
    "the beam: 0 % is a perfect Gaussian. Noise and background hardly count.",
    "fit_d_short": "Shorter 1/e² diameter of the Gaussian fit.",
    "fit_d_long": "Longer 1/e² diameter of the Gaussian fit.",
    "d4s_minor": "Shorter second-moment (ISO 11146) diameter.",
    "d4s_major": "Longer second-moment (ISO 11146) diameter.",
    "d4s_average": "Mean of the two second-moment (ISO 11146) diameters.",
    "d80": "Diameter of the circle around the centroid holding 80 % of the power.",
    "fit_angle": "Long axis of the Gaussian fit, counter-clockwise from horizontal.",
    "d4s_angle": "Long axis of the D4σ ellipse, counter-clockwise from horizontal.",
}

# Darker strokes on light plots, brighter strokes on dark plots.
METRIC_LINE_COLORS = {
    "width": ("#7139ad", "#bf91ff"),
    "max": ("#175ab3", "#62aaff"),
    "mean": ("#007b83", "#4ed9e3"),
    "sum": ("#2f753a", "#80d884"),
    "fit_x": ("#3443a8", "#8c9aff"),
    "fit_y": ("#a3266c", "#f083bb"),
    "peak_x": ("#af540e", "#ffa456"),
    "peak_y": ("#92700b", "#f4ce5e"),
    "fit_d_short": ("#794589", "#d693e9"),
    "fit_d_long": ("#9c3261", "#f47eac"),
    "d4s_minor": ("#147763", "#66d5b4"),
    "d4s_major": ("#4d751d", "#b0d975"),
    "d4s_average": ("#3c725d", "#83c9a8"),
    "d80": ("#ac4634", "#ff9a87"),
    "fit_angle": ("#5b4fa8", "#a89cff"),
    "d4s_angle": ("#2d6f7f", "#7fcadb"),
}
