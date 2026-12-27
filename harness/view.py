"""输入整理：每轮从 Harness 保存的记忆中挑选交给 decide 的部分。

循环将任务指令、本轮观测、历史、状态与经验交给 select，由它返回传给 decide 的输入字典。
保存的内容多于单轮输入：完整经过留存在执行记录中，输入只保留本轮需要的信息。
这是完整版，实验 5 讲的是这里的全部内容。
"""

RECENT = None   # 历史仅保留最近若干步；None 表示不截断，保留全部历史


def select(instruction, observation, steps, state=None, experience=()):
    """本实验的输入整理函数：全部保留状态与经验，历史默认完整保留，设置 RECENT 后仅取最近几步。

    omitted 记录未放进输入的较早步数；状态分为环境事实 facts 与任务进度 progress 两项。
    """
    recent = steps if RECENT is None else steps[max(0, len(steps) - RECENT):]
    view = {"instruction": instruction, "observation": observation, "steps": recent, "omitted": len(steps) - len(recent)}
    if state is not None:
        view["state"] = {"facts": state.read(), "progress": dict(state.progress)}
    if experience:
        view["experience"] = list(experience)
    return view


def everything(instruction, observation, steps, state=None, experience=()):
    """对照组输入整理：仅保留指令、观测与全部历史，不附带状态和经验（与实验 3、4 相同）。"""
    return {"instruction": instruction, "observation": observation, "steps": steps}
