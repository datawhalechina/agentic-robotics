"""SO-101 实验 3 专属视觉素材生成器（2 双栏 H.264 MP4 + 2 独立矢量 SVG + 1 双栏棚拍静图）。"""
import json
import math
import sys
from pathlib import Path

import mujoco
import numpy as np
from PIL import Image

_HERE = Path(__file__).resolve().parents[2]
for _p in (str(_HERE), str(_HERE / "sim"), str(_HERE.parent), str(_HERE.parents[1])):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from labs.common import EXPERIMENTS, REPO, SIM_DIR, RECORDINGS_DIR, _ensure_experiments_on_path
from sim.rendering.render import (
    SVG_AUTHOR_METADATA,
    SVG_FONT_FAMILY,
    add_pause_badge,
    compose_side_by_side_frame,
    composite_svg,
    encode_mp4,
    make_camera,
    render_still,
    studio_lighting,
)


def _block_footprint_corners(x, y, yaw, half=0.016, z=0.002):
    """计算积木在给定中心与偏航角下的四角 3D 坐标，用于绘制透视原位虚线框。"""
    c, s = math.cos(yaw), math.sin(yaw)
    pts = {}
    for idx, (dx, dy) in enumerate(((-half, -half), (half, -half), (half, half), (-half, half))):
        pts[f"fc{idx}"] = (x + dx * c - dy * s, y + dx * s + dy * c, z)
    return pts


def trace_seed2_carry_profile(record_path):
    """逐仿真步重放种子 2 录制记录，采集第 7 步搬运时红色积木底面高度与柱面路径指标。"""
    _ensure_experiments_on_path()
    from harness.tool import call as tool_call
    from robots import so101
    from robots.so101.tools import tools as so101_tools
    from tasks import stack

    lines = [json.loads(t) for t in Path(record_path).read_text(encoding="utf-8").splitlines() if t.strip()]
    seed = lines[0]["seed"]
    world = stack.World(seed)
    rob = so101.connect(world)
    tools = so101_tools(rob)
    g0 = world.block("green")
    gx0, gy0 = g0.x, g0.y
    r_id = world.model.body("red_block").id
    g_id = world.model.body("green_block").id
    half = stack.HALF
    corners = np.array([[sx * half, sy * half, sz * half] for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)])

    samples = []
    state = {"rec": False, "first_contact": None, "at_edge": None}
    gp_start = None
    call7_args = None

    def after_step():
        if not state["rec"]:
            return
        pos = world.data.xpos[r_id]
        rot = world.data.xmat[r_id].reshape(3, 3)
        wc = pos + corners @ rot.T
        min_z = float(wc[:, 2].min()) * 1000.0
        dist_xy = math.hypot(pos[0] - gx0, pos[1] - gy0) * 1000.0
        gp = rob.observe()["gripper_position"]
        hit = False
        for ci in range(world.data.ncon):
            c = world.data.contact[ci]
            b1, b2 = int(world.model.geom_bodyid[c.geom1]), int(world.model.geom_bodyid[c.geom2])
            if {b1, b2} == {r_id, g_id}:
                hit = True
                if state["first_contact"] is None:
                    state["first_contact"] = {
                        "time": round(rob.now(), 2),
                        "dist_mm": round(dist_xy, 1),
                        "red_bottom_mm": round(min_z, 1),
                        "gripper_z_mm": round(gp[2] * 1000.0, 1),
                    }
                break
        if state["at_edge"] is None and dist_xy <= 39.2:
            state["at_edge"] = {
                "time": round(rob.now(), 2),
                "dist_mm": round(dist_xy, 1),
                "red_bottom_mm": round(min_z, 1),
                "gripper_z_mm": round(gp[2] * 1000.0, 1),
            }
        samples.append({
            "time": round(rob.now(), 3),
            "dist_mm": round(dist_xy, 2),
            "red_bottom_mm": round(min_z, 2),
            "gripper_x_mm": round(gp[0] * 1000.0, 2),
            "gripper_y_mm": round(gp[1] * 1000.0, 2),
            "gripper_z_mm": round(gp[2] * 1000.0, 2),
            "hit": hit,
        })

    rob.after_step = after_step
    for row in lines[1:]:
        if row.get("type") == "tool_call" and row.get("result", {}).get("accepted"):
            if row.get("id") == 7:
                gp_start = rob.observe()["gripper_position"]
                call7_args = dict(row["arguments"])
                state["rec"] = True
                tool_call(tools, row["name"], row["arguments"])
                state["rec"] = False
                break
            tool_call(tools, row["name"], row["arguments"])
    rob.after_step = None

    g_end = world.block("green")
    g_shift = math.dist((gx0, gy0), (g_end.x, g_end.y)) * 1000.0
    r0_cyl = math.hypot(gp_start[0], gp_start[1])
    r1_cyl = math.hypot(call7_args["x"], call7_args["y"])
    a0_cyl = math.atan2(gp_start[1], gp_start[0])
    a1_cyl = math.atan2(call7_args["y"], call7_args["x"])
    cyl_mid = (0.5 * (r0_cyl + r1_cyl) * math.cos(0.5 * (a0_cyl + a1_cyl)),
               0.5 * (r0_cyl + r1_cyl) * math.sin(0.5 * (a0_cyl + a1_cyl)))
    lin_mid = (0.5 * (gp_start[0] + call7_args["x"]), 0.5 * (gp_start[1] + call7_args["y"]))
    lateral_bow_mm = math.dist(cyl_mid, lin_mid) * 1000.0

    edge_ref = state["first_contact"] or state["at_edge"]
    return {
        "target_z_mm": round(call7_args["z"] * 1000.0, 1),
        "start_xy_mm": (round(gp_start[0] * 1000.0, 2), round(gp_start[1] * 1000.0, 2)),
        "end_xy_mm": (round(call7_args["x"] * 1000.0, 2), round(call7_args["y"] * 1000.0, 2)),
        "green_xy_mm": (round(gx0 * 1000.0, 2), round(gy0 * 1000.0, 2)),
        "edge": edge_ref,
        "first_contact": state["first_contact"],
        "green_shift_mm": round(g_shift, 1),
        "lateral_bow_mm": round(lateral_bow_mm, 1),
        "samples": samples,
    }


