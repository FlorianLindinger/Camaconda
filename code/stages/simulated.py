"""Simulated stage: moves the simulated camera's test beam through a focus (for M² tests)."""

import time

from cameras import simulated
from stages.base import Stage, register_stage


@register_stage
class SimulatedStage(Stage):
    name = "Simulated stage (with the Test video camera)"
    speed_mm_per_s = 200.0

    def __init__(self):
        self._start = self._target = 0.0
        self._move_start_time = 0.0

    def connect(self) -> None:
        simulated.set_stage_position(0.0)

    def move_to(self, position_mm: float) -> None:
        self._start = self.position_mm()
        self._target = float(position_mm)
        self._move_start_time = time.perf_counter()

    def is_moving(self) -> bool:
        return self.position_mm() != self._target

    def position_mm(self) -> float:
        travel = self._target - self._start
        elapsed = time.perf_counter() - self._move_start_time
        done = min(1.0, elapsed * self.speed_mm_per_s / abs(travel)) if travel else 1.0
        position = self._start + done * travel
        simulated.set_stage_position(position)
        return position

    def close(self) -> None:
        simulated.set_stage_position(None)
