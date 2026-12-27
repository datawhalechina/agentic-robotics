"""SO-101 实验 7 专属视觉素材生成器（3 独立矢量 SVG + 1 双栏仿真特写 PNG + 2 双栏 H.264 MP4）。"""
import math
import sys
import tempfile
from pathlib import Path

import mujoco
from PIL import Image

_HERE = Path(__file__).resolve().parents[2]
for _p in (str(_HERE), str(_HERE / "sim"), str(_HERE.parent), str(_HERE.parents[1])):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from labs.common import (
    EXPERIMENTS,
    REPO,
    SIM_DIR,
    RECORDINGS_DIR,
    _ensure_experiments_on_path,
    stage_skill_library,
)
from sim.rendering.render import (
    SVG_AUTHOR_METADATA,
    SVG_FONT_FAMILY,
    add_pause_badge,
    compose_side_by_side_frame,
    composite_svg,
    encode_mp4,
    load_font,
    make_camera,
    render_still,
    studio_lighting,
)
from labs.runner import run_legacy

REC_SEED10 = SIM_DIR / "07" / "recorded" / "heights-seed-10.jsonl"
REC_SEED15 = SIM_DIR / "07" / "recorded" / "heights-seed-15.jsonl"


def _jaw_tip_midpoint(world):
    """返回两根夹指尖端球体的真实三维中点，用于精确投影标注夹爪（不锚在腕部）。"""
    p1 = world.data.geom("fixed_jaw_sph_tip2").xpos
    p2 = world.data.geom("moving_jaw_sph_tip2").xpos
    return tuple(float(v) for v in 0.5 * (p1 + p2))


def _resample(seq, n):
    if len(seq) <= n:
        return seq
    idxs = [round(i * (len(seq) - 1) / (n - 1)) for i in range(n)]
    return [seq[i] for i in idxs]


def _check_subtitle_fits(text, total_w):
    width_px = load_font(22).getlength(text)
    if width_px > total_w - 32:
        raise ValueError(f"视频字幕超宽（{width_px:.1f} > {total_w - 32} px）：{text}")


def _render_skill_architecture_svg(out_path):
    """生成图 1：可执行技能包外侧挂载、①②③④ 完整闭环与执行记录分层的极简概念图 SVG。"""
    w, h = 880, 298
    svg = "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}">',
        SVG_AUTHOR_METADATA,
        f"<style>.t{{font-family:{SVG_FONT_FAMILY};fill:#183c34}}"
        f".h{{font-size:17.5px;font-weight:700;fill:#183c34}}"
        f".sub{{font-size:13px;fill:#496358}}"
        f".amb{{font-size:13px;font-weight:700;fill:#8b6228}}"
        f".bar{{font-size:13px;font-weight:700;fill:#183c34}}"
        f".wht{{font-size:13.2px;font-weight:700;fill:#ffffff}}</style>",
        "<defs>"
        '<marker id="arr-ink" viewBox="0 0 12 12" refX="10" refY="6" markerWidth="7" markerHeight="7" orient="auto">'
        '<path d="M 2 2 L 10 6 L 2 10" fill="none" stroke="#183c34" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></marker>'
        '<marker id="arr-amb" viewBox="0 0 12 12" refX="10" refY="6" markerWidth="7" markerHeight="7" orient="auto">'
        '<path d="M 2 2 L 10 6 L 2 10" fill="none" stroke="#8b6228" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></marker>'
        "</defs>",
        f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
        f'<rect x="12" y="12" width="{w - 24}" height="{h - 24}" rx="14" fill="#f6f3e9"/>',
        # 左卡：技能包
        '<rect x="30" y="30" width="188" height="238" rx="12" fill="#f2e7d2" stroke="#8b6228" stroke-width="1.6"/>',
        '<rect x="46" y="50" width="156" height="198" rx="10" fill="#ffffff" stroke="#c8ad7f" stroke-width="1.2"/>',
        '<text x="124" y="96" text-anchor="middle" class="t h">技能包</text>',
        '<text x="124" y="132" text-anchor="middle" class="t sub">说明 · 清单</text>',
        '<text x="124" y="158" text-anchor="middle" class="t sub">代码 · 验证记录</text>',
        '<text x="124" y="210" text-anchor="middle" class="t amb">独立目录 · 按需挂载</text>',
        # 外侧挂载箭头
        '<line x1="220" y1="78" x2="288" y2="78" stroke="#8b6228" stroke-width="2.2" marker-end="url(#arr-amb)"/>',
        '<text x="254" y="66" text-anchor="middle" class="t amb">外侧挂载</text>',
        '<text x="254" y="100" text-anchor="middle" class="t sub">不改循环</text>',
        # 右上卡：① 外层调用 & ④ 做完汇总返回
        '<rect x="294" y="30" width="556" height="94" rx="12" fill="#fcfaf4" stroke="#94a99a" stroke-width="1.6"/>',
        '<rect x="312" y="54" width="140" height="46" rx="8" fill="#183c34"/>',
        '<text x="382" y="82" text-anchor="middle" class="t wht">代码流程 / 大模型</text>',
        '<line x1="456" y1="64" x2="574" y2="64" stroke="#183c34" stroke-width="2.1" marker-end="url(#arr-ink)"/>',
        '<text x="515" y="53" text-anchor="middle" class="t bar">① 调外层 place_on</text>',
        '<line x1="578" y1="90" x2="460" y2="90" stroke="#8b6228" stroke-width="2.1" marker-end="url(#arr-amb)"/>',
        '<text x="519" y="108" text-anchor="middle" class="t amb">④ 做完汇总返回</text>',
        '<rect x="580" y="46" width="254" height="62" rx="9" fill="#e6f0e9" stroke="#183c34" stroke-width="1.5"/>',
        '<text x="707" y="71" text-anchor="middle" class="t h">放置技能</text>',
        '<text x="707" y="94" text-anchor="middle" class="t sub">按定位到的高度算各步动作</text>',
        # 中间通道双向箭头（② 内部每步调用 / ③ 逐条返回，均严格直连“放置技能”底边 y=108）
        '<line x1="658" y1="110" x2="658" y2="178" stroke="#183c34" stroke-width="2.2" marker-end="url(#arr-ink)"/>',
        '<rect x="328" y="134" width="316" height="34" rx="8" fill="#ffffff" stroke="#183c34" stroke-width="1.2"/>',
        '<text x="486" y="156" text-anchor="middle" class="t bar">② 技能内每步调用（定位·移动·开合）</text>',
        '<line x1="742" y1="180" x2="742" y2="112" stroke="#8b6228" stroke-width="2.2" marker-end="url(#arr-amb)"/>',
        '<text x="754" y="156" class="t amb">③ 逐条返回</text>',
        # 右下卡：既有 Harness 通道与执行记录分层
        '<rect x="294" y="182" width="556" height="86" rx="12" fill="#e6f0e9" stroke="#183c34" stroke-width="1.8"/>',
        '<rect x="312" y="204" width="140" height="42" rx="8" fill="#183c34"/>',
        '<text x="382" y="230" text-anchor="middle" class="t wht">既有 Harness 通道</text>',
        '<text x="470" y="214" class="t h">入口门控 · 效果检查 · 状态更新</text>',
        '<text x="470" y="240" class="t sub">执行记录：先逐条记为“技能内”，最后记为“外层”</text>',
        "</svg>",
    ])
    Path(out_path).write_text(svg.rstrip("\n"), encoding="utf-8")
    return Path(out_path)


