"""叠积木流程：将红色积木放到绿色积木上，分为四个阶段（属于任务与机器人侧实现）。

相较实验 4 的流程有三处改动：积木坐标不再存于流程局部变量，改从状态中读取；
若读取到的条目已作废，先重新定位再使用；
判定是否叠上的 stacked 新增第三项检查：绿色积木被遮挡后，取状态中记录的位置核对红块中心是否放正。
"""
import math

from harness.decide import GiveUp, Retry
from robots.gripper.tools import HELD, NEAR
from tasks.stack import HALF

TRAVEL, GRASP, PLACE, CLEAR = 0.060, 0.012, 0.046, 0.075   # 夹爪的四个高度，单位是米
TURNS = (0, math.pi / 2, math.pi / 4, -math.pi / 4)        # 下降去抓时依次试的方向，相对积木的朝向
STACKED, LEVEL = 3 * HALF, 0.005   # 叠在另一块积木上时中心的高度；高度相差不超过 LEVEL，算在这个高度上
CENTRED = 0.013                    # 红色积木的中心离绿色积木记下的位置不超过这么远，算放正了
NAMES = ("定位", "抓起红色积木", "放到绿色积木上", "收回")

FACTS = f"""已知的事实：
- 积木是边长 {2 * HALF} 米的立方体，放在桌垫上时中心的高度是 {HALF} 米。
- 抓一块积木：夹爪先张开，移到积木正上方 z = {TRAVEL} 米处，yaw 取这块积木的 yaw，再下降到 z = {GRASP} 米，然后闭合。夹住积木时 width 约为 0.033 米，没有夹住时小于 {HELD} 米。
- 夹着积木搬运时 z 不低于 {TRAVEL} 米。
- 把夹着的积木放到另一块积木上：移到下面那块积木的正上方，下降到它顶面的高度加 0.014 米，张开夹爪，再抬到 z = {CLEAR} 米。
- 结束之前先用 rest 把机械臂收回。"""


def stacked(red, green, state):
    """按两次定位的结果和状态判断红色积木是不是叠在绿色积木上，返回结论和依据。

    叠上去以后绿色积木被红色积木盖住，相机看不见它，它的位置只有状态里记下的那一条。
    依据是三条：红色积木在叠放的高度上，绿色积木定位不到，红色积木的中心在绿色积木记下的位置的正上方。
    结论是 True、False，或者 None：红色积木看不见时判断不了。
    """
    if "x" not in red:
        return None, "相机看不见红色积木，可能被机械臂挡住了，判断不了它有没有放上"
    if abs(red["z"] - STACKED) > LEVEL:
        return False, f"红色积木的中心高 {red['z']:.3f} 米，不在叠放的高度 {STACKED:.3f} 米上"
    if "x" in green:
        return False, "红色积木在叠放的高度上，可是绿色积木还看得见，没有被它盖住"
    under = state.read("green_block")
    if under is None or "void" in under:   # 无可用状态条目时，仅按前两项依据判断
        return True, f"红色积木的中心高 {red['z']:.3f} 米，绿色积木被它盖住了；绿色积木的位置没有可用的记录，没有比较水平位置"
    offset = math.dist([red["x"], red["y"]], [under["content"]["x"], under["content"]["y"]])
    if offset > CENTRED:
        return False, (f"红色积木在叠放的高度上，可是它的中心离绿色积木的位置 {offset * 1000:.1f} mm，放偏了。"
                       f"绿色积木的位置是 {under['age']:.1f} 秒以前测得的")
    return True, f"红色积木的中心高 {red['z']:.3f} 米，离绿色积木记下的位置 {offset * 1000:.1f} mm，绿色积木被它盖住了"


def confirming(state):
    """返回结束之前的确认 confirm，由循环调用。它和“放到绿色积木上”的完成条件用的是同一个判断 stacked。"""
    def confirm(call):
        return stacked(call("locate", color="red"), call("locate", color="green"), state)
    return confirm


def look(color):
    """定位一块积木。相机看不见它时，先把机械臂收回，再定位一次。"""
    block = yield "locate", {"color": color}
    if "x" not in block:
        yield "rest", {}
        block = yield "locate", {"color": color}
    return block


def move(**target):
    """移动夹爪，返回这次调用的结果。受理了而没有达到效果时再发一次，两次都没有达到就算这个阶段没有做成。"""
    result = yield "move_gripper", target
    if result["accepted"] and not result["achieved"]:   # 目标是绝对的位置，再发一次没有害处
        result = yield "move_gripper", target
        if not result["achieved"]:
            raise Retry(f"移动了两次都没有到达，{result['reason']}")
    return result


