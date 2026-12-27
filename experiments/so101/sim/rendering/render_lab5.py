"""SO-101 实验 5 专属视觉素材生成器（2 独立矢量 SVG + 2 棚拍/双视角静图 + 2 双栏 H.264 MP4）。"""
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
    project_3d,
    render_still,
    studio_lighting,
)


def _block_footprint_corners(x, y, yaw, half=0.016, z=0.002, prefix="fc"):
    """计算积木在给定中心与偏航角下的四角 3D 坐标，用于绘制同平面透视轮廓虚线框。"""
    c, s = math.cos(yaw), math.sin(yaw)
    pts = {}
    for idx, (dx, dy) in enumerate(((-half, -half), (half, -half), (half, half), (-half, half))):
        pts[f"{prefix}{idx}"] = (x + dx * c - dy * s, y + dx * s + dy * c, z)
    return pts


def _circle_points_3d(cx, cy, z, radius, n=48, prefix="c"):
    """生成同一水平 z 平面上的圆周 3D 采样点，供无视差投影绘制目标区、警戒环与容差圆。"""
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


def _render_memory_overview_svg(out_path):
    """生成图 1：三类记忆分工概念图 SVG（与理论第 5 章及实验 3–4 统一极简卡片风格）。"""
    w, h = 880, 276
    svg = "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}">',
        SVG_AUTHOR_METADATA,
        f"<style>.t{{font-family:{SVG_FONT_FAMILY};fill:#183c34}}"
        f".h{{font-size:17px;font-weight:700;fill:#183c34}}"
        f".sub{{font-size:13.5px;fill:#496358}}"
        f".tag{{font-size:13px;font-weight:700;fill:#496358}}"
        f".amb{{font-size:13px;font-weight:700;fill:#8b6228}}"
        f".rej{{font-size:12.5px;font-weight:700;fill:#a83b2d}}"
        f".bar{{font-size:13px;font-weight:700;fill:#183c34}}</style>",
        "<defs>"
        '<marker id="arr-ink" viewBox="0 0 12 12" refX="10" refY="6" markerWidth="6.5" markerHeight="6.5" orient="auto">'
        '<path d="M 2 2 L 10 6 L 2 10" fill="none" stroke="#183c34" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></marker>'
        '<marker id="arr-amb" viewBox="0 0 12 12" refX="10" refY="6" markerWidth="6.5" markerHeight="6.5" orient="auto">'
        '<path d="M 2 2 L 10 6 L 2 10" fill="none" stroke="#8b6228" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/></marker>'
        '<marker id="arr-sage" viewBox="0 0 12 12" refX="10" refY="6" markerWidth="6.5" markerHeight="6.5" orient="auto">'
        '<path d="M 2 2 L 10 6 L 2 10" fill="none" stroke="#496358" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></marker>'
        "</defs>",
        f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
        f'<rect x="12" y="12" width="{w - 24}" height="{h - 24}" rx="14" fill="#f6f3e9"/>',
        # 左侧：单回合短期记忆（与实验 4 图 1 同一比例与留白）
        '<rect x="28" y="28" width="552" height="220" rx="12" fill="#fcfaf4" stroke="#94a99a" stroke-width="1.5" stroke-dasharray="6 4"/>',
        '<text x="48" y="54" class="t tag">单回合内使用（短期记忆）</text>',
        # 卡片 1：状态（高对比主卡，精简为 2 行 + 1 短提示）
        '<rect x="48" y="72" width="234" height="104" rx="10" fill="#e6f0e9" stroke="#183c34" stroke-width="1.8"/>',
        '<text x="165" y="102" text-anchor="middle" class="t h">1. 状态</text>',
        '<text x="165" y="128" text-anchor="middle" class="t sub">当前积木位置与是否有效</text>',
        '<text x="165" y="156" text-anchor="middle" class="t rej">可能碰动就作废，被挡则保留</text>',
        # 卡片 2：历史（简洁白卡）
        '<rect x="326" y="72" width="234" height="104" rx="10" fill="#ffffff" stroke="#94a99a" stroke-width="1.6"/>',
        '<text x="443" y="102" text-anchor="middle" class="t h">2. 历史</text>',
        '<text x="443" y="128" text-anchor="middle" class="t sub">本回合做过的步骤与结果</text>',
        '<text x="443" y="156" text-anchor="middle" class="t amb">裁得太短会漏掉失败线索</text>',
        # 历史 → 状态更新箭头（呼应理论第 5 章 memory-kinds.svg）
        '<line x1="326" y1="124" x2="286" y2="124" stroke="#496358" stroke-width="1.9" marker-end="url(#arr-sage)"/>',
        '<text x="306" y="116" text-anchor="middle" class="t sub" style="font-size:12px">更新</text>',
        # 底部：简明去向胶囊（留足留白）
        '<rect x="48" y="196" width="512" height="34" rx="8" fill="#ffffff" stroke="#183c34" stroke-width="1.4"/>',
        '<text x="304" y="218" text-anchor="middle" class="t bar">代码直接读状态 · 大模型读“完整状态 + 最近历史 + 相关经验”</text>',
        '<line x1="165" y1="176" x2="165" y2="194" stroke="#183c34" stroke-width="1.8" marker-end="url(#arr-ink)"/>',
        '<line x1="443" y1="176" x2="443" y2="194" stroke="#496358" stroke-width="1.8" marker-end="url(#arr-sage)"/>',
        # 分隔线与跨回合流转箭头
        '<line x1="600" y1="26" x2="600" y2="250" stroke="#94a99a" stroke-width="1.5" stroke-dasharray="5 5"/>',
        '<line x1="580" y1="124" x2="622" y2="124" stroke="#8b6228" stroke-width="2.1" marker-end="url(#arr-amb)"/>',
        # 右侧：跨回合长期记忆（暖沙底色，与实验 4 统一）
        '<rect x="626" y="28" width="226" height="220" rx="12" fill="#f2e7d2" stroke="#8b6228" stroke-width="1.8"/>',
        '<text x="739" y="56" text-anchor="middle" class="t amb">跨回合留存（长期记忆）</text>',
        '<rect x="644" y="74" width="190" height="156" rx="10" fill="#ffffff" stroke="#c8ad7f" stroke-width="1.4"/>',
        '<text x="739" y="108" text-anchor="middle" class="t h">3. 经验</text>',
        '<text x="739" y="138" text-anchor="middle" class="t sub">带条件的做法与出处</text>',
        '<text x="739" y="164" text-anchor="middle" class="t sub">不记具体场景坐标</text>',
        '<text x="739" y="202" text-anchor="middle" class="t amb">须经人工审核后复用</text>',
        "</svg>",
    ])
    Path(out_path).write_text(svg.rstrip("\n"), encoding="utf-8")
    return Path(out_path)


