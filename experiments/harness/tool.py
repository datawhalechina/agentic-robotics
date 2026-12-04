"""工具：机器人的一项能力提供给大模型的形式。

一个工具有四项：名称、用途、参数和执行的函数。参数一项是一份 JSON Schema，逐个写明每个参数的类型和含义。
数值参数可以另有单位和取值范围，从几个值里选的参数列出这几个值。单位 unit 是本教程加的一项。
调用和返回都是数据：调用给出工具的名称和参数，返回里的 accepted 表示调用是否被受理。
这是完整版。实验 2 讲的是前四项、describe 和 call。实验 3 起工具可以另有三项文字：前提、使用和失败，
它们只写进交给大模型的定义（见 decide.py），describe 生成的说明文字不变。
实验 4 起工具还可以带一个判断效果的函数 verify，由循环在工具返回以后调用（见 loop.py），不交给大模型。
"""
from dataclasses import dataclass
from typing import Callable

NO_PARAMETERS = {"type": "object", "properties": {}}   # 没有参数的工具，参数一项写它
KINDS = {"number": "一个数", "integer": "一个整数", "string": "一段文字", "boolean": "true 或者 false"}


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict
    function: Callable
    requires: str = ""   # 前提：调用之前必须已经成立的条件
    usage: str = ""      # 使用：什么情况下用这个工具，怎样用
    failure: str = ""    # 失败：调用没有被受理或者没有做成时怎样处理
    verify: Callable = None   # 判断效果：接收调用参数、工具结果与动作前后观测，返回结论和依据


def describe(tool):
    """生成一段说明文字，写明工具的名称、用途和每个参数的要求。"""
    lines = [f"名称  {tool.name}", f"用途  {tool.description}"]
    for key, spec in tool.parameters["properties"].items():
        parts = [spec["description"]]
        parts.append(f"从 {'、'.join(spec['enum'])} 里选一个" if "enum" in spec else KINDS[spec["type"]])
        if "unit" in spec:
            parts.append(f"单位是{spec['unit']}")
        low, high = spec.get("minimum"), spec.get("maximum")
        if low is not None and high is not None:
            parts.append(f"取值范围 {low} 到 {high}")
        elif low is not None:
            parts.append(f"不小于 {low}")
        elif high is not None:
            parts.append(f"不大于 {high}")
        if key not in tool.parameters.get("required", []):
            parts.append("可以不填")
        lines.append(f"参数  {key}：" + "，".join(parts))
    return "\n".join(lines)


def call(tools, name, arguments):
    """按名称找到工具，执行它的函数，返回结果。"""
    tool = {tool.name: tool for tool in tools}[name]
    return {"accepted": True, **tool.function(**arguments)}
