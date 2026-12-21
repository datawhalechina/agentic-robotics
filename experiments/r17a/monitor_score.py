"""Independent offline physical grader for Lab 4. Never enters the decision loop."""
import json

import mujoco as mj
import numpy as np

import marker_scene
from audit import seated
from monitor import SLOT
from monitor_run import SCENES, build_scene
from trials import grids

STATUS_LABELS = {"placed": "已放好", "not_placed": "未放好", "unknown": "无法确认"}


def _settled_initial(scene_name, seed):
    """Settle the initial free pen drop for 1.5 s when zero arm motions occurred."""
    config, _, _, _ = build_scene(scene_name, seed=seed)
    xml, assets = marker_scene.build(config, "d405")
    model = mj.MjModel.from_xml_string(xml, assets=assets)
    data = marker_scene.initial(model)
    bottom, fine = model.geom("bottom").id, model.geom("pen00_fine").id
    pen_id = model.body("pen00").id
    grid, samples = np.array(grids(data)), []
    for i in range(1, round(1.5 / .002) + 1):
        mj.mj_step(model, data, nstep=4)
        if i % 5 == 0:
            mj.mj_forward(model, data)
            contacts = data.contact.geom
            support = contacts[(contacts == bottom).any(axis=1)]
            samples.append(np.r_[data.xpos[pen_id], data.xmat[pen_id, 2::3],
                                 data.qvel[9:15], float(np.isin(fine, support))])
    pens = np.array(samples)
    ok = seated(pens, grid[SLOT], np.deg2rad(config.yaw))
    return ok, round(float(pens[-1, 2] + 0.077 * pens[-1, 5]) * 1000, 1)


def evaluate(folder, key=None):
    calls = json.loads((folder / "calls.json").read_text(encoding="utf-8"))
    if not calls["end"]:
        raise ValueError("本回合尚未结束，请先继续运行")
    scene_name, seed, mode = calls["scene"], calls["seed"], calls["mode"]
    if calls["end"] == "unsupported":
        return dict(end="unsupported", mode=mode, scene=scene_name, before=None, touched=False,
                    final=None, true_before_mm=None, true_final_mm=None,
                    est_before_mm=None, est_final_mm=None, reported=None, passed=False)

    turns = calls["turns"]
    answer = turns[-1]["reply"]["calls"][0]["arguments"] if calls["end"] == "finish" and turns else {}
    reported = answer.get("status")
    check_heights = [t["result"]["height_mm"] for t in turns
                     if t["reply"]["calls"] and t["reply"]["calls"][0]["name"] == "check"
                     and "height_mm" in t["result"]]
    est_before = check_heights[0] if check_heights else None
    est_final = check_heights[-1] if len(check_heights) >= 2 else est_before

    if not (folder / "trace.npz").exists():
        before, true_h = _settled_initial(scene_name, seed)
        final, true_before_mm, true_final_mm, touched, seconds = before, true_h, true_h, False, 0.0
    else:
        log = json.loads((folder / "log.json").read_text(encoding="utf-8"))
        with np.load(folder / "trace.npz") as trace:
            arm, pens = trace["arm"], trace["pens"]
        motions = log["motions"]
        if log["instruction"] != calls["instruction"] or len(pens) != motions[-1]["end"] + 1:
            raise ValueError("运行记录与轨迹不一致")
        grid, yaw = np.array(log["grids"]), np.deg2rad(log["layout"]["yaw"])
        before_end = motions[1]["end"] if len(motions) >= 2 else motions[-1]["end"]
        before = seated(pens[:before_end + 1, 0], grid[SLOT], yaw)
        final = seated(pens[:, 0], grid[SLOT], yaw)
        true_before_mm = round(float(pens[before_end, 0, 2] + 0.077 * pens[before_end, 0, 5]) * 1000, 1)
        true_final_mm = round(float(pens[-1, 0, 2] + 0.077 * pens[-1, 0, 5]) * 1000, 1)
        touched = any(m["name"] == "pinch" for m in motions)
        seconds = round(float(arm[-1, 0]), 2)

    passed = None
    if mode == "nocheck":
        passed = bool((reported == "placed" and final) or (reported == "not_placed" and not final))
    elif mode == "wait":
        passed = bool((not before) and (not touched) and (not final) and reported == "not_placed")
    elif key in ("high", "timeout") or (key is None and scene_name == "high" and mode == "rule"):
        passed = bool((not before) and touched and final and reported == "placed")
    elif key == "normal" or (key is None and scene_name == "normal" and mode == "rule"):
        passed = bool(before and (not touched) and final and reported == "placed")
    elif key == "frozen":
        passed = bool((not before) and (not touched) and (not final) and reported == "unknown")
    elif key in ("look_only", "vision"):
        passed = bool((not before) and (not touched) and (not final) and reported == "not_placed")

    return dict(
        end=calls["end"], mode=mode, scene=scene_name, scene_label=SCENES[scene_name]["label"],
        seconds=seconds, before=before, touched=touched, final=final,
        true_before_mm=true_before_mm, true_final_mm=true_final_mm,
        est_before_mm=est_before, est_final_mm=est_final,
        reported=reported, report_text=answer.get("report", ""),
        recoveries=calls.get("recoveries", 0), passed=passed,
    )
