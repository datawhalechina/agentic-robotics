"""实验 4：用许多个种子各运行一个由代码做决定的回合，统计调用的结果、结束的原因和评分器的判定。

用法：python count.py 0 100                  （种子 0 到 99）
      python count.py 0 100 --retries 0      （后面的选项原样交给 run.py）
"""
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
first, last, options = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3:]
calls = confirming = rejected = missed = late = arrived = unseen = 0
ends, retried, failed = {}, [], []
for seed in range(first, last):
    subprocess.run([sys.executable, "run.py", str(seed), *options], cwd=HERE, capture_output=True, text=True)
    grade = subprocess.run([sys.executable, "../grader/stack.py", f"out/seed-{seed}"], cwd=HERE, capture_output=True, text=True)
    lines = [json.loads(text) for text in open(HERE / "out" / f"seed-{seed}" / "record.jsonl", encoding="utf-8")]
    steps = [line for line in lines if line["type"] == "tool_call"]
    results = [step["result"] for step in steps]
    calls += len(steps)
    confirming += sum("within" in step for step in steps)
    rejected += sum(not result["accepted"] for result in results)
    missed += sum(result.get("achieved") is False for result in results)
    late += sum(result.get("finished") is False for result in results)
    arrived += sum(result.get("finished") is False and result.get("achieved") is True for result in results)
    unseen += sum(step["name"] == "locate" and step["arguments"]["color"] == "red" and "x" not in step["result"] for step in steps)
    stages = [line["text"] for line in lines if line["type"] == "decision"]
    again = sum(now == "定位" and before != "定位" for before, now in zip(stages, stages[1:]))
    if again:
        retried.append(f"{seed}（{again} 次）")
    success = grade.stdout.startswith("成功")
    end = (lines[-1]["reason"], "成功" if success else "失败")
    ends[end] = ends.get(end, 0) + 1
    if not success:
        failed.append(seed)
print(f"种子 {first} 到 {last - 1}，共 {last - first} 个回合")
print(f"工具调用：{calls} 次，其中结束之前的确认发出 {confirming} 次；被门控拒绝：{rejected} 次")
print(f"没有达到效果的调用：{missed} 次")
print(f"超时的调用：{late} 次，其中效果已经达到：{arrived} 次")
print(f"定位红色积木时看不见：{unseen} 次")
print("结束的原因和评分器的判定：" + "，".join(f"{reason} 而{grade} {count} 个" for (reason, grade), count in sorted(ends.items())))
print(f"重试过的种子：{'、'.join(retried) if retried else '没有'}")
print(f"评分器判为失败的种子：{failed}")
