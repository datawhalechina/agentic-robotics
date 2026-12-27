"""运行一个回合：按名称取得机器人和任务，把 Harness 的各个部分接起来。

用法（在某个实验的目录里）：
      python ../run.py --robot so101 --task stack --seed 3 --decide flow
      python ../run.py --robot so101 --task belt --seed 3 --decide flow --latency 1
选项：--robot so101       机器人的名称，robots/ 下的一个目录
      --task belt           任务的名称，tasks/ 下的一个文件
      --seed 3              种子，决定起始的布局
      --decide flow         做决定的方式：flow 是由代码，用任务旁边的流程；model 是由大模型，要用密钥；replay 是按一份执行记录重放
      --record 文件         重放时用这一份记录（未指定 --decide/--seed/--out 时自动推为 replay、记录首行种子与 out/replay-任务-seed-种子）
      --latency 1           决策延迟：每次做决定之前仿真先走这么多秒，默认 0；重放时照记录里的数
      --max-time 600        时间的预算，默认 120 秒（带决策延迟时自动放宽到 900 秒）
      --flow place_flow     由代码做决定时用哪个流程，tasks/ 下的一个文件；默认用任务指定的那一个
      --skills              读入技能库，把这台机器人能用的技能提供给做决定的一方；不加时没有技能。
                            后面可以跟一个目录，改用那里的技能库，默认是 skills/
      --trial               试用的技能也提供。默认只提供在这台机器人上已验证的
      --out 目录            执行记录和最后的状态存到这个目录，默认是 out/任务-seed-种子（带 --without 时加 -without-... 后缀）
      --without 部件        拔掉一个已接入的 Harness 部件再跑，可重复指定：gate（门控前提）、confirm（结束前确认）、state（状态更新）、lower（下层）
评分器是另一个程序：python ../grader/belt.py out/belt-seed-3
"""
import argparse
import importlib
import json
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[3])]

from harness.chat import chat, load
from harness import skills
from harness.decide import by_code, by_model, by_record, delayed
from harness.loop import run
from harness.record import Record
from harness.state import State
from harness.view import select

parser = argparse.ArgumentParser()
parser.add_argument("--robot", required=True)
parser.add_argument("--task", required=True)
parser.add_argument("--seed", type=int)
parser.add_argument("--decide", choices=["flow", "model", "replay"])
parser.add_argument("--record")
parser.add_argument("--latency", type=float, default=0.0)
parser.add_argument("--max-time", type=float, default=None)
parser.add_argument("--out")
parser.add_argument("--without", choices=["gate", "confirm", "state", "lower"], action="append", default=[])
parser.add_argument("--flow")
parser.add_argument("--skills", nargs="?", const=str(skills.LIBRARY))
parser.add_argument("--trial", action="store_true")
args, extra = parser.parse_known_args()
if args.robot == "unitree_r17a" or args.task in ("marker", "marker_insert"):
    parser.error("R1-7A 马克笔实验正在更新，旧入口已停用。")
if extra:
    parser.error(f"未知参数 {extra}")
if args.decide is None:
    args.decide = "replay" if args.record else "flow"
if args.decide == "replay":
    if not args.record:
        parser.error("--decide replay 需要配合 --record 使用")
    header = json.loads(open(args.record, encoding="utf-8").readline())
    args.latency = header.get("latency", 0.0)
    if args.seed is None:
        args.seed = header.get("seed", 0)
if args.seed is None:
    args.seed = 0
if args.max_time is None:
    args.max_time = 900.0 if args.latency else 120.0
without = set(args.without)
if "state" in without and args.decide == "flow":
    parser.error("--without state 需要配合 --decide replay 或 model 使用")

# 任务这一方：场景、指令，可选的时效和 max_age；任务旁边的流程
task = importlib.import_module(f"tasks.{args.task}")
if args.robot not in task.ROBOTS:
    sys.exit(f"任务 {args.task} 建在 {'、'.join(task.ROBOTS)} 的模型上，不支持 {args.robot}")
flow = importlib.import_module(f"tasks.{getattr(task, 'FLOW', args.task + '_flow')}")
if args.flow:   # 实验 7 起：可以另外指定流程
    flow = importlib.import_module(f"tasks.{args.flow}")
world = task.World(args.seed)

# 机器人这一方：连接，工具、前提和 remember；有下层时另有三个工具、两条前提和 halt
package = importlib.import_module(f"robots.{args.robot}")
robot = package.connect(world)
part = importlib.import_module(f"robots.{args.robot}.tools")
tools, rules, remember, halt = part.tools(robot), part.rules(robot), part.remember, None
layered = (Path(package.__file__).parent / "lower.py").exists() and "lower" not in without
if layered:
    lower = importlib.import_module(f"robots.{args.robot}.lower")
    tools, rules = tools + lower.tools(robot), rules + lower.rules(robot)
    remember, halt = lower.remember, lower.halt(robot)

# Harness 保存的两样：执行记录和状态
default_out = f"out/replay-{args.task}-seed-{args.seed}" if args.decide == "replay" else f"out/{args.task}-seed-{args.seed}"
if args.without:
    default_out += f"-without-{'-'.join(args.without)}"
out = Path(args.out or default_out)
out.mkdir(parents=True, exist_ok=True)
offered = skills.load(args.robot, tools, args.trial, args.skills)[0] if args.skills else []
start = {"skills": {skill["name"]: f"{skill['manifest']['version']} {skill['status']}" for skill in offered}} if args.skills else {}
record = Record(out / "record.jsonl", robot.now, robot=args.robot, task=args.task, seed=args.seed, latency=args.latency, **start)
if hasattr(world, "blocks"):
    record.truth = lambda: {"blocks": world.blocks()}   # 每次调用的那一行附上真实的位置，只供画图和事后分析
state = State(robot.now, task.limits() if hasattr(task, "limits") else None)

# 技能：读入正文的工具，各条可执行技能的工具和前置条件；输入里增加技能目录
if offered:
    tools, rules = skills.provide(offered, tools, rules, robot.observe, robot.now, record, state, remember)
    select = skills.selecting(select, offered)
if "gate" in without:
    rules = ()
if "state" in without:
    remember, select = None, None
confirm = None if "confirm" in without else flow.confirming(state)

# 做决定的一方
if args.decide == "flow":
    decide = by_code(flow.stages(state, "grasp" if layered else "calls"), retries=2)
elif args.decide == "model":
    config = load()
    decide = by_model(lambda messages, tools: chat(messages, tools, config), flow.FACTS)
else:
    decide = by_record(args.record)
if args.latency:
    decide = delayed(decide, robot.wait, args.latency)

end = run(task.INSTRUCTION, tools, decide, robot.observe, robot.now, record, rules=rules,
          max_time=args.max_time, confirm=confirm, select=select, state=state, remember=remember,
          max_age=getattr(task, "MAX_AGE", None), halt=halt)
print(f"{end['reason']}：{end['text']}")

# 把仿真环境最后的状态存下来，供评分器读取
(out / "run.json").write_text(json.dumps({"robot": args.robot, "task": args.task, "seed": args.seed,
                                          "speed": getattr(world, "speed", None)}))
world.save(out / "final_state.npy")
