"""执行记录：每个动作追加一行，写过的内容不再修改。

文件的每一行是一段 JSON。第一行记下这个回合用的机器人、任务和种子，之后每个动作一行。
每一行都有类型 type，第一行以外的各行还有时间 time。实验 1 的一行是一个动作，类型是 action。
实验 2 起一行是一次工具调用，类型是 tool_call。实验 3 起另有两种行：decision 是一个决定，finish 是结束的原因。
实验 4 起另有一种行：confirm 是结束之前的确认，写明结论和依据。
实验 5 起另有一种行：state 是一次调用以后状态里改动了的条目。
实验 6 起最后一行可以多一项 halted：结束之前下层停下了没有。
这是完整版。实验 1 讲的是其中的 Record，这里另有打印记录的 show。
查看一份记录（在某个实验的目录里）：python ../harness/record.py out/seed-3/record.jsonl
"""
import json
import sys

LABELS = {"returned": "返回", "result": "返回", "observation": "观测"}   # 打印时这几项用中文标出


class Record:
    truth = None   # 可选的函数，由运行的脚本设置。它返回任务要附在每一行动作或者调用上的内容，只供画图和事后分析

    def __init__(self, path, clock, **start):
        self.file, self.clock = open(path, "w", encoding="utf-8"), clock
        self._write({"type": "start", **start})

    def add(self, kind, **content):
        """追加一行：这一行的类型，现在的时间，以及要记下的内容。"""
        self._write({"type": kind, "time": round(self.clock(), 3), **content})

    def _write(self, line):
        if self.truth and line["type"] in ("action", "tool_call"):
            line.update(self.truth())
        self.file.write(json.dumps(line, ensure_ascii=False) + "\n")
        self.file.flush()


def show(path):
    """打印一份记录。每一行先打印时间、名称和参数，其余各项逐项打印，小数取到四位。

    决定只打印它的说明，它带的调用在下一行。调用有编号时，编号打印在名称的前面。
    """
    for text in open(path, encoding="utf-8"):
        line = _short(json.loads(text))
        kind, time = line.pop("type"), line.pop("time", None)
        if kind == "start":
            print("  ".join(f"{key}={value}" for key, value in line.items()))
            continue
        if kind == "decision":
            took = f"  用时 {line['seconds']} s" if "seconds" in line else ""
            print(f"{time:6.2f} s  决定  {' '.join(line['text'].split())}{took}")
            continue
        if kind == "finish":
            print(f"{time:6.2f} s  结束  {line['reason']}  {line['text']}")
            if "halted" in line:   # 实验 6 起：结束之前下层停下了没有
                print(f"          halted {json.dumps(line['halted'])}")
            continue
        if kind == "confirm":
            verdict = {True: "成立", False: "不成立", None: "判断不了"}[line["achieved"]]
            print(f"{time:6.2f} s  确认  {verdict}  {line['reason']}")
            continue
        if kind == "state":
            for fact in line["changed"]:
                print(f"          状态 {json.dumps(fact, ensure_ascii=False)}")
            continue
        number = f"{line.pop('id')}  " if "id" in line else ""
        if "within" in line:   # 不是做决定的一方发出的调用，标出是谁发出的
            number = f"{line.pop('within')}  "
        arguments = line.pop("arguments", [])
        if isinstance(arguments, dict):
            arguments = [f"{key}={value}" for key, value in arguments.items()]
        print(f"{time:6.2f} s  {number}{line.pop('name', kind)}({', '.join(str(a) for a in arguments)})")
        for key, value in line.items():
            print(f"          {LABELS.get(key, key)} {json.dumps(value, ensure_ascii=False)}")


def _short(value):
    if isinstance(value, float):
        return round(value, 4)
    if isinstance(value, list):
        return [_short(item) for item in value]
    if isinstance(value, dict):
        return {key: _short(item) for key, item in value.items()}
    return value


if __name__ == "__main__":
    show(sys.argv[1])
