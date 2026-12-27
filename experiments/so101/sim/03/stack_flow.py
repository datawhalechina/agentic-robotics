"""叠积木的流程：把红色积木放到绿色积木上，分成四个阶段。这是任务和机器人这一份的内容。

每个阶段有三样：名称，这个阶段的调用，完成条件。调用写成一个生成器函数，yield 一个调用，收到它的结果。
完成条件是一个函数，输入是这个阶段的调用做完以后的观测和最后一次调用的结果。
由大模型做决定时没有这段流程，流程里用到的几个数写成文字 FACTS 交给它。
"""
import math

from decide import GiveUp
from tasks.stack import HALF

TRAVEL, GRASP, PLACE, CLEAR = 0.060, 0.012, 0.046, 0.075   # 夹爪的四个高度，单位是米
TURNS = (0, math.pi / 2, math.pi / 4, -math.pi / 4)        # 下降去抓时依次试的方向，相对积木的朝向
HELD, OPEN = 0.028, 0.050   # 闭合以后的宽度大于 HELD 算夹住了积木；宽度大于 OPEN 算夹爪张开
NEAR = 0.010                # 夹爪离该在的位置不超过这个距离，算在那里

FACTS = f"""已知的事实：
- 积木是边长 {2 * HALF} 米的立方体，放在桌垫上时中心的高度是 {HALF} 米。
- 抓一块积木：夹爪先张开，移到积木正上方 z = {TRAVEL} 米处，yaw 取这块积木的 yaw，再下降到 z = {GRASP} 米，然后闭合。夹住积木时 width 约为 0.033 米，没有夹住时小于 {HELD} 米。
- 夹着积木搬运时 z 不低于 {TRAVEL} 米。
- 把夹着的积木放到另一块积木上：移到下面那块积木的正上方，下降到它顶面的高度加 0.014 米，张开夹爪，再抬到 z = {CLEAR} 米。
- 结束之前先用 rest 把机械臂收回。"""


def stages():
    """四个阶段。每个回合调用一次，两块积木的位置记在 found 里，各个阶段共用。"""
    found = {}

    def locate():
        found["red"] = yield "locate", {"color": "red"}
        found["green"] = yield "locate", {"color": "green"}

    def located(observation, result):
        return "x" in found["red"] and "x" in found["green"]

    def pick():
        red = found["red"]
        yield "set_gripper", {"state": "open"}
        for turn in TURNS:
            yaw = (red["yaw"] + turn + math.pi) % (2 * math.pi) - math.pi
            above = yield "move_gripper", {"x": red["x"], "y": red["y"], "z": TRAVEL, "yaw": yaw}
            if not above["accepted"]:
                continue
            down = yield "move_gripper", {"x": red["x"], "y": red["y"], "z": GRASP, "yaw": yaw}
            if down.get("reached"):
                break
            # 没有到达：抬起，重新定位，换一个方向再下降
            yield "move_gripper", {"x": red["x"], "y": red["y"], "z": TRAVEL}
            red = yield "locate", {"color": "red"}
            if "x" not in red:
                raise GiveUp("红色积木定位不到了")
        else:
            raise GiveUp(f"换了 {len(TURNS)} 个方向，夹爪都没有下降到红色积木的高度")
        yield "set_gripper", {"state": "close"}
        yield "move_gripper", {"x": red["x"], "y": red["y"], "z": TRAVEL}

    def picked(observation, result):
        return observation["gripper_width"] > HELD and observation["gripper_position"][2] > TRAVEL - NEAR

    def place():
        green = found["green"]
        yield "move_gripper", {"x": green["x"], "y": green["y"], "z": TRAVEL}
        yield "move_gripper", {"x": green["x"], "y": green["y"], "z": PLACE}
        yield "set_gripper", {"state": "open"}
        yield "move_gripper", {"x": green["x"], "y": green["y"], "z": CLEAR}

    def placed(observation, result):
        x, y, z = observation["gripper_position"]
        over = math.hypot(x - found["green"]["x"], y - found["green"]["y"]) < NEAR and z > PLACE
        return observation["gripper_width"] > OPEN and over

    def retract():
        yield "rest", {}

    def retracted(observation, result):
        return result["accepted"]

    return [("定位", locate, located), ("抓起红色积木", pick, picked),
            ("放到绿色积木上", place, placed), ("收回", retract, retracted)]