def _render_caution_ring_594_png(rec_594_void, out_path):
    """生成图 2：种子 594 第 5 步下降结束（2.42 s）高斜俯视特写，同平面投影 20 mm 目标区与 75 mm 警戒环。"""
    _ensure_experiments_on_path()
    from harness.tool import call as tool_call
    from robots import so101
    from robots.so101.tools import tools as so101_tools
    from tasks import stack

    lines = [json.loads(t) for t in Path(rec_594_void).read_text(encoding="utf-8").splitlines() if t.strip()]
    w = stack.World(594)
    g0 = w.block("green")
    gx0, gy0, gyaw0 = g0.x, g0.y, g0.yaw
    r0 = w.block("red")
    rx0, ry0 = r0.x, r0.y

    rob = so101.connect(w)
    ts = so101_tools(rob)
    w.model.geom("stand").rgba[3] = 0
    for row in lines[1:]:
        if row.get("type") == "tool_call" and row.get("result", {}).get("accepted"):
            tool_call(ts, row["name"], row["arguments"])
            if row.get("id") == 5:
                break

    obs5 = rob.observe()
    px, py, _pz = obs5["gripper_position"]
    g5 = w.block("green")
    dist_old_mm = math.dist([px, py], [gx0, gy0]) * 1000.0
    push_mm = math.dist([gx0, gy0], [g5.x, g5.y]) * 1000.0

    # 高角度俯视：拉近机位扩大交叠区像素跨度，全部水平判据同投在桌垫平面 z=0.002
    w_img, h_img = 960, 560
    top_h, bot_h = 52, 48
    total_h = top_h + h_img + bot_h
    z_plane = 0.002

    cam, opt = make_camera(
        lookat=[(px + gx0) / 2.0 - 0.004, (py + gy0) / 2.0 + 0.004, 0.016],
        distance=0.31, azimuth=142, elevation=-64,
    )
    pts = {
        "grip_xy": (px, py, z_plane),
        "g_old": (gx0, gy0, z_plane),
        "g_now": (g5.x, g5.y, z_plane),
        "g_now_top": (g5.x, g5.y, g5.z + 0.016),
        "r_top": (rx0, ry0, 0.032),
        "ring_75_lbl": (px + 0.075 * math.cos(0.45), py + 0.075 * math.sin(0.45), z_plane),
        "ring_20_lbl": (px + 0.020 * math.cos(-0.6), py + 0.020 * math.sin(-0.6), z_plane),
    }
    pts.update(_block_footprint_corners(gx0, gy0, gyaw0, half=0.016, z=z_plane, prefix="go"))
    pts.update(_circle_points_3d(px, py, z_plane, 0.020, n=48, prefix="u"))
    pts.update(_circle_points_3d(px, py, z_plane, 0.075, n=64, prefix="n"))

    im, uv = render_still(w, cam, opt, width=w_img, height=h_img, supersample=2, points_3d=pts)

    canvas = Image.new("RGB", (w_img, total_h), (241, 245, 249))
    canvas.paste(im, (0, top_h))

    def _pt(key):
        x, y = uv[key]
        return x, y + top_h

    gpx, gpy = _pt("grip_xy")
    gox, goy = _pt("g_old")
    gnx, gny = _pt("g_now")

    u_pts = [(uv[f"u{i}"][0], uv[f"u{i}"][1] + top_h) for i in range(48)]
    n_pts = [(uv[f"n{i}"][0], uv[f"n{i}"][1] + top_h) for i in range(64)]
    go_corners = [(uv[f"go{i}"][0], uv[f"go{i}"][1] + top_h) for i in range(4)]
    go_poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in go_corners)
    u_poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in u_pts)
    n_poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in n_pts)

    # 按实际屏幕四角选最近锚点：蓝线直指蓝色虚线框下角，红线直指红箭头中段
    r20_anchor = min(u_pts, key=lambda p: (p[1] - 112) ** 2 + (p[0] - 740) ** 2)
    r75_anchor = min(n_pts, key=lambda p: (p[1] - 548) ** 2 + (p[0] - 730) ** 2)
    go_anchor = min(go_corners, key=lambda p: (p[1] - 548) ** 2 + (p[0] - 252) ** 2)
    mx_dist, my_dist = 0.5 * (gpx + gox), 0.5 * (gpy + goy)
    mx_push, my_push = 0.5 * (gox + gnx), 0.5 * (goy + gny)

    svg = "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w_img} {total_h}">',
        f"<style>.hd{{font-family:{SVG_FONT_FAMILY};font-size:19px;font-weight:700;fill:#1e293b}}"
        f".note{{font-family:{SVG_FONT_FAMILY};font-size:13.8px;font-weight:600;fill:#334155}}"
        f".amb{{font-family:{SVG_FONT_FAMILY};font-size:14px;font-weight:700;fill:#9a3412}}"
        f".blue{{font-family:{SVG_FONT_FAMILY};font-size:13.8px;font-weight:700;fill:#1d4ed8}}"
        f".btag{{font-family:{SVG_FONT_FAMILY};font-size:12.5px;font-weight:700;fill:#1d4ed8}}"
        f".em{{font-family:{SVG_FONT_FAMILY};font-size:14.2px;font-weight:700;fill:#991b1b}}"
        f".ok{{font-family:{SVG_FONT_FAMILY};font-size:14px;font-weight:700;fill:#166534}}"
        f".apill{{fill:#fff7ed;fill-opacity:0.96;stroke:#ea580c;stroke-width:1.6}}"
        f".bpill{{fill:#eff6ff;fill-opacity:0.96;stroke:#1d4ed8;stroke-width:1.5}}"
        f".rpill{{fill:#fef2f2;fill-opacity:0.96;stroke:#dc2626;stroke-width:1.6}}"
        f".gpill{{fill:#f0fdf4;fill-opacity:0.96;stroke:#166534;stroke-width:1.5}}</style>",
        "<defs>"
        '<marker id="barr" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6" markerHeight="6" orient="auto">'
        '<path d="M 0 1 L 8 5 L 0 9 z" fill="#1d4ed8"/></marker>'
        '<marker id="rarr" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">'
        '<path d="M 0 1 L 8 5 L 0 9 z" fill="#dc2626"/></marker>'
        "</defs>",
        f'<rect x="0" y="0" width="{w_img}" height="{top_h}" fill="#e2e8f0"/>',
        f'<text x="{w_img / 2:.1f}" y="33" text-anchor="middle" class="hd">种子 594 第 5 步下降结束（2.42 s）· 警戒环判定与积木位移</text>',
        f'<rect x="0" y="{top_h + h_img}" width="{w_img}" height="{bot_h}" fill="#f8fafc"/>',
        f'<line x1="0" y1="{top_h + h_img}" x2="{w_img}" y2="{top_h + h_img}" stroke="#cbd5e1" stroke-width="1.2"/>',
        f'<text x="{w_img / 2:.1f}" y="{top_h + h_img + 30}" text-anchor="middle" class="note">20 mm 内为正要抓取的目标积木，20–75 mm 警戒环内的绿色积木记录标为作废（void）</text>',
        # 图层 1：75 mm 警戒环（橙色）+ 20 mm 目标区（绿色）置于最底
        f'<polygon points="{n_poly}" fill="#ea580c" fill-opacity="0.10" stroke="#ffffff" stroke-width="4.6"/>',
        f'<polygon points="{n_poly}" fill="none" stroke="#ea580c" stroke-width="2.4"/>',
        f'<polygon points="{u_poly}" fill="#16a34a" fill-opacity="0.16" stroke="#ffffff" stroke-width="4.0"/>',
        f'<polygon points="{u_poly}" fill="none" stroke="#166534" stroke-width="2.2"/>',
        # 图层 2：绿色积木开局原位蓝色虚线框
        f'<polygon points="{go_poly}" fill="#eff6ff" fill-opacity="0.18" stroke="#ffffff" stroke-width="5.2" stroke-dasharray="7 4" stroke-linejoin="round"/>',
        f'<polygon points="{go_poly}" fill="none" stroke="#1d4ed8" stroke-width="2.6" stroke-dasharray="7 4" stroke-linejoin="round"/>',
        # 图层 3：71.9 mm 判定距离深蓝虚线（夹持点投影 → 绿色积木原中心）+ 中点数值胶囊
        f'<line x1="{gpx:.1f}" y1="{gpy:.1f}" x2="{gox:.1f}" y2="{goy:.1f}" stroke="#ffffff" stroke-width="5.0"/>',
        f'<line x1="{gpx:.1f}" y1="{gpy:.1f}" x2="{gox:.1f}" y2="{goy:.1f}" stroke="#1d4ed8" stroke-width="2.4" stroke-dasharray="6 4" marker-end="url(#barr)"/>',
        f'<rect x="{mx_dist - 34:.1f}" y="{my_dist + 8:.1f}" width="68" height="22" rx="6" class="bpill"/>',
        f'<text x="{mx_dist:.1f}" y="{my_dist + 23.5:.1f}" text-anchor="middle" class="btag">{dist_old_mm:.1f} mm</text>',
        # 图层 4：绿色积木被推离原位红箭头置顶（粗白描边防被橙环切断，缩小端点圆点）
        f'<line x1="{gox:.1f}" y1="{goy:.1f}" x2="{gnx:.1f}" y2="{gny:.1f}" stroke="#ffffff" stroke-width="6.2"/>',
        f'<line x1="{gox:.1f}" y1="{goy:.1f}" x2="{gnx:.1f}" y2="{gny:.1f}" stroke="#dc2626" stroke-width="3.0" marker-end="url(#rarr)"/>',
        f'<circle cx="{gpx:.1f}" cy="{gpy:.1f}" r="4.5" fill="#166534" stroke="#ffffff" stroke-width="1.8"/>',
        f'<circle cx="{gox:.1f}" cy="{goy:.1f}" r="4.2" fill="#1d4ed8" stroke="#ffffff" stroke-width="1.8"/>',
        f'<circle cx="{gnx:.1f}" cy="{gny:.1f}" r="4.2" fill="#dc2626" stroke="#ffffff" stroke-width="1.8"/>',
        # 四角标注胶囊（短直放射状引线，零交叉）
        # 左上：引线直指红位移箭头中段
        f'<line x1="{mx_push:.1f}" y1="{my_push - 4:.1f}" x2="206" y2="112" stroke="#dc2626" stroke-width="2" stroke-dasharray="5 4"/>',
        '<rect x="24" y="72" width="364" height="40" rx="8" class="rpill"/>',
        f'<text x="206" y="98" text-anchor="middle" class="em">绿色积木已被夹指推离原位 {push_mm:.1f} mm</text>',
        # 右上：20 mm 目标区
        f'<line x1="{r20_anchor[0]:.1f}" y1="{r20_anchor[1]:.1f}" x2="778" y2="112" stroke="#166534" stroke-width="2" stroke-dasharray="5 4"/>',
        '<rect x="618" y="72" width="318" height="40" rx="8" class="gpill"/>',
        '<text x="777" y="98" text-anchor="middle" class="ok">20 mm 目标区：红色积木不作废</text>',
        # 左下：引线直指蓝色虚线框角点
        f'<line x1="{go_anchor[0]:.1f}" y1="{go_anchor[1]:.1f}" x2="232" y2="548" stroke="#1d4ed8" stroke-width="2" stroke-dasharray="5 4"/>',
        '<rect x="24" y="548" width="416" height="40" rx="8" class="bpill"/>',
        f'<text x="232" y="574" text-anchor="middle" class="blue">蓝色虚线框：绿色积木原位（距夹持点 {dist_old_mm:.1f} mm）</text>',
        # 右下：75 mm 警戒环外缘
        f'<line x1="{r75_anchor[0]:.1f}" y1="{r75_anchor[1]:.1f}" x2="742" y2="548" stroke="#ea580c" stroke-width="2" stroke-dasharray="5 4"/>',
        '<rect x="548" y="548" width="388" height="40" rx="8" class="apill"/>',
        '<text x="742" y="574" text-anchor="middle" class="amb">75 mm 警戒环外缘（夹爪低于 40 mm 触发）</text>',
        "</svg>",
    ])
    composite_svg(canvas, svg).save(out_path)
    return out_path


