"""SO-101 实验 6 专属视觉素材生成器（3 独立矢量 SVG + 1 双栏棚拍 PNG + 3 H.264 MP4）。"""
import importlib.util
import json
import math
import sys
import tempfile
from pathlib import Path

import mujoco
import numpy as np
from PIL import Image, ImageDraw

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
    load_font,
    make_camera,
    project_3d,
    render_still,
    studio_lighting,
)


_add_pause_badge = add_pause_badge


def _jaw_tip_midpoint(world):
    """返回两根夹指尖端球体的真实三维中点，用于精确投影标注夹爪（不锚在腕部）。"""
    p1 = world.data.geom("fixed_jaw_sph_tip2").xpos
    p2 = world.data.geom("moving_jaw_sph_tip2").xpos
    return tuple(float(v) for v in 0.5 * (p1 + p2))


def _load_loop06():
    """临时隔离加载 experiments/so101/sim/06/loop.py，避免跨章串用 sys.modules。"""
    _ensure_experiments_on_path()
    dir06 = str(SIM_DIR / "06")
    saved = {k: sys.modules.get(k) for k in ("loop", "lower")}
    inserted = dir06 not in sys.path
    if inserted:
        sys.path.insert(0, dir06)
    try:
        for k in ("loop", "lower"):
            sys.modules.pop(k, None)
        spec = importlib.util.spec_from_file_location("_so101_06_render_loop", SIM_DIR / "06" / "loop.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
        if inserted and dir06 in sys.path:
            sys.path.remove(dir06)


def _render_layer_architecture_svg(out_path):
    """生成图 1：分层系统上下层分工概念图 SVG（慢在上、快在下，极简留白，零 Python 函数名）。"""
    w, h = 880, 272
    svg = "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}">',
        SVG_AUTHOR_METADATA,
        f"<style>.t{{font-family:{SVG_FONT_FAMILY};fill:#183c34}}"
        f".h{{font-size:17px;font-weight:700;fill:#183c34}}"
        f".sub{{font-size:13.8px;fill:#496358}}"
        f".tag{{font-size:13px;font-weight:700;fill:#496358}}"
        f".amb{{font-size:13.5px;font-weight:700;fill:#8b6228}}"
        f".bar{{font-size:13.5px;font-weight:700;fill:#183c34}}</style>",
        "<defs>"
        '<marker id="arr-ink" viewBox="0 0 12 12" refX="10" refY="6" markerWidth="7" markerHeight="7" orient="auto">'
        '<path d="M 2 2 L 10 6 L 2 10" fill="none" stroke="#183c34" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></marker>'
        '<marker id="arr-amb" viewBox="0 0 12 12" refX="10" refY="6" markerWidth="7" markerHeight="7" orient="auto">'
        '<path d="M 2 2 L 10 6 L 2 10" fill="none" stroke="#8b6228" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></marker>'
        "</defs>",
        f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
        f'<rect x="12" y="12" width="{w - 24}" height="{h - 24}" rx="14" fill="#f6f3e9"/>',
        # 上层：慢速决策层
        '<rect x="44" y="28" width="792" height="74" rx="12" fill="#fcfaf4" stroke="#94a99a" stroke-width="1.6"/>',
        '<rect x="62" y="44" width="188" height="42" rx="8" fill="#f2e7d2" stroke="#c8ad7f" stroke-width="1.3"/>',
        '<text x="156" y="70" text-anchor="middle" class="t amb">上层 · 决策层（慢）</text>',
        '<text x="274" y="59" class="t h">代码流程 / 大模型</text>',
        '<text x="274" y="84" class="t sub">决定抓哪块积木、放到哪里，读回结果后再决定下一步</text>',
        # 中间衔接带：下达指令 ↓  /  ↑ 回报状态（留足胶囊边距，对称居中）
        '<line x1="176" y1="104" x2="176" y2="162" stroke="#183c34" stroke-width="2.2" marker-end="url(#arr-ink)"/>',
        '<rect x="194" y="118" width="290" height="34" rx="8" fill="#ffffff" stroke="#183c34" stroke-width="1.3"/>',
        '<text x="339" y="140" text-anchor="middle" class="t bar">指令：启动 · 查询 · 停止（门控把关）</text>',
        '<line x1="528" y1="166" x2="528" y2="108" stroke="#8b6228" stroke-width="2.2" marker-end="url(#arr-amb)"/>',
        '<rect x="546" y="118" width="276" height="34" rx="8" fill="#fdf8ee" stroke="#c8ad7f" stroke-width="1.3"/>',
        '<text x="684" y="140" text-anchor="middle" class="t amb">汇报：停下原因 · 位置 · 开口宽度</text>',
        # 下层：50 Hz 高频控制层与机械臂
        '<rect x="44" y="170" width="792" height="74" rx="12" fill="#e6f0e9" stroke="#183c34" stroke-width="1.8"/>',
        '<rect x="62" y="186" width="188" height="42" rx="8" fill="#183c34"/>',
        '<text x="156" y="212" text-anchor="middle" style="font-family:' + SVG_FONT_FAMILY + ';font-size:13.5px;font-weight:700;fill:#ffffff">下层 · 控制层（50 Hz）</text>',
        '<text x="274" y="201" class="t h">高频跟踪与机械臂关节驱动</text>',
        '<text x="274" y="226" class="t sub">持续读取观测并驱动关节，满足条件、到上限或被叫停即保持姿态</text>',
        "</svg>",
    ])
    Path(out_path).write_text(svg.rstrip("\n"), encoding="utf-8")
    return Path(out_path)


def _simulate_belt1_traces(max_t=12.0):
    """实跑传送带布局 1（1.0 s 延迟）单层无时效与 50 Hz 下层，采集 0–12 s 精确位置轨迹。"""
    _ensure_experiments_on_path()
    from harness.decide import by_code, delayed
    from harness.record import Record
    from harness.state import State
    from harness.view import select
    from robots import so101
    from robots.so101 import lower as so101_lower, tools as so101_tools
    from tasks import belt, stack, stack_flow

    loop06 = _load_loop06()

    def _run_one(use_lower):
        w = belt.World(1, belt.SPEED)
        rob = so101.connect(w)
        tools = so101_tools.tools(rob) + so101_lower.tools(rob)
        rules = so101_tools.rules(rob) + so101_lower.rules(rob)
        state = State(rob.now, belt.limits(belt.SPEED) if use_lower else None)
        decide = delayed(by_code(stack_flow.stages(state, "grasp" if use_lower else "calls"), 2), rob.wait, 1.0)
        pts = []
        delays = []
        last_t = [-1.0]

        def after_step():
            t = rob.now()
            if t <= max_t + 1e-6 and t - last_t[0] >= 0.04 - 1e-6:
                last_t[0] = t
                gp = rob.observe()["gripper_position"]
                rb = w.block("red")
                pts.append((t, gp[1] * 1000.0, rb.y * 1000.0))

        rob.after_step = after_step
        pts.append((0.0, rob.observe()["gripper_position"][1] * 1000.0, w.block("red").y * 1000.0))

        with tempfile.TemporaryDirectory(prefix="so101-lab6-trace-") as td:
            rec_path = Path(td) / "rec.jsonl"
            rec = Record(rec_path, rob.now, robot="so101", task="belt", seed=1, latency=1.0)
            loop06.run(
                stack.INSTRUCTION, tools, decide, rob.observe, rob.now, rec, rules=rules,
                max_turns=60, max_time=900.0, confirm=stack_flow.confirming(state),
                select=select, state=state, remember=so101_lower.remember,
                max_age=None, halt=so101_lower.halt(rob),
            )
            raw = [json.loads(l) for l in rec_path.read_text(encoding="utf-8").splitlines() if l.strip()]
            for row in raw:
                if row.get("type") == "decision":
                    t0, t1 = float(row["observed"]), float(row["time"])
                    if t0 < max_t:
                        delays.append((t0, min(t1, max_t)))
        return pts, delays

    return _run_one(False), _run_one(True)


