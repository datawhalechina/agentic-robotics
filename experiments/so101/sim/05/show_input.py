"""实验 5：按执行记录重建各轮用户消息，对比三种输入整理方案（不发起模型请求）。

用法：python show_input.py out/seed-594/record.jsonl                  逐轮打印三种用户消息的字符数
      python show_input.py out/seed-594/record.jsonl 20               打印第 20 轮“状态 + 最近几步”用户消息
      python show_input.py out/seed-594/record.jsonl 20 --recent 6    保留最近 6 步历史（默认 3 步）
      python show_input.py out/seed-594/record.jsonl 20 --experience recorded/experience.json    在消息中附带经验文件
三种方案依次为：仅全部历史（实验 3、4 做法）、状态加全部历史（本实验默认 select）与状态加最近几步。
状态由脚本根据记录中的调用结果重新经 remember 计算，因此实验 4 的记录同样适用；
任务进度由决策方写入、不存于调用记录中，此处不重建。
"""
import argparse
import importlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), *([str(HERE.parents[3])] if len(HERE.parents) > 3 else [])]   # 共用的代码在上一级目录

import view
from harness.decide import compose
from state import State


def inputs(lines, recent=3, experience=()):
    """逐轮给出三种用户消息：只有全部历史的，状态加全部历史的，状态加最近 recent 步的。lines 是一份执行记录的各行。"""
    remember = importlib.import_module("robots." + lines[0]["robot"] + ".tools").remember
    instruction = importlib.import_module("tasks." + lines[0]["task"]).INSTRUCTION
    clock = [0.0]
    state, steps = State(lambda: clock[0]), []

    def selected(count, observation):
        view.RECENT = count
        return compose(view.select(instruction, observation, steps, state, experience))

    for line in lines[1:]:
        clock[0] = line["time"]
        if line["type"] == "decision":
            yield (compose(view.everything(instruction, line["observation"], steps)),
                   selected(None, line["observation"]), selected(recent, line["observation"]))
        elif line["type"] == "tool_call" and "id" in line:
            call = {key: line[key] for key in ("id", "name", "arguments")}
            steps.append({"call": call, "result": line["result"]})
            remember(state, call, line["result"], line["observation"], line["time"])
        elif line["type"] == "confirm" and line["achieved"] is not True:   # 没有通过的确认在历史里是一次没有被受理的 finish
            steps.append({"call": {"id": line["id"], "name": "finish", "arguments": {"outcome": "done"}},
                          "result": {"accepted": False, "reason": line["reason"]}})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("record")
    parser.add_argument("turn", nargs="?", type=int)
    parser.add_argument("--recent", type=int, default=3)
    parser.add_argument("--experience")
    args = parser.parse_args()
    lines = [json.loads(text) for text in open(args.record, encoding="utf-8")]
    experience = json.loads(Path(args.experience).read_text(encoding="utf-8")) if args.experience else ()
    if args.turn is None:
        print(f"  轮  全部历史  状态加全部历史  状态加最近 {args.recent} 步")
    for turn, (history, full, short) in enumerate(inputs(lines, args.recent, experience), start=1):
        if args.turn is None:
            print(f"{turn:4d}  {len(history):8d}  {len(full):14d}  {len(short):15d}")
        elif turn == args.turn:
            print(f"== 状态加最近 {args.recent} 步，{len(short)} 个字符\n{short}")
