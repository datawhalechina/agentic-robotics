# 实验 2　工具和门控

对应[第 2 章 能力接口与门控](../theory/chapter-02.md) · 不需要大模型和显卡

在实验 1 的叠积木脚本里，程序直接调用机械臂的底层函数，参数的含义、单位和允许范围都没有写进接口，函数本身也不做检查。一旦把目标高度设得过低，或者闭着夹爪直接下降，机械臂就会照常运动并撞上桌垫或积木，而这类物理碰撞一旦发生就无法撤销。要在动作执行前拦住这类错误，需要先把机器人的每项能力封装成带参数说明的**工具**（tool，见第 2 章 [2.1 节](../theory/chapter-02.md#sec-2-1)和 [2.2 节](../theory/chapter-02.md#sec-2-2)），再在调用入口加上**门控**（gating，见第 2 章 [2.3 节](../theory/chapter-02.md#sec-2-3)）。本实验仍由脚本发出调用，从实验 3 起会改由大模型按工具说明生成调用。但即便说明写得很清楚，大模型仍可能算错参数或忽略机器人当前状态，所以不能只靠文字说明，还要用代码在执行前把关。

<p align="center"><img src="./figs/experiment-02/opening-gate.gif" alt="闭合夹爪下降时无门控与加门控的对照" width="860" style="width:860px"></p>

图 1 闭合夹爪下降的左右对照，按两倍速播放并在夹爪悬停就位、即将下降前定格。左栏不经门控，夹爪降到 40 mm 高度下限以下并推开红色积木 10 mm；右栏经入口门控拒绝下降，夹爪停在原地，和红色积木的移动距离均归零。

本实验在系统里的位置见图 2。底部“执行记录”和智能体之外的“独立评分器”已在实验 1 就位，本实验在 Harness 内部装入“工具和门控”，统一管理机器人的工具定义与调用前检查。

<p align="center"><img src="./figs/experiment-02/map-exp02.svg" alt="实验 2 新增部分在系统中的位置" width="860" style="width:860px"></p>

图 2 实验 2 新增部分在系统中的位置。后续各章沿用同一张全局底图，逐章点亮新装入的模块。

## 实验目标

1. 先看错误调用不经检查直接执行会出什么问题，再把机械臂的能力封装成带参数说明的工具并加上入口门控，在执行前把这些错误拦下来。
2. 把入口门控接入正常的叠积木任务，确认它不会误拦正常调用，但仍拦不住运动途中的碰撞。

## 准备

沿用[实验总览](./index.md)配好的环境，在 `experiments` 目录下激活虚拟环境并进入实验 2 的目录：

```bash
source .venv/bin/activate
cd 02
```

后面的命令都在这个目录下执行。目录里共有七个代码文件：

```text
tool.py              工具封装与调用代码，属于 Harness
gate.py              入口门控检查代码，属于 Harness
show_tools.py        打印各个工具的说明文字
run_bad_calls.py     依次测试六个错误调用的测试用例（支持 --gate 开启门控）
run_with_gate.py     加上门控后的叠积木脚本
count.py             用多个种子批量运行带门控的脚本和评分器
run_with_tools.py    仅用工具、不加门控的对照脚本（选读）
```

夹爪机械臂具体的工具清单与前提条件写在上一级目录的 [`robots/gripper/tools.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/robots/gripper/tools.py) 里。该文件由多个实验共用，本实验只用到其中的 `tools` 和 `rules`，其余部分留待后续实验再看。

## 第一步　封装工具并加上入口门控

Harness ▸ 工具和门控 ▸ 工具定义与调用前检查（[2.1](../theory/chapter-02.md#sec-2-1)–[2.3 节](../theory/chapter-02.md#sec-2-3)）

**目的**：看看错误调用不经检查直接执行会出什么问题，再补齐工具定义和入口门控，在机械臂动起来之前把这些错误拦下来。

**看到问题**

不加参数运行 [`run_bad_calls.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/02/run_bad_calls.py) 时，脚本只按工具名查表执行、不做检查。它在种子 1 起始布局上依次跑六个错误调用的测试用例：每次先把夹爪移到红色积木上方 60 mm 处悬停，执行错误调用后再读取夹爪位移、桌垫最大压力和红色积木位移（后两项取自仿真，真机无此读数）。

> **运行前想一想**：如果一次调用把高度设为 `0.0`（桌垫表面），另一次把毫米当成米写成 `12`，不经门控直接执行时，哪一个会先抛异常，哪一个会照常撞上桌垫？底层靠什么区分？

直接运行这六个测试用例（节选五项，略去缺少参数报 `TypeError` 的用例 2、用例 6 的返回行及零值统计行）：

```bash
python run_bad_calls.py
```

```
1  工具的名称写错：move_griper(x=0.1447, y=-0.095, z=0.06)
   异常 KeyError：'move_griper'
……
3  高度写成 0：move_gripper(x=0.1447, y=-0.095, z=0.0, yaw=1.5731)
   返回 {"accepted": true, "reached": false, "position_error": 0.0069}
   夹爪移动 53 mm，对桌垫的压力 73 N，红色积木移动 0 mm
4  把毫米当成米：move_gripper(x=0.1447, y=-0.095, z=12, yaw=1.5731)
   异常 Unreachable：无法到达 (0.145, -0.095, 12.000)
5  离底座太近：move_gripper(x=0.1, y=0.0, z=0.06)
   异常 Unreachable：无法到达 (0.100, 0.000, 0.060)
6  夹爪闭合着下降：move_gripper(x=0.1447, y=-0.095, z=0.012, yaw=1.5731)
   夹爪移动 33 mm，对桌垫的压力 0 N，红色积木移动 10 mm
```

<p align="center"><img src="./figs/experiment-02/silent-collisions.svg" alt="不经门控时两次不报错的碰撞" width="860" style="width:860px"></p>

图 3 不经门控时两次不报错的碰撞。左栏与图 1 同机位，定格用例 3 夹爪压上桌垫的瞬间；右栏用俯视特写，标出用例 6 夹指压偏红色积木的接触点。

用例 1、2 触发 Python 异常，用例 4、5 因目标超出逆运动学（由末端位置反算关节角度）范围而在运动前抛出 `Unreachable`（因此用例 4 先抛异常，用例 3 的夹爪则照常下降）。在用例 3 和 6 中，底层接口没有报错就直接受理执行（`accepted` 为 `true`），夹爪分别以 73 N 压向桌垫（离目标还差 6.9 mm），以及推开红色积木 10 mm（图 3）。碰撞无法撤销，因此须在执行前拦截并返回可读原因。

**封装工具**

[`02/tool.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/02/tool.py) 属于 Harness，里面的 `Tool` 类把每个工具的名称、用途、参数说明和执行函数打包在一起，并提供了两个方法：`describe` 用来生成可读的说明文字，`call` 用来执行动作并在结果里附带 `accepted: True`。[`robots/gripper/tools.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/robots/gripper/tools.py) 用它封装了表 1 中的五个工具：

表 1 夹爪机械臂的五个工具

| 工具 | 类别 | 作用 |
|---|---|---|
| `get_robot_state` | 观测 | 返回夹爪位置与宽度 |
| `locate` | 观测 | 返回积木位置与朝向 |
| `move_gripper` | 动作 | 移到指定坐标 |
| `set_gripper` | 动作 | 张开或闭合夹爪 |
| `rest` | 动作 | 收回机械臂 |

其中 `move_gripper` 定义如下：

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

参数说明采用常见的 [JSON Schema](https://json-schema.org/) 格式（额外加了表示物理单位的 `unit` 字段）：`type` 标明参数为键值对象，`properties` 写明类型、单位与上下限，`required` 列出必填项（`yaw` 可省略）。运行 [`show_tools.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/02/show_tools.py) 查看自动生成的说明（节选两项，`set_gripper` 用 `enum` 限定可选值）：

```bash
python show_tools.py
```

```
……
名称  move_gripper
用途  把夹爪移到指定的位置，夹爪保持竖直向下。……返回 reached（是否到达）和 position_error（到目标的距离，单位是米）。
参数  x：目标位置的 x 坐标，一个数，单位是米，取值范围 0.05 到 0.3
参数  y：目标位置的 y 坐标，一个数，单位是米，取值范围 -0.25 到 0.25
参数  z：目标位置的高度，一个数，单位是米，取值范围 0.01 到 0.1
参数  yaw：夹爪闭合的方向和 x 轴的夹角，一个数，单位是弧度，取值范围 -3.1416 到 3.1416，可以不填

名称  set_gripper
用途  张开或者闭合夹爪。返回动作结束时夹爪张开的宽度 width，单位是米。
参数  state：夹爪的状态，open 是张开，close 是闭合，从 open、close 里选一个
……
```

这份定义既用来生成给调用方看的说明文字，也直接用于后面的门控校验，避免说明和检查规则各写一份、日后改得不一致。

**加上入口门控**

[`02/gate.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/02/gate.py) 的 `check` 属于 Harness，先按工具定义核对名称、参数清单和取值范围，再逐条运行机器人侧提供的前提条件 `rules`：

```python
def check(tools, name, arguments, observation, rules=()):
    """执行之前检查一次调用。通过时返回 None，不通过时返回原因。"""
    known = {tool.name: tool for tool in tools}
    if name not in known:
        return f"没有名为 {name} 的工具，可用的工具有 {'、'.join(known)}"
    parameters = known[name].parameters
    # ……（依次核对多余或缺失参数，以及各参数的类型、枚举值与上下限）
    for rule in rules:
        reason = rule(name, arguments, observation)
        if reason:
            return reason
    return None
```

机械臂的两条前提条件写在 `robots/gripper/tools.py` 的 `rules(robot)` 里，函数内可直接访问 `robot` 及 `observation` 中的夹爪位置与宽度：

```python
def within_reach(name, arguments, observation):
    if name == "move_gripper" and not robot.reachable(**arguments):
        return "机械臂无法到达这个位置"

def open_when_low(name, arguments, observation):
    if name == "move_gripper" and arguments["z"] < LOW and observation["gripper_width"] < CLOSED:
        return f"夹爪闭合时不能下降到 {LOW} 米以下，先张开夹爪"
```

参数上下限围成的空间内仍有约三分之一不可达（图 4），`within_reach` 因此不动机械臂先用逆运动学试算。`open_when_low` 禁止未充分张开的夹爪降到 `LOW`（40 mm，高于 32 mm 积木）以下：完全张开约 72 mm，宽度小于 `CLOSED`（50 mm）即判为未充分张开。

<p align="center"><img src="./figs/experiment-02/reachable.svg" alt="参数取值范围与机械臂实际可达区域" width="800" style="width:800px"></p>

图 4 `z = 0.06 m` 平面的参数范围与可达区域。用例 5 落在底座前方盲区，被 `within_reach` 拒绝。

**开启门控再运行**

加上 `--gate` 重跑同一组用例（略去报“缺少参数 z”的用例 2 及前五项归零统计行）：

```bash
python run_bad_calls.py --gate
```

```
1  工具的名称写错：move_griper(x=0.1447, y=-0.095, z=0.06)
   拒绝：没有名为 move_griper 的工具，可用的工具有 get_robot_state、locate、move_gripper、set_gripper、rest
……
3  高度写成 0：move_gripper(x=0.1447, y=-0.095, z=0.0, yaw=1.5731)
   拒绝：参数 z 不能小于 0.01 米，收到的是 0.0
4  把毫米当成米：move_gripper(x=0.1447, y=-0.095, z=12, yaw=1.5731)
   拒绝：参数 z 不能大于 0.1 米，收到的是 12
5  离底座太近：move_gripper(x=0.1, y=0.0, z=0.06)
   拒绝：机械臂无法到达这个位置
6  夹爪闭合着下降：move_gripper(x=0.1447, y=-0.095, z=0.012, yaw=1.5731)
   拒绝：夹爪闭合时不能下降到 0.04 米以下，先张开夹爪
   夹爪移动 0 mm，对桌垫的压力 0 N，红色积木移动 0 mm
```

六个用例均在运动前被拒，夹爪位移、桌垫压力和积木位移全归零，拦截环节见图 5。

<p align="center"><img src="./figs/experiment-02/gate-checks.svg" alt="门控的四项检查与调用拦截流程" width="860" style="width:860px"></p>

图 5 门控四项检查与六个用例的拦截环节。前三项属 Harness，第四项由机器人提供。

再看用例 6 在 `out/bad-call-6-gate` 的门控记录（节选后两次调用的关键行，`blocks` 为仿真积木坐标）：

```bash
python ../harness/record.py out/bad-call-6-gate/record.jsonl
```

```
……
  2.29 s  move_gripper(x=0.1447, y=-0.095, z=0.06, yaw=1.5731)
          返回 {"accepted": true, "reached": true, "position_error": 0.0001}
          观测 {"gripper_position": [0.1446, -0.095, 0.0599], "gripper_width": 0.0249}
  2.29 s  move_gripper(x=0.1447, y=-0.095, z=0.012, yaw=1.5731)
          返回 {"accepted": false, "reason": "夹爪闭合时不能下降到 0.04 米以下，先张开夹爪"}
          观测 {"gripper_position": [0.1446, -0.095, 0.0599], "gripper_width": 0.0249}
          blocks {"red": [0.1447, -0.095, 0.0159], ……}
```

被拒调用同样写入记录，返回 `accepted: false` 与可读 `reason` 而不再抛异常，时刻停在 `2.29 s`，夹爪和积木均未移动。

<details>
<summary><strong>对照无门控记录</strong>：查看未加门控的用例 6 记录，核对时间与积木位移</summary>

读取无门控的用例 6 记录（节选最后两次调用）：

```bash
python ../harness/record.py out/bad-call-6/record.jsonl
```

```
……
  2.29 s  move_gripper(x=0.1447, y=-0.095, z=0.06, yaw=1.5731)
          返回 {"accepted": true, "reached": true, "position_error": 0.0001}
  3.02 s  move_gripper(x=0.1447, y=-0.095, z=0.012, yaw=1.5731)
          返回 {"accepted": true, "reached": false, "position_error": 0.0242}
          观测 {"gripper_position": [0.1568, -0.1049, 0.0305], "gripper_width": 0.025}
          blocks {"red": [0.1513, -0.1015, 0.013], ……}
```

无门控时仿真推进到 `3.02 s`，`accepted` 为 `true`，红色积木从 `[0.1447, -0.095, 0.0159]` 被推至 `[0.1513, -0.1015, 0.013]`（约 10 mm）。如需在本地生成原始重放动画，可另行运行 `python ../tools/replay.py out/bad-call-6/record.jsonl`（在同目录生成 `replay.gif`，也可换用 `bad-call-3`。无显示器 Linux 需先按[实验总览](./index.md)设置 `MUJOCO_GL=egl`）。

</details>

## 第二步　检验门控边界

Harness ▸ 工具和门控 ▸ 正常流程检验与门控边界（[2.3](../theory/chapter-02.md#sec-2-3)–[2.4 节](../theory/chapter-02.md#sec-2-4)）

**目的**：把入口门控接入叠积木脚本，确认正常调用不会被误拦，再找出靠入口检查拦不住的问题。

**接入叠积木脚本**

在工具调用前加上门控检查，就得到 [`02/run_with_gate.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/02/run_with_gate.py) 中的 `do` 函数（文件内同时传入由 `robots/gripper/tools.py` 生成的 `tools` 和 `rules`）：

```python
def do(name, **arguments):
    """先经过门控，通过了才执行，把调用和结果记进执行记录。"""
    reason = check(tools, name, arguments, robot.observe(), rules)
    result = {"accepted": False, "reason": reason} if reason else call(tools, name, arguments)
    record.add("tool_call", name=name, arguments=arguments, result=result,
               observation=robot.observe(), blocks=world.blocks())
    return result
```

参数越界时，有些系统会把数值截断到允许范围再执行，但这会让实际动作偏离调用方意图且调用方毫不知情。因此，这里的 `do` 拿到非空 `reason` 后直接拒绝并写入记录，不改动参数。

与实验 1 相比，`run_with_gate.py` 不再直接读仿真内部坐标，而是先调用两次 `locate` 工具定位红色和绿色积木。真机上 `locate` 需要靠相机图像识别坐标，这里的仿真保留了视野与遮挡判断，但在积木可见时直接读取仿真坐标（省略图像识别）。仿真里的虚拟相机位于机械臂前上方，以避开收回后悬在桌垫上空的夹爪。

**再运行与查明边界**

先用 [`count.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/02/count.py) 批量测试 10 个正常布局（约 4 秒，会覆写 `out/seed-0` 到 `out/seed-9`）：

```bash
python count.py 0 10
```

```
种子 0 到 9，共 10 个回合
工具调用：120 次，被门控拒绝：0 次
评分器判为成功：10
评分器判为失败的种子：[]
```

120 次合法调用无一被误拦。把样本扩大到 100 个回合（在终端运行 `python count.py 0 100`，约 45 秒），1200 次调用同样零拒绝，评分器判了 98 个成功，失败种子仍为实验 1 见过的 `[51, 88]`。

回到失败的种子 51 单独运行带门控的叠积木脚本（跑完 12 次固定调用后照常打印“完成”并将结束状态写入 `out/seed-51`），再用独立评分器判定结果：

```bash
python run_with_gate.py 51
python ../grader/stack.py out/seed-51
```

```
完成
失败：红色积木不在绿色积木上
```

查看这次运行的执行记录（节选开头定位与第 5、6 次调用的关键行）。由于脚本开头新增了两次 `locate` 调用，实验 1 的第 3、4 个动作在这里变成第 5、6 次（对应 `3.83 s` 和 `4.43 s`）：

```bash
python ../harness/record.py out/seed-51/record.jsonl
```

```
……
  0.00 s  locate(color=red)
          返回 {"accepted": true, "x": 0.0998, "y": 0.1554, "z": 0.016, "yaw": 1.8282}
……
  3.83 s  move_gripper(x=0.0998, y=0.1554, z=0.012, yaw=1.8282)
          返回 {"accepted": true, "reached": false, "position_error": 0.009}
          观测 {"gripper_position": [0.1013, 0.1606, 0.0192], "gripper_width": 0.0716}
          blocks {"red": [0.0998, 0.1553, 0.0159], "green": [0.1418, 0.0995, 0.0118], ……}
  4.43 s  set_gripper(state=close)
          返回 {"accepted": true, "width": 0.033}
          blocks {"red": [0.0992, 0.1572, 0.0169], "green": [0.1489, 0.1168, 0.0159], ……}
```

> **对照输出想一想**：记录里全部 12 次调用的 `accepted` 都为 `true`，但第 5 次下降调用却返回了 `reached: false`（误差 9 mm）。为什么门控没有拦住这次调用，而且机械臂紧接着还是照常闭合了夹爪？

<p align="center"><img src="./figs/experiment-02/seed-51-gate-pass.svg" alt="种子 51 的调用全部通过门控却仍碰偏积木" width="860" style="width:860px"></p>

图 6 种子 51 的第 5、6 次调用结束瞬间，与实验 1 同近景机位。左栏中第 5 次下降满足全部门控规则，夹指却在途中压住绿色积木；右栏中脚本未检查返回值，仍让夹爪闭合，将绿色积木带偏 21 mm。

对照图 6 可以看清原因。执行第 5 次调用前，目标高度 `0.012 m` 在允许范围内，机械臂逆运动学可达，夹爪也已张开（宽度 71.6 mm 大于 `CLOSED`），各项检查全部通过，门控因此放行。但张开的活动夹指在下降途中压住了紧邻的绿色积木，这种运动中的碰撞无法靠当前静态门控预知。动作结束后，工具返回了 `reached: false`。但 `run_with_gate.py` 按固定步骤执行，从未读取 `do` 的返回值，照旧执行第 6 次调用闭合夹爪，把绿色积木带翻，让它偏离原位 21 mm。后续机械臂仍按开头定位到的旧坐标松手，红色积木因此滑落桌垫。

<details>
<summary><strong>改一个条件</strong>：换用另一个失败布局种子 88，确认这类失误并非个例</summary>

用种子 88 依次运行带门控脚本和评分器，并查看第 5、6 次调用记录：

```bash
python run_with_gate.py 88
python ../grader/stack.py out/seed-88
python ../harness/record.py out/seed-88/record.jsonl
```

```
完成
失败：红色积木不在绿色积木上
……
  2.60 s  move_gripper(x=0.1586, y=-0.0535, z=0.012, yaw=1.1104)
          返回 {"accepted": true, "reached": false, "position_error": 0.0082}
          blocks {"red": [0.1586, -0.0536, 0.0159], "green": [0.1461, -0.1243, 0.0116], ……}
  3.19 s  set_gripper(state=close)
          返回 {"accepted": true, "width": 0.033}
          blocks {"red": [0.1566, -0.0506, 0.0144], "green": [0.1638, -0.1034, 0.0159], ……}
```

种子 88 的 12 次调用同样全部通过门控，但执行第 5 次下降时返回了 `reached: false`（误差 8.2 mm）。脚本未读返回值仍让夹爪闭合，把绿色积木带翻，让它偏离原位约 28 mm，最终导致失败。

</details>

## 换一台机器人

`tool.py` 和 `gate.py` 不依赖特定机器人或任务，换机器人或换任务时的三方分工见表 2。工具参数不必是坐标：行走机器人可为前进与转向速度设上下限，预设动作机器人用 `enum` 列出动作名，语音播报工具接收不带单位的文本。至于“站立时才能挥手”这类约束，则写成一条前提条件（见第 2 章 [2.1 节](../theory/chapter-02.md#sec-2-1)表 2.2）。

表 2 换一台机器人或任务时的三方分工

| 归属 | 负责内容 | 换机器人或任务时是否修改 |
|---|---|---|
| Harness（[`tool.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/02/tool.py)、[`gate.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/02/gate.py)） | `Tool` 封装、`describe`、`call` 及前三项静态门控检查 | 不修改 |
| 机器人侧（[`robots/gripper/tools.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/robots/gripper/tools.py)） | 工具清单 `tools` 与依赖观测的前提条件 `rules` | 换机器人时重新实现 |
| 任务脚本侧（[`run_with_gate.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/02/run_with_gate.py)、[`count.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/02/count.py)） | 任务调用顺序与各档高度 | 换任务时重新编写 |

## 练习

1. 打开 `../robots/gripper/tools.py`，把 `move_gripper` 定义里 `z` 的下限 `minimum` 临时改为 `0`，重新运行 `python run_bad_calls.py --gate`。用例 3 还会被拒绝吗？对桌垫的压力变成了多少？验证完立刻把 `../robots/gripper/tools.py` 恢复原样（该文件由后续实验共用），并重跑一次 `python run_bad_calls.py --gate` 确认六项全部被拒。
2. 在 `02/` 目录下用交互式 Python 或 `python -c` 为一台行走机器人编写 `move` 工具，包含带上下限的 `forward`（前进速度）和 `turn`（转向速度）两个数值参数，执行函数只打印参数并返回 `{}`（不驱动电机，即第 2 章 [2.4 节](../theory/chapter-02.md#sec-2-4)介绍的测试替身）。导入 `tool` 的 `Tool`、`call` 与 `gate` 的 `check`，先用 `check` 检查一次超上限调用（首个参数传入列表 `[move_tool]`，观测传 `{}`），再检查一次合法调用，确认返回 `None` 后交给 `call` 执行并观察返回值。

## 小结

- **工具封装**：把工具的名称、用途、参数说明和执行函数写进同一份定义。给调用方看的说明文字和门控检查都直接读取这份定义，不会出现说明与校验不一致的问题。
- **入口门控**：在机械臂行动前依次核对工具名称、参数清单、取值范围和前提条件。遇到不合规的调用就直接拒绝，返回明确的拒绝原因，并照常记进执行记录。
- **门控的边界**：入口门控只能核对执行前的参数和前提条件，拦不住运动途中发生的碰撞这类意外，还得等动作结束后读取返回结果再做处理。

## 下一个实验

在种子 51 和 88 里，夹爪下降受阻后，工具其实已经返回了“未到达目标”的结果。但脚本没有查看返回结果，照旧闭合夹爪，把绿色积木带偏并导致叠放失败。要想在动作受阻时及时改换做法，就不能再按固定步骤往下跑，而要在每轮动作结束后先看观测与返回结果，再决定下一步怎么做。这个问题留到[实验 3 编排](./experiment-03.md)处理。