def _render_belt1_trajectory_svg(out_path):
    """生成图 2：布局 1 前 12 秒单层抓空 vs 50 Hz 下层追赶位置轨迹图 SVG。"""
    (pts_s, del_s), (pts_l, del_l) = _simulate_belt1_traces(max_t=12.0)

    w, h = 880, 388
    x0, x1 = 92.0, 828.0
    t_max = 12.0
    y_min, y_max = -20.0, 145.0

    def tx(t):
        return x0 + (x1 - x0) * (t / t_max)

    def make_ty(top_y, bot_y):
        def ty(val):
            return bot_y - (bot_y - top_y) * ((val - y_min) / (y_max - y_min))
        return ty

    def polyline_str(pts, idx, ty_fn):
        return " ".join(f"{tx(p[0]):.1f},{ty_fn(p[idx]):.1f}" for p in pts)

    p1_top, p1_bot = 68.0, 188.0
    p2_top, p2_bot = 236.0, 356.0
    ty1 = make_ty(p1_top, p1_bot)
    ty2 = make_ty(p2_top, p2_bot)

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}">',
        SVG_AUTHOR_METADATA,
        f"<style>.t{{font-family:{SVG_FONT_FAMILY};fill:#183c34}}"
        f".h{{font-size:15px;font-weight:700;fill:#183c34}}"
        f".s{{font-size:12px;fill:#496358}}"
        f".em{{font-size:12.5px;font-weight:700;fill:#a83b2d}}"
        f".ok{{font-size:12.5px;font-weight:700;fill:#183c34}}"
        f".amb{{font-size:12px;font-weight:700;fill:#8b6228}}</style>",
        f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
        f'<rect x="12" y="12" width="{w - 24}" height="{h - 24}" rx="14" fill="#f6f3e9"/>',
        # 顶栏图例（留足间距，与子图标题错开）
        '<text x="34" y="42" class="t h">上：单层逐次调用（不限时，1.0 s 延迟）</text>',
        '<line x1="444" y1="37" x2="472" y2="37" stroke="#c0392b" stroke-width="3.4"/>',
        '<text x="478" y="42" class="t s">红色积木 y</text>',
        '<line x1="560" y1="37" x2="588" y2="37" stroke="#183c34" stroke-width="2.4" stroke-dasharray="7 4"/>',
        '<text x="594" y="42" class="t s">夹爪 y</text>',
        '<rect x="654" y="29" width="18" height="14" rx="2" fill="#e6d3ad" fill-opacity="0.7" stroke="#c9ae78" stroke-width="0.9"/>',
        '<text x="678" y="42" class="t s">1.0 s 决策延迟</text>',
    ]

    # 绘制两个子图的背景、决策延迟竖带、网格和曲线
    for panel_idx, (top_y, bot_y, ty_fn, pts, delays) in enumerate((
        (p1_top, p1_bot, ty1, pts_s, del_s),
        (p2_top, p2_bot, ty2, pts_l, del_l),
    )):
        lines.append(f'<rect x="{x0:.1f}" y="{top_y:.1f}" width="{x1 - x0:.1f}" height="{bot_y - top_y:.1f}" fill="#ffffff" stroke="#cbd5ce" stroke-width="1.2"/>')
        for d0, d1 in delays:
            bx0 = tx(d0) + 0.9
            bw = max(1.0, tx(d1) - tx(d0) - 1.8)
            lines.append(
                f'<rect x="{bx0:.1f}" y="{top_y:.1f}" width="{bw:.1f}" '
                f'height="{bot_y - top_y:.1f}" fill="#e6d3ad" fill-opacity="0.45" stroke="#c9ae78" stroke-width="0.9" stroke-opacity="0.75"/>'
            )
        for ytick in (0, 50, 100):
            yy = ty_fn(ytick)
            lines.append(f'<line x1="{x0:.1f}" y1="{yy:.1f}" x2="{x1:.1f}" y2="{yy:.1f}" stroke="#e2e6e0" stroke-width="1" stroke-dasharray="3 3"/>')
            lines.append(f'<text x="{x0 - 10:.1f}" y="{yy + 4:.1f}" text-anchor="end" class="t s">{ytick}</text>')
        for ttick in (0, 2, 4, 6, 8, 10, 12):
            xx = tx(ttick)
            lines.append(f'<line x1="{xx:.1f}" y1="{top_y:.1f}" x2="{xx:.1f}" y2="{bot_y:.1f}" stroke="#eceee9" stroke-width="1"/>')
            if panel_idx == 1:
                lines.append(f'<text x="{xx:.1f}" y="{bot_y + 18:.1f}" text-anchor="middle" class="t s">{ttick} s</text>')
        # y 轴单位
        lines.append(f'<text x="36" y="{0.5 * (top_y + bot_y) + 4:.1f}" text-anchor="middle" class="t s">y (mm)</text>')
        # 曲线（红线加粗铺底 + 绿虚线叠画，重合搬运段双线清晰共现）
        lines.append(f'<polyline points="{polyline_str(pts, 2, ty_fn)}" fill="none" stroke="#c0392b" stroke-width="3.6" stroke-linejoin="round"/>')
        lines.append(f'<polyline points="{polyline_str(pts, 1, ty_fn)}" fill="none" stroke="#183c34" stroke-width="2.4" stroke-dasharray="7 4" stroke-linejoin="round"/>')

    # 子图 1 标注：10.13 s 闭合落空 91.3 mm
    x_close = tx(10.13)
    y_grip_c = ty1(105.3)
    y_red_c = ty1(14.1)
    lines.extend([
        f'<line x1="{x_close:.1f}" y1="{y_grip_c:.1f}" x2="{x_close:.1f}" y2="{y_red_c:.1f}" stroke="#a83b2d" stroke-width="2.2" stroke-dasharray="4 3"/>',
        f'<circle cx="{x_close:.1f}" cy="{y_grip_c:.1f}" r="4.5" fill="#183c34" stroke="#ffffff" stroke-width="1.6"/>',
        f'<circle cx="{x_close:.1f}" cy="{y_red_c:.1f}" r="4.5" fill="#c0392b" stroke="#ffffff" stroke-width="1.6"/>',
        f'<rect x="{x_close - 218:.1f}" y="{0.5 * (y_grip_c + y_red_c) - 16:.1f}" width="206" height="30" rx="7" fill="#fef2f2" stroke="#a83b2d" stroke-width="1.4"/>',
        f'<text x="{x_close - 115:.1f}" y="{0.5 * (y_grip_c + y_red_c) + 4:.1f}" text-anchor="middle" class="t em">10.13 s 闭合：落后 91.3 mm</text>',
        # 1.00 s 定位点标注
        f'<circle cx="{tx(1.0):.1f}" cy="{ty1(105.4):.1f}" r="4" fill="#c0392b" stroke="#ffffff" stroke-width="1.5"/>',
        f'<rect x="{tx(1.0) + 12:.1f}" y="{ty1(105.4) - 24:.1f}" width="152" height="24" rx="6" fill="#fcfaf4" stroke="#94a99a" stroke-width="1.1"/>',
        f'<text x="{tx(1.0) + 88:.1f}" y="{ty1(105.4) - 8:.1f}" text-anchor="middle" class="t s">1.00 s 测得 y=105.4</text>',
    ])

    # 子图 2 标题与标注：3.00 s 启动 grasp，5.94 s 抓起（胶囊置于下方大片空白区，零压线）
    x_start = tx(3.00)
    x_catch = tx(5.94)
    y_catch = ty2(60.1)
    y_pill2 = ty2(16.0)
    lines.extend([
        '<text x="34" y="220" class="t h">下：50 Hz 高频下层（1.0 s 决策延迟期间仍持续追赶）</text>',
        f'<line x1="{x_start:.1f}" y1="{p2_top:.1f}" x2="{x_start:.1f}" y2="{p2_bot:.1f}" stroke="#8b6228" stroke-width="1.6" stroke-dasharray="4 3"/>',
        f'<rect x="{x_start - 122:.1f}" y="{p2_top + 6:.1f}" width="114" height="24" rx="6" fill="#f2e7d2" stroke="#8b6228" stroke-width="1.2"/>',
        f'<text x="{x_start - 65:.1f}" y="{p2_top + 22:.1f}" text-anchor="middle" class="t amb">3.00 s 启动抓取</text>',
        f'<line x1="{x_catch:.1f}" y1="{y_catch + 6:.1f}" x2="{x_catch + 18:.1f}" y2="{y_pill2:.1f}" stroke="#183c34" stroke-width="1.6"/>',
        f'<circle cx="{x_catch:.1f}" cy="{y_catch:.1f}" r="5" fill="#183c34" stroke="#ffffff" stroke-width="1.8"/>',
        f'<rect x="{x_catch + 18:.1f}" y="{y_pill2 - 14:.1f}" width="244" height="28" rx="7" fill="#e6f0e9" stroke="#183c34" stroke-width="1.4"/>',
        f'<text x="{x_catch + 140:.1f}" y="{y_pill2 + 5:.1f}" text-anchor="middle" class="t ok">5.94 s 追上抓起，随后搬向绿色积木</text>',
    ])
    lines.append("</svg>")
    Path(out_path).write_text("\n".join(lines).rstrip("\n"), encoding="utf-8")
    return Path(out_path)


