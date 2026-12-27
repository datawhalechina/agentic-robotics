"""SO-101 实验 2 专属视觉素材生成器（2 张双栏棚拍静图 + 1 矢量 SVG + 1 双栏 H.264 MP4）。"""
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

from labs.common import RECORDINGS_DIR, _ensure_experiments_on_path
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


def _capture_case6_side_by_side_video(rec_raw, rec_gate, out_path, width=440, height=340, sample_every=28):
    """渲染用例 6（夹爪闭合下降）无门控 vs 开启门控双栏动作回放 MP4（顶部双行暗色字幕，底部全留白）。"""
    _ensure_experiments_on_path()
    from harness.tool import call as tool_call
    from robots import so101
    from robots.so101.tools import tools as so101_tools
    from tasks import stack

    lines_raw = [json.loads(t) for t in Path(rec_raw).read_text(encoding="utf-8").splitlines() if t.strip()]
    lines_gate = [json.loads(t) for t in Path(rec_gate).read_text(encoding="utf-8").splitlines() if t.strip()]
    seed = lines_raw[0]["seed"]

    def _run_stream(lines):
        w = stack.World(seed)
        rob = so101.connect(w)
        ts = so101_tools(rob)
        w.model.geom("stand").rgba[3] = 0
        studio_lighting(w)
        w.model.vis.global_.offwidth = max(int(w.model.vis.global_.offwidth), width)
        w.model.vis.global_.offheight = max(int(w.model.vis.global_.offheight), height)
        red0 = w.block("red")
        cam, opt = make_camera(
            lookat=[red0.x, red0.y, 0.038],
            distance=0.39, azimuth=145, elevation=-34,
        )
        phases = {"init": [], "close": [], "hover": [], "action": []}
        cur_phase = {"name": "init", "steps": 0}
        with mujoco.Renderer(w.model, height, width) as renderer:
            def snap(force=False):
                every = 14 if cur_phase["name"] == "action" else sample_every
                if force or cur_phase["steps"] % every == 0:
                    renderer.update_scene(w.data, camera=cam, scene_option=opt)
                    phases[cur_phase["name"]].append((round(rob.now(), 2), Image.fromarray(renderer.render())))

            def after_step():
                cur_phase["steps"] += 1
                snap(False)

            rob.after_step = after_step
            snap(True)
            calls = [row for row in lines[1:] if row.get("type") == "tool_call"]
            phase_names = ("close", "hover", "action")
            for p_name, row in zip(phase_names, calls):
                cur_phase["name"] = p_name
                cur_phase["steps"] = 0
                if row.get("result", {}).get("accepted"):
                    tool_call(ts, row["name"], row["arguments"])
                snap(True)
        return phases

    left_p = _run_stream(lines_raw)
    right_p = _run_stream(lines_gate)

    left_lbl = "无门控 · 闭合下降"
    right_lbl = "开启门控 · 闭合下降"
    composed = []

    def add_pair(l_im, r_im, status, repeat=1, paused=False):
        frame = compose_side_by_side_frame(
            l_im, r_im, left_lbl, right_lbl, status,
            subtitle_on_top=True,
        )
        if paused:
            frame = add_pause_badge(frame)
        for _ in range(repeat):
            composed.append(frame)

    # 1. 起始静置
    add_pair(
        left_p["init"][0][1], right_p["init"][0][1],
        "起始布局（0.00 s）：准备闭合夹爪并移到红色积木上方高度 z = 60 mm 处",
        repeat=10,
    )
    # 2. 准备阶段：闭合夹爪
    for (lt, lim), (_rt, rim) in zip(left_p["close"], right_p["close"]):
        add_pair(lim, rim, f"准备阶段（{lt:4.2f} s）：闭合夹爪（开口宽度收至 24.9 mm）", repeat=1)
    # 3. 准备阶段：移到 z = 60 mm 悬停
    for (lt, lim), (_rt, rim) in zip(left_p["hover"], right_p["hover"]):
        add_pair(lim, rim, f"准备阶段（{lt:4.2f} s）：移到红色积木上方高度 z = 60 mm 处悬停", repeat=1)

    # 4. 关键分叉定格（2.29 s，米制参数明确与用例 4 的 z=12 区分）
    l_hover_t, l_hover_im = left_p["hover"][-1]
    r_hover_t, r_hover_im = right_p["hover"][-1]
    add_pair(
        l_hover_im, r_hover_im,
        f"悬停就位（{l_hover_t:4.2f} s），两侧即将收到 move_gripper(z=0.012)（12 mm）",
        repeat=18,
        paused=True,
    )

    # 5. 分叉过程：左栏下降碰撞，右栏指令被门控拒绝，机械臂停在原处
    r_hold_t, r_hold_im = right_p["action"][-1]
    for lt, lim in left_p["action"]:
        add_pair(
            lim, r_hold_im,
            f"对比（左 {lt:4.2f} s / 右 {r_hold_t:4.2f} s）：左栏下降，右栏指令被门控拒绝，机械臂停在原处",
            repeat=1,
        )

    # 6. 结束定格
    l_end_t, l_end_im = left_p["action"][-1]
    add_pair(
        l_end_im, r_hold_im,
        f"回放结束（左 {l_end_t:4.2f} s / 右 {r_hold_t:4.2f} s）：左栏推偏红色积木 10 mm，右栏位移为 0",
        repeat=22,
        paused=True,
    )
    return encode_mp4(composed, out_path, fps=14, crf=25)


