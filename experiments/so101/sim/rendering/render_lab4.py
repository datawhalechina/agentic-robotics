"""SO-101 实验 4 专属视觉素材生成器（1 矢量 SVG + 2 H.264 MP4 + 3 棚拍/前视静图）。"""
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
    compose_single_frame,
    composite_svg,
    encode_mp4,
    make_camera,
    project_3d,
    render_still,
    studio_lighting,
)


def _block_footprint_corners(x, y, yaw, half=0.016, z=0.002):
    """计算积木在给定中心与偏航角下的四角 3D 坐标，用于绘制透视轮廓虚线框。"""
    c, s = math.cos(yaw), math.sin(yaw)
    pts = {}
    for idx, (dx, dy) in enumerate(((-half, -half), (half, -half), (half, half), (-half, half))):
        pts[f"fc{idx}"] = (x + dx * c - dy * s, y + dx * s + dy * c, z)
    return pts


def _circle_points_3d(cx, cy, z, radius, n=36, prefix="c"):
    """生成水平圆周上的 3D 采样点，供精确投影绘制 10 mm 容差圆。"""
    pts = {}
    for i in range(n):
        ang = 2.0 * math.pi * i / n
        pts[f"{prefix}{i}"] = (cx + radius * math.cos(ang), cy + radius * math.sin(ang), z)
    return pts


def _camera_from_eye_to_lookat(eye, lookat):
    """按固定相机光心 eye 与注视点 lookat 构造等价自由相机，保持真实视线遮挡与精确 3D 投影。"""
    ex, ey, ez = eye
    lx, ly, lz = lookat
    dx, dy, dz = ex - lx, ey - ly, ez - lz
    dist = math.sqrt(dx * dx + dy * dy + dz * dz)
    azim = math.degrees(math.atan2(-dy, -dx))
    elev = -math.degrees(math.atan2(dz, math.hypot(dx, dy)))
    return make_camera(lookat=lookat, distance=dist, azimuth=azim, elevation=elev)


def _render_monitor_three_links_svg(out_path):
    """生成图 1：智能体内部监控与外部独立评分的精简分工图 SVG（纯概念无函数名，理论正文调色板）。"""
    w, h = 880, 276
    svg = "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}">',
        SVG_AUTHOR_METADATA,
        f"<style>.t{{font-family:{SVG_FONT_FAMILY};fill:#183c34}}"
        f".h{{font-size:16.5px;font-weight:700;fill:#183c34}}"
        f".sub{{font-size:13.5px;fill:#496358}}"
        f".tag{{font-size:13px;font-weight:700;fill:#496358}}"
        f".rej{{font-size:13px;font-weight:700;fill:#a83b2d}}"
        f".amb{{font-size:13px;font-weight:700;fill:#8b6228}}</style>",
        "<defs>"
        '<marker id="arr-ink" viewBox="0 0 12 12" refX="10" refY="6" markerWidth="6.5" markerHeight="6.5" orient="auto">'
        '<path d="M 2 2 L 10 6 L 2 10" fill="none" stroke="#183c34" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></marker>'
        '<marker id="arr-sage" viewBox="0 0 12 12" refX="10" refY="6" markerWidth="6.5" markerHeight="6.5" orient="auto">'
        '<path d="M 2 2 L 10 6 L 2 10" fill="none" stroke="#496358" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></marker>'
        '<marker id="arr-red" viewBox="0 0 12 12" refX="10" refY="6" markerWidth="6.5" markerHeight="6.5" orient="auto">'
        '<path d="M 2 2 L 10 6 L 2 10" fill="none" stroke="#a83b2d" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></marker>'
        "</defs>",
        f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
        f'<rect x="12" y="12" width="{w - 24}" height="{h - 24}" rx="14" fill="#f6f3e9"/>',
        # 左侧：智能体内部监控外框
        '<rect x="30" y="28" width="550" height="218" rx="12" fill="#fcfaf4" stroke="#94a99a" stroke-width="1.5" stroke-dasharray="6 4"/>',
        '<text x="48" y="54" class="t tag">智能体内部监控（运行期间，只靠机器人观测）</text>',
        # 卡片 1：单步效果检查
        '<rect x="48" y="72" width="224" height="84" rx="10" fill="#ffffff" stroke="#94a99a" stroke-width="1.6"/>',
        '<text x="160" y="106" text-anchor="middle" class="t h">1. 单步效果检查</text>',
        '<text x="160" y="134" text-anchor="middle" class="t sub">每步后查夹爪到位与夹持</text>',
        '<line x1="272" y1="114" x2="314" y2="114" stroke="#496358" stroke-width="2" marker-end="url(#arr-sage)"/>',
        # 卡片 2：结束前独立确认
        '<rect x="320" y="72" width="240" height="84" rx="10" fill="#f2e7d2" stroke="#8b6228" stroke-width="1.8"/>',
        '<text x="440" y="106" text-anchor="middle" class="t h">2. 结束前独立确认</text>',
        '<text x="440" y="134" text-anchor="middle" class="t sub">宣布完成前用相机核实叠放</text>',
        # 驳回回路
        '<rect x="48" y="190" width="184" height="34" rx="8" fill="#ffffff" stroke="#a83b2d" stroke-width="1.5"/>',
        '<text x="140" y="212" text-anchor="middle" class="t rej">交回编排循环恢复</text>',
        '<path d="M 440 156 L 440 207 L 238 207" fill="none" stroke="#a83b2d" stroke-width="1.8" stroke-dasharray="5 4" stroke-linejoin="round" marker-end="url(#arr-red)"/>',
        '<rect x="248" y="194" width="178" height="24" rx="12" fill="#fcfaf4"/>',
        '<text x="337" y="211" text-anchor="middle" class="t rej">没叠好：驳回完成请求</text>',
        # 内外边界分隔与通过箭头
        '<line x1="600" y1="26" x2="600" y2="250" stroke="#94a99a" stroke-width="1.5" stroke-dasharray="5 5"/>',
        '<line x1="560" y1="114" x2="620" y2="114" stroke="#183c34" stroke-width="2.1" marker-end="url(#arr-ink)"/>',
        # 右侧：回合外独立评分
        '<rect x="626" y="28" width="224" height="218" rx="12" fill="#e6f0e9" stroke="#183c34" stroke-width="1.8"/>',
        '<text x="738" y="56" text-anchor="middle" class="t tag" style="fill:#183c34">智能体之外（回合结束）</text>',
        '<rect x="644" y="76" width="188" height="146" rx="10" fill="#ffffff" stroke="#8eb09b" stroke-width="1.3"/>',
        '<text x="738" y="114" text-anchor="middle" class="t h">独立评分核验</text>',
        '<text x="738" y="144" text-anchor="middle" class="t sub">读取仿真真实状态</text>',
        '<text x="738" y="168" text-anchor="middle" class="t sub">判定最终是否叠稳</text>',
        '<text x="738" y="200" text-anchor="middle" class="t amb">无法用结束前确认替代</text>',
        "</svg>",
    ])
    Path(out_path).write_text(svg.rstrip("\n"), encoding="utf-8")
    return Path(out_path)


