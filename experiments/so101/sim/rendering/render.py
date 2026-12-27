"""SO-101 公共渲染底座：2× 超采样棚拍、精确 3D 投影、rsvg-convert 矢量叠加与 H.264 MP4 编码。

各章专属构图放在独立的 render_labN.py 中，便于按章白名单整文件同步。
"""
import importlib
import io
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path

import mujoco
import numpy as np
from PIL import Image, ImageDraw, ImageFont

_HERE = Path(__file__).resolve().parents[2]
for _p in (str(_HERE), str(_HERE / "sim"), str(_HERE.parent), str(_HERE.parents[1])):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from labs.common import EXPERIMENTS, REPO, SIM_DIR, RECORDINGS_DIR, _ensure_experiments_on_path

CJK_FONT_CANDIDATES = (
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/Arial Unicode.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
)
SVG_FONT_FAMILY = "Hiragino Sans GB, Noto Sans CJK SC, Noto Sans CJK TC, STHeiti, sans-serif"
SVG_AUTHOR_METADATA = (
    '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
    "<dc:creator>Bo Kang</dc:creator>"
    "<dc:relation>https://bokang.io</dc:relation>"
    "<dc:rights>CC BY-NC-SA 4.0</dc:rights>"
    "</metadata>"
)


def load_font(size):
    for path in CJK_FONT_CANDIDATES:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


_load_font = load_font


def studio_lighting(world):
    world.model.vis.quality.shadowsize = max(world.model.vis.quality.shadowsize, 8192)
    world.model.vis.headlight.ambient[:] = 0.48
    world.model.vis.headlight.diffuse[:] = 0.42
    world.model.light_diffuse[:] *= 0.45


_studio_lighting = studio_lighting


def project_3d(renderer, world_xyz, width, height):
    """用 MuJoCo 场景左右眼平均中心做精确 3D -> 2D 像素投影（对齐 R1-7A v4 标准）。"""
    cam0, cam1 = renderer.scene.camera[0], renderer.scene.camera[1]
    eye = 0.5 * (np.asarray(cam0.pos, dtype=float) + np.asarray(cam1.pos, dtype=float))
    fwd = np.asarray(cam0.forward, dtype=float)
    fwd /= np.linalg.norm(fwd)
    up = np.asarray(cam0.up, dtype=float)
    up /= np.linalg.norm(up)
    right = np.cross(fwd, up)
    right /= np.linalg.norm(right)
    up = np.cross(right, fwd)

    rel = np.asarray(world_xyz, dtype=float) - eye
    depth = float(rel @ fwd)
    if depth <= 1e-6:
        return None
    fovy_rad = math.radians(float(renderer.model.vis.global_.fovy))
    half_h = depth * math.tan(fovy_rad / 2.0)
    half_w = half_h * (width / height)
    u = (float(rel @ right) / half_w + 1.0) * 0.5 * width
    v = (1.0 - float(rel @ up) / half_h) * 0.5 * height
    return (u, v)


def _render_svg_rgba(svg_text, width, height):
    done = subprocess.run(
        ["rsvg-convert", "-w", str(width), "-h", str(height), "-f", "png"],
        input=svg_text.encode("utf-8"),
        capture_output=True,
        check=True,
    )
    return Image.open(io.BytesIO(done.stdout)).convert("RGBA")


def composite_svg(base_img, svg_text):
    overlay = _render_svg_rgba(svg_text, base_img.width, base_img.height)
    out = base_img.convert("RGBA")
    out.alpha_composite(overlay)
    return out.convert("RGB")


def render_still(world, camera, option, width=960, height=720, supersample=2, points_3d=None):
    """2× 超采样渲染棚拍静图，并同步返回指定 3D 点在输出分辨率下的精确投影坐标。"""
    studio_lighting(world)
    hi_w, hi_h = width * supersample, height * supersample
    world.model.vis.global_.offwidth = max(int(world.model.vis.global_.offwidth), hi_w)
    world.model.vis.global_.offheight = max(int(world.model.vis.global_.offheight), hi_h)
    with mujoco.Renderer(world.model, hi_h, hi_w) as renderer:
        renderer.update_scene(world.data, camera=camera, scene_option=option)
        rgb = renderer.render()
        projected = {}
        if points_3d:
            for key, xyz in points_3d.items():
                uv = project_3d(renderer, xyz, width, height)
                if uv is not None:
                    projected[key] = uv
    img = Image.fromarray(rgb)
    if supersample > 1:
        img = img.resize((width, height), Image.Resampling.LANCZOS)
    return img, projected


