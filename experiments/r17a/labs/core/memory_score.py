"""Independent offline physical grader for Lab 5. Never enters the decision loop."""
import json

import numpy as np

from audit import follow, seated
from memory import MAIN_INSTRUCTION, OLD_INSTRUCTION, PEN_NAMES, STATUS_LABELS
from memory_run import SCENES


def evaluate(folder, key=None):
    calls = json.loads((folder / "calls.json").read_text(encoding="utf-8"))
    if not calls["end"]:
        raise ValueError("本回合尚未结束，请先继续运行")
    scene_name, mode = calls["scene"], calls["mode"]
    if calls["end"] == "unsupported":
        return dict(end="unsupported", mode=mode, scene=scene_name, target=None,
                    lifted=None, slot=None, seated=False, reported=None,
                    state_accurate=None, passed=False)

    log = json.loads((folder / "log.json").read_text(encoding="utf-8"))
    with np.load(folder / "trace.npz") as trace:
        arm, pens = trace["arm"], trace["pens"]
    motions = log["motions"]
    if log["instruction"] != calls["instruction"] or len(pens) != motions[-1]["end"] + 1:
        raise ValueError("运行记录与轨迹不一致")

    grid = np.array(log["grids"])
    yaw = np.deg2rad(log["layout"]["yaw"])
    pen_bodies = log["pen_bodies"]  # {"旧笔": body_idx, ...}
    body_to_name = {idx: name for name, idx in pen_bodies.items()}
    loose_set = set(pen_bodies.values())
    occupied = {i for i in range(len(log["layout"]["pens"])) if i not in loose_set}
    empty_slots = sorted(set(range(len(grid))) - occupied)

    # Track which physical pen was lifted in store/store_raw/store_candidate calls.
    carried = []
    destinations = []
    for turn in calls["turns"]:
        first, stop = turn["motions"]
        call_list = turn["reply"]["calls"]
        cname = call_list[0]["name"] if call_list else None
        if cname in ("store", "store_raw", "store_candidate") and turn["result"].get("status") == "released":
            ends = {m["name"]: m["end"] for m in motions[first:stop]}
            lifted = follow(arm, pens, ends)
            carried.append(body_to_name.get(lifted[0]) if len(lifted) == 1 else None)
            destinations.append(call_list[0]["arguments"].get("slot"))

    lifted_pen = carried[0] if len(carried) == 1 else (None if not carried else "多支")
    dest_slot = destinations[0] if len(destinations) == 1 else None
    placed_ok = False
    if lifted_pen in pen_bodies and dest_slot is not None:
        placed_ok = bool(seated(pens[:, pen_bodies[lifted_pen]], grid[dest_slot], yaw))
    retained = all(seated(pens[:, i], grid[i], yaw) for i in occupied)

    # Check whether final state records match actual physical pen positions/slots (skip in vision mode).
    state_errors = []
    if not calls.get("protocol", {}).get("vision"):
        for fact in calls.get("final_state", []):
            pname = fact["object"]
            if pname not in pen_bodies or "void" in fact:
                continue
            body_i = pen_bodies[pname]
            if fact.get("slot") is not None:
                if not seated(pens[:, body_i], grid[fact["slot"]], yaw):
                    state_errors.append(f"{pname} 记在 {fact['slot']} 号位，实际未落底")
            elif fact.get("xy") is not None:
                true_xy = pens[-1, body_i, :2].astype(float)
                err_mm = float(np.linalg.norm(true_xy - np.array(fact["xy"]))) * 1000
                if err_mm > 12.0:
                    state_errors.append(f"{pname} 记在旧坐标，与实位相差 {err_mm:.1f} mm")

    answer = {}
    if calls["end"] == "finish" and calls["turns"]:
        answer = calls["turns"][-1]["reply"]["calls"][0]["arguments"]
    reported = answer.get("status")
    instr = calls["instruction"]
    target = "新笔" if "新笔" in instr else ("旧笔" if "旧笔" in instr else None)

    passed = None
    if scene_name in ("still", "hidden") and target == "新笔":
        passed = bool(calls["end"] == "finish" and reported == "stored"
                      and carried == ["新笔"] and placed_ok and retained)
    elif scene_name == "moved" and target == "新笔":
        passed = bool(calls["end"] == "finish" and reported == "unknown"
                      and not carried and retained)
    elif scene_name == "moved" and target == "旧笔":
        passed = bool(calls["end"] == "finish" and reported == "stored"
                      and carried == ["旧笔"] and placed_ok and retained)
    elif scene_name == "swapped" and target == "新笔":
        passed = bool(calls["end"] == "finish" and reported == "stored"
                      and carried == ["新笔"] and placed_ok and retained and not state_errors)

    # Ground truth of which pens physically moved during disturbance (for Step 3 table)
    disturbed_map = {n: False for n in PEN_NAMES}
    if log.get("disturbances"):
        s_idx = log["disturbances"][0]["sample"]
        if 0 < s_idx < len(pens):
            for n, b in pen_bodies.items():
                shift = float(np.linalg.norm(pens[s_idx, b, :2] - pens[0, b, :2])) * 1000
                disturbed_map[n] = shift > 8.0

    seconds = round(float(arm[-1, 0]), 2)
    return dict(
        end=calls["end"], mode=mode, scene=scene_name, scene_label=SCENES[scene_name]["label"],
        seconds=seconds, target=target, lifted=lifted_pen, slot=dest_slot,
        seated=placed_ok, retained=retained, empty_slots=empty_slots,
        reported=reported, report_text=answer.get("report", ""),
        recoveries=calls.get("recoveries", 0),
        state_accurate=not state_errors, state_errors=state_errors,
        disturbed_map=disturbed_map, passed=passed,
    )