def _capture_seed16_confirm_video(record_path, out_path, width=760, height=480, sample_every=28):
    """生成图 2：种子 16 大模型回放单栏动作回放 MP4（7.09 s 首次驳回定格，13.08 s 救回定格）。"""
    _ensure_experiments_on_path()
    from harness.tool import call as tool_call
    from robots import so101
    from robots.so101.tools import tools as so101_tools
    from tasks import stack

    lines = [json.loads(t) for t in Path(record_path).read_text(encoding="utf-8").splitlines() if t.strip()]
    world = stack.World(16)
    rob = so101.connect(world)
    ts = so101_tools(rob)
    world.model.geom("stand").rgba[3] = 0
    studio_lighting(world)
    world.model.vis.global_.offwidth = max(int(world.model.vis.global_.offwidth), width)
    world.model.vis.global_.offheight = max(int(world.model.vis.global_.offheight), height)

    r0, g0 = world.block("red"), world.block("green")
    dist_init = math.dist([r0.x, r0.y], [g0.x, g0.y]) * 1000.0
    cam, opt = make_camera(
        lookat=[0.174, 0.032, 0.042],
        distance=0.49, azimuth=172, elevation=-34,
    )

    frames = []
    state = {"steps": 0, "phase": "第 1 轮尝试", "desc": "准备动作"}

    with mujoco.Renderer(world.model, height, width) as renderer:
        def snap(header, sub, repeat=1, paused=False):
            renderer.update_scene(world.data, camera=cam, scene_option=opt)
            frame = compose_single_frame(Image.fromarray(renderer.render()), header, sub)
            if paused:
                frame = add_pause_badge(frame)
            for _ in range(repeat):
                frames.append(frame)

        def after_step():
            state["steps"] += 1
            if state["steps"] % sample_every == 0:
                snap(f"种子 16 大模型回放 · {state['phase']}  |  {rob.now():4.2f} s", state["desc"], repeat=1)

        rob.after_step = after_step
        snap(
            "种子 16 大模型回放  |  0.00 s",
            f"起始布局：红色与绿色积木相距 {dist_init:.1f} mm",
            repeat=10,
        )

        for row in lines[1:]:
            rtype = row.get("type")
            if rtype == "tool_call" and row.get("result", {}).get("accepted"):
                if row.get("within") == "confirm":
                    continue
                cid = row.get("id", 0)
                if cid <= 3:
                    state["phase"] = "第 1 轮尝试"
                    state["desc"] = "定位两块积木并移到红色积木上方"
                elif cid in (4, 5):
                    state["phase"] = "第 1 轮尝试"
                    state["desc"] = "下降到抓取高度并闭合夹爪"
                elif cid == 6:
                    state["phase"] = "第 1 轮尝试"
                    state["desc"] = "未先抬起，直接斜着移向绿色积木上方"
                elif cid == 7:
                    state["phase"] = "第 1 轮尝试"
                    state["desc"] = "下降到放置高度"
                elif cid in (8, 9, 10):
                    state["phase"] = "第 1 轮尝试"
                    state["desc"] = "在旧坐标处松手，抬起夹爪并收回机械臂"
                elif cid in (12, 13, 14, 15):
                    state["phase"] = "第 2 轮补救"
                    state["desc"] = "重新定位两块积木，移到红色积木新坐标上方"
                elif cid in (16, 17):
                    state["phase"] = "第 2 轮补救"
                    state["desc"] = "下降到抓取高度并重新闭合夹爪"
                elif cid == 18:
                    state["phase"] = "第 2 轮补救"
                    state["desc"] = "搬运到绿色积木新坐标上方"
                elif cid in (19, 20):
                    state["phase"] = "第 2 轮补救"
                    state["desc"] = "下降到放置高度并松开夹爪"
                else:
                    state["phase"] = "第 2 轮补救"
                    state["desc"] = "松手后抬起夹爪"
                state["steps"] = 0
                tool_call(ts, row["name"], row["arguments"])
                if cid in (6, 8, 10, 17, 20, 21):
                    snap(f"种子 16 大模型回放 · {state['phase']}  |  {rob.now():4.2f} s", state["desc"], repeat=2)
            elif rtype == "confirm":
                if row.get("achieved") is False:
                    snap(
                        f"首次完成请求被驳回（{rob.now():4.2f} s）",
                        "红色积木中心高 15.9 mm，不在叠放高度，驳回完成请求",
                        repeat=24,
                        paused=True,
                    )
                elif row.get("achieved") is True:
                    snap(
                        f"回放结束 · 第二次确认通过（{rob.now():4.2f} s）",
                        "红色积木中心高 47.6 mm 且绿色积木被盖住，叠放完成",
                        repeat=26,
                        paused=True,
                    )

    return encode_mp4(frames, out_path, fps=14, crf=26)


