"""实验 1：按事先写好的动作，把红色积木叠到绿色积木上，并留下执行记录。

用法：python run_with_record.py 3        （3 是种子）
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), *([str(HERE.parents[3])] if len(HERE.parents) > 3 else [])]   # 共用的代码在上一级目录

from record import Record
from robots.so101 import connect
from tasks import stack

TRAVEL, GRASP, PLACE, CLEAR = 0.060, 0.012, 0.046, 0.075   # 夹爪的四个高度，单位是米

seed = int(sys.argv[1])
world = stack.World(seed)
robot = connect(world)
out = HERE / "out" / f"seed-{seed}"
out.mkdir(parents=True, exist_ok=True)

# 观察：直接读取仿真环境里积木的真实位置
red, green = world.block("red"), world.block("green")

# 决定：动作是事先写好的
steps = [
    ("set_gripper", "open"),
    ("move_gripper", red.x, red.y, TRAVEL, red.yaw),
    ("move_gripper", red.x, red.y, GRASP, red.yaw),
    ("set_gripper", "close"),
    ("move_gripper", red.x, red.y, TRAVEL),
    ("move_gripper", green.x, green.y, TRAVEL),
    ("move_gripper", green.x, green.y, PLACE),
    ("set_gripper", "open"),
    ("move_gripper", green.x, green.y, CLEAR),
    ("rest",),
]

# 行动：逐个执行
record = Record(out / "record.jsonl", robot.now, robot="so101", task="stack", seed=seed)
for action, *arguments in steps:
    returned = getattr(robot, action)(*arguments)
    record.add("action", name=action, arguments=arguments, returned=returned,
               observation=robot.observe(), blocks=world.blocks())

# 检查：这个脚本没有检查
print("完成")

# 把仿真环境最后的状态存下来，供评分器读取
(out / "run.json").write_text(json.dumps({"robot": "so101", "task": "stack", "seed": seed}))
world.save(out / "final_state.npy")
