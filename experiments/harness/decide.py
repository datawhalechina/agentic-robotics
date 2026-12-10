"""做决定的函数 decide 的三种实现：由代码做决定，由大模型做决定，按一份录好的执行记录重放。

三个函数各返回一个 decide，都可以交给循环。decide 的输入是 view 和 tools：view 有任务的指令 instruction、
这一轮的观测 observation 和前面各轮的调用及结果 steps。输出是一个决定，有 text、call、finish 三项。
实验 4 起由代码做决定时可以重试：阶段的调用或者完成条件抛出 Retry，就从前面的某个阶段重新做，次数有上限。
实验 5 起 view 里可以另有状态 state 和经验 experience，steps 可以只是最近的几步，由大模型做决定时它们都写进用户消息。
实验 6 起另有一个包装 delayed：每次做决定之前先让时间过去一段，用来在仿真里模拟做决定要花的时间。
实验 7 起 view 里可以另有技能 skills，由大模型做决定时它也写进用户消息。
这是完整版，实验 3 到实验 7 讲的是这里的全部内容。
"""
import json


# ---- 由代码做决定 ----------------------------------------------------------------------------------------
class GiveUp(Exception):
    """流程判断任务做不成时抛出，内容是原因。"""


class Retry(Exception):
    """流程判断一个阶段没有做成、值得从头再做时抛出，内容是原因。阶段的调用和完成条件都可以抛出它。"""


def by_code(stages, retries=0, restart=0):
    """由代码做决定。stages 是任务的各个阶段，每项是阶段的名称、这个阶段的调用和完成条件。

    阶段的调用写成一个生成器函数：yield 一个调用（工具的名称和参数），下一轮收到这次调用的结果。
    一个阶段的调用做完以后检查完成条件，成立就进入下一个阶段，不成立就放弃。
    流程抛出 Retry 时，回到第 restart 个阶段重新做（从 0 数起），最多重试 retries 次，次数用完就放弃。
    """
    waiting = iter(stages)
    name = calls = done = None
    left = retries   # 还可以重试几次

    def decide(view, tools):
        nonlocal name, calls, done
        nonlocal waiting, left
        result = view["steps"][-1]["result"] if view["steps"] else None
        while True:
            try:
                if calls is None:   # 进入下一个阶段
                    try:
                        name, start, done = next(waiting)
                    except StopIteration:
                        return {"text": "各个阶段都已完成", "call": None, "finish": "done"}
                    calls, result = start(), None
                try:
                    tool, arguments = calls.send(result)
                    return {"text": name, "call": {"name": tool, "arguments": arguments}, "finish": None}
                except GiveUp as reason:
                    return {"text": f"{name}：{reason}", "call": None, "finish": "give_up"}
                except StopIteration:   # 这个阶段的调用做完了
                    if not done(view["observation"], result):
                        return {"text": f"{name}：调用做完了，完成条件不成立", "call": None, "finish": "give_up"}
                    calls = None
            except Retry as reason:   # 当前阶段未完成
                if left == 0:
                    used = f"，已经重试 {retries} 次" if retries else ""
                    return {"text": f"{name}：{reason}{used}", "call": None, "finish": "give_up"}
                left -= 1
                waiting, calls = iter(stages[restart:]), None

    return decide


# ---- 由大模型做决定 --------------------------------------------------------------------------------------
SYSTEM = ("你控制一台机器人，按任务一步一步调用工具。每次回复只调用一个工具，下一次你会看到它的结果。\n"
          "结果里的 accepted 为 false 时，这次调用没有被受理，也没有执行，reason 是原因。\n"
          "结果里的 achieved 为 false 时，动作做了，可是没有达到效果，reason 是依据。\n"
          "任务完成时调用 finish，outcome 填 done；确定做不成时也调用 finish，outcome 填 give_up。")
FINISH = {"type": "function", "function": {
    "name": "finish", "description": "任务结束时调用。",
    "parameters": {"type": "object", "properties": {
        "outcome": {"type": "string", "description": "done 是任务已经完成，give_up 是放弃", "enum": ["done", "give_up"]},
        "report": {"type": "string", "description": "一句话说明"}}, "required": ["outcome", "report"]}}}


def by_model(chat, facts=""):
    """由大模型做决定。chat 是发一次请求的函数，facts 是任务和机器人要让大模型知道的事实，接在系统消息后面。"""

    def decide(view, tools):
        reply = chat(*prompt(view, tools, facts))
        text, calls = reply["text"], reply["calls"]
        decision = {"text": text, "call": None, "finish": None, "seconds": reply["seconds"]}
        if not calls:
            return decision
        if len(calls) > 1:
            decision["text"] = f"{text}（一次回复带了 {len(calls)} 个调用，只取第一个）"
        name, arguments = calls[0]["name"], calls[0]["arguments"]
        if not isinstance(arguments, dict):
            decision["text"] = f"{text}（{name} 的参数不是一段合法的 JSON，没有执行）"
        elif name != "finish":
            decision["call"] = {"name": name, "arguments": arguments}
        elif arguments.get("outcome") in ("done", "give_up"):
            decision["text"], decision["finish"] = str(arguments.get("report", "")), arguments["outcome"]
        else:
            decision["text"] = f"{text}（finish 的 outcome 要填 done 或者 give_up，没有结束）"
        return decision

    return decide


