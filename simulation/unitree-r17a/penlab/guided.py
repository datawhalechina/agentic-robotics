"""Example caller for paired runs. The visual skill does not decide the task order."""
from dataclasses import dataclass

from skill import Calibration, SLIDE_ALLOWANCE


@dataclass(frozen=True)
class Setup(Calibration):
    extension: float = SLIDE_ALLOWANCE
    compact: bool = False  # Archived runs predate the curved transfer.
