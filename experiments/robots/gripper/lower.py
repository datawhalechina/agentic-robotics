"""夹爪的下层：一段由下层执行的动作 grasp，以及管它的三个工具、两条前提、remember 和 halt。

这是“机器人这一份”在实验 6 增加的内容，tools.py 里原来的五个工具不变。
下层每个控制周期（0.02 秒）运行一次，由 harness/lower.py 的 Lower 管这段动作什么时候停下。
grasp 抓起一块积木：追到积木上方，跟着它下降，闭合，抬起。工具 grasp 受理以后立即返回，动作由下层执行；
用 query 查询，用 stop 请求停止。执行上限 LIMIT 和有效期 VALID 是这里固定的数，不是工具的参数。
"""
import math

from harness.lower import Lower
from harness.tool import NO_PARAMETERS, Tool
from robots.gripper import CLOSE, OPEN, PERIOD
from robots.gripper import tools as basic
from robots.gripper.tools import CLOSED, HELD, HOLDING, NEAR, PUSHED

LIMIT = 8.0      # 执行上限：一段动作最多执行这么多秒
VALID = 6.0      # 有效期：从上层最近一次开始或者查询算起，过了这么多秒上层还没有来，下层就停下
FORCE = 15.0     # 途中的检查：闭合之前夹指上的接触力超过这么多牛，就停下
DROP = 0.004     # 闭合时夹持点比积木的中心低这么多
LIFT, TOP = 0.044, 0.075   # 抬起以后夹持点比积木原来的中心高 LIFT，但不超过 TOP；追和抬起都在这个高度上
ALIGNED, LEVEL, TURNED = 0.001, 0.002, 0.03   # 水平方向差不到 ALIGNED、高度差不到 LEVEL、方向差不到 TURNED 弧度，算对准了
STEADY = 0.1     # 对准的状态保持了这么多秒，才下降：固定夹指离积木的侧面只有 2 毫米
LEAD = 0.06      # 瞄准积木这么多秒以后的位置，补上机械臂跟随指令的滞后
GRIPPING = 0.3   # 闭合以后至少等这么多秒，再判断是否夹住
CARRIED = 0.055  # 夹持点高于这个值，算抬到了搬运的高度
SETTLE = 0.1     # 夹持点在这么多秒里没有动，算停稳了
MOVING = ("move_gripper", "set_gripper", "rest", "grasp")   # 会让机械臂动的工具
TRIED = "夹爪抓过它，没有抓起来"   # 作废的一种原因

GRASP = {
    "用途": "抓起一块积木，抬到搬运的高度。受理以后立即返回，动作由下层执行；用 query 查询，用 stop 停止。",
    "输入": f"下层每个控制周期（{PERIOD:g} 秒）用相机定位一次这块积木，并读夹爪的位置和宽度。相机看不见积木时，按最后测得的位置和速度推算。",
    "适用": "相机看得见这块积木，机械臂能够到达它现在的位置；夹爪里没有夹着东西；没有别的动作在执行。不适用时不受理。",
    "上限": f"最多执行 {LIMIT:g} 秒。",
    "有效": f"{VALID:g} 秒，从最近一次调用 grasp 或者 query 算起，到期下层就停下。",
    "结束": "夹住了积木并且抬到了搬运的高度；或者到了上限；或者过了有效期；或者被停止；或者闭合之前夹指碰到了东西。",
    "返回": "accepted；finished 为 false，表示动作还在进行。",
}


def layer(robot):
    """这台机械臂的下层。第一次调用时建立，并接到机械臂的控制周期上。"""
    if robot.control is None:
        def hold():
            robot.hold()
            seen = robot.observe()
            return {"position": seen["gripper_position"], "width": seen["gripper_width"]}

        robot.lower = Lower(robot.now, hold)
        robot.control = robot.lower.tick
    return robot.lower


def facing(robot, block, yaw=None):
    """夹爪闭合的方向。给了 yaw 就用它，没有给时按积木的朝向选：先试它的一组侧面，无法到达时换另一组。都无法到达时返回 None。"""
    high = min(block.z + LIFT, TOP)
    for angle in (block.yaw, block.yaw + math.pi / 2) if yaw is None else (yaw,):
        angle = (angle + math.pi) % (2 * math.pi) - math.pi
        if robot.reachable(block.x, block.y, high, angle) and robot.reachable(block.x, block.y, block.z - DROP, angle):
            return angle
    return None