def usable(fact):
    """判断状态条目能否直接使用：已记录、未作废且来源为观测（当前不可见仍可使用，看不见不等于不在）。"""
    return fact is not None and "void" not in fact and fact["source"] == "observed"


def stages(state, relocate="void", avoid=False):
    """四个阶段。每个回合调用一次。积木的位置从状态 state 里读，found 里只记这个阶段要检查的几个结果。

    relocate 是放下之前什么时候重新定位绿色积木："void" 是它的位置作废了才重新定位，
    "always" 是每次都重新定位，"never" 是不重新定位，后两种作对照用。
    avoid 为真时按练习 4 里人写的那条经验选下降去抓的方向，这时开头还要定位蓝色积木。
    """
    found = {}

    def passed(stage, held):
        state.progress[stage] = bool(held)   # 把完成条件的结论写进任务进度
        return held

    def locate():
        state.progress.update({stage: False for stage in NAMES})   # 从头做起，各个阶段都算没有完成
        for color in ("red", "green", "blue") if avoid else ("red", "green"):
            yield from look(color)

    def located(observation, result):
        red, green = state.read("red_block"), state.read("green_block")
        return passed("定位", usable(red) and red["status"] == "visible" and usable(green))

    def pick():
        red = state.read("red_block")["content"]
        base = round(red["z"] - HALF, 3)   # 红色积木底面的高度：在桌垫上是 0，在另一块积木上是 0.032
        high = min(base + TRAVEL, CLEAR)   # 从这个高度下降去抓。机械臂够不到比 CLEAR 更高的地方
        yield "set_gripper", {"state": "open"}
        for turn in ordered(red, state) if avoid else TURNS:
            yaw = (red["yaw"] + turn + math.pi) % (2 * math.pi) - math.pi
            above = yield from move(x=red["x"], y=red["y"], z=high, yaw=yaw)
            if not above["accepted"]:
                continue
            down = yield "move_gripper", {"x": red["x"], "y": red["y"], "z": base + GRASP, "yaw": yaw}
            if down.get("achieved"):
                break
            # 没有到达：抬起，重新定位，换一个方向再下降
            yield from move(x=red["x"], y=red["y"], z=high)
            again = yield "locate", {"color": "red"}
            if "x" not in again:
                raise GiveUp("红色积木定位不到了")
            red = state.read("red_block")["content"]
        else:
            raise GiveUp(f"换了 {len(TURNS)} 个方向，夹爪都没有下降到红色积木的高度")
        found["closed"] = yield "set_gripper", {"state": "close"}
        found["lifted"] = yield from move(x=red["x"], y=red["y"], z=high)

    def picked(observation, result):
        if not found["closed"]["achieved"]:
            raise Retry(found["closed"]["reason"])
        return passed("抓起红色积木", found["lifted"]["achieved"])

    def place():
        green = state.read("green_block")
        if relocate == "always" or (relocate == "void" and "void" in green):
            yield from look("green")   # 使用前检查：条目已作废时重新定位
            green = state.read("green_block")
            if "void" in green:
                raise GiveUp(f"绿色积木的位置作废了（{green['void']}），重新定位又看不见它")
        spot = green["content"]
        yield from move(x=spot["x"], y=spot["y"], z=TRAVEL)
        yield from move(x=spot["x"], y=spot["y"], z=PLACE)
        yield "set_gripper", {"state": "open"}
        yield from move(x=spot["x"], y=spot["y"], z=CLEAR)
        # 有没有放上，要定位以后才知道
        found["top"] = yield from look("red")
        found["under"] = yield "locate", {"color": "green"}

    def placed(observation, result):
        achieved, basis = stacked(found["top"], found["under"], state)
        if achieved is not True:
            raise Retry(basis)
        return passed("放到绿色积木上", True)

    def retract():
        yield "rest", {}

    def retracted(observation, result):
        return passed("收回", result["accepted"])

    return list(zip(NAMES, (locate, pick, place, retract), (located, picked, placed, retracted)))


def ordered(red, state):
    """按练习 4 里人写的那条经验排下降去抓的方向：旁边有别的积木时，先试闭合方向不朝着它的那个朝向。"""
    others = [fact["content"] for fact in state.read() if fact["object"] != "red_block"]
    near = min(others, key=lambda block: math.dist([red["x"], red["y"]], [block["x"], block["y"]]))
    if math.dist([red["x"], red["y"]], [near["x"], near["y"]]) >= NEAR:
        return TURNS
    line = math.atan2(near["y"] - red["y"], near["x"] - red["x"])   # 从红色积木指向旁边那块积木的方向
    first = sorted(TURNS[:2], key=lambda turn: abs(math.cos(red["yaw"] + turn - line)))
    return (*first, *TURNS[2:])