def _capture_compare_594_video(rec_never, rec_void, out_path, width=440, height=340, sample_every=28):
    """生成图 3：种子 594 零重试双栏对比回放 MP4（顶栏大字 + 实时物理状态动态字幕 + 定格测距）。"""
    _ensure_experiments_on_path()
    from harness.tool import call as tool_call
    from robots import so101
    from robots.so101.tools import tools as so101_tools
    from tasks import stack

    lines_n = [json.loads(t) for t in Path(rec_never).read_text(encoding="utf-8").splitlines() if t.strip()]
    lines_v = [json.loads(t) for t in Path(rec_void).read_text(encoding="utf-8").splitlines() if t.strip()]

    def _run_stream(lines, is_void):
        w = stack.World(594)
        g0 = w.block("green")
        gx0, gy0, gyaw0 = g0.x, g0.y, g0.yaw
        rob = so101.connect(w)
        ts = so101_tools(rob)
        w.model.geom("stand").rgba[3] = 0
        studio_lighting(w)
        w.model.vis.global_.offwidth = max(int(w.model.vis.global_.offwidth), width)
        w.model.vis.global_.offheight = max(int(w.model.vis.global_.offheight), height)
        r0 = w.block("red")
        cam, opt = make_camera(
            lookat=[(r0.x + gx0) / 2.0 - 0.004, (r0.y + gy0) / 2.0, 0.036],
            distance=0.42, azimuth=138, elevation=-38,
        )
        segs = {"pre": [], "post": []}
        cur = {"seg": "pre", "steps": 0}
        annot = {}

        with mujoco.Renderer(w.model, height, width) as renderer:
            def _phys_state():
                rb, gb = w.block("red"), w.block("green")
                gw = rob.observe()["gripper_width"]
                stacked = gw > 0.055 and rb.z > 0.042 and math.dist([rb.x, rb.y], [gb.x, gb.y]) < 0.012
                dropped = cur["seg"] == "post" and gw > 0.055 and rb.z < 0.022 and math.dist([rb.x, rb.y], [r0.x, r0.y]) > 0.020
                return stacked, dropped

            def snap(force=False):
                if force or cur["steps"] % sample_every == 0:
                    renderer.update_scene(w.data, camera=cam, scene_option=opt)
                    stacked, dropped = _phys_state()
                    segs[cur["seg"]].append((round(rob.now(), 2), Image.fromarray(renderer.render()), stacked, dropped))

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
                if cid >= 8:
                    cur["seg"] = "post"
                cur["steps"] = 0
                tool_call(ts, row["name"], row["arguments"])
                if cid in (5, 7, 8, 10, 11, 15) or (not is_void and cid in (9, 10)):
                    snap(True)
            snap(True)
            if not is_void:
                renderer.update_scene(w.data, camera=cam, scene_option=opt)
                gb = w.block("green")
                z_p = 0.002
                annot["g_old"] = project_3d(renderer, (gx0, gy0, z_p), width, height)
                annot["g_now"] = project_3d(renderer, (gb.x, gb.y, z_p), width, height)
                fc = _block_footprint_corners(gx0, gy0, gyaw0, half=0.016, z=z_p)
                annot["poly"] = [project_3d(renderer, fc[f"fc{i}"], width, height) for i in range(4)]
        return segs, annot

    left_s, left_annot = _run_stream(lines_n, is_void=False)
    right_s, _ = _run_stream(lines_v, is_void=True)

    left_lbl = "不重测（never）"
    right_lbl = "作废后重测（void）"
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
        left_s["pre"][0][1], right_s["pre"][0][1],
        "起始布局（0.00 s）：红色与绿色积木相距 71.9 mm",
        repeat=10,
    )
    # 2. 前 7 步同步抓取（第 5 步下降碰开绿色积木 17.4 mm 并标作废）
    n_pre = min(30, len(left_s["pre"]), len(right_s["pre"]))
    for (lt, lim, _, _), (_rt, rim, _, _) in zip(_resample(left_s["pre"], n_pre), _resample(right_s["pre"], n_pre)):
        if lt < 2.40:
            st = f"抓取阶段（{lt:4.2f} s）：定位积木、张开夹爪并移到红色积木上方"
        else:
            st = f"抓取阶段（{lt:4.2f} s）：下降到抓取高度、闭合夹爪并抬起（绿色积木已标作废）"
        add_pair(lim, rim, st, repeat=1)

    add_pair(
        left_s["pre"][-1][1], right_s["pre"][-1][1],
        "第 8 步分叉（3.75 s）：左栏沿用旧坐标，右栏见作废先重定位绿色积木",
        repeat=22,
        paused=True,
    )

    # 3. 第 8 步以后按实时物理状态动态切换字幕
    n_post = 44
    l_post = _resample(left_s["post"], n_post)
    r_post = _resample(right_s["post"], n_post)
    for (lt, lim, _, l_drop), (rt, rim, r_stack, _) in zip(l_post, r_post):
        if l_drop and r_stack:
            st = f"放置阶段（左 {lt:4.2f} s / 右 {rt:4.2f} s）：左栏已松手落空，右栏已完成叠放并收回"
        elif l_drop:
            st = f"放置阶段（左 {lt:4.2f} s / 右 {rt:4.2f} s）：左栏已在旧坐标处松手落空，右栏按新坐标放置"
        elif r_stack:
            st = f"放置阶段（左 {lt:4.2f} s / 右 {rt:4.2f} s）：左栏沿用旧坐标放置，右栏已叠好"
        else:
            st = f"放置阶段（左 {lt:4.2f} s / 右 {rt:4.2f} s）：左栏移向旧坐标，右栏按新坐标搬运"
        add_pair(lim, rim, st, repeat=1)

    # 4. 结束定格帧：仅在左栏突出白底蓝色虚线原位框（避免极小红箭叠在红积木上），并用胶囊写清含义
    left_end = left_s["post"][-1][1]
    if all(left_annot.get("poly", [])):
        poly_pts = left_annot["poly"]
        poly = " ".join(f"{p[0]:.1f},{p[1]:.1f}" for p in poly_pts)
        top_anchor = min(poly_pts, key=lambda p: p[1])
        end_svg = "\n".join([
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}">',
            f"<style>.lbl{{font-family:{SVG_FONT_FAMILY};font-size:13.5px;font-weight:700;fill:#1e3a8a}}"
            f".bpill{{fill:#eff6ff;fill-opacity:0.96;stroke:#1d4ed8;stroke-width:1.6}}</style>",
            f'<polygon points="{poly}" fill="#eff6ff" fill-opacity="0.16" stroke="#ffffff" stroke-width="5.6" stroke-dasharray="6 4" stroke-linejoin="round"/>',
            f'<polygon points="{poly}" fill="none" stroke="#1d4ed8" stroke-width="2.8" stroke-dasharray="6 4" stroke-linejoin="round"/>',
            f'<line x1="{top_anchor[0]:.1f}" y1="{top_anchor[1] - 2:.1f}" x2="220" y2="48" stroke="#1d4ed8" stroke-width="2" stroke-dasharray="4 4"/>',
            '<rect x="32" y="14" width="376" height="34" rx="8" class="bpill"/>',
            '<text x="220" y="36" text-anchor="middle" class="lbl">蓝色虚线框为绿色积木原位，偏出 17.5 mm 落空</text>',
            "</svg>",
        ])
        left_end = composite_svg(left_end, end_svg)

    add_pair(
        left_end, right_s["post"][-1][1],
        "回放结束：左栏沿用旧坐标松手落空（偏 17.5 mm），右栏一次叠好",
        repeat=24,
        paused=True,
    )
    return encode_mp4(composed, out_path, fps=14, crf=26)