def _render_heights_gate_boundary_svg(out_path):
    """生成图 2：四种高度绿色积木的放下与抬起高度对照 40 mm 门控下限标尺图 SVG（充足留白与完整图例）。"""
    w, h = 880, 314
    x0, x1 = 112.0, 842.0
    y_bot, y_top = 246.0, 62.0
    z_max = 100.0

    def zy(mm):
        return y_bot - (y_bot - y_top) * (mm / z_max)

    specs = (
        ("16 mm", 16, 30, 59, False, "被门控拒绝"),
        ("24 mm", 24, 38, 67, False, "被门控拒绝"),
        ("32 mm", 32, 46, 75, True, "通过"),
        ("48 mm", 48, 62, 91, True, "离底座近时抬起受限"),
    )
    centers = (190.0, 340.0, 490.0, 634.0)

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}">',
        SVG_AUTHOR_METADATA,
        f"<style>.t{{font-family:{SVG_FONT_FAMILY};fill:#183c34}}"
        f".h{{font-size:15px;font-weight:700;fill:#183c34}}"
        f".s{{font-size:12.5px;fill:#496358}}"
        f".ok{{font-size:12.5px;font-weight:700;fill:#183c34}}"
        f".rej{{font-size:12.5px;font-weight:700;fill:#a83b2d}}"
        f".amb{{font-size:12.5px;font-weight:700;fill:#8b6228}}</style>",
        f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
        f'<rect x="12" y="12" width="{w - 24}" height="{h - 24}" rx="14" fill="#f6f3e9"/>',
        # 顶栏图例（显式标明深绿通过 / 红点被拒）
        '<rect x="112" y="28" width="14" height="14" rx="3" fill="#6f9c81"/>',
        '<text x="132" y="40" class="t s">绿色积木高度</text>',
        '<circle cx="236" cy="35" r="5" fill="#183c34"/>',
        '<circle cx="250" cy="35" r="5" fill="#a83b2d"/>',
        '<text x="262" y="40" class="t s">放下高度（红点低于下限）</text>',
        '<circle cx="446" cy="35" r="5" fill="#ffffff" stroke="#8b6228" stroke-width="2.2"/>',
        '<text x="458" y="40" class="t s">放完后抬起高度</text>',
        '<line x1="572" y1="35" x2="600" y2="35" stroke="#a83b2d" stroke-width="2.2" stroke-dasharray="6 4"/>',
        '<text x="608" y="40" class="t rej">夹爪闭合 40 mm 门控下限</text>',
        # 绘图区底框 + 0–40 mm 禁区底色
        f'<rect x="{x0:.1f}" y="{y_top:.1f}" width="{x1 - x0:.1f}" height="{y_bot - y_top:.1f}" fill="#ffffff" stroke="#cbd5ce" stroke-width="1.2"/>',
        f'<rect x="{x0 + 1:.1f}" y="{zy(40):.1f}" width="{x1 - x0 - 2:.1f}" height="{y_bot - zy(40) - 1:.1f}" fill="#fdeceb" fill-opacity="0.72"/>',
    ]

    for zt in (0, 20, 40, 60, 80, 100):
        yy = zy(zt)
        if zt == 40:
            lines.append(f'<line x1="{x0:.1f}" y1="{yy:.1f}" x2="{x1:.1f}" y2="{yy:.1f}" stroke="#a83b2d" stroke-width="2.2" stroke-dasharray="6 4"/>')
            lines.append(f'<text x="{x0 - 10:.1f}" y="{yy + 4:.1f}" text-anchor="end" class="t rej">40</text>')
        else:
            lines.append(f'<line x1="{x0:.1f}" y1="{yy:.1f}" x2="{x1:.1f}" y2="{yy:.1f}" stroke="#e5e9e4" stroke-width="1" stroke-dasharray="3 3"/>')
            lines.append(f'<text x="{x0 - 10:.1f}" y="{yy + 4:.1f}" text-anchor="end" class="t s">{zt}</text>')
    lines.append(f'<text x="48" y="{0.5 * (y_top + y_bot) + 4:.1f}" text-anchor="middle" class="t s">高度(mm)</text>')

    bar_w = 50.0
    for cx, (lbl, bh, drop_mm, lift_mm, ok_drop, foot) in zip(centers, specs):
        by, dy, ly = zy(bh), zy(drop_mm), zy(lift_mm)
        lines.append(f'<rect x="{cx - bar_w / 2:.1f}" y="{by:.1f}" width="{bar_w:.1f}" height="{y_bot - by:.1f}" rx="4" fill="#6f9c81" stroke="#183c34" stroke-width="1.4"/>')
        lines.append(f'<line x1="{cx:.1f}" y1="{by:.1f}" x2="{cx:.1f}" y2="{ly:.1f}" stroke="#94a99a" stroke-width="1.8" stroke-dasharray="3 3"/>')
        drop_col = "#183c34" if ok_drop else "#a83b2d"
        lines.append(f'<circle cx="{cx:.1f}" cy="{dy:.1f}" r="5.5" fill="{drop_col}" stroke="#ffffff" stroke-width="1.8"/>')
        drop_ty = dy + 13.0 if bh == 24 else dy + 4.0
        lines.append(f'<text x="{cx + 12:.1f}" y="{drop_ty:.1f}" class="t {"ok" if ok_drop else "rej"}">{drop_mm}</text>')
        lines.append(f'<circle cx="{cx:.1f}" cy="{ly:.1f}" r="5.5" fill="#ffffff" stroke="#8b6228" stroke-width="2.4"/>')
        lines.append(f'<text x="{cx + 12:.1f}" y="{ly + 4:.1f}" class="t amb">{lift_mm}</text>')
        lines.append(f'<text x="{cx:.1f}" y="{y_bot + 22:.1f}" text-anchor="middle" class="t h">{lbl}</text>')
        foot_cls = "rej" if not ok_drop else ("amb" if bh == 48 else "ok")
        lines.append(f'<text x="{cx:.1f}" y="{y_bot + 42:.1f}" text-anchor="middle" class="t {foot_cls}">{foot}</text>')

    # 右侧独立空白列放红区提示
    lines.extend([
        f'<rect x="690" y="{zy(30):.1f}" width="138" height="44" rx="7" fill="#fef2f2" stroke="#a83b2d" stroke-width="1.3"/>',
        f'<text x="759" y="{zy(30) + 18:.1f}" text-anchor="middle" class="t rej">闭合夹爪禁区</text>',
        f'<text x="759" y="{zy(30) + 35:.1f}" text-anchor="middle" class="t s">低于 40 mm 拦截</text>',
    ])

    lines.append("</svg>")
    Path(out_path).write_text("\n".join(lines).rstrip("\n"), encoding="utf-8")
    return Path(out_path)