def _capture_belt1_single_miss_video(out_path, width=760, height=440, sample_every=28):
    """生成视频 1：传送带布局 1 沿用单层逐次调用在 1.0 s 延迟下抓空（落后 91.3 mm）的单栏动作回放 MP4。"""
    _ensure_experiments_on_path()
    from harness.decide import by_code, delayed
    from harness.record import Record
    from harness.state import State
    from harness.view import select
    from robots import so101
    from robots.so101 import lower as so101_lower, tools as so101_tools
    from tasks import belt, stack, stack_flow

    loop06 = _load_loop06()
    w = belt.World(1, belt.SPEED)
    rob = so101.connect(w)
    tools = so101_tools.tools(rob) + so101_lower.tools(rob)
    rules = so101_tools.rules(rob) + so101_lower.rules(rob)
    state = State(rob.now, None)
    decide = delayed(by_code(stack_flow.stages(state, "calls"), 2), rob.wait, 1.0)
    w.model.geom("stand").rgba[3] = 0
    studio_lighting(w)
    w.model.vis.global_.offwidth = max(int(w.model.vis.global_.offwidth), width)
    w.model.vis.global_.offheight = max(int(w.model.vis.global_.offheight), height)

    cam, opt = make_camera(
        lookat=[0.175, 0.040, 0.048],
        distance=0.58, azimuth=156, elevation=-32,
    )
    raw_frames = []
    annot = {}
    box = {"n": 0, "captured_miss": False}

    with mujoco.Renderer(w.model, height, width) as renderer:
        def snap(force=False):
            t = rob.now()
            if t > 10.20:
                return
            if force or box["n"] % sample_every == 0:
                renderer.update_scene(w.data, camera=cam, scene_option=opt)
                raw_frames.append((round(t, 2), Image.fromarray(renderer.render())))
            if not box["captured_miss"] and t >= 10.13:
                box["captured_miss"] = True
                renderer.update_scene(w.data, camera=cam, scene_option=opt)
                rb = w.block("red")
                annot["stale_pt"] = project_3d(renderer, (0.225, 0.1054, 0.018), width, height)
                annot["red_pt"] = project_3d(renderer, (rb.x, rb.y, rb.z), width, height)
                annot["miss_im"] = Image.fromarray(renderer.render())

        def after_step():
            box["n"] += 1
            snap(False)

        rob.after_step = after_step
        snap(True)
        with tempfile.TemporaryDirectory(prefix="so101-lab6-vid0-") as td:
            rec = Record(Path(td) / "rec.jsonl", rob.now, robot="so101", task="belt", seed=1, latency=1.0)
            loop06.run(
                stack.INSTRUCTION, tools, decide, rob.observe, rob.now, rec, rules=rules,
                max_turns=60, max_time=900.0, confirm=stack_flow.confirming(state),
                select=select, state=state, remember=so101_lower.remember,
                max_age=None, halt=so101_lower.halt(rob),
            )

    def _resample(seq, n):
        if len(seq) <= n:
            return seq
        idxs = [round(i * (len(seq) - 1) / (n - 1)) for i in range(n)]
        return [seq[i] for i in idxs]

    frames = []
    # 开局静置
    f0 = compose_single_frame(
        raw_frames[0][1],
        "单层逐次调用（1.0 s 决策延迟）  |  0.00 s",
        "红色积木以 10 mm/s 沿传送带向左滑动，等待决策期间积木照常前进",
    )
    for _ in range(10):
        frames.append(f0)

    for t, im in _resample(raw_frames, 48):
        if t < 3.60:
            sub = "定位积木并张开夹爪，红色积木已经开始沿传送带滑离原处"
        elif t < 6.80:
            sub = "按 1.00 s 测得的旧坐标移到上方，积木继续前进"
        elif t < 8.53:
            sub = "在旧坐标处下降到抓取高度，积木已滑过夹爪下方"
        else:
            sub = "在旧坐标处闭合夹爪，两指之间已经没有积木"
        frames.append(compose_single_frame(im, f"单层逐次调用（1.0 s 决策延迟）  |  {t:5.2f} s", sub))

    end_im = annot.get("miss_im", raw_frames[-1][1])
    if annot.get("stale_pt") and annot.get("red_pt"):
        sx, sy = annot["stale_pt"]
        rx, ry = annot["red_pt"]
        end_svg = "\n".join([
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}">',
            f"<style>.em{{font-family:{SVG_FONT_FAMILY};font-size:16px;font-weight:700;fill:#991b1b}}"
            f".rpill{{fill:#fef2f2;fill-opacity:0.96;stroke:#dc2626;stroke-width:1.8}}</style>",
            "<defs>"
            '<marker id="rarr" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
            '<path d="M 0 1 L 8 5 L 0 9 z" fill="#dc2626"/></marker>'
            "</defs>",
            f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{rx:.1f}" y2="{ry:.1f}" stroke="#ffffff" stroke-width="6.5"/>',
            f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{rx:.1f}" y2="{ry:.1f}" stroke="#dc2626" stroke-width="3.2" marker-end="url(#rarr)"/>',
            f'<circle cx="{sx:.1f}" cy="{sy:.1f}" r="5.5" fill="#183c34" stroke="#ffffff" stroke-width="2"/>',
            f'<circle cx="{rx:.1f}" cy="{ry:.1f}" r="5.5" fill="#dc2626" stroke="#ffffff" stroke-width="2"/>',
            '<rect x="160" y="16" width="440" height="38" rx="9" class="rpill"/>',
            '<text x="380" y="41" text-anchor="middle" class="em">10.13 s 闭合抓空，落后红色积木 91.3 mm</text>',
            "</svg>",
        ])
        end_im = composite_svg(end_im, end_svg)

    end_frame = _add_pause_badge(
        compose_single_frame(
            end_im,
            "第 6 步闭合落空（10.13 s）",
            "按 1.00 s 旧坐标闭合，积木已滑出 91.3 mm，开口宽 24.9 mm",
        )
    )
    for _ in range(26):
        frames.append(end_frame)
    return encode_mp4(frames, out_path, fps=14, crf=26)