def _render_timeout_compare_png(out_path):
    """生成图 3：3 秒移动时限下第 8 步超时停稳双栏棚拍静图（左：种子 602 停半路；右：种子 11 已到位）。"""
    _ensure_experiments_on_path()
    from harness.tool import call as tool_call
    from robots import so101
    from robots.so101 import tools as so101_tools_mod
    from tasks import stack

    pw, ph = 516, 400
    gap = 8
    total_w = pw * 2 + gap
    top_h, bot_h = 52, 48
    total_h = top_h + ph + bot_h

    def _run_to_step8(seed):
        w = stack.World(seed)
        rob = so101.connect(w)
        orig_lim = so101_tools_mod.LIMITS["move_gripper"]
        so101_tools_mod.LIMITS["move_gripper"] = 3.0
        try:
            ts = so101_tools_mod.tools(rob)
            w.model.geom("stand").rgba[3] = 0
            rl = tool_call(ts, "locate", {"color": "red"})
            gl = tool_call(ts, "locate", {"color": "green"})
            tool_call(ts, "set_gripper", {"state": "open"})
            tool_call(ts, "move_gripper", {"x": rl["x"], "y": rl["y"], "z": 0.06, "yaw": rl["yaw"]})
            tool_call(ts, "move_gripper", {"x": rl["x"], "y": rl["y"], "z": 0.012, "yaw": rl["yaw"]})
            tool_call(ts, "set_gripper", {"state": "close"})
            tool_call(ts, "move_gripper", {"x": rl["x"], "y": rl["y"], "z": 0.06})
            # 第 8 步：长距离搬运，触发 3 秒时限
            res8 = tool_call(ts, "move_gripper", {"x": gl["x"], "y": gl["y"], "z": 0.06})
        finally:
            so101_tools_mod.LIMITS["move_gripper"] = orig_lim
        obs = rob.observe()
        gp = np.array(obs["gripper_position"], dtype=float)
        tgt = np.array([gl["x"], gl["y"], 0.06], dtype=float)
        err_mm = float(np.linalg.norm(gp - tgt)) * 1000.0
        g_pos = w.block("green")
        return w, rob, res8, obs, gp, tgt, g_pos, err_mm

    w602, r602, _res602, obs602, gp602, tgt602, g602, err602 = _run_to_step8(602)
    w11, r11, _res11, obs11, gp11, tgt11, g11, err11 = _run_to_step8(11)
    t602 = round(r602.now(), 3)
    t11 = round(r11.now(), 3)

    # 左栏（种子 602）：沿移动方向侧视（azimuth=132），把 101.3 mm 半路距离横向拉清
    cam602, opt602 = make_camera(
        lookat=[(gp602[0] + tgt602[0]) / 2, (gp602[1] + tgt602[1]) / 2, 0.042],
        distance=0.41, azimuth=132, elevation=-36,
    )
    im602, uv602 = render_still(
        w602, cam602, opt602, width=pw, height=ph, supersample=2,
        points_3d={
            "gp": tuple(gp602),
            "tgt": tuple(tgt602),
            "g_top": (g602.x, g602.y, 0.032),
        },
    )

    # 右栏（种子 11）：近景呈现夹持点与绿色积木上方目标点几乎重合
    cam11, opt11 = make_camera(
        lookat=[tgt11[0] + 0.004, tgt11[1] - 0.002, 0.044],
        distance=0.36, azimuth=185, elevation=-34,
    )
    im11, uv11 = render_still(
        w11, cam11, opt11, width=pw, height=ph, supersample=2,
        points_3d={
            "gp": tuple(gp11),
            "tgt": tuple(tgt11),
            "g_top": (g11.x, g11.y, 0.032),
        },
    )

    comb = Image.new("RGB", (total_w, total_h), (241, 245, 249))
    comb.paste(im602, (0, top_h))
    comb.paste(im11, (pw + gap, top_h))

    gx6, gy6 = uv602["gp"][0], uv602["gp"][1] + top_h
    tx6, ty6 = uv602["tgt"][0], uv602["tgt"][1] + top_h
    gt6x, gt6y = uv602["g_top"][0], uv602["g_top"][1] + top_h

    gx1, gy1 = uv11["gp"][0] + pw + gap, uv11["gp"][1] + top_h
    tx1, ty1 = uv11["tgt"][0] + pw + gap, uv11["tgt"][1] + top_h
    gt1x, gt1y = uv11["g_top"][0] + pw + gap, uv11["g_top"][1] + top_h

    mid6_x, mid6_y = 0.5 * (gx6 + tx6), 0.5 * (gy6 + ty6)

    svg = "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total_w} {total_h}">',
        f"<style>.hd{{font-family:{SVG_FONT_FAMILY};font-size:18px;font-weight:700;fill:#1e293b}}"
        f".em{{font-family:{SVG_FONT_FAMILY};font-size:15px;font-weight:700;fill:#991b1b}}"
        f".ok{{font-family:{SVG_FONT_FAMILY};font-size:15px;font-weight:700;fill:#166534}}"
        f".blue{{font-family:{SVG_FONT_FAMILY};font-size:14px;font-weight:700;fill:#1d4ed8}}"
        f".note{{font-family:{SVG_FONT_FAMILY};font-size:13.5px;font-weight:600;fill:#334155}}"
        f".rpill{{fill:#fef2f2;fill-opacity:0.96;stroke:#dc2626;stroke-width:1.6}}"
        f".gpill{{fill:#f0fdf4;fill-opacity:0.96;stroke:#16a34a;stroke-width:1.6}}"
        f".bpill{{fill:#eff6ff;fill-opacity:0.96;stroke:#1d4ed8;stroke-width:1.5}}</style>",
        "<defs>"
        '<marker id="rarr" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">'
        '<path d="M 0 1 L 8 5 L 0 9 z" fill="#dc2626"/></marker>'
        "</defs>",
        f'<rect x="0" y="0" width="{pw}" height="{top_h}" fill="#e2e8f0"/>',
        f'<rect x="{pw + gap}" y="0" width="{pw}" height="{top_h}" fill="#e2e8f0"/>',
        f'<text x="{pw / 2:.1f}" y="33" text-anchor="middle" class="hd">种子 602（{t602:.2f} s）· 超时停在半路</text>',
        f'<text x="{pw + gap + pw / 2:.1f}" y="33" text-anchor="middle" class="hd">种子 11（{t11:.2f} s）· 到达停稳时超时，夹爪已到位</text>',
        f'<rect x="0" y="{top_h + ph}" width="{pw}" height="{bot_h}" fill="#f8fafc"/>',
        f'<rect x="{pw + gap}" y="{top_h + ph}" width="{pw}" height="{bot_h}" fill="#f8fafc"/>',
        f'<line x1="0" y1="{top_h + ph}" x2="{pw}" y2="{top_h + ph}" stroke="#cbd5e1" stroke-width="1.2"/>',
        f'<line x1="{pw + gap}" y1="{top_h + ph}" x2="{total_w}" y2="{top_h + ph}" stroke="#cbd5e1" stroke-width="1.2"/>',
        f'<text x="{pw / 2:.1f}" y="{top_h + ph + 30}" text-anchor="middle" class="note">finished=false · achieved=false · 开口宽度 {obs602["gripper_width"] * 1000:.1f} mm（积木未掉）</text>',
        f'<text x="{pw + gap + pw / 2:.1f}" y="{top_h + ph + 30}" text-anchor="middle" class="note">finished=false · achieved=true（直接下降）· 开口宽度 {obs11["gripper_width"] * 1000:.1f} mm</text>',
        # 左栏：目标点竖直投影线 + 蓝色目标虚线圈 + 红色误差连线
        f'<line x1="{tx6:.1f}" y1="{ty6:.1f}" x2="{gt6x:.1f}" y2="{gt6y:.1f}" stroke="#ffffff" stroke-width="4" stroke-dasharray="5 4"/>',
        f'<line x1="{tx6:.1f}" y1="{ty6:.1f}" x2="{gt6x:.1f}" y2="{gt6y:.1f}" stroke="#1d4ed8" stroke-width="2" stroke-dasharray="5 4"/>',
        f'<circle cx="{tx6:.1f}" cy="{ty6:.1f}" r="14" fill="#eff6ff" fill-opacity="0.55" stroke="#ffffff" stroke-width="4.5" stroke-dasharray="5 3"/>',
        f'<circle cx="{tx6:.1f}" cy="{ty6:.1f}" r="14" fill="none" stroke="#1d4ed8" stroke-width="2.4" stroke-dasharray="5 3"/>',
        f'<line x1="{gx6:.1f}" y1="{gy6:.1f}" x2="{tx6:.1f}" y2="{ty6:.1f}" stroke="#ffffff" stroke-width="5.6"/>',
        f'<line x1="{gx6:.1f}" y1="{gy6:.1f}" x2="{tx6:.1f}" y2="{ty6:.1f}" stroke="#dc2626" stroke-width="2.8" marker-end="url(#rarr)"/>',
        f'<circle cx="{gx6:.1f}" cy="{gy6:.1f}" r="6" fill="#dc2626" stroke="#ffffff" stroke-width="2"/>',
        f'<line x1="{mid6_x:.1f}" y1="{mid6_y + 4:.1f}" x2="{pw / 2:.1f}" y2="394" stroke="#dc2626" stroke-width="2.1" stroke-dasharray="5 4"/>',
        f'<rect x="24" y="394" width="{pw - 48}" height="40" rx="8" class="rpill"/>',
        f'<text x="{pw / 2:.1f}" y="420" text-anchor="middle" class="em">三维位置误差 {err602:.1f} mm，第 9 步需再发移动指令</text>',
        f'<rect x="{max(16, min(pw - 220, tx6 - 102)):.1f}" y="{max(top_h + 10, ty6 - 48):.1f}" width="204" height="32" rx="7" class="bpill"/>',
        f'<text x="{max(118, min(pw - 118, tx6)):.1f}" y="{max(top_h + 31, ty6 - 27):.1f}" text-anchor="middle" class="blue">目标悬停点（z = 60 mm）</text>',
        # 右栏：绿色目标重合圆环 + 说明胶囊
        f'<line x1="{tx1:.1f}" y1="{ty1:.1f}" x2="{gt1x:.1f}" y2="{gt1y:.1f}" stroke="#ffffff" stroke-width="4" stroke-dasharray="5 4"/>',
        f'<line x1="{tx1:.1f}" y1="{ty1:.1f}" x2="{gt1x:.1f}" y2="{gt1y:.1f}" stroke="#16a34a" stroke-width="2" stroke-dasharray="5 4"/>',
        f'<circle cx="{tx1:.1f}" cy="{ty1:.1f}" r="18" fill="#f0fdf4" fill-opacity="0.35" stroke="#ffffff" stroke-width="4.8"/>',
        f'<circle cx="{tx1:.1f}" cy="{ty1:.1f}" r="18" fill="none" stroke="#16a34a" stroke-width="2.8"/>',
        f'<circle cx="{gx1:.1f}" cy="{gy1:.1f}" r="5.5" fill="#16a34a" stroke="#ffffff" stroke-width="2"/>',
        f'<line x1="{tx1:.1f}" y1="{ty1 + 18:.1f}" x2="{pw + gap + pw / 2:.1f}" y2="394" stroke="#16a34a" stroke-width="2.1" stroke-dasharray="5 4"/>',
        f'<rect x="{pw + gap + 36}" y="394" width="{pw - 72}" height="40" rx="8" class="gpill"/>',
        f'<text x="{pw + gap + pw / 2:.1f}" y="420" text-anchor="middle" class="ok">三维位置误差 {err11:.1f} mm（≤ 2 mm），已到达目标上方</text>',
        "</svg>",
    ])
    composite_svg(comb, svg).save(out_path)
    return out_path


