"""循环：每一轮取一次观测，做一个决定，执行一次调用，直到任务结束、预算用完或者被取消。

做决定的是传进来的函数 decide，循环不知道它是一段代码还是大模型。
decide 的输入是任务的指令、这一轮的观测和前面各轮的调用及结果，输出是一个决定，有三项：
text 是一句话的文字，call 是下一次调用（没有时为 None），finish 在要结束时取 "done" 或者 "give_up"。
结束的原因有五种，写成执行记录的最后一行：done 和 give_up 来自 decide，budget、cancelled 和 error 来自循环。
这是完整版，实验 3 讲的是这里的全部内容。
"""
from harness.gate import check


def run(instruction, tools, decide, observe, now, record, rules=(),
        max_turns=60, max_time=120.0, cancelled=None):
    """运行一个回合，返回结束的原因 reason 和附带的一句话 text。"""
    steps, turns, start = [], 0, now()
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
        turns += 1
        try:
            decision = decide({"instruction": instruction, "observation": observation, "steps": steps}, tools)
        except Exception as error:
            return finish(record, "error", f"做决定时出错：{error}")
        record.add("decision", observation=observation, observed=round(observed, 3), **decision)
        if decision["finish"]:
            return finish(record, decision["finish"], decision["text"])
        if decision["call"] is None:
            continue   # 只有文字，没有调用：已经记下，算一轮，继续
        call = {"id": len(steps) + 1, **decision["call"]}
        result = execute(tools, call, observation, rules)
        after = observe()
        record.add("tool_call", **call, result=result, observation=after)
        steps.append({"call": call, "result": result})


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


def finish(record, reason, text):
    """把结束的原因写成执行记录的最后一行。"""
    record.add("finish", reason=reason, text=text)
    return {"reason": reason, "text": text}
