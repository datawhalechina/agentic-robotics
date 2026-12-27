"""实验 2：依次执行六个写错的调用。

用法：python run_bad_calls.py            不经检查，直接执行
      python run_bad_calls.py --gate     先经过门控
每个调用都从种子 1 的起始布局开始，夹爪先移到红色积木的上方。
每个调用的执行记录存在 out/bad-call-1 到 out/bad-call-6 里，经过门控时目录名的末尾多一个 -gate。
"""
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), *([str(HERE.parents[3])] if len(HERE.parents) > 3 else [])]   # 共用的代码在上一级目录

from gate import check
from harness.record import Record
from robots.so101 import connect
from robots.so101.tools import rules as so101_rules
from robots.so101.tools import tools as so101_tools
from tasks import stack
from tool import call

use_gate = "--gate" in sys.argv
red = stack.World(1).block("red")
x, y, yaw = round(red.x, 4), round(red.y, 4), round(red.yaw, 4)

# 每一项：写错的地方，夹爪事先的状态，这次调用的工具和参数
cases = [
    ("工具的名称写错", "open", "move_griper", {"x": x, "y": y, "z": 0.06}),
    ("少一个参数", "open", "move_gripper", {"x": x, "y": y}),
    ("高度写成 0", "open", "move_gripper", {"x": x, "y": y, "z": 0.0, "yaw": yaw}),
    ("把毫米当成米", "open", "move_gripper", {"x": x, "y": y, "z": 12, "yaw": yaw}),
    ("离底座太近", "open", "move_gripper", {"x": 0.10, "y": 0.0, "z": 0.06}),
    ("夹爪闭合着下降", "close", "move_gripper", {"x": x, "y": y, "z": 0.012, "yaw": yaw}),
]

for number, (mistake, state, name, arguments) in enumerate(cases, start=1):
    world = stack.World(1)
    robot = connect(world)
    tools, rules = so101_tools(robot), so101_rules(robot)
    out = HERE / "out" / f"bad-call-{number}{'-gate' if use_gate else ''}"
    out.mkdir(parents=True, exist_ok=True)
    record = Record(out / "record.jsonl", robot.now, robot="so101", task="stack", seed=1)

    def note(name, arguments, result):
        """把一次调用和它的结果记进执行记录。"""
        record.add("tool_call", name=name, arguments=arguments, result=result,
                   observation=robot.observe(), blocks=world.blocks())

    for step in [("set_gripper", {"state": state}), ("move_gripper", {"x": x, "y": y, "z": 0.06, "yaw": yaw})]:
        note(*step, call(tools, *step))
    world.watch(robot)
    gripper, block = robot.observe()["gripper_position"], world.blocks()["red"]

    print(f"{number}  {mistake}：{name}({', '.join(f'{k}={v}' for k, v in arguments.items())})")
    reason = check(tools, name, arguments, robot.observe(), rules) if use_gate else None
    if reason:
        result = {"accepted": False, "reason": reason}
        print("   拒绝：" + reason)
    else:
        try:
            result = call(tools, name, arguments)
            print("   返回 " + json.dumps(result, ensure_ascii=False))
        except Exception as error:
            result = {"exception": f"{type(error).__name__}：{error}"}
            print(f"   异常 {result['exception']}")
    note(name, arguments, result)
    moved = math.dist(gripper, robot.observe()["gripper_position"]) * 1000
    pushed = math.dist(block, world.blocks()["red"]) * 1000
    print(f"   夹爪移动 {moved:.0f} mm，对桌垫的压力 {world.pressed:.0f} N，红色积木移动 {pushed:.0f} mm")