def _render_seed0_occlusion_png(out_path):
    """生成图 4：种子 0 前视相机真实光心视角对比（左：第 12 步机械臂挡住红色积木；右：第 14 步收回后可见）。"""
    _ensure_experiments_on_path()
    from harness.tool import call as tool_call
    from robots import so101
    from robots.so101 import tools as so101_tools_mod
    from tasks import stack

    pw, ph = 516, 400
    gap = 8
    total_w = pw * 2 + gap
    top_h, bot_h = 52, 48
    total_h = top_h + ph + bot_h

    w = stack.World(0)
    rob = so101.connect(w)
    ts = so101_tools_mod.tools(rob)
    w.model.geom("stand").rgba[3] = 0

    rl = tool_call(ts, "locate", {"color": "red"})
    gl = tool_call(ts, "locate", {"color": "green"})
    tool_call(ts, "set_gripper", {"state": "open"})
    tool_call(ts, "move_gripper", {"x": rl["x"], "y": rl["y"], "z": 0.06, "yaw": rl["yaw"]})
    tool_call(ts, "move_gripper", {"x": rl["x"], "y": rl["y"], "z": 0.012, "yaw": rl["yaw"]})
    tool_call(ts, "set_gripper", {"state": "close"})
    tool_call(ts, "move_gripper", {"x": rl["x"], "y": rl["y"], "z": 0.06})
    tool_call(ts, "move_gripper", {"x": gl["x"], "y": gl["y"], "z": 0.06})
    tool_call(ts, "move_gripper", {"x": gl["x"], "y": gl["y"], "z": 0.046})
    tool_call(ts, "set_gripper", {"state": "open"})
    tool_call(ts, "move_gripper", {"x": gl["x"], "y": gl["y"], "z": 0.075})

    # 第 12 步：locate(red) 被机械臂挡住
    loc12 = tool_call(ts, "locate", {"color": "red"})
    t12 = round(rob.now(), 3)
    r12 = w.block("red")
    # 沿用 tasks/stack.py 前视相机精确光心 (0.55, 0.0, 0.30)，注视叠放区中心
    cam_front, opt_front = _camera_from_eye_to_lookat(stack.CAMERA, (r12.x, r12.y - 0.010, 0.055))
    im12, uv12 = render_still(
        w, cam_front, opt_front, width=pw, height=ph, supersample=2,
        points_3d={
            "red": (r12.x, r12.y, r12.z + 0.012),
            "arm": tuple(w.data.body("gripper").xpos),
        },
    )

    # 第 13–15 步：先 rest() 收回机械臂，再重新定位
    tool_call(ts, "rest", {})
    loc14 = tool_call(ts, "locate", {"color": "red"})
    t14 = round(rob.now(), 3)
    loc15 = tool_call(ts, "locate", {"color": "green"})
    r14 = w.block("red")
    im14, uv14 = render_still(
        w, cam_front, opt_front, width=pw, height=ph, supersample=2,
        points_3d={"red": (r14.x, r14.y, r14.z + 0.012)},
    )

    comb = Image.new("RGB", (total_w, total_h), (241, 245, 249))
    comb.paste(im12, (0, top_h))
    comb.paste(im14, (pw + gap, top_h))

    rx12, ry12 = uv12["red"][0], uv12["red"][1] + top_h
    rx14, ry14 = uv14["red"][0] + pw + gap, uv14["red"][1] + top_h

    svg = "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total_w} {total_h}">',
        f"<style>.hd{{font-family:{SVG_FONT_FAMILY};font-size:18px;font-weight:700;fill:#1e293b}}"
        f".em{{font-family:{SVG_FONT_FAMILY};font-size:15px;font-weight:700;fill:#9a3412}}"
        f".ok{{font-family:{SVG_FONT_FAMILY};font-size:15px;font-weight:700;fill:#166534}}"
        f".note{{font-family:{SVG_FONT_FAMILY};font-size:13.5px;font-weight:600;fill:#334155}}"
        f".apill{{fill:#fff7ed;fill-opacity:0.96;stroke:#ea580c;stroke-width:1.6}}"
        f".gpill{{fill:#f0fdf4;fill-opacity:0.96;stroke:#16a34a;stroke-width:1.6}}</style>",
        f'<rect x="0" y="0" width="{pw}" height="{top_h}" fill="#e2e8f0"/>',
        f'<rect x="{pw + gap}" y="0" width="{pw}" height="{top_h}" fill="#e2e8f0"/>',
        f'<text x="{pw / 2:.1f}" y="33" text-anchor="middle" class="hd">第 12 步（{t12:.2f} s）· 机械臂挡住前视相机视线</text>',
        f'<text x="{pw + gap + pw / 2:.1f}" y="33" text-anchor="middle" class="hd">第 14–15 步（{t14:.2f} s）· 收回机械臂后再定位</text>',
        f'<rect x="0" y="{top_h + ph}" width="{pw}" height="{bot_h}" fill="#f8fafc"/>',
        f'<rect x="{pw + gap}" y="{top_h + ph}" width="{pw}" height="{bot_h}" fill="#f8fafc"/>',
        f'<line x1="0" y1="{top_h + ph}" x2="{pw}" y2="{top_h + ph}" stroke="#cbd5e1" stroke-width="1.2"/>',
        f'<line x1="{pw + gap}" y1="{top_h + ph}" x2="{total_w}" y2="{top_h + ph}" stroke="#cbd5e1" stroke-width="1.2"/>',
        f'<text x="{pw / 2:.1f}" y="{top_h + ph + 30}" text-anchor="middle" class="note">locate(red) → visible={str(loc12.get("visible", False)).lower()}（缺少依据，记为未知、不判失败）</text>',
        f'<text x="{pw + gap + pw / 2:.1f}" y="{top_h + ph + 30}" text-anchor="middle" class="note">红色积木中心高 {loc14["z"] * 1000:.1f} mm，绿色积木 visible={str(loc15.get("visible", False)).lower()} → 确认叠好</text>',
        # 左栏：被挡住的红色积木所在位置用橙色虚线圈标出
        f'<circle cx="{rx12:.1f}" cy="{ry12:.1f}" r="22" fill="#fff7ed" fill-opacity="0.22" stroke="#ffffff" stroke-width="5" stroke-dasharray="6 4"/>',
        f'<circle cx="{rx12:.1f}" cy="{ry12:.1f}" r="22" fill="none" stroke="#ea580c" stroke-width="2.8" stroke-dasharray="6 4"/>',
        f'<line x1="{rx12:.1f}" y1="{ry12 + 22:.1f}" x2="{pw / 2:.1f}" y2="394" stroke="#ea580c" stroke-width="2.1" stroke-dasharray="5 4"/>',
        f'<rect x="34" y="394" width="{pw - 68}" height="40" rx="8" class="apill"/>',
        f'<text x="{pw / 2:.1f}" y="420" text-anchor="middle" class="em">抬起后的夹爪挡住红色积木，先调用 rest() 移开</text>',
        # 右栏：收回机械臂后红色积木清晰可见
        f'<circle cx="{rx14:.1f}" cy="{ry14:.1f}" r="22" fill="none" stroke="#ffffff" stroke-width="5"/>',
        f'<circle cx="{rx14:.1f}" cy="{ry14:.1f}" r="22" fill="none" stroke="#16a34a" stroke-width="2.8"/>',
        f'<line x1="{rx14:.1f}" y1="{ry14 + 22:.1f}" x2="{pw + gap + pw / 2:.1f}" y2="394" stroke="#16a34a" stroke-width="2.1" stroke-dasharray="5 4"/>',
        f'<rect x="{pw + gap + 34}" y="394" width="{pw - 68}" height="40" rx="8" class="gpill"/>',
        f'<text x="{pw + gap + pw / 2:.1f}" y="420" text-anchor="middle" class="ok">视线恢复无遮挡，确认红色积木叠在绿色积木上</text>',
        "</svg>",
    ])
    composite_svg(comb, svg).save(out_path)
    return out_path