def grasping(robot, color, yaw):
    """抓起一块积木这一段动作。返回 step、done 和途中的检查，三个函数都是每个控制周期调用一次。

    step 不报告动作是否已经完成：它每个周期只看现在的情况，决定这一个周期往哪里运动。
    """
    memo = {"closed": None, "holding": False}   # closed 是开始闭合的时刻

    def target():
        """积木现在的位置。看得见时用相机定位，并估计它的速度；看不见时按最后测得的位置和速度推算。

        开始闭合以后不再采用新的定位：夹指会把积木推向固定夹指的一侧，跟着它走，夹爪会越走越偏。
        """
        block, now = robot.locate(color), robot.now()
        if block is not None and memo["closed"] is None and not memo["holding"]:
            if "seen" in memo and now > memo["time"]:
                speed = [(block.x - memo["seen"][0]) / (now - memo["time"]), (block.y - memo["seen"][1]) / (now - memo["time"])]
                memo["speed"] = [0.8 * old + 0.2 * new for old, new in zip(memo.get("speed", speed), speed)]
            memo["seen"], memo["time"] = (block.x, block.y, block.z), now
        x, y, z = memo["seen"]
        vx, vy = memo.get("speed", (0.0, 0.0))
        ahead = now - memo["time"] + LEAD
        return x + vx * ahead, y + vy * ahead, z

    def step():
        x, y, z = target()
        memo.setdefault("high", min(z + LIFT, TOP))
        high, low = memo["high"], z - DROP
        seen = robot.observe()
        point, width = seen["gripper_position"], seen["gripper_width"]
        if memo["holding"]:                          # 夹住了：抬起
            robot.lift(high)
        elif memo["closed"] is not None:             # 正在闭合：继续跟着积木，等夹指停下
            robot.servo([x, y, low], yaw)
            settled = abs(width - memo["width"]) < 0.0002
            if robot.now() - memo["closed"] >= GRIPPING and settled:
                if width > HELD:
                    memo["holding"] = True
                else:                                # 夹空了：张开，重新来
                    robot.data.ctrl[5], memo["closed"], memo["down"] = OPEN, None, False
        elif width < CLOSED:                         # 夹爪没有张开：先张开，不下降
            robot.data.ctrl[5] = OPEN
            robot.lift(high)
        elif memo.get("down"):                       # 跟着积木下降，到了就闭合
            robot.servo([x, y, low], yaw)
            if abs(point[2] - low) < LEVEL:
                robot.data.ctrl[5], memo["closed"] = CLOSE, robot.now()
        elif point[2] < high - 2 * LEVEL and math.dist(point[:2], [x, y]) > 2 * ALIGNED:
            robot.lift(high)                         # 不在积木上方又太低：先抬起
        else:                                        # 在搬运的高度上追到积木上方，对准并且停稳了才下降
            robot.servo([x, y, high], yaw)
            off = (robot.heading() - yaw + math.pi / 2) % math.pi - math.pi / 2
            aligned = math.dist(point[:2], [x, y]) < ALIGNED and abs(point[2] - high) < LEVEL and abs(off) < TURNED
            memo["since"] = memo.get("since", robot.now()) if aligned else robot.now()
            memo["down"] = aligned and robot.now() - memo["since"] >= STEADY
        memo["width"] = width

    def done():
        return memo["holding"] and robot.observe()["gripper_position"][2] >= memo["high"] - LEVEL

    def touched():
        force = robot.touch()
        if memo["closed"] is None and not memo["holding"] and force > FORCE:
            return f"夹指碰到了东西，接触力 {force:.1f} 牛"

    return step, done, [touched]