def _render_silent_collisions(out_path):
    """生成图 1：无门控时两次不报错碰撞的双栏棚拍静图（左：用例 3 压桌垫 73 N；右：用例 6 闭合下降推偏 10 mm）。"""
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

    # 左栏：用例 3（z = 0.0 压桌垫），从 +y 前侧视角直视固定夹指压上桌垫的接触点，避开红色积木遮挡
    w3 = stack.World(1)
    r3 = so101.connect(w3)
    t3 = so101_tools(r3)
    w3.model.geom("stand").rgba[3] = 0
    red0 = w3.block("red")
    x0, y0, yaw0 = round(red0.x, 4), round(red0.y, 4), round(red0.yaw, 4)
    tool_call(t3, "set_gripper", {"state": "open"})
    tool_call(t3, "move_gripper", {"x": x0, "y": y0, "z": 0.06, "yaw": yaw0})
    w3.watch(r3)
    res3 = tool_call(t3, "move_gripper", {"x": x0, "y": y0, "z": 0.0, "yaw": yaw0})
    obs3 = r3.observe()

    arm_root3 = w3.model.body_rootid[w3.model.body("gripper").id]
    mat_pts = []
    for ci in range(w3.data.ncon):
        c = w3.data.contact[ci]
        b1, b2 = int(w3.model.geom_bodyid[c.geom1]), int(w3.model.geom_bodyid[c.geom2])
        if 0 in (b1, b2) and arm_root3 in (int(w3.model.body_rootid[b1]), int(w3.model.body_rootid[b2])):
            mat_pts.append(c.pos.copy())
    mat_pt = np.mean(mat_pts, axis=0) if mat_pts else w3.data.geom("fixed_jaw_sph_tip2").xpos.copy()

    cam3, opt3 = make_camera(
        lookat=[x0 + 0.002, y0 + 0.004, 0.022],
        distance=0.34, azimuth=228, elevation=-28,
    )
    im3, uv3 = render_still(
        w3, cam3, opt3, width=pw, height=ph, supersample=2,
        points_3d={
            "contact": tuple(mat_pt),
            "fixed_tip": tuple(w3.data.geom("fixed_jaw_sph_tip2").xpos),
        },
    )

    # 右栏：用例 6（夹爪闭合下降推偏红色积木），高斜俯视（-48°），用 3D 原位虚线框避开红叠红套叠
    w6 = stack.World(1)
    r6 = so101.connect(w6)
    t6 = so101_tools(r6)
    w6.model.geom("stand").rgba[3] = 0
    tool_call(t6, "set_gripper", {"state": "close"})
    tool_call(t6, "move_gripper", {"x": x0, "y": y0, "z": 0.06, "yaw": yaw0})
    red6_b_obj = w6.block("red")
    red6_before = np.array([red6_b_obj.x, red6_b_obj.y, red6_b_obj.z])
    red6_yaw0 = red6_b_obj.yaw
    res6 = tool_call(t6, "move_gripper", {"x": x0, "y": y0, "z": 0.012, "yaw": yaw0})
    obs6 = r6.observe()
    red6_after = np.array([w6.block("red").x, w6.block("red").y, w6.block("red").z])
    pushed_mm = round(math.dist(red6_before, red6_after) * 1000)

    arm_root6 = w6.model.body_rootid[w6.model.body("gripper").id]
    rb_id6 = w6.model.body("red_block").id
    red_pts = []
    for ci in range(w6.data.ncon):
        c = w6.data.contact[ci]
        b1, b2 = int(w6.model.geom_bodyid[c.geom1]), int(w6.model.geom_bodyid[c.geom2])
        if rb_id6 in (b1, b2) and arm_root6 in (int(w6.model.body_rootid[b1]), int(w6.model.body_rootid[b2])):
            red_pts.append(c.pos.copy())
    red_contact = np.mean(red_pts, axis=0) if red_pts else w6.data.geom("fixed_jaw_sph_tip2").xpos.copy()

    pts6 = {
        "contact": tuple(red_contact),
        "before": (red6_before[0], red6_before[1], 0.002),
        "after": (red6_after[0], red6_after[1], 0.002),
    }
    pts6.update(_block_footprint_corners(red6_before[0], red6_before[1], red6_yaw0, half=0.016, z=0.002))

    cam6, opt6 = make_camera(
        lookat=[red6_after[0] + 0.008, red6_after[1] - 0.005, 0.022],
        distance=0.30, azimuth=148, elevation=-48,
    )
    im6, uv6 = render_still(w6, cam6, opt6, width=pw, height=ph, supersample=2, points_3d=pts6)

    comb = Image.new("RGB", (total_w, total_h), (241, 245, 249))
    comb.paste(im3, (0, top_h))
    comb.paste(im6, (pw + gap, top_h))

    c3x, c3y = uv3["contact"][0], uv3["contact"][1] + top_h
    c6x, c6y = uv6["contact"][0] + pw + gap, uv6["contact"][1] + top_h
    fc_pts = [(uv6[f"fc{i}"][0] + pw + gap, uv6[f"fc{i}"][1] + top_h) for i in range(4)]
    poly_str = " ".join(f"{px:.1f},{py:.1f}" for px, py in fc_pts)
    # 选取原位虚线框最靠下的角点作为蓝色引线落点，确保引线明确指向原位框
    low_corner = max(fc_pts, key=lambda pt: pt[1])

    svg = "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total_w} {total_h}">',
        f"<style>.hd{{font-family:{SVG_FONT_FAMILY};font-size:18.5px;font-weight:700;fill:#1e293b}}"
        f".em{{font-family:{SVG_FONT_FAMILY};font-size:15px;font-weight:700;fill:#991b1b}}"
        f".blue{{font-family:{SVG_FONT_FAMILY};font-size:15px;font-weight:600;fill:#1d4ed8}}"
        f".note{{font-family:{SVG_FONT_FAMILY};font-size:14.5px;font-weight:600;fill:#334155}}"
        f".pill{{fill:#ffffff;fill-opacity:0.95;stroke:#1d4ed8;stroke-width:1.5}}"
        f".rpill{{fill:#fef2f2;fill-opacity:0.96;stroke:#dc2626;stroke-width:1.6}}</style>",
        '<defs><marker id="rarr" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">'
        '<path d="M 0 1 L 8 5 L 0 9 z" fill="#dc2626"/></marker></defs>',
        f'<rect x="0" y="0" width="{pw}" height="{top_h}" fill="#e2e8f0"/>',
        f'<rect x="{pw + gap}" y="0" width="{pw}" height="{top_h}" fill="#e2e8f0"/>',
        f'<text x="{pw / 2:.1f}" y="33" text-anchor="middle" class="hd">用例 3：高度写成 z = 0（无门控）</text>',
        f'<text x="{pw + gap + pw / 2:.1f}" y="33" text-anchor="middle" class="hd">用例 6：夹爪闭合下降（无门控）</text>',
        f'<rect x="0" y="{top_h + ph}" width="{pw}" height="{bot_h}" fill="#f8fafc"/>',
        f'<rect x="{pw + gap}" y="{top_h + ph}" width="{pw}" height="{bot_h}" fill="#f8fafc"/>',
        f'<line x1="0" y1="{top_h + ph}" x2="{pw}" y2="{top_h + ph}" stroke="#cbd5e1" stroke-width="1.2"/>',
        f'<line x1="{pw + gap}" y1="{top_h + ph}" x2="{total_w}" y2="{top_h + ph}" stroke="#cbd5e1" stroke-width="1.2"/>',
        f'<text x="{pw / 2:.1f}" y="{top_h + ph + 28}" text-anchor="middle" class="note">目标 z = 0，停在 {obs3["gripper_position"][2] * 1000:.1f} mm（三维位置误差 {res3["position_error"] * 1000:.1f} mm）</text>',
        f'<text x="{pw + gap + pw / 2:.1f}" y="{top_h + ph + 28}" text-anchor="middle" class="note">目标 z = 12.0 mm，停在 {obs6["gripper_position"][2] * 1000:.1f} mm（三维位置误差 {res6["position_error"] * 1000:.1f} mm）</text>',
        # 左栏：桌垫接触点标注（固定夹指压上桌垫）
        f'<circle cx="{c3x:.1f}" cy="{c3y:.1f}" r="18" fill="#dc2626" fill-opacity="0.16" stroke="#dc2626" stroke-width="3.2"/>',
        f'<line x1="{c3x:.1f}" y1="{c3y + 18:.1f}" x2="{pw / 2:.1f}" y2="392" stroke="#dc2626" stroke-width="2.2" stroke-dasharray="5 4"/>',
        f'<rect x="34" y="392" width="{pw - 68}" height="42" rx="8" class="rpill"/>',
        f'<text x="{pw / 2:.1f}" y="418" text-anchor="middle" class="em">固定夹指压上桌垫：仿真检测到 {round(w3.pressed)} N（仅限仿真）</text>',
        # 右栏：3D 原位高对比蓝色虚线框（带白边）+ 空心白边接触点红圈与箭头，彻底避免双圈套叠
        f'<polygon points="{poly_str}" fill="none" stroke="#ffffff" stroke-width="5.2" stroke-dasharray="7 5" stroke-linejoin="round"/>',
        f'<polygon points="{poly_str}" fill="none" stroke="#1d4ed8" stroke-width="2.8" stroke-dasharray="7 5" stroke-linejoin="round"/>',
        f'<circle cx="{c6x:.1f}" cy="{c6y:.1f}" r="10" fill="none" stroke="#ffffff" stroke-width="5"/>',
        f'<circle cx="{c6x:.1f}" cy="{c6y:.1f}" r="10" fill="none" stroke="#dc2626" stroke-width="2.8"/>',
        f'<line x1="654" y1="146" x2="{c6x - 10:.1f}" y2="{c6y - 10:.1f}" stroke="#ffffff" stroke-width="4.5" stroke-dasharray="5 4"/>',
        f'<line x1="654" y1="146" x2="{c6x - 10:.1f}" y2="{c6y - 10:.1f}" stroke="#dc2626" stroke-width="2.2" stroke-dasharray="5 4" marker-end="url(#rarr)"/>',
        '<rect x="538" y="104" width="236" height="40" rx="8" class="rpill"/>',
        '<text x="656" y="130" text-anchor="middle" class="em">闭合的夹指压上红色积木</text>',
        f'<line x1="{low_corner[0]:.1f}" y1="{low_corner[1] + 4:.1f}" x2="{pw + gap + pw / 2:.1f}" y2="392" stroke="#1d4ed8" stroke-width="2.2" stroke-dasharray="5 4"/>',
        f'<rect x="{pw + gap + 48}" y="392" width="{pw - 96}" height="42" rx="8" class="pill"/>',
        f'<text x="{pw + gap + pw / 2:.1f}" y="418" text-anchor="middle" class="blue">蓝色虚线框为原位，红色积木被推偏 {pushed_mm} mm</text>',
        "</svg>",
    ])
    composite_svg(comb, svg).save(out_path)
    return out_path


