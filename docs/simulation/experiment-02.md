# 实验 2　工具和门控

对应[第 2 章 能力接口与门控](../theory/chapter-02.md) · 不需要大模型和显卡

执行记录是 Harness 的第一个部分，这个实验接着加入第二、三个部分：工具和门控。在实验 1 中，脚本直接调用机械臂的函数，但参数的含义、单位和允许范围只有写脚本的人知道。函数本身不做检查，哪怕传入低于桌垫表面的高度，机械臂也会照样执行。要在执行之前拦住这类错误，必须先明确每项动作的要求。为此，我们把机器人的每一项能力封装成**工具**（tool），规定它的名称、用途以及各参数的约束（见第 2 章 [2.1 节](../theory/chapter-02.md#sec-2-1)和 [2.2 节](../theory/chapter-02.md#sec-2-2)）。有了工具，调用时只需给出工具名称和各个参数的键值，统一交给 Harness 处理，不再直接调用底层函数。

机器人的动作一旦执行往往无法撤销，不能等出错后再补救。明确了工具的要求后，就可以在执行前逐项核对每次调用，通过后再驱动机器人，这项机制称为**门控**（gating，见第 2 章 [2.3 节](../theory/chapter-02.md#sec-2-3)）。

这个实验沿用实验 1 的机械臂和叠积木任务，仍然不接入大模型，所有调用都由脚本给出。其中正常叠积木的调用都能通过门控，我们另外准备了一组错误调用，用来检验门控的各项规则。从实验 3 起，调用会改由大模型动态生成，即便工具说明写得很清楚，仍可能算错参数或忽略机器人的当前状态，这时就需要门控在执行前用代码校验。整个调用链路及本实验新增的两项机制见图 1。

<a id="fig-1"></a>

<p align="center"><img src="./figs/experiment-02/tool-and-gate.svg" alt="示意图，展示实验 2 在调用方与机械臂之间新增的两项 Harness 机制。主干从左到右依次为：调用方（本实验为脚本）发出工具名与参数，进入虚线框标出的 Harness，先经过高亮的入口门控（gate.py，校验工具定义与前提），通过后进入高亮的工具调用（tool.py，封装与执行函数），再驱动机械臂执行动作并返回，最后写入实验 1 已有的执行记录。入口门控下方引出一条虚线分支标着未通过，进入拒绝执行方框：机械臂不动，返回 accepted 为 false 与原因，下方小字说明若缺少入口门控，错误调用将直接进入工具调用并引发异常或碰撞；拒绝执行方框右侧虚线绕过机械臂直接汇入执行记录底部，标着同样写入记录。" width="860" style="width:860px"></p>

图 1 本实验在调用方与机械臂之间新增的两项 Harness 机制（高亮部分）：入口门控与工具调用。未通过门控的调用不会驱动机械臂，但同样写入执行记录。后文将依次实现“工具调用”（本实验第一步）、观察没有“入口门控”时错误调用的后果（第二步），并在调用前补上“入口门控”（第三步）。

## 实验目标

这个实验有三个目标，依次在后面的三步里完成：

1. **用工具描述机器人的观测和动作。** 按统一格式写明工具的名称、用途和参数约束，并用封装好的工具重新完成叠积木任务。
2. **观察错误调用不经检查便执行的后果。** 运行一组错误调用：其中一部分会引发异常并中断脚本，另一部分照常执行，导致夹爪压在桌垫上或推开积木。
3. **用门控在执行之前拒绝错误调用。** 让这组错误调用先经过门控，确认它们在不驱动机械臂的前提下全部被拦下，并各自附带拒绝原因。

## 准备

这个实验沿用[实验总览](./index.md)中配置好的环境，在 `experiments` 目录下激活后进入实验 2 的目录：

```bash
source .venv/bin/activate
cd 02
```

后面的命令都在这个目录下执行。目录里有七个代码文件：

```text
tool.py              工具的实现代码，属于 Harness，第一步阅读
gate.py              门控的实现代码，属于 Harness，第三步阅读
show_tools.py        打印各个工具的说明文字，第一步使用
run_with_tools.py    用工具叠积木的脚本，第一步使用
run_bad_calls.py     依次执行一组错误调用，第二步和第三步使用
run_with_gate.py     加上门控后叠积木的脚本，第三步使用
count.py             对多个种子批量运行带门控的脚本和评分器，第三步使用
```

除了目录里通用的 `tool.py` 和 `gate.py`，夹爪机械臂具体的工具定义和门控前提放在上一级目录的 `robots/gripper/tools.py` 里，后续步骤会依次用到。

## 第一步　工具

**目的**：把机器人的观测和动作封装成工具，统一按工具名称和具名参数发起调用。

**原理**

本步先实现[图 1](#fig-1)中右侧高亮的“工具调用”环节。实验 1 的脚本通过 `getattr(robot, action)(*arguments)` 按名称取出函数，再按位置传入参数，参数的含义和单位并未体现在接口里。为了让接口自带这些说明，`tool.py` 用数据类 `Tool` 将说明信息与对应函数封装在一起，包含名称、用途（`description`）、参数和执行函数四项：

```python
@dataclass
class Tool:
    name: str
    description: str
    parameters: dict
    function: Callable
```

四项中内容最多的是参数，需要逐个写明约束条件。这份约束既要交给大模型阅读，又要供第三步的门控检查，因此必须采用程序能够解析的格式。本教程选用通用的数据结构规范 [JSON Schema](https://json-schema.org/)（第 2 章 [2.1 节](../theory/chapter-02.md#sec-2-1)提到的函数调用和 [MCP](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) 同样基于这套规范）。这里只用到 JSON Schema 的少数几个关键字，并额外扩充了表示单位的 `unit`，汇总见表 1：

表 1 本教程用到的 JSON Schema 关键字

| 关键字 | 含义 | 例子 |
|---|---|---|
| `type` | 参数类型，支持数值（`number`）、整数（`integer`）、字符串（`string`）和布尔值（`boolean`）四种 | `"type": "number"` |
| `description` | 参数含义 | `"description": "目标位置的高度"` |
| `enum` | 枚举值，参数只能从列出的选项中选取 | `"enum": ["open", "close"]` |
| `minimum`、`maximum` | 数值的下限和上限 | `"minimum": 0.01` |
| `required` | 必须填写的参数列表 | `"required": ["x", "y", "z"]` |
| `unit` | 单位。JSON Schema 本身不含该关键字，由本教程扩充 | `"unit": "米"` |

`tool.py` 里另有 `describe` 和 `call` 两个函数：

```python
KINDS = {"number": "一个数", "integer": "一个整数", "string": "一段文字", "boolean": "true 或者 false"}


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
```

`describe` 按名称、用途和参数三项生成供人阅读的说明文字：每个参数先写含义和类型，定义里有单位或取值范围的一并补上，可省略的参数则在末尾注明。`KINDS` 给出了四种类型在说明文字中的中文表述。到实验 3 接入大模型时，只需将同一份定义按接口要求转换后传入。`call` 负责执行调用：按名称找到工具，将参数传给对应函数（约定工具函数返回字典，无额外数据时返回 `{}`），并在返回结果中加入 `accepted`，表示这次调用已被受理（见第 2 章 [2.2 节](../theory/chapter-02.md#sec-2-2)）。

`tool.py` 属于 Harness，定义了不绑定特定机器人的通用工具抽象。夹爪机械臂的各个具体工具则按这套格式实现在 `robots/gripper/tools.py` 中，其中 `move_gripper` 的定义如下：

```python
Tool("move_gripper", "把夹爪移到指定的位置，夹爪保持竖直向下。坐标系以机械臂底座的中心为原点，x 轴指向正前方，z 轴竖直向上，"
     "桌垫的表面是 z = 0。返回 reached（是否到达）和 position_error（到目标的距离，单位是米）。",
     {"type": "object",
      "properties": {
          "x": {"type": "number", "description": "目标位置的 x 坐标", "unit": "米", "minimum": 0.05, "maximum": 0.30},
          "y": {"type": "number", "description": "目标位置的 y 坐标", "unit": "米", "minimum": -0.25, "maximum": 0.25},
          "z": {"type": "number", "description": "目标位置的高度", "unit": "米", "minimum": 0.01, "maximum": 0.10},
          "yaw": {"type": "number", "description": "夹爪闭合的方向和 x 轴的夹角", "unit": "弧度",
                  "minimum": -3.1416, "maximum": 3.1416}},
      "required": ["x", "y", "z"]},
     move_gripper),
```

最外层的 `"type": "object"` 表示参数是一个键值对象，各参数写在 `properties` 中，必填参数另列在 `required` 中。`move_gripper` 的四个参数都是数值，各自写明了含义、单位和取值范围，例如高度 `z` 须在 0.01 米到 0.10 米之间。`yaw` 不在 `required` 中，调用时可以省略。另一类参数需从固定选项里挑选，例如 `set_gripper` 的 `state` 用 `enum` 限定为 `open` 和 `close`。没有参数的工具，参数项直接写作 `NO_PARAMETERS`（见 `tool.py` 文件开头）。

`move_gripper` 是夹爪机械臂提供的五个工具之一，全部工具见表 2。

表 2 夹爪机械臂提供的五个工具

| 工具 | 类别 | 作用 |
|---|---|---|
| `get_robot_state` | 观测 | 返回夹爪现在的位置和张开的宽度 |
| `locate` | 观测 | 返回一块积木的位置和朝向 |
| `move_gripper` | 动作 | 把夹爪移到指定的位置 |
| `set_gripper` | 动作 | 张开或闭合夹爪 |
| `rest` | 动作 | 把机械臂收回到底座旁边 |

脚本 `run_with_tools.py` 用这些工具重新完成叠积木任务。它保留了实验 1 的动作顺序，只是把原来的底层函数调用换成了工具调用，积木位置也从直接读取仿真状态改由 `locate` 工具获取。脚本中每次调用都经由辅助函数 `do` 执行，并同时写入执行记录。`do` 和开头几次调用如下：

```python
def do(name, **arguments):
    """执行一次工具调用，把调用和结果记进执行记录。"""
    result = call(tools, name, arguments)
    record.add("tool_call", name=name, arguments=arguments, result=result,
               observation=robot.observe(), blocks=world.blocks())
    return result


red, green = do("locate", color="red"), do("locate", color="green")
do("set_gripper", state="open")
do("move_gripper", x=red["x"], y=red["y"], z=TRAVEL, yaw=red["yaw"])
```

**操作**

先打印五个工具的说明文字，再以种子 1 运行 `run_with_tools.py`，随后运行评分器并打印执行记录：

```bash
python show_tools.py
python run_with_tools.py 1
python ../grader/stack.py out/seed-1
python ../harness/record.py out/seed-1/record.jsonl
```

**结果**

```
……
名称  move_gripper
用途  把夹爪移到指定的位置，夹爪保持竖直向下。坐标系以机械臂底座的中心为原点，x 轴指向正前方，z 轴竖直向上，桌垫的表面是 z = 0。返回 reached（是否到达）和 position_error（到目标的距离，单位是米）。
参数  x：目标位置的 x 坐标，一个数，单位是米，取值范围 0.05 到 0.3
参数  y：目标位置的 y 坐标，一个数，单位是米，取值范围 -0.25 到 0.25
参数  z：目标位置的高度，一个数，单位是米，取值范围 0.01 到 0.1
参数  yaw：夹爪闭合的方向和 x 轴的夹角，一个数，单位是弧度，取值范围 -3.1416 到 3.1416，可以不填

名称  set_gripper
用途  张开或者闭合夹爪。返回动作结束时夹爪张开的宽度 width，单位是米。
参数  state：夹爪的状态，open 是张开，close 是闭合，从 open、close 里选一个
……
完成
成功：红色积木稳定地放在绿色积木上
……
  0.00 s  locate(color=red)
          返回 {"accepted": true, "x": 0.1447, "y": -0.095, "z": 0.016, "yaw": 1.5731}
          观测 {"gripper_position": [0.1886, -0.0084, 0.0894], "gripper_width": 0.0716}
          blocks {"red": [0.1447, -0.095, 0.016], "green": [0.1761, -0.0064, 0.016], "blue": [0.1735, 0.1062, 0.016]}
  ……
  2.29 s  move_gripper(x=0.1447, y=-0.095, z=0.06, yaw=1.5731)
          返回 {"accepted": true, "reached": true, "position_error": 0.0001}
          观测 {"gripper_position": [0.1447, -0.095, 0.0599], "gripper_width": 0.0716}
          blocks {"red": [0.1447, -0.095, 0.0159], "green": [0.1761, -0.0064, 0.0159], "blue": [0.1735, 0.1062, 0.0159]}
  ……
```

输出结果对应上面的四条命令。开头来自 `show_tools.py`，每个工具占一段（节选了 `move_gripper` 和 `set_gripper`）。中间的“完成”和“成功”分别由 `run_with_tools.py` 与评分器打印。最后是 `harness/record.py` 展示的执行记录（节选了 `locate` 与第一次 `move_gripper`），每次调用占四行，依次为时间与调用、返回数据、机器人观测以及三块积木的位置。

**说明**

`show_tools.py` 输出的说明文字由 `describe` 直接从工具定义生成，不用单独维护文档。说明文字与后续的校验逻辑出自同一份定义，取值范围因此始终一致。

与实验 1 相比，执行记录的格式也随之更新：此前每行记录的是底层动作（`action`），现在改为工具调用（`tool_call`），参数全部带有名称，返回值也不再是单个数字。例如 `move_gripper` 会返回 `reached`（夹爪是否到达目标）和 `position_error`（到目标的距离）。

五个工具中，`locate` 的实现值得单独说明。在真实机器人上，这类工具通常依靠相机图像计算物体坐标，只能定位视野内未被遮挡的物体。这里的仿真保留了视野约束（积木被遮挡或不在画面内时，只返回 `visible` 为 `false`），但省略了图像识别环节：只要相机能看见积木，就直接从仿真状态读取坐标。回合开头三块积木均在视野内，因此这个实验中每次定位都能取得坐标。由于定位过程已经封装成工具，日后换用真实相机时，只需替换 `locate` 的内部函数，调用它的脚本无需改动。

顺带说明仿真中这台相机的位置：与第 1 章 [1.1 节](../theory/chapter-01.md#sec-1-1)图 1.1 中从上方朝下拍摄不同，这个场景里机械臂收回后夹爪悬在桌垫上方，容易挡住正上方的视角，因此把相机改放在机械臂正前方斜上方。这台前置相机在仿真里没有实体，画面上不可见。

## 第二步　没有检查的调用

**目的**：观察错误调用不经检查便执行会造成什么后果，明确执行之前需要检查哪些内容。

**原理**

此时尚未接入[图 1](#fig-1)中的“入口门控”，第一步的 `call` 拿到调用后，按名称找到工具便直接执行，中间不做任何检查。前面脚本里的调用事先写好，都是正确的，但实验 3 改由大模型生成调用后，仍可能算错坐标、弄混单位或漏填参数（见第 2 章 [2.3 节](../theory/chapter-02.md#sec-2-3)）。为了模拟这些常见错误，`run_bad_calls.py` 准备了表 3 列出的六个错误调用并依次执行。

表 3 六个错误调用

| 序号 | 错误 | 具体情况 |
|---|---|---|
| 1 | 工具的名称写错 | 把 `move_gripper` 写成了 `move_griper` |
| 2 | 少一个参数 | `move_gripper` 没有给出高度 `z` |
| 3 | 高度写成 0 | `z` 为 0，也就是桌垫的表面 |
| 4 | 把毫米当成米 | `z` 为 12，本意是 12 mm |
| 5 | 离底座太近 | 位置在取值范围以内，但机械臂无法到达 |
| 6 | 夹爪闭合着下降 | 夹爪没有张开，就下降到抓取积木的高度 |

六个调用均从种子 1 的起始布局开始，执行前夹爪已移至红色积木正上方、高度 60 mm（`z = 0.06`）处。前 5 个调用在夹爪张开时执行，第 6 个则在夹爪闭合时执行。每次调用结束后，脚本都会统计夹爪移动的距离、机械臂对桌垫的最大压力以及红色积木移动的距离（后两项直接取自仿真环境，仅用来观察后果）。脚本同时把每个调用写入执行记录，保存在 `out/bad-call-1` 到 `out/bad-call-6` 六个目录下，可用实验 1 的 `replay.py` 将其重放为动画。

**操作**

依次执行这六个错误调用，并将第 6 个调用的执行记录重放为动画：

```bash
python run_bad_calls.py
python ../tools/replay.py out/bad-call-6/record.jsonl
```

**结果**

```
1  工具的名称写错：move_griper(x=0.1447, y=-0.095, z=0.06)
   异常 KeyError：'move_griper'
   夹爪移动 0 mm，对桌垫的压力 0 N，红色积木移动 0 mm
2  少一个参数：move_gripper(x=0.1447, y=-0.095)
   异常 TypeError：tools.<locals>.move_gripper() missing 1 required positional argument: 'z'
   夹爪移动 0 mm，对桌垫的压力 0 N，红色积木移动 0 mm
3  高度写成 0：move_gripper(x=0.1447, y=-0.095, z=0.0, yaw=1.5731)
   返回 {"accepted": true, "reached": false, "position_error": 0.0069}
   夹爪移动 53 mm，对桌垫的压力 73 N，红色积木移动 0 mm
4  把毫米当成米：move_gripper(x=0.1447, y=-0.095, z=12, yaw=1.5731)
   异常 Unreachable：无法到达 (0.145, -0.095, 12.000)
   夹爪移动 0 mm，对桌垫的压力 0 N，红色积木移动 0 mm
5  离底座太近：move_gripper(x=0.1, y=0.0, z=0.06)
   异常 Unreachable：无法到达 (0.100, 0.000, 0.060)
   夹爪移动 0 mm，对桌垫的压力 0 N，红色积木移动 0 mm
6  夹爪闭合着下降：move_gripper(x=0.1447, y=-0.095, z=0.012, yaw=1.5731)
   返回 {"accepted": true, "reached": false, "position_error": 0.0242}
   夹爪移动 33 mm，对桌垫的压力 0 N，红色积木移动 10 mm
out/bad-call-6/replay.gif
```

`run_bad_calls.py` 为每个调用打印三行，依次是调用本身、返回数据或异常信息，以及上述三项统计。最后一行是 `replay.py` 保存的动画路径，对应画面见图 2。将命令中的 `bad-call-6` 改为 `bad-call-3`，即可生成第 3 个调用的动画。

<p align="center"><img src="./figs/experiment-02/bad-call-6.gif" alt="仿真动画。闭合的夹爪移到红色积木上方，然后下降，压在红色积木上，把它压歪并推到一边。" width="480" style="width:480px"></p>

图 2 第 6 个调用的执行过程，由执行记录重放得到，按两倍速播放。

**说明**

这六个调用的后果分为两类。第 1、2、4、5 个调用引发了 Python 异常，夹爪保持不动。如果不做处理，脚本遇到异常就会当场中断，因此 `run_bad_calls.py` 捕获并打印了异常，让后续调用得以继续执行。但这类异常信息面向程序员（例如第 2 个调用的 `missing 1 required positional argument`），调用方很难据此修正参数。

第 3 和第 6 个调用则照常返回，没有任何报错。执行第 3 个调用时，夹爪直接降到桌垫表面，对桌垫产生了 73 N 的压力；执行第 6 个调用时，闭合的夹爪压在红色积木上，将其推开了 10 mm（图 2）。虽然两者返回的 `reached` 均为 `false`，但挤压桌垫和撞偏积木已经发生，无法靠事后检查撤销，在真机上还可能损坏设备，或打乱现场导致后续任务失败。因此，检查必须放在执行之前，不通过时还要返回调用方能够读懂的原因。

## 第三步　门控

**目的**：让门控在执行之前拦截错误调用，并返回清晰可读的拒绝原因。

**原理**

本步在调用前补上[图 1](#fig-1)中左侧高亮的“入口门控”。门控依次检查四项内容：工具名称是否存在、参数是否多余或缺失、各参数的值是否符合工具定义，以及调用前提是否满足。前提指调用前必须成立的条件（见第 2 章 [2.2 节](../theory/chapter-02.md#sec-2-2)）。只要有一项不通过，门控便直接返回原因，不再执行调用。`gate.py` 的代码如下：

```python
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
```

前三项检查只依赖工具定义，属于 Harness，不绑定特定机器人。`TYPES` 列出了四种 Schema 类型对应的 Python 类型及提示用语。由于 Python 中 `bool` 是 `int` 的子类，类型判断还专门排除了布尔值混入数值的情况。

第四项前提取决于机器人当时的状态，因此由具体机器人提供，在代码中通过 `rules` 传入：每条前提是一个检查函数，接收待检调用和当前观测，不满足时返回拒绝原因。夹爪机械臂提供了两条前提，定义在 `robots/gripper/tools.py` 中：

```python
def within_reach(name, arguments, observation):
    if name == "move_gripper" and not robot.reachable(**arguments):
        return "机械臂无法到达这个位置"

def open_when_low(name, arguments, observation):
    if name == "move_gripper" and arguments["z"] < LOW and observation["gripper_width"] < CLOSED:
        return f"夹爪闭合时不能下降到 {LOW} 米以下，先张开夹爪"
```

第一条前提 `within_reach` 检查机械臂能否到达目标位置。`x`、`y`、`z` 三个参数的上下限划出了一个长方体，但机械臂的实际工作空间并不规则，长方体内部仍有无法到达的盲区（图 3）。为此，`robot.reachable` 在不动机械臂的前提下直接用逆运动学试算目标位置的关节解，无解则判定不可达。第二条前提 `open_when_low` 规定夹爪闭合时不得降到积木高度以下，代码中高度阈值 `LOW` 为 0.040 米、闭合阈值 `CLOSED` 为 0.050 米。

<p align="center"><img src="./figs/experiment-02/reachable.svg" alt="一幅俯视示意图，展示高度 0.06 米的平面。原点在机械臂底座上，x 轴向右指向正前方，y 轴向上指向机械臂左侧，刻度单位为米。虚线矩形表示 move_gripper 的 x 与 y 取值范围（x 为 0.05 到 0.30，y 为 −0.25 到 0.25）。浅绿色区域表示机械臂实际可达范围，呈开口朝后的 C 形，环绕底座前方与两侧，正前方从 x = 0.121 延伸到 0.284，距原点最远 0.286 米。矩形内未被浅绿色覆盖的浅黄区域表示在取值范围内但无法到达的盲区，约占取值范围的三分之一，分布在底座正前方以及矩形最远边缘和两角。调用 5 的目标 (0.10, 0.00) 落在底座正前方的盲区里，因此参数检查通过，但被前提 within_reach 拒绝。图上同时标出种子 1 的红、绿、蓝三块积木，三块积木均在可达区域内。可达区域由逐点调用 robot.reachable 计算得到，起始姿态为调用 5 执行前的姿态（夹爪张开，停在红色积木上方）。" width="645" style="width:645px"></p>

图 3 `z = 0.06` 米平面上 `move_gripper` 的参数取值范围与机械臂实际可达区域。约三分之一的取值范围无法到达，第 5 个调用 `(0.10, 0.00)` 正落在底座正前方的盲区中。

将门控加在执行调用之前，把 `run_with_tools.py` 中的 `do` 改写为下面这样，就得到了 `run_with_gate.py`：

```python
def do(name, **arguments):
    """先经过门控，通过了才执行，把调用和结果记进执行记录。"""
    reason = check(tools, name, arguments, robot.observe(), rules)
    result = {"accepted": False, "reason": reason} if reason else call(tools, name, arguments)
    record.add("tool_call", name=name, arguments=arguments, result=result,
               observation=robot.observe(), blocks=world.blocks())
    return result
```

未通过门控的调用不会执行，返回结果中的 `accepted` 为 `false`，`reason` 记录门控给出的原因。这类被拒绝的调用同样会写入执行记录。图 4 把门控的四项检查、归属边界以及第二步六个错误调用的拦截去向汇总到了一起。

<p align="center"><img src="./figs/experiment-02/gate-checks.svg" alt="一幅流程图。最上方方框表示一次工具调用，包含工具名称、参数及当前观测，自上而下依次经过门控的四项检查：第一项核对工具名称（拦下调用 1），第二项核对参数是否多余或缺失（拦下调用 2），第三项核对参数类型、枚举值与上下限（拦下调用 3 和调用 4），第四项核对机器人提供的前提 rules（within_reach 拦下调用 5，open_when_low 拦下调用 6）。前三项围在同一底框内，标明只依赖工具定义、属于 Harness、换机器人无需修改；第四项单独围在另一颜色的底框内，标明依赖机器人当前状态、前提由机器人提供。未通过的调用经虚线箭头汇向右侧的“拒绝执行”框：机械臂不动，返回 accepted 为 false 及 reason，并写入执行记录。四项全通过的调用进入底部“执行这次调用”框，由 call 执行对应函数并返回 accepted 为 true，旁边注明正常叠积木的调用通过全部检查后交由机器人执行，同样写入执行记录。" width="860" style="width:860px"></p>

图 4 门控的四项检查与拦截流程。前三项属于 Harness，第四项由机器人提供，六个错误调用分别在对应环节被拒绝。

**操作与结果**

先让第二步的六个错误调用经过门控：

```bash
python run_bad_calls.py --gate
```

```
1  工具的名称写错：move_griper(x=0.1447, y=-0.095, z=0.06)
   拒绝：没有名为 move_griper 的工具，可用的工具有 get_robot_state、locate、move_gripper、set_gripper、rest
   夹爪移动 0 mm，对桌垫的压力 0 N，红色积木移动 0 mm
2  少一个参数：move_gripper(x=0.1447, y=-0.095)
   拒绝：缺少参数 z
   夹爪移动 0 mm，对桌垫的压力 0 N，红色积木移动 0 mm
3  高度写成 0：move_gripper(x=0.1447, y=-0.095, z=0.0, yaw=1.5731)
   拒绝：参数 z 不能小于 0.01 米，收到的是 0.0
   夹爪移动 0 mm，对桌垫的压力 0 N，红色积木移动 0 mm
4  把毫米当成米：move_gripper(x=0.1447, y=-0.095, z=12, yaw=1.5731)
   拒绝：参数 z 不能大于 0.1 米，收到的是 12
   夹爪移动 0 mm，对桌垫的压力 0 N，红色积木移动 0 mm
5  离底座太近：move_gripper(x=0.1, y=0.0, z=0.06)
   拒绝：机械臂无法到达这个位置
   夹爪移动 0 mm，对桌垫的压力 0 N，红色积木移动 0 mm
6  夹爪闭合着下降：move_gripper(x=0.1447, y=-0.095, z=0.012, yaw=1.5731)
   拒绝：夹爪闭合时不能下降到 0.04 米以下，先张开夹爪
   夹爪移动 0 mm，对桌垫的压力 0 N，红色积木移动 0 mm
```

输出格式与第二步相同，只是每个调用的第二行换成了门控给出的拒绝原因。对应的执行记录保存在 `out/bad-call-1-gate` 到 `out/bad-call-6-gate`，可用 `../harness/record.py` 查看。

再运行 `count.py`，对种子 0 到 99 共 100 个正常叠积木回合依次执行 `run_with_gate.py` 和评分器，检验门控是否会误伤正确调用（总耗时约两三分钟，运行期间不会打印中间进度，请耐心等待）：

```bash
python count.py 0 100
```

```
种子 0 到 99，共 100 个回合
工具调用：1200 次，被门控拒绝：0 次
评分器判为成功：98
评分器判为失败的种子：[51, 88]
```

**说明**

六个错误调用均在执行前被拦下，夹爪、桌垫和红色积木都未受影响。门控不仅指出了每处错误，还给出了修正线索，例如标明高度下限或提示先张开夹爪。由于原因作为结果字段返回而不抛出异常，到实验 3 接入大模型后，也能直接依据 `reason` 修正调用。

与此同时，门控并未误伤正常调用：100 个回合共计 1200 次调用全部放行，评分器判为成功的回合数与实验 1 相同，仍为 98 个。

遇到参数越界时，有些系统会把数值截断到允许范围内再执行，但这会导致实际执行的动作偏离调用方的意图，且调用方对此毫不知情。因此，本教程统一采用直接拒绝的做法。

不过，失败的两个回合也说明，门控并不能发现所有错误。在种子 51 和 88 中，每次调用的参数都符合工具定义，前提也都满足。以种子 51 为例，问题出在执行过程中：夹爪下降时碰到了旁边的绿色积木（见[实验 1](./experiment-01.md)第三步），未能到达目标，调用返回的 `reached` 为 `false`。这类错误要等动作执行完才能暴露，而当前脚本按写死的顺序一路执行，既不读返回值，也无法临时改道。要应对执行中的意外，就必须把每次调用的结果送回决策环节，根据实际结果动态调整后续步骤。实验 3 将为此加入编排循环，每轮先读取上一次调用的结果，再决定下一步动作。

## 换一台机器人

`tool.py` 和 `gate.py` 封装了不绑定特定机器人的通用机制。换一台机器人时，这两个文件无需修改，只需在新的机器人代码中提供表 4 列出的两项内容。

表 4 换一台机器人时需要提供的内容

| 机器人提供的内容 | 夹爪机械臂的做法 |
|---|---|
| 一组工具，每个工具有名称、用途、参数和函数 | `robots/gripper/tools.py` 里的 `tools`，五个工具 |
| 门控前提，每条为接收调用与观测的检查函数 | 同一个文件里的 `rules`，两条 |

工具参数未必是坐标，也未必是数值。行走机器人接收前进和转向速度，可写成带上下限的数值；只提供预设动作的机器人接收动作名称，可用 `enum` 列出；让机器人播报语音的工具则接收一段文本，既无单位也无取值范围。至于“站立时才能挥手”这类依赖状态的限制，则写成一条前提（见第 2 章 [2.2 节](../theory/chapter-02.md#sec-2-2)以及 [2.1 节](../theory/chapter-02.md#sec-2-1)的表 2.2）。

## 练习

1. 把 `../robots/gripper/tools.py` 中高度 `z` 的下限 `minimum` 改为 0，重新运行 `python run_bad_calls.py --gate`。第 3 个调用还会被拒绝吗？完成后将文件改回原样。
2. 为一台行走机器人编写一个 `move` 工具，参数包含前进速度和转向速度（各自设定上下限），函数只打印收到的参数并返回空字典 `{}`，而不驱动电机，再用 `check` 检查一次超出上限的调用（在 `02/` 下可直接从 `tool` 和 `gate` 导入 `Tool` 与 `check`，首个参数传入工具列表，当前观测传空字典 `{}` 即可）。这种只作打印或模拟返回的函数，就是第 2 章 [2.4 节](../theory/chapter-02.md#sec-2-4)介绍的测试替身（test double）。

## 小结

这个实验为 Harness 加入了工具和门控。通过工具，机器人的一项能力与其名称、用途及参数约束封装在一起，每次调用都以工具名称和具名参数的形式交给 Harness，既便于写入执行记录，也便于在执行前校验。

写错的调用若不经检查便直接执行，后果分为两种：要么抛出异常导致脚本中断，要么不报错而让机械臂按错误参数照常动作。门控在执行前依次对照工具定义和机器人前提进行检查，不通过则拒绝执行并将原因返回给调用方。

不过，门控只能拦截执行前就能判定的错误。对于参数合法、在执行过程中才出错的情况（例如种子 51），必须等动作结束后依据返回值和新的观测来发现，详见第 3 章 [3.3 节](../theory/chapter-03.md#sec-3-3)和[第 4 章](../theory/chapter-04.md)。

## 下一个实验

目前脚本仍按写死的顺序依次发起调用，也不读取返回值。实验 3 将为 Harness 加上编排循环：每轮先获取观测并读取上一步的返回结果，再动态决定下一步动作。这一决策先由代码完成，随后再切换为大模型。
