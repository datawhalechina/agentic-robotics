"""Separate observation replay, physical scoring and checks of each teaching contrast."""
import hashlib
import json

import numpy as np

from cases import CASES, YAW_OFFSETS_DEG, display_instruction, lesson_inputs
from diagnostic import describe
from score import score


def require(condition, message):
    if not condition:
        raise ValueError(message)


def same_settings(actual, expected):
    # Plain Python equality would accept false in place of a zero-degree offset.
    return json.dumps(actual, sort_keys=True) == json.dumps(expected, sort_keys=True)


def public_record(log):
    """No layout, job ticket, answer key or physical measurements of the objects."""
    return dict(instruction=log["lesson"]["instruction"], steps=log["steps"],
                motions=log["motions"])


def display_search(log):
    """Summarize only observations, calls and executed motions, without grading."""
    for step in log["steps"]:
        print(" ", step["status"])
        reg = step["registration"]
        print("  笔盒照片 (s)", *(f"{t:.2f}" for t in reg["times"]))
        print("  笔盒定位", reg["reason"])
        if reg["reason"] == "ok":
            for i, state in enumerate(step["slots"]):
                if state == "occupied":
                    continue
                # Only cells with two candidate views reach the detail comparison.
                if sum(view[i] == "empty" for view in reg["samples"]) < 2:
                    detail = "可供比较的照片不足"
                else:
                    detail = "细节变化明显" if state == "empty" else "细节变化不明显"
                print(f"  {i} 号位  {detail} → {state}")
        for item in step.get("options", []):
            print(f'  桌面照片 (s) {item["frame"]:.2f}  候选 {item["index"]} {item["color"]}')
        for call in step["calls"]:
            args = call["arguments"]
            print(f'  {call["name"]}(slot={args["slot"]}, candidate={args["candidate"]}, '
                  f'frame={args["frame"]:.2f})')
            if call["accepted"]:
                print(f'    → 获准，执行反馈为 {call["outcome"]}')
            else:
                reason = call["reason"]
                if reason == "没有空孔证据":
                    reason = f'没有证据表明 {args["slot"]} 号位空着'
                print(f"    → 拒绝，{reason}")
    print("  动作", *(m["name"] for m in log["motions"]))
    for m in log["motions"]:
        if m["name"] in ("close", "release"):
            print(f'  {m["time"]:.2f}s {m["name"]}  两指实测间距 {1000*m["gap"]:.1f} mm')


def display(key, log):
    print(key, display_instruction(log["lesson"]))
    if log["lesson"]["chapter"] == 2:
        return display_search(log)
    if log["lesson"]["chapter"] == 1:
        for m in log["motions"]:
            print(f'  {m["time"]:5.2f}s {m["name"]:10}', *[f"{v:7.3f}" for v in m["target"][:7]])
    for step in log["steps"]:
        print(" ", step["status"])
        if "contrast" in step:
            print("  对照", step["contrast"], "绕笔轴的转角（设定值）", step["yaw_offset_deg"], "°")
            if "goal_m" in step:
                print("  从照片测得的笔盒中心坐标 (m)", step["rim"]["box"], "方向 (rad)", step["rim"]["yaw"])
                print("  空位目标 (m)", step["goal_m"])
                print("  传给放笔技能的规划参数  box (m)", step["box_used"], "yaw (rad)", step["yaw_used"])


def replay(folder, log):
    from controller import lesson
    from evidence import check_program
    from guided import Setup
    inputs = log["lesson"]
    generator = lesson(prior=Setup(**log["prior"]), **inputs)
    check_program(folder, log, generator)
    lines = [json.loads(row) for row in (folder/"record.jsonl").read_text().splitlines()]
    require(len(lines) == len(log["motions"])+1, "执行记录行数与动作数不符")
    require(same_settings(lines[0], dict(type="start", **log["lesson"])), "执行记录中的任务或对照设置不符")
    for row, m in zip(lines[1:], log["motions"], strict=True):
        expected = dict(type="action", time=round(m["time"], 3), name=m["name"],
                        arguments=m["target"], observation=dict(joints=m["measured"], gap=m["gap"]))
        if "control" in m:
            expected["control"] = m["control"]
        require(row == expected, "动作记录与回放不符")


def grade(folder, log):
    result = score(folder)
    if log["lesson"]["chapter"] == 2:
        with np.load(folder/"trace.npz") as trace:
            describe(log, trace["pens"], result)
    return result


def same_photos(root, logs, a, b, count):
    def hashes(key):
        files = [m["image"] for m in logs[key]["motions"] if m["image"]][:count]
        require(len(files) == count, f"{key} 缺照片")
        return [hashlib.sha256((root/key/f).read_bytes()).digest() for f in files]
    return hashes(a) == hashes(b)


