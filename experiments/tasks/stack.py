"""叠积木：桌垫上有红、绿、蓝三块积木，指令是“把红色的放到绿色的上面”。

这是“任务这一份”。一个种子对应一个起始布局。评分器在另一个目录里，这里不引用它。
"""
import math
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import mujoco
import numpy as np

from robots import gripper

INSTRUCTION = "把红色的放到绿色的上面"
ROBOTS = ("gripper",)             # 这个任务建在哪几台机器人的模型上
COLOURS = {"red": ".84 .33 .26", "green": ".38 .64 .44", "blue": ".28 .50 .76"}
HALF = 0.016                      # 积木边长的一半
MAT_CENTRE, MAT_HALF = (0.152, 0.046), (0.265, 0.195)   # 桌垫，绕竖直轴转了 45 度
CAMERA = (0.55, 0.0, 0.30)        # 相机，在机械臂正前方的斜上方
CAMERA_AT = (0.13, 0.0, 0.0)      # 相机对准的点
FOVY, ASPECT = 55, 4 / 3          # 相机上下方向的视场角，单位是度；画面的宽高比
STAND = (0.215, 0.215)            # 相机支架的底座
# 抽取起始布局的规则
BAND = (0.165, 0.205)             # 积木到机械臂底座的距离
SECTOR = math.radians(70)         # 积木相对正前方的方向，左右各这么多
MARGIN = 0.04                     # 到桌垫边缘的距离
STAND_CLEAR = 0.08                # 到相机支架的距离
SPACING = 0.065                   # 积木中心之间的距离


def layout(seed):
    """按种子抽取一个起始布局：三块积木各自的位置和朝向。"""
    rng = np.random.default_rng(seed)
    c = s = math.sqrt(0.5)
    while True:
        blocks, ok = {}, True
        for name in COLOURS:
            r, a = rng.uniform(*BAND), rng.uniform(-SECTOR, SECTOR)
            x, y, yaw = r * math.cos(a), r * math.sin(a), rng.uniform(-math.pi, math.pi)
            blocks[name] = (x, y, yaw)
            dx, dy = x - MAT_CENTRE[0], y - MAT_CENTRE[1]
            ok &= abs(dx * c + dy * s) <= MAT_HALF[0] - MARGIN and abs(-dx * s + dy * c) <= MAT_HALF[1] - MARGIN
            ok &= math.hypot(x - STAND[0], y - STAND[1]) >= STAND_CLEAR
        names = list(blocks)
        for i, first in enumerate(names):
            for second in names[i + 1:]:
                ok &= math.dist(blocks[first][:2], blocks[second][:2]) >= SPACING
        if ok:
            return blocks