def _capture_belt1_chase_video(out_path, width=440, height=340, sample_every=28):
    """生成视频 2：传送带布局 1（1.0 s 延迟）单层抓空 vs 50 Hz 下层抓起叠好双栏动作回放 MP4。"""
    _ensure_experiments_on_path()
    from harness.decide import by_code, delayed
    from harness.record import Record
    from harness.state import State
    from harness.view import select
    from robots import so101
    from robots.so101 import lower as so101_lower, tools as so101_tools
    from tasks import belt, stack, stack_flow

    loop06 = _load_loop06()

    def _run_stream(use_lower, max_t=None):
        w = belt.World(1, belt.SPEED)
        rob = so101.connect(w)
        tools = so101_tools.tools(rob) + so101_lower.tools(rob)
        rules = so101_tools.rules(rob) + so101_lower.rules(rob)
        state = State(rob.now, belt.limits(belt.SPEED) if use_lower else None)
        decide = delayed(by_code(stack_flow.stages(state, "grasp" if use_lower else "calls"), 2), rob.wait, 1.0)
        w.model.geom("stand").rgba[3] = 0
        studio_lighting(w)
        w.model.vis.global_.offwidth = max(int(w.model.vis.global_.offwidth), width)
        w.model.vis.global_.offheight = max(int(w.model.vis.global_.offheight), height)

        cam, opt = make_camera(
            lookat=[0.175, 0.040, 0.052],
            distance=0.59, azimuth=158, elevation=-30,
        )
        frames = []
        annot = {}
        step_box = {"n": 0, "done_capture": False}

        with mujoco.Renderer(w.model, height, width) as renderer:
            def _phys():
                rb, gb = w.block("red"), w.block("green")
                gw = rob.observe()["gripper_width"]
                lifted = gw < 0.045 and gw > 0.028 and rb.z > 0.048
                stacked = gw > 0.055 and rb.z > 0.042 and math.dist([rb.x, rb.y], [gb.x, gb.y]) < 0.012
                return lifted, stacked, gw, rb.y

            def snap(force=False):
                t = rob.now()
                if max_t is not None and t > max_t + 0.02:
                    return
                if force or step_box["n"] % sample_every == 0:
                    renderer.update_scene(w.data, camera=cam, scene_option=opt)
                    lifted, stacked, gw, ry = _phys()
                    frames.append((round(t, 2), Image.fromarray(renderer.render()), lifted, stacked, gw, ry))
                if not use_lower and not step_box["done_capture"] and t >= 10.13:
                    step_box["done_capture"] = True
                    renderer.update_scene(w.data, camera=cam, scene_option=opt)
                    rb = w.block("red")
                    annot["stale_pt"] = project_3d(renderer, (0.225, 0.1054, 0.018), width, height)
                    annot["red_pt"] = project_3d(renderer, (rb.x, rb.y, rb.z), width, height)
                    annot["miss_im"] = Image.fromarray(renderer.render())

            def after_step():
                step_box["n"] += 1
                snap(False)

            rob.after_step = after_step
            snap(True)
            with tempfile.TemporaryDirectory(prefix="so101-lab6-vid1-") as td:
                rec = Record(Path(td) / "rec.jsonl", rob.now, robot="so101", task="belt", seed=1, latency=1.0)
                loop06.run(
                    stack.INSTRUCTION, tools, decide, rob.observe, rob.now, rec, rules=rules,
                    max_turns=60, max_time=900.0, confirm=stack_flow.confirming(state),
                    select=select, state=state, remember=so101_lower.remember,
                    max_age=None, halt=so101_lower.halt(rob),
                )
            snap(True)
        return frames, annot

    left_f, left_annot = _run_stream(use_lower=False, max_t=10.20)
    right_f, _ = _run_stream(use_lower=True, max_t=None)

    left_lbl = "单层逐次调用（1 s 延迟）"
    right_lbl = "50 Hz 下层（1 s 延迟）"
    composed = []

    def add_pair(lim, rim, status, repeat=1, paused=False):
        frame = compose_side_by_side_frame(lim, rim, left_lbl, right_lbl, status, subtitle_on_top=True)
        if paused:
            frame = _add_pause_badge(frame)
        for _ in range(repeat):
            composed.append(frame)

    def _resample(seq, n):
        if len(seq) <= n:
            return seq
        idxs = [round(i * (len(seq) - 1) / (n - 1)) for i in range(n)]
        return [seq[i] for i in idxs]

    # 切分 0..5.94 s（右栏抓起）与 5.94 s 以后
    l_p1 = [f for f in left_f if f[0] <= 5.96]
    r_p1 = [f for f in right_f if f[0] <= 5.96]
    l_p2 = [f for f in left_f if f[0] > 5.96]
    r_p2 = [f for f in right_f if f[0] > 5.96]

    # 1. 开局定格
    add_pair(
        l_p1[0][1], r_p1[0][1],
        "起始布局（0.00 s）：红色积木以 10 mm/s 沿传送带移动，上层每次决策延迟 1.0 s",
        repeat=10,
    )

    # 2. 前 5.94 s 同步推进
    n1 = 36
    for (lt, lim, _, _, _, _), (rt, rim, r_lift, _, _, _) in zip(_resample(l_p1, n1), _resample(r_p1, n1)):
        if rt < 3.00:
            st = f"开局定位（{rt:4.2f} s）：两侧都在定位两块积木，红色积木持续沿传送带移动"
        elif r_lift:
            st = f"高频追赶（{rt:4.2f} s）：左栏移向旧坐标，右栏下层已追上并抓起红色积木"
        else:
            st = f"高频追赶（{rt:4.2f} s）：左栏按旧坐标逐步移动，右栏 50 Hz 下层持续追赶"
        add_pair(lim, rim, st, repeat=1)

    add_pair(
        l_p1[-1][1], r_p1[-1][1],
        "5.94 s：右栏高频下层已抓起红色积木，左栏才刚移向 1.00 s 的旧坐标",
        repeat=20,
        paused=True,
    )

    # 3. 5.94 s 之后：左栏到 10.13 s 闭合落空，右栏搬运叠放并收回
    n2 = 44
    l_s2 = _resample(l_p2, n2)
    r_s2 = _resample(r_p2, n2)
    for (lt, lim, _, _, l_gw, _), (rt, rim, _, r_stack, _, _) in zip(l_s2, r_s2):
        l_closed_empty = lt >= 10.05 and l_gw < 0.030
        if l_closed_empty and r_stack:
            st = f"后续对照（左 {lt:4.2f} s / 右 {rt:4.2f} s）：左栏已闭合抓空，右栏已叠放并收回"
        elif r_stack:
            st = f"后续对照（左 {lt:4.2f} s / 右 {rt:4.2f} s）：左栏继续降向旧坐标，右栏已把积木叠好"
        else:
            st = f"后续对照（左 {lt:4.2f} s / 右 {rt:4.2f} s）：左栏降向旧坐标准备闭合，右栏搬向绿色积木"
        add_pair(lim, rim, st, repeat=1)

    # 4. 结束定格：左栏在 10.13 s 闭合抓空画面叠加简洁红色测距箭头（91.3 mm）
    left_end = left_annot.get("miss_im", l_p2[-1][1])
    if left_annot.get("stale_pt") and left_annot.get("red_pt"):
        sx, sy = left_annot["stale_pt"]
        rx, ry = left_annot["red_pt"]
        end_svg = "\n".join([
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}">',
            f"<style>.em{{font-family:{SVG_FONT_FAMILY};font-size:13.5px;font-weight:700;fill:#991b1b}}"
            f".rpill{{fill:#fef2f2;fill-opacity:0.96;stroke:#dc2626;stroke-width:1.6}}</style>",
            "<defs>"
            '<marker id="rarr" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">'
            '<path d="M 0 1 L 8 5 L 0 9 z" fill="#dc2626"/></marker>'
            "</defs>",
            f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{rx:.1f}" y2="{ry:.1f}" stroke="#ffffff" stroke-width="6.0"/>',
            f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{rx:.1f}" y2="{ry:.1f}" stroke="#dc2626" stroke-width="2.8" marker-end="url(#rarr)"/>',
            f'<circle cx="{sx:.1f}" cy="{sy:.1f}" r="4.5" fill="#183c34" stroke="#ffffff" stroke-width="1.8"/>',
            f'<circle cx="{rx:.1f}" cy="{ry:.1f}" r="4.5" fill="#dc2626" stroke="#ffffff" stroke-width="1.8"/>',
            '<rect x="36" y="14" width="368" height="34" rx="8" class="rpill"/>',
            '<text x="220" y="36" text-anchor="middle" class="em">10.13 s 在旧坐标闭合，落后红色积木 91.3 mm</text>',
            "</svg>",
        ])
        left_end = composite_svg(left_end, end_svg)

    add_pair(
        left_end, r_p2[-1][1],
        "回放结束：左栏在旧坐标抓空（91.3 mm），右栏 5.94 s 抓起并于 18.89 s 结束",
        repeat=24,
        paused=True,
    )
    return encode_mp4(composed, out_path, fps=14, crf=26)


