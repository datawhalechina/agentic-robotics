"""R1-7A 单臂，固定向下抓取。长度用米，角度用弧度。"""
from functools import lru_cache
import xml.etree.ElementTree as ET

import mujoco as mj
import numpy as np

from assets import check

# Dex1 基座的 x 轴指向桌面，两指沿世界坐标的 x 轴开合。
DOWN = np.array([[0., -1, 0], [0, 0, 1], [-1, 0, 0]])
OPEN, CLOSED = .020, -.017
HIGH, LOW = .208, .150  # 上游 ee 在夹爪基座，指尖在它下方约 143 mm


def scene():
    model_dir = check()
    root = ET.parse(model_dir / "scene.xml").getroot()
    for tag in root.findall("include") + root.findall("keyframe"):
        root.remove(tag)  # 用单个自由物体替换上游的六个方块和碗
    root.find("compiler").set("meshdir", str(model_dir / "meshes"))
    for body in root.iter("body"):
        body.set("gravcomp", "1")
    root.find(".//default[@class='dex1']/position").set("kp", "500")
    root.find(".//material[@name='groundplane']").set("reflectance", "0")
    root.find(".//site[@name='ee']").set("rgba", "0 0 0 0")
    world = root.find("worldbody")
    world.append(ET.fromstring("""
        <body name="red" pos="0.12 -0.21 0.016">
          <freejoint name="free"/>
          <geom name="block" type="box" size=".016 .036 .016" rgba=".96 .105 .035 1"
                mass=".035" contype="4" conaffinity="3" friction="1 0.01 0.001"
                solref=".004 1" condim="4"/>
        </body>"""))
    world.append(ET.fromstring("""
        <geom name="goal" type="box" size=".04 .058 .0001" pos=".24 -.16 0"
              contype="0" conaffinity="0" rgba=".08 .73 .52 1"/>"""))
    return mj.MjModel.from_xml_string(ET.tostring(root, encoding="unicode"))


@lru_cache(maxsize=1)
def kinematics():
    """从厂商本体提取关节链。正逆解均不需要任务场景、相机或物体。"""
    source = ET.parse(check() / "scene.xml")
    root = ET.fromstring('<mujoco><compiler angle="radian" balanceinertia="true"/></mujoco>')
    base = source.find("worldbody/body[@name='base_link']")
    for body in base.iter("body"):
        body.attrib.pop("childclass", None)
        for geom in body.findall("geom"):
            body.remove(geom)
    ET.SubElement(root, "worldbody").append(base)
    return mj.MjModel.from_xml_string(ET.tostring(root, encoding="unicode"))


def solve(model, start, xyz, orientation=DOWN):
    """阻尼最小二乘逆解。试算在独立的 MjData 里进行，不改变正在运行的场景。"""
    scratch = mj.MjData(model)
    jac = np.zeros((6, model.nv))
    q = np.array(start)
    for _ in range(100):
        scratch.qpos[:7] = q
        mj.mj_forward(model, scratch)
        ee = scratch.site("ee")
        rotation = ee.xmat.reshape(3, 3)
        delta = np.r_[xyz - ee.xpos, np.cross(rotation.T, orientation.T).sum(axis=0) / 2]
        if np.linalg.norm(delta) < 1e-5 and np.linalg.norm(rotation - orientation) < 1e-4:
            return q
        mj.mj_jacSite(model, scratch, jac[:3], jac[3:], model.site("ee").id)
        j = jac[:, :7]
        change = j.T @ np.linalg.solve(j @ j.T + .0003 * np.eye(6), delta)
        q = np.clip(q + change / max(1, np.linalg.norm(change) / .15), *model.jnt_range[:7].T)
    raise ValueError("在关节范围内没有找到目标姿态的逆解")


class DownwardArm:
    """固定朝下的运动控制。不同任务各自提供初始场景和闭爪目标。"""
    def __init__(self, model, data, capture=None, closed=CLOSED, ik_model=None):
        self.model, self.data, self.capture = model, data, capture
        self.ik_model = model if ik_model is None else ik_model
        self.commands = None  # 可选，逐个控制周期留存驱动目标
        self.closed = closed
        # 每 2 ms 更新一次目标。长方块场景每次走一步，马克笔场景每次走四步。
        self.substeps = round(.002 / model.opt.timestep)
        if self.substeps < 1 or not np.isclose(self.substeps * model.opt.timestep, .002):
            raise ValueError("仿真步长须整除 2 ms")
        d = self.data
        q = solve(self.ik_model, [.7, 2.45, 1.8, -1., -.7, -.15, -1.42], [.16, -.19, HIGH])
        d.qpos[:9] = [*q, OPEN, OPEN]
        d.ctrl[:] = d.qpos[:9]
        mj.mj_step(model, d, nstep=100 * self.substeps)
        self.trace = []
        self.sample_every = 10
        self.sample_seconds = self.sample_every * self.substeps * model.opt.timestep

    def now(self):
        return self.data.time

    def drive(self, target):
        d = self.data
        start = d.ctrl.copy()
        for i in range(530):
            blend = (1 - np.cos(np.pi * min(i / 349, 1))) / 2
            d.ctrl[:] = start + blend * (target - start)
            if self.commands is not None:
                self.commands.append(d.ctrl.copy())
            mj.mj_step(self.model, d, nstep=self.substeps)
            if (i + 1) % self.sample_every == 0:
                self.trace.append(d.qpos.copy())
                if self.capture and i % 50 == 49:
                    self.capture(d)
        mj.mj_forward(self.model, d)
        return {}

    def move(self, x, y, z):
        q = solve(self.ik_model, self.data.ctrl[:7], [x, y, z])
        return self.drive(np.r_[q, self.data.ctrl[7:9]])

    def grip(self, state):
        slide = OPEN if state == "open" else self.closed
        return self.drive(np.r_[self.data.ctrl[:7], slide, slide])


class Arm(DownwardArm):
    """原长方块搬运对照。"""
    def __init__(self, model, seed, capture=None):
        d = mj.MjData(model)
        d.joint("free").qpos[:2] += np.random.default_rng(seed).uniform(-.015, .015, 2)
        super().__init__(model, d, capture)

    def observe(self):
        d = self.data
        return dict(ee=d.site("ee").xpos.tolist(), fingers=d.qpos[7:9].tolist(),
                    block=d.body("red").xpos.tolist(), goal=d.geom("goal").xpos[:2].tolist())