def _render_confirm_seed3_png(rec_seed3, out_path):
    """生成图 4：种子 3 结束画面（10.33 s）前视视角 vs 上方俯视同平面 13 mm 容差圆核对图。"""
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

    lines = [json.loads(t) for t in Path(rec_seed3).read_text(encoding="utf-8").splitlines() if t.strip()]
    w = stack.World(3)
    g_init = w.block("green")
    gx0, gy0, gyaw0 = g_init.x, g_init.y, g_init.yaw
    rob = so101.connect(w)
    ts = so101_tools(rob)
    w.model.geom("stand").rgba[3] = 0
    for row in lines[1:]:
        if row.get("type") == "tool_call" and row.get("result", {}).get("accepted") and "within" not in row:
            tool_call(ts, row["name"], row["arguments"])

    red = w.block("red")
    off_old_mm = math.dist([red.x, red.y], [gx0, gy0]) * 1000.0

    # 左栏：沿前视相机方向拉近（无顶部黑边，保留真实前视遮挡角度）
    look_side = np.array([red.x, red.y - 0.006, 0.032])
    eye_front = np.array(stack.CAMERA, dtype=float)
    eye_side = look_side + 0.56 * (eye_front - look_side)
    cam_side, opt_side = _camera_from_eye_to_lookat(tuple(eye_side), tuple(look_side))
    im_side, uv_side = render_still(
        w, cam_side, opt_side, width=pw, height=ph, supersample=2,
        points_3d={"red_top": (red.x, red.y, red.z + 0.016)},
    )

    # 右栏：上方俯视，绿色积木 10.3 s 前旧轮廓、13 mm 允许偏差圆与 18.3 mm 偏移箭头同投在 z=32.5 mm 平面，零视差
    cam_top, opt_top = make_camera(
        lookat=[0.194, -0.032, 0.030],
        distance=0.23, azimuth=180, elevation=-78,
    )
    z_plane = 0.0325
    pts_top = {
        "red_c": (red.x, red.y, z_plane),
        "green_old_c": (gx0, gy0, z_plane),
    }
    pts_top.update(_block_footprint_corners(gx0, gy0, gyaw0, half=0.016, z=z_plane, prefix="go"))
    pts_top.update(_circle_points_3d(gx0, gy0, z_plane, 0.013, n=48, prefix="tol"))
    im_top, uv_top = render_still(w, cam_top, opt_top, width=pw, height=ph, supersample=2, points_3d=pts_top)

    comb = Image.new("RGB", (total_w, total_h), (241, 245, 249))
    comb.paste(im_side, (0, top_h))
    comb.paste(im_top, (pw + gap, top_h))

    rsx, rsy = uv_side["red_top"][0], uv_side["red_top"][1] + top_h
    rtx, rty = uv_top["red_c"][0] + pw + gap, uv_top["red_c"][1] + top_h
    gtx, gty = uv_top["green_old_c"][0] + pw + gap, uv_top["green_old_c"][1] + top_h

    g_poly = " ".join(f"{uv_top[f'go{i}'][0] + pw + gap:.1f},{uv_top[f'go{i}'][1] + top_h:.1f}" for i in range(4))
    tol_poly = " ".join(f"{uv_top[f'tol{i}'][0] + pw + gap:.1f},{uv_top[f'tol{i}'][1] + top_h:.1f}" for i in range(48))

    svg = "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total_w} {total_h}">',
        f"<style>.hd{{font-family:{SVG_FONT_FAMILY};font-size:18px;font-weight:700;fill:#1e293b}}"
        f".em{{font-family:{SVG_FONT_FAMILY};font-size:14.5px;font-weight:700;fill:#991b1b}}"
        f".ok{{font-family:{SVG_FONT_FAMILY};font-size:14px;font-weight:700;fill:#166534}}"
        f".amb{{font-family:{SVG_FONT_FAMILY};font-size:14px;font-weight:700;fill:#8b6228}}"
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
        f'<text x="{pw / 2:.1f}" y="33" text-anchor="middle" class="hd">前视视角（10.33 s）· 高度 {red.z * 1000:.1f} mm，绿色积木顶面被挡</text>',
        f'<text x="{pw + gap + pw / 2:.1f}" y="33" text-anchor="middle" class="hd">上方俯视 · 借 10.3 s 前旧坐标查出偏差</text>',
        f'<rect x="0" y="{top_h + ph}" width="{pw}" height="{bot_h}" fill="#f8fafc"/>',
        f'<rect x="{pw + gap}" y="{top_h + ph}" width="{pw}" height="{bot_h}" fill="#f8fafc"/>',
        f'<line x1="0" y1="{top_h + ph}" x2="{pw}" y2="{top_h + ph}" stroke="#cbd5e1" stroke-width="1.2"/>',
        f'<line x1="{pw + gap}" y1="{top_h + ph}" x2="{total_w}" y2="{top_h + ph}" stroke="#cbd5e1" stroke-width="1.2"/>',
        f'<text x="{pw / 2:.1f}" y="{top_h + ph + 30}" text-anchor="middle" class="note">无旧坐标时：高度达标且绿色积木不可见 → 误判放行</text>',
        f'<text x="{pw + gap + pw / 2:.1f}" y="{top_h + ph + 30}" text-anchor="middle" class="note">结合状态里的旧坐标：水平偏差 {off_old_mm:.1f} mm &gt; 13 mm → 驳回完成请求</text>',
        # 左栏标注
        f'<circle cx="{rsx:.1f}" cy="{rsy:.1f}" r="6" fill="#8b6228" stroke="#ffffff" stroke-width="2.2"/>',
        f'<line x1="{rsx:.1f}" y1="{rsy - 6:.1f}" x2="{pw / 2:.1f}" y2="112" stroke="#8b6228" stroke-width="2" stroke-dasharray="5 4"/>',
        f'<rect x="24" y="72" width="{pw - 48}" height="40" rx="8" class="apill"/>',
        f'<text x="{pw / 2:.1f}" y="98" text-anchor="middle" class="amb">中心高 {red.z * 1000:.1f} mm，绿色积木顶面大半被挡住、定位不可见</text>',
        # 右栏同平面投影：旧轮廓深绿虚线框 + 13 mm 容差圆（实线填充）+ 18.3 mm 红色箭头
        f'<polygon points="{g_poly}" fill="none" stroke="#ffffff" stroke-width="5" stroke-dasharray="7 4" stroke-linejoin="round"/>',
        f'<polygon points="{g_poly}" fill="none" stroke="#166534" stroke-width="2.6" stroke-dasharray="7 4" stroke-linejoin="round"/>',
        f'<polygon points="{tol_poly}" fill="#10b981" fill-opacity="0.22" stroke="#ffffff" stroke-width="4.4"/>',
        f'<polygon points="{tol_poly}" fill="none" stroke="#10b981" stroke-width="2.4"/>',
        f'<line x1="{gtx:.1f}" y1="{gty:.1f}" x2="{rtx:.1f}" y2="{rty:.1f}" stroke="#ffffff" stroke-width="5.6"/>',
        f'<line x1="{gtx:.1f}" y1="{gty:.1f}" x2="{rtx:.1f}" y2="{rty:.1f}" stroke="#dc2626" stroke-width="2.8" marker-end="url(#rarr)"/>',
        f'<circle cx="{gtx:.1f}" cy="{gty:.1f}" r="5" fill="#166534" stroke="#ffffff" stroke-width="2"/>',
        f'<circle cx="{rtx:.1f}" cy="{rty:.1f}" r="5" fill="#dc2626" stroke="#ffffff" stroke-width="2"/>',
        f'<line x1="{0.5 * (gtx + rtx):.1f}" y1="{0.5 * (gty + rty):.1f}" x2="{pw + gap + pw / 2:.1f}" y2="108" stroke="#dc2626" stroke-width="2" stroke-dasharray="5 4"/>',
        f'<rect x="{pw + gap + 32}" y="70" width="{pw - 64}" height="38" rx="8" class="rpill"/>',
        f'<text x="{pw + gap + pw / 2:.1f}" y="95" text-anchor="middle" class="em">相对旧坐标偏出 {off_old_mm:.1f} mm（超出 13 mm 允许范围）</text>',
        f'<line x1="{gtx:.1f}" y1="{gty + 36:.1f}" x2="{pw + gap + pw / 2:.1f}" y2="394" stroke="#166534" stroke-width="2" stroke-dasharray="4 4"/>',
        f'<rect x="{pw + gap + 20}" y="394" width="{pw - 40}" height="40" rx="8" class="gpill"/>',
        f'<text x="{pw + gap + pw / 2:.1f}" y="420" text-anchor="middle" class="ok">深绿虚线框为 10.3 s 前记录位置，实线圆为 13 mm 允许范围</text>',
        "</svg>",
    ])
    composite_svg(comb, svg).save(out_path)
    return out_path


