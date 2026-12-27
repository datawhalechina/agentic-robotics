"""执行记录：每个动作追加一行，写过的内容不再修改。

文件的每一行是一段 JSON。第一行记下这个回合用的机器人、任务和种子，之后每个动作一行。
每一行都有类型 type，第一行以外的各行还有时间 time。实验 1 的一行是一个动作，类型是 action。
"""
import json


class Record:
    def __init__(self, path, clock, **start):
        self.file, self.clock = open(path, "w", encoding="utf-8"), clock
        self._write({"type": "start", **start})

    def add(self, kind, **content):
        """追加一行：这一行的类型，现在的时间，以及要记下的内容。"""
        self._write({"type": kind, "time": round(self.clock(), 3), **content})

    def _write(self, line):
        self.file.write(json.dumps(line, ensure_ascii=False) + "\n")
        self.file.flush()
