"""No motor: the user moves the stage by hand and enters each position."""

from stages.base import Stage, register_stage


@register_stage
class ManualStage(Stage):
    name = "Manual (move by hand, enter position)"
    motorized = False

    def __init__(self):
        self._position = 0.0

    def move_to(self, position_mm: float) -> None:
        self._position = float(position_mm)  # the user did the moving

    def position_mm(self) -> float:
        return self._position
