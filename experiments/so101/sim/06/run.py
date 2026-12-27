"""实验 6：把“抓起一块积木”这一段交给下层，并让做决定的时间算进机器人的时间。

用法：python run.py 594                 叠积木，由代码做决定，594 是种子
      python run.py 3 --task belt       传送带，3 是布局的编号
      python run.py 3 replay --task belt   按 recorded/ 里录好的决定重放
      python run.py 3 model             由大模型做决定，要用密钥
选项：--no-lower            不走下层，“抓起红色积木”由上层逐次调用，和实验 5 一样
      --latency 1           决策延迟：每次做决定之前仿真先走这么多秒，默认 0
      --speed 2             带子的速度，厘米每秒，默认 1
      --no-limits           传送带上不给红色积木的位置规定时效
      --force 20            途中的检查：夹指上的接触力超过多少牛就停下，默认 15；inf 是不检查
      --limit 1.5           这一段动作的执行上限，默认 8 秒
      --valid 2             这一段动作的有效期，默认 6 秒；inf 是不设
      --stall 30 --at query 让一次决定作出以后过 30 秒才送到：query 是开始 grasp 以后的第一次查询，descend 是第一次下降去抓
      --late 30             等同于 --no-lower --stall 30 --at descend（让上层逐次调用的首次下降决定迟到 30 秒）
      --max-age 10          做一个决定用的时间超过这么多秒，就不执行它；默认不查
      --cancel 1            grasp 开始这么多秒以后取消回合
      --max-time 600        时间的预算，默认 120 秒（带 --latency 或 --stall 时自动放宽到 900 秒）
      --retries 0           一个阶段没有做成时最多重试几次，默认 2
      --record 文件         重放时改用这一份记录
      --out 目录            执行记录和最后的状态存到这个目录
执行记录和最后的状态默认存在 out/ 下面：由代码做决定时是 stack-seed-594 或者 belt-seed-3，另外两种方式在前面加上 replay- 或者 model-。
"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), *([str(HERE.parents[3])] if len(HERE.parents) > 3 else [])]   # 共用的代码在上一级目录

from harness.chat import chat, load
from harness.decide import by_code, by_model, by_record, delayed
from harness.record import Record
from harness.state import State
from harness.view import select
from loop import run
from robots.so101 import connect
from robots.so101 import lower, tools as so101
from tasks import belt, stack, stack_flow

parser = argparse.ArgumentParser()
parser.add_argument("seed", type=int)
parser.add_argument("mode", nargs="?", default="code", choices=["code", "model", "replay"])
parser.add_argument("--task", default="stack", choices=["stack", "belt"])
parser.add_argument("--no-lower", action="store_true")
parser.add_argument("--latency", type=float, default=0.0)
parser.add_argument("--speed", type=float, default=1.0)
parser.add_argument("--no-limits", action="store_true")
parser.add_argument("--force", type=float)
parser.add_argument("--limit", type=float)
parser.add_argument("--valid", type=float)
parser.add_argument("--stall", type=float, default=0.0)
parser.add_argument("--at", default="query", choices=["query", "descend"])
parser.add_argument("--late", type=float)
parser.add_argument("--max-age", type=float)
parser.add_argument("--cancel", type=float)
parser.add_argument("--max-time", type=float, default=None)
parser.add_argument("--retries", type=int, default=2)
parser.add_argument("--max-turns", type=int, default=60)
parser.add_argument("--record")
parser.add_argument("--out")
args = parser.parse_args()
if args.late is not None:
    if args.late <= 0:
        parser.error("--late 必须大于 0")
    args.no_lower, args.stall, args.at = True, args.late, "descend"

if args.mode == "replay":   # 重放时决策延迟照记录里的数
    source = args.record or HERE / "recorded" / f"{args.task}-seed-{args.seed}.jsonl"
    args.latency = json.loads(open(source, encoding="utf-8").readline()).get("latency", 0.0)
if args.max_time is None:
    args.max_time = 900.0 if (args.latency or args.stall) else 120.0
speed = args.speed / 100
world = stack.World(args.seed) if args.task == "stack" else belt.World(args.seed, speed)
robot = connect(world)
for name in ("force", "limit", "valid"):   # 这三个是机器人这一份里的数，这里只为各步的对照改它们
    if getattr(args, name) is not None:
        setattr(lower, name.upper(), getattr(args, name))
name = f"{args.task}-seed-{args.seed}"
out = Path(args.out) if args.out else HERE / "out" / (name if args.mode == "code" else f"{args.mode}-{name}")
out.mkdir(parents=True, exist_ok=True)
record = Record(out / "record.jsonl", robot.now, robot="so101", task=args.task, seed=args.seed, latency=args.latency)
record.truth = lambda: {"blocks": world.blocks()}   # 每次调用的那一行附上积木的真实位置，只供画图和事后分析
limits = belt.limits(speed) if args.task == "belt" and not args.no_limits else None
state = State(robot.now, limits)   # 传送带上红色积木的位置有时效，叠积木的任务没有
tools = so101.tools(robot) + lower.tools(robot)
rules = so101.rules(robot) + lower.rules(robot)

if args.mode == "code":
    decide = by_code(stack_flow.stages(state, "calls" if args.no_lower else "grasp"), args.retries)
elif args.mode == "model":
    config = load()
    decide = by_model(lambda messages, tools: chat(messages, tools, config), stack_flow.FACTS)
else:
    decide = by_record(source)
if args.latency:
    decide = delayed(decide, robot.wait, args.latency)
if args.stall:   # 让一次决定迟到：它作出以后，仿真再走 args.stall 秒才交给循环
    inner, waiting = decide, [True]

    def decide(view, tools):
        decision = inner(view, tools)
        call = decision["call"] or {"name": None, "arguments": {}}
        chosen = call["name"] == "query" if args.at == "query" else call["name"] == "move_gripper" and call["arguments"]["z"] < so101.LOW
        if waiting[0] and chosen:
            robot.wait(args.stall)
            waiting[0] = False
        return decision


def cancelled():
    """grasp 开始 args.cancel 秒以后，操作者取消这个回合。"""
    action = robot.lower.action
    return action is not None and robot.now() - action["started"] >= args.cancel


end = run(stack.INSTRUCTION, tools, decide, robot.observe, robot.now, record, rules=rules,
          max_turns=args.max_turns, max_time=args.max_time, cancelled=cancelled if args.cancel is not None else None,
          confirm=stack_flow.confirming(state), select=select, state=state, remember=lower.remember,
          max_age=args.max_age, halt=lower.halt(robot))
print(f"{end['reason']}：{end['text']}")

# 把仿真环境最后的状态存下来，供评分器读取
(out / "run.json").write_text(json.dumps({"robot": "so101", "task": args.task, "seed": args.seed, "speed": speed}))
world.save(out / "final_state.npy")
