"""R1-7A 腕部 RGB 相机。用 Link7 安装位姿、针孔投影和独立的镜头畸变映射生成图像。"""
from functools import lru_cache
import json
import os
from math import cos, radians, sin
from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np

REFERENCE = "unitree-reference"
D405 = "d405"
PROFILES = (D405, REFERENCE, "v1")
DEFAULT = os.environ.get("R17A_WRIST_PROFILE", D405)
if DEFAULT not in (D405, REFERENCE):
    raise ValueError("R17A_WRIST_PROFILE 只能设为 d405 或 unitree-reference")
JR0002 = json.loads((Path(__file__).parent / "calibration/jr0002.json").read_text())


def calibration(profile):
    if profile == REFERENCE:
        return JR0002
    if profile != D405:
        raise ValueError(f"没有 {profile} 的标定数据")
    from dex1_mount import camera_pose
    return dict(JR0002, link7_from_camera=camera_pose().tolist(), profile=D405, mount="dex1",
                _notice="Simulated D405 on a modified Dex1-1 mount. JR0002 intrinsics and distortion only.")


CALIB = calibration(DEFAULT)
WIDTH, HEIGHT = CALIB["image_size"]
K = np.array(CALIB["K"])
FX, FY = K[0, 0], K[1, 1]
CX, CY = K[:2, 2]
# 在输出范围之外多画一圈，桶形畸变区也能采到有效像素。
PAD_X, PAD_Y = 80, 56


def vec(values):
    return " ".join(f"{n:.10g}" for n in values)


def attach(root, profile):
    if profile == "v1":
        angle = radians(29)
        ET.SubElement(root.find(".//body[@name='dex1_base_link']"), "camera", name="wrist",
                      pos=".05 0 -.073", fovy="76.52",
                      xyaxes=vec((0, 1, 0, sin(angle), 0, -cos(angle))))
        return
    # 标定相机 +x 向右、+y 向下、+z 向前。MuJoCo 的 +y 向上、−z 向前。
    T = np.array(calibration(profile)["link7_from_camera"])
    # principalpixel 从画幅中心向左、向上计，像素 (0, 0) 的中心在边界内半个像素。
    shift = (WIDTH/2 - .5 - CX, HEIGHT/2 - .5 - CY)
    ET.SubElement(root.find(".//body[@name='Link7']"), "camera", name="wrist",
                  pos=vec(T[:3, 3]), xyaxes=vec([*T[:3, 0], *-T[:3, 1]]),
                  resolution=vec((WIDTH, HEIGHT)), sensorsize=vec((WIDTH, HEIGHT)),
                  focalpixel=vec((FX, FY)), principalpixel=vec(shift))


def reference(model):
    return model.camera("wrist").bodyid[0] == model.body("Link7").id


def distort(x, y, calibration=CALIB):
    """归一化针孔坐标到畸变坐标，系数顺序 k1、k2、p1、p2、k3。"""
    k1, k2, p1, p2, k3 = calibration["dist"]
    r2 = x*x + y*y
    scale = 1 + r2*(k1 + r2*(k2 + r2*k3))
    return (x*scale + 2*p1*x*y + p2*(r2 + 2*x*x),
            y*scale + 2*p2*x*y + p1*(r2 + 2*y*y))


def undistort(u, v, calibration=CALIB):
    """给定输出像素中心，反求归一化针孔光线。只针对这份固定标定的视场。"""
    k = calibration["K"]
    a, b = (u - k[0][2])/k[0][0], (v - k[1][2])/k[1][1]
    x, y = a, b
    for _ in range(12):
        dx, dy = distort(x, y, calibration)
        x, y = x + (a - dx), y + (b - dy)
    return x, y


@lru_cache(maxsize=1)
def _sampling_grid():
    # 只在第一次生成参考相机图像时计算，运行物理实验无需构造图像映射。
    v, u = np.ogrid[:HEIGHT, :WIDTH]
    x, y = undistort(u, v)
    # 离屏缓冲区用方形像素和统一焦距 FY。反向采样时同时补偿 FX 和 FY 的差异。
    x, y = x*FY + CX + PAD_X, y*FY + CY + PAD_Y
    w, h = buffer_size(REFERENCE)
    if x.min() < 0 or y.min() < 0 or x.max() >= w-1 or y.max() >= h-1:
        raise ValueError("腕部相机离屏范围不足")
    ix, iy = x.astype(np.int32), y.astype(np.int32)
    return ix, iy, (x-ix).astype("f")[..., None], (y-iy).astype("f")[..., None]


def buffer_size(profile):
    if profile in (REFERENCE, D405):
        return WIDTH + 2*PAD_X, HEIGHT + 2*PAD_Y
    return WIDTH, HEIGHT


def render_wrist(renderer, data):
    """输入为匹配 buffer_size 的 MuJoCo RGB 渲染器，返回 1280 × 720 的 RGB 数组。"""
    renderer.update_scene(data, camera="wrist")
    if not reference(data.model):
        return renderer.render()
    w, h = buffer_size(REFERENCE)
    if (renderer.width, renderer.height) != (w, h):
        raise ValueError("请按 buffer_size 创建腕部渲染器")
    # 保持主点位置，向四周对称扩展视锥。update_scene 每帧重建投影。
    for cam in renderer.scene.camera:
        unit = cam.frustum_near / FY
        cam.frustum_top = (CY + .5 + PAD_Y)*unit
        cam.frustum_bottom = cam.frustum_top - h*unit
        cam.frustum_width = w/2*unit
        cam.frustum_center = (WIDTH/2 - CX - .5)*unit
    rgb = renderer.render()
    x, y, a, b = _sampling_grid()
    top = rgb[y, x]*(1-a) + rgb[y, x+1]*a
    bottom = rgb[y+1, x]*(1-a) + rgb[y+1, x+1]*a
    return np.rint(top*(1-b) + bottom*b).astype(np.uint8)
