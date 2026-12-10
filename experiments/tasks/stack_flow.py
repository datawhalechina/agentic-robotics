"""叠积木的流程：把红色积木放到绿色积木上，分成四个阶段。这是任务和机器人这一份的内容。

传送带的任务用的也是这个流程：指令相同，差别只在红色积木会动。
抓起红色积木的阶段有两种做法。pick 取 "grasp" 时把这一段动作交给下层：开始 grasp，然后每一轮查询一次，直到它停下。
取 "calls" 时和实验 5 一样由上层逐次调用：张开，移到上方，下降，闭合，抬起。红色积木的位置每次使用之前先看有没有作废。
"""
import math

from harness.decide import GiveUp, Retry
from robots.gripper.tools import CLOSED, HELD, HOLDING
from tasks.stack import HALF

TRAVEL, GRASP, PLACE, CLEAR = 0.060, 0.012, 0.046, 0.075   # 夹爪的四个高度，单位是米
TURNS = (0, math.pi / 2, math.pi / 4, -math.pi / 4)        # 下降去抓时依次试的方向，相对积木的朝向
STACKED, LEVEL = 3 * HALF, 0.005   # 叠在另一块积木上时中心的高度；高度相差不超过 LEVEL，算在这个高度上
CENTRED = 0.013                    # 红色积木的中心离绿色积木记下的位置不超过这么远，算放正了
WAIT = 0.5                         # 每次查询最多等这么多秒
STALE = 3                          # 重新定位了这么多次，用的时候位置还是过时的，就放弃
NAMES = ("定位", "抓起红色积木", "放到绿色积木上", "收回")

FACTS = f"""已知的事实：
- 积木是边长 {2 * HALF} 米的立方体，放在桌垫上时中心的高度是 {HALF} 米。
- 抓一块积木：调用 grasp，再反复调用 query（wait 取 {WAIT}），直到 running 为 false。achieved 为 true 时积木已经夹住并抬到了搬运的高度。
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
    if under is None or "void" in under:   # 没有可以用的一条，只能按前两条判断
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
    """状态里的一条能不能直接用：记过，没有作废，而且是观测到的。现在看不见的也算，看不见不等于不在。"""
    return fact is not None and "void" not in fact and fact["source"] == "observed"


def turned(yaw, turn):
    return (yaw + turn + math.pi) % (2 * math.pi) - math.pi


def stages(state, pick="grasp"):
    """四个阶段。每个回合调用一次。积木的位置从状态 state 里读，found 里只记这个阶段要检查的几个结果。

    pick 是抓起红色积木的做法："grasp" 是交给下层，"calls" 是由上层逐次调用。
    """
    found = {}

    def passed(stage, held):
        state.progress[stage] = bool(held)   # 把完成条件的结论写进任务进度
        return held

    def locate():
        state.progress.update({stage: False for stage in NAMES})   # 从头做起，各个阶段都算没有完成
        for color in ("red", "green"):
            found[color] = yield from look(color)

    def located(observation, result):
        return passed("定位", "x" in found["red"] and "x" in found["green"])

    def fresh(color):
        """用之前先看：这一条作废了就重新定位。重新定位了 STALE 次，到用的时候还是作废的，就放弃。"""
        for _ in range(STALE):
            fact = state.read(color + "_block")
            if usable(fact):
                return fact["content"]
            yield from look(color)
        fact = state.read(color + "_block")
        if usable(fact):
            return fact["content"]
        raise GiveUp(f"重新定位了 {STALE} 次，到用的时候它的位置都已经作废（{fact['void'] if fact else '定位不到'}）")

    # ---- 抓起红色积木，交给下层 ----
    def grasp():
        if any(fact.get("void") == HOLDING for fact in state.read()):
            yield "set_gripper", {"state": "open"}   # 夹爪里还夹着东西：先松开
        yaw = None   # 第一次不给方向，由下层按积木的朝向选
        for turn in TURNS:
            arguments = {"color": "red"} if yaw is None else {"color": "red", "yaw": turned(yaw, turn)}
            started = yield "grasp", arguments
            if not started["accepted"] and "yaw" in arguments:   # 这个方向不行：不给方向，让下层自己选
                started = yield "grasp", {"color": "red"}
            if not started["accepted"]:
                raise GiveUp(f"抓不了红色积木：{started['reason']}")
            report = yield from watch()
            found["report"] = report
            if report["achieved"]:
                return
            # 没有做完：先从停下的位置抬起，再看夹爪里有没有夹着积木
            x, y, _ = report["position"]
            lifted = yield from move(x=x, y=y, z=TRAVEL)
            if not lifted["accepted"]:
                raise GiveUp(f"夹爪停下的位置无法抬起：{lifted['reason']}")
            hand = yield "get_robot_state", {}
            if HELD < hand["width"] < CLOSED:   # 夹着：动作是在闭合以后停下的，抬起以后积木就抓起来了
                found["report"] = lifted
                return
            # 没有夹着：重新定位，换一个方向再抓
            again = yield from look("red")
            if "x" not in again:
                raise GiveUp("红色积木定位不到了")
            yaw = again["yaw"]
        raise GiveUp(f"换了 {len(TURNS)} 个方向，都没有抓起红色积木")

    def watch():
        """每一轮查询一次，直到这段动作停下。返回最后一次查询的结果。"""
        while True:
            report = yield "query", {"wait": WAIT}
            if report["accepted"] and not report["running"]:
                return report

    def grasped(observation, result):
        return passed("抓起红色积木", found["report"]["achieved"])

    # ---- 抓起红色积木，由上层逐次调用 ----
    def pick_by_calls():
        yield "set_gripper", {"state": "open"}
        for turn in TURNS:
            red = yield from fresh("red")
            base = round(red["z"] - HALF, 3)   # 红色积木底面的高度：在桌垫上是 0，在另一块积木上是 0.032
            high = min(base + TRAVEL, CLEAR)   # 从这个高度下降去抓。机械臂够不到比 CLEAR 更高的地方
            yaw = turned(red["yaw"], turn)
            above = yield from move(x=red["x"], y=red["y"], z=high, yaw=yaw)
            if not above["accepted"]:
                continue
            red = yield from fresh("red")
            down = yield "move_gripper", {"x": red["x"], "y": red["y"], "z": base + GRASP, "yaw": yaw}
            if down.get("achieved"):
                break
            # 没有到达：抬起，重新定位，换一个方向再下降
            yield from move(x=red["x"], y=red["y"], z=high)
            again = yield "locate", {"color": "red"}
            if "x" not in again:
                raise GiveUp("红色积木定位不到了")
        else:
            raise GiveUp(f"换了 {len(TURNS)} 个方向，夹爪都没有下降到红色积木的高度")
        found["closed"] = yield "set_gripper", {"state": "close"}
        found["lifted"] = yield from move(x=red["x"], y=red["y"], z=high)

    def picked(observation, result):
        if not found["closed"]["achieved"]:
            raise Retry(found["closed"]["reason"])
        return passed("抓起红色积木", found["lifted"]["achieved"])

    # ---- 放到绿色积木上 ----
    def place():
        green = state.read("green_block")
        if "void" in green:
            yield from look("green")   # 用之前先看：这一条作废了，重新定位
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

    second = (grasp, grasped) if pick == "grasp" else (pick_by_calls, picked)
    return list(zip(NAMES, (locate, second[0], place, retract), (located, second[1], placed, retracted)))