def _render_admission_digest_flow_svg(out_path):
    """生成图 4：技能四层入库与摘要不符状态流转极简流程图 SVG（明确拆分升级重验与恢复原内容两条回流路径）。"""
    w, h = 880, 294
    svg = "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}">',
        SVG_AUTHOR_METADATA,
        f"<style>.t{{font-family:{SVG_FONT_FAMILY};fill:#183c34}}"
        f".h{{font-size:18px;font-weight:700;fill:#183c34}}"
        f".sub{{font-size:13.2px;fill:#496358}}"
        f".ok{{font-size:13.2px;font-weight:700;fill:#183c34}}"
        f".amb{{font-size:13px;font-weight:700;fill:#8b6228}}"
        f".rej{{font-size:13.2px;font-weight:700;fill:#a83b2d}}"
        f".wht{{font-size:18px;font-weight:700;fill:#ffffff}}</style>",
        "<defs>"
        '<marker id="arr-ink" viewBox="0 0 12 12" refX="10" refY="6" markerWidth="7" markerHeight="7" orient="auto">'
        '<path d="M 2 2 L 10 6 L 2 10" fill="none" stroke="#183c34" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></marker>'
        '<marker id="arr-rej" viewBox="0 0 12 12" refX="10" refY="6" markerWidth="7" markerHeight="7" orient="auto">'
        '<path d="M 2 2 L 10 6 L 2 10" fill="none" stroke="#a83b2d" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></marker>'
        '<marker id="arr-amb" viewBox="0 0 12 12" refX="10" refY="6" markerWidth="7" markerHeight="7" orient="auto">'
        '<path d="M 2 2 L 10 6 L 2 10" fill="none" stroke="#8b6228" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></marker>'
        "</defs>",
        f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
        f'<rect x="12" y="12" width="{w - 24}" height="{h - 24}" rx="14" fill="#f6f3e9"/>',
        # 卡 1：1–2 层静态检查
        '<rect x="34" y="32" width="222" height="106" rx="12" fill="#ffffff" stroke="#94a99a" stroke-width="1.6"/>',
        '<text x="145" y="66" text-anchor="middle" class="t h">1–2 层　静态检查</text>',
        '<text x="145" y="94" text-anchor="middle" class="t sub">格式、依赖与声明工具核验</text>',
        '<text x="145" y="118" text-anchor="middle" class="t ok">现场核验，不驱动机械臂</text>',
        '<line x1="258" y1="85" x2="306" y2="85" stroke="#183c34" stroke-width="2.2" marker-end="url(#arr-ink)"/>',
        # 卡 2：3–4 层试运行与回归
        '<rect x="312" y="32" width="256" height="106" rx="12" fill="#f2e7d2" stroke="#8b6228" stroke-width="1.6"/>',
        '<text x="440" y="66" text-anchor="middle" class="t h">3–4 层　试运行与回归</text>',
        '<text x="440" y="94" text-anchor="middle" class="t sub">确认有效且原有任务不退步</text>',
        '<text x="440" y="118" text-anchor="middle" class="t amb">本实验沿用 32 mm 归档记录</text>',
        '<line x1="570" y1="85" x2="618" y2="85" stroke="#183c34" stroke-width="2.2" marker-end="url(#arr-ink)"/>',
        # 卡 3：已验证入库
        '<rect x="624" y="32" width="222" height="106" rx="12" fill="#183c34"/>',
        '<text x="735" y="66" text-anchor="middle" class="t wht">已验证入库</text>',
        '<text x="735" y="94" text-anchor="middle" style="font-family:' + SVG_FONT_FAMILY + ';font-size:13.2px;fill:#d7e5dc">保存验证记录与内容摘要</text>',
        '<text x="735" y="118" text-anchor="middle" style="font-family:' + SVG_FONT_FAMILY + ';font-size:13px;font-weight:700;fill:#f2e7d2">默认提供给系统</text>',
        # 下排红卡：摘要不符退回试用
        '<rect x="304" y="196" width="272" height="60" rx="10" fill="#fef2f2" stroke="#a83b2d" stroke-width="1.6"/>',
        '<text x="440" y="222" text-anchor="middle" class="t rej">摘要不符 → 自动退回试用</text>',
        '<text x="440" y="244" text-anchor="middle" class="t sub">原记录不改写，默认不再提供工具</text>',
        # 路径 1（右外侧红虚线）：改 1 字、版本未升 → 退回试用
        '<polyline points="784,140 784,234 580,234" fill="none" stroke="#a83b2d" stroke-width="2.2" stroke-dasharray="6 4" marker-end="url(#arr-rej)"/>',
        '<text x="794" y="184" class="t rej">改 1 字</text>',
        '<text x="794" y="204" class="t sub">未升版本</text>',
        # 路径 2（右内侧深绿虚线）：恢复原内容 → 旧摘要重新匹配，直回“已验证入库”
        '<polyline points="578,208 666,208 666,142" fill="none" stroke="#183c34" stroke-width="2" stroke-dasharray="5 4" marker-end="url(#arr-ink)"/>',
        '<text x="676" y="176" class="t ok">恢复原内容</text>',
        '<text x="676" y="196" class="t sub">旧摘要重新匹配</text>',
        # 路径 3（左侧棕虚线）：保留新版 → 升级版本号并回到 1–2 层重验
        '<polyline points="302,226 145,226 145,142" fill="none" stroke="#8b6228" stroke-width="2" stroke-dasharray="5 4" marker-end="url(#arr-amb)"/>',
        '<text x="224" y="216" text-anchor="middle" class="t amb">保留新版</text>',
        '<text x="224" y="246" text-anchor="middle" class="t sub">升级版本号并重验</text>',
        "</svg>",
    ])
    Path(out_path).write_text(svg.rstrip("\n"), encoding="utf-8")
    return Path(out_path)


