"""实验 5：对多个随机种子批量运行代码编排回合，统计定位次数、状态作废、结束原因与评分结果。

用法：python count.py 0 100                      （种子 0 到 99）
      python count.py 0 100 --relocate always    （其余选项原样传给 run.py）
"""
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
first, last, options = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3:]
calls = confirming = locates = voided = again = missed = 0
ends, retried, failed = {}, [], []
for seed in range(first, last):
    subprocess.run([sys.executable, "run.py", str(seed), *options], cwd=HERE, capture_output=True, text=True)
    grade = subprocess.run([sys.executable, "../grader/stack.py", f"out/seed-{seed}"], cwd=HERE, capture_output=True, text=True)
    lines = [json.loads(text) for text in open(HERE / "out" / f"seed-{seed}" / "record.jsonl", encoding="utf-8")]
    steps = [line for line in lines if line["type"] == "tool_call"]
    calls += len(steps)
    confirming += sum("within" in step for step in steps)
    locates += sum(step["name"] == "locate" for step in steps)
    missed += sum(step["result"].get("achieved") is False for step in steps)
    # 绿色积木的位置因为夹爪在旁边下降而作废的回合，以及放下之前重新定位它的次数
    changed = [fact for line in lines if line["type"] == "state" for fact in line["changed"]]
    voided += any(fact["object"] == "green_block" and "下降" in fact.get("void", "") for fact in changed)
    stage = None
    for line in lines:
        if line["type"] == "decision":
            stage = line["text"]
        elif line["type"] == "tool_call" and "within" not in line and stage == "放到绿色积木上":
            again += line["name"] == "locate" and line["arguments"]["color"] == "green" and "x" in line["result"]
    stages = [line["text"] for line in lines if line["type"] == "decision"]
    restarts = sum(now == "定位" and before != "定位" for before, now in zip(stages, stages[1:]))
    if restarts:
        retried.append(f"{seed}（{restarts} 次）")
    success = grade.stdout.startswith("成功")
    end = (lines[-1]["reason"], "成功" if success else "失败")
    ends[end] = ends.get(end, 0) + 1
    if not success:
        failed.append(seed)
print(f"种子 {first} 到 {last - 1}，共 {last - first} 个回合")
print(f"工具调用：{calls} 次，其中定位 {locates} 次，结束之前的确认发出 {confirming} 次")
print(f"绿色积木的位置作废过的回合：{voided} 个；放下之前重新定位绿色积木：{again} 次")
print(f"没有达到效果的调用：{missed} 次")
print("结束的原因和评分器的判定：" + "，".join(f"{reason} 而{grade} {count} 个" for (reason, grade), count in sorted(ends.items())))
print(f"重试过的种子：{'、'.join(retried) if retried else '没有'}")
print(f"评分器判为失败的种子：{failed}")
