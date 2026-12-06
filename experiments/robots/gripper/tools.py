"""夹爪的工具清单和前提。这是“机器人这一份”提供给 Harness 的内容。

长度的单位是米，角度的单位是弧度。坐标系以机械臂底座的中心为原点，x 轴指向正前方，z 轴竖直向上，
桌垫的表面是 z = 0。
实验 4 起另有两样：三个动作工具各有一个时限，其中两个带有判断效果的函数 verify。
实验 5 起另有 remember：每次调用之后，按调用的结果更新状态。
"""
import math
from dataclasses import replace

from harness.tool import NO_PARAMETERS, Tool
from robots.gripper import TimedOut

REACHED = 0.002              # 到目标的距离不超过这个值，算作到达
LOW, CLOSED = 0.040, 0.050   # 目标低于 LOW 算下降到了积木的高度，张开的宽度小于 CLOSED 算夹爪闭合
HELD = 0.028                 # 闭合以后的宽度大于这个值，算两指之间夹着物体
LIMITS = {"move_gripper": 8.0, "set_gripper": 2.0, "rest": 4.0}   # 各动作工具的时限（秒），按仿真时间计算
NEAR = 0.075                 # 夹爪下降到积木的高度时，离它不到这么远的积木可能被夹指碰动。夹爪张开时宽 0.072 米
UNDER = 0.020                # 离夹持点不到这么远的积木，是夹爪正对着的那一块
# 调用契约里的前提、使用和失败三项（第 2 章 2.2 节）。实验 3 起用到，只写进交给大模型的定义
CONTRACT = {
    "locate": {"failure": "visible 为 false 时，先把机械臂移开再定位。"},
    "move_gripper": {
        "requires": f"目标位置要在机械臂够得到的范围以内。夹爪闭合时不能下降到 {LOW} 米以下。",
        "usage": "位置指两个夹指尖端之间的一点。物体的位置用 locate 取得。这个工具只移动夹爪，张开和闭合用 set_gripper。",
        "failure": "accepted 为 false 时，按 reason 改了再调用。reached 为 false 时夹爪没有到达目标，不能当作已经到位。"},
}


def tools(robot):
    """这台机械臂提供的五个工具。"""

    def get_robot_state():
        seen = robot.observe()
        x, y, z = seen["gripper_position"]
        return {"x": x, "y": y, "z": z, "width": seen["gripper_width"]}

    def locate(color):
        block = robot.locate(color)
        if block is None:
            return {"visible": False}
        return {"x": block.x, "y": block.y, "z": block.z, "yaw": block.yaw}

    def move_gripper(x, y, z, yaw=None):
        error = robot.move_gripper(x, y, z, yaw, limit=LIMITS["move_gripper"])
        return {"reached": error <= REACHED, "position_error": error}

    def set_gripper(state):
        return {"width": robot.set_gripper(state, limit=LIMITS["set_gripper"])}

    def rest():
        robot.rest(limit=LIMITS["rest"])
        return {}

    offered = [
        Tool("get_robot_state", "返回夹爪现在的位置 x、y、z 和张开的宽度 width，单位是米。", NO_PARAMETERS, get_robot_state),
        Tool("locate", "用相机定位一块积木，返回积木中心的位置 x、y、z 和朝向 yaw。积木被挡住或者不在画面里时，只返回 visible 为 false。"
             "这台仿真机器人在看得见积木时直接取仿真环境里的位置，没有做图像识别。",
             {"type": "object",
              "properties": {"color": {"type": "string", "description": "积木的颜色", "enum": ["red", "green", "blue"]}},
              "required": ["color"]},
             locate),
        Tool("move_gripper", "把夹爪移到指定的位置，夹爪保持竖直向下。坐标系以机械臂底座的中心为原点，x 轴指向正前方，z 轴竖直向上，"
             "桌垫的表面是 z = 0。返回 reached（是否到达）和 position_error（到目标的距离，单位是米）。",
             {"type": "object",
              "properties": {
                  "x": {"type": "number", "description": "目标位置的 x 坐标", "unit": "米", "minimum": 0.05, "maximum": 0.30},
                  "y": {"type": "number", "description": "目标位置的 y 坐标", "unit": "米", "minimum": -0.25, "maximum": 0.25},
                  "z": {"type": "number", "description": "目标位置的高度", "unit": "米", "minimum": 0.01, "maximum": 0.10},
                  "yaw": {"type": "number", "description": "夹爪闭合的方向和 x 轴的夹角", "unit": "弧度",
                          "minimum": -3.1416, "maximum": 3.1416}},
              "required": ["x", "y", "z"]},
             move_gripper),
        Tool("set_gripper", "张开或者闭合夹爪。返回动作结束时夹爪张开的宽度 width，单位是米。",
             {"type": "object",
              "properties": {"state": {"type": "string", "description": "夹爪的状态，open 是张开，close 是闭合",
                                       "enum": ["open", "close"]}},
              "required": ["state"]},
             set_gripper),
        Tool("rest", "把机械臂收回到底座旁边。", NO_PARAMETERS, rest),
    ]
    # 实验 4 起：动作超过时限的情况由 limited 处理，其中两个动作工具带上判断效果的 verify
    offered = [replace(tool, function=limited(tool.function), verify=VERIFY.get(tool.name)) for tool in offered]
    return [replace(tool, **CONTRACT.get(tool.name, {})) for tool in offered]