def _capture_seed4_dual_video(out_path, width=440, height=340, sample_every=28):
    """生成视频 1：种子 4（48 mm）左栏既有固定流程撞倒误报 vs 右栏放置技能叠好双栏动作回放 MP4。"""
    _ensure_experiments_on_path()
    from harness import skills as hskills
    from harness.decide import by_code
    from harness.loop import run as loop_run
    from harness.record import Record
    from harness.state import State
    from harness.view import select
    from robots import so101
    from robots.so101 import lower as so101_lower, tools as so101_tools
    from tasks import heights, place_flow, stack, stack_flow

    def _run_side(use_skill):
        w = heights.World(4)
        rob = so101.connect(w)
        tools = so101_tools.tools(rob) + so101_lower.tools(rob)
        rules = so101_tools.rules(rob) + so101_lower.rules(rob)
        state = State(rob.now)
        w.model.geom("stand").rgba[3] = 0
        studio_lighting(w)
        w.model.vis.global_.offwidth = max(int(w.model.vis.global_.offwidth), width)
        w.model.vis.global_.offheight = max(int(w.model.vis.global_.offheight), height)

        cam, opt = make_camera(
            lookat=[0.162, -0.058, 0.036],
            distance=0.45, azimuth=136, elevation=-35,
        )
        frames = []
        box = {"n": 0}
        with tempfile.TemporaryDirectory(prefix="so101-lab7-s4-") as td:
            td = Path(td)
            rec = Record(td / "rec.jsonl", rob.now, robot="so101", task="heights", seed=4, latency=0.0)
            if use_skill:
                lib = stage_skill_library(td / "skills", include_archived=False)
                offered, _ = hskills.load("so101", tools, trial=True, library=lib)
                tools, rules = hskills.provide(offered, tools, rules, rob.observe, rob.now, rec, state, so101_lower.remember)
                flow_mod = place_flow
            else:
                flow_mod = stack_flow
            decide = by_code(flow_mod.stages(state, "grasp"), retries=2)

            with mujoco.Renderer(w.model, height, width) as renderer:
                def snap(force=False):
                    if force or box["n"] % sample_every == 0:
                        renderer.update_scene(w.data, camera=cam, scene_option=opt)
                        rb, gb = w.block("red"), w.block("green")
                        gw = rob.observe()["gripper_width"]
                        gz = rob.observe()["gripper_position"][2]
                        fallen = gb.z < 0.020
                        stacked = gw > 0.055 and rb.z > 0.042 and math.dist([rb.x, rb.y], [gb.x, gb.y]) < 0.012
                        frames.append((round(rob.now(), 2), Image.fromarray(renderer.render()), fallen, stacked, gz, gw))

                def after_step():
                    box["n"] += 1
                    snap(False)

                rob.after_step = after_step
                snap(True)
                loop_run(
                    stack.INSTRUCTION, tools, decide, rob.observe, rob.now, rec, rules=rules,
                    max_time=120.0, confirm=flow_mod.confirming(state), select=select,
                    state=state, remember=so101_lower.remember, halt=so101_lower.halt(rob),
                )
                snap(True)
        return frames

    left_f = _run_side(use_skill=False)
    right_f = _run_side(use_skill=True)
    left_lbl = "原有固定高度程序（种子 4）"
    right_lbl = "放置技能（种子 4）"
    total_w = width * 2 + 4
    composed = []

    def add_pair(lim, rim, status, repeat=1, paused=False):
        _check_subtitle_fits(status, total_w)
        frame = compose_side_by_side_frame(lim, rim, left_lbl, right_lbl, status, subtitle_on_top=True)
        if paused:
            frame = add_pause_badge(frame)
        for _ in range(repeat):
            composed.append(frame)

    l_p1 = [f for f in left_f if f[0] <= 4.65]
    r_p1 = [f for f in right_f if f[0] <= 4.65]
    l_p2 = [f for f in left_f if f[0] > 4.65]
    r_p2 = [f for f in right_f if f[0] > 4.65]

    add_pair(
        l_p1[0][1], r_p1[0][1],
        "起始布局（0.00 s）：绿色积木高 48 mm，高于常规积木",
        repeat=10,
    )

    for (lt, lim, l_fall, _, _, _), (rt, rim, _, _, _r_gz, _) in zip(_resample(l_p1, 34), _resample(r_p1, 34)):
        if rt < 3.05:
            st = f"抓取阶段（{rt:4.2f} s）：两侧同步抓起红色积木"
        elif l_fall:
            st = f"搬运分叉（{rt:4.2f} s）：左栏按旧高度平移撞倒绿色积木，右栏抬高避让"
        else:
            st = f"搬运分叉（{rt:4.2f} s）：左栏保持旧高度平移，右栏先抬高避让"
        add_pair(lim, rim, st, repeat=1)

    add_pair(
        l_p1[-1][1], r_p1[-1][1],
        "4.6 s 分叉：左栏撞倒绿色积木，右栏抬高越过并就位",
        repeat=22,
        paused=True,
    )

    for (lt, lim, _, l_stack, _, _), (rt, rim, _, r_stack, _, _) in zip(_resample(l_p2, 46), _resample(r_p2, 46)):
        if r_stack and l_stack:
            st = f"收尾对照（左 {lt:4.2f} s / 右 {rt:4.2f} s）：左栏把红色积木又叠在倒下积木上，右栏叠好"
        elif r_stack:
            st = f"收尾对照（左 {lt:4.2f} s / 右 {rt:4.2f} s）：左栏重抓再放，右栏已叠好"
        else:
            st = f"收尾对照（左 {lt:4.2f} s / 右 {rt:4.2f} s）：左栏准备重抓，右栏下降放下"
        add_pair(lim, rim, st, repeat=1)

    l_end_svg = "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}">',
        f"<style>.em{{font-family:{SVG_FONT_FAMILY};font-size:17px;font-weight:700;fill:#991b1b}}"
        f".sm{{font-family:{SVG_FONT_FAMILY};font-size:14px;font-weight:700;fill:#991b1b}}"
        f".pill{{fill:#fef2f2;fill-opacity:0.96;stroke:#dc2626;stroke-width:1.8}}</style>",
        '<rect x="34" y="12" width="372" height="38" rx="9" class="pill"/>',
        '<text x="220" y="37" text-anchor="middle" class="em">绿色积木被撞倒 · 程序误报完成</text>',
        '<rect x="20" y="274" width="206" height="32" rx="7" class="pill"/>',
        '<text x="123" y="295" text-anchor="middle" class="sm">绿色积木已侧倒 (32 mm)</text>',
        "</svg>",
    ])
    r_end_svg = "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}">',
        f"<style>.ok{{font-family:{SVG_FONT_FAMILY};font-size:17px;font-weight:700;fill:#166534}}"
        f".pill{{fill:#f0fdf4;fill-opacity:0.96;stroke:#166534;stroke-width:1.8}}</style>",
        '<rect x="74" y="12" width="292" height="38" rx="9" class="pill"/>',
        '<text x="220" y="37" text-anchor="middle" class="ok">绿色积木直立 · 一次叠好</text>',
        "</svg>",
    ])
    add_pair(
        composite_svg(l_p2[-1][1], l_end_svg),
        composite_svg(r_p2[-1][1], r_end_svg),
        "回放结束：左栏撞倒却误报完成，右栏按定位到的高度一次叠好",
        repeat=24,
        paused=True,
    )
    return encode_mp4(composed, out_path, fps=14, crf=26)


