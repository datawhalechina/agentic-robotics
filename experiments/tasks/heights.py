"""不同高度的任务：和叠积木是同一个场景、同一条指令，只是绿色积木的高度各回合不同。

这是“任务这一份”。绿色积木的宽和长不变，高度按种子从 HEIGHTS 里取一个，其余和叠积木相同。
叠积木的流程里有几个数是按绿色积木高 32 毫米写的，这个任务用来看它们在别的高度上是否还对。
"""
import math
import xml.etree.ElementTree as ET

import mujoco

from robots import gripper
from tasks import stack
from tasks.stack import COLOURS, HALF, INSTRUCTION  # noqa: F401  指令和积木都和叠积木相同

ROBOTS = ("gripper",)             # 这个任务建在哪几台机器人的模型上
HEIGHTS = (0.016, 0.024, 0.032, 0.040, 0.048)   # 绿色积木的几种高度，单位是米
FLOW = "place_flow"               # 由代码做决定时用的流程：放下的一段用技能 place-block


def height(seed):
    """这个种子的绿色积木有多高。种子除以 5 的余数依次对应 HEIGHTS 里的五种高度。"""
    return HEIGHTS[seed % len(HEIGHTS)]


class World(stack.World):
    """仿真环境：叠积木的场景，绿色积木换成这个种子的高度。起始布局和叠积木相同。"""

    def __init__(self, seed):
        self.seed, self.base = seed, height(seed)
        self.model = mujoco.MjModel.from_xml_string(_scene(self.base))
        self.data = mujoco.MjData(self.model)
        self.data.qpos[:5] = self.data.ctrl[:5] = gripper.REST
        self.data.qpos[5] = self.data.ctrl[5] = gripper.OPEN
        for name, (x, y, yaw) in stack.layout(seed).items():
            z = self.base / 2 if name == "green" else HALF
            self.data.joint(name + "_block").qpos[:] = [x, y, z, math.cos(yaw / 2), 0, 0, math.sin(yaw / 2)]
        mujoco.mj_forward(self.model, self.data)


def _scene(base):
    """把叠积木的场景里绿色积木的高度改成 base，返回场景的 XML。"""
    root = ET.fromstring(stack._scene())
    root.find(".//geom[@name='green_block']").set("size", "%g %g %g" % (HALF, HALF, base / 2))
    return ET.tostring(root, encoding="unicode")
