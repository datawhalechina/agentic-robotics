"""技能 place-block 的代码：把夹爪里的积木放到另一块积木上。

三个函数：applicable 在动之前检查前置条件，place_on 是做法本身，achieved 判断后置条件。
call 和 allowed 是 Harness 交给技能的两个函数。call(name, **arguments) 调用一个工具，返回它的结果；
allowed(name, **arguments) 只问门控这次调用会不会被受理，不执行，受理时返回 None，不受理时返回原因。
这里不引用机器人和任务的代码，只按名称使用清单的 requires 里列出的工具。
"""
import math

EDGE = 0.032                  # 夹着的积木的边长
GRIP = 0.012                  # 夹持点到夹着的积木底面的距离
HELD, CLOSED = 0.028, 0.050   # 夹爪的宽度在这两个数之间，是闭合着并且夹着东西
TRAVEL = 0.060                # 搬运时夹持点不低于这个高度
OVER, GAP, CLEAR = 0.008, 0.002, 0.011   # 搬运时积木的底面高过下方积木的顶面 OVER；底面离顶面 GAP 时松开；放完以后夹指的尖端高过积木的顶面 CLEAR
ALIGNED, LEVEL = 0.010, 0.005            # 水平方向相差不超过 ALIGNED、高度相差不超过 LEVEL，算放上了


def levels(under):
    """按下方积木顶面的高度算三个高度：搬运、放下、放完抬起。顶面的高度取定位到的中心高度的两倍，这只对直接放在桌面上的积木成立。"""
    top = 2 * under["z"]
    return max(TRAVEL, top + GRIP + OVER), top + GRIP + GAP, top + EDGE + CLEAR


def applicable(call, allowed, block, on):
    """前置条件。满足时返回 None，不满足时返回原因，这时夹爪还没有动。"""
    hand = call("get_robot_state")
    if not HELD < hand["width"] < CLOSED:
        return f"夹爪的宽度是 {hand['width'] * 1000:.1f} mm，夹爪里没有夹着积木"
    held = call("locate", color=block)
    if "x" in held and math.dist([held["x"], held["y"]], [hand["x"], hand["y"]]) > ALIGNED:
        return f"{block} 这块积木不在夹爪里"
    under = call("locate", color=on)
    if "x" not in under:
        return f"相机看不见 {on} 这块积木：它被挡住了，或者上面已经有别的物体"
    carry, down, up = levels(under)
    targets = [("搬运", hand["x"], hand["y"], carry), ("搬运", under["x"], under["y"], carry),
               ("放下", under["x"], under["y"], down), ("抬起", under["x"], under["y"], up)]
    for label, x, y, z in targets:
        reason = allowed("move_gripper", x=x, y=y, z=round(z, 4))
        if reason:
            return f"{label}的高度是 {z:.3f} 米，{reason}"
    return None


def place_on(call, block, on):
    """做法本身：定位下方的积木，抬到搬运的高度，移到它的上方，下降，松开，抬起，再定位两块积木。

    松开之前，每一步之后读一次夹爪的宽度，积木不在夹爪里了就停下。里面有一次调用没有受理或者没有做成，也停下。
    """
    hand, under = call("get_robot_state"), call("locate", color=on)
    if not hand["accepted"]:
        return stopped("定位", hand["reason"], {})
    if "x" not in under:
        return stopped("定位", under.get("reason", f"相机看不见 {on} 这块积木"), hand)
    carry, down, up = levels(under)
    x, y = under["x"], under["y"]
    route = [("抬到搬运的高度", hand["x"], hand["y"], carry)] if carry > hand["z"] + 0.001 else []
    route += [("移到上方", x, y, carry), ("下降", x, y, down)]
    for step, to_x, to_y, to_z in route:
        moved = call("move_gripper", x=to_x, y=to_y, z=round(to_z, 4))
        reading = call("get_robot_state")
        hand = reading if reading["accepted"] else hand
        if failed(moved):
            return stopped(step, moved["reason"], hand)
        if not HELD < hand["width"] < CLOSED:
            return stopped(step, "积木不在夹爪里了", hand)
    opened = call("set_gripper", state="open")
    if failed(opened):
        return stopped("松开", opened["reason"], hand)
    lifted = call("move_gripper", x=x, y=y, z=round(up, 4))
    if failed(lifted):
        return stopped("抬起", lifted["reason"], hand)
    top, base = call("locate", color=block), call("locate", color=on)
    result = {"visible": "x" in top, "covered": "x" not in base}
    if "x" in top:
        result["offset"] = round(math.dist([top["x"], top["y"]], [x, y]), 4)
        result["above"] = round(top["z"] - 2 * under["z"], 4)
    return result


def achieved(arguments, result, before, after):
    """后置条件：积木放在下方积木的顶面上，夹爪已经张开。返回结论和依据，结论是 True、False，或者 None（判断不了）。"""
    block, on = arguments["block"], arguments["on"]
    if "stopped_at" in result:
        return False, f"停在“{result['stopped_at']}”这一步"
    if after["gripper_width"] <= CLOSED:
        return False, f"夹爪的宽度是 {after['gripper_width'] * 1000:.1f} mm，没有张开"
    if not result["visible"]:
        return None, f"相机看不见 {block} 这块积木，可能被机械臂挡住了，判断不了它有没有放上"
    if abs(result["above"] - EDGE / 2) > LEVEL:
        return False, f"{block} 这块积木的中心比 {on} 的顶面高 {result['above'] * 1000:.1f} mm，没有放在顶面上"
    if not result["covered"]:
        return False, f"{on} 这块积木还看得见，没有被盖住"
    if result["offset"] > ALIGNED:
        return False, f"{block} 这块积木的中心离 {on} 的中心 {result['offset'] * 1000:.1f} mm，放偏了"
    return True, ""


def failed(result):
    """里面的一次调用算不算没有做成：没有受理，或者没有达到效果。"""
    return not result["accepted"] or result.get("achieved") is False


def stopped(step, reason, hand):
    """中途停下时的返回：停在哪一步，原因，夹爪的位置和宽度。"""
    return {"finished": False, "stopped_at": step, "reason": reason,
            "position": [hand.get(key) for key in ("x", "y", "z")], "width": hand.get("width")}