def _render_limit_split_belt3_png(out_path):
    """生成图 3：布局 3 limit=1.5 s 两次同报 limit 瞬间双栏棚拍特写 PNG（2× 超采样 + 精确投影）。"""
    _ensure_experiments_on_path()
    from harness.decide import by_code, delayed
    from harness.record import Record
    from harness.state import State
    from harness.view import select
    from robots import so101
    from robots.so101 import lower as so101_lower, tools as so101_tools
    from tasks import belt, stack, stack_flow

    loop06 = _load_loop06()
    pw, ph = 516, 400
    gap = 8
    total_w = pw * 2 + gap
    top_h, bot_h = 52, 48
    total_h = top_h + ph + bot_h

    orig_limit = so101_lower.LIMIT
    so101_lower.LIMIT = 1.5
    snapshots = []
    try:
        w = belt.World(3, belt.SPEED)
        rob = so101.connect(w)
        tools = so101_tools.tools(rob) + so101_lower.tools(rob)
        rules = so101_tools.rules(rob) + so101_lower.rules(rob)
        state = State(rob.now, belt.limits(belt.SPEED))
        decide = delayed(by_code(stack_flow.stages(state, "grasp"), 2), rob.wait, 1.0)
        w.model.geom("stand").rgba[3] = 0

        orig_end = rob.lower.end

        def hooked_end(stopped_by, cause=""):
            res = orig_end(stopped_by, cause)
            if stopped_by == "limit" and len(snapshots) < 2:
                rep = dict(rob.lower.report)
                rb = w.block("red")
                jaw_mid = _jaw_tip_midpoint(w)
                # 针对当前夹爪与红积木聚焦 3/4 棚拍特写
                cam, opt = make_camera(
                    lookat=[0.215, rb.y, 0.040],
                    distance=0.33, azimuth=132, elevation=-28,
                )
                im, uv = render_still(
                    w, cam, opt, width=pw, height=ph, supersample=2,
                    points_3d={
                        "jaw": jaw_mid,
                        "red": (rb.x, rb.y, rb.z + 0.016),
                    },
                )
                snapshots.append({
                    "t": round(rob.now(), 2),
                    "z_mm": round(rep["position"][2] * 1000.0, 1),
                    "w_mm": round(rep["width"] * 1000.0, 1),
                    "im": im,
                    "uv": uv,
                })
            return res

        rob.lower.end = hooked_end
        with tempfile.TemporaryDirectory(prefix="so101-lab6-lim-") as td:
            rec = Record(Path(td) / "rec.jsonl", rob.now, robot="so101", task="belt", seed=3, latency=1.0)
            loop06.run(
                stack.INSTRUCTION, tools, decide, rob.observe, rob.now, rec, rules=rules,
                max_turns=60, max_time=900.0, confirm=stack_flow.confirming(state),
                select=select, state=state, remember=so101_lower.remember,
                max_age=None, halt=so101_lower.halt(rob),
            )
    finally:
        so101_lower.LIMIT = orig_limit

    s1, s2 = snapshots[0], snapshots[1]
    comb = Image.new("RGB", (total_w, total_h), (241, 245, 249))
    comb.paste(s1["im"], (0, top_h))
    comb.paste(s2["im"], (pw + gap, top_h))

    j1x, j1y = s1["uv"]["jaw"][0], s1["uv"]["jaw"][1] + top_h
    r1x, r1y = s1["uv"]["red"][0], s1["uv"]["red"][1] + top_h
    j2x, j2y = s2["uv"]["jaw"][0] + pw + gap, s2["uv"]["jaw"][1] + top_h

    svg = "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total_w} {total_h}">',
        f"<style>.hd{{font-family:{SVG_FONT_FAMILY};font-size:17.5px;font-weight:700;fill:#1e293b}}"
        f".em{{font-family:{SVG_FONT_FAMILY};font-size:14px;font-weight:700;fill:#991b1b}}"
        f".ok{{font-family:{SVG_FONT_FAMILY};font-size:14px;font-weight:700;fill:#166534}}"
        f".amb{{font-family:{SVG_FONT_FAMILY};font-size:13.5px;font-weight:700;fill:#8b6228}}"
        f".note{{font-family:{SVG_FONT_FAMILY};font-size:13.5px;font-weight:600;fill:#334155}}"
        f".rpill{{fill:#fef2f2;fill-opacity:0.96;stroke:#dc2626;stroke-width:1.6}}"
        f".apill{{fill:#fdf8ee;fill-opacity:0.96;stroke:#8b6228;stroke-width:1.5}}"
        f".gpill{{fill:#f0fdf4;fill-opacity:0.96;stroke:#166534;stroke-width:1.6}}</style>",
        f'<rect x="0" y="0" width="{pw}" height="{top_h}" fill="#e2e8f0"/>',
        f'<rect x="{pw + gap}" y="0" width="{pw}" height="{top_h}" fill="#e2e8f0"/>',
        f'<text x="{pw / 2:.1f}" y="33" text-anchor="middle" class="hd">第 1 次停下（{s1["t"]:.2f} s）· 停下原因：limit</text>',
        f'<text x="{pw + gap + pw / 2:.1f}" y="33" text-anchor="middle" class="hd">第 2 次停下（{s2["t"]:.2f} s）· 停下原因：limit</text>',
        f'<rect x="0" y="{top_h + ph}" width="{pw}" height="{bot_h}" fill="#f8fafc"/>',
        f'<rect x="{pw + gap}" y="{top_h + ph}" width="{pw}" height="{bot_h}" fill="#f8fafc"/>',
        f'<line x1="0" y1="{top_h + ph}" x2="{pw}" y2="{top_h + ph}" stroke="#cbd5e1" stroke-width="1.2"/>',
        f'<line x1="{pw + gap}" y1="{top_h + ph}" x2="{total_w}" y2="{top_h + ph}" stroke="#cbd5e1" stroke-width="1.2"/>',
        f'<text x="{pw / 2:.1f}" y="{top_h + ph + 30}" text-anchor="middle" class="note">抬到 60 mm 读得开口宽度 71.6 mm（未夹到）→ 重测并换方向再抓</text>',
        f'<text x="{pw + gap + pw / 2:.1f}" y="{top_h + ph + 30}" text-anchor="middle" class="note">抬到 60 mm 读得开口宽度 32.2 mm（已夹住）→ 跳过重抓直接去放</text>',
        # 左栏标注：夹爪高 57 mm 未闭合 + 下方红色积木
        f'<circle cx="{j1x:.1f}" cy="{j1y:.1f}" r="5.5" fill="#dc2626" stroke="#ffffff" stroke-width="2"/>',
        f'<line x1="{j1x:.1f}" y1="{j1y - 6:.1f}" x2="{pw / 2:.1f}" y2="110" stroke="#dc2626" stroke-width="2" stroke-dasharray="5 4"/>',
        f'<rect x="32" y="70" width="{pw - 64}" height="40" rx="8" class="rpill"/>',
        f'<text x="{pw / 2:.1f}" y="96" text-anchor="middle" class="em">停在高处 {s1["z_mm"]:.0f} mm · 开口宽度 {s1["w_mm"]:.1f} mm（两指张开）</text>',
        f'<circle cx="{r1x:.1f}" cy="{r1y:.1f}" r="5" fill="#8b6228" stroke="#ffffff" stroke-width="2"/>',
        f'<line x1="{r1x:.1f}" y1="{r1y + 6:.1f}" x2="{pw / 2:.1f}" y2="394" stroke="#8b6228" stroke-width="2" stroke-dasharray="5 4"/>',
        f'<rect x="116" y="394" width="284" height="36" rx="8" class="apill"/>',
        f'<text x="{pw / 2:.1f}" y="418" text-anchor="middle" class="amb">红色积木仍在传送带上移动</text>',
        # 右栏标注：夹爪停在 14 mm 低处，已夹住红色积木（开口宽度 33.3 mm）
        f'<circle cx="{j2x:.1f}" cy="{j2y:.1f}" r="5.5" fill="#166534" stroke="#ffffff" stroke-width="2"/>',
        f'<line x1="{j2x:.1f}" y1="{j2y - 6:.1f}" x2="{pw + gap + pw / 2:.1f}" y2="110" stroke="#166534" stroke-width="2" stroke-dasharray="5 4"/>',
        f'<rect x="{pw + gap + 24}" y="70" width="{pw - 48}" height="40" rx="8" class="gpill"/>',
        f'<text x="{pw + gap + pw / 2:.1f}" y="96" text-anchor="middle" class="ok">停在低处 {s2["z_mm"]:.0f} mm · 开口宽度 {s2["w_mm"]:.1f} mm（已夹住积木）</text>',
        "</svg>",
    ])
    composite_svg(comb, svg).save(out_path)
    return out_path


