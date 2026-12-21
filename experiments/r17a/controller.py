"""Only task text, calibration and live sensor readings enter these policies."""
from dataclasses import replace
import re

import numpy as np

from registration import basis, valid
from sight import candidates
from skill import LOOK, move, transfer
from measure import scan_box


def placement_input(cal, slot, yaw_offset_deg):
    """Rotate the planned hand orientation about the selected opening."""
    row, col = divmod(slot, 4)
    offset = np.array([col-1.5, row-2.5])*(cal.pitch_mm/1000)
    goal = cal.box + basis(cal.yaw) @ offset
    if yaw_offset_deg:
        # plan_place derives both position and orientation from the same grid.
        # Compensate its origin for this call only. Keep the rim measurement intact.
        yaw = cal.yaw + np.deg2rad(yaw_offset_deg)
        cal = replace(cal, yaw=yaw, box=tuple(goal - basis(yaw) @ offset))
    return cal, goal.tolist()


def single(prior, slot, mode, views, contrast=None, yaw_offset_deg=0):
    rim = yield from scan_box("empty", prior, views=views)
    step = dict(slot=slot, held=False, rim=rim, rim_time=rim["times"][-1], status="rim_unclear")
    if contrast is not None:
        step.update(contrast=contrast, yaw_offset_deg=yaw_offset_deg)
    if rim["reason"] != "ok":
        return [step]
    cal = replace(prior, box=prior.box if mode == "prior" else tuple(rim["box"]), yaw=rim["yaw"])
    if contrast is not None:
        cal, step["goal_m"] = placement_input(cal, slot, yaw_offset_deg)
    desk = yield move("desk", LOOK, .023, 1.4, .5, True)
    options = candidates(desk, prior) if valid(desk, step["rim_time"], True) else []
    step.update(frame=desk.time, options=options, box_used=cal.box, yaw_used=cal.yaw)
    if len(options) != 1 or not options[0]["cap"]:
        return [dict(step, status="unclear")]
    step.update(estimate=options[0], color=options[0]["color"])
    step.update((yield from transfer(desk, options[0], cal, slot, step, extension=cal.extension)))
    return [step]


def verdict(cap, standing_mm):
    if not cap or cap["distance_m"] > .004:
        return "unknown"
    if abs(cap["xyz"][2] - standing_mm/1000) < .006:
        return "normal_height"
    if .203 < cap["xyz"][2] < .219 and -1.05 < cap["yaw"] < -.50:
        return "straighten"
    return "unknown"


def lesson(chapter, instruction, mode, delay, prior, views=2, contrast=None, yaw_offset_deg=0):
    if chapter == 2:
        from sorting import sort
        return (yield from sort(prior))
    if chapter != 1:
        raise ValueError("未知实验编号")
    slot = int(re.search(r"(\d+) 号空位", instruction)[1])
    return (yield from single(prior, slot, mode, views, contrast, yaw_offset_deg))
