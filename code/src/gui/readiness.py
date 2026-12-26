"""Dialog that lists what could spoil a measurement now and how to fix it."""

from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass

from cameras import Camera
from cameras.file_source import FileCamera
from pyapp.DONT_CHANGE.toolkit.buttons import Button
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QHideEvent, QShowEvent
from PySide6.QtWidgets import QDialog, QGridLayout, QLabel, QVBoxLayout, QWidget
from src.core.state import Settings


@dataclass(frozen=True)
class Check:
    """One line of the list; without ``problems`` it is fine."""

    key: str
    title: str
    problems: tuple[str, ...] = ()


def readiness_checks(
    flags: Mapping[str, list[str]],
    camera: Camera | None,
    settings: Settings,
    measured_sizes: Collection[str] = (),
    background_status: tuple[str, tuple[str, ...]] = ("Background subtraction", ()),
) -> list[Check]:
    """Sort the quality flags into checks that apply to ``camera`` and ``settings``.

    Parameters
    ----------
    flags
        From ``AcquisitionLoop.quality_flags``.
    camera
        The connected camera; without one only the connection is checked.
    settings
        Say which measurements run and whether the pixel size is known.
    measured_sizes
        Keys of the beam sizes measured now, such as "d80_px".
    background_status
        Correction and camera controls for the latest frame, if available.
    """
    general = list(flags.get("General", ()))

    def take(*parts: str) -> tuple[str, ...]:
        found = [r for r in general if any(part in r.casefold() for part in parts)]
        general[:] = [reason for reason in general if reason not in found]
        return tuple(found)

    connection = take("disconnected", "waiting for a frame", "no recent frame")
    if camera is None:
        return [Check("camera", "Camera connected", connection or ("No camera",))]
    offline = isinstance(camera, FileCamera)
    checks = [Check("camera", "Camera connected", connection)]
    failed = take("camera write failed")
    if not offline and (camera.exposure_unit or camera.gain_unit):
        checks.append(Check("controls", "Exposure and gain accepted", failed))
    checks.append(Check("saturation", "No saturated pixels", take("reached 100%")))
    background = take("background")
    if not offline:
        if not settings.subtract_background and not background:
            background = ("Background not subtracted",)
        title, warnings = background_status
        checks.append(Check("background", title, background + warnings))
    pixel = settings.pixel_size_um
    title = "Pixel size"
    if pixel:
        title += f" {pixel:g} µm"
        reference = camera.pixel_size_um
        source = "file" if offline else "camera"
        if not reference:
            title += f" — user setting, no {source} value"
        elif pixel != round(reference, 2):
            title += f" — override ({source} value {reference:g} µm)"
        else:
            title += f" — matches {source} value"
    unknown = () if pixel else ("Not set: sizes are in pixels only",)
    checks.append(Check("pixel_size", title, unknown))
    checks.append(Check("roi", "ROI inside the image", take("roi outside")))
    gaussian = list(flags.get("Gaussian", ()))
    filling = take("still filling") + tuple(r for r in gaussian if "filling" in r)
    checks.append(Check("averages", "Averages complete", filling))
    if settings.fit_enabled:
        fit = tuple(reason for reason in gaussian if reason not in filling)
        checks.append(Check("fit", "Gaussian fit reliable", fit))
    for key, title in (("d4s", "D4σ"), ("d80", "D80")):
        if any(size.startswith(key) for size in measured_sizes):
            problems = tuple(flags.get(title, ()))
            checks.append(Check(key, f"{title} reliable", problems))
    if general:
        checks.append(Check("other", "Other", tuple(general)))
    return checks


class ReadinessDialog(QDialog):
    """Stays open beside the window and follows the live state.

    Parameters
    ----------
    parent
        The main window.
    checks
        Returns the checks now.
    actions
        Button text and function for checks (by key) the user can fix here; shown
        while the check has problems.
    """

    def __init__(
        self,
        parent: QWidget,
        checks: Callable[[], list[Check]],
        actions: Mapping[str, tuple[str, Callable[[], object]]],
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Check Conditions")
        self.setMinimumWidth(440)
        self._checks = checks
        self._actions = actions
        self._shown: list[Check] | None = None
        self.summary = QLabel()
        self.summary.setStyleSheet("font-weight: 700;")
        self._rows = QWidget()
        layout = QVBoxLayout(self)
        layout.addWidget(self.summary)
        layout.addWidget(self._rows)
        layout.addStretch()
        self._timer = QTimer(self, interval=500)
        self._timer.timeout.connect(self.refresh)

    def refresh(self) -> None:
        """Show the checks if they changed."""
        checks = self._checks()
        if checks == self._shown:
            return
        self._shown = checks
        problems = sum(bool(check.problems) for check in checks)
        self.summary.setText(
            f"{problems} to look at" if problems else "Ready to measure"
        )
        rows = QWidget()
        grid = QGridLayout(rows)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setColumnStretch(1, 1)
        for row, check in enumerate(checks):
            mark = QLabel("⚠" if check.problems else "✓")
            color = "#f5a524" if check.problems else "#30a46c"
            mark.setStyleSheet(f"color: {color}; font-weight: 700;")
            text = QLabel("\n".join([check.title, *check.problems]))
            text.setWordWrap(True)
            grid.addWidget(mark, row, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(text, row, 1)
            if check.problems and check.key in self._actions:
                title, function = self._actions[check.key]
                grid.addWidget(Button(function, title), row, 2)
        layout = self.layout()
        assert layout is not None  # made above
        layout.replaceWidget(self._rows, rows)
        self._rows.hide()
        self._rows.deleteLater()
        self._rows = rows
        self.adjustSize()

    def showEvent(self, event: QShowEvent) -> None:
        self.refresh()
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event: QHideEvent) -> None:
        self._timer.stop()
        super().hideEvent(event)
