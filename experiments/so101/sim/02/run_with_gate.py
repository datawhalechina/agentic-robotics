"""实验 2：用工具把红色积木叠到绿色积木上，每次调用先经过门控。

用法：python run_with_gate.py 3        （3 是种子）
"""
import json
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

TRAVEL, GRASP, PLACE, CLEAR = 0.060, 0.012, 0.046, 0.075   # 夹爪的四个高度，单位是米

seed = int(sys.argv[1])
world = stack.World(seed)
robot = connect(world)
tools = so101_tools(robot)
rules = so101_rules(robot)
out = HERE / "out" / f"seed-{seed}"
out.mkdir(parents=True, exist_ok=True)
record = Record(out / "record.jsonl", robot.now, robot="so101", task="stack", seed=seed)


def do(name, **arguments):
    """先经过门控，通过了才执行，把调用和结果记进执行记录。"""
    reason = check(tools, name, arguments, robot.observe(), rules)
    result = {"accepted": False, "reason": reason} if reason else call(tools, name, arguments)
    record.add("tool_call", name=name, arguments=arguments, result=result,
               observation=robot.observe(), blocks=world.blocks())
    return result


red, green = do("locate", color="red"), do("locate", color="green")
do("set_gripper", state="open")
do("move_gripper", x=red["x"], y=red["y"], z=TRAVEL, yaw=red["yaw"])
do("move_gripper", x=red["x"], y=red["y"], z=GRASP, yaw=red["yaw"])
do("set_gripper", state="close")
do("move_gripper", x=red["x"], y=red["y"], z=TRAVEL)
do("move_gripper", x=green["x"], y=green["y"], z=TRAVEL)
do("move_gripper", x=green["x"], y=green["y"], z=PLACE)
do("set_gripper", state="open")
do("move_gripper", x=green["x"], y=green["y"], z=CLEAR)
do("rest")
print("完成")

# 把仿真环境最后的状态存下来，供评分器读取
(out / "run.json").write_text(json.dumps({"robot": "so101", "task": "stack", "seed": seed}))
world.save(out / "final_state.npy")
