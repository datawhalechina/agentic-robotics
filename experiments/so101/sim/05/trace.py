"""实验 5：从执行记录中查找程序何时定位绿色积木、何时按这组坐标放低夹爪（不运行仿真）。

用法：python trace.py ../04/out/seed-594/record.jsonl
“测得”指成功定位到绿色积木的 locate 调用；“使用”指夹持红块降至放置高度的 move_gripper 调用，
其目标坐标取自此前最近一次测得。末尾输出下降结束时目标坐标与绿色积木真实位置的水平距离，
真实位置取自仿真附在记录中的 blocks 字段，仅用于事后分析。
"""
import json
import math
import sys

lines = [json.loads(text) for text in open(sys.argv[1], encoding="utf-8")]
measured = None
for line in lines:
    if line["type"] != "tool_call" or "id" not in line:
        continue
    arguments, result = line["arguments"], line["result"]
    if line["name"] == "locate" and arguments["color"] == "green" and "x" in result:
        measured = line
    elif line["name"] == "move_gripper" and 0.04 < arguments["z"] < 0.05 and measured:
        at, off = measured["result"], math.dist([arguments["x"], arguments["y"]], line["blocks"]["green"][:2])
        print(f"第 {measured['id']} 次调用（{measured['time']:.2f} s）测得绿色积木中心的坐标为 ({at['x']:.4f}, {at['y']:.4f})。\n"
              f"第 {line['id']} 次调用（{line['time']:.2f} s）时，夹爪按这组坐标下降至放置高度。"
              f"两次调用相隔 {line['time'] - measured['time']:.2f} s，目标位置与绿色积木中心的水平偏差为 {off * 1000:.1f} mm")