def _render_cancel_halt_timeline_svg(cancel_samples, out_path):
    """生成图 6：布局 3 中途取消时间轴 SVG（1.00 s 发取消 → 1.005 s 下层停 → 1.30 s 确认完全静止）。"""
    w, h = 880, 326
    p110 = cancel_samples["1.10"]["pos_mm"]
    p120 = cancel_samples["1.20"]["pos_mm"]
    p130 = cancel_samples["1.30"]["pos_mm"]

    # 分段比例：左侧 0.00->1.00 s（x=76..252），右侧放大 1.000->1.300 s（x=284..768），右侧留足文字边距
    x_run0, x_run1 = 76.0, 252.0
    x_z0, x_z1 = 284.0, 768.0
    x_100 = x_z0
    x_1005 = x_z0 + 48.0   # 放大首步 0.005 s，清晰分离两个时刻
    x_110 = x_z0 + 188.0
    x_120 = x_z0 + 336.0
    x_130 = x_z1

    y_bar = 160.0
    svg = "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}">',
        SVG_AUTHOR_METADATA,
        f"<style>.t{{font-family:{SVG_FONT_FAMILY};fill:#183c34}}"
        f".h{{font-size:16px;font-weight:700;fill:#183c34}}"
        f".s{{font-size:12.2px;fill:#496358}}"
        f".v{{font-size:13px;font-weight:700;fill:#183c34}}"
        f".amb{{font-size:12.5px;font-weight:700;fill:#8b6228}}"
        f".rej{{font-size:12.5px;font-weight:700;fill:#a83b2d}}</style>",
        f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
        f'<rect x="12" y="12" width="{w - 24}" height="{h - 24}" rx="14" fill="#f6f3e9"/>',
        '<text x="34" y="44" class="t h">布局 3 中途取消时间轴：从发出取消请求到确认机械臂静止</text>',
        '<text x="846" y="44" text-anchor="end" class="t s">右侧局部放大（1.00–1.30 s）</text>',
        # 背景卡片
        '<rect x="34" y="62" width="812" height="206" rx="10" fill="#ffffff" stroke="#d5dcd6" stroke-width="1.2"/>',
        # 运行期实心条（0.00 -> 1.00 s）
        f'<rect x="{x_run0:.1f}" y="{y_bar - 10:.1f}" width="{x_run1 - x_run0:.1f}" height="20" rx="5" fill="#183c34"/>',
        f'<text x="{0.5 * (x_run0 + x_run1):.1f}" y="{y_bar + 4.5:.1f}" text-anchor="middle" style="font-family:{SVG_FONT_FAMILY};font-size:12px;font-weight:700;fill:#ffffff">下层 50 Hz 追踪运行中</text>',
        # 局部放大过渡斜线
        f'<line x1="{x_run1 + 8:.1f}" y1="{y_bar - 12:.1f}" x2="{x_z0 - 12:.1f}" y2="{y_bar + 12:.1f}" stroke="#94a99a" stroke-width="1.6"/>',
        f'<line x1="{x_run1 + 16:.1f}" y1="{y_bar - 12:.1f}" x2="{x_z0 - 4:.1f}" y2="{y_bar + 12:.1f}" stroke="#94a99a" stroke-width="1.6"/>',
        # 1.00 -> 1.005 s 响应停止
        f'<rect x="{x_100:.1f}" y="{y_bar - 10:.1f}" width="{x_1005 - x_100:.1f}" height="20" fill="#d97706"/>',
        # 1.005 -> 1.30 s 保持姿态空心条（条内不放文字，防止采样圆点压字；说明放在条上方）
        f'<rect x="{x_1005:.1f}" y="{y_bar - 10:.1f}" width="{x_130 - x_1005:.1f}" height="20" rx="5" fill="#f6f3e9" stroke="#183c34" stroke-width="2"/>',
        f'<text x="{0.5 * (x_1005 + x_130):.1f}" y="{y_bar - 20:.1f}" text-anchor="middle" class="t s">下层已停止 · 机械臂保持姿态，外层循环每 0.10 s 采样确认静止</text>',
        # 0.00 s 启动
        f'<line x1="{x_run0:.1f}" y1="{y_bar - 18:.1f}" x2="{x_run0:.1f}" y2="{y_bar + 28:.1f}" stroke="#183c34" stroke-width="1.6"/>',
        f'<text x="{x_run0:.1f}" y="{y_bar + 46:.1f}" text-anchor="middle" class="t v">0.00 s</text>',
        f'<text x="{x_run0:.1f}" y="{y_bar + 65:.1f}" text-anchor="middle" class="t s">启动抓取</text>',
        # 1.00 s 取消请求（折线引线直连红色胶囊底边，零悬空）
        f'<polyline points="{x_100:.1f},{y_bar + 26:.1f} {x_100:.1f},118 {x_100 - 44:.1f},118 {x_100 - 44:.1f},106" fill="none" stroke="#a83b2d" stroke-width="2" stroke-dasharray="4 3"/>',
        f'<circle cx="{x_100:.1f}" cy="{y_bar:.1f}" r="5.5" fill="#a83b2d" stroke="#ffffff" stroke-width="1.8"/>',
        f'<rect x="{x_100 - 180:.1f}" y="76" width="174" height="30" rx="7" fill="#fef2f2" stroke="#a83b2d" stroke-width="1.4"/>',
        f'<text x="{x_100 - 93:.1f}" y="96" text-anchor="middle" class="t rej">1.00 s 收到取消请求</text>',
        f'<text x="{x_100 - 8:.1f}" y="{y_bar + 46:.1f}" text-anchor="middle" class="t rej">1.00 s</text>',
        # 1.005 s 下层停下（折线引线直连棕色胶囊底边，零悬空）
        f'<polyline points="{x_1005:.1f},{y_bar + 26:.1f} {x_1005:.1f},118 {x_1005 + 48:.1f},118 {x_1005 + 48:.1f},106" fill="none" stroke="#8b6228" stroke-width="2"/>',
        f'<circle cx="{x_1005:.1f}" cy="{y_bar:.1f}" r="5.5" fill="#8b6228" stroke="#ffffff" stroke-width="1.8"/>',
        f'<rect x="{x_1005 + 10:.1f}" y="76" width="232" height="30" rx="7" fill="#f2e7d2" stroke="#8b6228" stroke-width="1.4"/>',
        f'<text x="{x_1005 + 126:.1f}" y="96" text-anchor="middle" class="t amb">1.005 s 首次读到下层停止</text>',
        f'<text x="{x_1005 + 14:.1f}" y="{y_bar + 46:.1f}" text-anchor="middle" class="t amb">1.005 s</text>',
        # 1.10 s 采样 1
        f'<line x1="{x_110:.1f}" y1="{y_bar + 10:.1f}" x2="{x_110:.1f}" y2="{y_bar + 28:.1f}" stroke="#496358" stroke-width="1.6"/>',
        f'<circle cx="{x_110:.1f}" cy="{y_bar:.1f}" r="5" fill="#496358" stroke="#ffffff" stroke-width="1.8"/>',
        f'<text x="{x_110:.1f}" y="{y_bar + 46:.1f}" text-anchor="middle" class="t v">1.10 s</text>',
        f'<text x="{x_110:.1f}" y="{y_bar + 65:.1f}" text-anchor="middle" class="t s">采样 1：移动 0.2 mm</text>',
        f'<text x="{x_110:.1f}" y="{y_bar + 83:.1f}" text-anchor="middle" class="t s">({p110[0]:.1f}, {p110[1]:.1f}, {p110[2]:.1f})</text>',
        # 1.20 s 采样 2
        f'<line x1="{x_120:.1f}" y1="{y_bar + 10:.1f}" x2="{x_120:.1f}" y2="{y_bar + 28:.1f}" stroke="#496358" stroke-width="1.6"/>',
        f'<circle cx="{x_120:.1f}" cy="{y_bar:.1f}" r="5" fill="#496358" stroke="#ffffff" stroke-width="1.8"/>',
        f'<text x="{x_120:.1f}" y="{y_bar + 46:.1f}" text-anchor="middle" class="t v">1.20 s</text>',
        f'<text x="{x_120:.1f}" y="{y_bar + 65:.1f}" text-anchor="middle" class="t s">采样 2：变化 0.1 mm</text>',
        f'<text x="{x_120:.1f}" y="{y_bar + 83:.1f}" text-anchor="middle" class="t s">({p120[0]:.1f}, {p120[1]:.1f}, {p120[2]:.1f})</text>',
        # 1.30 s 采样 3 确认静止（胶囊在右上方留足边距）
        f'<line x1="{x_130:.1f}" y1="106" x2="{x_130:.1f}" y2="{y_bar + 28:.1f}" stroke="#183c34" stroke-width="2.2"/>',
        f'<circle cx="{x_130:.1f}" cy="{y_bar:.1f}" r="5.5" fill="#183c34" stroke="#ffffff" stroke-width="1.8"/>',
        f'<rect x="{x_130 - 166:.1f}" y="76" width="224" height="30" rx="7" fill="#e6f0e9" stroke="#183c34" stroke-width="1.6"/>',
        f'<text x="{x_130 - 54:.1f}" y="96" text-anchor="middle" class="t v">1.30 s 确认静止 · halted=true</text>',
        f'<text x="{x_130:.1f}" y="{y_bar + 46:.1f}" text-anchor="middle" class="t v">1.30 s</text>',
        f'<text x="{x_130:.1f}" y="{y_bar + 65:.1f}" text-anchor="middle" class="t v">与 1.20 s 完全一致</text>',
        f'<text x="{x_130:.1f}" y="{y_bar + 83:.1f}" text-anchor="middle" class="t s">({p130[0]:.1f}, {p130[1]:.1f}, {p130[2]:.1f})</text>',
        # 底部真机提醒栏
        '<text x="440" y="294" text-anchor="middle" class="t s">注：仿真坐标保留 0.1 mm 精度可直接判断是否相等，真机传感器带噪声需要改用允许小幅波动的判定阈值，软件停止不能替代硬件急停</text>',
        "</svg>",
    ])
    Path(out_path).write_text(svg.rstrip("\n"), encoding="utf-8")
    return Path(out_path)


