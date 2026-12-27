"""实验 5：回合结束后，将一份执行记录交给大模型并提取一条经验（需配置 API 密钥）。

用法：python extract.py out/seed-594/record.jsonl            打印大模型提取的经验条目
      python extract.py out/seed-594/record.jsonl --show     仅打印发给大模型的消息，不发起请求
经验条目包含三项：when（适用条件）、do（对应做法）与 from（出处）。前两项由大模型填写，第三项由脚本补充。
提取出的条目须经人工审核后再手动写入经验文件（如 experience.json），本脚本不会修改经验文件。
"""
import importlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), *([str(HERE.parents[3])] if len(HERE.parents) > 3 else [])]   # 共用的代码在上一级目录

from harness.chat import chat, load
from harness.decide import short

SYSTEM = ("下面是一台机器人执行一次任务的记录。请从里面总结一条经验，留给以后的任务使用。\n"
          "经验写成带条件的做法：when 写在什么情况下，do 写怎样做。条件要用以后的任务里观测得到的量来写。\n"
          "不要写这一次场景里的具体坐标。只写记录里有依据的内容，一次只写最值得记下的一条。\n"
          "写好以后调用 write_experience 交回。")
WRITE = {"type": "function", "function": {
    "name": "write_experience", "description": "交回一条经验。",
    "parameters": {"type": "object", "properties": {
        "when": {"type": "string", "description": "在什么情况下"},
        "do": {"type": "string", "description": "怎样做"}}, "required": ["when", "do"]}}}


def text_of(lines):
    """把一份执行记录写成文字。任务附在记录上的真值（积木的真实位置）不放进去，执行任务时并不知道它。"""
    start = lines[0]
    instruction = importlib.import_module("tasks." + start["task"]).INSTRUCTION
    out = [f"任务：{instruction}"]
    for line in lines[1:]:
        when = f"{line['time']:.2f} 秒"
        if line["type"] == "decision":
            out.append(f"{when}　决定：{' '.join(line['text'].split())}")
        elif line["type"] == "tool_call":
            number = f"{line['id']}." if "id" in line else "确认时发出的调用："
            out.append(f"{when}　{number} {line['name']} {short(line['arguments'])} → {short(line['result'])}")
        elif line["type"] == "state":
            out += [f"{when}　状态改动：{short(fact)}" for fact in line["changed"]]
        elif line["type"] == "confirm":
            verdict = {True: "成立", False: "不成立", None: "判断不了"}[line["achieved"]]
            out.append(f"{when}　结束之前的确认：{verdict}，{line['reason']}")
        elif line["type"] == "finish":
            out.append(f"{when}　结束：{line['reason']}，{line['text']}")
    return "\n".join(out)


if __name__ == "__main__":
    path = Path(sys.argv[1])
    lines = [json.loads(text) for text in open(path, encoding="utf-8")]
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": text_of(lines)}]
    if "--show" in sys.argv:
        print("== 系统消息\n" + SYSTEM + "\n== 用户消息\n" + messages[1]["content"])
        raise SystemExit
    reply = chat(messages, [WRITE], load())
    written = [call["arguments"] for call in reply["calls"] if call["name"] == "write_experience"]
    if not written or not isinstance(written[0], dict):
        raise SystemExit(f"大模型没有交回一条经验。它的回复：{reply['text']}")
    source = {"task": lines[0]["task"], "seed": lines[0]["seed"], "record": str(path)}
    print(json.dumps({"when": written[0].get("when", ""), "do": written[0].get("do", ""), "from": source}, ensure_ascii=False, indent=2))