def make_camera(lookat, distance, azimuth, elevation):
    cam, opt = mujoco.MjvCamera(), mujoco.MjvOption()
    opt.geomgroup[3:5] = 0
    cam.lookat[:] = list(lookat)
    cam.distance = distance
    cam.azimuth = azimuth
    cam.elevation = elevation
    return cam, opt


def capture_replay_frames(record_path, camera_fn=None, width=480, height=360, sample_every=30, hold_end=14):
    """根据真实 record.jsonl 重放 MuJoCo 物理过程并按固定仿真步长抽帧。

    返回列表 [(sim_time, call_id, active_tool, PIL.Image), ...]。
    """
    _ensure_experiments_on_path()
    from harness.tool import call as tool_call

    lines = [json.loads(t) for t in Path(record_path).read_text(encoding="utf-8").splitlines() if t.strip()]
    start = lines[0]
    world = importlib.import_module("tasks." + start["task"]).World(start["seed"])
    package = importlib.import_module("robots." + start["robot"])
    robot = package.connect(world)
    tools = importlib.import_module("robots." + start["robot"] + ".tools").tools(robot)
    if (Path(package.__file__).parent / "lower.py").exists():
        tools = tools + importlib.import_module("robots." + start["robot"] + ".lower").tools(robot)

    if camera_fn is not None:
        view, show = camera_fn(world)
    else:
        view, show = world.view(close=True)
    world.model.geom("stand").rgba[3] = 0
    studio_lighting(world)
    world.model.vis.global_.offwidth = max(int(world.model.vis.global_.offwidth), width)
    world.model.vis.global_.offheight = max(int(world.model.vis.global_.offheight), height)

    frames = []
    state = {"steps": 0, "call_id": 0, "tool": "起始布局"}
    with mujoco.Renderer(world.model, height, width) as renderer:
        def snap(force=False):
            if force or state["steps"] % sample_every == 0:
                renderer.update_scene(world.data, camera=view, scene_option=show)
                frames.append((round(robot.now(), 2), state["call_id"], state["tool"], Image.fromarray(renderer.render())))

        def after_step():
            state["steps"] += 1
            snap(False)

        robot.after_step = after_step
        snap(True)
        for line in lines[1:]:
            rtype = line.get("type")
            if rtype == "action":
                state["tool"] = line["name"]
                getattr(robot, line["name"])(*line["arguments"])
            elif rtype == "decision":
                gap = line["time"] - robot.now()
                if gap > 1e-6:
                    robot.wait(gap)
            elif rtype == "tool_call" and line.get("result", {}).get("accepted"):
                if "id" in line:
                    state["call_id"] = line["id"]
                state["tool"] = line["name"]
                try:
                    tool_call(tools, line["name"], line["arguments"])
                except Exception:
                    pass
                snap(True)
        snap(True)
        last = frames[-1]
        for _ in range(hold_end):
            frames.append(last)
    return frames


def encode_mp4(images, out_path, fps=14, crf=24):
    """将 PIL RGB 帧序列编码为浏览器通用 H.264 MP4（yuv420p + faststart）。"""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    w, h = images[0].size
    if w % 2 or h % 2:
        w, h = w - (w % 2), h - (h % 2)
        images = [im.resize((w, h), Image.Resampling.LANCZOS) for im in images]

    with tempfile.TemporaryDirectory(prefix="so101-mp4-") as td:
        td = Path(td)
        for idx, im in enumerate(images):
            im.save(td / f"f_{idx:05d}.png")
        subprocess.run(
            [
                "ffmpeg", "-y", "-loglevel", "error",
                "-framerate", str(fps),
                "-i", str(td / "f_%05d.png"),
                "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-preset", "slow", "-crf", str(crf),
                "-movflags", "+faststart",
                str(out_path),
            ],
            check=True,
        )
    return out_path


