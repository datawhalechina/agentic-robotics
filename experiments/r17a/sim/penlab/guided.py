"""Example caller for paired runs. The visual skill does not decide the task order."""
from dataclasses import dataclass

import numpy as np

from registration import valid
from skill import Calibration, SLIDE_ALLOWANCE, pose, transfer


@dataclass(frozen=True)
class Setup(Calibration):
    extension: float = SLIDE_ALLOWANCE
    compact: bool = False  # Archived runs predate the curved transfer.


def tracking(command, reading, step):
    """Propagate measured and commanded FK to the same assumed tip, not the real pen."""
    p, r = pose(command.target, "dex1_base_link")
    measured, rotation = pose(reading.joints, "dex1_base_link")
    tip = np.array(step["offset"])-[0., 0., .077*step["estimate"]["cap"]]
    residual = 1000*(measured-p+(rotation-r)@tip)
    shift = 1000*((reading.joints[8]-reading.joints[7])/2-step["offset"][1])
    return dict(name=command.name, time=reading.time, tip_delta_mm=residual.tolist(),
                gap_mm=reading.gap*1000, lateral_mm=shift,
                suspect=bool(np.linalg.norm(residual) > .6 or abs(shift) > .6
                             or not .013 <= reading.gap <= .017))


def guarded(obs, estimate, cal, slot, step):
    program = transfer(obs, estimate, cal, slot, step, crowded=True, pause=True,
                       extension=cal.extension)
    step["feedback"] = []
    try:
        command = next(program)
    except StopIteration as done:
        return done.value
    while True:
        last_time = obs.time
        obs = yield command
        if not valid(obs, last_time, False):
            program.close()
            return dict(step, status="feedback_invalid")
        if command.name in ("release", "retreat") and min(obs.joints[7:]) <= .005:
            program.close()
            return dict(step, status="opening_unconfirmed")
        if command.name in ("turn", "align", "mouth", "guide", "square", "above", "insert"):
            check = tracking(command, obs, step)
            step["feedback"].append(check)
            if check["suspect"]:
                program.close()
                return dict(step, status="tracking_stop")
        if command.name == "retreat":
            step["retreat_time"] = obs.time
        try:
            command = program.send(obs)
        except StopIteration as done:
            return done.value
