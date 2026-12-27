"""实验 6：从一份执行记录里列出每一次闭合夹爪去抓红色积木时，用的位置是什么时候测得的，这期间积木走了多远。

用法：python chase.py out/belt-seed-3/record.jsonl
只看由上层逐次调用的回合（--no-lower）。每次闭合打印一行：定位红色积木的时刻，闭合结束的时刻，
这段时间里红色积木实际移动了多远，以及是否夹住。积木实际的位置取自记录里每次调用附带的 blocks，执行任务时并不知道。
"""
import json
import math
import sys

located = None   # 最近一次定位到红色积木：时刻，以及当时积木实际的位置
for text in open(sys.argv[1], encoding="utf-8"):
    line = json.loads(text)
    if line["type"] != "tool_call":
        continue
    if line["name"] == "locate" and line["arguments"]["color"] == "red" and "x" in line["result"]:
        located = (line["time"], line["blocks"]["red"])
    elif line["name"] == "set_gripper" and line["arguments"]["state"] == "close" and located:
        moved = math.dist(located[1][:2], line["blocks"]["red"][:2])
        held = "夹住了" if line["result"].get("achieved") else "没有夹住"
        print(f"{located[0]:6.2f} s 定位，{line['time']:6.2f} s 闭合，隔了 {line['time'] - located[0]:.2f} 秒，积木走了 {moved * 1000:5.1f} mm，{held}")