class World:
    """仿真环境：机械臂、桌垫、三块积木和相机。"""

    def __init__(self, seed):
        self.seed = seed
        self.model = mujoco.MjModel.from_xml_string(_scene())
        self.data = mujoco.MjData(self.model)
        self.data.qpos[:5] = self.data.ctrl[:5] = gripper.REST
        self.data.qpos[5] = self.data.ctrl[5] = gripper.OPEN
        for name, (x, y, yaw) in layout(seed).items():
            self.data.joint(name + "_block").qpos[:] = [x, y, HALF, math.cos(yaw / 2), 0, 0, math.sin(yaw / 2)]
        mujoco.mj_forward(self.model, self.data)

    def block(self, name):
        """仿真环境里一块积木的真实位置和朝向。真实的机器人没有这个条件。"""
        x, y, z = (float(v) for v in self.data.body(name + "_block").xpos)
        rot = self.data.body(name + "_block").xmat.reshape(3, 3)
        return SimpleNamespace(x=x, y=y, z=z, yaw=math.atan2(rot[1, 0], rot[0, 0]))

    def sees(self, name):
        """相机能否看见一块积木。真实的机器人要从图像里判断，这里用几何关系代替。

        在积木朝上的一面取 9 个点。一个点在画面里，而且从相机到它的连线没有先碰到别的物体，就算看得见。
        看得见的点不少于 5 个，这块积木算看得见。
        """
        camera = self.data.cam("front")
        eye, axes = camera.xpos, camera.xmat.reshape(3, 3)     # 相机的三个轴依次指向画面的右方、上方和相机的后方
        body = self.data.body(name + "_block")
        rot = body.xmat.reshape(3, 3)
        up = int(np.argmax(np.abs(rot[2])))                     # 积木的哪一个轴最接近竖直，积木倒了以后会换
        first, second = (i for i in range(3) if i != up)
        half = self.model.geom(name + "_block").size            # 三个方向上边长的一半。积木是立方体时都等于 HALF
        top = body.xpos + math.copysign(half[up], rot[2, up]) * rot[:, up]
        limit, hit, count = math.tan(math.radians(FOVY) / 2), np.zeros(1, dtype=np.int32), 0
        for a in (-0.8, 0, 0.8):
            for b in (-0.8, 0, 0.8):
                line = top + a * half[first] * rot[:, first] + b * half[second] * rot[:, second] - eye
                right, above, depth = line @ axes[:, 0], line @ axes[:, 1], -(line @ axes[:, 2])
                inside = depth > 0 and abs(above) <= limit * depth and abs(right) <= limit * ASPECT * depth
                length = float(np.linalg.norm(line))
                reach = mujoco.mj_ray(self.model, self.data, eye, line / length, None, 1, -1, hit)
                blocked = 0 <= reach < length - 1e-4 and self.model.geom_bodyid[hit[0]] != body.id
                count += inside and not blocked
        return count >= 5

    def blocks(self):
        return {name: [round(v, 4) for v in (b.x, b.y, b.z)] for name in COLOURS for b in [self.block(name)]}

    def watch(self, robot):
        """记下机械臂对桌垫的最大压力，存在 self.pressed 里，单位是牛。只用来展示后果。"""
        self.pressed = 0.0
        model, data = self.model, self.data
        arm = model.body_rootid[model.body("gripper").id]

        def measure():
            for i in range(data.ncon):
                contact = data.contact[i]
                bodies = int(model.geom_bodyid[contact.geom1]), int(model.geom_bodyid[contact.geom2])
                if 0 in bodies and arm in (int(model.body_rootid[b]) for b in bodies):
                    force = np.zeros(6)
                    mujoco.mj_contactForce(model, data, i, force)
                    self.pressed = max(self.pressed, abs(float(force[0])))

        robot.after_step = measure

    def view(self, close=False):
        """画图用的镜头和显示选项。close 为真时镜头对着红色积木和绿色积木的中间，否则看到整个桌垫。"""
        camera, option = mujoco.MjvCamera(), mujoco.MjvOption()
        option.geomgroup[3:5] = 0   # 不画碰撞形状
        if close:   # 从两块积木的外侧朝机械臂的方向看
            red, green = self.block("red"), self.block("green")
            camera.lookat[:] = [(red.x + green.x) / 2, (red.y + green.y) / 2, 0.04]
            camera.distance, camera.elevation = 0.50, -38
            camera.azimuth = math.degrees(math.atan2(camera.lookat[1], camera.lookat[0])) + 180
            self.model.geom("stand").rgba[3] = 0   # 不画相机的支架，它有时正好挡在镜头前面
        else:
            camera.lookat[:] = [0.17, 0.03, 0.06]
            camera.distance, camera.azimuth, camera.elevation = 0.75, 135, -35
        return camera, option

    def save(self, path):
        """把仿真环境此刻的完整状态存成文件，供评分器读取。"""
        size = mujoco.mj_stateSize(self.model, mujoco.mjtState.mjSTATE_INTEGRATION)
        state = np.zeros(size)
        mujoco.mj_getState(self.model, self.data, state, mujoco.mjtState.mjSTATE_INTEGRATION)
        np.save(path, state)

    def load(self, path):
        mujoco.mj_setState(self.model, self.data, np.load(path), mujoco.mjtState.mjSTATE_INTEGRATION)
        mujoco.mj_forward(self.model, self.data)


def _scene():
    """在机械臂的模型上加入桌垫、积木和相机，返回场景的 XML。"""
    root = ET.parse(gripper.MODEL).getroot()
    root.find("compiler").set("meshdir", str(gripper.MODEL.parent / "assets"))
    hand = root.find(".//body[@name='gripper']")
    hand.remove(hand.find("body[@name='camera_mount']"))   # 本教程只用机械臂前方的一台相机
    asset, world = root.find("asset"), root.find("worldbody")
    for name, rgb in COLOURS.items():
        ET.SubElement(asset, "material", name=name, rgba=rgb + " 1")
    ET.SubElement(world, "light", pos="0 -1 2.5", dir=".1 .6 -1", directional="true")
    ET.SubElement(world, "geom", name="floor", type="plane", pos="0 0 -.01", size="2 2 .01", rgba=".93 .92 .88 1")
    ET.SubElement(world, "geom", name="mat", type="box", pos="%g %g -.005" % MAT_CENTRE, euler="0 0 .7854",
                  size="%g %g .005" % MAT_HALF, rgba=".87 .88 .83 1")
    ET.SubElement(world, "geom", name="stand", type="cylinder", pos="%g %g .15" % STAND, size=".0045 .15", rgba=".6 .62 .6 1")
    forward = np.subtract(CAMERA_AT, CAMERA)
    right = np.cross(forward, [0, 0, 1])
    ET.SubElement(world, "camera", name="front", pos="%g %g %g" % CAMERA, fovy=str(FOVY),
                  xyaxes="%g %g %g %g %g %g" % (*right, *np.cross(right, forward)))
    for name in COLOURS:
        body = ET.SubElement(world, "body", name=name + "_block", pos="0 0 %g" % HALF)
        ET.SubElement(body, "freejoint", name=name + "_block")
        ET.SubElement(body, "geom", name=name + "_block", type="box", size="%g %g %g" % (HALF, HALF, HALF), material=name, mass=".04")
    return ET.tostring(root, encoding="unicode")
