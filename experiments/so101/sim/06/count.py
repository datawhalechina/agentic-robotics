"""实验 6：用许多个种子各运行一个由代码做决定的回合，统计调用的次数、回合用的时间、下层的动作怎样停下和评分器的判定。

用法：python count.py 0 100                          （叠积木，种子 0 到 99）
      python count.py 0 100 --task belt --latency 1  （后面的选项原样交给 run.py）
"""
import json
import math
import statistics
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
first, last, options = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3:]
task = options[options.index("--task") + 1] if "--task" in options else "stack"
calls = queries = refused = late = empty = pushed = 0
times, seconds, furthest = [], [], 0.0
stops, ends, failed = {}, {}, []
for seed in range(first, last):
    subprocess.run([sys.executable, "run.py", str(seed), *options], cwd=HERE, capture_output=True, text=True)
    folder = f"out/{task}-seed-{seed}"
    grade = subprocess.run([sys.executable, f"../grader/{task}.py", folder], cwd=HERE, capture_output=True, text=True)
    lines = [json.loads(text) for text in open(HERE / folder / "record.jsonl", encoding="utf-8")]
    steps = [line for line in lines if line["type"] == "tool_call" and "within" not in line]
    calls += len(steps)
    queries += sum(step["name"] == "query" for step in steps)
    refused += sum(not step["result"]["accepted"] for step in steps)
    late += sum("做这个决定用了" in step["result"].get("reason", "") for step in steps if not step["result"]["accepted"])
    empty += sum(step["name"] == "set_gripper" and step["arguments"]["state"] == "close" and step["result"].get("achieved") is False
                 for step in steps)
    for step in steps:   # 下层的一段动作停下时的报告
        if step["name"] == "query" and "stopped_by" in step["result"]:
            stops[step["result"]["stopped_by"]] = stops.get(step["result"]["stopped_by"], 0) + 1
            seconds.append(step["result"]["seconds"])
    # 从开头到抓的阶段结束，绿色和蓝色积木被推动了多远
    stage, before, after = None, steps[0]["blocks"], None
    for line in lines:
        if line["type"] == "decision":
            stage = line["text"]
        elif line["type"] == "tool_call" and stage == "抓起红色积木":
            after = line["blocks"]
    if after:
        moved = max(math.dist(before[color][:2], after[color][:2]) for color in ("green", "blue"))
        pushed, furthest = pushed + (moved > 0.002), max(furthest, moved)
    times.append(lines[-1]["time"])
    success = grade.stdout.startswith("成功")
    end = (lines[-1]["reason"], "成功" if success else "失败")
    ends[end] = ends.get(end, 0) + 1
    if not success:
        failed.append(seed)
count = last - first
print(f"种子 {first} 到 {last - 1}，共 {count} 个回合")
print(f"工具调用：{calls} 次，平均每个回合 {calls / count:.1f} 次，其中查询 {queries} 次")
print(f"一个回合所用的时间：中位 {statistics.median(times):.1f} 秒，最长 {max(times):.1f} 秒")
if stops:
    print("下层的动作停下的原因：" + "，".join(f"{reason} {number} 次" for reason, number in sorted(stops.items()))
          + f"；用时 {min(seconds):.2f} 到 {max(seconds):.2f} 秒")
print(f"没有受理的调用：{refused} 次，其中决定来迟了的 {late} 次；闭合以后没有夹着积木：{empty} 次")
print(f"抓的阶段里别的积木被推动超过 2 mm 的回合：{pushed} 个，最多 {furthest * 1000:.1f} mm")
print("结束的原因和评分器的判定：" + "，".join(f"{reason} 而{grade} {number} 个" for (reason, grade), number in sorted(ends.items())))
print(f"评分器判为失败的种子：{failed}")