def add_pause_badge(frame, label="定格"):
    """在定格视频帧顶栏右上角叠加与顶栏同色系的反色暂停徽章（#f1f5f9 底 + #181e24 图标与字），不引入额外色温。"""
    out = frame.copy()
    draw = ImageDraw.Draw(out)
    w = out.width
    badge_w, badge_h = 104, 32
    x1 = w - 14
    x0 = x1 - badge_w
    y0, y1 = 8, 8 + badge_h
    draw.rounded_rectangle([x0, y0, x1, y1], radius=8, fill=(241, 245, 249), outline=(255, 255, 255), width=1)
    bar_y0, bar_y1 = y0 + 8, y1 - 8
    draw.rectangle([x0 + 14, bar_y0, x0 + 20, bar_y1], fill=(24, 30, 36))
    draw.rectangle([x0 + 24, bar_y0, x0 + 30, bar_y1], fill=(24, 30, 36))
    draw.text((x0 + 40, y0 + 4), label, fill=(24, 30, 36), font=load_font(20))
    return out


def compose_single_frame(im, header_text, sub_text, header_h=98):
    """单栏视频帧：大字号高对比标题与说明统一放顶部双行栏（24px/22px），底部全留白防遮挡。"""
    w, h = im.size
    canvas = Image.new("RGB", (w, header_h + h), (24, 30, 36))
    canvas.paste(im, (0, header_h))
    draw = ImageDraw.Draw(canvas)
    font_head = load_font(24)
    font_sub = load_font(22)
    draw.rectangle([0, 0, w, header_h], fill=(24, 30, 36))
    draw.line([0, 48, w, 48], fill=(52, 62, 72), width=1)
    draw.line([0, header_h - 1, w, header_h - 1], fill=(70, 82, 94), width=1)
    draw.text((18, 11), header_text, fill=(255, 255, 255), font=font_head)
    draw.text((18, 60), sub_text, fill=(241, 245, 249), font=font_sub)
    return canvas


_compose_single_frame = compose_single_frame


def compose_side_by_side_frame(
    left_im,
    right_im,
    left_label,
    right_label,
    status_text,
    *,
    subtitle_on_top=True,
    header_h=98,
    footer_h=44,
):
    """双栏对比视频帧。

    默认 subtitle_on_top=True：将左右分栏标题与全局进度说明均放在大字号高对比顶部双行暗色栏
    （24px/22px），底部完全留白，避免浏览器 <video controls> 控制条遮挡字幕。
    """
    w_one, h_one = left_im.size
    gap = 4
    total_w = w_one * 2 + gap
    font_head = load_font(24)
    font_sub = load_font(22)

    if subtitle_on_top:
        canvas = Image.new("RGB", (total_w, header_h + h_one), (24, 30, 36))
        canvas.paste(left_im, (0, header_h))
        canvas.paste(right_im, (w_one + gap, header_h))
        draw = ImageDraw.Draw(canvas)
        draw.rectangle([0, 0, total_w, header_h], fill=(24, 30, 36))
        draw.line([0, 48, total_w, 48], fill=(52, 62, 72), width=1)
        draw.line([0, header_h - 1, total_w, header_h - 1], fill=(70, 82, 94), width=1)
        draw.text((16, 11), left_label, fill=(255, 255, 255), font=font_head)
        draw.text((w_one + gap + 16, 11), right_label, fill=(255, 255, 255), font=font_head)
        draw.text((16, 60), status_text, fill=(241, 245, 249), font=font_sub)
        return canvas

    # 兼容旧调用（底部字幕模式）
    top_h = 56
    canvas = Image.new("RGB", (total_w, top_h + h_one + footer_h), (32, 37, 41))
    canvas.paste(left_im, (0, top_h))
    canvas.paste(right_im, (w_one + gap, top_h))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle([0, 0, w_one, top_h], fill=(38, 44, 50))
    draw.rectangle([w_one + gap, 0, total_w, top_h], fill=(38, 44, 50))
    draw.text((16, 15), left_label, fill=(244, 246, 248), font=load_font(22))
    draw.text((w_one + gap + 16, 15), right_label, fill=(244, 246, 248), font=load_font(22))
    draw.rectangle([0, top_h + h_one, total_w, top_h + h_one + footer_h], fill=(26, 30, 34))
    draw.text((16, top_h + h_one + 11), status_text, fill=(230, 234, 238), font=load_font(19))
    return canvas


def _compose_side_by_side_frame(left_im, right_im, left_label, right_label, footer_text, header_h=56, footer_h=44):
    return compose_side_by_side_frame(
        left_im, right_im, left_label, right_label, footer_text,
        subtitle_on_top=False, header_h=header_h, footer_h=footer_h,
    )
