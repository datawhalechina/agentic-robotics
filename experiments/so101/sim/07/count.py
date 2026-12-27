"""实验 7：用许多个种子各运行一个由代码做决定的回合，统计结束的原因、评分器的判定、回合所用的时间、调用的次数和绿色积木有没有被碰动。

用法：python count.py 0 100 --flow stack_flow        （不同高度的任务，种子 0 到 99，后面的选项原样交给 run.py）
      python count.py 0 100 --task stack --flow place_flow --skills --trial
不同高度的任务按绿色积木的高度分开统计。每个回合的执行记录存在 out/ 下以选项命名的目录里。
"""
import json
import math
import statistics
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
first, last, options = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3:]
task = options[options.index("--task") + 1] if "--task" in options else "heights"
label = "-".join([task] + [word.lstrip("-") for word in options if word not in ("--task", task)])
KEYS = ("回合", "成功", "报告完成而失败", "放弃而成功", "放弃而失败", "其他", "上层的调用", "技能里的调用", "place_on 受理", "没有受理", "绿色积木被推开", "绿色积木倒了")
rows, reasons, times = {}, {}, {}
for seed in range(first, last):
    folder = f"out/{label}/seed-{seed}"
    subprocess.run([sys.executable, "run.py", str(seed), *options, "--out", folder], cwd=HERE, capture_output=True, text=True)
    grade = subprocess.run([sys.executable, f"../grader/{task}.py", folder], cwd=HERE, capture_output=True, text=True)
    lines = [json.loads(text) for text in open(HERE / folder / "record.jsonl", encoding="utf-8")]
    calls = [line for line in lines if line["type"] == "tool_call"]
    upper = [line for line in calls if "id" in line]
    places = [line for line in upper if line["name"] == "place_on"]
    if task == "heights":
        sys.path[:0] = [str(HERE.parent), str(HERE.parents[3])]
        from tasks.heights import height
        key = f"{round(height(seed) * 1000)} mm"
    else:
        key = "全部"
    row = rows.setdefault(key, dict.fromkeys(KEYS, 0))
    success, reason = grade.stdout.startswith("成功"), lines[-1]["reason"]
    end = {("done", True): "成功", ("done", False): "报告完成而失败", ("give_up", True): "放弃而成功", ("give_up", False): "放弃而失败"}
    row["回合"] += 1
    times.setdefault(key, []).append(lines[-1]["time"])
    row[end.get((reason, success), "其他")] += 1
    row["上层的调用"] += len(upper)
    row["技能里的调用"] += sum(line.get("within") == "place_on" for line in calls)
    row["place_on 受理"] += sum(line["result"]["accepted"] for line in places)
    row["没有受理"] += sum(not line["result"]["accepted"] for line in places)
    for line in places:
        if not line["result"]["accepted"]:
            why = line["result"]["reason"].split("，", 1)[-1] if "高度是" in line["result"]["reason"] else line["result"]["reason"]
            reasons[why] = reasons.get(why, 0) + 1
    # 绿色积木从开头到结束被推开了多远，高度变了没有。用的是执行记录里附带的真实位置
    start, final = calls[0]["blocks"]["green"], calls[-1]["blocks"]["green"]
    row["绿色积木被推开"] += math.dist(start[:2], final[:2]) > 0.005
    row["绿色积木倒了"] += abs(start[2] - final[2]) > 0.003
print(f"种子 {first} 到 {last - 1}，共 {last - first} 个回合，选项 {' '.join(options) or '（无）'}")
for key, row in sorted(rows.items(), key=lambda item: (len(item[0]), item[0])):
    n = row["回合"]
    ends = "，".join(f"{name} {row[name]}" for name in ("成功", "报告完成而失败", "放弃而成功", "放弃而失败", "其他") if row[name])
    line = f"{key}：{n} 个回合，{ends}；回合所用时间的中位 {statistics.median(times[key]):.1f} 秒；上层每回合 {row['上层的调用'] / n:.1f} 次调用"
    if row["技能里的调用"]:
        line += f"，技能里 {row['技能里的调用'] / n:.1f} 次；place_on 受理 {row['place_on 受理']} 次，没有受理 {row['没有受理']} 次"
    print(line + f"；绿色积木被推开超过 5 mm 的 {row['绿色积木被推开']} 个，倒了的 {row['绿色积木倒了']} 个")
for why, number in sorted(reasons.items(), key=lambda item: -item[1]):
    print(f"没有受理的原因：{why}，{number} 次")