def _capture_belt3_llm_video(record_path, out_path, width=760, height=460, sample_every=36):
    """生成视频 3：传送带布局 3 大模型完整回放单栏 MP4（顶栏大字实时物理动态字幕，不抢跑评分）。"""
    _ensure_experiments_on_path()
    from harness.decide import by_record, delayed
    from harness.record import Record
    from harness.state import State
    from harness.view import select
    from robots import so101
    from robots.so101 import lower as so101_lower, tools as so101_tools
    from tasks import belt, stack, stack_flow

    loop06 = _load_loop06()
    w = belt.World(3, belt.SPEED)
    rob = so101.connect(w)
    tools = so101_tools.tools(rob) + so101_lower.tools(rob)
    rules = so101_tools.rules(rob) + so101_lower.rules(rob)
    state = State(rob.now, belt.limits(belt.SPEED))
    decide = delayed(by_record(record_path), rob.wait, 1.0)
    w.model.geom("stand").rgba[3] = 0
    studio_lighting(w)
    w.model.vis.global_.offwidth = max(int(w.model.vis.global_.offwidth), width)
    w.model.vis.global_.offheight = max(int(w.model.vis.global_.offheight), height)

    cam, opt = make_camera(
        lookat=[0.168, -0.020, 0.056],
        distance=0.57, azimuth=134, elevation=-34,
    )

    frames = []
    cur = {"steps": 0, "grasp_held": False}

    with mujoco.Renderer(w.model, height, width) as renderer:
        def _status_pair():
            t = rob.now()
            rb, gb = w.block("red"), w.block("green")
            gw = rob.observe()["gripper_width"]
            stacked = gw > 0.055 and rb.z > 0.042 and math.dist([rb.x, rb.y], [gb.x, gb.y]) < 0.012
            holding = 0.028 < gw < 0.045 and rb.z > 0.040
            if t < 3.00:
                return f"布局 3 大模型回放 · 定位阶段  |  {t:5.2f} s", "定位红色与绿色积木，红色积木沿传送带持续移动"
            if rob.lower.action is not None:
                return f"布局 3 大模型回放 · 50 Hz 下层抓取  |  {t:5.2f} s", "大模型发出 grasp，50 Hz 下层持续追赶并准备抓取"
            if holding:
                return f"布局 3 大模型回放 · 搬运与放置  |  {t:5.2f} s", "下层已抓起红色积木，大模型指挥搬向绿色积木上方"
            if stacked and t >= 16.32:
                return f"布局 3 大模型回放 · 收回与确认  |  {t:5.2f} s", "收回机械臂并执行结束前确认（跳过录制时等待模型 17.70 s）"
            if stacked:
                return f"布局 3 大模型回放 · 松手与复查  |  {t:5.2f} s", "松开夹爪、抬起夹爪并用相机复查红色积木位置"
            return f"布局 3 大模型回放  |  {t:5.2f} s", "执行后续动作（保留 1.0 s 决策延迟）"

        def snap(header=None, sub=None, repeat=1, paused=False):
            renderer.update_scene(w.data, camera=cam, scene_option=opt)
            h_txt, s_txt = _status_pair() if header is None else (header, sub)
            frame = compose_single_frame(Image.fromarray(renderer.render()), h_txt, s_txt)
            if paused:
                frame = _add_pause_badge(frame)
            for _ in range(repeat):
                frames.append(frame)

        def after_step():
            cur["steps"] += 1
            t = rob.now()
            if not cur["grasp_held"] and t >= 5.84:
                cur["grasp_held"] = True
                snap(
                    "5.84 s 查回：下层以 condition 抓起（2.82 s）",
                    "已抬离传送带（高 62 mm、开口宽度 32.7 mm），交回大模型放置",
                    repeat=20,
                    paused=True,
                )
                return
            if cur["steps"] % sample_every == 0:
                snap()

        rob.after_step = after_step
        snap(
            "布局 3 大模型回放  |  0.00 s",
            "起始布局（跳过录制时等待模型 17.70 s，保留仿真内 1.0 s 决策延迟）",
            repeat=10,
        )
        with tempfile.TemporaryDirectory(prefix="so101-lab6-vid2-") as td:
            rec = Record(Path(td) / "rec.jsonl", rob.now, robot="so101", task="belt", seed=3, latency=1.0)
            loop06.run(
                stack.INSTRUCTION, tools, decide, rob.observe, rob.now, rec, rules=rules,
                max_turns=60, max_time=900.0, confirm=stack_flow.confirming(state),
                select=select, state=state, remember=so101_lower.remember,
                max_age=belt.MAX_AGE, halt=so101_lower.halt(rob),
            )
        snap(
            f"回放结束（{rob.now():.2f} s）· 确认通过且 halted=true",
            "结束前确认水平偏差 1.1 mm，下层已停下且机械臂已完全静止",
            repeat=26,
            paused=True,
        )
    return encode_mp4(frames, out_path, fps=14, crf=26)


