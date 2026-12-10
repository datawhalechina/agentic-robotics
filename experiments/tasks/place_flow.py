"""用技能的流程：把红色积木放到绿色积木上，放下的一段改成调用技能 place-block 的工具 place_on。

叠积木、传送带和不同高度三个任务都可以用它。定位、抓起红色积木和收回三个阶段照用叠积木的流程 stack_flow，
换掉的只有“放到绿色积木上”这个阶段，以及结束之前的确认：叠放的高度不再是一个常数，按绿色积木的高度算。
这是任务和机器人这一份的内容。运行时要读入技能库，否则没有 place_on 这个工具。
"""
import math

from harness.decide import GiveUp, Retry
from robots.gripper.tools import CLOSED, HELD, LOW
from tasks import stack_flow
from tasks.stack import HALF
from tasks.stack_flow import CENTRED, LEVEL, NAMES, TRAVEL, look

FACTS = """已知的事实：
- 红色和蓝色积木是边长 0.032 米的立方体，放在桌垫上时中心的高度是 0.016 米。绿色积木的高度不一定相同，它顶面的高度是 locate 返回的 z 的两倍。
- 抓一块积木：调用 grasp，再反复调用 query（wait 取 0.5），直到 running 为 false。achieved 为 true 时积木已经夹住并抬到了搬运的高度。
- 夹着积木搬运时 z 不低于 0.06 米。
- 结束之前先用 rest 把机械臂收回。"""


def on_top(red, green, state):
    """按两次定位的结果和状态判断红色积木是不是放在绿色积木上，返回结论和依据。

    和 stack_flow 的 stacked 是同一个判断，只是叠放的高度按状态里记下的绿色积木的高度算：它的顶面高是中心高度的两倍。
    """
    under = state.read("green_block")
    if "x" not in red:
        return None, "相机看不见红色积木，可能被机械臂挡住了，判断不了它有没有放上"
    if under is None:
        return None, "没有记下绿色积木的位置，判断不了红色积木有没有放上"
    level = 2 * under["content"]["z"] + HALF
    if abs(red["z"] - level) > LEVEL:
        return False, f"红色积木的中心高 {red['z']:.3f} 米，不在叠放的高度 {level:.3f} 米上"
    if "x" in green:
        return False, "红色积木在叠放的高度上，可是绿色积木还看得见，没有被它盖住"
    offset = math.dist([red["x"], red["y"]], [under["content"]["x"], under["content"]["y"]])
    if offset > CENTRED:
        return False, f"红色积木在叠放的高度上，可是它的中心离绿色积木的位置 {offset * 1000:.1f} mm，放偏了"
    return True, f"红色积木的中心高 {red['z']:.3f} 米，离绿色积木记下的位置 {offset * 1000:.1f} mm，绿色积木被它盖住了"


def confirming(state):
    """返回结束之前的确认 confirm，由循环调用。"""
    def confirm(call):
        return on_top(call("locate", color="red"), call("locate", color="green"), state)
    return confirm


def stages(state, pick="grasp"):
    """四个阶段。第一、第二和第四个阶段取自 stack_flow，第三个阶段是这里的 place。"""
    first, second, _, last = stack_flow.stages(state, pick)
    found = {}

    def put_back():
        """夹爪里还夹着积木时，把它放回桌面：降到门控允许的最低处，松开，再抬起。"""
        hand = yield "get_robot_state", {}
        if HELD < hand["width"] < CLOSED:
            yield "move_gripper", {"x": hand["x"], "y": hand["y"], "z": LOW}
            yield "set_gripper", {"state": "open"}
            yield "move_gripper", {"x": hand["x"], "y": hand["y"], "z": TRAVEL}

    def place():
        yield from look("green")   # 技能的一条前置条件：相机看得见下方的积木
        result = found["placed"] = yield "place_on", {"block": "red", "on": "green"}
        if not result["accepted"]:   # 技能在眼下不适用：把积木放回桌面，放弃
            yield from put_back()
            raise GiveUp(f"放不了，{result['reason']}")
        if result.get("stopped_at") == "抬起":   # 积木已经松开，夹爪没有抬到安全的高度：不再动，停下来报告
            raise GiveUp(f"积木松开以后夹爪没有抬起来，{result['reason']}")
        if result["achieved"] is None:   # 技能判断不了有没有放上：收回机械臂，再定位
            yield "rest", {}
            found["top"] = yield "locate", {"color": "red"}
            found["under"] = yield "locate", {"color": "green"}
        elif result["achieved"] is False:
            yield from put_back()

    def placed(observation, result):
        achieved, basis = found["placed"]["achieved"], found["placed"].get("reason", "")
        if achieved is None:
            achieved, basis = on_top(found["top"], found["under"], state)
        if achieved is not True:
            raise Retry(basis)
        state.progress[NAMES[2]] = True
        return True

    return [first, second, (NAMES[2], place, placed), last]
