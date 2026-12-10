"""叠积木的流程：把红色积木放到绿色积木上，分成四个阶段。这是任务和机器人这一份的内容。

和实验 3 的流程相比改了三处。每次调用做成了没有，读结果里的 achieved，不再读各个工具自己的项。
“放到绿色积木上”这个阶段的完成条件改成看积木：松开并抬起以后定位两块积木，按 stacked 判断。
一个阶段没有做成时抛出 Retry，由 decide.py 里的 by_code 决定重新做还是放弃。
循环在结束之前做的确认 confirm 也在这里，它和完成条件用的是同一个判断 stacked。
"""
import math

from decide import GiveUp, Retry
from robots.gripper.tools import HELD
from tasks.stack import HALF

TRAVEL, GRASP, PLACE, CLEAR = 0.060, 0.012, 0.046, 0.075   # 夹爪的四个高度，单位是米
TURNS = (0, math.pi / 2, math.pi / 4, -math.pi / 4)        # 下降去抓时依次试的方向，相对积木的朝向
STACKED, LEVEL = 3 * HALF, 0.005   # 叠在另一块积木上时中心的高度；高度相差不超过 LEVEL，算在这个高度上

FACTS = f"""已知的事实：
- 积木是边长 {2 * HALF} 米的立方体，放在桌垫上时中心的高度是 {HALF} 米。
- 抓一块积木：夹爪先张开，移到积木正上方 z = {TRAVEL} 米处，yaw 取这块积木的 yaw，再下降到 z = {GRASP} 米，然后闭合。夹住积木时 width 约为 0.033 米，没有夹住时小于 {HELD} 米。
- 夹着积木搬运时 z 不低于 {TRAVEL} 米。
- 把夹着的积木放到另一块积木上：移到下面那块积木的正上方，下降到它顶面的高度加 0.014 米，张开夹爪，再抬到 z = {CLEAR} 米。
- 结束之前先用 rest 把机械臂收回。"""


def stacked(red, green):
    """根据两次定位结果判断红色积木是否叠在绿色积木上，返回结论与依据。

    叠放后绿色积木被红块遮挡、相机无法看到，因此依据两条条件判断：红色积木处于叠放高度，且绿色积木定位不到。
    结论为 True、False 或 None（看不到红色积木时无法判断）。
    """
    if "x" not in red:
        return None, "相机看不见红色积木，可能被机械臂挡住了，判断不了它有没有放上"
    if abs(red["z"] - STACKED) > LEVEL:
        return False, f"红色积木的中心高 {red['z']:.3f} 米，不在叠放的高度 {STACKED:.3f} 米上"
    if "x" in green:
        return False, "红色积木在叠放的高度上，可是绿色积木还看得见，没有被它盖住"
    return True, f"红色积木的中心高 {red['z']:.3f} 米，绿色积木被它盖住了"


def confirm(call):
    """结束前确认，由循环调用。参数 call 由循环传入，用于发起工具调用。"""
    return stacked(call("locate", color="red"), call("locate", color="green"))


def look(color):
    """定位指定颜色的积木；若相机被遮挡，先收回机械臂再重新定位。"""
    block = yield "locate", {"color": color}
    if "x" not in block:
        yield "rest", {}
        block = yield "locate", {"color": color}
    return block


def move(**target):
    """移动夹爪并返回调用结果。被受理但未达效果时再调用一次，两次均未到位则抛出 Retry。"""
    result = yield "move_gripper", target
    if result["accepted"] and not result["achieved"]:   # 目标为绝对坐标，再调用一次不会产生副作用
        result = yield "move_gripper", target
        if not result["achieved"]:
            raise Retry(f"移动了两次都没有到达，{result['reason']}")
    return result


def stages(resend=False):
    """四个阶段。每个回合调用一次，定位的结果和要检查的结果记在 found 里，各个阶段共用。

    resend 只在页面的第四步作对照时用：下降去抓没有到达时不换方向，原样再发。
    """
    found = {}

    def locate():
        found["red"] = yield from look("red")
        found["green"] = yield from look("green")

    def located(observation, result):
        return "x" in found["red"] and "x" in found["green"]

    def pick():
        red = found["red"]
        yield "set_gripper", {"state": "open"}
        for turn in TURNS:
            yaw = (red["yaw"] + turn + math.pi) % (2 * math.pi) - math.pi
            above = yield from move(x=red["x"], y=red["y"], z=TRAVEL, yaw=yaw)
            if not above["accepted"]:
                continue
            down = yield "move_gripper", {"x": red["x"], "y": red["y"], "z": GRASP, "yaw": yaw}
            while resend and not down.get("achieved"):
                down = yield "move_gripper", {"x": red["x"], "y": red["y"], "z": GRASP, "yaw": yaw}
            if down.get("achieved"):
                break
            # 没有到达：抬起，重新定位，换一个方向再下降
            yield from move(x=red["x"], y=red["y"], z=TRAVEL)
            red = yield "locate", {"color": "red"}
            if "x" not in red:
                raise GiveUp("红色积木定位不到了")
        else:
            raise GiveUp(f"换了 {len(TURNS)} 个方向，夹爪都没有下降到红色积木的高度")
        found["closed"] = yield "set_gripper", {"state": "close"}
        found["lifted"] = yield from move(x=red["x"], y=red["y"], z=TRAVEL)

    def picked(observation, result):
        if not found["closed"]["achieved"]:
            raise Retry(found["closed"]["reason"])
        return found["lifted"]["achieved"]

    def place():
        green = found["green"]
        yield from move(x=green["x"], y=green["y"], z=TRAVEL)
        yield from move(x=green["x"], y=green["y"], z=PLACE)
        yield "set_gripper", {"state": "open"}
        yield from move(x=green["x"], y=green["y"], z=CLEAR)
        # 放下后重新定位，确认积木是否叠上
        found["top"] = yield from look("red")
        found["under"] = yield "locate", {"color": "green"}

    def placed(observation, result):
        achieved, basis = stacked(found["top"], found["under"])
        if achieved is not True:
            raise Retry(basis)
        return True

    def retract():
        yield "rest", {}

    def retracted(observation, result):
        return result["accepted"]

    return [("定位", locate, located), ("抓起红色积木", pick, picked),
            ("放到绿色积木上", place, placed), ("收回", retract, retracted)]
