"""门控：每次工具调用在执行之前先经过的检查。

依次检查四项：有没有这个名称的工具，有没有多余或者缺少的参数，每个参数的值是否符合工具的定义，
机器人提供的前提是否满足。前提是调用之前必须成立的条件，每条写成一个函数，输入是要检查的调用和当前的观测，
条件不满足时返回原因。
这是完整版，实验 2 讲的是这里的全部内容。
"""
# 参数的四种类型：对应的 Python 类型，以及写进原因里的说法
TYPES = {"number": ((int, float), "一个数"), "integer": (int, "一个整数"),
         "string": (str, "一段文字"), "boolean": (bool, "true 或者 false")}


def check(tools, name, arguments, observation, rules=()):
    """执行之前检查一次调用。通过时返回 None，不通过时返回原因。"""
    known = {tool.name: tool for tool in tools}
    if name not in known:
        return f"没有名为 {name} 的工具，可用的工具有 {'、'.join(known)}"
    parameters = known[name].parameters
    for key in arguments:
        if key not in parameters["properties"]:
            return f"{name} 没有名为 {key} 的参数"
    for key in parameters.get("required", []):
        if key not in arguments:
            return f"缺少参数 {key}"
    for key, value in arguments.items():
        spec = parameters["properties"][key]
        kind, wanted = TYPES[spec["type"]]
        if not isinstance(value, kind) or (isinstance(value, bool) and kind is not bool):
            return f"参数 {key} 要填{wanted}，收到的是 {value}"
        if "enum" in spec and value not in spec["enum"]:
            return f"参数 {key} 要从 {'、'.join(spec['enum'])} 里选一个，收到的是 {value}"
        unit = " " + spec["unit"] if "unit" in spec else ""
        if "minimum" in spec and value < spec["minimum"]:
            return f"参数 {key} 不能小于 {spec['minimum']}{unit}，收到的是 {value}"
        if "maximum" in spec and value > spec["maximum"]:
            return f"参数 {key} 不能大于 {spec['maximum']}{unit}，收到的是 {value}"
    for rule in rules:
        reason = rule(name, arguments, observation)
        if reason:
            return reason
    return None
