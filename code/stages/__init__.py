"""Translation stages for the M² measurement. See README.md "Adding a stage"."""

from stages.base import Stage, register_stage, stage_types
from stages.manual import ManualStage
from stages.simulated import SimulatedStage

__all__ = ["ManualStage", "SimulatedStage", "Stage", "register_stage", "stage_types"]
