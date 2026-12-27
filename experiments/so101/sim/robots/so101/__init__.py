"""SO-101：仿真环境里的一台机械臂，末端装有夹爪。

这是“机器人这一份”。它向别处提供四样东西：连接机械臂的函数 connect()，取观测的函数 observe()，取时间的函数 now()，以及几个动作。
另有用相机定位物体的 locate()，工具 locate 用它。
脚本用 connect() 取得机械臂，不直接使用下面的 Arm。实验 2 起用到的工具和前提在同一目录的 tools.py 里。
长度的单位是米，角度的单位是弧度，时间的单位是秒。
实验 4 起每个动作可以带一个时限 limit：超过这么多秒动作还没有做完，就让机械臂停在当时的位置，并抛出 TimedOut。
实验 6 起另有下层用的几项：每个控制周期调用一次的函数 control，朝目标走一个控制周期的 servo() 和竖直升降的 lift()，
保持姿态的 hold()，读夹指上接触力的 touch()，读闭合方向的 heading()。另有 wait()，让时间过去而不发新的指令。
"""
import math
from contextlib import contextmanager
from pathlib import Path

import mujoco
import numpy as np

MODEL = Path(__file__).resolve().parents[4] / "models" / "robotstudio_so101" / "so101.xml"

REST = [0.0, -1.0, 0.8, 1.3, -2.0]  # 收起时五个关节的角度
OPEN, CLOSE = 0.75, 0.10            # 夹爪张开和闭合时给关节的指令
HALF_GAP = 0.018                    # 夹持点到固定夹指的距离
SPEED = 0.10                        # 夹持点移动的速度，米每秒
PAUSE = 0.25                        # 每次移动之后等待的时间
GRIP_TIME = 0.6                     # 夹爪张开或者闭合所用的时间
PERIOD = 0.02                       # 控制周期：下层每隔这么久运行一次，也就是每秒 50 次


class Unreachable(RuntimeError):
    """目标位置超出了机械臂在夹爪竖直时能够到达的范围。"""


class TimedOut(RuntimeError):
    """动作超过了时限，机械臂已经停在当时的位置。"""


def connect(world):
    """连接仿真环境里的这台机械臂，返回可以取观测和执行动作的对象。"""
    return Arm(world)