def _render_input_window_svg(counts, out_path):
    """生成图 5：种子 4 纯文本输入字符数与第 21 轮可见步骤对照图（与实验 3 统一色调）。"""
    c21_3 = counts["turn21_recent3"]
    c21_12 = counts["turn21_recent12"]
    c60_3 = counts["turn60_recent3"]
    c60_12 = counts["turn60_recent12"]
    c60_all = counts["turn60_all"]
    max_c = max(c60_all, 1)

    w, h = 880, 344
    x0 = 224.0
    bar_max = 456.0
    val_x = x0 + bar_max + 18.0

    def bw(val):
        return bar_max * (val / max_c)

    step_w = bar_max / 20.0
    x_step11 = x0 + (11 - 0.5) * step_w
    x_step20 = x0 + (20 - 0.5) * step_w
    x_r3_start = x0 + 17 * step_w
    w_r3 = 3 * step_w
    x_r12_start = x0 + 8 * step_w
    w_r12 = 12 * step_w

    svg = "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}">',
        SVG_AUTHOR_METADATA,
        f"<style>.t{{font-family:{SVG_FONT_FAMILY};fill:#183c34}}"
        f".h{{font-size:16px;font-weight:700;fill:#183c34}}"
        f".s{{font-size:13.5px;fill:#496358}}"
        f".v{{font-size:14px;font-weight:700;fill:#183c34}}"
        f".amb{{font-size:13.5px;font-weight:700;fill:#8b6228}}"
        f".rej{{font-size:12.5px;font-weight:700;fill:#a83b2d}}</style>",
        f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
        f'<rect x="12" y="12" width="{w - 24}" height="{h - 24}" rx="14" fill="#f6f3e9"/>',
        # 上半标题（与实验 3 图 3 同风格）
        '<text x="34" y="46" class="t h">种子 4 发给大模型的纯文本字符数（按不同历史长度）</text>',
        # 柱状图（网格线位于柱体后方，柱尾数字落在网格外右侧留白列）
        f'<line x1="{x0:.0f}" y1="64" x2="{x0:.0f}" y2="196" stroke="#94a99a" stroke-width="1.4"/>',
        f'<line x1="{x0 + bar_max * 0.25:.1f}" y1="64" x2="{x0 + bar_max * 0.25:.1f}" y2="196" stroke="#d1d8d0" stroke-width="1" stroke-dasharray="3 3"/>',
        f'<line x1="{x0 + bar_max * 0.50:.1f}" y1="64" x2="{x0 + bar_max * 0.50:.1f}" y2="196" stroke="#d1d8d0" stroke-width="1" stroke-dasharray="3 3"/>',
        f'<line x1="{x0 + bar_max * 0.75:.1f}" y1="64" x2="{x0 + bar_max * 0.75:.1f}" y2="196" stroke="#d1d8d0" stroke-width="1" stroke-dasharray="3 3"/>',
        f'<line x1="{x0 + bar_max:.1f}" y1="64" x2="{x0 + bar_max:.1f}" y2="196" stroke="#d1d8d0" stroke-width="1" stroke-dasharray="3 3"/>',
        # 行 1：第 21 轮 最近 3 步
        f'<text x="{x0 - 12:.0f}" y="87" text-anchor="end" class="t s">第 21 轮 · 最近 3 步</text>',
        f'<rect x="{x0:.1f}" y="70" width="{bw(c21_3):.1f}" height="24" rx="6" fill="#d8b47c" stroke="#8b6228" stroke-width="1.2"/>',
        f'<text x="{val_x:.0f}" y="87" class="t amb">{c21_3} 字符</text>',
        # 行 2：第 21 轮 最近 12 步
        f'<text x="{x0 - 12:.0f}" y="120" text-anchor="end" class="t s">第 21 轮 · 最近 12 步</text>',
        f'<rect x="{x0:.1f}" y="103" width="{bw(c21_12):.1f}" height="24" rx="6" fill="#183c34"/>',
        f'<text x="{val_x:.0f}" y="120" class="t v">{c21_12} 字符</text>',
        # 行 3：第 60 轮 最近 12 步
        f'<text x="{x0 - 12:.0f}" y="153" text-anchor="end" class="t s">第 60 轮 · 最近 12 步</text>',
        f'<rect x="{x0:.1f}" y="136" width="{bw(c60_12):.1f}" height="24" rx="6" fill="#183c34"/>',
        f'<text x="{val_x:.0f}" y="153" class="t v">{c60_12} 字符</text>',
        # 行 4：第 60 轮 最近 3 步 / 全部历史
        f'<text x="{x0 - 12:.0f}" y="186" text-anchor="end" class="t s">第 60 轮 · 3 步 / 全部</text>',
        f'<rect x="{x0:.1f}" y="169" width="{bw(c60_all):.1f}" height="24" rx="6" fill="#e5e1d5" stroke="#94a99a" stroke-width="1"/>',
        f'<rect x="{x0:.1f}" y="169" width="{bw(c60_3):.1f}" height="24" rx="6" fill="#d8b47c" stroke="#8b6228" stroke-width="1.2"/>',
        f'<text x="{val_x:.0f}" y="186" class="t v">{c60_3} / {c60_all} 字符</text>',
        # 中间分隔
        '<line x1="34" y1="214" x2="846" y2="214" stroke="#d9d5c8" stroke-width="1.2"/>',
        # 下半：第 21 轮可见步骤
        '<text x="34" y="240" class="t h">第 21 轮可见的历史步骤（第 11 步首次落空，第 20 步再次落空）</text>',
        f'<text x="{x_step11:.1f}" y="260" text-anchor="middle" class="t rej">第 11 步</text>',
        f'<text x="{x_step20:.1f}" y="260" text-anchor="middle" class="t v" style="font-size:12.5px">第 20 步</text>',
        # 轨道 1：最近 3 步
        f'<text x="{x0 - 12:.0f}" y="285" text-anchor="end" class="t s">最近 3 步（第 18–20 步）</text>',
        f'<rect x="{x0:.1f}" y="269" width="{bar_max:.1f}" height="22" rx="6" fill="#ffffff" stroke="#c8b38f" stroke-width="1.2"/>',
        f'<rect x="{x_r3_start:.1f}" y="269" width="{w_r3:.1f}" height="22" rx="6" fill="#d8b47c" stroke="#8b6228" stroke-width="1.2"/>',
        f'<text x="{val_x:.0f}" y="285" class="t amb">看不到第 11 步</text>',
        # 轨道 2：最近 12 步
        f'<text x="{x0 - 12:.0f}" y="317" text-anchor="end" class="t s">最近 12 步（第 9–20 步）</text>',
        f'<rect x="{x0:.1f}" y="301" width="{bar_max:.1f}" height="22" rx="6" fill="#ffffff" stroke="#94a99a" stroke-width="1.2"/>',
        f'<rect x="{x_r12_start:.1f}" y="301" width="{w_r12:.1f}" height="22" rx="6" fill="#183c34"/>',
        f'<text x="{val_x:.0f}" y="317" class="t v">同时看到第 11 与 20 步</text>',
        # 第 11 步与第 20 步竖虚线（绘于轨道之后）
        f'<line x1="{x_step11:.1f}" y1="264" x2="{x_step11:.1f}" y2="326" stroke="#a83b2d" stroke-width="2" stroke-dasharray="4 3"/>',
        f'<line x1="{x_step20:.1f}" y1="264" x2="{x_step20:.1f}" y2="326" stroke="#183c34" stroke-width="1.6" stroke-dasharray="4 3"/>',
        f'<circle cx="{x_step11:.1f}" cy="280" r="5" fill="#a83b2d" stroke="#ffffff" stroke-width="1.6"/>',
        f'<circle cx="{x_step11:.1f}" cy="312" r="5" fill="#a83b2d" stroke="#ffffff" stroke-width="1.6"/>',
        f'<circle cx="{x_step20:.1f}" cy="280" r="4.6" fill="#183c34" stroke="#ffffff" stroke-width="1.6"/>',
        f'<circle cx="{x_step20:.1f}" cy="312" r="4.6" fill="#183c34" stroke="#ffffff" stroke-width="1.6"/>',
        "</svg>",
    ])
    Path(out_path).write_text(svg.rstrip("\n"), encoding="utf-8")
    return Path(out_path)


