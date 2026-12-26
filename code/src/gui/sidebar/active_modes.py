"""Sidebar "Active modes" section: on top, copies of display modes that are on."""

from collections.abc import Iterable

from pyapp.DONT_CHANGE.toolkit.choices import Checkbox
from pyapp.DONT_CHANGE.toolkit.sidebar import CollapsibleSection
from src.gui.per_camera import copy_hover_text


class ActiveModes:
    """Copies of the ``modes`` checkboxes that are on, shown first in the sidebar.

    A mode that changes what the image shows (e.g. two-photon correction) should be
    easy to notice and to switch off: its copy appears here while it is on. The
    section hides while no mode is on. Call ``sync`` after a mode changes.
    """

    def __init__(self, modes: Iterable[Checkbox]) -> None:
        self._pairs: list[tuple[Checkbox, Checkbox]] = []
        for original in modes:
            label = original.label.text() if original.label else original.objectName()
            # no object name: not saved, not listed under "Recently used"
            copy = Checkbox(original.set_and_trigger, label, restore_closed_state=False)
            copy_hover_text(original, copy)
            self._pairs.append((original, copy))
        self.section = CollapsibleSection(
            "Active modes",
            *(copy for _original, copy in self._pairs),
            tooltip="Display modes that are on; untick to switch one off",
        )
        self.section.hide()

    def sync(self) -> None:
        """Show the copy of each mode that is on; hide the section if none is."""
        for original, copy in self._pairs:
            on = original.get()
            copy.set(on)
            copy.setVisible(on)
        self.section.setVisible(any(original.get() for original, _ in self._pairs))
