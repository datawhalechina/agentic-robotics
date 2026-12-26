"""SO-101 实验 1 专属视觉素材生成器（3 静图 + 1 矢量 SVG + 1 H.264 MP4）。"""
import json
import math
import sys
from pathlib import Path

import mujoco
import numpy as np
from PIL import Image

_EXP = str(Path(__file__).resolve().parents[1])
if _EXP not in sys.path:
    sys.path.insert(0, _EXP)

from so101.common import RECORDINGS_DIR, _ensure_experiments_on_path
from so101.render import (
    SVG_FONT_FAMILY,
    compose_single_frame,
    composite_svg,
    encode_mp4,
    make_camera,
    render_still,
    studio_lighting,
)


def _capture_lab1_seed51_video(record_path, out_path, width=680, height=440, sample_every=32):
    """渲染种子 51 动作回放 H.264 MP4（第 3 步下降、第 4 步闭合、第 8 步松手各定格停顿，顶部双行字幕防遮挡）。"""
    _ensure_experiments_on_path()
    from robots import so101
    from tasks import stack

    lines = [json.loads(t) for t in Path(record_path).read_text(encoding="utf-8").splitlines() if t.strip()]
    start = lines[0]
    world = stack.World(start["seed"])
    robot = so101.connect(world)
    world.model.geom("stand").rgba[3] = 0
    studio_lighting(world)
    world.model.vis.global_.offwidth = max(int(world.model.vis.global_.offwidth), width)
    world.model.vis.global_.offheight = max(int(world.model.vis.global_.offheight), height)

    r0, g0 = world.block("red"), world.block("green")
    cam, opt = make_camera(
        lookat=[(r0.x + g0.x) / 2, (r0.y + g0.y) / 2, 0.042],
        distance=0.50, azimuth=168, elevation=-36,
    )

    step_titles = {
        1: "第 1 步  张开夹爪",
        2: "第 2 步  移到红色积木上方（60 mm）",
        3: "第 3 步  下降到抓取高度（目标 12 mm）",
        4: "第 4 步  闭合夹爪",
        5: "第 5 步  抬起红色积木（60 mm）",
        6: "第 6 步  平移到绿色积木旧坐标上方",
        7: "第 7 步  下降到放置高度（46 mm）",
        8: "第 8 步  松开夹爪",
        9: "第 9 步  抬离夹爪（75 mm）",
        10: "第 10 步  收回机械臂",
    }
    pause_captions = {
        3: ("定格：第 3 步结束（3.83 s）", "夹爪停在 19.2 mm，三维位置误差 9.0 mm，活动夹指压住绿色积木边缘"),
        4: ("定格：第 4 步结束（4.43 s）", "闭合宽度 33.0 mm 正常，夹指合拢时把绿色积木带偏 20.8 mm"),
        8: ("定格：第 8 步结束（7.24 s）", "按开局旧坐标松手，下方已空，红色积木滑落到桌垫上"),
    }

    frames = []
    state = {"steps": 0, "idx": 0}
    with mujoco.Renderer(world.model, height, width) as renderer:
        def snap(header, footer, repeat=1):
            renderer.update_scene(world.data, camera=cam, scene_option=opt)
            frame = compose_single_frame(Image.fromarray(renderer.render()), header, footer)
            for _ in range(repeat):
                frames.append(frame)

        def after_step():
            state["steps"] += 1
            if state["steps"] % sample_every == 0:
                idx = state["idx"]
                t = robot.now()
                snap(
                    f"种子 51 动作回放  |  {t:4.2f} s",
                    step_titles.get(idx, "准备动作"),
                    repeat=1,
                )

        robot.after_step = after_step
        snap("种子 51 动作回放  |  0.00 s", "起始布局：红色与绿色积木中心相距 70.5 mm", repeat=10)

        for action_idx, line in enumerate(lines[1:], start=1):
            if line.get("type") != "action":
                continue
            state["idx"] = action_idx
            getattr(robot, line["name"])(*line["arguments"])
            if action_idx in pause_captions:
                h_txt, f_txt = pause_captions[action_idx]
                snap(h_txt, f_txt, repeat=22)

        snap(
            f"定格：回放结束  |  {robot.now():4.2f} s",
            "10 个动作全部执行完毕，红色积木停在绿色积木旁的桌垫上",
            repeat=16,
        )

    return encode_mp4(frames, out_path, fps=14, crf=25)