def _capture_carry_seed4_video(rec_plain, rec_exp, out_path, width=440, height=340, sample_every=36):
    """生成图 6：种子 4 无经验（前 19 步）vs 带审核经验（全程 18 步）双栏动作回放 MP4。"""
    _ensure_experiments_on_path()
    from harness.tool import call as tool_call
    from robots import so101
    from robots.so101.tools import tools as so101_tools
    from tasks import stack

    lines_p = [json.loads(t) for t in Path(rec_plain).read_text(encoding="utf-8").splitlines() if t.strip()]
    lines_e = [json.loads(t) for t in Path(rec_exp).read_text(encoding="utf-8").splitlines() if t.strip()]

    def _run_stream(lines, max_call_id=None, record_annot=False):
        w = stack.World(4)
        g0 = w.block("green")
        gx0, gy0, gyaw0 = g0.x, g0.y, g0.yaw
        r0 = w.block("red")
        rob = so101.connect(w)
        ts = so101_tools(rob)
        w.model.geom("stand").rgba[3] = 0
        studio_lighting(w)
        w.model.vis.global_.offwidth = max(int(w.model.vis.global_.offwidth), width)
        w.model.vis.global_.offheight = max(int(w.model.vis.global_.offheight), height)
        cam, opt = make_camera(
            lookat=[(r0.x + gx0) / 2.0 + 0.004, (r0.y + gy0) / 2.0 + 0.012, 0.040],
            distance=0.45, azimuth=148, elevation=-34,
        )
        segs = {"pick": [], "after": []}
        cur = {"seg": "pick", "steps": 0}
        annot = {}

        with mujoco.Renderer(w.model, height, width) as renderer:
            def _phys():
                rb, gb = w.block("red"), w.block("green")
                gw = rob.observe()["gripper_width"]
                g_disp = math.dist([gx0, gy0], [gb.x, gb.y]) * 1000.0
                stacked = gw > 0.055 and rb.z > 0.042 and math.dist([rb.x, rb.y], [gb.x, gb.y]) < 0.012
                retracted = stacked and rob.now() >= 10.75
                return g_disp, stacked, retracted

            def snap(force=False):
                if force or cur["steps"] % sample_every == 0:
                    renderer.update_scene(w.data, camera=cam, scene_option=opt)
                    g_disp, stacked, retracted = _phys()
                    segs[cur["seg"]].append((round(rob.now(), 2), Image.fromarray(renderer.render()), g_disp, stacked, retracted))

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
                if max_call_id is not None and cid > max_call_id:
                    break
                if cid >= 7:
                    cur["seg"] = "after"
                cur["steps"] = 0
                tool_call(ts, row["name"], row["arguments"])
                if cid in (6, 7, 8, 10, 15, 19):
                    snap(True)
            snap(True)
            if record_annot:
                renderer.update_scene(w.data, camera=cam, scene_option=opt)
                gb = w.block("green")
                z_p = 0.002
                annot["g_old"] = project_3d(renderer, (gx0, gy0, z_p), width, height)
                annot["g_now"] = project_3d(renderer, (gb.x, gb.y, z_p), width, height)
                fc = _block_footprint_corners(gx0, gy0, gyaw0, half=0.016, z=z_p)
                annot["poly"] = [project_3d(renderer, fc[f"fc{i}"], width, height) for i in range(4)]
        return segs, annot

    left_s, left_annot = _run_stream(lines_p, max_call_id=19, record_annot=True)
    right_s, _ = _run_stream(lines_e, max_call_id=None, record_annot=False)

    left_lbl = "无经验（前 19 次）"
    right_lbl = "经审核的经验（18 次）"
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
        left_s["pick"][0][1], right_s["pick"][0][1],
        "起始布局（0.00 s，离线跳过等待模型回复的时间）：两侧同步开始抓取红色积木",
        repeat=10,
    )
    # 2. 抓取阶段（0.00 s → 3.77 s）
    n_pick = min(22, len(left_s["pick"]), len(right_s["pick"]))
    for (lt, lim, _, _, _), (_rt, rim, _, _, _) in zip(_resample(left_s["pick"], n_pick), _resample(right_s["pick"], n_pick)):
        add_pair(lim, rim, f"抓取阶段（{lt:4.2f} s）：定位积木、下降到抓取高度并闭合夹爪", repeat=1)

    add_pair(
        left_s["pick"][-1][1], right_s["pick"][-1][1],
        "第 6 步夹住后（3.77 s）分叉：左栏斜着搬运，右栏先竖直抬高",
        repeat=22,
        paused=True,
    )

    # 3. 搬运与放置阶段（按实时物理状态切换字幕）
    n_after = 52
    l_af = _resample(left_s["after"], n_after)
    r_af = _resample(right_s["after"], n_after)
    for (lt, lim, l_disp, _, _), (rt, rim, _, r_stack, r_ret) in zip(l_af, r_af):
        if r_ret and l_disp > 10.0:
            st = f"搬运对照（左 {lt:4.2f} s / 右 {rt:4.2f} s）：左栏在旧坐标反复落空，右栏已叠好并收回"
        elif r_stack and l_disp > 10.0:
            st = f"搬运对照（左 {lt:4.2f} s / 右 {rt:4.2f} s）：左栏在旧坐标反复落空，右栏已松手叠好"
        elif l_disp > 10.0:
            st = f"搬运对照（左 {lt:4.2f} s / 右 {rt:4.2f} s）：左栏已撞开绿色积木 {l_disp:.1f} mm，右栏先抬高再平移"
        else:
            st = f"搬运对照（左 {lt:4.2f} s / 右 {rt:4.2f} s）：左栏斜着搬运，右栏先竖直抬高到 60 mm"
        add_pair(lim, rim, st, repeat=1)

    # 4. 结束定格帧：宽白描边蓝色原位框 + 高对比青色粗白边 35.0 mm 位移箭头 + 清晰胶囊说明
    left_end = left_s["after"][-1][1]
    if left_annot.get("g_old") and left_annot.get("g_now") and all(left_annot.get("poly", [])):
        ox, oy = left_annot["g_old"]
        nx, ny = left_annot["g_now"]
        poly_pts = left_annot["poly"]
        poly = " ".join(f"{p[0]:.1f},{p[1]:.1f}" for p in poly_pts)
        top_box = min(poly_pts, key=lambda p: p[1])
        mx_arr, my_arr = 0.5 * (ox + nx), 0.5 * (oy + ny)
        end_svg = "\n".join([
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}">',
            f"<style>.lbl{{font-family:{SVG_FONT_FAMILY};font-size:13.5px;font-weight:700;fill:#0f766e}}"
            f".tpill{{fill:#f0fdfa;fill-opacity:0.96;stroke:#0d9488;stroke-width:1.6}}</style>",
            "<defs>"
            '<marker id="ta" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">'
            '<path d="M 0 1 L 8 5 L 0 9 z" fill="#0d9488"/></marker>'
            "</defs>",
            f'<polygon points="{poly}" fill="#eff6ff" fill-opacity="0.16" stroke="#ffffff" stroke-width="5.6" stroke-dasharray="6 4" stroke-linejoin="round"/>',
            f'<polygon points="{poly}" fill="none" stroke="#1d4ed8" stroke-width="2.8" stroke-dasharray="6 4" stroke-linejoin="round"/>',
            f'<line x1="{ox:.1f}" y1="{oy:.1f}" x2="{nx:.1f}" y2="{ny:.1f}" stroke="#ffffff" stroke-width="6.4"/>',
            f'<line x1="{ox:.1f}" y1="{oy:.1f}" x2="{nx:.1f}" y2="{ny:.1f}" stroke="#0d9488" stroke-width="3.0" marker-end="url(#ta)"/>',
            f'<circle cx="{ox:.1f}" cy="{oy:.1f}" r="4.0" fill="#1d4ed8" stroke="#ffffff" stroke-width="1.8"/>',
            f'<circle cx="{nx:.1f}" cy="{ny:.1f}" r="4.0" fill="#0d9488" stroke="#ffffff" stroke-width="1.8"/>',
            f'<line x1="{top_box[0]:.1f}" y1="{top_box[1] - 2:.1f}" x2="156" y2="48" stroke="#1d4ed8" stroke-width="1.8" stroke-dasharray="4 4"/>',
            f'<line x1="{mx_arr:.1f}" y1="{my_arr - 5:.1f}" x2="282" y2="48" stroke="#0d9488" stroke-width="1.8" stroke-dasharray="4 4"/>',
            '<rect x="32" y="14" width="376" height="34" rx="8" class="tpill"/>',
            '<text x="220" y="36" text-anchor="middle" class="lbl">蓝色虚线框为绿色积木原位，被撞开 35.0 mm</text>',
            "</svg>",
        ])
        left_end = composite_svg(left_end, end_svg)

    add_pair(
        left_end, right_s["after"][-1][1],
        "回放结束：左栏撞开绿色积木 35.0 mm 并反复落空，右栏一次叠好",
        repeat=24,
        paused=True,
    )
    return encode_mp4(composed, out_path, fps=14, crf=26)


