"""接入检查：一台机器人按接口提供的内容齐不齐。接入自己的机器人以后先运行它。

用法（在某个实验的目录里）：python ../tools/check_robot.py --robot so101 --task stack
选项：--without stop    去掉这个名称的工具再检查，用来看缺一项时的输出

它按实验的次序逐项检查机器人这一份：连接和观测（实验 1），工具和前提（实验 2），verify（实验 4），remember（实验 5），
下层的 query、stop 和 halt（实验 6）。最后一组是可选的，没有下层的机器人跳过。
它不让机器人运动：只调用 observe、now，以及在没有动作执行时调用 query、stop 和 halt。
所以它无法检查下面几项：每个工具的行为是否正确，返回的内容是否把 accepted、finished、achieved、reason 这四个保留的键用作别的含义，
时限、执行上限和有效期这些数是否合适，工具的说明是否准确，“有动作在执行时不受理”这条前提是否起作用。
这些要在机器人上实际运行回合才能确认。
"""
import argparse
import importlib
import inspect
import json
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parents[4])]

from harness.gate import TYPES
from harness.tool import Tool

parser = argparse.ArgumentParser()
parser.add_argument("--robot", required=True)
parser.add_argument("--task", default="stack")
parser.add_argument("--without")
args = parser.parse_args()
failed = 0


def report(passed, item, note=""):
    """打印一项检查的结论。passed 为 None 表示跳过。"""
    global failed
    failed += passed is False
    print(f"{ {True: '通过', False: '没有通过', None: '跳过'}[passed]:　<4}  {item}" + (f"：{note}" if note else ""))


def takes(function, count):
    """这个函数能不能用 count 个位置参数调用。"""
    try:
        inspect.signature(function).bind(*range(count))
    except TypeError:
        return False
    return True


def schema(tool):
    """工具的参数一项是不是合乎规定的 JSON Schema。有问题时返回说明。"""
    parameters = tool.parameters
    if parameters.get("type") != "object" or not isinstance(parameters.get("properties"), dict):
        return "参数一项要写成 type 为 object、带 properties 的 JSON Schema"
    for key, spec in parameters["properties"].items():
        if spec.get("type") not in TYPES or not spec.get("description"):
            return f"参数 {key} 要有 description，type 要从 {'、'.join(TYPES)} 里选"
        if "enum" in spec and not all(isinstance(value, TYPES[spec["type"]][0]) for value in spec["enum"]):
            return f"参数 {key} 的 enum 里有类型不对的值"
        if spec.get("minimum", float("-inf")) > spec.get("maximum", float("inf")):
            return f"参数 {key} 的 minimum 大于 maximum"
    if not set(parameters.get("required", [])) <= set(parameters["properties"]):
        return "required 里有 properties 里没有的参数"
    return ""


# ---- 实验 1：连接和观测 ----
task = importlib.import_module(f"tasks.{args.task}")
package = importlib.import_module(f"robots.{args.robot}")
robot = package.connect(task.World(0))
report(all(callable(getattr(robot, name, None)) for name in ("observe", "now")), "connect 返回的对象有 observe() 和 now()")
observation, first = robot.observe(), robot.now()
try:
    json.dumps(observation)
    report(isinstance(observation, dict), "观测是一个能写成 JSON 的字典", "、".join(observation))
except TypeError as error:
    report(False, "观测是一个能写成 JSON 的字典", str(error))
report(robot.now() >= first, "连取两次时间，没有倒退")

# ---- 实验 2：工具和前提 ----
part = importlib.import_module(f"robots.{args.robot}.tools")
tools, rules = part.tools(robot), part.rules(robot)
layered = (Path(package.__file__).parent / "lower.py").exists()
if layered:
    lower = importlib.import_module(f"robots.{args.robot}.lower")
    tools, rules = tools + lower.tools(robot), rules + lower.rules(robot)
tools = [tool for tool in tools if tool.name != args.without]
names = [tool.name for tool in tools if isinstance(tool, Tool)]
report(len(names) == len(tools) and len(set(names)) == len(names), "tools(robot) 返回的每一项是 Tool，名称不重复", "、".join(names))
wrong = [f"{tool.name}（{schema(tool)}）" for tool in tools if schema(tool)]
report(not wrong, "每个工具的参数是合乎规定的 JSON Schema", "；".join(wrong))
report(all(takes(rule, 3) for rule in rules), "rules(robot) 返回的每一条前提接受三个参数：名称、参数和观测", f"{len(rules)} 条")

# ---- 实验 4：verify ----
checked = [tool for tool in tools if tool.verify]
report(all(takes(tool.verify, 4) for tool in checked), "带 verify 的工具，verify 接受四个参数：调用的参数、结果、动作之前和之后的观测",
       "、".join(tool.name for tool in checked) or "没有工具带 verify")

# ---- 实验 5：remember ----
remember = getattr(lower if layered else part, "remember", None)
report(callable(remember) and takes(remember, 5), "remember 接受五个参数：状态、调用、结果、观测和时刻")

# ---- 实验 6：下层（可选） ----
known = {tool.name: tool for tool in tools}
if not layered:
    report(None, "下层的 query、stop 和 halt", "这台机器人没有 lower.py，只有做完才返回的工具")
else:
    missing = [name for name in ("query", "stop") if name not in known]
    report(not missing, "有下层时提供 query 和 stop 两个工具", "缺少 " + "、".join(missing) if missing else "")
    if "query" in known:
        result = known["query"].function()
        report(result.get("running") is False, "没有动作在执行时，query 返回 running 为 false", json.dumps(result, ensure_ascii=False))
    if "stop" in known:
        try:
            known["stop"].function()
            report(True, "没有动作在执行时，stop 可以调用")
        except Exception as error:
            report(False, "没有动作在执行时，stop 可以调用", f"{type(error).__name__}：{error}")
    halt = lower.halt(robot) if hasattr(lower, "halt") else None
    report(halt is not None and halt() in (True, False), "halt() 返回下层是否已经停下")

print(f"{'有 ' + str(failed) + ' 项没有通过' if failed else '各项都通过了'}。这个脚本没有让机器人运动，各个工具的行为是否正确，要另外运行回合来检查。")
sys.exit(1 if failed and not args.without else 0)   # 用 --without 作演示时不算出错
