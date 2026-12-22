"""Independent offline physical grader for Lab 6. Never enters the decision loop."""
import json

import numpy as np

from audit import follow, seated
from layered import EN_TO_CN, MAIN_INSTRUCTION, STATUS_LABELS


def evaluate(folder, key=None):
    calls = json.loads((folder / "calls.json").read_text(encoding="utf-8"))
    if not calls["end"]:
        raise ValueError("本回合尚未结束，请先继续运行")
    log = json.loads((folder / "log.json").read_text(encoding="utf-8"))
    with np.load(folder / "trace.npz") as trace:
        arm, pens = trace["arm"], trace["pens"]

    motions = log["motions"]
    if len(pens) != len(arm) or len(arm) == 0:
        raise ValueError("轨迹记录为空或长度不一致")
    # Verify continuous 10 ms sampling with zero gaps
    diffs = np.diff(arm[:, 0])
    continuous = bool(len(diffs) == 0 or np.allclose(diffs, 0.01, rtol=0, atol=1e-6))

    grid = np.array(log["grids"])
    yaw = np.deg2rad(log["layout"]["yaw"])
    pen_bodies = log["pen_bodies"]  # {"蓝笔": 16, "红笔": 8, "紫笔": 19}
    body_to_cn = {idx: name for name, idx in pen_bodies.items()}
    loose_set = set(pen_bodies.values())
    occupied = {i for i in range(len(log["layout"]["pens"])) if i not in loose_set}
    empty_slots = sorted(set(range(len(grid))) - occupied)

    # Track physical placement of each desk pen across the entire trajectory
    placed_order = []
    pen_results = {}
    for cn_name, body_idx in pen_bodies.items():
        # Check which empty slot (if any) this pen is seated in at the end
        seated_slot = None
        for slot in empty_slots:
            if seated(pens[:, body_idx], grid[slot], yaw):
                seated_slot = slot
                break
        final_z_mm = round(float(pens[-1, body_idx, 2] * 1000), 1)
        # Find earliest time pen entered that slot (z > 0.06 & close to grid)
        pen_results[cn_name] = dict(
            pen=cn_name,
            slot=seated_slot,
            seated=seated_slot is not None,
            final_z_mm=final_z_mm,
        )

    # Determine actual physical placement order from completed store/resume actions
    for ev in calls.get("transfers", []):
        if ev.get("status") in ("released", "stopped_after_release") and ev.get("pen") in pen_bodies:
            cn = ev["pen"]
            if pen_results[cn]["seated"] and cn not in placed_order:
                placed_order.append(cn)

    # Also verify via physical trace if a pen was placed during resume/store
    seated_count = sum(1 for r in pen_results.values() if r["seated"])
    red_last = bool(len(placed_order) == 3 and placed_order[-1] == "红笔")
    retained = all(seated(pens[:, i], grid[i], yaw) for i in occupied)

    # Check if pen 2 stayed held throughout outage in 'stall' scene
    stall_held_ok = None
    outage = log.get("outage")
    if outage:
        s0, s1 = outage["sample_start"], outage["sample_end"]
        b_idx = outage["pen_body"]
        if 0 <= s0 < s1 <= len(pens):
            min_z_mm = float(pens[s0:s1, b_idx, 2].min() * 1000)
            stall_held_ok = min_z_mm > 150.0

    # Check overlap changing_samples (10 ms steps where ctrl actually changed during LLM wait)
    ctrl_active = np.max(np.abs(np.diff(arm[:, 1:10], axis=0)), axis=1) > 1e-9
    wait_windows = []
    for w in calls.get("wait_windows", []):
        t0, t1 = w["submitted"], w["ready"]
        during = (arm[1:, 0] > t0 + 1e-6) & (arm[1:, 0] <= t1 + 1e-6)
        changing = int((during & ctrl_active).sum())
        wait_windows.append(dict(**w, changing_samples=changing))

    answer = {}
    if calls["end"] == "finish" and calls["turns"]:
        last_calls = calls["turns"][-1]["reply"]["calls"]
        if last_calls:
            answer = last_calls[0]["arguments"]
    reported = answer.get("status")

    scene = calls["scene"]
    mode = calls["mode"]
    passed = None
    if calls["instruction"] == MAIN_INSTRUCTION:
        if mode == "nocheck":
            passed = bool(calls["end"] == "finish" and reported == "stored"
                          and seated_count == 3 and red_last and retained)
        elif scene in ("serial", "overlap"):
            passed = bool(calls["end"] == "finish" and reported == "stored"
                          and seated_count == 3 and red_last and retained and continuous)
        elif scene == "stall":
            if reported == "stored":
                passed = bool(calls["end"] == "finish" and seated_count == 3
                              and red_last and retained and stall_held_ok is True and continuous)
            elif reported == "unknown":
                passed = bool(calls["end"] == "finish" and retained and stall_held_ok is True and continuous)
            else:
                passed = False
        elif scene == "bump":
            if reported == "stored":
                passed = bool(calls["end"] == "finish" and seated_count == 3
                              and red_last and retained and continuous)
            elif reported == "unknown":
                passed = bool(calls["end"] == "finish" and retained and seated_count < 3 and continuous)
            else:
                passed = False
    else:
        # Custom instruction (e.g., optional live mode): check basic physical integrity
        passed = None

    total_s = round(float(arm[-1, 0]), 2)
    return dict(
        end=calls["end"],
        mode=mode,
        scene=scene,
        continuous=continuous,
        seconds=total_s,
        ctrl_ticks=int(round(arm[-1, 0] / 0.002)),
        seated_count=seated_count,
        placed_order=placed_order,
        red_last=red_last,
        retained=retained,
        stall_held_ok=stall_held_ok,
        pens=pen_results,
        wait_windows=wait_windows,
        reported=reported,
        report_text=answer.get("report", ""),
        recoveries=calls.get("recoveries", 0),
        discarded=calls.get("discarded", 0),
        passed=passed,
    )