def render_lab1_assets(out_dir=None, state_seed1=None, state_seed51=None, rec_seed51=None):
    """生成实验 1 全部 5 份高质量视觉素材（3 静图 + 1 矢量 SVG + 1 H.264 MP4）。"""
    _ensure_experiments_on_path()
    from robots import so101
    from tasks import stack

    out_dir = Path(out_dir) if out_dir is not None else (RECORDINGS_DIR / "lab1")
    out_dir.mkdir(parents=True, exist_ok=True)
    generated = {}

    # 1. scene.png：SO-101 叠积木初始桌面（种子 1 初始态，2× 超采样 + 精确 3D 投影标注）
    w0 = stack.World(1)
    w0.model.geom("stand").rgba[3] = 0
    r0, g0, b0 = w0.block("red"), w0.block("green"), w0.block("blue")
    jaw_anchor = (
        0.80 * w0.data.body("gripper").xpos
        + 0.20 * w0.data.geom("fixed_jaw_sph_tip2").xpos
        + np.array([0.0, 0.0, -0.018])
    )
    cam_scene, opt_scene = make_camera(
        lookat=[0.13, -0.01, 0.055], distance=0.64, azimuth=135, elevation=-36
    )
    img_scene, uv0 = render_still(
        w0, cam_scene, opt_scene, width=960, height=620, supersample=2,
        points_3d={
            "red": (r0.x, r0.y, r0.z + 0.016),
            "green": (g0.x, g0.y, g0.z + 0.016),
            "blue": (b0.x, b0.y, b0.z + 0.016),
            "jaw": tuple(jaw_anchor),
        },
    )
    rx, ry = uv0["red"]
    gx, gy = uv0["green"]
    bx, by = uv0["blue"]
    jx, jy = uv0["jaw"]
    callouts0 = [
        (jx, jy, jx + 210, jy - 52, "SO-101 夹爪", "#334155", 160),
        (bx, by, bx + 165, by + 6, "蓝色积木", "#3a6ea5", 122),
        (gx, gy, gx + 175, gy + 92, "绿色积木（叠放目标）", "#2e8b57", 214),
        (rx, ry, rx - 155, ry + 86, "红色积木（待搬起）", "#d6453a", 204),
    ]
    svg_scene = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 620">',
        f"<style>.lbl{{font-family:{SVG_FONT_FAMILY};font-size:19px;font-weight:600;fill:#1f2933}}"
        f".pill{{fill:#ffffff;fill-opacity:0.95;stroke:#cbd5e1;stroke-width:1.5}}</style>",
        f'<circle cx="{rx:.1f}" cy="{ry:.1f}" r="22" fill="none" stroke="#d6453a" stroke-width="3.2"/>',
        f'<circle cx="{gx:.1f}" cy="{gy:.1f}" r="22" fill="none" stroke="#2e8b57" stroke-width="3.2"/>',
        f'<circle cx="{bx:.1f}" cy="{by:.1f}" r="20" fill="none" stroke="#3a6ea5" stroke-width="2.5" stroke-dasharray="5 4"/>',
        f'<circle cx="{jx:.1f}" cy="{jy:.1f}" r="20" fill="none" stroke="#334155" stroke-width="2.5" stroke-dasharray="5 4"/>',
    ]
    for px, py, tx, ty, text, color, bw in callouts0:
        tx = max(bw / 2 + 16, min(960 - bw / 2 - 16, tx))
        ty = max(34, min(586, ty))
        svg_scene.append(f'<line x1="{px:.1f}" y1="{py:.1f}" x2="{tx:.1f}" y2="{ty:.1f}" stroke="{color}" stroke-width="2.2"/>')
        svg_scene.append(f'<rect x="{tx - bw / 2:.1f}" y="{ty - 18:.1f}" width="{bw}" height="34" rx="8" class="pill"/>')
        svg_scene.append(f'<text x="{tx:.1f}" y="{ty + 6:.1f}" text-anchor="middle" class="lbl">{text}</text>')
    svg_scene.append("</svg>")
    scene_path = out_dir / "scene.png"
    composite_svg(img_scene, "\n".join(svg_scene)).save(scene_path)
    generated["scene.png"] = scene_path

    # 2. finals_1_51.png：同机位 3/4 棚拍对比静图（种子 1 vs 种子 51 结束画面，2× 超采样，不剧透评分）
    if state_seed1 and state_seed51:
        w1 = stack.World(1)
        w1.load(state_seed1)
        w1.model.geom("stand").rgba[3] = 0
        w51 = stack.World(51)
        w51.load(state_seed51)
        w51.model.geom("stand").rgba[3] = 0

        cam_same, opt_same = make_camera(
            lookat=[0.15, 0.03, 0.042], distance=0.56, azimuth=165, elevation=-36
        )
        im1, uv1 = render_still(
            w1, cam_same, opt_same, width=480, height=400, supersample=2,
            points_3d={"red": tuple(w1.data.body("red_block").xpos + [0, 0, 0.016])},
        )
        im51, uv51 = render_still(
            w51, cam_same, opt_same, width=480, height=400, supersample=2,
            points_3d={
                "red": tuple(w51.data.body("red_block").xpos + [0, 0, 0.016]),
                "green": tuple(w51.data.body("green_block").xpos + [0, 0, 0.016]),
            },
        )
        comb = Image.new("RGB", (968, 452), (241, 245, 249))
        comb.paste(im1, (0, 52))
        comb.paste(im51, (488, 52))

        r1x, r1y = uv1["red"][0], uv1["red"][1] + 52
        r51x, r51y = uv51["red"][0] + 488, uv51["red"][1] + 52
        g51x, g51y = uv51["green"][0] + 488, uv51["green"][1] + 52

        r1_lbl_y = min(414, r1y + 82)
        r51_lbl_x, r51_lbl_y = min(842, max(610, r51x - 10)), min(414, r51y + 86)
        g51_lbl_x, g51_lbl_y = min(888, g51x + 56), max(96, g51y - 72)

        svg_fin = "\n".join([
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 968 452">',
            f"<style>.hd{{font-family:{SVG_FONT_FAMILY};font-size:20px;font-weight:700;fill:#1e293b}}"
            f".tag{{font-family:{SVG_FONT_FAMILY};font-size:16px;font-weight:600;fill:#1f2933}}"
            f".pill{{fill:#ffffff;fill-opacity:0.95;stroke:#cbd5e1;stroke-width:1.4}}</style>",
            '<rect x="0" y="0" width="480" height="52" fill="#e2e8f0"/>',
            '<rect x="488" y="0" width="480" height="52" fill="#e2e8f0"/>',
            '<text x="240" y="33" text-anchor="middle" class="hd">种子 1 · 脚本反馈：完成</text>',
            '<text x="728" y="33" text-anchor="middle" class="hd">种子 51 · 脚本反馈：完成</text>',
            f'<circle cx="{r1x:.1f}" cy="{r1y:.1f}" r="22" fill="none" stroke="#d6453a" stroke-width="3"/>',
            f'<line x1="{r1x:.1f}" y1="{r1y + 22:.1f}" x2="{r1x:.1f}" y2="{r1_lbl_y - 16:.1f}" stroke="#d6453a" stroke-width="2"/>',
            f'<rect x="{r1x - 104:.1f}" y="{r1_lbl_y - 16:.1f}" width="208" height="32" rx="7" class="pill"/>',
            f'<text x="{r1x:.1f}" y="{r1_lbl_y + 6:.1f}" text-anchor="middle" class="tag">红色积木在绿色积木上方</text>',
            f'<circle cx="{r51x:.1f}" cy="{r51y:.1f}" r="21" fill="none" stroke="#d6453a" stroke-width="3"/>',
            f'<circle cx="{g51x:.1f}" cy="{g51y:.1f}" r="21" fill="none" stroke="#2e8b57" stroke-width="3"/>',
            f'<line x1="{r51x:.1f}" y1="{r51y + 21:.1f}" x2="{r51_lbl_x:.1f}" y2="{r51_lbl_y - 16:.1f}" stroke="#d6453a" stroke-width="2"/>',
            f'<rect x="{r51_lbl_x - 98:.1f}" y="{r51_lbl_y - 16:.1f}" width="196" height="32" rx="7" class="pill"/>',
            f'<text x="{r51_lbl_x:.1f}" y="{r51_lbl_y + 6:.1f}" text-anchor="middle" class="tag">红色积木落在了桌垫上</text>',
            f'<line x1="{g51x + 8:.1f}" y1="{g51y - 19:.1f}" x2="{g51_lbl_x:.1f}" y2="{g51_lbl_y + 16:.1f}" stroke="#2e8b57" stroke-width="2"/>',
            f'<rect x="{g51_lbl_x - 74:.1f}" y="{g51_lbl_y - 16:.1f}" width="148" height="32" rx="7" class="pill"/>',
            f'<text x="{g51_lbl_x:.1f}" y="{g51_lbl_y + 6:.1f}" text-anchor="middle" class="tag">绿色积木在一旁</text>',
            "</svg>",
        ])
        fin_path = out_dir / "finals_1_51.png"
        composite_svg(comb, svg_fin).save(fin_path)
        generated["finals_1_51.png"] = fin_path

    # 3. grader_rules.svg：独立评分器交接边界与三条判据（<style> 禁用双引号，无尾换行）
    svg_grader = "\n".join([
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 880 336">',
        f"<style>.t{{font-family:{SVG_FONT_FAMILY};fill:#1e293b}}"
        f".h{{font-size:18px;font-weight:700}}"
        f".sub{{font-size:14px;fill:#475569}}"
        f".code{{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12.5px;fill:#334155}}"
        f".badge{{font-size:14px;font-weight:700;fill:#ffffff}}"
        f".pass{{font-size:15px;font-weight:700;fill:#166534}}"
        f".fail{{font-size:15px;font-weight:700;fill:#991b1b}}</style>",
        '<defs><marker id="arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
        '<path d="M 0 1 L 8 5 L 0 9 z" fill="#475569"/></marker></defs>',
        '<rect width="880" height="336" rx="12" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.5"/>',
        '<rect x="22" y="34" width="246" height="196" rx="10" fill="#ffffff" stroke="#94a3b8" stroke-width="1.6"/>',
        '<text x="145" y="66" text-anchor="middle" class="t h">执行脚本</text>',
        '<text x="145" y="88" text-anchor="middle" class="code">01/run.py</text>',
        '<line x1="42" y1="104" x2="248" y2="104" stroke="#e2e8f0" stroke-width="1.2"/>',
        '<text x="145" y="130" text-anchor="middle" class="t sub">按固定顺序执行 10 个动作</text>',
        '<text x="145" y="154" text-anchor="middle" class="t sub">跑完即打印“完成”</text>',
        '<rect x="34" y="174" width="222" height="38" rx="6" fill="#eff6ff" stroke="#93c5fd" stroke-width="1.2"/>',
        '<text x="145" y="197" text-anchor="middle" class="code">run.json + final_state.npy</text>',
        '<line x1="322" y1="22" x2="322" y2="314" stroke="#94a3b8" stroke-width="1.5" stroke-dasharray="6 5"/>',
        '<rect x="270" y="256" width="104" height="44" rx="6" fill="#f1f5f9" stroke="#cbd5e1" stroke-width="1"/>',
        '<text x="322" y="275" text-anchor="middle" class="t sub">互不调用</text>',
        '<text x="322" y="293" text-anchor="middle" class="t sub">仅文件交接</text>',
        '<line x1="268" y1="193" x2="374" y2="193" stroke="#475569" stroke-width="2" marker-end="url(#arr)"/>',
        '<rect x="382" y="24" width="474" height="288" rx="10" fill="#ffffff" stroke="#2563eb" stroke-width="1.8"/>',
        '<text x="406" y="54" class="t h">独立评分器</text>',
        '<text x="510" y="54" class="code">grader/stack.py</text>',
        '<text x="836" y="54" text-anchor="end" class="t sub">依次核验三条判据</text>',
        '<rect x="404" y="72" width="430" height="54" rx="8" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.3"/>',
        '<rect x="418" y="86" width="28" height="26" rx="6" fill="#2563eb"/>',
        '<text x="432" y="104" text-anchor="middle" class="t badge">1</text>',
        '<text x="460" y="95" class="t h" style="font-size:15px">在正上方（on_green）</text>',
        '<text x="460" y="116" class="t sub">中心水平偏差 ≤ 10 mm，高度差 32 ± 5 mm</text>',
        '<rect x="404" y="138" width="430" height="54" rx="8" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.3"/>',
        '<rect x="418" y="152" width="28" height="26" rx="6" fill="#2563eb"/>',
        '<text x="432" y="170" text-anchor="middle" class="t badge">2</text>',
        '<text x="460" y="161" class="t h" style="font-size:15px">夹爪完全脱离（not held）</text>',
        '<text x="460" y="182" class="t sub">机械臂夹爪与红色积木之间无接触</text>',
        '<rect x="404" y="204" width="430" height="54" rx="8" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.3"/>',
        '<rect x="418" y="218" width="28" height="26" rx="6" fill="#2563eb"/>',
        '<text x="432" y="236" text-anchor="middle" class="t badge">3</text>',
        '<text x="460" y="227" class="t h" style="font-size:15px">继续仿真 1 秒后停稳（HOLD = 1.0 s）</text>',
        '<text x="460" y="248" class="t sub">继续仿真 1.0 s 后仍在上方，且中心位移 ≤ 1 mm</text>',
        '<rect x="404" y="270" width="210" height="28" rx="6" fill="#dcfce7" stroke="#86efac" stroke-width="1.2"/>',
        '<text x="509" y="289" text-anchor="middle" class="t pass">三条全通过 → 判成功</text>',
        '<rect x="624" y="270" width="210" height="28" rx="6" fill="#fee2e2" stroke="#fca5a5" stroke-width="1.2"/>',
        '<text x="729" y="289" text-anchor="middle" class="t fail">任一条不满足 → 判失败</text>',
        "</svg>",
    ])
    grader_path = out_dir / "grader_rules.svg"
    grader_path.write_text(svg_grader.rstrip("\n"), encoding="utf-8")
    generated["grader_rules.svg"] = grader_path

    # 4. seed51_replay.mp4：种子 51 动作回放 H.264 MP4（下降/闭合/松手定格，顶部双行字幕）
    if rec_seed51:
        mp4_path = _capture_lab1_seed51_video(rec_seed51, out_dir / "seed51_replay.mp4")
        generated["seed51_replay.mp4"] = mp4_path

    # 5. seed51_contact.png：第 3 步下降末端高斜俯视接触特写棚拍图（-58° 避开前臂遮挡）
    w51_s3 = stack.World(51)
    rob51 = so101.connect(w51_s3)
    w51_s3.model.geom("stand").rgba[3] = 0
    red_init, green_init = w51_s3.block("red"), w51_s3.block("green")
    dist_51_mm = math.dist([red_init.x, red_init.y], [green_init.x, green_init.y]) * 1000.0

    rob51.set_gripper("open")
    rob51.move_gripper(red_init.x, red_init.y, 0.060, red_init.yaw)
    rob51.move_gripper(red_init.x, red_init.y, 0.012, red_init.yaw)

    gp3 = rob51._where(w51_s3.data)[0]
    m_tip3 = w51_s3.data.geom("moving_jaw_sph_tip2").xpos
    r3 = w51_s3.block("red")
    g3 = w51_s3.block("green")

    gb_id = w51_s3.model.body("green_block").id
    jaw_id = w51_s3.model.body("moving_jaw_so101_v1").id
    c_pts = []
    for ci in range(w51_s3.data.ncon):
        c = w51_s3.data.contact[ci]
        b1, b2 = int(w51_s3.model.geom_bodyid[c.geom1]), int(w51_s3.model.geom_bodyid[c.geom2])
        if {b1, b2} == {gb_id, jaw_id}:
            c_pts.append(c.pos.copy())
    c_mid = np.mean(c_pts, axis=0) if c_pts else m_tip3

    cam_top, opt_top = make_camera(
        lookat=[(r3.x + g3.x) / 2, (r3.y + g3.y) / 2, 0.022],
        distance=0.27, azimuth=205, elevation=-58,
    )
    im_top, uv_top = render_still(
        w51_s3, cam_top, opt_top, width=960, height=620, supersample=2,
        points_3d={
            "gp": tuple(gp3),
            "m_tip": tuple(m_tip3),
            "red": (r3.x, r3.y, r3.z + 0.016),
            "green": (g3.x, g3.y, g3.z + 0.016),
            "contact": tuple(c_mid),
        },
    )
    gpx, gpy = uv_top["gp"]
    mtx, mty = uv_top["m_tip"]
    rx3, ry3 = uv_top["red"]
    gx3, gy3 = uv_top["green"]
    cx3, cy3 = uv_top["contact"]

    svg_contact = "\n".join([
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 620">',
        f"<style>.lbl{{font-family:{SVG_FONT_FAMILY};font-size:18px;font-weight:600;fill:#1f2933}}"
        f".em{{font-family:{SVG_FONT_FAMILY};font-size:18px;font-weight:700;fill:#991b1b}}"
        f".blue{{font-family:{SVG_FONT_FAMILY};font-size:17px;font-weight:700;fill:#1d4ed8}}"
        f".note{{font-family:{SVG_FONT_FAMILY};font-size:16px;font-weight:600;fill:#1e293b}}"
        f".pill{{fill:#ffffff;fill-opacity:0.95;stroke:#cbd5e1;stroke-width:1.5}}</style>",
        f'<line x1="{rx3:.1f}" y1="{ry3:.1f}" x2="{gx3:.1f}" y2="{gy3:.1f}" stroke="#ffffff" stroke-width="5.5" stroke-dasharray="7 5" stroke-opacity="0.85"/>',
        f'<line x1="{rx3:.1f}" y1="{ry3:.1f}" x2="{gx3:.1f}" y2="{gy3:.1f}" stroke="#1d4ed8" stroke-width="3" stroke-dasharray="7 5"/>',
        f'<circle cx="{rx3:.1f}" cy="{ry3:.1f}" r="9" fill="#ffffff" fill-opacity="0.9" stroke="#1d4ed8" stroke-width="3"/>',
        f'<circle cx="{gx3:.1f}" cy="{gy3:.1f}" r="9" fill="#ffffff" fill-opacity="0.9" stroke="#1d4ed8" stroke-width="3"/>',
        f'<line x1="{gpx:.1f}" y1="{gpy:.1f}" x2="{mtx:.1f}" y2="{mty:.1f}" stroke="#ffffff" stroke-width="6.5" stroke-opacity="0.9"/>',
        f'<line x1="{gpx:.1f}" y1="{gpy:.1f}" x2="{mtx:.1f}" y2="{mty:.1f}" stroke="#ea580c" stroke-width="3.6"/>',
        f'<circle cx="{gpx:.1f}" cy="{gpy:.1f}" r="7" fill="#ea580c" stroke="#ffffff" stroke-width="2.5"/>',
        f'<circle cx="{mtx:.1f}" cy="{mty:.1f}" r="6.5" fill="#ea580c" stroke="#ffffff" stroke-width="2.2"/>',
        f'<circle cx="{cx3:.1f}" cy="{cy3:.1f}" r="20" fill="#dc2626" fill-opacity="0.16" stroke="#dc2626" stroke-width="3.5"/>',
        f'<line x1="{cx3 - 15:.1f}" y1="{cy3 - 13:.1f}" x2="260" y2="218" stroke="#dc2626" stroke-width="2.2" stroke-dasharray="5 4"/>',
        '<rect x="34" y="196" width="290" height="42" rx="8" fill="#fef2f2" stroke="#dc2626" stroke-width="1.8"/>',
        '<text x="179" y="223" text-anchor="middle" class="em">接触点：活动夹指压住绿色积木</text>',
        f'<line x1="{0.2 * mtx + 0.8 * gpx:.1f}" y1="{0.2 * mty + 0.8 * gpy:.1f}" x2="622" y2="366" stroke="#ea580c" stroke-width="2.2" stroke-dasharray="5 4"/>',
        '<rect x="616" y="346" width="318" height="40" rx="8" fill="#fff7ed" stroke="#ea580c" stroke-width="1.6"/>',
        '<text x="775" y="372" text-anchor="middle" class="lbl">夹爪张开时，活动夹指伸出 54.0 mm</text>',
        f'<line x1="{(rx3 + gx3) / 2:.1f}" y1="{(ry3 + gy3) / 2:.1f}" x2="656" y2="466" stroke="#1d4ed8" stroke-width="2" stroke-dasharray="4 4"/>',
        '<rect x="616" y="446" width="318" height="42" rx="8" fill="#eff6ff" stroke="#1d4ed8" stroke-width="1.6"/>',
        f'<text x="775" y="473" text-anchor="middle" class="blue">两块积木中心间距 {dist_51_mm:.1f} mm</text>',
        '<rect x="28" y="556" width="904" height="42" rx="8" fill="#ffffff" fill-opacity="0.94" stroke="#cbd5e1" stroke-width="1.4"/>',
        '<text x="480" y="583" text-anchor="middle" class="note">第 3 步末（3.83 s）俯视：夹持点目标 12.0 mm 却停在 19.2 mm，绿色积木中心由 15.9 mm 压低至 11.8 mm</text>',
        "</svg>",
    ])
    contact_path = out_dir / "seed51_contact.png"
    composite_svg(im_top, svg_contact).save(contact_path)
    generated["seed51_contact.png"] = contact_path

    return generated
