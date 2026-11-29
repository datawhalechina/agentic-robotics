"""实验 1 的第二步：用许多个种子各运行一个回合，统计脚本打印“完成”的回合数和评分器判为成功的回合数。

用法：python count.py 0 100        （种子 0 到 99）
每个种子先运行脚本，再运行评分器，两者是各自独立的程序。
"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
first, last = int(sys.argv[1]), int(sys.argv[2])
said, passed, disagree = 0, 0, []
for seed in range(first, last):
    run = subprocess.run([sys.executable, "run.py", str(seed)], cwd=HERE, capture_output=True, text=True)
    grade = subprocess.run([sys.executable, "../grader/stack.py", f"out/seed-{seed}"], cwd=HERE, capture_output=True, text=True)
    done, success = "完成" in run.stdout, grade.stdout.startswith("成功")
    said += done
    passed += success
    if done != success:
        disagree.append(seed)
print(f"种子 {first} 到 {last - 1}，共 {last - first} 个回合")
print(f"脚本打印“完成”：{said}")
print(f"评分器判为成功：{passed}")
print(f"两者结果不一致的种子：{disagree}")