def _capture_seed968_restart_video(rec_skip, rec_reloc, out_path, width=440, height=340, sample_every=36):
    """生成图 5：种子 968 恢复起点双栏动作回放 MP4（左：跳过重定位抓空；右：先重定位叠好）。"""
    _ensure_experiments_on_path()
    from harness.tool import call as tool_call
    from robots import so101
    from robots.so101.tools import tools as so101_tools
    from tasks import stack

    lines_skip = [json.loads(t) for t in Path(rec_skip).read_text(encoding="utf-8").splitlines() if t.strip()]
    lines_reloc = [json.loads(t) for t in Path(rec_reloc).read_text(encoding="utf-8").splitlines() if t.strip()]

    def _run_stream(lines, is_skip):
        w = stack.World(968)
        rob = so101.connect(w)
        ts = so101_tools(rob)
        w.model.geom("stand").rgba[3] = 0
        studio_lighting(w)
        w.model.vis.global_.offwidth = max(int(w.model.vis.global_.offwidth), width)
        w.model.vis.global_.offheight = max(int(w.model.vis.global_.offheight), height)
        cam, opt = make_camera(
            lookat=[0.162, -0.012, 0.032],
            distance=0.40, azimuth=186, elevation=-36,
        )
        segs = {"first_a": [], "first_b": [], "first_c": [], "recover": [], "final": []}
        cur = {"seg": "first_a", "steps": 0}
        end_annot = {}
        with mujoco.Renderer(w.model, height, width) as renderer:
            def _is_stacked():
                rb, gb = w.block("red"), w.block("green")
                return rb.z > 0.042 and math.dist([rb.x, rb.y], [gb.x, gb.y]) < 0.012

            def snap(force=False):
                every = sample_every if cur["seg"].startswith("first_") else 42
                if force or cur["steps"] % every == 0:
                    renderer.update_scene(w.data, camera=cam, scene_option=opt)
                    segs[cur["seg"]].append((round(rob.now(), 2), Image.fromarray(renderer.render()), _is_stacked()))

            def after_step():
                cur["steps"] += 1
                snap(False)

            rob.after_step = after_step
            snap(True)
            for row in lines[1:]:
                if row.get("type") != "tool_call" or not row.get("result", {}).get("accepted"):
                    continue
                if row.get("within") == "confirm":
                    continue
                cid = row.get("id", 0)
                if cid <= 4:
                    cur["seg"] = "first_a"
                elif cid in (5, 6):
                    cur["seg"] = "first_b"
                elif cid <= 11:
                    cur["seg"] = "first_c"
                elif is_skip and cid == 32:
                    cur["seg"] = "final"
                else:
                    cur["seg"] = "recover"
                cur["steps"] = 0
                tool_call(ts, row["name"], row["arguments"])
                if cid in (4, 6, 11, 32) or (not is_skip and cid in (28, 34)):
                    snap(True)
                if is_skip and cid == 32:
                    renderer.update_scene(w.data, camera=cam, scene_option=opt)
                    gp = rob.observe()["gripper_position"]
                    rb = w.block("red")
                    end_annot["grip"] = project_3d(renderer, tuple(gp), width, height)
                    end_annot["red"] = project_3d(renderer, (rb.x, rb.y, rb.z + 0.016), width, height)
            if not segs["final"]:
                segs["final"].append(segs["recover"][-1])
        return segs, end_annot

    left_s, left_annot = _run_stream(lines_skip, is_skip=True)
    right_s, _ = _run_stream(lines_reloc, is_skip=False)

    left_lbl = "跳过重定位（restart=1）"
    right_lbl = "先重定位（restart=0）"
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

    # 1. 开局静置
    add_pair(
        left_s["first_a"][0][1], right_s["first_a"][0][1],
        "起始布局（0.00 s）：红色与绿色积木中心相距 65.8 mm",
        repeat=10,
    )
    # 2. 首次尝试（按过程实时描述，不提前剧透落空）
    for seg_key, n_lim, label_tpl in (
        ("first_a", 12, "首次尝试（{t:4.2f} s）：定位积木、张开夹爪并移到上方"),
        ("first_b", 10, "首次尝试（{t:4.2f} s）：下降到抓取高度并闭合夹爪"),
        ("first_c", 14, "首次尝试（{t:4.2f} s）：搬向绿色积木旧坐标，松手后抬起夹爪"),
    ):
        n_k = min(n_lim, len(left_s[seg_key]), len(right_s[seg_key]))
        for (lt, lim, _), (_rt, rim, _) in zip(_resample(left_s[seg_key], n_k), _resample(right_s[seg_key], n_k)):
            add_pair(lim, rim, label_tpl.format(t=lt), repeat=1)

    add_pair(
        left_s["first_c"][-1][1], right_s["first_c"][-1][1],
        "首次落空（6.30 s）：左栏跳过重定位，右栏先重定位两块积木",
        repeat=22,
        paused=True,
    )

    # 3. 恢复阶段（字幕随右栏真实物理状态切换，避免叠好后仍显示重抓）
    n_r = 56
    l_rec = _resample(left_s["recover"] + left_s["final"], n_r)
    r_rec = _resample(right_s["recover"], n_r)
    for (lt, lim, _), (rt, rim, r_stacked) in zip(l_rec, r_rec):
        if r_stacked:
            status = f"恢复阶段（左 {lt:4.2f} s / 右 {rt:4.2f} s）：左栏仍在旧坐标尝试，右栏已完成叠放"
        else:
            status = f"恢复阶段（左 {lt:4.2f} s / 右 {rt:4.2f} s）：左栏沿用旧坐标，右栏按新坐标重抓并叠放"
        add_pair(lim, rim, status, repeat=1)

    # 4. 终态定格（左栏仅在停帧叠加空位闭合与红色积木距离标注，避免视角遮挡产生误读）
    left_end_im = left_s["final"][-1][1]
    if left_annot.get("grip") and left_annot.get("red"):
        gx, gy = left_annot["grip"]
        rx, ry = left_annot["red"]
        end_svg = "\n".join([
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}">',
            f"<style>.lbl{{font-family:{SVG_FONT_FAMILY};font-size:14px;font-weight:700;fill:#991b1b}}"
            f".rpill{{fill:#fef2f2;fill-opacity:0.95;stroke:#dc2626;stroke-width:1.6}}</style>",
            "<defs>"
            '<marker id="ra" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">'
            '<path d="M 0 1 L 8 5 L 0 9 z" fill="#dc2626"/></marker>'
            "</defs>",
            f'<circle cx="{gx:.1f}" cy="{gy:.1f}" r="12" fill="none" stroke="#ffffff" stroke-width="4.5" stroke-dasharray="5 3"/>',
            f'<circle cx="{gx:.1f}" cy="{gy:.1f}" r="12" fill="none" stroke="#dc2626" stroke-width="2.4" stroke-dasharray="5 3"/>',
            f'<line x1="{gx:.1f}" y1="{gy:.1f}" x2="{rx:.1f}" y2="{ry:.1f}" stroke="#ffffff" stroke-width="5.2"/>',
            f'<line x1="{gx:.1f}" y1="{gy:.1f}" x2="{rx:.1f}" y2="{ry:.1f}" stroke="#dc2626" stroke-width="2.6" marker-end="url(#ra)"/>',
            f'<circle cx="{rx:.1f}" cy="{ry:.1f}" r="5.5" fill="#dc2626" stroke="#ffffff" stroke-width="2"/>',
            f'<rect x="18" y="16" width="248" height="34" rx="8" class="rpill"/>',
            f'<text x="142" y="38" text-anchor="middle" class="lbl">空位闭合，距红色积木 87.5 mm</text>',
            "</svg>",
        ])
        left_end_im = composite_svg(left_end_im, end_svg)

    add_pair(
        left_end_im, right_s["recover"][-1][1],
        "回放结束：左栏在旧坐标抓空（距红色积木 87.5 mm），右栏已叠好",
        repeat=24,
        paused=True,
    )
    return encode_mp4(composed, out_path, fps=14, crf=26)


