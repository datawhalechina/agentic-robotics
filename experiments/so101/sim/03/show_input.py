"""实验 3：打印某一轮交给大模型的内容，不发请求。

用法：python show_input.py        第 1 轮：系统消息，用户消息，一个工具的定义（以 move_gripper 为例）
      python show_input.py 9      第 9 轮的用户消息
各轮的观测、调用和结果取自录好的记录 recorded/seed-2.jsonl。
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), *([str(HERE.parents[3])] if len(HERE.parents) > 3 else [])]   # 共用的代码在上一级目录

import stack_flow
from decide import prompt
from robots.so101 import connect
from robots.so101.tools import tools as so101_tools
from tasks import stack

turn = int(sys.argv[1]) if len(sys.argv) > 1 else 1
lines = [json.loads(text) for text in open(HERE / "recorded" / "seed-2.jsonl", encoding="utf-8")]
decisions = [index for index, line in enumerate(lines) if line["type"] == "decision"]
before = lines[:decisions[turn - 1]]   # 这一轮做决定之前记下的各行
steps = [{"call": {key: line[key] for key in ("id", "name", "arguments")}, "result": line["result"]}
         for line in before if line["type"] == "tool_call"]
view = {"instruction": stack.INSTRUCTION, "observation": lines[decisions[turn - 1]]["observation"], "steps": steps}
messages, definitions = prompt(view, so101_tools(connect(stack.World(2))), stack_flow.FACTS)
if turn == 1:
    print("== 系统消息\n" + messages[0]["content"])
print("== 用户消息\n" + messages[1]["content"])
if turn == 1:
    tool = definitions[2]["function"]
    print(f"== 工具的定义，共 {len(definitions)} 个，下面是 {tool['name']} 的用途和各个参数")
    print(tool["description"])
    for name, spec in tool["parameters"]["properties"].items():
        print(f"{name}  {json.dumps(spec, ensure_ascii=False)}")