def _render_gate_layers_svg(out_path):
    """生成图 2：四层入口门控简洁矢量 SVG（理论篇统一视觉风格，拆分工具调用请求与当前观测，<style> 无双引号，去尾换行）。"""
    svg = "\n".join([
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 924 456">',
        SVG_AUTHOR_METADATA,
        f"<style>.t{{font-family:{SVG_FONT_FAMILY};fill:#183c34}}"
        f".h{{font-size:17px;font-weight:700}}"
        f".sec{{font-size:13.5px;font-weight:700}}"
        f".sub{{font-size:13.5px;fill:#496358}}"
        f".code{{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12.5px;fill:#607167}}"
        f".badge{{font-size:13.5px;font-weight:700;fill:#ffffff}}"
        f".rej{{font-size:13px;font-weight:700;fill:#a83b2d}}"
        f".pass{{font-size:13px;font-weight:700;fill:#183c34}}"
        f".fail{{font-size:13px;font-weight:700;fill:#a83b2d}}</style>",
        '<defs>'
        '<marker id="arr" viewBox="0 0 12 12" refX="10" refY="6" markerWidth="7" markerHeight="7" orient="auto">'
        '<path d="M 2 2 L 10 6 L 2 10" fill="none" stroke="#496358" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></marker>'
        '<marker id="oarr" viewBox="0 0 12 12" refX="10" refY="6" markerWidth="7" markerHeight="7" orient="auto">'
        '<path d="M 2 2 L 10 6 L 2 10" fill="none" stroke="#8b6228" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></marker>'
        '<marker id="garr" viewBox="0 0 12 12" refX="10" refY="6" markerWidth="7" markerHeight="7" orient="auto">'
        '<path d="M 2 2 L 10 6 L 2 10" fill="none" stroke="#2d6a58" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></marker>'
        '<marker id="rarr" viewBox="0 0 12 12" refX="10" refY="6" markerWidth="7" markerHeight="7" orient="auto">'
        '<path d="M 2 2 L 10 6 L 2 10" fill="none" stroke="#a83b2d" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></marker>'
        '</defs>',
        '<rect width="924" height="456" fill="#ffffff"/>',
        '<rect x="12" y="12" width="900" height="432" rx="14" fill="#f6f3e9"/>',
        # 左侧输入卡片 1：工具调用请求（由调用方发出）
        '<rect x="30" y="86" width="168" height="128" rx="10" fill="#ffffff" stroke="#94a99a" stroke-width="1.5"/>',
        '<text x="114" y="118" text-anchor="middle" class="t h">工具调用请求</text>',
        '<line x1="46" y1="132" x2="182" y2="132" stroke="#e2dfd3" stroke-width="1.2"/>',
        '<text x="114" y="160" text-anchor="middle" class="code" style="fill:#183c34">name + arguments</text>',
        '<text x="114" y="186" text-anchor="middle" class="t sub">工具名称与参数</text>',
        '<line x1="198" y1="150" x2="236" y2="150" stroke="#496358" stroke-width="2.1" marker-end="url(#arr)"/>',
        # 左侧输入卡片 2：当前观测（独立来自机器人侧，直连第 4 层）
        '<rect x="30" y="248" width="168" height="100" rx="10" fill="#f2e7d2" stroke="#8b6228" stroke-width="1.5"/>',
        '<text x="114" y="278" text-anchor="middle" class="t h" style="font-size:16px">当前观测</text>',
        '<line x1="46" y1="290" x2="182" y2="290" stroke="#d5c09b" stroke-width="1.2"/>',
        '<text x="114" y="313" text-anchor="middle" class="code" style="fill:#6b4c1e">observation</text>',
        '<text x="114" y="335" text-anchor="middle" class="t sub">来自机器人当前状态</text>',
        # 主体：四层入口门控容器
        '<rect x="244" y="28" width="648" height="332" rx="12" fill="#ffffff" stroke="#94a99a" stroke-width="1.5"/>',
        '<text x="266" y="55" class="t h">四层入口门控</text>',
        '<text x="382" y="55" class="code">check(tools, name, arguments, observation, rules)</text>',
        # 分组 A：Harness 前三层（浅绿框）
        '<rect x="262" y="68" width="612" height="172" rx="10" fill="#ebf2ed" stroke="#7c9885" stroke-width="1.4"/>',
        '<text x="276" y="88" class="t sec" style="fill:#183c34">Harness 通用检查（02/gate.py，直接读取工具定义，换机器人不改）</text>',
        # Layer 1
        '<rect x="276" y="98" width="390" height="40" rx="7" fill="#ffffff" stroke="#a6bca9" stroke-width="1.2"/>',
        '<rect x="286" y="106" width="24" height="24" rx="5" fill="#183c34"/>',
        '<text x="298" y="123" text-anchor="middle" class="t badge">1</text>',
        '<text x="320" y="123" class="t h" style="font-size:14.5px">工具名称</text>',
        '<text x="392" y="123" class="t sub">核对是否在工具清单中</text>',
        '<rect x="676" y="101" width="186" height="34" rx="6" fill="#f7e7e4" stroke="#d89b93" stroke-width="1.2"/>',
        '<text x="769" y="123" text-anchor="middle" class="t rej">拦 用例 1（名称拼写错）</text>',
        # Layer 2
        '<rect x="276" y="145" width="390" height="40" rx="7" fill="#ffffff" stroke="#a6bca9" stroke-width="1.2"/>',
        '<rect x="286" y="153" width="24" height="24" rx="5" fill="#183c34"/>',
        '<text x="298" y="170" text-anchor="middle" class="t badge">2</text>',
        '<text x="320" y="170" class="t h" style="font-size:14.5px">参数清单</text>',
        '<text x="392" y="170" class="t sub">检查是否缺失必填项或有多余参数</text>',
        '<rect x="676" y="148" width="186" height="34" rx="6" fill="#f7e7e4" stroke="#d89b93" stroke-width="1.2"/>',
        '<text x="769" y="170" text-anchor="middle" class="t rej">拦 用例 2（缺少参数 z）</text>',
        # Layer 3
        '<rect x="276" y="192" width="390" height="40" rx="7" fill="#ffffff" stroke="#a6bca9" stroke-width="1.2"/>',
        '<rect x="286" y="200" width="24" height="24" rx="5" fill="#183c34"/>',
        '<text x="298" y="217" text-anchor="middle" class="t badge">3</text>',
        '<text x="320" y="217" class="t h" style="font-size:14.5px">类型与范围</text>',
        '<text x="404" y="217" class="t sub">核对类型、枚举值与数值上下限</text>',
        '<rect x="676" y="195" width="186" height="34" rx="6" fill="#f7e7e4" stroke="#d89b93" stroke-width="1.2"/>',
        '<text x="769" y="217" text-anchor="middle" class="t rej">拦 用例 3、4（z 越界）</text>',
        # 分组 B：机器人第 4 层前提（浅棕框）
        '<rect x="262" y="248" width="612" height="100" rx="10" fill="#f2e7d2" stroke="#8b6228" stroke-width="1.4"/>',
        '<line x1="198" y1="298" x2="258" y2="298" stroke="#8b6228" stroke-width="2.1" marker-end="url(#oarr)"/>',
        '<text x="276" y="268" class="t sec" style="fill:#8b6228">机器人前提条件（robots/so101/tools.py，依赖当前观测与运动学）</text>',
        '<rect x="276" y="276" width="390" height="62" rx="7" fill="#ffffff" stroke="#c8b38f" stroke-width="1.2"/>',
        '<rect x="286" y="295" width="24" height="24" rx="5" fill="#8b6228"/>',
        '<text x="298" y="312" text-anchor="middle" class="t badge">4</text>',
        '<text x="320" y="300" class="t h" style="font-size:14px">逆运动学可达（within_reach）</text>',
        '<text x="320" y="324" class="t h" style="font-size:14px">低于 40 mm 须张开（open_when_low）</text>',
        '<rect x="676" y="277" width="186" height="28" rx="6" fill="#f7e7e4" stroke="#d89b93" stroke-width="1.2"/>',
        '<text x="769" y="296" text-anchor="middle" class="t rej">拦 用例 5（离底座太近）</text>',
        '<rect x="676" y="310" width="186" height="28" rx="6" fill="#f7e7e4" stroke="#d89b93" stroke-width="1.2"/>',
        '<text x="769" y="329" text-anchor="middle" class="t rej">拦 用例 6（夹爪闭合下降）</text>',
        # 底部两个结果出口
        '<line x1="404" y1="360" x2="404" y2="382" stroke="#2d6a58" stroke-width="2.1" marker-end="url(#garr)"/>',
        '<line x1="734" y1="360" x2="734" y2="382" stroke="#a83b2d" stroke-width="2.1" marker-end="url(#rarr)"/>',
        '<rect x="244" y="388" width="320" height="40" rx="8" fill="#e6f0e9" stroke="#8eb09b" stroke-width="1.4"/>',
        '<text x="404" y="413" text-anchor="middle" class="t pass">全部通过 → 执行工具函数，返回 accepted=true</text>',
        '<rect x="576" y="388" width="316" height="40" rx="8" fill="#f7e7e4" stroke="#d89b93" stroke-width="1.4"/>',
        '<text x="734" y="413" text-anchor="middle" class="t fail">任一层不通过 → 拒绝并写执行记录（不改参数）</text>',
        "</svg>",
    ])
    Path(out_path).write_text(svg.rstrip("\n"), encoding="utf-8")
    return Path(out_path)


