"""实验 7：运行一个回合。它替我们补上机器人的名称，再调用上一级目录的通用脚本 run.py。

用法：python run.py 3                              不同高度的任务，种子 3，由代码做决定
      python run.py 3 --flow stack_flow            改用叠积木的流程
      python run.py 3 --task stack --flow place_flow --skills --trial   叠积木，放下的一段用技能
      python run.py 8 --record recorded/heights-seed-8.jsonl --skills --trial   重放预录记录（自动设为 replay 并存到 out/replay-*）
选项：--task heights        任务，默认是不同高度的任务；另有 stack（叠积木）和 belt（传送带）
      --record 文件         指定预录记录文件；未另写 --decide 或 --out 时，自动按重放模式输出到 out/replay-<任务>-seed-<种子>
      其余的选项原样交给上一级目录的 run.py，见那个文件开头的说明
另有两个只用来对照的选项，在第二步与练习中使用：
      --no-scope            不检查技能的前置条件
      --rule empty          门控里“夹爪闭合时不能下降到 0.04 米以下”这条前提，换成 rules.py 里只管空夹爪的一条
"""
import runpy
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), *([str(HERE.parents[3])] if len(HERE.parents) > 3 else [])]   # 共用的代码在上一级目录

options = sys.argv[2:]
task = options[options.index("--task") + 1] if "--task" in options else "heights"
if "--task" not in options:
    options += ["--task", task]
if "--record" in options:
    if "--decide" not in options:
        options += ["--decide", "replay"]
    if "--out" not in options:
        options += ["--out", f"out/replay-{task}-seed-{sys.argv[1]}"]

if "--no-scope" in options:   # 对照用：读入技能时不加前置条件
    options.remove("--no-scope")
    from harness import skills
    provide = skills.provide
    skills.provide = lambda *given, **named: provide(*given, **named, scope=False)

if "--rule" in options:       # 对照用：换掉一条前提
    at = options.index("--rule")
    del options[at:at + 2]
    from robots.so101 import tools as so101
    from rules import empty_when_low
    original = so101.rules
    so101.rules = lambda robot: [rule for rule in original(robot) if rule.__name__ != "open_when_low"] + [empty_when_low]

sys.argv = [str(HERE.parent / "run.py"), "--robot", "so101", "--seed", sys.argv[1], *options]
runpy.run_path(sys.argv[0], run_name="__main__")
