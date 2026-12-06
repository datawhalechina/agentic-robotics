"""状态：Harness 维护的环境事实与任务进度。

环境事实按对象记录，每条包含六项：对象 object、内容 content、来源 source、取得时刻 time、成立条件 condition
与状况 status。来源取 observed（观测）、inferred（推断）或 told（告知）；状况取 visible（可见）、
hidden（不可见）或 unknown（尚未观测）。
成立条件不再满足时，条目将标记作废：新增 void 字段写明原因。作废条目仍保留在状态中，使用前须重新观测。
读取时额外计算 age（距取得该条已经过多少秒），此项不落盘保存。
任务进度 progress 记录各阶段完成情况，由决策方更新。
本模块不绑定具体机器人与任务：由机器人侧的 remember 规定每次调用如何更新与作废状态条目。
这是完整版，实验 5 讲的是这里的全部内容。
"""


class State:
    def __init__(self, clock, limits=None):
        self.clock = clock            # 取时间的函数，使用机器人时钟
        self.limits = limits or {}    # 各对象的时效上限（秒），由任务指定；未列出则不按时间作废
        self.facts = {}               # 环境事实，每个对象一条
        self.progress = {}            # 任务进度

    def note(self, name, content, source, time, condition="", status="visible"):
        """记录一条环境事实，覆盖该对象原有条目。"""
        self.facts[name] = {"object": name, "content": content, "source": source, "time": round(time, 3),
                            "condition": condition, "status": status}

    def hide(self, name):
        """将对象标为不可见，其余字段保持不变（看不见不等于不在）。"""
        if name in self.facts:
            self.facts[name] = {**self.facts[name], "status": "hidden"}

    def void(self, name, reason):
        """将对应条目作废，reason 写明作废原因。"""
        if name in self.facts:
            self.facts[name] = {**self.facts[name], "void": reason}

    def read(self, name=None):
        """读取指定对象的状态条目并附带 age；未记录时返回 None，省略 name 时返回全部条目。"""
        if name is None:
            return [self.read(each) for each in self.facts]
        if name not in self.facts:
            return None
        fact = {**self.facts[name], "age": round(self.clock() - self.facts[name]["time"], 3)}
        limit = self.limits.get(name)
        if limit is not None and fact["age"] > limit and "void" not in fact:
            fact["void"] = f"取得以后过了 {fact['age']:g} 秒，超过了 {limit:g} 秒的时效"
        return fact
