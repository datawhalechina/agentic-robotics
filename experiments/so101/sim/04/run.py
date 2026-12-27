"""实验 4：在实验 3 的循环上加了效果的检查、时限、结束之前的确认和有上限的恢复。

用法：python run.py 594            由代码做决定，594 是种子
      python run.py 16 replay      按 recorded/seed-16.jsonl 里录好的决定重放
      python run.py 16 model       由大模型做决定，要用密钥
选项：--retries 0                  一个阶段没有做成时最多重试几次，默认 2
      --restart 1                  重试时从第几个阶段重新做，默认 0，也就是从定位重新做
      --move-limit 3               把 move_gripper 的时限改成 3 秒
      --resend                     对照用：下降去抓没有到达时不换方向，原样再发
      --max-turns 10               轮数的预算
      --record 文件                重放时改用这一份记录
执行记录和最后的状态存在 out/ 下面：由代码做决定时是 seed-594，另外两种方式在前面加上 replay- 或者 model-。
"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), *([str(HERE.parents[3])] if len(HERE.parents) > 3 else [])]   # 共用的代码在上一级目录

import stack_flow
from decide import by_code, by_model, by_record
from harness.chat import chat, load
from harness.record import Record
from loop import run
from robots.so101 import connect
from robots.so101 import tools as so101
from tasks import stack

parser = argparse.ArgumentParser()
parser.add_argument("seed", type=int)
parser.add_argument("mode", nargs="?", default="code", choices=["code", "model", "replay"])
parser.add_argument("--retries", type=int, default=2)
parser.add_argument("--restart", type=int, default=0)
parser.add_argument("--move-limit", type=float)
parser.add_argument("--resend", action="store_true")
parser.add_argument("--max-turns", type=int, default=60)
parser.add_argument("--record")
args = parser.parse_args()

world = stack.World(args.seed)
robot = connect(world)
if args.move_limit is not None:
    so101.LIMITS["move_gripper"] = args.move_limit   # 时限是机器人这一份里的数，这里只为演示改它
out = HERE / "out" / (f"seed-{args.seed}" if args.mode == "code" else f"{args.mode}-seed-{args.seed}")
out.mkdir(parents=True, exist_ok=True)
record = Record(out / "record.jsonl", robot.now, robot="so101", task="stack", seed=args.seed)
record.truth = lambda: {"blocks": world.blocks()}   # 每次调用的那一行附上积木的真实位置，只供画图和事后分析

if args.mode == "code":
    decide = by_code(stack_flow.stages(args.resend), args.retries, args.restart)
elif args.mode == "model":
    config = load()
    decide = by_model(lambda messages, tools: chat(messages, tools, config), stack_flow.FACTS)
else:
    decide = by_record(args.record or HERE / "recorded" / f"seed-{args.seed}.jsonl")

end = run(stack.INSTRUCTION, so101.tools(robot), decide, robot.observe, robot.now, record,
          rules=so101.rules(robot), max_turns=args.max_turns, confirm=stack_flow.confirm)
print(f"{end['reason']}：{end['text']}")

# 把仿真环境最后的状态存下来，供评分器读取
(out / "run.json").write_text(json.dumps({"robot": "so101", "task": "stack", "seed": args.seed}))
world.save(out / "final_state.npy")
