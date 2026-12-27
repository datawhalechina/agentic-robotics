"""循环：每一轮取一次观测，做一个决定，执行一次调用，直到任务结束、预算用完或者被取消。

做决定的是传进来的函数 decide，循环不知道它是一段代码还是大模型。
decide 的输入是任务的指令、这一轮的观测和前面各轮的调用及结果，输出是一个决定，有三项：
text 是一句话的文字，call 是下一次调用（没有时为 None），finish 在要结束时取 "done" 或者 "give_up"。
结束的原因有五种，写成执行记录的最后一行：done 和 give_up 来自 decide，budget、cancelled 和 error 来自循环。

实验 4 起循环多做三件事。调用被受理以后，用工具上的 verify 判断效果，结论写进结果的 achieved。
连续失败的调用到了 max_failures 次，以 budget 结束。做决定的一方说任务完成时，先按任务给的 confirm 确认，
不成立就不结束，这一轮的结果是一次没有被受理的 finish。

实验 5 起循环支持维护状态。每次调用结束后，循环调用机器人侧的 remember 更新状态，
并将发生变动的条目记入执行记录；交给 decide 的输入改由 select 整理（传入指令、观测、历史、状态与经验）。

实验 6 起循环多两个可选的参数。max_age：做决定用的时间超过它，这个决定依据的观测已经过时，这次调用不执行，
结果是没有受理，下一轮重新取观测。halt：机器人这一份提供的函数，它让下层停下并确认；
循环不论以哪种原因结束，都先调用它，下层是否已经停下写进执行记录的最后一行。
这是完整版，实验 3 到实验 6 讲的是这里的全部内容。
"""
from harness.gate import check


def run(instruction, tools, decide, observe, now, record, rules=(),
        max_turns=60, max_time=120.0, cancelled=None, max_failures=3, confirm=None,
        select=None, state=None, remember=None, experience=(), max_age=None, halt=None):
    """运行一个回合，返回结束的原因 reason 和附带的一句话 text。"""
    finish = ending(halt)   # 给了 halt 时，下面各处的 finish 在写最后一行之前先让下层停下
    steps, turns, start = [], 0, now()
    failures = 0   # 连续失败的调用数
    while True:
        if cancelled and cancelled():
            return finish(record, "cancelled", "收到了取消的请求")
        try:
            observation, observed = observe(), now()
        except Exception as error:
            return finish(record, "error", f"取不到观测：{error}")
        if turns >= max_turns:
            return finish(record, "budget", f"用完了 {max_turns} 轮的预算")
        if observed - start >= max_time:
            return finish(record, "budget", f"用完了 {max_time} 秒的预算")
        if failures >= max_failures:
            return finish(record, "budget", f"连续 {max_failures} 次调用失败")
        turns += 1
        try:
            if select:   # 由 select 整理本轮输入
                decision = decide(select(instruction, observation, steps, state, experience), tools)
            else:        # 未提供 select 时，传入指令、观测与全部历史
                decision = decide({"instruction": instruction, "observation": observation, "steps": steps}, tools)
        except Exception as error:
            return finish(record, "error", f"做决定时出错：{error}")
        record.add("decision", observation=observation, observed=round(observed, 3), **decision)
        if decision["finish"]:
            if decision["finish"] == "done" and confirm:
                refused = unconfirmed(confirm, len(steps) + 1, tools, observe, rules, record)
                if refused:   # 确认未通过：不结束，当作一次失败调用交回代码或大模型
                    steps.append(refused)
                    failures += 1
                    continue
            return finish(record, decision["finish"], decision["text"])
        if decision["call"] is None:
            continue   # 只有文字，没有调用：已经记下，算一轮，继续
        call = {"id": len(steps) + 1, **decision["call"]}
        took = now() - observed   # 从取观测到决定作出用了多久
        if max_age is not None and took > max_age:   # 决定来迟了：不执行，下一轮重新取观测
            result = {"accepted": False, "reason": f"做这个决定用了 {took:g} 秒，超过了 {max_age:g} 秒，它依据的观测已经过时"}
        else:
            result = execute(tools, call, observation, rules)
        after = observe()
        result = verified(tools, call, result, observation, after)
        record.add("tool_call", **call, result=result, observation=after)
        steps.append({"call": call, "result": result})
        failures = failures + 1 if failed(result) else 0
        if remember:   # 根据本次调用结果更新状态，并将变动条目写入执行记录
            before = dict(state.facts)
            remember(state, call, result, after, now())
            changed = [fact for name, fact in state.facts.items() if fact != before.get(name)]
            if changed:
                record.add("state", changed=changed)


