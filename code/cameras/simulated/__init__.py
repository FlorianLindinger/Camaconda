"""Simulated test beam (no camera needed). Settings in settings.py."""

from cameras.simulated.benchmark import BenchmarkCamera
from cameras.simulated.camera import (
    SIMULATED_KEY,
    Beam,
    FrameRenderer,
    SimulatedBeamCamera,
    scenario_beams,
    write_test_video,
)

__all__ = [
    "SIMULATED_KEY",
    "Beam",
    "BenchmarkCamera",
    "FrameRenderer",
    "SimulatedBeamCamera",
    "scenario_beams",
    "write_test_video",
]