def tools(robot):
    """实验 6 增加的三个工具。"""
    lower = layer(robot)

    def grasp(color, yaw=None):
        block = robot.locate(color)
        step, done, checks = grasping(robot, color, facing(robot, block, yaw))
        lower.start(step, done, LIMIT, VALID, checks, about={"name": "grasp", "arguments": {"color": color}})
        return {"finished": False}

    def query(wait=0.0):
        lower.renew()
        until = robot.now() + wait
        while lower.action and robot.now() < until:
            robot.wait(PERIOD)
        if lower.action:
            return {"running": True}
        return {"running": False, **(lower.report or {})}

    def stop():
        running = lower.action is not None
        lower.stop()
        return {"running": running}

    return [
        Tool("grasp", GRASP["用途"] + "返回 " + GRASP["返回"],
             {"type": "object",
              "properties": {
                  "color": {"type": "string", "description": "积木的颜色", "enum": ["red", "green", "blue"]},
                  "yaw": {"type": "number", "description": "夹爪闭合的方向和 x 轴的夹角，不填时下层按积木的朝向选", "unit": "弧度",
                          "minimum": -3.1416, "maximum": 3.1416}},
              "required": ["color"]},
             grasp, requires=GRASP["适用"], usage=GRASP["输入"] + GRASP["上限"] + "有效期 " + GRASP["有效"] + "结束的条件：" + GRASP["结束"],
             failure="accepted 为 false 时按 reason 处理。动作停下以后积木是否抓起来了，看 query 的结果。", verify=started),
        Tool("query", "查询下层正在执行的动作。返回 running（是否还在执行）。动作停下以后另有 action（哪一段动作）、"
             "stopped_by（停下的原因）、cause（原因的说明）、seconds（用了多少秒）、position（停下时夹爪的位置）和 width（夹爪的宽度）。"
             "stopped_by 取 condition（满足了结束条件）、limit（到了执行上限）、expired（过了有效期）、"
             "interrupted（途中的检查查到了问题）或者 cancelled（被停止）。",
             {"type": "object",
              "properties": {"wait": {"type": "number", "description": "动作还在执行时最多等多久再返回，不填就不等", "unit": "秒",
                                      "minimum": 0, "maximum": 10}}},
             query, usage="开始一段动作以后用它等动作停下。每次查询都把有效期重新算起。",
             failure="停下的原因不是 condition，或者 achieved 为 false 时，动作没有做成：先重新观测，再决定怎样做。", verify=lifted),
        Tool("stop", "请求下层停止正在执行的动作。返回 running：请求时有没有动作在执行。动作是否已经停下，要再用 query 查询。",
             NO_PARAMETERS, stop),
    ]


def started(arguments, result, before, after):
    """grasp 的效果：这个工具返回时动作刚开始，效果还不知道。"""
    return None, "动作由下层执行，还没有结束，用 query 查询"


def lifted(arguments, result, before, after):
    """query 的效果：按停下以后的观测判断积木是否抓起来了，不按停下的原因判断。还在执行时是未知。"""
    if result.get("running"):
        return None, "动作还在执行"
    if "stopped_by" not in result:
        return None, "没有执行过动作"
    width, height = after["gripper_width"], after["gripper_position"][2]
    if HELD < width < CLOSED and height >= CARRIED:
        return True, ""
    cause = f"（{result['cause']}）" if result["cause"] else ""
    return False, (f"动作停下的原因是 {result['stopped_by']}{cause}，停下时夹爪高 {height:.3f} 米、宽 {width * 1000:.1f} mm，"
                   "没有夹着积木抬到搬运的高度")


def rules(robot):
    """实验 6 增加的两条前提。"""
    lower = layer(robot)

    def not_busy(name, arguments, observation):
        if name in MOVING and lower.action:
            return f"下层正在执行 {lower.action['about']['name']}，先用 query 等它停下，或者用 stop 让它停下"

    def can_grasp(name, arguments, observation):
        if name != "grasp":
            return None
        if HELD < observation["gripper_width"] < CLOSED:
            return "夹爪里夹着东西，先放下"
        block = robot.locate(arguments["color"])
        if block is None:
            return "相机看不见这块积木，先把机械臂移开"
        if facing(robot, block) is None and facing(robot, block, 0.0) is None:
            return "机械臂无法到达这块积木现在的位置"
        if facing(robot, block, arguments.get("yaw")) is None:
            return "夹爪在这个位置无法转到这个方向，换一个 yaw"

    return [not_busy, can_grasp]


def remember(state, call, result, observation, time):
    """每次调用之后由循环调用。原来的五条规定照旧，另加两条，都在 query 报告动作停下时生效：

    夹爪里夹着东西，抓的这一块作废，原因是它在夹爪里；没有夹着，它也作废，原因是夹爪抓过它。
    夹爪到过积木的高度，旁边的积木作废。
    """
    basic.remember(state, call, result, observation, time)
    if call["name"] != "query" or not result["accepted"] or "stopped_by" not in result:
        return
    block, point = result["action"]["arguments"]["color"] + "_block", observation["gripper_position"]
    state.void(block, HOLDING if HELD < observation["gripper_width"] < CLOSED else TRIED)
    for fact in state.read():
        far = math.dist(point[:2], [fact["content"]["x"], fact["content"]["y"]])
        if fact["object"] != block and "void" not in fact and far < NEAR:
            state.void(fact["object"], PUSHED)


def halt(robot):
    """返回 halt：请求下层停止，等到机械臂停稳，返回是否已经停下。循环在结束之前调用它。"""
    lower = layer(robot)

    def halt():
        lower.stop()
        for _ in range(round(1.0 / SETTLE)):   # 最多等 1 秒
            before = robot.observe()["gripper_position"]
            robot.wait(SETTLE)
            if lower.action is None and robot.observe()["gripper_position"] == before:
                return True
        return False

    return halt