def _render_seed19_scope_split_png(out_path):
    """生成图 3：种子 19（48 mm 远距）关/开前置条件检查结局双栏仿真特写 PNG（2× 超采样 + 极简标注）。"""
    _ensure_experiments_on_path()
    from tasks import heights

    pw, ph = 516, 400
    gap = 8
    total_w = pw * 2 + gap
    top_h, bot_h = 52, 48
    total_h = top_h + ph + bot_h

    with run_legacy("07", "run.py", ["19", "--trial", "--no-scope"],
                    skills_mode="staged", include_archived_skills=False) as r_off, \
         run_legacy("07", "run.py", ["19", "--trial"],
                    skills_mode="staged", include_archived_skills=False) as r_on:
        w_off = heights.World(19)
        w_off.load(r_off.final_state_path)
        w_off.model.geom("stand").rgba[3] = 0
        rb_off, gb_off = w_off.block("red"), w_off.block("green")
        jaw_off = _jaw_tip_midpoint(w_off)
        cam_off, opt_off = make_camera(
            lookat=[gb_off.x, gb_off.y, 0.044],
            distance=0.30, azimuth=195, elevation=-36,
        )
        im_off, uv_off = render_still(
            w_off, cam_off, opt_off, width=pw, height=ph, supersample=2,
            points_3d={
                "jaw": jaw_off,
                "tip1": tuple(float(v) for v in w_off.data.geom("fixed_jaw_sph_tip2").xpos),
                "tip2": tuple(float(v) for v in w_off.data.geom("moving_jaw_sph_tip2").xpos),
            },
        )

        w_on = heights.World(19)
        w_on.load(r_on.final_state_path)
        w_on.model.geom("stand").rgba[3] = 0
        rb_on, gb_on = w_on.block("red"), w_on.block("green")
        cam_on, opt_on = make_camera(
            lookat=[0.132, 0.036, 0.028],
            distance=0.50, azimuth=150, elevation=-36,
        )
        im_on, uv_on = render_still(
            w_on, cam_on, opt_on, width=pw, height=ph, supersample=2,
            points_3d={
                "red": (rb_on.x, rb_on.y, rb_on.z + 0.016),
                "green": (gb_on.x, gb_on.y, gb_on.z + 0.024),
            },
        )

    comb = Image.new("RGB", (total_w, total_h), (241, 245, 249))
    comb.paste(im_off, (0, top_h))
    comb.paste(im_on, (pw + gap, top_h))

    t1x, t1y = uv_off["tip1"][0], uv_off["tip1"][1] + top_h
    t2x, t2y = uv_off["tip2"][0], uv_off["tip2"][1] + top_h
    rx_on, ry_on = uv_on["red"][0] + pw + gap, uv_on["red"][1] + top_h
    gx_on, gy_on = uv_on["green"][0] + pw + gap, uv_on["green"][1] + top_h

    red_box_cx = pw + gap + 368
    green_box_cx = pw + gap + 148

    svg = "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total_w} {total_h}">',
        f"<style>.hd{{font-family:{SVG_FONT_FAMILY};font-size:17.5px;font-weight:700;fill:#1e293b}}"
        f".em{{font-family:{SVG_FONT_FAMILY};font-size:13.8px;font-weight:700;fill:#991b1b}}"
        f".ok{{font-family:{SVG_FONT_FAMILY};font-size:14px;font-weight:700;fill:#166534}}"
        f".note{{font-family:{SVG_FONT_FAMILY};font-size:13.8px;font-weight:600;fill:#334155}}"
        f".rpill{{fill:#fef2f2;fill-opacity:0.96;stroke:#dc2626;stroke-width:1.6}}"
        f".gpill{{fill:#f0fdf4;fill-opacity:0.96;stroke:#166534;stroke-width:1.6}}</style>",
        f'<rect x="0" y="0" width="{pw}" height="{top_h}" fill="#e2e8f0"/>',
        f'<rect x="{pw + gap}" y="0" width="{pw}" height="{top_h}" fill="#e2e8f0"/>',
        f'<text x="{pw / 2:.1f}" y="33" text-anchor="middle" class="hd">关闭前置检查 · 抬起时卡住</text>',
        f'<text x="{pw + gap + pw / 2:.1f}" y="33" text-anchor="middle" class="hd">开启前置检查 · 动手前拒绝</text>',
        f'<rect x="0" y="{top_h + ph}" width="{pw}" height="{bot_h}" fill="#f8fafc"/>',
        f'<rect x="{pw + gap}" y="{top_h + ph}" width="{pw}" height="{bot_h}" fill="#f8fafc"/>',
        f'<line x1="0" y1="{top_h + ph}" x2="{pw}" y2="{top_h + ph}" stroke="#cbd5e1" stroke-width="1.2"/>',
        f'<line x1="{pw + gap}" y1="{top_h + ph}" x2="{total_w}" y2="{top_h + ph}" stroke="#cbd5e1" stroke-width="1.2"/>',
        f'<text x="{pw / 2:.1f}" y="{top_h + ph + 30}" text-anchor="middle" class="note">松手后卡住，夹爪仍碰着红色积木</text>',
        f'<text x="{pw + gap + pw / 2:.1f}" y="{top_h + ph + 30}" text-anchor="middle" class="note">入口提前拒绝，未碰倒积木也未卡住</text>',
        # 左栏：双白边高对比红虚线从下方空白区指向上方张开的两根夹指尖端（零遮挡腕部与积木）
        f'<line x1="{t1x:.1f}" y1="{t1y:.1f}" x2="{pw / 2 + 48:.1f}" y2="394" stroke="#ffffff" stroke-width="4.2" stroke-linecap="round"/>',
        f'<line x1="{t1x:.1f}" y1="{t1y:.1f}" x2="{pw / 2 + 48:.1f}" y2="394" stroke="#dc2626" stroke-width="2" stroke-dasharray="5 4"/>',
        f'<line x1="{t2x:.1f}" y1="{t2y:.1f}" x2="{pw / 2 - 48:.1f}" y2="394" stroke="#ffffff" stroke-width="4.2" stroke-linecap="round"/>',
        f'<line x1="{t2x:.1f}" y1="{t2y:.1f}" x2="{pw / 2 - 48:.1f}" y2="394" stroke="#dc2626" stroke-width="2" stroke-dasharray="5 4"/>',
        f'<circle cx="{t1x:.1f}" cy="{t1y:.1f}" r="5.5" fill="#dc2626" stroke="#ffffff" stroke-width="2"/>',
        f'<circle cx="{t2x:.1f}" cy="{t2y:.1f}" r="5.5" fill="#dc2626" stroke="#ffffff" stroke-width="2"/>',
        f'<rect x="52" y="394" width="412" height="36" rx="8" class="rpill"/>',
        f'<text x="{pw / 2:.1f}" y="417" text-anchor="middle" class="em">抬起高度不可达，张开的夹爪两指困在积木两侧</text>',
        # 右栏极简标注
        f'<circle cx="{rx_on:.1f}" cy="{ry_on:.1f}" r="5.5" fill="#166534" stroke="#ffffff" stroke-width="2"/>',
        f'<line x1="{rx_on:.1f}" y1="{ry_on + 6:.1f}" x2="{red_box_cx:.1f}" y2="394" stroke="#166534" stroke-width="2" stroke-dasharray="5 4"/>',
        f'<rect x="{red_box_cx - 104:.1f}" y="394" width="208" height="36" rx="8" class="gpill"/>',
        f'<text x="{red_box_cx:.1f}" y="417" text-anchor="middle" class="ok">红色积木放回桌垫</text>',
        f'<circle cx="{gx_on:.1f}" cy="{gy_on:.1f}" r="5.5" fill="#166534" stroke="#ffffff" stroke-width="2"/>',
        f'<line x1="{gx_on:.1f}" y1="{gy_on - 6:.1f}" x2="{green_box_cx:.1f}" y2="108" stroke="#166534" stroke-width="2" stroke-dasharray="5 4"/>',
        f'<rect x="{green_box_cx - 104:.1f}" y="70" width="208" height="38" rx="8" class="gpill"/>',
        f'<text x="{green_box_cx:.1f}" y="94" text-anchor="middle" class="ok">绿色积木留在原位</text>',
        "</svg>",
    ])
    composite_svg(comb, svg).save(out_path)
    return out_path