def _render_seed3_confirm_blindspot_png(record_path, out_path):
    """生成图 6：种子 3 结束画面双视角静图（左：正面斜视看似叠好；右：高俯视露出 18.0 mm 水平偏差）。"""
    _ensure_experiments_on_path()
    from harness.tool import call as tool_call
    from robots import so101
    from robots.so101.tools import tools as so101_tools
    from tasks import stack

    pw, ph = 516, 400
    gap = 8
    total_w = pw * 2 + gap
    top_h, bot_h = 52, 48
    total_h = top_h + ph + bot_h

    lines = [json.loads(t) for t in Path(record_path).read_text(encoding="utf-8").splitlines() if t.strip()]
    w = stack.World(3)
    rob = so101.connect(w)
    ts = so101_tools(rob)
    w.model.geom("stand").rgba[3] = 0
    for row in lines[1:]:
        if row.get("type") == "tool_call" and row.get("result", {}).get("accepted") and "within" not in row:
            tool_call(ts, row["name"], row["arguments"])

    red = w.block("red")
    green = w.block("green")
    blue = w.block("blue")
    b_end = w.blocks()
    horiz_mm = math.dist(b_end["red"][:2], b_end["green"][:2]) * 1000.0

    # 左栏：沿前视相机方向拉近（无顶部黑边，保留真实前视遮挡角度），红色积木看似端坐在上方
    look_side = np.array([red.x, red.y - 0.006, 0.032])
    eye_front = np.array(stack.CAMERA, dtype=float)
    eye_side = look_side + 0.56 * (eye_front - look_side)
    cam_side, opt_side = _camera_from_eye_to_lookat(tuple(eye_side), tuple(look_side))
    im_side, uv_side = render_still(
        w, cam_side, opt_side, width=pw, height=ph, supersample=2,
        points_3d={
            "red_top": (red.x, red.y, red.z + 0.016),
            "green_side": (green.x, green.y - 0.012, green.z),
        },
    )

    # 右栏：近垂直上方俯视，轮廓、10 mm 容差圆与中心偏移箭头同投在绿色积木顶面平面（z=32.5 mm），既贴合轮廓又无视差
    cam_top, opt_top = make_camera(
        lookat=[0.194, -0.032, 0.030],
        distance=0.23, azimuth=180, elevation=-78,
    )
    z_plane = 0.0325
    pts_top = {
        "red_c": (red.x, red.y, z_plane),
        "green_c": (green.x, green.y, z_plane),
        "blue_c": (blue.x, blue.y, blue.z + 0.016),
    }
    pts_top.update(_block_footprint_corners(green.x, green.y, green.yaw, half=0.016, z=z_plane))
    pts_top.update(_circle_points_3d(green.x, green.y, z_plane, 0.010, n=36, prefix="tol"))
    im_top, uv_top = render_still(
        w, cam_top, opt_top, width=pw, height=ph, supersample=2,
        points_3d=pts_top,
    )

    comb = Image.new("RGB", (total_w, total_h), (241, 245, 249))
    comb.paste(im_side, (0, top_h))
    comb.paste(im_top, (pw + gap, top_h))

    rsx, rsy = uv_side["red_top"][0], uv_side["red_top"][1] + top_h
    rtx, rty = uv_top["red_c"][0] + pw + gap, uv_top["red_c"][1] + top_h
    gtx, gty = uv_top["green_c"][0] + pw + gap, uv_top["green_c"][1] + top_h

    g_poly = " ".join(
        f"{uv_top[f'fc{i}'][0] + pw + gap:.1f},{uv_top[f'fc{i}'][1] + top_h:.1f}"
        for i in range(4)
    )
    tol_poly = " ".join(
        f"{uv_top[f'tol{i}'][0] + pw + gap:.1f},{uv_top[f'tol{i}'][1] + top_h:.1f}"
        for i in range(36)
    )

    svg = "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total_w} {total_h}">',
        f"<style>.hd{{font-family:{SVG_FONT_FAMILY};font-size:18px;font-weight:700;fill:#1e293b}}"
        f".em{{font-family:{SVG_FONT_FAMILY};font-size:14.5px;font-weight:700;fill:#991b1b}}"
        f".ok{{font-family:{SVG_FONT_FAMILY};font-size:14px;font-weight:700;fill:#166534}}"
        f".amb{{font-family:{SVG_FONT_FAMILY};font-size:15px;font-weight:700;fill:#8b6228}}"
        f".note{{font-family:{SVG_FONT_FAMILY};font-size:13.5px;font-weight:600;fill:#334155}}"
        f".rpill{{fill:#fef2f2;fill-opacity:0.96;stroke:#dc2626;stroke-width:1.6}}"
        f".apill{{fill:#fdf8ee;fill-opacity:0.96;stroke:#8b6228;stroke-width:1.6}}"
        f".gpill{{fill:#f0fdf4;fill-opacity:0.96;stroke:#166534;stroke-width:1.5}}</style>",
        "<defs>"
        '<marker id="rarr" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">'
        '<path d="M 0 1 L 8 5 L 0 9 z" fill="#dc2626"/></marker>'
        "</defs>",
        f'<rect x="0" y="0" width="{pw}" height="{top_h}" fill="#e2e8f0"/>',
        f'<rect x="{pw + gap}" y="0" width="{pw}" height="{top_h}" fill="#e2e8f0"/>',
        f'<text x="{pw / 2:.1f}" y="33" text-anchor="middle" class="hd">前视视角 · 高度 {red.z * 1000:.1f} mm，看似已叠好</text>',
        f'<text x="{pw + gap + pw / 2:.1f}" y="33" text-anchor="middle" class="hd">上方俯视 · 显出 {horiz_mm:.1f} mm 中心水平偏差</text>',
        f'<rect x="0" y="{top_h + ph}" width="{pw}" height="{bot_h}" fill="#f8fafc"/>',
        f'<rect x="{pw + gap}" y="{top_h + ph}" width="{pw}" height="{bot_h}" fill="#f8fafc"/>',
        f'<line x1="0" y1="{top_h + ph}" x2="{pw}" y2="{top_h + ph}" stroke="#cbd5e1" stroke-width="1.2"/>',
        f'<line x1="{pw + gap}" y1="{top_h + ph}" x2="{total_w}" y2="{top_h + ph}" stroke="#cbd5e1" stroke-width="1.2"/>',
        f'<text x="{pw / 2:.1f}" y="{top_h + ph + 30}" text-anchor="middle" class="note">结束前确认：高度达标且绿色积木被遮住 → 放行报 done</text>',
        f'<text x="{pw + gap + pw / 2:.1f}" y="{top_h + ph + 30}" text-anchor="middle" class="note">独立评分核验：中心水平偏差 {horiz_mm:.1f} mm &gt; 10 mm → 判失败</text>',
        # 左栏：高度标注指向红色积木顶面
        f'<circle cx="{rsx:.1f}" cy="{rsy:.1f}" r="6" fill="#8b6228" stroke="#ffffff" stroke-width="2.2"/>',
        f'<line x1="{rsx:.1f}" y1="{rsy - 6:.1f}" x2="{pw / 2:.1f}" y2="112" stroke="#8b6228" stroke-width="2" stroke-dasharray="5 4"/>',
        f'<rect x="26" y="72" width="{pw - 52}" height="40" rx="8" class="apill"/>',
        f'<text x="{pw / 2:.1f}" y="98" text-anchor="middle" class="amb" style="font-size:14px">中心高 {red.z * 1000:.1f} mm，绿色积木顶面大半被遮、定位不可见</text>',
        # 右栏：深绿虚线框（绿色积木轮廓）+ 亮绿实线填充圆（10 mm 容差圆，同心无视差）+ 18.0 mm 红色偏移箭头
        f'<polygon points="{g_poly}" fill="none" stroke="#ffffff" stroke-width="5" stroke-dasharray="7 4" stroke-linejoin="round"/>',
        f'<polygon points="{g_poly}" fill="none" stroke="#166534" stroke-width="2.6" stroke-dasharray="7 4" stroke-linejoin="round"/>',
        f'<polygon points="{tol_poly}" fill="#10b981" fill-opacity="0.22" stroke="#ffffff" stroke-width="4.4"/>',
        f'<polygon points="{tol_poly}" fill="none" stroke="#10b981" stroke-width="2.4"/>',
        f'<line x1="{gtx:.1f}" y1="{gty:.1f}" x2="{rtx:.1f}" y2="{rty:.1f}" stroke="#ffffff" stroke-width="5.6"/>',
        f'<line x1="{gtx:.1f}" y1="{gty:.1f}" x2="{rtx:.1f}" y2="{rty:.1f}" stroke="#dc2626" stroke-width="2.8" marker-end="url(#rarr)"/>',
        f'<circle cx="{gtx:.1f}" cy="{gty:.1f}" r="5" fill="#166534" stroke="#ffffff" stroke-width="2"/>',
        f'<circle cx="{rtx:.1f}" cy="{rty:.1f}" r="5" fill="#dc2626" stroke="#ffffff" stroke-width="2"/>',
        # 右栏两枚全宽清晰胶囊（避免窄屏拆成双窄框变小字）
        f'<line x1="{0.5 * (gtx + rtx):.1f}" y1="{0.5 * (gty + rty):.1f}" x2="{pw + gap + pw / 2:.1f}" y2="108" stroke="#dc2626" stroke-width="2" stroke-dasharray="5 4"/>',
        f'<rect x="{pw + gap + 36}" y="70" width="{pw - 72}" height="38" rx="8" class="rpill"/>',
        f'<text x="{pw + gap + pw / 2:.1f}" y="95" text-anchor="middle" class="em">中心水平偏差 {horiz_mm:.1f} mm（超出 10 mm 容差圆）</text>',
        f'<line x1="{gtx:.1f}" y1="{gty + 36:.1f}" x2="{pw + gap + pw / 2:.1f}" y2="394" stroke="#166534" stroke-width="2" stroke-dasharray="4 4"/>',
        f'<rect x="{pw + gap + 18}" y="394" width="{pw - 36}" height="40" rx="8" class="gpill"/>',
        f'<text x="{pw + gap + pw / 2:.1f}" y="420" text-anchor="middle" class="ok">深绿虚线框为绿色积木轮廓，红色积木斜搭在绿、蓝两块之间</text>',
        "</svg>",
    ])
    composite_svg(comb, svg).save(out_path)
    return out_path


