"""The Calc panel: single-lens imaging (distances, magnification, object-plane pixel)."""

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget
from src.analysis.optics import (
    ThinLensImage,
    thin_lens_focal_length,
    thin_lens_for_magnification,
    thin_lens_for_track,
    thin_lens_image,
    thin_lens_object,
)
from src.gui.qt_helpers import Dropdown, FloatSelector

# what is known -> (the two inputs shown, solver)
_MODES: dict[str, tuple[tuple[str, str], Callable[[float, float], list[ThinLensImage]]]]
_MODES = {
    "f and lens → object": (
        ("focal", "object"),
        lambda f, s_o: [thin_lens_image(f, s_o)],
    ),
    "f and lens → image": (
        ("focal", "image"),
        lambda f, s_i: [thin_lens_object(f, s_i)],
    ),
    "Lens → object and lens → image": (
        ("object", "image"),
        lambda s_o, s_i: [thin_lens_focal_length(s_o, s_i)],
    ),
    "f and object → image": (("focal", "track"), thin_lens_for_track),
    "f and magnification": (
        ("focal", "magnification"),
        lambda f, m: [thin_lens_for_magnification(f, m)],
    ),
}


class LensCalculatorPanel(QWidget):
    """Thin-lens imaging from any two of focal length, distances and magnification.

    ``camera_pixel_um`` returns the camera's current pixel size (None: unset), used
    until a pitch is typed into the panel.
    """

    def __init__(self, camera_pixel_um: Callable[[], float | None]) -> None:
        super().__init__()
        self._camera_pixel_um = camera_pixel_um
        self.mode = Dropdown(
            _MODES, lambda _v: self.refresh(), label="Known"
        )  # fmt: skip
        self.mode.setObjectName("calc_mode")

        def selector(name: str, label: str, start: float, low: float) -> FloatSelector:
            widget = FloatSelector(
                lambda _v: self.refresh(), start_value=start, min_float=low,
                max_float=1e7, step=1.0, decimals=2, label=label,
            )  # fmt: skip
            widget.setObjectName(f"calc_{name}")
            return widget

        self.inputs = {
            "focal": selector("focal_length_mm", "Focal length f [mm]", 100.0, -1e6),
            "object": selector("object_distance_mm", "Lens → object [mm]", 150.0, 0.0),
            "image": selector("image_distance_mm", "Lens → image [mm]", 300.0, -1e7),
            "track": selector("object_to_image_mm", "Object → image [mm]", 450.0, 0.0),
            "magnification": selector("magnification", "Magnification |M|", 2.0, 0.0),
        }
        self.inputs["focal"].setToolTip("Positive for a converging lens")
        self.inputs["object"].setToolTip("The beam plane you want to measure")
        self.inputs["image"].setToolTip(
            "Where the camera sensor sits; negative: virtual image"
        )
        self.inputs["track"].setToolTip("Beam plane to camera sensor; at least 4f")
        self.pixel = FloatSelector(
            lambda _v: self.refresh(), start_value=0.0, min_float=0.0, max_float=1e4,
            step=0.1, decimals=3, label="Camera pixel [µm] (0: camera's)",
        )  # fmt: skip
        self.pixel.setObjectName("calc_camera_pixel_um")
        self.result = QLabel()
        self.result.setTextFormat(Qt.TextFormat.RichText)
        self.result.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        note = QLabel(
            "Thin lens: 1/f = 1/s<sub>o</sub> + 1/s<sub>i</sub>, magnification "
            "M = −s<sub>i</sub>/s<sub>o</sub>. Place the camera at s<sub>i</sub>. "
            "To measure in the object plane, enter the object-plane pixel as the "
            "pixel size."
        )
        note.setWordWrap(True)
        layout = QVBoxLayout(self)
        for widget in (self.mode, *self.inputs.values(), self.pixel):
            layout.addWidget(widget)
        layout.addWidget(self.result)
        layout.addWidget(note)
        layout.addStretch(1)
        self.refresh()

    def refresh(self) -> None:
        used, solve = _MODES.get(self.mode.get(), next(iter(_MODES.values())))
        for name, widget in self.inputs.items():
            widget.setVisible(name in used)
        try:
            solutions = solve(*(self.inputs[name].get() for name in used))
        except ValueError as error:
            self.result.setText(str(error))
            return
        pixel = self.pixel.get() or self._camera_pixel_um()
        blocks = [
            (f"<u>Solution {number}</u><br>" if len(solutions) > 1 else "")
            + _describe(image, pixel)
            for number, image in enumerate(solutions, 1)
        ]
        if not pixel:
            blocks.append("Set a pixel size for the object-plane pixel.")
        self.result.setText("<br><br>".join(blocks))

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self.refresh()  # the camera's pixel size may have changed meanwhile


# --- Private helpers ---


def _describe(image: ThinLensImage, pixel_um: float | None) -> str:
    kind = "real" if image.image_distance_mm > 0 else "virtual"
    magnification = image.magnification
    orientation = "inverted" if magnification < 0 else "upright"
    lines = [
        f"Focal length f: <b>{image.focal_length_mm:.4g} mm</b>",
        f"Lens → object s<sub>o</sub>: <b>{image.object_distance_mm:.4g} mm</b>",
        f"Lens → image s<sub>i</sub>: <b>{image.image_distance_mm:.4g} mm</b> ({kind})",
        f"Object → image: <b>{image.object_to_image_mm:.4g} mm</b>",
        (
            f"Magnification M: <b>{magnification:.4g}</b> "
            f"({orientation}, |M| = {abs(magnification):.4g})"
        ),
    ]
    if pixel_um:
        lines.append(
            f"One {pixel_um:g} µm camera pixel in the object plane: "
            f"<b>{image.object_pixel_um(pixel_um):.4g} µm</b>"
        )
    return "<br>".join(lines)
