# 实验 4　监控与恢复

对应[第 4 章 监控与恢复](../theory/chapter-04.md) · 不需要显卡 · 第三步用到大模型，无密钥时可重放录好的执行记录

编排循环让机器人能够根据上一步的结果决定下一步动作，但还不能保证任务真的完成了。实验 3 的测试就暴露出一个隐患：无论由代码编排还是由大模型编排，都有一些回合以 `done` 结束，评分器却判为失败。在这些回合里，每次工具调用都正常返回，但由于 Harness 本身不检查动作后的积木位置，循环与决策方只看工具返回值和夹爪自身的状态，就认定了任务完成。在物理世界里，每执行一步动作都可能改变周围环境，使系统原先掌握的情况不再准确。[第 4 章](../theory/chapter-04.md)因此指出，工具返回成功不等于动作达到了目的，必须通过额外观测及时校准对环境的判断、确认执行过程与结果，这就是**监控**（monitoring）。一旦监控发现失败，系统还需在同一次任务内重新观测、重试、更换做法，无法挽回时及时停止，这就是**恢复**（recovery）。

本实验沿用实验 1 的机械臂与叠积木任务，为 Harness 补齐监控与恢复机制。监控方面，我们给动作工具加上效果判断与执行时限，并在阶段末尾和循环结束前检查任务是否完成。需要说明的是，第 4 章 [4.2 节](../theory/chapter-04.md#sec-4-2)提到的运动过程检查中，本实验先实现超时中止，轨迹偏离与物体掉落等持续监测留到实验 6。恢复方面，我们根据失败情形安排重试、换做法或退回定位重做，并同时在流程与循环里设置次数上限，确保能补救时按规则重试，补救不了时及时停下。本实验在编排循环中新增的监控与恢复机制见图 1。

<a id="fig-1"></a>

<p align="center"><img src="./figs/experiment-04/monitor-and-recover.svg" alt="加入监控与恢复后的智能体循环" width="860" style="width:860px"></p>

图 1 本实验在[实验 3 的智能体循环](./experiment-03.md#fig-1)上新增的监控与恢复机制（高亮部分）。后文将依次展开“检查效果”（本实验第二步）、“结束前确认”（第三步）、“执行时限”与未知结果（第四步），以及“失败恢复”与“连续失败止损”（第五步）。

## 实验目标

本实验包含五个目标，依次对应下面的五个步骤：

1. **复现只看工具返回结果时的盲区。** 运行实验 3 留下的失败回合，看清为何每次调用都正常返回，任务却依然失败。
2. **检查单步动作效果和叠放结果。** 区分“请求被受理”“动作执行结束”和“达到预期效果”三个环节，在每次调用后检查动作效果，并在放下积木后确认是否叠上。
3. **在循环结束前独立确认任务完成。** 决策方报告完成时，由循环按任务条件再查一次，未通过则不予结束，把原因反馈给决策方继续处理。
4. **为调用设定时限，结果未知时先重新观测。** 让超过时限的动作及时停下。遇到超时或无法判断的情况，先取得新观测再决定是否重做。
5. **失败后在限定次数内恢复，无法恢复时及时停止。** 区分重试、换做法与退回重做，并在流程和循环中分别设好次数上限，次数用尽或无法挽回时停下并写明原因。

## 准备

本实验沿用[实验 1](./experiment-01.md)配置好的环境。在 `experiments` 目录下激活虚拟环境，并进入本实验目录：

```bash
source .venv/bin/activate
cd 04
```

后续命令均在该目录下执行。其中包含五个代码文件和一个存放预录执行记录的文件夹：

```text
loop.py          编排循环代码，在实验 3 基础上新增监控与恢复机制
decide.py        决策函数，支持阶段重试，并为大模型补充效果字段说明
stack_flow.py    叠积木流程与任务完成判定函数
run.py           运行单个回合的脚本
count.py         对多个种子批量运行 run.py 与评分器
recorded/        预录的大模型编排执行记录，第三步使用
```

`loop.py` 与 `decide.py` 属于 Harness，完整保留了实验 3 的内容，`stack_flow.py` 则针对这台机械臂与叠积木任务编写。负责向大模型发请求的 `chat.py` 未作改动，本目录不再重复存放，`run.py` 直接调用上一级 `harness/` 目录中的完整版。

上一级目录的 `robots/gripper/tools.py` 为动作工具补充了效果判断和执行时限（具体代码在第二步和第四步阅读）。五个工具的参数定义、两条前提以及流程中夹爪的四个高度均与前面的实验保持一致。

## 第一步　只看返回结果的循环

**目的**：观察仅依赖工具返回结果时，为何无法发现任务其实并未完成。

**原理**

第 4 章 [4.1 节](../theory/chapter-04.md#sec-4-1)将一次工具调用拆分为三个先后发生的环节：请求被受理、动作执行结束与达到预期效果。前一个环节完成并不保证后一个也会完成，因此三者需要分别确认。实验 3 的调用结果中，已有两个字段对应前两个环节：`accepted` 表示请求是否被受理，`finished` 表示动作是否执行结束。第三个环节却尚无统一机制。`move_gripper` 返回的 `reached` 虽然接近“达到效果”，但它由工具内部自行计算，一旦调用超时或异常返回就未必有这一项。同时，其他工具也没有对应字段，循环因此无法统一确认动作是否达效。此外，流程中各阶段的完成条件只读取调用结果与夹爪状态，从未在动作结束后检查积木的实际位置。本步直接运行实验 3 的循环与流程（不修改代码），观察这一缺口会带来什么后果。

**操作**

在种子 594 上运行实验 3 的 `run.py`，接着用评分器判定结果，并打印执行记录。由于脚本和输出文件都位于实验 3 的目录中，命令里的路径均以 `../03/` 开头：

```bash
python ../03/run.py 594
python ../grader/stack.py ../03/out/seed-594
python ../harness/record.py ../03/out/seed-594/record.jsonl
```

**结果**

```
done：各个阶段都已完成
失败：红色积木不在绿色积木上
……
  0.00 s  2  locate(color=green)
          返回 {"accepted": true, "finished": true, "x": 0.1398, "y": -0.1049, "z": 0.016, "yaw": -2.1852}
          ……
  1.69 s  决定  抓起红色积木
  2.42 s  5  move_gripper(x=0.1903, y=-0.0536, z=0.012, yaw=-2.7887)
          返回 {"accepted": true, "finished": true, "reached": true, "position_error": 0.0001}
          观测 {"gripper_position": [0.1902, -0.0536, 0.0119], "gripper_width": 0.0716}
          blocks {"red": [0.1885, -0.0535, 0.0159], "green": [0.1316, -0.1203, 0.0159], "blue": [0.0929, 0.1764, 0.0159]}
  2.42 s  决定  抓起红色积木
  3.02 s  6  set_gripper(state=close)
          返回 {"accepted": true, "finished": true, "width": 0.0329}
          ……
  4.93 s  决定  放到绿色积木上
  5.32 s  9  move_gripper(x=0.1398, y=-0.1049, z=0.046)
          返回 {"accepted": true, "finished": true, "reached": true, "position_error": 0.0001}
          ……
  8.21 s  结束  done  各个阶段都已完成
```

输出第一行 `done` 来自 `run.py`，第二行“失败”来自评分器。执行记录仅节选第 2、5、6、9 次调用和最后一行，其余以省略号略去。

**说明**

该回合的 12 次工具调用全部被受理且正常结束，6 次移动的 `reached` 也均为 `true`，夹爪闭合后的宽度为 32.9 mm，同样与成功抓取的回合一致。四个阶段的完成条件因此全部成立，流程以 `done` 结束。

真正的问题发生在第 5 次调用（夹爪下降抓取红色积木）。执行记录中的 `blocks` 由仿真环境附带，记录积木的真实位置，仅供事后分析，循环与流程本身无法读取。对照第 2 次调用的定位结果和第 5 次调用的 `blocks` 可见，绿色积木原本位于 (0.1398, −0.1049)，第 5 次调用后移到了 (0.1316, −0.1203)，偏移达 17 mm。究其原因，种子 594 起始布局中两块积木的中心仅相距 72 mm，而夹爪张开时总宽 72 mm，活动夹指伸至距夹持点约 54 mm 处，恰好落在绿色积木面向红色积木的一侧。夹爪张开下降时，活动夹指碰到了绿色积木并将其推开。但这次下降本身到达了目标，红色积木也顺利夹起。等到第 9 次调用放置积木时，流程仍沿用第 2 次调用测得的旧坐标，红色积木于是落在绿色积木原来的空位上，直接掉回桌垫（图 2）。

<p align="center"><img src="./figs/experiment-04/seed-594-push.svg" alt="种子 594 失败的两个关键瞬间：推偏绿块与红块落回桌垫" width="860" style="width:860px"></p>

图 2 种子 594 失败的两个关键瞬间（实验 3 流程）。左图为第 5 次调用张开下降抓取红块时活动夹指推偏绿块，右图为第 10 至 11 次调用松开并抬起后，红块落在桌垫上。虚线框标出第 2 次调用测得的绿块初始位置。

由大模型编排时也会出现同样的盲区。在实验 3 第四步按第二份记录重放的回合中（见[实验 3 图 8](./experiment-03.md#fig-8) 右侧），每次工具调用均正常返回，但红色积木已掉在桌垫上，大模型依然报告任务完成。可见，无论决策方是代码还是大模型，单凭工具返回结果都无法确认积木是否真正叠放上去。

## 第二步　检查动作效果

**目的**：在每次调用后检查动作是否达到预期效果，并在放下积木后确认是否真正叠放上去。

**原理**

**检查单步动作效果**

[4.1 节](../theory/chapter-04.md#sec-4-1)指出，三个环节需要依靠不同依据分别确认：请求是否被受理看回执，动作是否执行结束看完成信号，效果是否达到则要看动作后的观测。为此，本步对应[图 1](#fig-1)中新增的“检查效果”环节，在调用结果中增加第三项 `achieved`，三项字段的含义与来源见表 1。

表 1 一次工具调用的三个环节与对应结果字段

| 字段 | 含义 | 来源 |
|---|---|---|
| `accepted` | 请求是否被受理 | 门控检查，未通过时为 `false`（实验 2） |
| `finished` | 动作是否执行结束 | 循环与工具函数。正常返回时循环记为 `true`，函数报错时循环记为 `false`，超时则由工具函数记为 `false`（实验 3，超时见第四步） |
| `achieved` | 是否达到预期效果 | 本实验新增。循环调用工具附带的 `verify`，依据动作后的观测判断 |

不同工具“达到效果”的标准各不相同，因此判断逻辑随工具一起定义。上一级目录 `harness/tool.py` 中的 `Tool` 为此新增了一个可选字段 `verify`：

```python
verify: Callable = None   # 判断效果：接收调用参数、工具结果与动作前后观测，返回结论和依据
```

实验 3 的循环在工具返回后本就会再取一次观测。现在，循环顺带将本次观测与该轮开头的观测一起交给 `verify`。`loop.py` 的 `run` 函数为此在再取观测与写入执行记录之间新增了一行：

```python
after = observe()
result = verified(tools, call, result, observation, after)
record.add("tool_call", **call, result=result, observation=after)
```

辅助函数 `verified` 负责调用工具上的 `verify`，并将结论写入结果：

```python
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
```

未被受理的调用并未实际执行，因此直接跳过检查。工具未提供 `verify` 时（例如只读取位置的 `locate`），结果中也不会出现 `achieved` 字段。`verify` 的结论有三种：达到效果（`True`）、未达到效果（`False`），或无法判断（Python 中返回 `None`，写入 JSON 执行记录时对应 `null`，详见第四步）。只要结论不是 `True`，判断依据就会追加写入结果的 `reason` 字段。`verify` 仅在循环内部运行，不写入交给大模型的工具定义。由大模型决策时，模型通过调用结果里的 `achieved` 和 `reason` 获知情况，为此 `decide.py` 的系统消息中新增了一句说明，告知模型 `achieved` 为 `false` 表示动作已执行但未达到效果。

这台机械臂在 `robots/gripper/tools.py` 中为两个动作工具提供了 `verify`，判断标准见表 2：

表 2 机械臂工具新增的效果判断标准

| 工具 | 达到效果的含义 | 判断依据 |
|---|---|---|
| `move_gripper` | 夹爪到达目标位置 | 动作后的观测中，夹持点距目标不超过 2 mm |
| `set_gripper`（闭合） | 两指之间夹住物体 | 动作后的观测中，夹爪宽度大于 28 mm |
| `set_gripper`（张开） | 夹爪已张开 | 动作后的观测中，夹爪宽度大于 50 mm |

```python
def arrived(arguments, result, before, after):
    """move_gripper 的效果：动作后的观测中，夹持点到达目标位置。"""
    error = math.dist(after["gripper_position"], [arguments["x"], arguments["y"], arguments["z"]])
    return error <= REACHED, f"夹持点离目标 {error * 1000:.1f} mm"
```

```python
def gripped(arguments, result, before, after):
    """set_gripper 的效果：闭合时两指夹住物体，张开时夹爪已张开，依据动作后的夹爪宽度判断。"""
    width = after["gripper_width"]
    if arguments["state"] == "close":
        return width > HELD, f"闭合以后夹爪的宽度是 {width * 1000:.1f} mm，两指之间没有夹着物体"
    return width > CLOSED, f"夹爪的宽度是 {width * 1000:.1f} mm，没有张开"
```

代码中的常量 `REACHED`、`HELD` 和 `CLOSED` 依次为 2 mm、28 mm 和 50 mm，对应表 2 中的三个阈值（其中 `CLOSED` 沿用实验 2 门控中“夹爪闭合”的宽度分界，大于 50 mm 即视为已张开）。闭合夹爪的预期效果是夹住物体：若合拢时两指之间落空，动作仍会正常结束，但并未达到效果，这正是 [4.1 节](../theory/chapter-04.md#sec-4-1)图 4.1 右侧展示的情形。图 4.1 中空合拢时的宽度示意为 0。本实验所用夹爪空合拢时两指尖相距约 25 mm，夹住积木时约 33 mm，因此将分界线定为 28 mm。这两个 `verify` 函数均依据传感器读数判断，属于 [4.2 节](../theory/chapter-04.md#sec-4-2)所说的由代码检查。

`move_gripper` 自身返回的 `reached` 仍予保留。在这台机械臂上，它与 `achieved` 的结论一致，但依据不同：`reached` 由工具函数内部自行计算，`achieved` 则出自循环在动作结束后另行获取的观测。从本实验起，流程统一读取 `achieved`，这一字段对所有带 `verify` 的工具含义完全一致。

**检查叠放结果**

`verify` 仅能读取当次调用的参数与夹爪观测，检查的是单个步骤的效果。对松开夹爪的调用而言，`verify` 只能判断夹爪是否张开，无法知道积木究竟落在了哪里。[4.1 节](../theory/chapter-04.md#sec-4-1)末尾指出，即使每个步骤都达到了效果，整个任务仍可能失败。判断红色积木是否叠在绿色积木上，需要依据任务目标来检查，这项工作由 `stack_flow.py` 中的 `stacked` 函数承担：

```python
def stacked(red, green):
    """根据两次定位结果判断红色积木是否叠在绿色积木上，返回结论与依据。

    叠放后绿色积木被红块遮挡、相机无法看到，因此依据两条条件判断：红色积木处于叠放高度，且绿色积木定位不到。
    结论为 True、False 或 None（看不到红色积木时无法判断）。
    """
    if "x" not in red:
        return None, "相机看不见红色积木，可能被机械臂挡住了，判断不了它有没有放上"
    if abs(red["z"] - STACKED) > LEVEL:
        return False, f"红色积木的中心高 {red['z']:.3f} 米，不在叠放的高度 {STACKED:.3f} 米上"
    if "x" in green:
        return False, "红色积木在叠放的高度上，可是绿色积木还看得见，没有被它盖住"
    return True, f"红色积木的中心高 {red['z']:.3f} 米，绿色积木被它盖住了"
```

`stacked` 接收分别定位红色和绿色积木的两次 `locate` 结果。最直观的思路是直接对比两块积木的坐标，但在此行不通：`locate` 按固定相机的视线判断遮挡（仿真里不跑图像识别，只用射线检测积木顶面是否被挡住，未挡住时直接返回仿真坐标），红色积木叠上去后会遮住绿色积木朝上的一面，`locate` 只会返回 `visible` 为 `false`。因此 `stacked` 转而依据两条条件：一是红色积木中心处于叠放高度 `STACKED`（48 mm，即一块半积木的高度，代码中记作 0.048 m）上下 `LEVEL`（5 mm）的容差范围内；二是绿色积木定位不到，说明它已被盖住。这种判断带有推断成分，后文第三步和第五步各会遇到一个误判案例。

流程利用 `stacked` 检查“放到绿色积木上”这一阶段是否完成。实验 3 中，该阶段的完成条件只读夹爪观测，现在夹爪松开并抬起后会追加两次定位，再由完成条件据此判断：

```python
# 放下后重新定位，确认积木是否叠上
found["top"] = yield from look("red")
found["under"] = yield "locate", {"color": "green"}
```

```python
def placed(observation, result):
    achieved, basis = stacked(found["top"], found["under"])
    if achieved is not True:
        raise Retry(basis)
    return True
```

其中 `look("red")` 负责定位红色积木（视线被遮挡时先收回机械臂再看，细节留到第四步，此处可先视作一次 `locate`），`yield from` 会将 `look` 内部发出的调用接入当前阶段。叠放成功时绿色积木本就被红块盖住，如果下一行也用 `look("green")`，每次成功都会因看不见绿块而白白收回一次机械臂，因此这里直接调用 `locate`。一旦叠放未通过，`placed` 便抛出 `Retry` 并附带判断依据，表示该阶段失败、需要重做（重试机制留到第五步）。

同时，“抓起红色积木”阶段的完成条件和换方向分支也改读 `achieved`。流程中其余移动则改经辅助函数 `move` 发起，未到位时自动补发一次（详见第四步）。

**操作与结果**

为了在本步单独观察效果检查的作用（暂不启用第五步的阶段重试），下面三组操作中的运行命令均传入 `--retries 0`：流程一旦遇到 `Retry`，便直接以 `give_up` 结束并写明依据。先运行种子 51 并打印执行记录（节选第 5、8、9 次调用）：

```bash
python run.py 51 --retries 0
python ../harness/record.py out/seed-51/record.jsonl
```

```
done：各个阶段都已完成
……
  3.83 s  5  move_gripper(x=0.0998, y=0.1554, z=0.012, yaw=1.8282)
          返回 {"accepted": true, "finished": true, "reached": false, "position_error": 0.009, "achieved": false, "reason": "夹持点离目标 9.0 mm"}
          ……
  4.82 s  8  move_gripper(x=0.0998, y=0.1553, z=0.06, yaw=-2.8839)
          返回 {"accepted": true, "finished": true, "reached": false, "position_error": 0.0056, "achieved": false, "reason": "夹持点离目标 5.6 mm"}
          ……
  5.14 s  9  move_gripper(x=0.0998, y=0.1553, z=0.06, yaw=-2.8839)
          返回 {"accepted": true, "finished": true, "reached": true, "position_error": 0.0001, "achieved": true}
          ……
```

再运行种子 594，交由评分器判定并打印执行记录末尾的四次调用：

```bash
python run.py 594 --retries 0
python ../grader/stack.py out/seed-594
python ../harness/record.py out/seed-594/record.jsonl
```

```
give_up：放到绿色积木上：红色积木的中心高 0.016 米，不在叠放的高度 0.048 米上
失败：红色积木不在绿色积木上
……
  5.92 s  10  set_gripper(state=open)
          返回 {"accepted": true, "finished": true, "width": 0.0716, "achieved": true}
          ……
  6.46 s  11  move_gripper(x=0.1398, y=-0.1049, z=0.075)
          返回 {"accepted": true, "finished": true, "reached": true, "position_error": 0.0001, "achieved": true}
          ……
  6.46 s  12  locate(color=red)
          返回 {"accepted": true, "finished": true, "x": 0.1602, "y": -0.0917, "z": 0.0158, "yaw": -3.0112}
          ……
  6.46 s  13  locate(color=green)
          返回 {"accepted": true, "finished": true, "x": 0.1315, "y": -0.1203, "z": 0.0159, "yaw": -2.0571}
          ……
```

最后用 `count.py` 批量统计种子 0 到 99 共 100 个回合（运行约需两分钟）：

```bash
python count.py 0 100 --retries 0
```

```
种子 0 到 99，共 100 个回合
工具调用：1619 次，其中结束之前的确认发出 200 次；被门控拒绝：0 次
没有达到效果的调用：8 次
超时的调用：0 次，其中效果已经达到：0 次
定位红色积木时看不见：1 次
结束的原因和评分器的判定：done 而成功 100 个
重试过的种子：没有
评分器判为失败的种子：[]
```

**说明**

**单步效果与任务结果**

在种子 51 中，第 5 次调用是实验 3 里下降抓取未到位的那一步。现在返回结果同时标出了三个环节：请求已受理、动作已结束，但效果未达到（距目标 9.0 mm）。流程读到 `achieved` 为 `false` 后，随即抬起夹爪、重新定位并换方向再试。换方向后的第 8 次移动仍差 5.6 mm，实验 3 的流程忽略了这一偏差，本实验的 `move` 则在第 9 次调用中补发同一目标，使夹爪顺利到位（为何允许补发留到第四步分析）。

在种子 594 中，前 11 次调用里有 9 次带有 `verify`，`achieved` 全为 `true`，说明每个单步动作都达到了自身效果。但放置后新增的第 12、13 次定位显示，红块中心高 15.8 mm（`z = 0.0158`），仍停在桌垫表面，绿块依然可见。`stacked` 据此判定叠放失败，流程随即以 `give_up` 结束，不再像实验 3 那样误报 `done`，结论与评分器一致。这印证了 [4.1 节](../theory/chapter-04.md#sec-4-1)的观点：每步都达效并不代表任务完成，必须针对任务目标另行检查。

**批量统计与推断边界**

种子 0 到 99 全部以 `done` 结束且评分器判为成功，期间 8 次未达效调用（3 次下降抓取未到位、5 次移动偏差）均通过换方向或补发一次化解。扩大到种子 0 到 999 后，998 个回合以 `done` 结束且全部成功，其余 2 个（种子 594 和 968）以 `give_up` 结束，评分器也均判为失败。实验 3 中“以 `done` 结束却实际失败”的情况已经消除，代价是每个回合在放置阶段多出两次定位（统计中的“结束之前的确认”会再增加两次定位，属于第三步的机制）。

虽然这 1000 个回合里流程检查与评分器结论完全一致，但两者依据不同：评分器直接读取仿真中两块积木的真实位置，`stacked` 只能凭相机可见的红块高度和绿块遮挡来推断，换作其他布局便可能出现分歧。

## 第三步　结束前确认

**目的**：当决策方报告任务完成时，由循环按任务提供的条件独立确认一次，条件不成立则不予结束。

**原理**

第二步的叠放检查写在代码流程中，切换为大模型编排后便不再经过这段流程。大模型有时确实会主动复查（在实验 3 两遍各 50 个回合的批量测试中，每遍都有十几个回合它在放下积木后重新调用过 `locate`），但查不查、查什么以及查出问题后如何处理全由模型临场决定，合计 100 个回合中仍有 25 个在任务失败时由模型报告了完成。第 3 章 [3.4 节](../theory/chapter-03.md#sec-3-4)指出，大模型自称完成不能当作成功依据，第 1 章 [1.2 节](../theory/chapter-01.md#sec-1-2)也将检查任务是否完成列为 Harness 的核心职责。因此，无论决策方是谁，循环在结束前都应自行核实一次，这正是[图 1](#fig-1)下方高亮标出的“结束前确认”环节。

由于循环本身不了解具体任务内容，这项确认由任务侧写成函数传入循环。叠积木任务提供的确认函数是 `stack_flow.py` 中的 `confirm`：

```python
def confirm(call):
    """结束前确认，由循环调用。参数 call 由循环传入，用于发起工具调用。"""
    return stacked(call("locate", color="red"), call("locate", color="green"))
```

`confirm` 先定位两块积木，再交给 `stacked` 判断，与第二步放置阶段的完成条件共用同一套逻辑。获取观测时，`confirm` 不直接访问机械臂，而是通过循环传入的 `call` 函数发起工具调用。

相应地，`loop.py` 的 `run` 函数在处理 `decision["finish"]` 时增加了确认分支：

```python
if decision["finish"]:
    if decision["finish"] == "done" and confirm:
        refused = unconfirmed(confirm, len(steps) + 1, tools, observe, rules, record)
        if refused:   # 确认未通过：不结束，当作一次失败调用交回决策方
            steps.append(refused)
            failures += 1
            continue
    return finish(record, decision["finish"], decision["text"])
```

当决策方报告 `done` 且传入了 `confirm` 时，循环先调用 `unconfirmed`。确认通过后，循环照常结束。若未通过，循环并不退出，而是在 `steps` 中追加一条记录并进入下一轮（其中的 `failures` 计数与恢复上限有关，留到第五步说明）。如果决策方主动报告 `give_up`，则无需确认，循环直接结束。`unconfirmed` 的实现如下：

```python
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
```

`confirm` 内部发起的工具调用与常规调用走完全相同的通道：先过门控，执行后再做效果检查，最后写入执行记录。这类记录行会附带字段 `within: "confirm"`，打印时以 `confirm` 开头。确认本身的结论与依据则另记一行（类型为 `confirm`），打印时以“确认”开头。

确认未通过时，`unconfirmed` 将这次失败包装成一条常规的工具调用记录：调用名为 `finish`，结果中 `accepted` 为 `false`，`reason` 填入 `confirm` 给出的依据。换言之，循环拒绝受理这份“已完成”的报告。决策方在下一轮读到该结果时，处理方式与遇到门控拒绝完全一致，可以依据原因继续补救。当结论为无法判断（`None`）时，循环同样不予结束。

至此，系统中已经出现了三类不同的检查，表 3 总结了它们的职责边界（另见第 4 章 [4.1 节](../theory/chapter-04.md#sec-4-1)与[第 9 章](../theory/chapter-09.md)）。其中 `confirm` 与评分器检查的是同一任务目标，但前者身处 Harness 内部、只能依靠机器人自身的工具与观测决定循环是否结束，后者位于回合之外、读取仿真环境全部状态并给出最终成败判定，两者的结论有时会出现分歧。

表 3 本实验中的三类检查分工

| 检查 | 检查对象 | 运行位置 | 依据 | 作用 |
|---|---|---|---|---|
| 工具的 `verify` | 单次工具调用的效果 | Harness 循环内（每次调用后） | 动作前后的机器人观测 | 填写调用结果的 `achieved` 与 `reason` |
| 任务的 `stacked` / `confirm` | 任务或阶段目标是否达成 | Harness 流程或循环内（结束前） | 机器人通过工具获取的观测 | 决定阶段是否重做、循环能否以 `done` 结束 |
| 评分器（grader） | 回合最终是否成功 | 回合结束后的外部评估脚本 | 仿真环境的真实状态 | 给出客观的成败统计，不参与执行控制 |

**操作与结果**

本步沿用实验 3 第四步的重放模式，直接按预录的决策序列重跑仿真，不向大模型发起真实请求。这样做既无需配置大模型密钥，也能避开模型输出波动，稳定复现三种典型情形。下面依次重放三份执行记录：实验 3 留下的 `../03/recorded/seed-2-again.jsonl` 用于观察确认环节如何拦下错误的完成报告，本实验的 `recorded/seed-16.jsonl` 用于观察模型被拒后如何重新补救，`recorded/seed-3.jsonl` 则用于观察确认机制的局限。

先用本实验的 `run.py` 重放 `seed-2-again.jsonl`（红色积木掉在桌垫上、模型仍报告完成的回合），并打印最后一个决定之后的执行记录。`run.py <种子> replay` 默认读取本目录的 `recorded/seed-<种子>.jsonl`，重放其他目录的记录时用 `--record` 指定路径（该回合中两块积木碰撞翻倒，朝向 `yaw` 在不同平台上存在细微浮点差异，以省略号略去）：

```bash
python run.py 2 replay --record ../03/recorded/seed-2-again.jsonl
python ../harness/record.py out/replay-seed-2/record.jsonl
```

```
error：做决定时出错：记录已到末尾，没有后续决策
……
  8.75 s  决定  红色积木已成功抓取并放到绿色积木上方，机械臂已收回。  用时 1.55 s
  8.75 s  confirm  locate(color=red)
          返回 {"accepted": true, "finished": true, "x": 0.1778, "y": 0.0138, "z": 0.0159, "yaw": ……}
          ……
  8.75 s  confirm  locate(color=green)
          返回 {"accepted": true, "finished": true, "x": 0.1676, "y": 0.0732, "z": 0.0159, "yaw": ……}
          ……
  8.75 s  确认  不成立  红色积木的中心高 0.016 米，不在叠放的高度 0.048 米上
  8.75 s  结束  error  做决定时出错：记录已到末尾，没有后续决策
```

再重放用本实验循环录制的 `recorded/seed-16.jsonl`，运行评分器、打印两次报告完成前后的关键记录（确认内部的两次 `locate` 与上组格式相同，以省略号略去），并渲染动画：

```bash
python run.py 16 replay
python ../grader/stack.py out/replay-seed-16
python ../harness/record.py out/replay-seed-16/record.jsonl
python ../tools/replay.py out/replay-seed-16/record.jsonl
```

```
done：已把红色积木放到绿色积木上。
成功：红色积木稳定地放在绿色积木上
……
  7.09 s  决定  已把红色积木放到绿色积木上面并收回机械臂  用时 1.41 s
          ……
  7.09 s  确认  不成立  红色积木的中心高 0.016 米，不在叠放的高度 0.048 米上
  7.09 s  决定  红色积木不在绿色上面，需要重新确认红色积木的位置。  用时 1.72 s
  7.09 s  12  locate(color=red)
          ……
 13.08 s  决定  已把红色积木放到绿色积木上。  用时 1.03 s
          ……
 13.08 s  确认  成立  红色积木的中心高 0.048 米，绿色积木被它盖住了
 13.08 s  结束  done  已把红色积木放到绿色积木上。
out/replay-seed-16/replay.gif
```

最后重放 `recorded/seed-3.jsonl` 并交由评分器判定：

```bash
python run.py 3 replay
python ../grader/stack.py out/replay-seed-3
```

```
done：红色积木已成功叠放在绿色积木上方，机械臂已收回。
失败：红色积木不在绿色积木上
```

手头有大模型密钥的读者，也可以按实验 3 第四步的方法配置好 `.env` 后在线运行 `python run.py 16 model`，再用评分器判定 `out/model-seed-16`。由于大模型每次回复可能存在波动，在线运行得到的执行记录不会与上文完全一致。

图 3 展示了种子 16 的重放动画：机械臂首次收回后，又重新伸出再次抓取并完成了叠放。

<p align="center"><img src="./figs/experiment-04/seed-16.gif" alt="种子 16 结束前确认拦截误报后大模型重新抓放成功" width="360" style="width:360px"></p>

图 3 由大模型编排的种子 16 回合（按 `recorded/seed-16.jsonl` 重放，两倍速播放）。首次放下后模型报告完成，但未通过结束前确认，随后重新抓取并成功叠放。

为观察批量效果，我们用本实验的循环在实验 3 的同一组 50 个种子上又让大模型运行了两遍，模型（`glm-5.3-flash`）与参数配置均与实验 3 批量测试保持一致（测试日期为 2026 年 11 月 27 日）。表 4 汇总了两个实验的对比结果，每格中斜杠前后依次为第一遍和第二遍的数据。

表 4 大模型编排在 50 个种子上运行两遍的结果对比（`glm-5.3-flash`，第一遍 / 第二遍）

| 统计项 | 实验 3 的循环 | 本实验的循环 |
|---|---|---|
| 评分器判为成功的回合 | 37 / 38 | 44 / 45 |
| 以 `done` 结束但评分器判为失败 | 13 / 12 | 3 / 2 |
| 以 `budget` 结束的回合 | 0 / 0 | 2 / 2 |
| 以 `give_up` 结束的回合 | 0 / 0 | 1 / 1 |
| 报告完成但未通过确认的回合 | 无确认环节 | 9 / 7 |
| 其中重新尝试后最终成功 | — | 6 / 3 |
| 单回合轮数中位数 | 13 / 13 | 13 / 13 |
| 向大模型发出的总请求数 | 693 / 717 | 884 / 888 |

**说明**

**三组重放对照**

- **拦截误报（种子 2）**：重放实验 3 中掉回桌垫却报告完成的回合时，`confirm` 查出红块仍在桌垫高度（`z = 0.0159`）且绿块可见，当即拦下 `done`。由于旧记录到此便无后续决策，重放决策函数 `by_record`（见 `decide.py`）抛出异常并结束。
- **拦截后补救（种子 16）**：模型在第 10 次调用收回机械臂后首次报告完成，但未通过确认。循环随即把这次拒绝包装成一条未受理调用写入 `steps`（占用编号 11，后续调用因此从 12 开始）。下一轮用户消息中出现 `11. finish {"outcome": "done"} → {"accepted": false, "reason": "红色积木的中心高 0.016 米，不在叠放的高度 0.048 米上"}`，模型据此重新定位并二次抓放，再次报告完成时通过确认并经评分器判为成功。
- **确认的局限（种子 3）**：确认顺利通过，评分器却判为失败。查看记录末尾的 `blocks` 可算出，红块压在绿块边缘，水平偏差达 18 mm，超过了评分器 10 mm 的上限。由于红块高度达标且挡住了相机视线里的绿块，`stacked` 仍误判为叠上。换言之，`confirm` 能拦下掉回桌垫的失败，难以识别放偏但未滑落的情况。

**批量测试的表现**

对照表 4，两遍合计 100 个回合中，成功回合从 75 个升至 89 个，以 `done` 结束却实际失败的回合从 25 个降至 5 个。共有 16 个回合在首次报告完成时被拦下，模型在下一轮全部主动重新定位了红色积木，无一例原地重复报告完成。这 16 个回合里，有 9 个经重新抓放后成功；其余 7 个中，4 个以 `budget` 结束（1 个耗尽 60 轮预算，3 个触发第五步的连续失败上限），1 个主动放弃，2 个再次放偏并通过了 `confirm`，却被评分器判为失败。全部 5 个以 `done` 结束却失败的回合都属于放偏，中心水平偏差介于 11 mm 到 18 mm 之间。另外 2 个以 `give_up` 结束的回合里，积木都被推出了桌垫，模型判断无法完成便主动放弃并说明了缘由（实验 3 中没有回合放弃）。

**对照时的注意事项**

解读表 4 须留意两点。第一，大模型输出仍有波动（两遍测试间有 7 个种子只在一遍里失败），但两遍自身仅差 1 个成功，远小于两个实验之间相差的 7 个。第二，本实验同时引入了 `achieved`、系统消息说明与结束前确认，这组对比反映的是整体提升，无法单独拆出每项改动的贡献。与此同时，总请求数增加了约四分之一，主要花在首次未放上后的重新抓放上。

## 第四步　时限与未知结果

**目的**：避免动作调用无限期等待，并在超时或结果未知时先取得新观测，再决定后续操作。

**原理**

**动作时限与超时重发**

[4.3 节](../theory/chapter-04.md#sec-4-3)要求为每次调用设定时限，避免系统无限期等待，通常按动作预计耗时加上一定余量来确定。这一机制落在[图 1](#fig-1)的“门控与执行”环节（执行时限）。这台机械臂的时限配置在 `robots/gripper/tools.py` 中，每个动作工具对应一个以秒为单位的数值：

```python
LIMITS = {"move_gripper": 8.0, "set_gripper": 2.0, "rest": 4.0}   # 各动作工具的时限（秒），按仿真时间计算
```

这三个数值参考了第二步 1000 个回合中各工具的实际耗时：夹爪开合每次 0.60 秒，收回机械臂 1.75 秒，移动耗时则随路程在 0.26 秒至 5.05 秒之间变化。这三项默认时限均在最长耗时之上留足了余量，因此在 1000 个回合中没有出现一次超时。

超时中止由上一级目录 `robots/gripper/__init__.py` 中的底层动作函数（`move_gripper`、`set_gripper` 和 `rest`）负责。工具函数调用时传入对应时限，动作函数每推进一个仿真时间步便检查一次时间：一旦超过时限，就令五个关节停在当前位置，待机械臂停稳后抛出超时异常（此时夹爪控制指令保持不变，已夹住的积木不会松落）。随后，包装函数 `limited` 捕获该异常，在结果中将 `finished` 记为 `false` 并写入超时原因：

```python
def limited(function):
    """为工具函数包装超时处理：动作超时后机械臂已停稳，此处将结果记为未执行结束。"""
    def within(**arguments):
        try:
            return function(**arguments)
        except TimedOut as stopped:
            return {"finished": False, "reason": str(stopped)}
    return within
```

在调用方（编排循环）与执行方（机器人）之间，一旦对方卡死或失联往往无法自行通知，因此第 6 章 [6.4 节](../theory/chapter-06.md#sec-6-4)提出一条原则：哪一方在等待对方响应，就应由哪一方设定并监控时限。照此原则，理想情况下应由等待工具返回的循环负责超时控制。但在本实验中，由于只有机器人侧清楚各动作的合理耗时，时限数值由机器人提供。同时，仿真环境按时间步同步推进，循环调用工具函数后只能阻塞等待返回、无法从外部强行中断，因此超时检测也暂放在动作函数内部。

[4.3 节](../theory/chapter-04.md#sec-4-3)同时指出，超时并不等同于失败：到达时限时，机器人可能已经做完动作，也可能仍停在半路。由于这台机械臂在超时后会立即停稳，循环随后照常调用 `verify` 检查效果。如果结果中 `finished` 为 `false` 而 `achieved` 为 `true`，正说明动作实际已达预期效果，只是未能在时限内报告结束。

因为机器人的动作执行两次与执行一次的效果往往不同，[4.3 节](../theory/chapter-04.md#sec-4-3)强调结果未知时必须先查询状态或重新观测，不能盲目重发相同调用。循环因此不会替决策方重发超时调用，而是将超时结果照常传回，由决策方结合下一轮开头的新观测自行判断。在代码流程中，除下降抓取外，其余移动均通过 `stack_flow.py` 中的 `move` 发起：

```python
def move(**target):
    """移动夹爪并返回调用结果。被受理但未达效果时补发一次，两次均未到位则抛出 Retry。"""
    result = yield "move_gripper", target
    if result["accepted"] and not result["achieved"]:   # 目标为绝对坐标，补发一次不会产生副作用
        result = yield "move_gripper", target
        if not result["achieved"]:
            raise Retry(f"移动了两次都没有到达，{result['reason']}")
    return result
```

`move` 只依据 `achieved` 判断，不看 `finished`：超时但已经到位的移动会直接进入下一步。只要未到位，无论是否超时，流程都会补发一次。这里之所以允许重发，基于两个前提：其一，`achieved` 来自事后观测，流程已确认夹爪确实尚未到位；其二，`move_gripper` 接收的是绝对坐标目标，夹爪从半路出发再执行一次，终点仍是同一位置。对于“向前移动一段距离”“播报一段语音”这类不满足后一条的动作，盲目重发会导致多走一段或重复播报，不能照搬这种做法。至于下降抓取的那次移动，因未到位时需要换方向，故不经过 `move`（见实验 3 第二步）。

**遮挡与未知结果**

除超时外，观测缺失同样会导致结果无法确认。[4.3 节](../theory/chapter-04.md#sec-4-3)将这类既无法判为成功、也无法判为失败的情形统称为**未知**（unknown）。`verify` 无法判断时返回 `None`，调用结果中的 `achieved` 便为空值（`null`），`verify` 自身报错时循环也按未知处理。这台机械臂的两个 `verify` 读取的是夹爪自身的位置和宽度，每次都能读到，因此不会返回 `None`。本实验中的未知结果出现在任务检查环节：夹爪松开并抬起后，机械臂有时正好挡在相机与红色积木之间，导致 `locate` 返回 `visible` 为 `false`，`stacked` 无从判断叠放成败。遇到这种情况，既不能草率认定成功，也不能盲目重新放置。流程中的 `look` 会先收回机械臂移开遮挡，再重新定位一次：

```python
def look(color):
    """定位指定颜色的积木；若相机被遮挡，先收回机械臂再重新定位。"""
    block = yield "locate", {"color": color}
    if "x" not in block:
        yield "rest", {}
        block = yield "locate", {"color": color}
    return block
```

**操作与结果**

`run.py` 的选项 `--move-limit 3` 可将 `move_gripper` 的时限从默认的 8 秒收紧至 3 秒，便于观察超时行为。先在 3 秒时限下运行种子 11 并打印执行记录（节选第 8、9 次调用）：

```bash
python run.py 11 --move-limit 3
python ../harness/record.py out/seed-11/record.jsonl
```

```
done：各个阶段都已完成
……
  5.08 s  决定  放到绿色积木上
  8.34 s  8  move_gripper(x=0.1571, y=-0.0952, z=0.06)
          返回 {"accepted": true, "finished": false, "reason": "超过了 3 秒的时限，机械臂停在了当时的位置", "achieved": true}
          观测 {"gripper_position": [0.157, -0.095, 0.0598], "gripper_width": 0.0321}
          ……
  8.73 s  9  move_gripper(x=0.1571, y=-0.0952, z=0.046)
          返回 {"accepted": true, "finished": true, "reached": true, "position_error": 0.0001, "achieved": true}
          ……
```

再在同样 3 秒时限下运行种子 602 并打印第 8、9 次调用：

```bash
python run.py 602 --move-limit 3
python ../harness/record.py out/seed-602/record.jsonl
```

```
done：各个阶段都已完成
……
  8.41 s  8  move_gripper(x=0.0673, y=-0.1742, z=0.06)
          返回 {"accepted": true, "finished": false, "reason": "超过了 3 秒的时限，机械臂停在了当时的位置；夹持点离目标 101.3 mm", "achieved": false}
          观测 {"gripper_position": [0.1464, -0.1109, 0.0598], "gripper_width": 0.0321}
          ……
  9.71 s  9  move_gripper(x=0.0673, y=-0.1742, z=0.06)
          返回 {"accepted": true, "finished": true, "reached": true, "position_error": 0.0001, "achieved": true}
          ……
```

接着用 `count.py` 批量统计种子 0 到 99 在 3 秒时限下的表现（运行约需两分钟，下文节选超时与成败行）：

```bash
python count.py 0 100 --move-limit 3
```

```
种子 0 到 99，共 100 个回合
……
超时的调用：14 次，其中效果已经达到：5 次
……
结束的原因和评分器的判定：done 而成功 100 个
……
```

最后按默认时限运行种子 0，观察机械臂挡住相机视线引发的未知结果及处理过程（节选第 12 至 15 次调用）：

```bash
python run.py 0
python ../harness/record.py out/seed-0/record.jsonl
```

```
done：各个阶段都已完成
……
  8.31 s  12  locate(color=red)
          返回 {"accepted": true, "finished": true, "visible": false}
          ……
 10.06 s  13  rest()
          返回 {"accepted": true, "finished": true}
          ……
 10.06 s  14  locate(color=red)
          返回 {"accepted": true, "finished": true, "x": 0.1769, "y": 0.0316, "z": 0.0477, "yaw": 2.9366}
          ……
 10.06 s  15  locate(color=green)
          返回 {"accepted": true, "finished": true, "visible": false}
          ……
```

**说明**

**超时后分辨是否到位**

种子 11 的第 8 次调用自 5.08 秒开始、8.34 秒返回，结果中 `finished` 为 `false`，但 `achieved` 为 `true`。`move_gripper` 抵达目标后还会等待 0.25 秒让机械臂停稳，3 秒时限恰好落在停稳期间，此时夹爪距目标已不足 2 mm。由于 `move` 只看 `achieved`，流程在第 9 次调用直接下降放置。

种子 602 的同一步移动则停在半路，`finished` 与 `achieved` 同为 `false`，`reason` 写明了超时原因与 101.3 mm 的剩余距离。此时的观测显示夹爪宽度仍为 32.1 mm，积木没有脱落。流程随后在第 9 次调用补发同一目标，夹爪从停靠点出发顺利到位。可见，两者的 `finished` 都是 `false`，唯有结合事后观测得到的 `achieved`，才能分辨动作已经到位还是停在半途。

在 3 秒时限下，种子 0 到 99 的 14 次超时里有 5 次实际已到位。将范围扩大到种子 0 到 999 后，共触发 223 次移动超时（急停后均未松落积木），其中 59 次已经到位、164 次停在半途并在补发一次后到位，1000 个回合全部成功。

**设定时限的权衡**

上述超时源于人为收紧时限，动作本身并未故障。图 4 汇总了默认时限下 1000 个回合中全部 6112 次移动的耗时分布：绝大多数移动不到 2 秒，长距离搬运需要 3 至 5 秒，最长为 5.05 秒。将时限压至 3 秒会频频打断正常的远距离移动，而默认 8 秒落在全部数据右侧。时限定得过紧会打断正常动作，定得过松又会在机械臂真正卡死时拖延发现时机。

<p align="center"><img src="./figs/experiment-04/move-times.svg" alt="1000 个回合中单次移动耗时分布与两种时限对比" width="645" style="width:645px"></p>

图 4 单次移动耗时分布与两种时限对比（取自种子 0 到 999 默认时限下的 6112 次移动）。纵轴采用对数刻度，以便同时看清上千次固定路程的升降与数十次长距离移动。高亮柱子对应默认时限下耗时超过 3 秒的 230 次移动（实际开启 `--move-limit 3` 时因步长边界与停稳判定略有差异，触发超时为上文的 223 次）。

**遮挡时的先观测再判断**

种子 0 展示了未知结果的处理。第 12 次调用时，刚抬升至 75 mm 的机械臂正好挡在相机与红色积木之间，`locate` 返回 `visible` 为 `false`。流程并未贸然重试，而是在第 13 次调用先用 `rest()` 收回机械臂，随后在第 14、15 次调用重新定位，确认红块高度达标（`z = 0.0477`）且绿块已被盖住。在 1000 个回合中，放置后遮挡红块的情况共出现 14 次，收回机械臂后均成功定位。至于 `achieved`，1000 个回合中未出现过空值。

## 第五步　恢复与放弃

**目的**：检查发现失败后，在限定次数内尝试恢复，超出上限或无法恢复时及时停止并说明原因。

**原理**

第 4 章 [4.4 节](../theory/chapter-04.md#sec-4-4)的表 4.1 按代价从小到大列出了多种失败处理方法。前面几步已经陆续用到了其中几种做法：`look` 在遮挡时收回机械臂并重新定位（回到已知状态并重新观测），`move` 在移动未到位时原地补发（重试），下降抓取未到位时换一个朝向再试（更换做法）。本步进一步补上两项机制：阶段失败后的整体重做，以及两层恢复上限与放弃逻辑（表 4.1 中的“降低目标”和“求助”在本实验中暂不使用）。

**阶段重试与放弃**

[4.4 节](../theory/chapter-04.md#sec-4-4)指出，恢复必须从失败后的当前状态出发，第一步就是重新观测。当“放到绿色积木上”这一阶段失败时，红色积木已经离开夹爪，究竟落在了哪里、绿色积木是否已被碰偏，都必须重新定位才能得知。因此，流程应当退回首个阶段重新定位两块积木，再依次抓放，而不能停在原地直接重复放置。`decide.py` 中的 `by_code` 为此增加了两个参数和 `Retry` 捕获分支：

```python
def by_code(stages, retries=0, restart=0):
```

```python
except Retry as reason:   # 当前阶段未完成
    if left == 0:
        used = f"，已经重试 {retries} 次" if retries else ""
        return {"text": f"{name}：{reason}{used}", "call": None, "finish": "give_up"}
    left -= 1
    waiting, calls = iter(stages[restart:]), None
```

其中 `retries` 是允许重试的最大次数，`left` 记录剩余次数。在本实验的流程中，三处会抛出 `Retry`：`move` 补发一次仍未到位、“抓起红色积木”的完成条件 `picked` 发现抓空，以及“放到绿色积木上”的完成条件 `placed` 发现未叠上。每当这些地方抛出 `Retry`，`by_code` 便消耗一次额度并跳回索引为 `restart` 的阶段重新开始（索引从 0 起算，默认 `restart=0` 即从“定位”重启）。当剩余次数归零时，`by_code` 直接以 `give_up` 结束，并在原因中写明失败阶段、判断依据和已重试次数。`run.py` 默认将 `retries` 设为 2（[4.4 节](../theory/chapter-04.md#sec-4-4)以单步最多重试两次为例，此处限制的是整个回合内阶段重做的总次数）。

**循环的连续失败上限**

`retries` 只属于代码流程自身的限制，换用大模型决策时并不经过 `by_code`。为了落实 [4.4 节](../theory/chapter-04.md#sec-4-4)“恢复次数须由 Harness 统一限制”的要求，循环层另设了一道对所有决策方都生效的止损上限，统计调用连续失败的次数（即[图 1](#fig-1)左下角高亮标出的“连续失败止损”环节）。`loop.py` 的 `run` 函数在开头、每轮预算检查处以及每次调用结束后各增加了一处逻辑：

```python
failures = 0   # 连续失败的调用数
```

```python
if failures >= max_failures:
    return finish(record, "budget", f"连续 {max_failures} 次调用失败")
```

```python
failures = failures + 1 if failed(result) else 0
```

一次调用的结果是否计作失败，由 `failed` 函数综合三项字段判定：

```python
def failed(result):
    """判断一次调用是否失败：未被受理或未达效果均算失败；工具无 verify 时，看动作是否执行结束。"""
    if not result["accepted"]:
        return True
    if "achieved" in result:
        return result["achieved"] is False   # None 是未知，不算失败
    return not result["finished"]
```

可以看到，超时但实际已达效果（`achieved` 为 `True`）的调用不计作失败，结果未知（`achieved` 为 `None`）同样不计作失败。只要出现一次未失败的调用，连续失败计数就会清零。`max_failures` 默认为 3，一旦连续三次调用失败，循环立即以 `budget` 结束。第三步中被拒绝的 `finish` 同样计入失败，因此若决策方连续三次误报完成且未通过确认，循环也会触发上限停机，不会陷入死循环。虽然表 4.1 将恢复次数用尽归入“放弃”，但执行记录中的结束原因严格按终止来源区分：由流程主动放弃记为 `give_up`，由循环上限强行中止记为 `budget`。图 5 将本步的三层失败恢复与止损上限，连同第四步的未知结果处理汇总到一起，便于对照各层代码分工。

<p align="center"><img src="./figs/experiment-04/recovery-layers.svg" alt="本实验的三层失败恢复与未知结果处理架构" width="860" style="width:860px"></p>

图 5 本实验的三层失败恢复架构与未知结果处理。上方从左到右依次呈现动作级、阶段级与循环级的恢复范围和止损上限，下方补充遮挡等未知情形的先观测路径。

**操作与结果**

本步通过三组对照实验分别验证循环止损上限、阶段重试上限以及恢复前重新定位的必要性。

第一组加上对照选项 `--resend`（令流程在下降抓取未到位时不换方向，改为原样重发），在种子 608 上观察循环的连续失败上限（节选最后三次调用）：

```bash
python run.py 608 --resend
python ../harness/record.py out/seed-608/record.jsonl
```

```
budget：连续 3 次调用失败
……
  3.32 s  5  move_gripper(x=0.1427, y=0.1246, z=0.012, yaw=-1.5229)
          返回 {"accepted": true, "finished": true, "reached": false, "position_error": 0.0096, "achieved": false, "reason": "夹持点离目标 9.6 mm"}
          ……
  3.71 s  6  move_gripper(x=0.1427, y=0.1246, z=0.012, yaw=-1.5229)
          返回 {"accepted": true, "finished": true, "reached": false, "position_error": 0.0096, "achieved": false, "reason": "夹持点离目标 9.5 mm"}
          ……
  4.11 s  7  move_gripper(x=0.1427, y=0.1246, z=0.012, yaw=-1.5229)
          返回 {"accepted": true, "finished": true, "reached": false, "position_error": 0.0095, "achieved": false, "reason": "夹持点离目标 9.5 mm"}
          ……
```

第二组在种子 594 上依次测试阶段重试上限为 1 和默认值 2，对后者运行评分器并渲染动画：

```bash
python run.py 594 --retries 1
python run.py 594
python ../grader/stack.py out/seed-594
python ../tools/replay.py out/seed-594/record.jsonl
```

```
give_up：放到绿色积木上：红色积木的中心高 0.016 米，不在叠放的高度 0.048 米上，已经重试 1 次
done：各个阶段都已完成
成功：红色积木稳定地放在绿色积木上
out/seed-594/replay.gif
```

第三组传入 `--restart 1` 跳过恢复时的重新定位，令流程直接从索引为 1 的“抓起红色积木”阶段重启。先在种子 968 上运行并打印第 32 次调用：

```bash
python run.py 968 --restart 1
python ../harness/record.py out/seed-968/record.jsonl
```

```
give_up：抓起红色积木：闭合以后夹爪的宽度是 24.8 mm，两指之间没有夹着物体，已经重试 2 次
……
 17.73 s  32  set_gripper(state=close)
          返回 {"accepted": true, "finished": true, "width": 0.0248, "achieved": false, "reason": "闭合以后夹爪的宽度是 24.8 mm，两指之间没有夹着物体"}
          ……
```

再以同样选项运行种子 594 并交由评分器判定：

```bash
python run.py 594 --restart 1
python ../grader/stack.py out/seed-594
```

```
done：各个阶段都已完成
失败：红色积木不在绿色积木上
```

图 6 展示了第二组中种子 594 在默认重试上限下的重放动画。

<p align="center"><img src="./figs/experiment-04/seed-594.gif" alt="种子 594 经历两次阶段重试后第三次叠放成功" width="360" style="width:360px"></p>

图 6 种子 594 在默认重试上限（2 次）下的执行过程（两倍速播放）。红色积木历经三次抓放，在第三次成功叠到绿色积木上。

**说明**

**原样重发与连续失败止损**

在种子 608 中，夹爪第 5 次调用下降抓取时距目标差 9.6 mm，原样重发两次后仍卡在同一位置。连续三次失败后，循环以 `budget` 停机，此时夹爪尚未闭合，积木仍留在原处。默认流程在首次未到位时会换方向再试并顺利成功，这印证了表 4.1 的原则：同类动作连续失败不应原样重试，而应更换做法。把 `--resend` 扩大到种子 0 到 999 后，15 个下降未到位的回合里有 14 个连发三次仍未到位，唯一种子 811 在第三次把绿块硬推开才勉强到位，后续依然没能放上。

**阶段重试与现场状态**

在 `--retries 1` 下，种子 594 重新定位并抓放一次后，红色积木依然落回桌垫，流程随即以 `give_up` 结束，并在原因中写明阶段名、依据与已重试次数。改用默认上限 2 后，流程在第三次尝试时成功叠上。从图 6 可以看出第二次失败的原因：红块首次落下后紧挨着绿块，第二次抓取时夹指又把绿块推偏。相比之下，种子 968 只需重试一次即可放上。恢复能否成功、需要几次，取决于失败后留下的现场状态，并不存在适用于所有场景的固定上限。

**跳过重新定位的后果**

传入 `--restart 1` 后，流程重试时沿用回合开头测得的旧坐标，两个种子出现了不同的问题：

- **种子 968（抓空）**：红块早已离开原位，夹爪在空位下降闭合，第 32 次调用测得宽度仅 24.8 mm、`achieved` 为 `false`（即第 4 章 [4.1 节](../theory/chapter-04.md#sec-4-1)图 4.1 右侧的抓空情形），耗尽重试次数后以 `give_up` 结束。
- **种子 594（放偏漏检）**：流程因下降未到位，在换方向前顺带重定位了红块并顺利抓起，但放置时仍沿用开头的绿块旧坐标。结果红块斜压在绿块边缘，水平偏移达 13 mm。由于红块高度达标且遮住了绿块，`stacked` 再次误判为成功，流程以 `done` 结束，而评分器按 10 mm 上限判为失败。

**默认配置的批量结果**

默认配置下，种子 0 到 99 无需重试（统计与第二步一致，不再重复运行）。扩大到种子 0 到 999 后，全部 1000 个回合均以 `done` 结束并成功：仅种子 594 与 968 触发了重试，在 macOS 上分别消耗 50 次和 36 次调用，其余回合多为 16 次（由于夹指推开积木后的物理演化对浮点细微差异敏感，在 Linux 上对应为 51 次和 34 次，两个回合同样成功）。代码默认流程遇阻时会换方向，从未触发循环层的连续失败上限。换用大模型编排后，这道兜底上限在第三步的两遍测试中拦下了 3 个回合（例如模型连续三次把目标设在机械臂不可达的位置）。

## 换一台机器人

循环中的 `verified`、`failed` 与 `unconfirmed`，以及 `by_code` 中的阶段重试机制，均不绑定特定机械臂。换一台机器人时，机器人侧只需补充两项配置：为动作工具提供各自的 `verify` 函数，并设定各自的动作时限。`stacked` 和 `confirm` 与叠积木任务绑定，更换任务时需相应重写。

读者可能已经注意到，本实验用到了不少针对当前机械臂与积木标定的数值（例如 2 mm 到位容差、28 mm 夹持宽度、48 mm 叠放高度以及 8 秒移动时限）。这些数值并非写死在 Harness 里的通用规则，而是隔离在机器人侧或任务侧的具体实现中：到位精度与动作时限随机器人本体标定，夹持与叠放判定则随物体和任务变化。遇到尺寸不一的物体或更复杂的任务时，只需将 `verify` 替换为力矩、触觉等传感器判断，将 `confirm` 替换为多视角视觉或视觉语言模型检查（见第 4 章 [4.2 节](../theory/chapter-04.md#sec-4-2)），循环层的效果检查、结束前确认与连续失败止损逻辑本身无需改动。

此外，实际接入不同机器人时还应留意表 5 列出的五种情况。

表 5 换一台机器人时需要留意的五种情况

| 情况 | 例子 | 处理方式 |
|---|---|---|
| 工具在请求被受理时即刻返回 | 部分机器人播放动作或语音的接口，指令入队后便返回 | 工具函数将 `finished` 设为 `false`，动作是否结束需另行查询（查询工具留到实验 6） |
| 接口未报错，但请求可能未被受理 | 优先级较低的指令被底层静默丢弃，接口不作提示（见第 4 章 [4.1 节](../theory/chapter-04.md#sec-4-1)） | 不能仅凭接口无报错就将 `accepted` 记为 `true`，工具函数需再查询一次状态确认 |
| 机器人自身观测无法判断效果 | 部分人形机器人仅开放动作与语音接口，读不到相机图像与关节读数。踢出的球是否进入目标区需靠外部相机确认（见 [4.2 节](../theory/chapter-04.md#sec-4-2)） | `verify` 返回 `None`，或接入外部传感器观测 |
| 同一动作执行两次与一次效果不同 | 向前移动一段距离、播报一段语音 | 结果未知时严禁盲目重发。本实验的 `move` 目标为绝对位置，才允许确认未到位后补发，不可照搬到相对动作上 |
| 停止本身需要专门的动作 | 双足机器人电机一旦卸力，机身便会失去支撑摔倒（见 [4.4 节](../theory/chapter-04.md#sec-4-4)） | 放弃时除记录原因外，还须执行该机器人规定的安全停止动作并确认其完成（停止工具留到实验 6） |

## 练习

1. 将 `stack_flow.py` 中的 `LEVEL` 从 `0.005` 收紧至 `0.00035`（判定叠放高度时仅允许 0.35 mm 偏差），运行 `python count.py 0 100`，观察有多少个回合触发了重试，评分器判为失败的有几个。我们在种子 0 到 999 上测得的结果为：126 个回合以 `give_up` 结束，而评分器全部判为成功。打印其中一个回合的执行记录，分析流程为何放弃，以及检查阈值定得过严会带来什么代价。完成后将 `LEVEL` 改回原值。
2. 在 `stack_flow.py` 的 `place` 函数中，紧接 `green = found["green"]` 下方加入以下三行，使流程在放置前重新定位绿色积木并在定位成功时采用新坐标：

   ```text
   fresh = yield "locate", {"color": "green"}
   if "x" in fresh:
       green = fresh
   ```

   运行 `python run.py 594`，再运行 `python ../harness/record.py out/seed-594/record.jsonl` 查看该回合消耗了多少次调用（含末尾两次 `confirm` 调用），并与第五步中重试两次才成功的结果对比。我们在种子 0 到 999 上测得的结果为：1000 个回合全部成功且无一例重试，代价是每个回合多出一次定位。结合这一数据，讨论“放置前主动重定位”与“失败后再重试”各自在什么场景下更划算。完成后删去这三行。
3. 依次运行 `python count.py 0 100 --move-limit 4`，再将时限分别换成 `5` 和 `6` 各跑一遍，记录超时次数。我们在种子 0 到 999 上测得的超时次数依次为 51 次、1 次和 0 次。对照图 4 的耗时分布，说明将时限定在什么范围较为合适。
4. 有密钥的读者可运行 `python run.py 594 model`，观察大模型报告完成时结束前确认是否通过、未通过后模型如何应对，以及循环最终以什么原因结束。

## 小结

本实验为 Harness 补齐了监控与恢复机制，涵盖单步效果检查、结束前确认、时限与未知结果处理以及有上限的恢复四个部分。

- **单步效果检查**：门控填写 `accepted`，循环与工具填写 `finished`，工具附带的 `verify` 依据动作后观测填写 `achieved`。请求被受理后，`finished` 与 `achieved` 彼此独立：动作可以正常结束却未到位，也可以超时停机却已到位。
- **任务结果检查与结束前确认**：每步都达效不代表任务完成。任务侧的 `stacked` 与 `confirm` 分别用于代码流程的阶段检查和循环结束前的核实。在大模型两遍共 100 个回合的测试中，这套机制将误报 `done` 从 25 个降至 5 个，成功回合从 75 个升至 89 个。
- **时限与未知结果**：动作工具按耗时余量设定时限，超时后立即停稳。遇到超时或遮挡导致的未知结果时，循环不替决策方盲目重发，而是先获取新观测再决定下一步（`move` 仅因目标是绝对坐标，才在确认未到位后补发一次）。
- **有上限的恢复与检查边界**：流程层支持退回定位的阶段重做（默认上限 2 次，耗尽记为 `give_up`），循环层设有面向所有决策方的连续失败止损（默认上限 3 次，触发记为 `budget`），代码编排的 1000 个回合由此全部成功。同时，`stacked` 只能依靠相机可见信息推断，遇到红块放偏十余毫米仍遮住绿块时会误判。内部检查决定何时停止执行，最终成败仍须由回合外的评分器判定。

## 下一个实验

加上恢复机制后，种子 594 虽然最终成功，却历经三次抓放、耗费了 50 次调用。究其原因，第二次放置失败与第一次如出一辙：绿色积木坐标是在重试开头测得的，随后抓取红块时夹指再次碰动了绿块，放置时流程却仍沿用碰动前的旧坐标。目前，定位结果只存放在流程的一个普通变量里，既未记录测得时间，也未追踪之后是否有动作可能使其失效。下一个实验（[实验 5 记忆](./experiment-05.md)）将把这类环境事实记为带来源与时间戳的状态条目，并规定哪些动作会让对应条目失效、需要重测，从而在使用旧信息前及时重新观测。