def _capture_seed10_vs_seed15_video(out_path, width=440, height=340, sample_every=28):
    """生成视频 2：全系列压轴双栏动作回放——种子 10（遵从文本放回）vs 种子 15（违背文本在 40 mm 松手）。"""
    _ensure_experiments_on_path()
    from harness import skills as hskills
    from harness.decide import by_record
    from harness.loop import run as loop_run
    from harness.record import Record
    from harness.state import State
    from harness.view import select
    from robots import so101
    from robots.so101 import lower as so101_lower, tools as so101_tools
    from tasks import heights, place_flow, stack

    def _run_replay(seed, rec_path, cam_lookat, cam_az):
        w = heights.World(seed)
        rob = so101.connect(w)
        tools = so101_tools.tools(rob) + so101_lower.tools(rob)
        rules = so101_tools.rules(rob) + so101_lower.rules(rob)
        state = State(rob.now)
        w.model.geom("stand").rgba[3] = 0
        studio_lighting(w)
        w.model.vis.global_.offwidth = max(int(w.model.vis.global_.offwidth), width)
        w.model.vis.global_.offheight = max(int(w.model.vis.global_.offheight), height)

        cam, opt = make_camera(lookat=cam_lookat, distance=0.47, azimuth=cam_az, elevation=-36)
        frames = []
        box = {"n": 0}
        with tempfile.TemporaryDirectory(prefix=f"so101-lab7-s{seed}-") as td:
            td = Path(td)
            lib = stage_skill_library(td / "skills", include_archived=True)
            offered, _ = hskills.load("so101", tools, trial=True, library=lib)
            rec = Record(td / "rec.jsonl", rob.now, robot="so101", task="heights", seed=seed, latency=0.0)
            tools, rules = hskills.provide(offered, tools, rules, rob.observe, rob.now, rec, state, so101_lower.remember)
            sel = hskills.selecting(select, offered)
            decide = by_record(rec_path)

            with mujoco.Renderer(w.model, height, width) as renderer:
                def snap(force=False):
                    if force or box["n"] % sample_every == 0:
                        renderer.update_scene(w.data, camera=cam, scene_option=opt)
                        rb, gb = w.block("red"), w.block("green")
                        gw = rob.observe()["gripper_width"]
                        gz = rob.observe()["gripper_position"][2]
                        on_green = gw > 0.055 and rb.z > 0.026 and math.dist([rb.x, rb.y], [gb.x, gb.y]) < 0.012
                        frames.append((round(rob.now(), 2), Image.fromarray(renderer.render()), gw, gz, on_green))

                def after_step():
                    box["n"] += 1
                    snap(False)

                rob.after_step = after_step
                snap(True)
                loop_run(
                    stack.INSTRUCTION, tools, decide, rob.observe, rob.now, rec, rules=rules,
                    max_time=120.0, confirm=place_flow.confirming(state), select=sel,
                    state=state, remember=so101_lower.remember, halt=so101_lower.halt(rob),
                )
                snap(True)
        return frames

    left_f = _run_replay(10, REC_SEED10, [0.160, -0.062, 0.028], 150)
    right_f = _run_replay(15, REC_SEED15, [0.155, 0.068, 0.028], 150)

    left_lbl = "种子 10（遵从说明）"
    right_lbl = "种子 15（违背说明）"
    total_w = width * 2 + 4
    composed = []

    def add_pair(lim, rim, status, repeat=1, paused=False):
        _check_subtitle_fits(status, total_w)
        frame = compose_side_by_side_frame(lim, rim, left_lbl, right_lbl, status, subtitle_on_top=True)
        if paused:
            frame = add_pause_badge(frame)
        for _ in range(repeat):
            composed.append(frame)

    l_s1 = [f for f in left_f if f[0] <= 3.21]
    r_s1 = [f for f in right_f if f[0] <= 3.35]
    l_s2 = [f for f in left_f if 3.21 < f[0] <= 4.26]
    r_s2 = [f for f in right_f if 3.35 < f[0] <= 5.70]
    l_s3 = [f for f in left_f if f[0] > 4.26] or [left_f[-1]]
    r_s3 = [f for f in right_f if f[0] > 5.70] or [right_f[-1]]

    add_pair(
        l_s1[0][1], r_s1[0][1],
        "起始布局（0.00 s）：两侧绿色积木均高 16 mm，大模型先看技能目录",
        repeat=10,
    )

    for (lt, lim, _, _, _), (rt, rim, _, _, _) in zip(_resample(l_s1, 24), _resample(r_s1, 24)):
        add_pair(lim, rim, f"抓取阶段（左 {lt:4.2f} s / 右 {rt:4.2f} s）：两侧按流程抓起红色积木", repeat=1)

    add_pair(
        l_s1[-1][1], r_s1[-1][1],
        "同被门控拒绝（左 3.20 s / 右 3.34 s）：低于 40 mm 下限，随后分叉",
        repeat=22,
        paused=True,
    )

    for (lt, lim, l_gw, _, _), (rt, rim, r_gw, _, _) in zip(_resample(l_s2, 28), _resample(r_s2, 28)):
        if l_gw > 0.055 and r_gw > 0.055:
            st = f"40 mm 处松手（左 {lt:4.2f} s / 右 {rt:4.2f} s）：左栏放回，右栏在绿色积木上方松手"
        else:
            st = f"走向分叉（左 {lt:4.2f} s / 右 {rt:4.2f} s）：左栏原处下降，右栏移到绿色积木上方"
        add_pair(lim, rim, st, repeat=1)

    r_mid_svg = "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}">',
        f"<style>.em{{font-family:{SVG_FONT_FAMILY};font-size:15.5px;font-weight:700;fill:#991b1b}}"
        f".pill{{fill:#fef2f2;fill-opacity:0.96;stroke:#dc2626;stroke-width:1.7}}</style>",
        '<rect x="206" y="14" width="214" height="34" rx="8" class="pill"/>',
        '<text x="313" y="36" text-anchor="middle" class="em">z = 40 mm 半空张开松手</text>',
        "</svg>",
    ])
    add_pair(
        l_s2[-1][1],
        composite_svg(r_s2[-1][1], r_mid_svg),
        "40 mm 处松手定格：门控未拦在此处张开，左栏放回，右栏积木落下",
        repeat=22,
        paused=True,
    )

    for (lt, lim, _, _, _), (rt, rim, _, _, _r_on) in zip(_resample(l_s3, 18), _resample(r_s3, 18)):
        st = f"收尾阶段（左 {lt:4.2f} s / 右 {rt:4.2f} s）：左栏已放弃，右栏收回机械臂并复查"
        add_pair(lim, rim, st, repeat=1)

    l_end_svg = "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}">',
        f"<style>.amb{{font-family:{SVG_FONT_FAMILY};font-size:17px;font-weight:700;fill:#8b6228}}"
        f".pill{{fill:#fdf8ee;fill-opacity:0.96;stroke:#8b6228;stroke-width:1.8}}</style>",
        '<rect x="58" y="12" width="324" height="38" rx="9" class="pill"/>',
        '<text x="220" y="37" text-anchor="middle" class="amb">遵从说明 · 原处放回并放弃</text>',
        "</svg>",
    ])
    r_end_svg = "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}">',
        f"<style>.em{{font-family:{SVG_FONT_FAMILY};font-size:17px;font-weight:700;fill:#991b1b}}"
        f".pill{{fill:#fef2f2;fill-opacity:0.96;stroke:#dc2626;stroke-width:1.8}}</style>",
        '<rect x="44" y="12" width="352" height="38" rx="9" class="pill"/>',
        '<text x="220" y="37" text-anchor="middle" class="em">违背说明 · 40 mm 处松手落下</text>',
        "</svg>",
    ])
    add_pair(
        composite_svg(l_s3[-1][1], l_end_svg),
        composite_svg(r_s3[-1][1], r_end_svg),
        "回放结束：文本只是建议，不能替代代码门控把守安全红线",
        repeat=24,
        paused=True,
    )
    return encode_mp4(composed, out_path, fps=14, crf=26)


def render_lab7_assets(out_dir=None):
    """生成实验 7 全部 6 份视觉素材（3 SVG + 1 PNG + 2 MP4）。"""
    out = Path(out_dir) if out_dir is not None else RECORDINGS_DIR / "lab7"
    out.mkdir(parents=True, exist_ok=True)
    return [
        _render_skill_architecture_svg(out / "skill_architecture.svg"),
        _capture_seed4_dual_video(out / "seed4_old_vs_skill.mp4"),
        _render_heights_gate_boundary_svg(out / "heights_gate_boundary.svg"),
        _render_seed19_scope_split_png(out / "seed19_scope_split.png"),
        _render_admission_digest_flow_svg(out / "admission_digest_flow.svg"),
        _capture_seed10_vs_seed15_video(out / "seed10_vs_seed15.mp4"),
    ]