def execute(tools, call, observation, rules):
    """执行一次调用：先经过门控，通过了才执行。工具的函数出错时，把错误作为结果返回。"""
    reason = check(tools, call["name"], call["arguments"], observation, rules)
    if reason:
        return {"accepted": False, "reason": reason}
    tool = {tool.name: tool for tool in tools}[call["name"]]
    try:
        return {"accepted": True, "finished": True, **tool.function(**call["arguments"])}
    except Exception as error:
        return {"accepted": True, "finished": False, "reason": f"{type(error).__name__}：{error}"}


def verified(tools, call, result, before, after):
    """调用被受理后，调用工具的 verify 依据动作前后观测判断效果，并将结论写入结果的 achieved。

    结论为 True、False 或 None（无法判断；verify 报错时也按无法判断处理）。结论非 True 时，依据写入 reason。
    """
    tool = {tool.name: tool for tool in tools}.get(call["name"])
    if not result["accepted"] or tool.verify is None:
        return result
    try:
        achieved, basis = tool.verify(call["arguments"], result, before, after)
    except Exception as error:
        achieved, basis = None, f"verify 出错，{type(error).__name__}：{error}"
    result = {**result, "achieved": achieved}
    if achieved is not True:
        result["reason"] = "；".join(text for text in (result.get("reason"), basis) if text)
    return result


def failed(result):
    """判断一次调用是否失败：未被受理或未达效果均算失败；工具无 verify 时，看动作是否执行结束。"""
    if not result["accepted"]:
        return True
    if "achieved" in result:
        return result["achieved"] is False   # None 是未知，不算失败
    return not result["finished"]


def unconfirmed(confirm, number, tools, observe, rules, record):
    """决策方报告任务完成时，调用任务提供的 confirm 核实。通过则返回 None，未通过则返回一条未被受理的 finish。

    confirm 通过此处传入的 call 发起工具调用：这些调用同样经过门控和 verify，写入执行记录并附带 within 标明来源。
    confirm 返回结论和依据，结论为 True、False 或 None（无法判断）。
    """
    def call(name, **arguments):
        request, before = {"name": name, "arguments": arguments}, observe()
        result = execute(tools, request, before, rules)
        after = observe()
        result = verified(tools, request, result, before, after)
        record.add("tool_call", **request, within="confirm", result=result, observation=after)
        return result

    achieved, basis = confirm(call)
    record.add("confirm", id=number, achieved=achieved, reason=basis)
    if achieved is True:
        return None
    return {"call": {"id": number, "name": "finish", "arguments": {"outcome": "done"}},
            "result": {"accepted": False, "reason": basis}}


def finish(record, reason, text):
    """把结束的原因写成执行记录的最后一行。"""
    record.add("finish", reason=reason, text=text)
    return {"reason": reason, "text": text}


def ending(halt):
    """返回写最后一行的函数。没有给 halt 时就是上面的 finish，给了时先调用 halt，把下层是否已经停下也写进这一行。"""
    if halt is None:
        return finish

    def halted(record, reason, text):
        stopped = halt()
        record.add("finish", reason=reason, text=text, halted=stopped)
        return {"reason": reason, "text": text, "halted": stopped}

    return halted
