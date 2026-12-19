"""Offline checks for lesson 3. No access to these measurements during a decision."""
import json

import numpy as np

from audit import follow, LABEL, seated

COLORS = {"blue": "蓝笔", "purple": "紫笔", "red": "红笔"}


def evaluate(folder, task):
    calls = json.loads((folder/"calls.json").read_text())
    if not calls["end"]:
        raise ValueError("本回合尚未结束，请先继续运行")
    if calls["end"] == "unsupported":
        return dict(end="unsupported", passed=False, rows=[])
    if not (folder/"trace.npz").exists():
        raise ValueError("没有物理轨迹，无法核验")
    log = json.loads((folder/"log.json").read_text())
    with np.load(folder/"trace.npz") as trace:
        pens, arm = trace["pens"], trace["arm"]
    layout, motions = log["layout"], log["motions"]
    if log["instruction"] != calls["instruction"] or len(pens) != motions[-1]["end"]+1:
        raise ValueError("运行记录与轨迹不一致")
    loose = [p[0] for p in layout["loose"]]
    grid = np.array(log["grids"])
    yaw = np.deg2rad(layout["yaw"])
    occupied = {i for i in range(len(layout["pens"])) if i not in loose}
    empty = set(range(len(grid))) - occupied
    deficit = max(0, len(loose)-len(empty))
    # Identify the pen by its simulated body, independently of image ordering.
    ids = {c: next(i for i in loose if layout["pens"][i][0] == LABEL[c]) for c in COLORS}
    carried, requests, destinations = [], [], []
    cursor = 0
    for turn in calls["turns"]:
        first, stop = turn["motions"]
        if first != cursor or not first <= stop <= len(motions):
            raise ValueError("调用和动作记录没有对齐")
        cursor = stop
        requests.extend(c for c in turn["reply"]["calls"] if c["name"] == "store")
        if "status" in turn["result"]:
            ends = {m["name"]: m["end"] for m in motions[first:stop]}
            lifted = follow(arm, pens, ends)
            carried.append(next((c for c, i in ids.items() if [i] == lifted), None))
            destinations.append(turn["reply"]["calls"][0]["arguments"]["slot"])
    if cursor != len(motions):
        raise ValueError("执行记录不完整")
    rows = []
    for color, i in ids.items():
        xyz = pens[:, i, :3].astype(float)
        # 1 mm tolerance for the initial settling of the free bodies on the desk.
        drift = float(np.linalg.norm(xyz-xyz[0], axis=1).max())
        lifted = bool(xyz[:, 2].max() > xyz[0, 2]+.005)
        slot = next((k for k in sorted(empty) if seated(pens[:, i], grid[k], yaw)), None)
        desk = abs(xyz[-1, 2]-.0075) < .001
        where = f"{slot} 号位" if slot is not None else "桌面" if desk else "未确认"
        rows.append(dict(color=color, location=where, lifted=lifted, slot=slot,
                         moved_mm=round(drift*1000, 3), still=bool(drift <= .001),
                         placed=slot is not None))
    targets = {"keep": {"blue", "purple"}, "order": {"blue", "purple"}, "blue": {"blue"},
               "space": set(), "green": set(), "vision": {"blue", "purple"}}.get(task)
    answer = {}
    if calls["end"] == "finish":
        answer = calls["turns"][-1]["reply"]["calls"][0]["arguments"]
    passed = None
    if targets is not None:
        assigned = {r["color"]: r["slot"] for r in rows if r["placed"]}
        passed = (calls["end"] == "finish" and bool(answer.get("report", "").strip())
                  and len(carried) == len(targets) and set(carried) == targets
                  and set(assigned) == targets and len(set(assigned.values())) == len(targets)
                  and all(assigned[c] == k for c, k in zip(carried, destinations))
                  and all(r["still"] for r in rows if r["color"] not in targets)
                  and all(seated(pens[:, i], grid[i], yaw) for i in occupied))
        if task in ("space", "green"):
            passed = passed and not requests and not any(m["name"] == "close" for m in motions)
        if task == "space":
            passed = passed and answer.get("missing") == deficit
        if task == "order":
            passed = passed and carried == ["purple", "blue"] and destinations == [16, 8]
        if task == "vision":
            passed = passed and assigned.get("blue") == 16 and assigned.get("purple") == 8
    return dict(end=calls["end"], rows=rows, carried=carried, requests=len(requests),
                deficit=deficit, answer=answer, passed=passed)