def _capture_seed51_recovery_video(rec_fixed, rec_code, out_path, width=440, height=340, sample_every=28):
    """生成图 1：种子 51 固定步骤脚本 vs 代码编排双栏动作回放 MP4（顶栏双行字幕，底部全留白）。"""
    _ensure_experiments_on_path()
    from harness.tool import call as tool_call
    from robots import so101
    from robots.so101.tools import tools as so101_tools
    from tasks import stack

    lines_fixed = [json.loads(t) for t in Path(rec_fixed).read_text(encoding="utf-8").splitlines() if t.strip()]
    lines_code = [json.loads(t) for t in Path(rec_code).read_text(encoding="utf-8").splitlines() if t.strip()]

    def _run_stream(lines, is_code):
        w = stack.World(51)
        rob = so101.connect(w)
        ts = so101_tools(rob)
        w.model.geom("stand").rgba[3] = 0
        studio_lighting(w)
        w.model.vis.global_.offwidth = max(int(w.model.vis.global_.offwidth), width)
        w.model.vis.global_.offheight = max(int(w.model.vis.global_.offheight), height)
        red0, green0 = w.block("red"), w.block("green")
        cam, opt = make_camera(
            lookat=[(red0.x + green0.x) / 2 + 0.005, (red0.y + green0.y) / 2 - 0.005, 0.032],
            distance=0.40, azimuth=162, elevation=-35,
        )
        segments = {"pre": [], "step5": [], "mid": [], "rotate_down": [], "post": []}
        cur = {"seg": "pre", "steps": 0}
        with mujoco.Renderer(w.model, height, width) as renderer:
            def snap(force=False):
                every = 18 if cur["seg"] in ("step5", "rotate_down") else sample_every
                if force or cur["steps"] % every == 0:
                    renderer.update_scene(w.data, camera=cam, scene_option=opt)
                    segments[cur["seg"]].append((round(rob.now(), 2), Image.fromarray(renderer.render())))

            def after_step():
                cur["steps"] += 1
                snap(False)

            rob.after_step = after_step
            snap(True)
            calls = [row for row in lines[1:] if row.get("type") == "tool_call" and row.get("result", {}).get("accepted")]
            for idx, row in enumerate(calls, 1):
                if idx < 5:
                    cur["seg"] = "pre"
                elif idx == 5:
                    cur["seg"] = "step5"
                elif is_code and idx in (6, 7, 8, 9):
                    cur["seg"] = "rotate_down"
                else:
                    cur["seg"] = "post"
                cur["steps"] = 0
                tool_call(ts, row["name"], row["arguments"])
                snap(True)
        return segments

    left_s = _run_stream(lines_fixed, is_code=False)
    right_s = _run_stream(lines_code, is_code=True)

    left_lbl = "固定步骤（不读反馈）"
    right_lbl = "代码编排（读反馈换向）"
    composed = []

    def add_pair(l_im, r_im, status, repeat=1, paused=False):
        frame = compose_side_by_side_frame(l_im, r_im, left_lbl, right_lbl, status, subtitle_on_top=True)
        if paused:
            frame = add_pause_badge(frame)
        for _ in range(repeat):
            composed.append(frame)

    def _resample(seq, n):
        if not seq:
            return []
        if len(seq) <= n:
            return seq
        idxs = [round(i * (len(seq) - 1) / (n - 1)) for i in range(n)]
        return [seq[i] for i in idxs]

    # 1. 开局静置
    add_pair(
        left_s["pre"][0][1], right_s["pre"][0][1],
        "起始布局（0.00 s）：红色与绿色积木靠得很近（相距 70.5 mm）",
        repeat=10,
    )
    # 2. 前 4 步同步张开并移至红色积木上方
    n_pre = min(len(left_s["pre"]), len(right_s["pre"]))
    for (lt, lim), (_rt, rim) in zip(_resample(left_s["pre"], min(n_pre, 26)), _resample(right_s["pre"], min(n_pre, 26))):
        add_pair(lim, rim, f"第 1–4 步（{lt:4.2f} s）：定位积木、张开夹爪并悬停上方", repeat=1)

    # 3. 第 5 步同步下降受阻
    n_s5 = min(len(left_s["step5"]), len(right_s["step5"]))
    for (lt, lim), (_rt, rim) in zip(left_s["step5"][:n_s5], right_s["step5"][:n_s5]):
        add_pair(lim, rim, f"第 5 步下降（{lt:4.2f} s）：活动夹指压住绿色积木边缘", repeat=1)

    l5_t, l5_im = left_s["step5"][-1]
    r5_t, r5_im = right_s["step5"][-1]
    add_pair(
        l5_im, r5_im,
        f"第 5 步（{r5_t:4.2f} s）：两侧均 reached=false，三维误差 9.0 mm",
        repeat=20,
        paused=True,
    )

    # 4. 分叉阶段 A：右栏抬起、重定位、旋转 90° 并重新下降到位；左栏同期照常闭合夹爪并抬起
    l_post_all = left_s["post"]
    r_rot = _resample(right_s["rotate_down"], 36)
    l_part_a = _resample(l_post_all[: max(1, len(l_post_all) // 2)], len(r_rot))
    for (lt, lim), (rt, rim) in zip(l_part_a, r_rot):
        add_pair(
            lim, rim,
            f"分叉（左 {lt:4.2f} s / 右 {rt:4.2f} s）：左栏照常闭合，右栏抬起转 90° 再降",
            repeat=1,
        )

    add_pair(
        l_part_a[-1][1], r_rot[-1][1],
        f"右栏第 9 步新朝向到位（{r_rot[-1][0]:4.2f} s，三维误差 0.1 mm）",
        repeat=16,
        paused=True,
    )

    # 5. 分叉阶段 B：两侧完成放置与收回
    r_post = _resample(right_s["post"], 42)
    l_part_b = _resample(l_post_all[max(1, len(l_post_all) // 2):], len(r_post))
    for (lt, lim), (rt, rim) in zip(l_part_b, r_post):
        add_pair(
            lim, rim,
            f"放置（左 {lt:4.2f} s / 右 {rt:4.2f} s）：左栏在旧坐标处松手，右栏搬向绿色积木",
            repeat=1,
        )

    # 6. 结束定格
    add_pair(
        l_post_all[-1][1], right_s["post"][-1][1],
        "回放结束：左栏红色积木滑落到桌垫上，右栏叠在绿色积木上",
        repeat=22,
        paused=True,
    )
    return encode_mp4(composed, out_path, fps=14, crf=26)


def _render_llm_turn_times_svg(record_path, out_path):
    """生成图 2：种子 2 大模型回放 13 次决策等待与 12 次机械臂运动耗时时间轴 SVG（含作者元数据）。"""
    lines = [json.loads(t) for t in Path(record_path).read_text(encoding="utf-8").splitlines() if t.strip()]
    segs = []
    cur_t = 0.0
    prev_sim = 0.0
    turn_idx = 0
    for row in lines[1:]:
        rtype = row.get("type")
        if rtype == "decision":
            turn_idx += 1
            wait = float(row.get("seconds", 0.0))
            segs.append({"kind": "llm", "id": turn_idx, "t0": cur_t, "t1": cur_t + wait, "dur": wait})
            cur_t += wait
        elif rtype == "tool_call":
            sim_t = float(row.get("time", prev_sim))
            dur = max(0.0, sim_t - prev_sim)
            prev_sim = sim_t
            accepted = bool(row.get("result", {}).get("accepted"))
            segs.append({
                "kind": "robot",
                "id": row.get("id", 0),
                "name": row.get("name", ""),
                "accepted": accepted,
                "t0": cur_t,
                "t1": cur_t + dur,
                "dur": dur,
            })
            cur_t += dur

    total_llm = sum(s["dur"] for s in segs if s["kind"] == "llm")
    total_robot = sum(s["dur"] for s in segs if s["kind"] == "robot")
    total_all = cur_t

    w, h = 900, 416
    x_left, x_right = 128, 760
    axis_w = x_right - x_left
    max_t = 27.0

    def tx(sec):
        return x_left + (sec / max_t) * axis_w

    # 顶部总计对比条
    bar_x0, bar_max_w = 196, 510
    llm_bar_w = (total_llm / 20.0) * bar_max_w
    rob_bar_w = (total_robot / 20.0) * bar_max_w

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}">',
        SVG_AUTHOR_METADATA,
        f"<style>.t{{font-family:{SVG_FONT_FAMILY};fill:#183c34}}"
        f".h{{font-size:16px;font-weight:700}}"
        f".lbl{{font-size:13.5px;font-weight:600;fill:#496358}}"
        f".sub{{font-size:12.5px;fill:#496358}}"
        f".val{{font-size:13.5px;font-weight:700}}"
        f".rej{{font-size:12.5px;font-weight:700;fill:#a83b2d}}"
        f".tick{{font-size:12px;fill:#607167}}</style>",
        f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
        f'<rect x="12" y="12" width="{w - 24}" height="{h - 24}" rx="14" fill="#f6f3e9"/>',
        # 上半部分：总耗时对比条（数值在柱尾独立留白区）
        '<text x="34" y="44" class="t h">总耗时构成（种子 2，13 次决策、12 次调用）</text>',
        '<text x="34" y="79" class="t lbl">录制时等待大模型</text>',
        f'<rect x="{bar_x0}" y="61" width="{llm_bar_w:.1f}" height="24" rx="6" fill="#d8b47c" stroke="#8b6228" stroke-width="1.2"/>',
        f'<text x="{bar_x0 + llm_bar_w + 12:.1f}" y="78" class="t val" style="fill:#8b6228">{total_llm:.1f} s（占 {total_llm / total_all * 100:.0f}%，离线回放跳过）</text>',
        '<text x="34" y="114" class="t lbl">机械臂仿真运动</text>',
        f'<rect x="{bar_x0}" y="96" width="{rob_bar_w:.1f}" height="24" rx="6" fill="#183c34"/>',
        f'<text x="{bar_x0 + rob_bar_w + 12:.1f}" y="113" class="t val" style="fill:#183c34">{total_robot:.1f} s（占 {total_robot / total_all * 100:.0f}%）</text>',
        '<line x1="34" y1="136" x2="866" y2="136" stroke="#d9d5c8" stroke-width="1.2"/>',
        # 下半部分：按先后顺序排列的双轨时间轴
        '<text x="34" y="164" class="t h">逐轮时间轴（累计时间 = 录制时等待 + 仿真运动）</text>',
        '<text x="116" y="236" text-anchor="end" class="t lbl" style="fill:#8b6228">等待大模型</text>',
        '<text x="116" y="292" text-anchor="end" class="t lbl" style="fill:#183c34">机械臂运动</text>',
        f'<rect x="{x_left}" y="214" width="{axis_w}" height="34" rx="6" fill="#ffffff" stroke="#c8b38f" stroke-width="1.2"/>',
        f'<rect x="{x_left}" y="270" width="{axis_w}" height="34" rx="6" fill="#ffffff" stroke="#94a99a" stroke-width="1.2"/>',
    ]

    # 垂直刻度线（0, 5, 10, 15, 20, 25 s）
    for sec in range(0, 26, 5):
        x = tx(sec)
        parts.append(f'<line x1="{x:.1f}" y1="206" x2="{x:.1f}" y2="324" stroke="#d1d8d0" stroke-width="1" stroke-dasharray="3 3"/>')
        parts.append(f'<text x="{x:.1f}" y="342" text-anchor="middle" class="t tick">{sec} s</text>')
    parts.append(f'<line x1="{x_left}" y1="322" x2="{x_right}" y2="322" stroke="#94a99a" stroke-width="1.2"/>')
    parts.append(f'<text x="{x_right + 12}" y="326" class="t tick">累计耗时</text>')

    reject_x = None
    step9_x = None
    loc_xs = []
    for seg in segs:
        x0, x1 = tx(seg["t0"]), tx(seg["t1"])
        bw = max(2.2, x1 - x0)
        if seg["kind"] == "llm":
            if seg["id"] in (8, 9):
                parts.append(f'<rect x="{x0:.1f}" y="218" width="{bw:.1f}" height="26" rx="4" fill="#8b6228" stroke="#ffffff" stroke-width="1.8"/>')
            else:
                parts.append(f'<rect x="{x0:.1f}" y="218" width="{bw:.1f}" height="26" rx="4" fill="#e6d2ad" stroke="#8b6228" stroke-width="1"/>')
        else:
            if not seg["accepted"]:
                reject_x = x0
                parts.append(f'<line x1="{x0 - 6:.1f}" y1="281" x2="{x0 + 6:.1f}" y2="293" stroke="#a83b2d" stroke-width="2.6"/>')
                parts.append(f'<line x1="{x0 + 6:.1f}" y1="281" x2="{x0 - 6:.1f}" y2="293" stroke="#a83b2d" stroke-width="2.6"/>')
            elif seg["dur"] < 0.05:
                loc_xs.append(x0)
                parts.append(f'<line x1="{x0:.1f}" y1="274" x2="{x0:.1f}" y2="300" stroke="#496358" stroke-width="2.2"/>')
            else:
                if seg["id"] == 9:
                    parts.append(f'<rect x="{x0:.1f}" y="274" width="{bw:.1f}" height="26" rx="4" fill="#73b89a" stroke="#183c34" stroke-width="1.4"/>')
                    step9_x = 0.5 * (x0 + x1)
                else:
                    parts.append(f'<rect x="{x0:.1f}" y="274" width="{bw:.1f}" height="26" rx="4" fill="#183c34" stroke="#ffffff" stroke-width="0.8"/>')

    if loc_xs:
        lx = 0.5 * (loc_xs[0] + loc_xs[-1])
        parts.append(f'<line x1="{lx:.1f}" y1="304" x2="{lx:.1f}" y2="354" stroke="#496358" stroke-width="1.3" stroke-dasharray="3 3"/>')
        parts.append(f'<text x="{lx:.1f}" y="370" text-anchor="middle" class="t sub">第 1–2 步定位（仿真 0 s）</text>')

    if reject_x is not None:
        parts.append(f'<line x1="{reject_x:.1f}" y1="212" x2="{reject_x:.1f}" y2="192" stroke="#a83b2d" stroke-width="1.5" stroke-dasharray="3 3"/>')
        parts.append(f'<text x="{reject_x:.1f}" y="186" text-anchor="middle" class="t rej">第 8 步 z = 0.03 m 被门控拒绝（运动 0 s，两轮决策紧挨）</text>')

    if step9_x is not None:
        parts.append(f'<line x1="{step9_x:.1f}" y1="304" x2="{step9_x:.1f}" y2="354" stroke="#2d6a58" stroke-width="1.4" stroke-dasharray="3 3"/>')
        parts.append(f'<text x="{step9_x:.1f}" y="370" text-anchor="middle" class="t sub" style="fill:#183c34;font-weight:700">第 9 步改为 z = 0.046 m 到位</text>')

    parts.append('<text x="34" y="394" class="t sub">说明：仿真在等待大模型回复期间暂停物理时钟，真机运行时现实世界不会暂停等待。</text>')
    parts.append("</svg>")
    Path(out_path).write_text("\n".join(parts).rstrip("\n"), encoding="utf-8")
    return Path(out_path)


def _capture_two_replays_carry_video(rec1, rec2, out_path, width=440, height=340, sample_every=22):
    """生成图 3：种子 2 同配置两遍回放第 7 步斜移与松手双栏动作回放 MP4（顶栏双行字幕，底部全留白）。"""
    _ensure_experiments_on_path()
    from harness.tool import call as tool_call
    from robots import so101
    from robots.so101.tools import tools as so101_tools
    from tasks import stack

    lines1 = [json.loads(t) for t in Path(rec1).read_text(encoding="utf-8").splitlines() if t.strip()]
    lines2 = [json.loads(t) for t in Path(rec2).read_text(encoding="utf-8").splitlines() if t.strip()]

    def _run_from_grasp(lines):
        w = stack.World(2)
        rob = so101.connect(w)
        ts = so101_tools(rob)
        w.model.geom("stand").rgba[3] = 0
        studio_lighting(w)
        w.model.vis.global_.offwidth = max(int(w.model.vis.global_.offwidth), width)
        w.model.vis.global_.offheight = max(int(w.model.vis.global_.offheight), height)
        red0, green0 = w.block("red"), w.block("green")
        cam, opt = make_camera(
            lookat=[(red0.x + green0.x) / 2 + 0.002, (red0.y + green0.y) / 2 + 0.015, 0.036],
            distance=0.39, azimuth=192, elevation=-27,
        )
        r_id = w.model.body("red_block").id
        g_id = w.model.body("green_block").id
        gx0, gy0 = green0.x, green0.y
        phases = {"grasp_done": [], "carry_a": [], "carry_b": [], "place": []}
        cur = {"seg": None, "steps": 0, "crossed": False}

        with mujoco.Renderer(w.model, height, width) as renderer:
            def snap(force=False):
                if cur["seg"] is None:
                    return
                every = 14 if cur["seg"] in ("carry_a", "carry_b") else sample_every
                if force or cur["steps"] % every == 0:
                    renderer.update_scene(w.data, camera=cam, scene_option=opt)
                    phases[cur["seg"]].append((round(rob.now(), 2), Image.fromarray(renderer.render())))

            def after_step():
                if cur["seg"] == "carry_a" and not cur["crossed"]:
                    pos = w.data.xpos[r_id]
                    dist_xy = math.hypot(pos[0] - gx0, pos[1] - gy0) * 1000.0
                    hit = False
                    for ci in range(w.data.ncon):
                        c = w.data.contact[ci]
                        b1, b2 = int(w.model.geom_bodyid[c.geom1]), int(w.model.geom_bodyid[c.geom2])
                        if {b1, b2} == {r_id, g_id}:
                            hit = True
                            break
                    if hit or dist_xy <= 39.2:
                        snap(True)
                        cur["crossed"] = True
                        cur["seg"] = "carry_b"
                        cur["steps"] = 0
                        return
                cur["steps"] += 1
                snap(False)

            rob.after_step = after_step
            for row in lines[1:]:
                if row.get("type") != "tool_call" or not row.get("result", {}).get("accepted"):
                    continue
                cid = row.get("id", 0)
                if cid <= 6:
                    tool_call(ts, row["name"], row["arguments"])
                    if cid == 6:
                        cur["seg"] = "grasp_done"
                        snap(True)
                elif cid == 7:
                    cur["seg"] = "carry_a"
                    cur["steps"] = 0
                    tool_call(ts, row["name"], row["arguments"])
                    snap(True)
                elif cid in (9, 10, 11):
                    cur["seg"] = "place"
                    cur["steps"] = 0
                    tool_call(ts, row["name"], row["arguments"])
                    snap(True)
        return phases

    p1 = _run_from_grasp(lines1)
    p2 = _run_from_grasp(lines2)

    left_lbl = "第一遍（z = 70 mm）"
    right_lbl = "第二遍（z = 60 mm）"
    composed = []

    def add_pair(l_im, r_im, status, repeat=1, paused=False):
        frame = compose_side_by_side_frame(l_im, r_im, left_lbl, right_lbl, status, subtitle_on_top=True)
        if paused:
            frame = add_pause_badge(frame)
        for _ in range(repeat):
            composed.append(frame)

    def _resample(seq, n):
        if len(seq) <= n:
            return seq
        idxs = [round(i * (len(seq) - 1) / (n - 1)) for i in range(n)]
        return [seq[i] for i in idxs]

    # 1. 夹住红色积木后开始搬运定格
    add_pair(
        p1["grasp_done"][-1][1], p2["grasp_done"][-1][1],
        "已夹住红色积木（3.42 s），两侧未先抬起直接斜着移动",
        repeat=16,
        paused=True,
    )
    # 2. 靠近绿色积木边缘
    n_a = min(28, max(len(p1["carry_a"]), len(p2["carry_a"])))
    for (lt, lim), (rt, rim) in zip(_resample(p1["carry_a"], n_a), _resample(p2["carry_a"], n_a)):
        add_pair(lim, rim, f"第 7 步搬运（左 {lt:4.2f} s / 右 {rt:4.2f} s）：高度随进度同步上升", repeat=1)

    # 3. 抵达绿色积木边缘定格（碰撞瞬间！）
    e1_t, e1_im = p1["carry_a"][-1]
    e2_t, e2_im = p2["carry_a"][-1]
    add_pair(
        e1_im, e2_im,
        "抵达边缘：相对绿色积木顶面，左栏高 5.6 mm、右栏低 1.2 mm",
        repeat=22,
        paused=True,
    )

    # 4. 越过或推偏绿色积木到达终点
    n_b = min(22, max(len(p1["carry_b"]), len(p2["carry_b"])))
    for (lt, lim), (rt, rim) in zip(_resample(p1["carry_b"], n_b), _resample(p2["carry_b"], n_b)):
        add_pair(lim, rim, f"继续搬运（左 {lt:4.2f} s / 右 {rt:4.2f} s）：右栏把绿色积木撞开 32.6 mm", repeat=1)

    # 5. 第 9–11 步改为 z=46 mm 下降松手并抬离
    n_pl = min(32, max(len(p1["place"]), len(p2["place"])))
    for (lt, lim), (rt, rim) in zip(_resample(p1["place"], n_pl), _resample(p2["place"], n_pl)):
        add_pair(lim, rim, f"第 9–11 步（左 {lt:4.2f} s / 右 {rt:4.2f} s）：改为 46 mm 并在旧坐标处松手", repeat=1)

    # 6. 结束定格
    add_pair(
        p1["place"][-1][1], p2["place"][-1][1],
        "回放结束：左栏红色积木留在绿色积木上，右栏滑落到桌垫上",
        repeat=22,
        paused=True,
    )
    return encode_mp4(composed, out_path, fps=14, crf=26)


def _render_carry_height_profile_svg(prof1, prof2, out_path):
    """生成图 4：第 7 步搬运红色积木底面高度曲线 + 绕底座柱面插值俯视轨迹 SVG（含作者元数据）。"""
    w, h = 920, 424
    # 左面板：高度轨迹图（右侧留足红字标注边距，确保绝不触碰右边框）
    px0, px1 = 68, 572
    py0, py1 = 72, 336
    pw, ph = px1 - px0, py1 - py0
    d_max, d_min = 126.0, 0.0
    z_min, z_max = 0.0, 62.0

    def gx(dist_mm):
        return px0 + (d_max - dist_mm) / (d_max - d_min) * pw

    def gz(z_mm):
        return py1 - (z_mm - z_min) / (z_max - z_min) * ph

    def _polyline(samples):
        # 只绘制靠近绿色积木的主移动段，去掉终点停稳等待时的微小回弹勾
        min_idx = min(range(len(samples)), key=lambda i: samples[i]["dist_mm"])
        trimmed = samples[: min_idx + 1]
        pts = []
        last_x = -999.0
        for s in trimmed:
            x = gx(max(0.0, min(d_max, s["dist_mm"])))
            y = gz(max(0.0, min(z_max, s["red_bottom_mm"])))
            if abs(x - last_x) >= 2.2 or s is trimmed[-1]:
                pts.append(f"{x:.1f},{y:.1f}")
                last_x = x
        return " ".join(pts)

    poly1 = _polyline(prof1["samples"])
    poly2 = _polyline(prof2["samples"])
    y_green_top = gz(32.0)
    x_edge = gx(39.2)
    y1_edge = gz(prof1["edge"]["red_bottom_mm"])
    y2_edge = gz(prof2["edge"]["red_bottom_mm"])

    # 右面板：俯视（xy 平面）绕底座柱面弧线 vs 空间直线（留足右侧文字白区，绝不截断）
    rx0, ry0, rw, rh = 596, 72, 300, 264
    world_xmin, world_xmax = -16.0, 266.0
    world_ymin, world_ymax = -118.0, 94.0
    scale = min((rw - 24) / (world_xmax - world_xmin), (rh - 28) / (world_ymax - world_ymin))
    ox = rx0 + 14 - world_xmin * scale
    oy = ry0 + rh - 14 + world_ymin * scale

    def mx(x_mm):
        return ox + x_mm * scale

    def my(y_mm):
        return oy - y_mm * scale

    bx, by = mx(0.0), my(0.0)
    sx, sy = mx(prof1["start_xy_mm"][0]), my(prof1["start_xy_mm"][1])
    ex, ey = mx(prof1["end_xy_mm"][0]), my(prof1["end_xy_mm"][1])

    # 生成真实的柱面插值俯视弧线点
    x0_m, y0_m = prof1["start_xy_mm"][0] / 1000.0, prof1["start_xy_mm"][1] / 1000.0
    x1_m, y1_m = prof1["end_xy_mm"][0] / 1000.0, prof1["end_xy_mm"][1] / 1000.0
    r0_m, r1_m = math.hypot(x0_m, y0_m), math.hypot(x1_m, y1_m)
    a0_m, a1_m = math.atan2(y0_m, x0_m), math.atan2(y1_m, x1_m)
    arc_pts = []
    for k in range(25):
        frac = k / 24.0
        rk = r0_m + (r1_m - r0_m) * frac
        ak = a0_m + (a1_m - a0_m) * frac
        arc_pts.append(f"{mx(rk * math.cos(ak) * 1000.0):.1f},{my(rk * math.sin(ak) * 1000.0):.1f}")
    cyl_poly = " ".join(arc_pts)
    mid_r = 0.5 * (r0_m + r1_m)
    mid_a = 0.5 * (a0_m + a1_m)
    cm_x, cm_y = mx(mid_r * math.cos(mid_a) * 1000.0), my(mid_r * math.sin(mid_a) * 1000.0)
    lm_x, lm_y = mx(0.5 * (x0_m + x1_m) * 1000.0), my(0.5 * (y0_m + y1_m) * 1000.0)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}">',
        SVG_AUTHOR_METADATA,
        f"<style>.t{{font-family:{SVG_FONT_FAMILY};fill:#183c34}}"
        f".h{{font-size:15.5px;font-weight:700}}"
        f".sub{{font-size:12.5px;fill:#496358}}"
        f".tick{{font-size:11.5px;fill:#607167}}"
        f".c1{{font-size:13px;font-weight:700;fill:#183c34}}"
        f".c2{{font-size:13px;font-weight:700;fill:#a83b2d}}"
        f".g{{font-size:12.5px;font-weight:700;fill:#2d6a58}}</style>",
        '<defs>'
        '<marker id="a1" viewBox="0 0 12 12" refX="10" refY="6" markerWidth="6.5" markerHeight="6.5" orient="auto">'
        '<path d="M 2 2 L 10 6 L 2 10" fill="none" stroke="#183c34" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></marker>'
        '</defs>',
        f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
        f'<rect x="12" y="12" width="{w - 24}" height="{h - 24}" rx="14" fill="#f6f3e9"/>',
        # 左面板框与标题
        '<text x="34" y="42" class="t h">第 7 步红色积木底面高度（逐帧读取）</text>',
        f'<rect x="{px0}" y="{py0}" width="{pw}" height="{ph}" rx="6" fill="#ffffff" stroke="#94a99a" stroke-width="1.2"/>',
        # 绿色积木占据区域（x >= x_edge, z <= 32 mm）
        f'<rect x="{x_edge:.1f}" y="{y_green_top:.1f}" width="{px1 - x_edge:.1f}" height="{py1 - y_green_top:.1f}" fill="#e6f0e9" fill-opacity="0.82"/>',
        f'<line x1="{px0}" y1="{y_green_top:.1f}" x2="{px1}" y2="{y_green_top:.1f}" stroke="#2d6a58" stroke-width="1.6" stroke-dasharray="6 4"/>',
    ]
    for z_val in (0, 15, 30, 45, 60):
        yy = gz(z_val)
        if z_val > 0:
            parts.append(f'<line x1="{px0}" y1="{yy:.1f}" x2="{px1}" y2="{yy:.1f}" stroke="#e3e6df" stroke-width="1"/>')
        parts.append(f'<text x="{px0 - 8}" y="{yy + 4:.1f}" text-anchor="end" class="t tick">{z_val}</text>')
    parts.append('<text x="26" y="198" transform="rotate(-90 26 198)" text-anchor="middle" class="t sub">红色积木底面高度 (mm)</text>')

    for d_val in (120, 90, 60, 30, 0):
        xx = gx(d_val)
        parts.append(f'<line x1="{xx:.1f}" y1="{py0}" x2="{xx:.1f}" y2="{py1}" stroke="#e3e6df" stroke-width="1"/>')
        parts.append(f'<text x="{xx:.1f}" y="{py1 + 18}" text-anchor="middle" class="t tick">{d_val}</text>')
    parts.append(f'<text x="{(px0 + px1) / 2:.1f}" y="{py1 + 38}" text-anchor="middle" class="t sub">距绿色积木原中心的水平距离 (mm，由远及近 →)</text>')
    # 顶面高度文字放在网格线之后绘制，避免被纵线压字
    parts.append(f'<text x="{px0 + 8}" y="{y_green_top - 7:.1f}" class="t g">绿色积木顶面 32.0 mm</text>')

    # 边缘接触竖线
    parts.append(f'<line x1="{x_edge:.1f}" y1="{py0}" x2="{x_edge:.1f}" y2="{py1}" stroke="#607167" stroke-width="1.4" stroke-dasharray="4 4"/>')
    parts.append(f'<text x="{x_edge:.1f}" y="{py0 - 8}" text-anchor="middle" class="t sub">抵达绿色积木边缘（39.2 mm）</text>')

    # 两条高度轨迹曲线
    parts.append(f'<polyline points="{poly1}" fill="none" stroke="#183c34" stroke-width="2.8" stroke-linejoin="round"/>')
    parts.append(f'<polyline points="{poly2}" fill="none" stroke="#a83b2d" stroke-width="2.8" stroke-linejoin="round"/>')

    # 边缘处标注点与线旁直标（红字内收对齐，确保右侧留白充裕不触边框）
    parts.append(f'<circle cx="{x_edge:.1f}" cy="{y1_edge:.1f}" r="5.5" fill="#183c34" stroke="#ffffff" stroke-width="2"/>')
    parts.append(f'<circle cx="{x_edge:.1f}" cy="{y2_edge:.1f}" r="5.5" fill="#a83b2d" stroke="#ffffff" stroke-width="2"/>')
    parts.append(f'<text x="{x_edge - 10:.1f}" y="{y1_edge - 24:.1f}" text-anchor="end" class="t c1">第一遍（目标 70 mm）</text>')
    parts.append(f'<text x="{x_edge - 10:.1f}" y="{y1_edge - 7:.1f}" text-anchor="end" class="t c1">37.6 mm（高出 5.6 mm）</text>')
    parts.append(f'<text x="{x_edge + 6:.1f}" y="{y2_edge + 24:.1f}" class="t c2" style="font-size:11.8px">第二遍（目标 60 mm）</text>')
    parts.append(f'<text x="{x_edge + 6:.1f}" y="{y2_edge + 42:.1f}" class="t c2" style="font-size:11.8px">30.8 mm（低 1.2 mm）</text>')
    parts.append(f'<text x="{x_edge + 6:.1f}" y="{y2_edge + 60:.1f}" class="t c2" style="font-size:11.8px">撞开绿色积木 32.6 mm</text>')

    # 右面板：俯视柱面插值路径真实几何
    parts.append('<text x="596" y="42" class="t h">俯视运动路径（柱面插值）</text>')
    parts.append(f'<rect x="{rx0}" y="{ry0}" width="{rw}" height="{rh}" rx="8" fill="#ffffff" stroke="#94a99a" stroke-width="1.2"/>')
    parts.append(f'<line x1="{bx:.1f}" y1="{by:.1f}" x2="{sx:.1f}" y2="{sy:.1f}" stroke="#cbd5cc" stroke-width="1.2" stroke-dasharray="3 3"/>')
    parts.append(f'<line x1="{bx:.1f}" y1="{by:.1f}" x2="{ex:.1f}" y2="{ey:.1f}" stroke="#cbd5cc" stroke-width="1.2" stroke-dasharray="3 3"/>')
    parts.append(f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{ex:.1f}" y2="{ey:.1f}" stroke="#94a99a" stroke-width="1.6" stroke-dasharray="5 4"/>')
    parts.append(f'<polyline points="{cyl_poly}" fill="none" stroke="#183c34" stroke-width="2.8" marker-end="url(#a1)"/>')
    parts.append(f'<line x1="{lm_x:.1f}" y1="{lm_y:.1f}" x2="{cm_x:.1f}" y2="{cm_y:.1f}" stroke="#8b6228" stroke-width="2"/>')
    parts.append(f'<circle cx="{bx:.1f}" cy="{by:.1f}" r="6.5" fill="#183c34"/>')
    parts.append(f'<text x="{bx + 9:.1f}" y="{by + 4:.1f}" class="t sub" style="font-weight:700;fill:#183c34">底座</text>')
    parts.append(f'<rect x="{sx - 7:.1f}" y="{sy - 7:.1f}" width="14" height="14" rx="2" fill="#a83b2d" stroke="#ffffff" stroke-width="1.5"/>')
    parts.append(f'<text x="{sx - 10:.1f}" y="{sy + 22:.1f}" text-anchor="end" class="t sub">抓起位置（z = 12 mm）</text>')
    parts.append(f'<rect x="{ex - 7:.1f}" y="{ey - 7:.1f}" width="14" height="14" rx="2" fill="#2d6a58" stroke="#ffffff" stroke-width="1.5"/>')
    parts.append(f'<text x="{ex - 10:.1f}" y="{ey - 12:.1f}" text-anchor="end" class="t g">绿色积木上方</text>')
    parts.append(f'<text x="{lm_x - 8:.1f}" y="{lm_y + 4:.1f}" text-anchor="end" class="t tick">空间直线（未采用）</text>')
    parts.append(f'<text x="{cm_x + 8:.1f}" y="{cm_y - 8:.1f}" class="t c1">柱面弧线</text>')
    parts.append(f'<text x="{cm_x + 8:.1f}" y="{cm_y + 10:.1f}" class="t sub" style="fill:#8b6228;font-weight:700">偏出 {prof1["lateral_bow_mm"]:.1f} mm</text>')
    parts.append(f'<text x="{rx0 + 6}" y="{ry0 + rh + 24}" class="t sub">离底座的距离、方位角与高度</text>')
    parts.append(f'<text x="{rx0 + 6}" y="{ry0 + rh + 42}" class="t sub">均随运动进度均匀变化</text>')
    parts.append('<text x="34" y="402" class="t sub">说明：两遍夹住红色积木后都未先竖直抬起，高度随移动同步爬升。目标选 60 mm 时，红色积木抵达边缘仍低于绿色积木顶面。</text>')
    parts.append("</svg>")

    Path(out_path).write_text("\n".join(parts).rstrip("\n"), encoding="utf-8")
    return Path(out_path)


def _render_seed594_descent_nudge(out_path):
    """生成图 5：种子 594 代码编排双栏棚拍静图（左：第 5 步下降到位却推偏绿色积木 17.4 mm；右：第 11 步抬离后落空）。"""
    _ensure_experiments_on_path()
    from harness.tool import call as tool_call
    from robots import so101
    from robots.so101.tools import tools as so101_tools
    from tasks import stack

    pw, ph = 516, 400
    gap = 8
    total_w = pw * 2 + gap
    top_h, bot_h = 52, 46
    total_h = top_h + ph + bot_h

    w = stack.World(594)
    rob = so101.connect(w)
    ts = so101_tools(rob)
    w.model.geom("stand").rgba[3] = 0
    red0, green0 = w.block("red"), w.block("green")
    g0_xy = (round(green0.x, 4), round(green0.y, 4))
    g0_pos = np.array([green0.x, green0.y, green0.z])
    g0_yaw = green0.yaw

    rl = tool_call(ts, "locate", {"color": "red"})
    gl = tool_call(ts, "locate", {"color": "green"})
    tool_call(ts, "set_gripper", {"state": "open"})
    tool_call(ts, "move_gripper", {"x": rl["x"], "y": rl["y"], "z": 0.06, "yaw": rl["yaw"]})

    # 第 5 步下降（记录活动夹指与绿色积木接触位置）
    gb_id = w.model.body("green_block").id
    jaw_id = w.model.body("moving_jaw_so101_v1").id
    hit_pts = []

    def watch():
        for ci in range(w.data.ncon):
            c = w.data.contact[ci]
            b1, b2 = int(w.model.geom_bodyid[c.geom1]), int(w.model.geom_bodyid[c.geom2])
            if {b1, b2} == {gb_id, jaw_id}:
                hit_pts.append(c.pos.copy())

    rob.after_step = watch
    res5 = tool_call(ts, "move_gripper", {"x": rl["x"], "y": rl["y"], "z": 0.012, "yaw": rl["yaw"]})
    rob.after_step = None
    g5 = w.block("green")
    g5_shift_mm = math.dist(g0_xy, (round(g5.x, 4), round(g5.y, 4))) * 1000.0
    hit_pt = np.mean(hit_pts, axis=0) if hit_pts else w.data.geom("moving_jaw_sph_tip2").xpos.copy()

    # 同机位侧俯视（方位角垂直于绿色积木位移方向，让原位虚线框与位移箭头清晰错开）
    cam, opt = make_camera(
        lookat=[(red0.x + green0.x) / 2 - 0.008, (red0.y + green0.y) / 2 - 0.004, 0.020],
        distance=0.33, azimuth=134, elevation=-46,
    )
    pts5 = {
        "g_before": (g0_pos[0], g0_pos[1], 0.031),
        "g_after": (g5.x, g5.y, g5.z + 0.015),
        "jaw": tuple(w.data.geom("moving_jaw_sph_tip2").xpos),
        "hit": tuple(hit_pt),
    }
    pts5.update(_block_footprint_corners(g0_pos[0], g0_pos[1], g0_yaw, half=0.016, z=0.002))
    im5, uv5 = render_still(w, cam, opt, width=pw, height=ph, supersample=2, points_3d=pts5)

    # 继续执行第 6–12 步：闭合抓起（验证不是抓空）、搬运松手、抬离并收回机械臂（彻底消除夹爪遮挡）
    res6 = tool_call(ts, "set_gripper", {"state": "close"})
    tool_call(ts, "move_gripper", {"x": rl["x"], "y": rl["y"], "z": 0.06})
    tool_call(ts, "move_gripper", {"x": gl["x"], "y": gl["y"], "z": 0.06})
    tool_call(ts, "move_gripper", {"x": gl["x"], "y": gl["y"], "z": 0.046})
    tool_call(ts, "set_gripper", {"state": "open"})
    tool_call(ts, "move_gripper", {"x": gl["x"], "y": gl["y"], "z": 0.075})
    tool_call(ts, "rest", {})

    r12, g12 = w.block("red"), w.block("green")
    pts12 = {
        "red_end": (r12.x, r12.y, r12.z + 0.014),
        "green_end": (g12.x, g12.y, g12.z + 0.014),
    }
    pts12.update(_block_footprint_corners(g0_pos[0], g0_pos[1], g0_yaw, half=0.016, z=0.002))
    im12, uv12 = render_still(w, cam, opt, width=pw, height=ph, supersample=2, points_3d=pts12)

    comb = Image.new("RGB", (total_w, total_h), (241, 245, 249))
    comb.paste(im5, (0, top_h))
    comb.paste(im12, (pw + gap, top_h))

    gbx, gby = uv5["g_before"][0], uv5["g_before"][1] + top_h
    gax, gay = uv5["g_after"][0], uv5["g_after"][1] + top_h
    fc5 = [(uv5[f"fc{i}"][0], uv5[f"fc{i}"][1] + top_h) for i in range(4)]
    poly5 = " ".join(f"{px:.1f},{py:.1f}" for px, py in fc5)
    low5 = max(fc5, key=lambda pt: pt[1])

    fc12 = [(uv12[f"fc{i}"][0] + pw + gap, uv12[f"fc{i}"][1] + top_h) for i in range(4)]
    poly12 = " ".join(f"{px:.1f},{py:.1f}" for px, py in fc12)
    rx12, ry12 = uv12["red_end"][0] + pw + gap, uv12["red_end"][1] + top_h

    svg = "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total_w} {total_h}">',
        f"<style>.hd{{font-family:{SVG_FONT_FAMILY};font-size:18px;font-weight:700;fill:#1e293b}}"
        f".em{{font-family:{SVG_FONT_FAMILY};font-size:15px;font-weight:700;fill:#991b1b}}"
        f".blue{{font-family:{SVG_FONT_FAMILY};font-size:15px;font-weight:700;fill:#1d4ed8}}"
        f".note{{font-family:{SVG_FONT_FAMILY};font-size:14px;font-weight:600;fill:#334155}}"
        f".rpill{{fill:#fef2f2;fill-opacity:0.96;stroke:#dc2626;stroke-width:1.6}}"
        f".bpill{{fill:#eff6ff;fill-opacity:0.96;stroke:#1d4ed8;stroke-width:1.6}}</style>",
        '<defs>'
        '<marker id="barr" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">'
        '<path d="M 0 1 L 8 5 L 0 9 z" fill="#1d4ed8"/></marker>'
        '<marker id="rarr" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">'
        '<path d="M 0 1 L 8 5 L 0 9 z" fill="#dc2626"/></marker>'
        '</defs>',
        f'<rect x="0" y="0" width="{pw}" height="{top_h}" fill="#e2e8f0"/>',
        f'<rect x="{pw + gap}" y="0" width="{pw}" height="{top_h}" fill="#e2e8f0"/>',
        f'<text x="{pw / 2:.1f}" y="33" text-anchor="middle" class="hd">第 5 步（2.42 s）· 下降到位却已推偏绿色积木</text>',
        f'<text x="{pw + gap + pw / 2:.1f}" y="33" text-anchor="middle" class="hd">回合结束（8.21 s）· 在旧坐标处松手后落空</text>',
        f'<rect x="0" y="{top_h + ph}" width="{pw}" height="{bot_h}" fill="#f8fafc"/>',
        f'<rect x="{pw + gap}" y="{top_h + ph}" width="{pw}" height="{bot_h}" fill="#f8fafc"/>',
        f'<line x1="0" y1="{top_h + ph}" x2="{pw}" y2="{top_h + ph}" stroke="#cbd5e1" stroke-width="1.2"/>',
        f'<line x1="{pw + gap}" y1="{top_h + ph}" x2="{total_w}" y2="{top_h + ph}" stroke="#cbd5e1" stroke-width="1.2"/>',
        f'<text x="{pw / 2:.1f}" y="{top_h + ph + 28}" text-anchor="middle" class="note">reached=true（三维位置误差 {res5["position_error"] * 1000:.1f} mm），第 6 步开口宽度 {res6["width"] * 1000:.1f} mm</text>',
        f'<text x="{pw + gap + pw / 2:.1f}" y="{top_h + ph + 28}" text-anchor="middle" class="note">代码编排照常报 done，独立评分器判失败</text>',
        # 左栏：绿色积木原位蓝色虚线框 + 推偏箭头 + 说明胶囊
        f'<polygon points="{poly5}" fill="none" stroke="#ffffff" stroke-width="5.2" stroke-dasharray="7 5" stroke-linejoin="round"/>',
        f'<polygon points="{poly5}" fill="none" stroke="#1d4ed8" stroke-width="2.8" stroke-dasharray="7 5" stroke-linejoin="round"/>',
        f'<line x1="{gbx:.1f}" y1="{gby:.1f}" x2="{gax:.1f}" y2="{gay:.1f}" stroke="#ffffff" stroke-width="5.4"/>',
        f'<line x1="{gbx:.1f}" y1="{gby:.1f}" x2="{gax:.1f}" y2="{gay:.1f}" stroke="#1d4ed8" stroke-width="2.8" marker-end="url(#barr)"/>',
        f'<circle cx="{gbx:.1f}" cy="{gby:.1f}" r="4.5" fill="#1d4ed8" stroke="#ffffff" stroke-width="2"/>',
        f'<line x1="{low5[0]:.1f}" y1="{low5[1] + 4:.1f}" x2="{pw / 2:.1f}" y2="394" stroke="#1d4ed8" stroke-width="2.2" stroke-dasharray="5 4"/>',
        f'<rect x="26" y="394" width="{pw - 52}" height="42" rx="8" class="bpill"/>',
        f'<text x="{pw / 2:.1f}" y="420" text-anchor="middle" class="blue">蓝色虚线框为原位，下降途中活动夹指推偏绿色积木 {g5_shift_mm:.1f} mm</text>',
        # 右栏：绿色积木原位蓝色虚线框 + 指向滑落红色积木底缘的红色虚线箭头与说明胶囊
        f'<polygon points="{poly12}" fill="none" stroke="#ffffff" stroke-width="5.2" stroke-dasharray="7 5" stroke-linejoin="round"/>',
        f'<polygon points="{poly12}" fill="none" stroke="#1d4ed8" stroke-width="2.8" stroke-dasharray="7 5" stroke-linejoin="round"/>',
        f'<line x1="{pw + gap + pw / 2:.1f}" y1="394" x2="{rx12 + 4:.1f}" y2="{ry12 + 34:.1f}" stroke="#dc2626" stroke-width="2.3" stroke-dasharray="5 4" marker-end="url(#rarr)"/>',
        f'<rect x="{pw + gap + 36}" y="394" width="{pw - 72}" height="42" rx="8" class="rpill"/>',
        f'<text x="{pw + gap + pw / 2:.1f}" y="420" text-anchor="middle" class="em">在旧坐标处松手后，红色积木滑落到桌垫上</text>',
        "</svg>",
    ])
    composite_svg(comb, svg).save(out_path)
    return out_path


def _render_orchestration_loop_svg(out_path):
    """生成图 1：理论正文同风格纯概念编排循环 4 步流转示意图 SVG（米白底+深松绿+琥珀沙，含作者元数据）。"""
    svg = "\n".join([
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 880 326">',
        SVG_AUTHOR_METADATA,
        f"<style>.t{{font-family:{SVG_FONT_FAMILY};fill:#183c34}}"
        f".h{{font-size:17px;font-weight:700}}"
        f".sub{{font-size:13.5px;fill:#496358}}"
        f".chip{{font-size:13.5px;font-weight:600;fill:#183c34}}"
        f".lbl{{font-size:13.5px;font-weight:600;fill:#496358}}"
        f".rej{{font-size:13px;font-weight:600;fill:#a83b2d}}"
        f".ex{{font-size:13.5px;fill:#496358}}"
        f".extag{{font-size:12.5px;font-weight:600}}</style>",
        '<defs>'
        '<marker id="arr" viewBox="0 0 12 12" refX="10" refY="6" markerWidth="7" markerHeight="7" orient="auto">'
        '<path d="M 2 2 L 10 6 L 2 10" fill="none" stroke="#496358" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></marker>'
        '<marker id="arr-ink" viewBox="0 0 12 12" refX="10" refY="6" markerWidth="6.5" markerHeight="6.5" orient="auto">'
        '<path d="M 2 2 L 10 6 L 2 10" fill="none" stroke="#183c34" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></marker>'
        '<marker id="arr-amb" viewBox="0 0 12 12" refX="10" refY="6" markerWidth="7" markerHeight="7" orient="auto">'
        '<path d="M 2 2 L 10 6 L 2 10" fill="none" stroke="#8b6228" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></marker>'
        '<marker id="rarr" viewBox="0 0 12 12" refX="10" refY="6" markerWidth="6.5" markerHeight="6.5" orient="auto">'
        '<path d="M 2 2 L 10 6 L 2 10" fill="none" stroke="#a83b2d" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></marker>'
        '</defs>',
        '<rect width="880" height="326" fill="#ffffff"/>',
        '<rect x="12" y="12" width="856" height="302" rx="14" fill="#f6f3e9"/>',
        # 顶部下一轮回环
        '<path d="M 792 112 L 792 42 L 42 42 L 42 156 L 62 156" fill="none" stroke="#496358" stroke-width="2" stroke-linejoin="round" marker-end="url(#arr)"/>',
        '<rect x="364" y="28" width="152" height="28" rx="14" fill="#ffffff" stroke="#94a99a" stroke-width="1.3"/>',
        '<text x="440" y="47" text-anchor="middle" class="t lbl">带着新结果进入下一轮</text>',
        # 节点 1：读取观测
        '<rect x="68" y="112" width="144" height="88" rx="10" fill="#ffffff" stroke="#94a99a" stroke-width="1.5"/>',
        '<text x="140" y="148" text-anchor="middle" class="t h">1. 读取观测</text>',
        '<text x="140" y="176" text-anchor="middle" class="t sub">夹爪位置与开口</text>',
        '<line x1="212" y1="156" x2="244" y2="156" stroke="#183c34" stroke-width="2.2" marker-end="url(#arr-ink)"/>',
        # 节点 2：决定下一步（理论篇琥珀沙高亮卡槽）
        '<rect x="250" y="98" width="212" height="116" rx="10" fill="#f2e7d2" stroke="#8b6228" stroke-width="1.8"/>',
        '<text x="356" y="130" text-anchor="middle" class="t h">2. 决定下一步</text>',
        '<text x="356" y="153" text-anchor="middle" class="t sub">只换这一格，外层循环不变</text>',
        '<rect x="268" y="168" width="82" height="32" rx="8" fill="#183c34"/>',
        '<text x="309" y="189" text-anchor="middle" class="t chip" style="fill:#ffffff">代码规则</text>',
        '<rect x="362" y="168" width="82" height="32" rx="8" fill="#ffffff" stroke="#8b6228" stroke-width="1.4"/>',
        '<text x="403" y="189" text-anchor="middle" class="t chip" style="fill:#8b6228">大模型</text>',
        '<line x1="462" y1="156" x2="494" y2="156" stroke="#183c34" stroke-width="2.2" marker-end="url(#arr-ink)"/>',
        # 节点 3：门控并执行（深松绿框突出安全关口）
        '<rect x="500" y="112" width="164" height="88" rx="10" fill="#ffffff" stroke="#183c34" stroke-width="2"/>',
        '<text x="582" y="148" text-anchor="middle" class="t h">3. 门控并执行</text>',
        '<text x="582" y="176" text-anchor="middle" class="t sub">合规才让机械臂动作</text>',
        # 门控拒绝说明（低饱和砖红虚线）
        '<path d="M 582 112 L 582 80 L 746 80 L 746 106" fill="none" stroke="#a83b2d" stroke-width="1.6" stroke-dasharray="5 4" stroke-linejoin="round" marker-end="url(#rarr)"/>',
        '<text x="664" y="72" text-anchor="middle" class="t rej">不合规则：拒绝并记下原因</text>',
        '<line x1="664" y1="156" x2="696" y2="156" stroke="#183c34" stroke-width="2.2" marker-end="url(#arr-ink)"/>',
        # 节点 4：写入执行记录
        '<rect x="702" y="112" width="144" height="88" rx="10" fill="#ffffff" stroke="#94a99a" stroke-width="1.5"/>',
        '<text x="774" y="148" text-anchor="middle" class="t h">4. 写入执行记录</text>',
        '<text x="774" y="176" text-anchor="middle" class="t sub">返回结果与新观测</text>',
        # 底部两条分源退出虚线：外层循环（预算/取消/异常）与决策部分（完成/放弃）
        '<path d="M 42 156 L 42 246 L 236 246 L 236 264" fill="none" stroke="#496358" stroke-width="1.6" stroke-dasharray="4 4" stroke-linejoin="round" marker-end="url(#arr)"/>',
        '<text x="54" y="238" class="t extag" style="fill:#496358">外层循环：预算上限 / 取消请求 / 异常</text>',
        '<line x1="356" y1="214" x2="356" y2="264" stroke="#8b6228" stroke-width="1.6" stroke-dasharray="4 4" marker-end="url(#arr-amb)"/>',
        '<text x="368" y="246" class="t extag" style="fill:#8b6228">决策部分：完成 / 放弃</text>',
        # 底部退出通道栏
        '<rect x="96" y="268" width="688" height="32" rx="16" fill="#ffffff" stroke="#94a99a" stroke-width="1.3"/>',
        '<text x="440" y="289" text-anchor="middle" class="t ex">任务完成、放弃，或者达到预算上限、收到取消请求、发生异常时，退出循环并记下原因</text>',
        "</svg>",
    ])
    Path(out_path).write_text(svg.rstrip("\n"), encoding="utf-8")
    return Path(out_path)


def render_lab3_assets(out_dir=None, rec_51_fixed=None, rec_51_code=None):
    """生成实验 3 全部 6 份视觉素材（3 矢量 SVG + 2 双栏 H.264 MP4 + 1 双栏棚拍静图）。"""
    out_dir = Path(out_dir) if out_dir is not None else (RECORDINGS_DIR / "lab3")
    out_dir.mkdir(parents=True, exist_ok=True)
    rec_seed2 = SIM_DIR / "03" / "recorded" / "seed-2.jsonl"
    rec_seed2_again = SIM_DIR / "03" / "recorded" / "seed-2-again.jsonl"
    generated = {}

    generated["orchestration_loop.svg"] = _render_orchestration_loop_svg(
        out_dir / "orchestration_loop.svg"
    )
    if rec_51_fixed and rec_51_code:
        generated["seed51_code_recovery.mp4"] = _capture_seed51_recovery_video(
            rec_51_fixed, rec_51_code, out_dir / "seed51_code_recovery.mp4"
        )
    generated["llm_turn_times.svg"] = _render_llm_turn_times_svg(
        rec_seed2, out_dir / "llm_turn_times.svg"
    )
    generated["two_replays_carry.mp4"] = _capture_two_replays_carry_video(
        rec_seed2, rec_seed2_again, out_dir / "two_replays_carry.mp4"
    )
    prof1 = trace_seed2_carry_profile(rec_seed2)
    prof2 = trace_seed2_carry_profile(rec_seed2_again)
    generated["carry_height_profile.svg"] = _render_carry_height_profile_svg(
        prof1, prof2, out_dir / "carry_height_profile.svg"
    )
    generated["seed594_descent_nudge.png"] = _render_seed594_descent_nudge(
        out_dir / "seed594_descent_nudge.png"
    )
    return generated