def render_lab6_assets(*, out_dir=None, rec_belt1_single=None, rec_belt1_lower=None,
                       rec_belt3_limit=None, rec_belt3_llm=None, cancel_samples=None):
    """生成实验 6 全部 7 份视觉素材并返回 {键: 路径} 字典。"""
    out = Path(out_dir) if out_dir is not None else (RECORDINGS_DIR / "lab6")
    out.mkdir(parents=True, exist_ok=True)

    rec_llm = Path(rec_belt3_llm) if rec_belt3_llm is not None else (SIM_DIR / "06" / "recorded" / "belt-seed-3.jsonl")
    if cancel_samples is None:
        from labs.lab6 import _trace_cancel_belt3
        cancel_samples, _ = _trace_cancel_belt3()

    generated = {
        "layer_architecture": _render_layer_architecture_svg(out / "layer_architecture.svg"),
        "belt1_single_miss": _capture_belt1_single_miss_video(out / "belt1_single_miss.mp4"),
        "belt1_chase": _capture_belt1_chase_video(out / "belt1_chase.mp4"),
        "belt1_trajectory": _render_belt1_trajectory_svg(out / "belt1_trajectory.svg"),
        "limit_split_belt3": _render_limit_split_belt3_png(out / "limit_split_belt3.png"),
        "cancel_halt_timeline": _render_cancel_halt_timeline_svg(cancel_samples, out / "cancel_halt_timeline.svg"),
        "belt3_llm_replay": _capture_belt3_llm_video(rec_llm, out / "belt3_llm_replay.mp4"),
    }
    return generated