def _render_seed51_gate_boundary(out_path):
    """生成图 4：种子 51 静态门控盲区双栏棚拍静图（左：第 5 步全放行却未到位；右：第 6 步未检查返回值照常闭合夹爪）。"""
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

    w = stack.World(51)
    rob = so101.connect(w)
    ts = so101_tools(rob)
    w.model.geom("stand").rgba[3] = 0
    red0, green0 = w.block("red"), w.block("green")
    g0_pos = np.array([green0.x, green0.y, green0.z])
    g0_yaw = green0.yaw

    red_loc = tool_call(ts, "locate", {"color": "red"})
    tool_call(ts, "locate", {"color": "green"})
    tool_call(ts, "set_gripper", {"state": "open"})
    tool_call(ts, "move_gripper", {"x": red_loc["x"], "y": red_loc["y"], "z": 0.060, "yaw": red_loc["yaw"]})

    # 第 5 步下降
    res5 = tool_call(ts, "move_gripper", {"x": red_loc["x"], "y": red_loc["y"], "z": 0.012, "yaw": red_loc["yaw"]})
    obs5 = rob.observe()
    gb_id = w.model.body("green_block").id
    jaw_id = w.model.body("moving_jaw_so101_v1").id
    c_pts = []
    for ci in range(w.data.ncon):
        c = w.data.contact[ci]
        b1, b2 = int(w.model.geom_bodyid[c.geom1]), int(w.model.geom_bodyid[c.geom2])
        if {b1, b2} == {gb_id, jaw_id}:
            c_pts.append(c.pos.copy())
    c_mid = np.mean(c_pts, axis=0) if c_pts else w.data.geom("moving_jaw_sph_tip2").xpos.copy()

    cam, opt = make_camera(
        lookat=[(red0.x + green0.x) / 2, (red0.y + green0.y) / 2, 0.026],
        distance=0.32, azimuth=172, elevation=-38,
    )
    im5, uv5 = render_still(
        w, cam, opt, width=pw, height=ph, supersample=2,
        points_3d={
            "contact": tuple(c_mid),
            "green": (w.block("green").x, w.block("green").y, w.block("green").z + 0.014),
        },
    )

    # 第 6 步闭合
    res6 = tool_call(ts, "set_gripper", {"state": "close"})
    g6 = w.block("green")
    g_shift_mm = math.dist([g0_pos[0], g0_pos[1]], [g6.x, g6.y]) * 1000.0
    pts6 = {
        "g_before": (g0_pos[0], g0_pos[1], 0.031),
        "g_after": (g6.x, g6.y, g6.z + 0.015),
    }
    pts6.update(_block_footprint_corners(g0_pos[0], g0_pos[1], g0_yaw, half=0.016, z=0.002))
    im6, uv6 = render_still(w, cam, opt, width=pw, height=ph, supersample=2, points_3d=pts6)

    comb = Image.new("RGB", (total_w, total_h), (241, 245, 249))
    comb.paste(im5, (0, top_h))
    comb.paste(im6, (pw + gap, top_h))

    cx5, cy5 = uv5["contact"][0], uv5["contact"][1] + top_h
    gbx, gby = uv6["g_before"][0] + pw + gap, uv6["g_before"][1] + top_h
    gax, gay = uv6["g_after"][0] + pw + gap, uv6["g_after"][1] + top_h
    g_poly_pts = [(uv6[f"fc{i}"][0] + pw + gap, uv6[f"fc{i}"][1] + top_h) for i in range(4)]
    g_poly_str = " ".join(f"{px:.1f},{py:.1f}" for px, py in g_poly_pts)
    g_low_corner = max(g_poly_pts, key=lambda pt: pt[1])

    svg = "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total_w} {total_h}">',
        f"<style>.hd{{font-family:{SVG_FONT_FAMILY};font-size:18px;font-weight:700;fill:#1e293b}}"
        f".em{{font-family:{SVG_FONT_FAMILY};font-size:15.5px;font-weight:700;fill:#991b1b}}"
        f".blue{{font-family:{SVG_FONT_FAMILY};font-size:15px;font-weight:700;fill:#1d4ed8}}"
        f".note{{font-family:{SVG_FONT_FAMILY};font-size:14px;font-weight:600;fill:#334155}}"
        f".rpill{{fill:#fef2f2;fill-opacity:0.96;stroke:#dc2626;stroke-width:1.6}}"
        f".bpill{{fill:#eff6ff;fill-opacity:0.96;stroke:#1d4ed8;stroke-width:1.6}}</style>",
        '<defs><marker id="barr" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">'
        '<path d="M 0 1 L 8 5 L 0 9 z" fill="#1d4ed8"/></marker></defs>',
        f'<rect x="0" y="0" width="{pw}" height="{top_h}" fill="#e2e8f0"/>',
        f'<rect x="{pw + gap}" y="0" width="{pw}" height="{top_h}" fill="#e2e8f0"/>',
        f'<text x="{pw / 2:.1f}" y="33" text-anchor="middle" class="hd">第 5 步（3.83 s）· 门控放行但未到位</text>',
        f'<text x="{pw + gap + pw / 2:.1f}" y="33" text-anchor="middle" class="hd">第 6 步（4.43 s）· 未检查返回值，照常闭合夹爪</text>',
        f'<rect x="0" y="{top_h + ph}" width="{pw}" height="{bot_h}" fill="#f8fafc"/>',
        f'<rect x="{pw + gap}" y="{top_h + ph}" width="{pw}" height="{bot_h}" fill="#f8fafc"/>',
        f'<line x1="0" y1="{top_h + ph}" x2="{pw}" y2="{top_h + ph}" stroke="#cbd5e1" stroke-width="1.2"/>',
        f'<line x1="{pw + gap}" y1="{top_h + ph}" x2="{total_w}" y2="{top_h + ph}" stroke="#cbd5e1" stroke-width="1.2"/>',
        f'<text x="{pw / 2:.1f}" y="{top_h + ph + 28}" text-anchor="middle" class="note">停在 {obs5["gripper_position"][2] * 1000:.1f} mm，三维位置误差 {res5["position_error"] * 1000:.1f} mm（reached=false）</text>',
        f'<text x="{pw + gap + pw / 2:.1f}" y="{top_h + ph + 28}" text-anchor="middle" class="note">夹爪开口宽度 {res6["width"] * 1000:.1f} mm，后续在旧坐标处松手导致失败</text>',
        # 左栏：接触点标注
        f'<circle cx="{cx5:.1f}" cy="{cy5:.1f}" r="18" fill="#dc2626" fill-opacity="0.16" stroke="#dc2626" stroke-width="3.2"/>',
        f'<line x1="{cx5:.1f}" y1="{cy5 + 18:.1f}" x2="{pw / 2:.1f}" y2="392" stroke="#dc2626" stroke-width="2.2" stroke-dasharray="5 4"/>',
        f'<rect x="60" y="392" width="{pw - 120}" height="42" rx="8" class="rpill"/>',
        f'<text x="{pw / 2:.1f}" y="418" text-anchor="middle" class="em">门控已放行，但活动夹指压住绿色积木</text>',
        # 右栏：高对比深蓝原位虚线框 + 带白边实心位移箭头，彻底避免绿叠绿低对比度
        f'<polygon points="{g_poly_str}" fill="none" stroke="#ffffff" stroke-width="5.2" stroke-dasharray="7 5" stroke-linejoin="round"/>',
        f'<polygon points="{g_poly_str}" fill="none" stroke="#1d4ed8" stroke-width="2.8" stroke-dasharray="7 5" stroke-linejoin="round"/>',
        f'<line x1="{gbx:.1f}" y1="{gby:.1f}" x2="{gax:.1f}" y2="{gay:.1f}" stroke="#ffffff" stroke-width="5.4"/>',
        f'<line x1="{gbx:.1f}" y1="{gby:.1f}" x2="{gax:.1f}" y2="{gay:.1f}" stroke="#1d4ed8" stroke-width="2.8" marker-end="url(#barr)"/>',
        f'<circle cx="{gbx:.1f}" cy="{gby:.1f}" r="4.5" fill="#1d4ed8" stroke="#ffffff" stroke-width="2"/>',
        f'<line x1="{g_low_corner[0]:.1f}" y1="{g_low_corner[1] + 4:.1f}" x2="{pw + gap + pw / 2:.1f}" y2="392" stroke="#1d4ed8" stroke-width="2.2" stroke-dasharray="5 4"/>',
        f'<rect x="{pw + gap + 46}" y="392" width="{pw - 92}" height="42" rx="8" class="bpill"/>',
        f'<text x="{pw + gap + pw / 2:.1f}" y="418" text-anchor="middle" class="blue">蓝色虚线框为原位，绿色积木被带偏 {g_shift_mm:.1f} mm</text>',
        "</svg>",
    ])
    composite_svg(comb, svg).save(out_path)
    return out_path


def render_lab2_assets(out_dir=None, rec_case6_raw=None, rec_case6_gate=None):
    """生成实验 2 全部 4 份视觉素材（2 棚拍对比静图 + 1 矢量 SVG + 1 双栏 H.264 MP4）。"""
    out_dir = Path(out_dir) if out_dir is not None else (RECORDINGS_DIR / "lab2")
    out_dir.mkdir(parents=True, exist_ok=True)
    generated = {}

    generated["silent_collisions.png"] = _render_silent_collisions(out_dir / "silent_collisions.png")
    generated["gate_layers.svg"] = _render_gate_layers_svg(out_dir / "gate_layers.svg")
    if rec_case6_raw and rec_case6_gate:
        generated["closed_descent_compare.mp4"] = _capture_case6_side_by_side_video(
            rec_case6_raw, rec_case6_gate, out_dir / "closed_descent_compare.mp4"
        )
    generated["seed51_gate_boundary.png"] = _render_seed51_gate_boundary(out_dir / "seed51_gate_boundary.png")
    return generated