def contrast(chapter, root, logs, scores):
    def log(name):
        return logs[f"{chapter}/{name}"]

    def result(name):
        return scores[f"{chapter}/{name}"]

    def first(name):
        return log(name)["steps"][0]

    def paired(a, b, n):
        return (log(a)["layout"] == log(b)["layout"] and
                same_photos(root, logs, f"{chapter}/{a}", f"{chapter}/{b}", n))

    if chapter == 1:
        a, b = log("A")["motions"], log("B")["motions"]
        details = {}
        kind = log("A")["lesson"].get("contrast")
        require(kind == log("B")["lesson"].get("contrast"), "两组记录使用了不同的对照")
        if kind is not None:
            offsets = {k: first(k).get("yaw_offset_deg") for k in ("A", "B")}
            require(kind in YAW_OFFSETS_DEG and same_settings(offsets, YAW_OFFSETS_DEG[kind]),
                    "步骤中记录的转角与设定值不符")
            route = "compact" if log("A")["prior"].get("compact", False) else "baseline"
            details.update(contrast=kind, yaw_offsets_deg=offsets, route=route)
            if kind == "angle":
                details["same_goal"] = (first("A").get("goal_m") is not None and
                                        first("A")["goal_m"] == first("B").get("goal_m"))
        # A failed rim scan ends single() before it requests the desk image.
        # Replay still checks every requested image in each run independently.
        stopped = [first(k)["status"] == "rim_unclear" for k in ("A", "B")]
        photos = log("A")["lesson"]["views"] + int(not any(stopped))
        same = paired("A", "B", photos) and stopped[0] == stopped[1]
        if kind is not None:
            same = (same and log("A")["prior"] == log("B")["prior"]
                    and all(first("A").get(k) == first("B").get(k) for k in ("rim", "estimate", "offset")))
        # Match penlab's command replay tolerance. Retain the unrounded differences.
        deltas = {m["name"]: float(np.max(np.abs(np.subtract(m["target"], n["target"]))))
                  for m, n in zip(a, b)}
        changed = [name for name, error in deltas.items() if error > 1e-8]
        return dict(**details, same_inputs=same and log("A")["ticket"] == log("B")["ticket"],
                    both_released=all(result(k)["rounds"][0]["released"] for k in ("A", "B")),
                    aligned=[m["name"] for m in a] == [m["name"] for m in b],
                    target_deltas=deltas, first_change=changed[:1],
                    bottom=[result(k)["rounds"][0].get("bottom") for k in ("A", "B")],
                    after_desk_s=[None if early else round(result(k)["seconds"]-first(k)["frame"], 2)
                                  for k, early in zip(("A", "B"), stopped)])
    if chapter == 2:
        return dict(calls=[c["accepted"] for c in first("open")["calls"]],
                    slot=result("open")["rounds"][0]["choice"],
                    masked=first("mask")["status"], no_grasp=all(
                        m["name"] != "close" for m in log("mask")["motions"]))


def meets(chapter, c):
    if chapter == 1:
        # Only the baseline uses the yaw-dependent IK solution as its turn target.
        angle = c.get("contrast") == "angle"
        expected = "turn" if angle and c["route"] == "baseline" else "align"
        return (c["same_inputs"] and c["both_released"] and c["aligned"]
                and (not angle or c["same_goal"])
                and c["first_change"] == [expected] and c["bottom"] == [False, True])
    if chapter == 2:
        return (c["calls"] == [False, True] and c["slot"] == "correct"
                and c["masked"] == "no_opening" and c["no_grasp"])


def review(root, action, machine):
    spec = json.loads((root/"run.json").read_text())
    selected = [c for c in CASES if spec["chapter"] == c.chapter]
    require(selected and spec["cases"] == [f"{c.chapter}/{c.name}" for c in selected], "回合清单不完整")
    logs, scores, checks = {}, {}, {}
    for case in selected:
        key = f"{case.chapter}/{case.name}"
        folder = root/key
        log = logs[key] = json.loads((folder/"log.json").read_text())
        if action == "show":
            if not machine:
                display(key, log)
            continue
        if action == "verify":
            validate_inputs(case, spec, log)
            if case.chapter == 2:
                require(spec["opening_probe"] == "unique_unknown", "未知的空位测试方式")
            replay(folder, log)
        result = scores[key] = grade(folder, log)
        if not machine:
            print(key, "原判据通过" if result["passed"] else "原判据未通过",
                  result["status"], result["seconds"], "s")
            for r in result.get("rounds", []):
                print(" ", {k: r[k] for k in ("request", "slot", "right", "placed", "bottom",
                      "max_mm_s", "max_rad_s", "tilt_deg") if k in r})
    if action == "show":
        if machine:
            print(json.dumps({k: public_record(v) for k, v in logs.items()}, ensure_ascii=False))
        return 0
    if action == "verify":
        controls = {"1/A", "2/mask"}
        for n in sorted({c.chapter for c in selected}):
            details = contrast(n, root, logs, scores)
            expected = all(s["passed"] == (k not in controls) for k, s in scores.items()
                           if k.startswith(f"{n}/"))
            checks[n] = dict(confirmed=expected and meets(n, details), **details)
            if not machine:
                print(f"实验 {n}", checks[n])
    if machine:
        print(json.dumps(dict(run=spec, results=scores, contrasts=checks), ensure_ascii=False, indent=2))
    return int(any(not c["confirmed"] for c in checks.values()))


def validate_inputs(case, spec, log):
    from dataclasses import asdict
    from cases import prepare
    config, ticket, prior = prepare(case, spec["seed"], spec["calibration"],
                                    fixed_grid=spec.get("fixed_grid", False))
    if case.chapter == 1 and ("contrast" in spec or "yaw_offsets_deg" in spec):
        kind = spec.get("contrast")
        require(isinstance(kind, str) and kind in YAW_OFFSETS_DEG, "实验 1 对照类型缺失或未知")
        require(same_settings(spec.get("yaw_offsets_deg"), YAW_OFFSETS_DEG[kind]), "实验 1 设定的转角与对照不符")
    public = lesson_inputs(case, spec["views"], spec.get("contrast"))
    require(same_settings(log.get("lesson"), public), "任务或对照设置与清单不符")
    expected = dict(index=spec["seed"], group=case.group, ticket=ticket,
                    layout=asdict(config), prior=asdict(prior))
    if "route" in spec:
        require(spec["route"] in ("baseline", "compact"), "未知抓放路线")
        expected["prior"]["compact"] = spec["route"] == "compact"
    else:
        # Older course runs had only the baseline and no route field.
        del expected["prior"]["compact"]
    require(all(log[k] == v for k, v in json.loads(json.dumps(expected)).items()), "题目或场景与清单不符")