def limited(function):
    """为工具函数包装超时处理：动作超时后机械臂已停稳，此处将结果记为未执行结束。"""
    def within(**arguments):
        try:
            return function(**arguments)
        except TimedOut as stopped:
            return {"finished": False, "reason": str(stopped)}
    return within


def arrived(arguments, result, before, after):
    """move_gripper 的效果：动作后的观测中，夹持点到达目标位置。"""
    error = math.dist(after["gripper_position"], [arguments["x"], arguments["y"], arguments["z"]])
    return error <= REACHED, f"夹持点离目标 {error * 1000:.1f} mm"


def gripped(arguments, result, before, after):
    """set_gripper 的效果：闭合时两指夹住物体，张开时夹爪已张开，依据动作后的夹爪宽度判断。"""
    width = after["gripper_width"]
    if arguments["state"] == "close":
        return width > HELD, f"闭合以后夹爪的宽度是 {width * 1000:.1f} mm，两指之间没有夹着物体"
    return width > CLOSED, f"夹爪的宽度是 {width * 1000:.1f} mm，没有张开"


VERIFY = {"move_gripper": arrived, "set_gripper": gripped}


def rules(robot):
    """这台机械臂的两条前提。每个函数的输入是要检查的调用和当前的观测，条件不满足时返回原因。"""

    def within_reach(name, arguments, observation):
        if name == "move_gripper" and not robot.reachable(**arguments):
            return "机械臂无法到达这个位置"

    def open_when_low(name, arguments, observation):
        if name == "move_gripper" and arguments["z"] < LOW and observation["gripper_width"] < CLOSED:
            return f"夹爪闭合时不能下降到 {LOW} 米以下，先张开夹爪"

    return [within_reach, open_when_low]


# ---- 实验 5 起：状态 --------------------------------------------------------------------------------------
MEASURED, RELEASED = "测得以后没有被碰过", "松开以后没有再定位"     # 两种条目各自成立的条件
PUSHED, HOLDING = "夹爪在旁边下降过，可能碰动了它", "在夹爪里"   # 作废的两种原因


def remember(state, call, result, observation, time):
    """每次工具调用结束后由循环调用：将调用结果写入状态，并作废可能受该动作影响的条目。

    observation 为调用后的观测，time 为当前时刻。五条规则依次对应：定位成功则记录坐标；未定位到则标为不可见；
    夹爪降至积木高度时作废近旁积木；闭合且夹住物体时作废被夹积木；张开时将原被夹积木记为松开位置（来源为推断）。
    """
    if not result["accepted"]:
        return
    name, arguments, point = call["name"], call["arguments"], observation["gripper_position"]

    def distance(fact):
        return math.dist(point[:2], [fact["content"]["x"], fact["content"]["y"]])

    if name == "locate":
        block = arguments["color"] + "_block"
        if "x" in result:
            state.note(block, {key: result[key] for key in ("x", "y", "z", "yaw")}, "observed", time, MEASURED)
        else:
            state.hide(block)
    elif name == "move_gripper" and point[2] < LOW:
        for fact in state.read():
            if "void" not in fact and UNDER < distance(fact) < NEAR:
                state.void(fact["object"], PUSHED)
    elif name == "set_gripper" and arguments["state"] == "close" and result.get("achieved"):
        near = [fact for fact in state.read() if distance(fact) < NEAR]
        if near:
            state.void(min(near, key=distance)["object"], HOLDING)
    elif name == "set_gripper" and arguments["state"] == "open":
        for fact in state.read():
            if fact.get("void") == HOLDING:
                x, y, z = point
                state.note(fact["object"], {"x": x, "y": y, "z": z}, "inferred", time, RELEASED, status="unknown")
