"""把独立的马克笔场景装到 R1-7A 上，配置机械臂初始姿态和腕部相机。"""
from dataclasses import replace
from pathlib import Path
import xml.etree.ElementTree as ET

import wrist_camera as wrist
from assets import check, marker_library

marker_library()
from simulation_assets.scenes.marker_sort import scene
from simulation_assets.objects.markers import vec, visual


# 离桌观察姿态，不改厂商关节或驱动增益。
HOME = (1.34, 2.29, 2.5, -1.18, -.49, -.41, -1.52, .023, .023)


def build(config, wrist_profile=wrist.DEFAULT, *, cover=False):
    directory = check()
    root = ET.parse(directory / "scene.xml").getroot()
    for elem in root.findall("include") + root.findall("keyframe"):
        root.remove(elem)
    root.find("compiler").set("meshdir", str(directory / "meshes"))
    for body in root.iter("body"):
        body.set("gravcomp", "1")
    root.find(".//site[@name='ee']").set("rgba", "0 0 0 0")
    for geom in root.findall(".//geom[@material]"):
        if geom.get("mesh", "").startswith("Dex1_finger"):
            geom.attrib.pop("material")
            geom.set("rgba", ".11 .14 .17 1")
    wrist.attach(root, wrist_profile)
    for parent, tags in [("worldbody", ("light", "camera", "geom")),
                         ("asset", ("texture", "material[@name='groundplane']"))]:
        for tag in tags:
            for elem in root.find(parent).findall(tag):
                root.find(parent).remove(elem)
    root.set("model", "marker_sort")
    # The asset library assigns each pen a home cell. An extra desk pen has none.
    capacity = config.dims.rows * config.dims.cols
    if len(config.pens) == capacity + 1 and config.loose and config.loose[-1][0] == capacity:
        base = replace(config, pens=config.pens[:-1], loose=config.loose[:-1])
        files = scene.populate(root, base, wrist.buffer_size(wrist_profile))
        _, x, y, angle = config.loose[-1]
        a = scene.radians(angle) / 2
        q = tuple(v / scene.sqrt(2) for v in (-scene.sin(a), scene.cos(a), scene.sin(a), scene.cos(a)))
        d = config.dims
        scene.marker(root.find("worldbody"), root.find("asset"), files, d, f"pen{capacity:02d}",
                     *config.pens[-1], (x, y, max(d.cap, d.barrel)/2 + .25), q)
    else:
        files = scene.populate(root, config, wrist.buffer_size(wrist_profile))
    if cover:
        # A visual-only plate on the case, centered 2 mm above the cap plane.
        (loose,) = config.loose
        dims = config.dims
        x, y = dims.slot(loose[0])
        visual(root.find(".//body[@name='case']"), (x, y, dims.base + dims.length + 2),
               (10, 10, 1), name="slot_cover", rgba=".5 .5 .5 1")
    if wrist_profile == wrist.D405:
        import wrist_housing
        # 机械臂 STL 留在缓存里，相机的分色网格随导出的 scene.xml 一起保存。
        directory = Path(root.find("compiler").attrib.pop("meshdir"))
        for mesh in root.findall("asset/mesh[@file]"):
            mesh.set("file", str(directory / mesh.get("file")))
        wrist_housing.attach(root, files)
    # 显式保存 home，方便从导出的 XML 恢复关节角、指距和自由物体位姿。
    qpos = list(HOME)
    for body in root.findall("worldbody/body"):
        if body.find("freejoint") is not None:
            qpos.extend(map(float, (body.get("pos") + " " + body.get("quat")).split()))
    ET.SubElement(ET.SubElement(root, "keyframe"), "key", name="home",
                  qpos=vec(qpos), ctrl=vec(HOME))
    ET.indent(root)
    return ET.tostring(root, encoding="unicode"), files


def initial(model):
    return scene.initial(model, key="home")
