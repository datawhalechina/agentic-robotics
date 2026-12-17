"""I2RT 的 D405 外壳与宇树 Dex1-1 支架的课程改版。只用于显示，原始网格由 assets.py 校验。"""
import xml.etree.ElementTree as ET

import numpy as np

from assets import bracket_mesh, camera_mesh
from dex1_mount import POSITION, ROTATION
from wrist_camera import vec


def attach(root, files):
    """相机光心和外壳共用 Link7 上的位姿，保留渲染用的三种材质。"""
    link = root.find(".//body[@name='Link7']")
    cam = link.find("camera[@name='wrist']")
    axes = np.fromstring(cam.get("xyaxes"), sep=" ")
    axes[3:] *= -1
    # In the pinned binary STL, triangles 4592..8891 form the camera. Discard the YAM mount.
    raw = camera_mesh()
    faces = np.frombuffer(raw, offset=84, dtype=[("normal", "<3f"), ("v", "<9f"), ("attr", "<u2")])
    camera = faces[4592:8892]
    vertices = camera["v"].reshape(-1, 3, 3)
    glass = ((vertices[:, :, 2].min(axis=1) > -.0021)
             & (vertices[:, :, 2].min(axis=1) < -.0009)
             & (abs(vertices[:, :, 1]).max(axis=1) < .0051))
    for name, triangles, rgba, emission, specular, shininess in [
        ("wrist_bracket", None, ".32 .37 .42 1", "0", ".50", ".50"),
        ("wrist_housing", camera[~glass], ".10 .78 .60 1", ".10", ".15", ".30"),
        ("wrist_glass", camera[glass], ".02 .04 .05 1", "0", ".10", ".50"),
    ]:
        filename = name + ".stl"
        mesh = ET.SubElement(root.find("asset"), "mesh", name=name, file=filename, inertia="shell")
        if triangles is None:
            files[filename] = bracket_mesh()
            mesh.set("scale", ".001 .001 .001")
            pos, xyaxes = vec(POSITION), vec(ROTATION.T[:2].reshape(-1))
        else:
            files[filename] = raw[:80] + len(triangles).to_bytes(4, "little") + triangles.tobytes()
            pos, xyaxes = cam.get("pos"), vec(axes)
        ET.SubElement(root.find("asset"), "material", name=name, rgba=rgba, emission=emission,
                      specular=specular, shininess=shininess)
        ET.SubElement(link, "geom", name=name, type="mesh", mesh=name,
                      pos=pos, xyaxes=xyaxes, material=name,
                      mass="0", contype="0", conaffinity="0", group="1")
