"""实验 5：在实验 4 的循环基础上增加状态、输入整理与经验。

用法：python run.py 594            由代码编排决策（594 为随机种子）
      python run.py 594 replay     按 recorded/seed-594.jsonl 预录决策重放
      python run.py 594 model      由大模型决策（需配置 API 密钥）
选项：--relocate always            放置前何时重新定位绿色积木：void 为作废时重定位（默认），always 为每次重定位，never 为不重定位
      --near 0.05                  夹爪降至积木高度时，将多少米以内的邻近积木标为作废（默认 0.075 米）
      --centred 0.010              判定红色积木放正时的水平偏差上限（默认 0.013 米）
      --avoid                      按练习 1 中人工总结的经验选择下降抓取方向
      --recent 3                   传入 decide 的历史仅保留最近 3 步；默认保留全部历史
      --history all                对照用：仅传入指令、观测与全部历史，不附带状态与经验（同实验 4）
      --experience 文件            将指定文件中的经验条目放进每轮输入
      --retries 0                  单个阶段失败时的最大重试次数（默认 2）
      --max-turns 10               轮数预算上限
      --record 文件                重放时指定其他执行记录文件
执行记录与最终状态保存在 out/ 下：代码编排目录名为 seed-594，其余模式带 replay- 或 model- 前缀。
"""
import argparse
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), *([str(HERE.parents[3])] if len(HERE.parents) > 3 else [])]   # 共用的代码在上一级目录

import stack_flow
from harness.chat import chat, load
from harness.decide import by_code, by_model, by_record
from harness.record import Record
from loop import run
from robots.so101 import connect
from robots.so101 import tools as so101
from state import State
from tasks import stack
import view
from view import everything, select

parser = argparse.ArgumentParser()
parser.add_argument("seed", type=int)
parser.add_argument("mode", nargs="?", default="code", choices=["code", "model", "replay"])
parser.add_argument("--relocate", default="void", choices=["void", "always", "never"])
parser.add_argument("--near", type=float)
parser.add_argument("--centred", type=float)
parser.add_argument("--avoid", action="store_true")
parser.add_argument("--history", default="recent", choices=["recent", "all"])
parser.add_argument("--recent", type=int)
parser.add_argument("--experience")
parser.add_argument("--retries", type=int, default=2)
parser.add_argument("--max-turns", type=int, default=60)
parser.add_argument("--record")
args = parser.parse_args()

world = stack.World(args.seed)
robot = connect(world)
if args.near is not None:
    so101.NEAR = args.near   # 这是机器人这一份里的数，这里只为练习改它
if args.centred is not None:
    if not math.isfinite(args.centred) or args.centred < 0:
        parser.error("--centred 必须为非负有限数")
    stack_flow.CENTRED = args.centred
if args.recent is not None:
    view.RECENT = args.recent
out = HERE / "out" / (f"seed-{args.seed}" if args.mode == "code" else f"{args.mode}-seed-{args.seed}")
out.mkdir(parents=True, exist_ok=True)
record = Record(out / "record.jsonl", robot.now, robot="so101", task="stack", seed=args.seed)
record.truth = lambda: {"blocks": world.blocks()}   # 每次调用的那一行附上积木的真实位置，只供画图和事后分析
state = State(robot.now)   # 叠积木的任务里积木不会自己动，不给按时间算的时效
experience = json.loads(Path(args.experience).read_text(encoding="utf-8")) if args.experience else ()

if args.mode == "code":
    decide = by_code(stack_flow.stages(state, args.relocate, args.avoid), args.retries)
elif args.mode == "model":
    config = load()
    decide = by_model(lambda messages, tools: chat(messages, tools, config), stack_flow.FACTS)
else:
    decide = by_record(args.record or HERE / "recorded" / f"seed-{args.seed}.jsonl")

end = run(stack.INSTRUCTION, so101.tools(robot), decide, robot.observe, robot.now, record,
          rules=so101.rules(robot), max_turns=args.max_turns, confirm=stack_flow.confirming(state),
          select=everything if args.history == "all" else select, state=state, remember=so101.remember,
          experience=experience)
print(f"{end['reason']}：{end['text']}")

# 把仿真环境最后的状态存下来，供评分器读取
(out / "run.json").write_text(json.dumps({"robot": "so101", "task": "stack", "seed": args.seed}))
world.save(out / "final_state.npy")
