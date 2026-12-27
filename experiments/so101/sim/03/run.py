"""实验 3：用循环把红色积木叠到绿色积木上，做决定的方式可以换。

用法：python run.py 51             由代码做决定，51 是种子
      python run.py 2 replay       按 recorded/seed-2.jsonl 里录好的决定重放
      python run.py 2 model        由大模型做决定，要用密钥
选项：--max-turns 10               轮数的预算
      --cancel-at 4                过了第 4 秒就请求取消
      --directions 1               下降抓取时最多尝试几个方向（默认尝试全部方向）
      --record 文件                重放时改用这一份记录
执行记录和最后的状态存在 out/ 下面：由代码做决定时是 seed-51，另外两种方式在前面加上 replay- 或者 model-。
"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), *([str(HERE.parents[3])] if len(HERE.parents) > 3 else [])]   # 共用的代码在上一级目录

import stack_flow
from chat import chat, load
from decide import by_code, by_model, by_record
from harness.record import Record
from loop import run
from robots.so101 import connect
from robots.so101.tools import rules as so101_rules
from robots.so101.tools import tools as so101_tools
from tasks import stack

parser = argparse.ArgumentParser()
parser.add_argument("seed", type=int)
parser.add_argument("mode", nargs="?", default="code", choices=["code", "model", "replay"])
parser.add_argument("--max-turns", type=int, default=60)
parser.add_argument("--cancel-at", type=float)
parser.add_argument("--directions", type=int)
parser.add_argument("--record")
args = parser.parse_args()
if args.directions is not None:
    if args.directions < 1:
        parser.error("--directions 必须为正整数")
    stack_flow.TURNS = stack_flow.TURNS[:args.directions]

world = stack.World(args.seed)
robot = connect(world)
out = HERE / "out" / (f"seed-{args.seed}" if args.mode == "code" else f"{args.mode}-seed-{args.seed}")
out.mkdir(parents=True, exist_ok=True)
record = Record(out / "record.jsonl", robot.now, robot="so101", task="stack", seed=args.seed)
record.truth = lambda: {"blocks": world.blocks()}   # 每次调用的那一行附上积木的真实位置，只供画图和事后分析

if args.mode == "code":
    decide = by_code(stack_flow.stages())
elif args.mode == "model":
    config = load()
    decide = by_model(lambda messages, tools: chat(messages, tools, config), stack_flow.FACTS)
else:
    decide = by_record(args.record or HERE / "recorded" / f"seed-{args.seed}.jsonl")
cancelled = (lambda: robot.now() >= args.cancel_at) if args.cancel_at is not None else None

end = run(stack.INSTRUCTION, so101_tools(robot), decide, robot.observe, robot.now, record,
          rules=so101_rules(robot), max_turns=args.max_turns, cancelled=cancelled)
print(f"{end['reason']}：{end['text']}")

# 把仿真环境最后的状态存下来，供评分器读取
(out / "run.json").write_text(json.dumps({"robot": "so101", "task": "stack", "seed": args.seed}))
world.save(out / "final_state.npy")