def render_lab5_assets(out_dir=None, rec_594_never=None, rec_594_void=None,
                       rec_seed3=None, rec_seed4_plain=None, rec_seed4_exp=None,
                       show_input_counts=None):
    """生成实验 5 全部 6 份高质量视觉素材（2 独立 SVG + 2 静图 + 2 双栏 H.264 MP4）。"""
    out_dir = Path(out_dir) if out_dir is not None else (RECORDINGS_DIR / "lab5")
    out_dir.mkdir(parents=True, exist_ok=True)
    generated = {}

    generated["memory_overview.svg"] = _render_memory_overview_svg(out_dir / "memory_overview.svg")
    if rec_594_void:
        generated["caution_ring_594.png"] = _render_caution_ring_594_png(
            rec_594_void, out_dir / "caution_ring_594.png"
        )
    if rec_594_never and rec_594_void:
        generated["compare_594.mp4"] = _capture_compare_594_video(
            rec_594_never, rec_594_void, out_dir / "compare_594.mp4"
        )
    if rec_seed3:
        generated["confirm_seed3.png"] = _render_confirm_seed3_png(
            rec_seed3, out_dir / "confirm_seed3.png"
        )
    if show_input_counts:
        generated["input_window.svg"] = _render_input_window_svg(
            show_input_counts, out_dir / "input_window.svg"
        )
    if rec_seed4_plain and rec_seed4_exp:
        generated["carry_seed4.mp4"] = _capture_carry_seed4_video(
            rec_seed4_plain, rec_seed4_exp, out_dir / "carry_seed4.mp4"
        )
    return generated