class Arm:
    def __init__(self, world):
        self.model, self.data = model, data = world.model, world.data
        self._world = world      # 只有 locate 用到：相机和被定位的物体都在仿真环境里
        self._probe = mujoco.MjData(model)
        self._gripper = model.body("gripper").id
        self._steps_per_second = round(1 / model.opt.timestep)
        self.after_step = None   # 每走一个时间步调用一次，把过程录成动画时使用
        self._deadline = None    # 正在执行的动作最晚到什么时刻，没有时限时为 None
        self.control = None      # 每个控制周期调用一次，下层接在这里
        self._every = round(PERIOD * self._steps_per_second)   # 一个控制周期是几个时间步
        self._count = 0          # 已经走过的时间步数
        self._setpoint = None    # servo 用的设定点
        self._fingers = {self._gripper, model.body("moving_jaw_so101_v1").id}
        # 夹持点：两个夹指之间、离固定夹指 HALF_GAP 的一点，高度和夹指的尖端相同
        probe = self._probe
        probe.qpos[5] = 0.22
        mujoco.mj_forward(model, probe)
        rot = probe.xmat[self._gripper].reshape(3, 3)
        fixed = rot.T @ (probe.geom("fixed_jaw_sph_tip2").xpos - probe.xpos[self._gripper])
        moving = rot.T @ (probe.geom("moving_jaw_sph_tip2").xpos - probe.xpos[self._gripper])
        closing = moving - fixed
        closing[2] = 0.0
        self._closing = closing / np.linalg.norm(closing)   # 闭合的方向，在夹爪自己的坐标系里
        self._point = fixed + HALF_GAP * self._closing      # 夹持点，在夹爪自己的坐标系里

    # ---- 观测和时间 ------------------------------------------------------------------------------------
    def now(self):
        return float(self.data.time)

    def observe(self):
        """机器人自己知道的状态：夹持点的位置和两个夹指之间的宽度。"""
        return {
            "gripper_position": [round(float(v), 4) for v in self._where(self.data)[0]],
            "gripper_width": round(self._width(), 4),
        }

    def locate(self, name):
        """用相机定位一个物体，返回它的位置和朝向。相机看不见它时返回 None。

        这台仿真机器人在看得见时直接取仿真环境里的位置，没有做图像识别。
        """
        return self._world.block(name) if self._world.sees(name) else None

    # ---- 动作 ------------------------------------------------------------------------------------------
    def set_gripper(self, state, limit=None):
        """张开（"open"）或者闭合（"close"）夹爪，返回动作结束时两个夹指之间的宽度。"""
        with self._within(limit):
            self.data.ctrl[5] = {"open": OPEN, "close": CLOSE}[state]
            self._wait(GRIP_TIME)
        return round(self._width(), 4)

    def move_gripper(self, x, y, z, yaw=None, limit=None):
        """把夹持点移到 (x, y, z)，夹爪保持竖直。yaw 是闭合方向和 x 轴的夹角，不给就保持现在的方向。

        路线绕着底座走：到底座的距离、方向和高度都均匀地变化。返回动作结束时离目标还有多远。
        """
        start, target = self._where(self.data)[0], np.array([x, y, z], dtype=float)
        r0, r1 = math.hypot(start[0], start[1]), math.hypot(x, y)
        a0, a1 = math.atan2(start[1], start[0]), math.atan2(y, x)
        length = abs(a1 - a0) * (r0 + r1) / 2 + abs(r1 - r0) + abs(z - start[2])
        pieces = max(1, round(length / 0.015))
        self._probe.qpos[:] = self.data.qpos
        self._solve(target, yaw)    # 目标本身无法到达时立刻报错，不出发
        self._probe.qpos[:] = self.data.qpos
        waiting = 0.0
        with self._within(limit):
            for i in range(1, pieces + 1):
                s = i / pieces
                r, a = r0 + (r1 - r0) * s, a0 + (a1 - a0) * s
                waiting += length / pieces / SPEED
                try:
                    joints = self._solve([r * math.cos(a), r * math.sin(a), start[2] + (z - start[2]) * s], yaw)
                except Unreachable:
                    if i == pieces:
                        raise           # 目标本身无法到达
                    continue            # 途中的一点无法到达，跳过它，直接去下一点
                self._ramp(joints, waiting)
                waiting = 0.0
            self._wait(PAUSE)
        return round(float(np.linalg.norm(self._where(self.data)[0] - target)), 4)

    def reachable(self, x, y, z, yaw=None):
        """夹爪竖直时能否到达 (x, y, z)。只作计算，机械臂不动。"""
        self._probe.qpos[:] = self.data.qpos
        try:
            self._solve([x, y, z], yaw)
        except Unreachable:
            return False
        return True

    def rest(self, limit=None):
        """把机械臂收回到底座旁边。"""
        with self._within(limit):
            self._ramp(np.array(REST), 1.5)
            self._wait(PAUSE)
        return "ok"

    # ---- 实验 6 起：下层用的几样 ------------------------------------------------------------------------
    def wait(self, seconds):
        """让时间过去 seconds 秒。这期间不发新的指令，下层照常运行。"""
        self._wait(seconds)

    def servo(self, target, yaw=None, speed=SPEED):
        """让夹持点朝 target 走一个控制周期，夹爪保持竖直。每个控制周期调用一次。

        做法是让一个设定点以 speed 朝目标移动，每个周期求一次它的逆解，作为这个周期给五个关节的指令。
        设定点和 move_gripper 一样绕着底座走：到底座的距离、方向和高度都均匀地变化。设定点到不了时指令不变，返回 False。
        """
        point = np.array(self._where(self.data)[0]) if self._setpoint is None else self._setpoint
        r0, r1 = math.hypot(point[0], point[1]), math.hypot(target[0], target[1])
        a0, a1 = math.atan2(point[1], point[0]), math.atan2(target[1], target[0])
        length = abs(a1 - a0) * (r0 + r1) / 2 + abs(r1 - r0) + abs(target[2] - point[2])
        if length > 1e-9:
            s = min(1.0, speed * PERIOD / length)
            r, a = r0 + (r1 - r0) * s, a0 + (a1 - a0) * s
            point = np.array([r * math.cos(a), r * math.sin(a), point[2] + (target[2] - point[2]) * s])
        self._probe.qpos[:] = self.data.qpos
        self._probe.qpos[:5] = self.data.ctrl[:5]   # 从上一个周期的指令算起，逆解不会在两个解之间来回跳
        try:
            joints = self._solve(point, yaw)
        except Unreachable:
            return False
        self._setpoint = point
        self.data.ctrl[:5] = joints
        return True

    def lift(self, z, speed=SPEED):
        """让夹持点竖直地朝高度 z 走一个控制周期，水平位置保持在设定点现在的位置。"""
        point = np.array(self._where(self.data)[0]) if self._setpoint is None else self._setpoint
        return self.servo([point[0], point[1], z], speed=speed)

    def heading(self):
        """夹爪闭合的方向和 x 轴的夹角。"""
        return float(self._where(self.data)[1])

    def hold(self):
        """保持现在的姿态：把五个关节的指令设成它们现在的角度。夹爪的指令不变。"""
        self.data.ctrl[:5] = self.data.qpos[:5]
        self._setpoint = None

    def touch(self):
        """夹指上的接触力，单位是牛：两个夹指和机械臂以外的物体之间各处接触的法向力之和。

        这台仿真机器人读的是仿真环境对接触的计算结果，真实的机械臂要用夹指上的力传感器或者电机的电流。
        """
        model, data, total, force = self.model, self.data, 0.0, np.zeros(6)
        arm = model.body_rootid[self._gripper]
        for i in range(data.ncon):
            first, second = (int(model.geom_bodyid[g]) for g in (data.contact[i].geom1, data.contact[i].geom2))
            other = second if first in self._fingers else first
            if (first in self._fingers) != (second in self._fingers) and model.body_rootid[other] != arm:
                mujoco.mj_contactForce(model, data, i, force)
                total += abs(float(force[0]))
        return total

    # ---- 内部 ------------------------------------------------------------------------------------------
    def _where(self, data):
        """夹持点的位置，以及闭合方向和 x 轴的夹角。"""
        rot = data.xmat[self._gripper].reshape(3, 3)
        closing = rot @ self._closing
        return data.xpos[self._gripper] + rot @ self._point, math.atan2(closing[1], closing[0])

    def _width(self):
        gap = self.data.geom("moving_jaw_sph_tip2").xpos - self.data.geom("fixed_jaw_sph_tip2").xpos
        return float(np.linalg.norm(gap))

    @contextmanager
    def _within(self, limit):
        """给一个动作设时限。到了时限就让五个关节停在当时的位置，等机械臂停稳，再抛出 TimedOut。"""
        self._deadline = None if limit is None else self.data.time + limit
        try:
            yield
        except TimedOut:
            self._deadline = None
            self.data.ctrl[:5] = self.data.qpos[:5]
            self._wait(PAUSE)
            raise TimedOut(f"超过了 {limit:g} 秒的时限，机械臂停在了当时的位置") from None
        finally:
            self._deadline = None

    def _step(self):
        if self._deadline is not None and self.data.time >= self._deadline:
            raise TimedOut
        if self.control and self._count % self._every == 0:
            self.control()
        self._count += 1
        mujoco.mj_step(self.model, self.data)
        if self.after_step:
            self.after_step()

    def _wait(self, seconds):
        for _ in range(round(seconds * self._steps_per_second)):
            self._step()

    def _ramp(self, joints, seconds):
        start = self.data.ctrl[:5].copy()
        steps = max(1, round(seconds * self._steps_per_second))
        for k in range(1, steps + 1):
            self.data.ctrl[:5] = start + (joints - start) * k / steps
            self._step()

    def _solve(self, target, yaw):
        """逆运动学：求五个关节的角度，使夹持点到达 target，夹爪竖直，闭合方向沿 yaw。

        先从机械臂现在的姿态算起。算不出来时，换一个夹爪朝下的姿态，或者把手腕转半圈，再算一次。
        """
        model, probe = self.model, self._probe
        target = np.array(target, dtype=float)
        low, high = model.jnt_range[:5, 0], model.jnt_range[:5, 1]
        now = probe.qpos[:5].copy()
        down = np.array([now[0], 0.2, 0.0, 1.4, now[4]])
        starts = [now, down] + [np.r_[down[:4], now[4] + half] for half in (-math.pi, math.pi) if low[4] <= now[4] + half <= high[4]]
        jacp, jacr = np.zeros((3, model.nv)), np.zeros((3, model.nv))
        for start in starts:
            probe.qpos[:5] = start
            for _ in range(400):
                mujoco.mj_forward(model, probe)
                point, angle = self._where(probe)
                up = probe.xmat[self._gripper].reshape(3, 3)[:, 2]
                turn = 0.0 if yaw is None else (yaw - angle + math.pi / 2) % math.pi - math.pi / 2
                error = np.r_[target - point, 0.2 * np.cross(up, [0, 0, 1])[:2], 0.2 * turn]
                if np.linalg.norm(error) < 1e-6:
                    break
                mujoco.mj_jac(model, probe, jacp, jacr, point, self._gripper)
                jac = np.vstack([jacp[:, :5], 0.2 * jacr[:, :5]])
                step = jac.T @ np.linalg.solve(jac @ jac.T + 1e-6 * np.eye(6), error)
                probe.qpos[:5] = np.clip(probe.qpos[:5] + np.clip(step, -0.08, 0.08), low, high)
            if np.linalg.norm(target - point) <= 0.001 and up[2] >= 0.999 and abs(turn) <= 0.02:
                return probe.qpos[:5].copy()
        raise Unreachable(f"无法到达 ({target[0]:.3f}, {target[1]:.3f}, {target[2]:.3f})")
