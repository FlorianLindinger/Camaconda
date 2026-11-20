"""Simulated test beam (no camera needed). Settings in settings.py."""

from cameras.simulated.camera import (
    SIMULATED_KEY,
    Beam,
    FrameRenderer,
    SimulatedBeamCamera,
    m2_test_diameter_px,
    scenario_beams,
    set_stage_position,
    write_test_video,
)
from cameras.simulated.settings import *  # noqa: F403

__all__ = [
    "SIMULATED_KEY",
    "Beam",
    "FrameRenderer",
    "SimulatedBeamCamera",
    "m2_test_diameter_px",
    "scenario_beams",
    "set_stage_position",
    "write_test_video",
]
