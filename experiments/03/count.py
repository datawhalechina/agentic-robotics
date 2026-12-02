"""实验 3：用许多个种子各运行一个由代码做决定的回合，统计调用、结束的原因和评分器的判定。

用法：python count.py 0 100        （种子 0 到 99）
"""
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
first, last = int(sys.argv[1]), int(sys.argv[2])
calls, rejected, reasons, passed, failed = 0, 0, {}, 0, []
for seed in range(first, last):
    subprocess.run([sys.executable, "run.py", str(seed)], cwd=HERE, capture_output=True, text=True)
    grade = subprocess.run([sys.executable, "../grader/stack.py", f"out/seed-{seed}"], cwd=HERE, capture_output=True, text=True)
    lines = [json.loads(text) for text in open(HERE / "out" / f"seed-{seed}" / "record.jsonl", encoding="utf-8")]
    steps = [line for line in lines if line["type"] == "tool_call"]
    calls += len(steps)
    rejected += sum(not step["result"]["accepted"] for step in steps)
    reason = lines[-1]["reason"]
    reasons[reason] = reasons.get(reason, 0) + 1
    if grade.stdout.startswith("成功"):
        passed += 1
    else:
        failed.append(seed)
print(f"种子 {first} 到 {last - 1}，共 {last - first} 个回合")
print(f"工具调用：{calls} 次，被门控拒绝：{rejected} 次")
print("结束的原因：" + "，".join(f"{reason} {count} 个" for reason, count in reasons.items()))
print(f"评分器判为成功：{passed}")
print(f"评分器判为失败的种子：{failed}")
