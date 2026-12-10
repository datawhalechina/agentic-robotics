"""传送带：和叠积木是同一个场景、同一条指令，只多一条带子，红色积木开头在带子上，跟着带子走。

这是“任务这一份”。带子沿 y 方向，在机械臂的前方，朝 -y 走，默认每秒 1 厘米。绿色和蓝色积木在带子以外，不会动。
带子是仿真环境里一块真的在动的板，很长也很重，积木靠摩擦跟着它走。
红色积木在动，几秒以前测得的位置不能照样用：LIMITS 给出它的位置过多久算过时，建状态时传进去。
"""
import math
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from robots import gripper
from tasks import stack
from tasks.stack import COLOURS, HALF, INSTRUCTION  # noqa: F401  指令和积木都和叠积木相同

ROBOTS = ("gripper",)             # 这个任务建在哪几台机器人的模型上
LANE, WIDTH, TOP = 0.225, 0.060, 0.002   # 带子中线的 x 坐标，带子的宽度，带子表面的高度
SPEED = 0.01                      # 带子的速度，米每秒
START = (0.10, 0.13)              # 红色积木开头的 y 坐标
DRIFT = 0.005                     # 位置差了这么多，就不能照样用
MAX_AGE = 10.0                    # 做一个决定用的时间超过这么多秒，这个决定就不执行
FLOW = "stack_flow"               # 由代码做决定时用叠积木的流程


def limits(speed=SPEED):
    """各个对象的位置过多久算过时，建状态时传进去。红色积木跟着带子走，默认的速度下是 0.5 秒。"""
    return {"red_block": DRIFT / speed} if speed else {}


def layout(seed):
    """按种子抽取一个起始布局。红色积木在带子上，绿色和蓝色积木按叠积木的规则抽取，但要在带子靠机械臂的一侧。"""
    rng = np.random.default_rng(seed)
    red = (LANE, rng.uniform(*START), rng.uniform(-math.pi, math.pi))
    c = s = math.sqrt(0.5)
    while True:
        blocks, ok = {}, True
        for name in ("green", "blue"):
            r, a = rng.uniform(*stack.BAND), rng.uniform(-stack.SECTOR, stack.SECTOR)
            x, y, yaw = r * math.cos(a), r * math.sin(a), rng.uniform(-math.pi, math.pi)
            blocks[name] = (x, y, yaw)
            dx, dy = x - stack.MAT_CENTRE[0], y - stack.MAT_CENTRE[1]
            ok &= abs(dx * c + dy * s) <= stack.MAT_HALF[0] - stack.MARGIN and abs(-dx * s + dy * c) <= stack.MAT_HALF[1] - stack.MARGIN
            ok &= math.hypot(x - stack.STAND[0], y - stack.STAND[1]) >= stack.STAND_CLEAR
            ok &= x <= LANE - stack.SPACING
        ok &= math.dist(blocks["green"][:2], blocks["blue"][:2]) >= stack.SPACING
        if ok:
            return {"red": red, **blocks}


class World(stack.World):
    """仿真环境：叠积木的场景加上一条带子。speed 是带子的速度，单位是米每秒。"""

    def __init__(self, seed, speed=SPEED):
        self.seed, self.speed = seed, speed
        self.model = mujoco.MjModel.from_xml_string(_scene())
        self.data = mujoco.MjData(self.model)
        self.data.qpos[:5] = self.data.ctrl[:5] = gripper.REST
        self.data.qpos[5] = self.data.ctrl[5] = gripper.OPEN
        for name, (x, y, yaw) in layout(seed).items():
            z = HALF + (TOP if name == "red" else 0.0)
            self.data.joint(name + "_block").qpos[:] = [x, y, z, math.cos(yaw / 2), 0, 0, math.sin(yaw / 2)]
        self.data.joint("belt").qvel[0] = -speed
        self.data.joint("red_block").qvel[1] = -speed
        mujoco.mj_forward(self.model, self.data)


def _scene():
    """在叠积木的场景里加一条带子，返回场景的 XML。带子只能沿 y 方向滑动，和地面、桌垫之间不计算接触。"""
    root = ET.fromstring(stack._scene())
    body = ET.SubElement(root.find("worldbody"), "body", name="belt", pos="%g 0 %g" % (LANE, TOP / 2))
    ET.SubElement(body, "joint", name="belt", type="slide", axis="0 1 0")
    ET.SubElement(body, "geom", name="belt", type="box", size="%g 4 %g" % (WIDTH / 2, TOP / 2), rgba=".55 .57 .55 1", mass="5000")
    contact = root.find("contact")
    if contact is None:
        contact = ET.SubElement(root, "contact")
    ET.SubElement(contact, "exclude", body1="world", body2="belt")
    return ET.tostring(root, encoding="unicode")