def render_lab4_assets(out_dir=None, rec_968_skip=None, rec_968_reloc=None):
    """生成实验 4 全部 6 份视觉素材（1 矢量 SVG + 2 H.264 MP4 + 3 双栏静图）。"""
    out_dir = Path(out_dir) if out_dir is not None else (RECORDINGS_DIR / "lab4")
    out_dir.mkdir(parents=True, exist_ok=True)
    rec_seed16 = SIM_DIR / "04" / "recorded" / "seed-16.jsonl"
    rec_seed3 = SIM_DIR / "04" / "recorded" / "seed-3.jsonl"
    generated = {}

    generated["monitor_three_links.svg"] = _render_monitor_three_links_svg(
        out_dir / "monitor_three_links.svg"
    )
    generated["seed16_confirm_recovery.mp4"] = _capture_seed16_confirm_video(
        rec_seed16, out_dir / "seed16_confirm_recovery.mp4"
    )
    generated["timeout_compare.png"] = _render_timeout_compare_png(
        out_dir / "timeout_compare.png"
    )
    generated["seed0_occlusion.png"] = _render_seed0_occlusion_png(
        out_dir / "seed0_occlusion.png"
    )
    if rec_968_skip and rec_968_reloc:
        generated["seed968_restart_compare.mp4"] = _capture_seed968_restart_video(
            rec_968_skip, rec_968_reloc, out_dir / "seed968_restart_compare.mp4"
        )
    generated["seed3_confirm_blindspot.png"] = _render_seed3_confirm_blindspot_png(
        rec_seed3, out_dir / "seed3_confirm_blindspot.png"
    )
    return generated