def prompt(view, tools, facts=""):
    """一次请求的内容：系统消息和用户消息，以及各个工具的定义。每一轮都重新拼，不保留上一轮的消息。"""
    messages = [{"role": "system", "content": (SYSTEM + "\n\n" + facts).strip()},
                {"role": "user", "content": compose(view)}]
    return messages, [definition(tool) for tool in tools] + [FINISH]


def compose(view):
    """把输入拼成用户消息：任务的指令，这一轮的观测，前面各轮的调用和结果。"""
    lines = [f"任务：{view['instruction']}", f"现在的观测：{short(view['observation'])}"]
    lines += remembered(view)
    lines += offered(view)
    if not view["steps"]:
        lines.append("还没有执行过调用。")
    else:
        lines.append(f"已经执行的调用和结果，共 {len(view['steps'])} 次：")
        if view.get("omitted"):   # 历史只给了最近的几步
            total = view["omitted"] + len(view["steps"])
            lines[-1] = f"已经执行了 {total} 次调用，下面是最近的 {len(view['steps'])} 次和它们的结果："
        for step in view["steps"]:
            call = step["call"]
            lines.append(f"{call['id']}. {call['name']} {short(call['arguments'])} → {short(step['result'])}")
    return "\n".join(lines)


def remembered(view):
    """将输入中的状态与经验整理为若干行文本；未包含这两项时返回空列表。"""
    lines = []
    if view.get("state"):
        lines.append("状态，是前面各次调用以后记下的。time 是取得这一条的时刻，age 是它距现在多少秒。"
                     "带 void 的一条已经作废，void 是原因，用它之前先重新定位：")
        lines += [short(fact) for fact in view["state"]["facts"]] or ["（还没有记下内容）"]
        if view["state"]["progress"]:
            lines.append(f"任务进度：{short(view['state']['progress'])}")
    if view.get("experience"):
        lines.append("以往任务留下的经验，只作参考，以现在的观测为准：")
        lines += [f"- {item['when']}：{item['do']}（出处 {short(item['from'])}）" for item in view["experience"]]
    return lines


def offered(view):
    """输入里的技能写成的几行文字：各条技能的名称和描述，读过的另有正文。输入里没有这一项时是空的。"""
    lines = []
    if view.get("skills"):
        lines.append("可以用的技能。按描述判断用不用，要用哪一条，先调用 read_skill 读它的正文，读过的正文列在这一条的下面：")
        for skill in view["skills"]:
            lines.append(f"- {skill['name']}：{skill['description']}")
            if "body" in skill:
                lines.append(skill["body"])
    return lines


def definition(tool):
    """把一个工具写成交给大模型的定义。单位并进参数的含义，前提、使用、失败三项接在用途后面。"""
    parameters = json.loads(json.dumps(tool.parameters))
    for spec in parameters["properties"].values():
        if "unit" in spec:
            spec["description"] += "，单位是" + spec.pop("unit")
    extra = [("前提", tool.requires), ("使用", tool.usage), ("失败", tool.failure)]
    description = tool.description + "".join(f"\n{label}：{text}" for label, text in extra if text)
    return {"type": "function", "function": {"name": tool.name, "description": description, "parameters": parameters}}


def short(value):
    """写成一段 JSON 文字，小数取到四位。"""
    return json.dumps(json.loads(json.dumps(value), parse_float=lambda digits: round(float(digits), 4)), ensure_ascii=False)


# ---- 按录好的执行记录重放 --------------------------------------------------------------------------------
def by_record(path):
    """按一份执行记录重放：每一轮返回记录里的下一个决定，不调用大模型。"""
    lines = [json.loads(text) for text in open(path, encoding="utf-8")]
    decisions = iter([line for line in lines if line["type"] == "decision"])

    def decide(view, tools):
        line = next(decisions, None)
        if line is None:
            raise RuntimeError("记录已到末尾，没有后续决策")
        return {key: line[key] for key in ("text", "call", "finish", "seconds") if key in line}

    return decide


# ---- 实验 6 起：决策延迟 ----------------------------------------------------------------------------------
def delayed(decide, wait, seconds):
    """给 decide 加上决策延迟：每次做决定之前，先让时间过去 seconds 秒。wait 是机器人这一方给的函数。

    循环是在调用 decide 之前取的观测，所以决定作出时，它依据的观测已经是 seconds 秒以前的。
    这个包装只在仿真里使用：仿真环境在做决定期间本来不推进，而真实的机器人上时间不会停下，不需要它。
    """
    def slow(view, tools):
        wait(seconds)
        return decide(view, tools)

    return slow
