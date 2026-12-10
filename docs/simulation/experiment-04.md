# 实验 4　监控与恢复

对应[第 4 章 监控与恢复](../theory/chapter-04.md) · 不需要显卡 · 第二步用到大模型，无密钥时可按预录记录离线重放

实验 3 里，机械臂在代码编排中下降抓取时推偏了绿色积木，在大模型编排中未先抬高便斜向移动时也撞偏了绿色积木。这两类失败里，每次工具调用都正常返回，代码和大模型最后也都报告了 `done`，但两块积木其实没有叠好。在物理世界里，动作执行结束并不代表达到目的，因此 Harness 需要引入**监控**（monitoring，见[第 4 章](../theory/chapter-04.md)），在执行前、执行中和执行后核查过程与结果。查出问题后，系统还要在同一次任务内重新观测、重试或更换做法，并在达到上限时及时停止，这就是**恢复**（recovery）。

<p align="center"><img src="./figs/experiment-04/opening-recovery.gif" alt="种子 968 误报完成与重试救回对照" width="860" style="width:860px"></p>

图 1 同一布局（种子 968）上实验 3 与实验 4 流程的对照，按两倍速播放并在第 11 次调用抬起结束时（6.30 s）定格。虚线框标出第 2 次调用定位到的绿色积木位置。左栏沿用实验 3 的流程，程序不检查积木状态，直接让机械臂收回并报告 `done`，最终被评分器判为失败。右栏改用实验 4 的流程，程序查出红色积木中心高 16 mm，远低于叠放高度 48 mm，随即重新定位并控制机械臂再次抓放，最终把红色积木叠在绿色积木上并通过评分器检验。

本实验在系统里的位置见图 2。图里标为“已装好”的模块来自前三个实验，本实验在 Harness 内新增“监控与恢复”，补上单步效果检查、结束前确认、执行时限和有上限的恢复。

<p align="center"><img src="./figs/experiment-04/map-exp04.svg" alt="实验 4 新增部分在系统中的位置" width="860" style="width:860px"></p>

图 2 实验 4 新增部分在系统中的位置。

## 实验目标

1. 区分调用是否受理、动作是否结束以及是否达到效果三个环节，为工具调用补上单步效果检查，并在放下积木后核实叠放结果。
2. 在循环结束前加入独立确认，拦下误报的完成请求，并看清只靠机器人观测做确认的局限。
3. 为动作调用设定执行时限，在超时后依据观测区分已到位和停在半路，并处理相机被遮挡而无法判断结果的情况。
4. 建立从局部调整、阶段重做到连续失败止损的分层恢复机制，验证重试上限、止损上限以及恢复前重新定位的作用。

## 准备

沿用[实验总览](./index.md)配好的环境，在 `experiments` 目录下激活虚拟环境并进入实验 4 的目录：

```bash
source .venv/bin/activate
cd 04
```

后面的命令都在这个目录下执行。目录里包含以下文件与子目录：

```text
loop.py          编排循环代码，属于 Harness，新增效果检查、结束前确认与连续失败止损
decide.py        三种决策方式的实现（代码、大模型与记录重放），属于 Harness，支持阶段重试
stack_flow.py    叠积木流程、叠放判断与结束前确认函数
run.py           运行单个回合的脚本
count.py         用多个种子批量运行 run.py 与评分器
recorded/        预录的大模型编排执行记录，第二步使用
```

向大模型发请求的 `chat.py` 未作改动，`run.py` 直接调用上一级 [`harness/chat.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/harness/chat.py)。夹爪机械臂的五个工具、参数范围和两条前提条件仍沿用上一级 [`robots/gripper/tools.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/robots/gripper/tools.py)，本实验开始启用其中的效果检查与执行时限。

## 第一步　检查单步效果和叠放结果

Harness ▸ 监控与恢复 ▸ 单步效果与叠放检查（[4.1](../theory/chapter-04.md#sec-4-1)–[4.2 节](../theory/chapter-04.md#sec-4-2)）

**目的**：分清调用受理、动作结束和达到效果三个环节，补齐单步效果与叠放检查，避免代码流程在积木落空时误报完成。

**看到问题**

实验 3 的种子 594 里，12 次调用全返回了 `accepted: true` 和 `finished: true`，每次移动返回了 `reached: true`，闭合后的夹爪宽度也正常（32.9 mm）。但第 5 次下降抓取红色积木时，张开的活动夹指已经把绿色积木推开了 17 mm，机械臂随后仍按旧坐标松手，红色积木便滑落到了桌垫上（图 3）。

<p align="center"><img src="./figs/experiment-04/seed-594-push.svg" alt="种子 594 推开绿色积木与松手落空的瞬间" width="860" style="width:860px"></p>

图 3 种子 594 失败的两个瞬间（实验 3 流程）。左栏第 5 次下降时，活动夹指推开绿色积木 17 mm，但工具返回仍显示正常。右栏第 11 次抬起后，红色积木落在桌垫上，循环仍以 `done` 结束。

> **运行前想一想**：如果循环在每次调用后都按夹爪读数检查“单步动作是否达到效果”，能单靠这一项发现红色积木没有叠上吗？

**补上机制**

[4.1 节](../theory/chapter-04.md#sec-4-1)把一次工具调用拆成三个独立环节（表 1）。门控放行只说明调用被受理，工具返回只说明动作已结束，至于动作有没有达到预期效果，还要看动作后的实际观测。

表 1 工具调用的三个环节与字段

| 字段 | 含义 | 来源 |
|---|---|---|
| `accepted` | 是否受理 | 入口门控（实验 2） |
| `finished` | 是否结束 | 循环与工具（实验 3） |
| `achieved` | 是否达到效果 | 本实验新增，由循环调用 `verify` 并依据动作后观测判定 |

具体怎么判断一步动作是否到位因机器人而异，因此检查函数 `verify` 由机器人侧挂在 [`harness/tool.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/harness/tool.py) 新增的 `Tool.verify` 字段上，返回结论和文字依据，其中结论为 `True`（达到效果）、`False`（未达到）或 `None`（无法判断，报错时也按 `None` 处理）。Harness 的循环则负责在动作结束后统一取观测、调用 `verify`，并将结果写回 `achieved` 与 `reason`。与 `move_gripper` 内部自报的 `reached` 不同，`achieved` 统一由循环事后核验。此后代码流程改读 `achieved`，[`04/decide.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/04/decide.py) 的系统提示也补了一句说明，告知大模型 `achieved` 为 `false` 表示动作已执行但未达到预期效果。

下面是 [`04/loop.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/04/loop.py) 在取得动作后观测 `after` 之后调用的 `verified` 函数，它会跳过未受理的调用和没有 `verify` 的工具（如 `locate`）：

```python
def verified(tools, call, result, before, after):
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

在机器人侧，[`robots/gripper/tools.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/robots/gripper/tools.py) 为 `move_gripper` 和 `set_gripper` 实现了效果检查（表 2）。其中 `move_gripper` 对应的检查函数是 `arrived`，按距离容差 `REACHED`（2 mm）判断夹持点是否到位：

```python
def arrived(arguments, result, before, after):
    """move_gripper 的效果：动作后的观测中，夹持点到达目标位置。"""
    error = math.dist(after["gripper_position"], [arguments["x"], arguments["y"], arguments["z"]])
    return error <= REACHED, f"夹持点离目标 {error * 1000:.1f} mm"
```

表 2 `move_gripper` 与 `set_gripper` 的效果标准（取自 `after` 观测）

| 工具 | 达到效果的条件 | 判断依据 |
|---|---|---|
| `move_gripper` | 夹持点到位 | 距目标 ≤ `REACHED`（2 mm） |
| `set_gripper("close")` | 两指夹住物体 | 宽度 > `HELD`（28 mm） |
| `set_gripper("open")` | 夹爪已张开 | 宽度 > `CLOSED`（50 mm） |

`set_gripper` 对应的检查函数是 `gripped`。闭合时用 `HELD`（28 mm）区分约 25 mm 的空合拢与约 33 mm 的夹住积木。张开时沿用实验 2 的闭合分界 `CLOSED`（50 mm），宽度超过该值即视为已经张开。

单步 `verify` 只检查夹爪状态，无法得知积木最终落在何处，因此还需要用 `locate` 查看积木位置。程序在运行中拿不到积木的真实坐标，只能根据相机拍到的画面来推断：积木边长 32 mm，叠放后上方红色积木的中心高应为 32 + 16 = 48 mm（即代码里的 `STACKED`，容差 `LEVEL` 为 5 mm），而且从桌垫斜前方的相机看过去，下方绿色积木会被红色积木盖住而不可见。仿真里 `locate` 靠相机射线判断遮挡，未挡住时直接取仿真坐标（真机上须靠图像识别）。因此 [`04/stack_flow.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/04/stack_flow.py) 在松手抬起后追加两次定位，将结果存入阶段间共享字典 `found` 的 `"top"` 和 `"under"`，再交给 `stacked` 与 `placed` 核实：

```python
def stacked(red, green):
    if "x" not in red:
        return None, "相机看不见红色积木，可能被机械臂挡住了，判断不了它有没有放上"
    if abs(red["z"] - STACKED) > LEVEL:
        return False, f"红色积木的中心高 {red['z']:.3f} 米，不在叠放的高度 {STACKED:.3f} 米上"
    if "x" in green:
        return False, "红色积木在叠放的高度上，可是绿色积木还看得见，没有被它盖住"
    return True, f"红色积木的中心高 {red['z']:.3f} 米，绿色积木被它盖住了"
```

```python
def placed(observation, result):
    achieved, basis = stacked(found["top"], found["under"])
    if achieved is not True:
        raise Retry(basis)
    return True
```

只要 `stacked` 返回的结论不是 `True`，`placed` 就抛出 [`04/decide.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/04/decide.py) 定义的 `Retry` 异常，交给代码决策函数决定重试还是放弃。本步先用 `--retries 0` 关掉重试，让程序在查出未叠上时直接放弃，重试机制留到第四步展开。

**再运行**

先关掉重试跑种子 594 并查记录（节选第 5、10、12、13 次调用与结束行）：

```bash
python run.py 594 --retries 0
python ../harness/record.py out/seed-594/record.jsonl
```

```
give_up：放到绿色积木上：红色积木的中心高 0.016 米，不在叠放的高度 0.048 米上
……
  2.42 s  5  move_gripper(x=0.1903, y=-0.0536, z=0.012, yaw=-2.7887)
          返回 {"accepted": true, "finished": true, "reached": true, ……"achieved": true}
……
  5.92 s  10  set_gripper(state=open)
          返回 {"accepted": true, "finished": true, "width": 0.0716, "achieved": true}
  6.46 s  12  locate(color=red)
          返回 {"accepted": true, "finished": true, "x": 0.1602, "y": -0.0917, "z": 0.0158, ……}
  6.46 s  13  locate(color=green)
          返回 {"accepted": true, "finished": true, "x": 0.1315, "y": -0.1203, "z": 0.0159, ……}
  6.46 s  结束  give_up  放到绿色积木上：红色积木的中心高 0.016 米，不在叠放的高度 0.048 米上
```

上面跑种子 594 时，每步动作都正常到位，只验证了叠放检查。为了看到单步 `verify` 返回 `false` 并记录原因的效果，下面同样关掉重试，换回实验 3 里夹爪下降受阻的种子 51（节选第 5、8、9 次调用和结束行）：

```bash
python run.py 51 --retries 0
python ../harness/record.py out/seed-51/record.jsonl
```

```
done：各个阶段都已完成
……
  3.83 s  5  move_gripper(x=0.0998, y=0.1554, z=0.012, yaw=1.8282)
          返回 {……"reached": false, "position_error": 0.009, "achieved": false, ……}
……
  4.82 s  8  move_gripper(x=0.0998, y=0.1553, z=0.06, yaw=-2.8839)
          返回 {……"position_error": 0.0056, "achieved": false, "reason": "夹持点离目标 5.6 mm"}
  5.14 s  9  move_gripper(x=0.0998, y=0.1553, z=0.06, yaw=-2.8839)
          返回 {……"reached": true, "position_error": 0.0001, "achieved": true}
……
 …… 结束  done  各个阶段都已完成
```

从种子 594 的记录可以看出，前 11 次调用里 9 次带 `verify` 的动作 `achieved` 全为 `true`，单步检查查不出积木落空。真正查出问题的是第 12、13 次定位，结果测出红色积木中心高 15.8 mm 且绿色积木依然可见，`stacked` 判定未叠上，循环随即以 `give_up` 退出。在种子 51 里，第 5 次下降返回 `achieved: false`（距目标差 9.0 mm），机械臂随即换方向脱困。第 8 次换向移动距目标差 5.6 mm，程序用相同参数再调用一次，第 9 次移动才到位（这一做法留到第三步展开）。把测试扩到 0–999 共 1000 个回合，998 个以 `done` 结束且全部通过评分，仅种子 594 和 968 以 `give_up` 退出，不再出现误报完成（详表见[数据附录](./experiment-04-results.md)）。

## 第二步　结束前独立确认

Harness ▸ 监控与恢复 ▸ 结束前独立确认（[4.2 节](../theory/chapter-04.md#sec-4-2)）

**目的**：让循环在接受完成报告前按任务条件独立核实，拦下大模型误报完成，并看清只靠机器人观测做确认为什么仍会漏判。

**看到问题**

第一步的叠放检查写在代码流程里，切到大模型编排后就不会经过这套检查。在实验 3 的 100 个归档测试回合里（50 个种子各跑两遍），大模型把 25 个失败回合全部报成了 `done`。

> **运行前想一想**：如果循环在结束前自行核实，发现没叠上就驳回完成请求，大模型下一轮会原地重复报完成、直接放弃，还是重新定位补救？

**补上机制**

要让代码和大模型都经过结束前确认，这一环节必须放在通用的编排循环里。但循环本身并不知道具体任务怎样算完成，因此由任务侧提供一个确认函数 `confirm`，循环只在收到 `done` 报告时调用它（报告 `give_up` 时直接退出）。如果确认未通过或无法判断（`None`），循环就不结束，而是把驳回结果和原因当作一条未受理的调用放回执行历史，交回代码或大模型继续处理。

任务侧在 [`04/stack_flow.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/04/stack_flow.py) 里提供 `confirm`，通过循环传入的 `call` 发起两次定位并复用 `stacked`：

```python
def confirm(call):
    """结束前确认，由循环调用。参数 call 由循环传入，用于发起工具调用。"""
    return stacked(call("locate", color="red"), call("locate", color="green"))
```

[`04/loop.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/04/loop.py) 在收到 `finish` 时增加确认分支，由 `unconfirmed` 负责核实：

```python
if decision["finish"]:
    if decision["finish"] == "done" and confirm:
        refused = unconfirmed(confirm, len(steps) + 1, tools, observe, rules, record)
        if refused:   # 确认未通过：不结束，当作一次失败调用交回代码或大模型
            steps.append(refused)
            failures += 1
            continue
    return finish(record, decision["finish"], decision["text"])
```

```python
def unconfirmed(confirm, number, tools, observe, rules, record):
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

`confirm` 内部通过 `call` 发出的工具调用同样经过门控与 `verify`，并在执行记录中标明 `within: "confirm"` 以便区分来源。上面代码里的 `failures += 1` 用来累计连续失败次数，留到第四步展开。

到这里，连同实验 1 的独立评分器，整个实验里一共有三类不同粒度的检查（表 3）。前两类属于智能体内部的监控，在运行过程中生效，只能依靠机器人自己的观测。独立评分器位于智能体之外，只在回合结束后读取仿真真实状态，用来给出最终评判。

表 3 三类检查的分工

| 检查 | 对象 | 位置 | 依据 |
|---|---|---|---|
| `verify` | 单次动作 | 智能体内部（每次调用后） | 动作前后夹爪观测 |
| `stacked` / `confirm` | 阶段或任务 | 智能体内部（阶段或循环结束前） | 机器人工具观测 |
| 评分器（grader） | 回合是否成功 | 智能体之外（回合结束后） | 仿真真实状态 |

**再运行与看清边界**

`replay` 模式默认读取本目录的 `recorded/seed-<种子>.jsonl`，只重放大模型的决定，仿真和结束前确认都在本机实时运行。如果已按实验 3 配好 `../.env` 密钥，也可以把命令里的 `replay` 换成 `model` 实时调用大模型。种子 16 里大模型首次报告完成时积木并未叠好，下面先重放这份记录（[`recorded/seed-16.jsonl`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/04/recorded/seed-16.jsonl)），再运行评分器并查看记录：

```bash
python run.py 16 replay
python ../grader/stack.py out/replay-seed-16
python ../harness/record.py out/replay-seed-16/record.jsonl
```

```
done：已把红色积木放到绿色积木上。
成功：红色积木稳定地放在绿色积木上
……
  7.09 s  决定  已把红色积木放到绿色积木上面并收回机械臂  用时 1.41 s
  7.09 s  确认  不成立  红色积木的中心高 0.016 米，不在叠放的高度 0.048 米上
  7.09 s  决定  红色积木不在绿色上面，需要重新确认红色积木的位置。  用时 1.72 s
  7.09 s  12  locate(color=red)
……
 13.08 s  决定  已把红色积木放到绿色积木上。  用时 1.03 s
 13.08 s  确认  成立  红色积木的中心高 0.048 米，绿色积木被它盖住了
 13.08 s  结束  done  已把红色积木放到绿色积木上。
```

第 10 次调用收回机械臂后，大模型首次报告完成，在 7.09 s 被确认驳回，这条驳回作为编号 11 记入执行历史。大模型读到原因后，从第 12 次调用起重新定位两块积木，并控制机械臂再次抓放，在 13.08 s 通过确认，最终被评分器判为成功（图 4）。

<p align="center"><img src="./figs/experiment-04/seed-16-confirm.gif" alt="种子 16 结束前确认拦下误报后重新抓放" width="640" style="width:640px"></p>

图 4 种子 16 预录重放（两倍速，7.09 s 与 13.08 s 两次确认处定格）。首次误报被驳回后，大模型重新定位并控制机械臂再次抓放，第二次通过确认并经评分器判为成功。

不过，内部确认只能依赖机器人自己的相机观测，有时会和读取真实坐标的外部评分器得出相反结论。在种子 3 里，大模型松开夹爪后没有先抬起，而是直接调用了 `rest()`，收回的夹指把红色积木刮偏，使其一边压在绿色积木边缘，另一边搭在旁边的蓝色积木上（图 5 左栏）。此时红色积木中心高 47.7 mm，落在 48 ± 5 mm 的容差内。仿真里的 `locate` 要求积木顶面过半未被遮挡才算看得见，而从图 5 右栏的俯视可以看到，绿色积木大半顶面已被红色积木压住，因此 `locate` 返回绿色积木不可见，`confirm` 判定成立，循环随即以 `done` 退出。实际上，两块积木的中心水平偏差已经达到 18.0 mm，超过评分器 10 mm 的上限而被判失败。要查出这类放偏，系统需要记住绿色积木在被遮挡前的坐标，用来和红色积木当前的位置比对水平偏差，这留到实验 5 通过记忆机制解决。

<p align="center"><img src="./figs/experiment-04/confirm-boundary.svg" alt="种子 3 结束前确认漏判放偏的双视角对比" width="860" style="width:860px"></p>

图 5 种子 3 结束画面（10.33 s）双视角。左栏近景斜视显示红色积木中心高 47.7 mm，右栏俯视标出被压住大半顶面的绿色积木轮廓、10 mm 容差圆以及 18.0 mm 水平偏差。

在实验 3 同一批 50 个种子上用 `glm-5.3-flash` 连跑两遍（共 100 个回合），两遍的成功数分别从 37、38 个升至 44、45 个，误报完成分别从 13、12 个降至 3、2 个。被驳回的 16 个回合里，大模型随后都主动重新定位了积木。这一提升由 `achieved`、系统提示和结束前确认共同带来，代价是向大模型发起的总请求数增加约四分之一（详表与旧记录拦截见[数据附录](./experiment-04-results.md)）。

<details>
<summary><strong>对照案例</strong>：重放种子 3，验证内部确认通过但评分器判失败</summary>

重放图 5 对应的 [`recorded/seed-3.jsonl`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/04/recorded/seed-3.jsonl) 并交独立评分器判定：

```bash
python run.py 3 replay
python ../grader/stack.py out/replay-seed-3
```

```
done：红色积木已成功叠放在绿色积木上方，机械臂已收回。
失败：红色积木不在绿色积木上
```

循环内的 `confirm` 因高度达标且绿色积木不可见而判定成立，循环随即以 `done` 退出，但外部评分器读取真实坐标发现水平偏差达 18.0 mm，最终判为失败。

</details>

## 第三步　执行时限与未知结果

Harness ▸ 监控与恢复 ▸ 执行时限与未知结果（[4.3 节](../theory/chapter-04.md#sec-4-3)）

**目的**：给动作调用设执行时限以防无限期等待，超时后依据观测区分已到位和停在半路，并处理相机被遮挡而无法判断结果的情况。

**看到问题与补上时限**

前两步只在动作结束后检查效果，但如果机械臂卡在半路或迟迟无法到达目标，调用一直不返回，循环就会无限期等下去。因此需要按预计耗时留出余量，为动作调用设定执行时限（[4.3 节](../theory/chapter-04.md#sec-4-3)）。[`robots/gripper/tools.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/robots/gripper/tools.py) 为三个执行动作的工具设了时限，并用 `limited` 捕获超时异常，将 `finished` 标为 `False`：

```python
LIMITS = {"move_gripper": 8.0, "set_gripper": 2.0, "rest": 4.0}   # 各动作工具的时限（秒），按仿真时间计算
# ……
def limited(function):
    """为工具函数包装超时处理：动作超时后机械臂已停稳，此处将结果记为未执行结束。"""
    def within(**arguments):
        try:
            return function(**arguments)
        except TimedOut as stopped:
            return {"finished": False, "reason": str(stopped)}
    return within
```

上面代码里捕获的 `TimedOut` 异常由机器人底层抛出。理想情况下，调用时限应由外部编排循环来计时，但在本实验的仿真里，循环调用工具后必须等函数返回才能继续，无法中途打断，因此暂由机器人底层按仿真步计时。超时后，底层会锁住五个关节，额外等 0.25 s 让机械臂停稳再抛出异常，期间夹爪保持原状，不会把夹着的积木松掉（真机急停时往往还会有惯性滑行，不会像仿真这样迅速刹停）。

**调短时限，观察两种超时**

为了触发超时，下面用 `--move-limit 3` 把移动时限从默认 8 秒调短到 3 秒，依次运行搬运距离较长的种子 11 和种子 602，查看第 8、9 次调用：

```bash
python run.py 11 --move-limit 3
python ../harness/record.py out/seed-11/record.jsonl
```

```
done：各个阶段都已完成
……
  5.08 s  决定  放到绿色积木上
  8.34 s  8  move_gripper(x=0.1571, y=-0.0952, z=0.06)
          返回 {"accepted": true, "finished": false, "reason": "超过了 3 秒的时限……", "achieved": true}
          观测 {"gripper_position": [0.157, -0.095, 0.0598], "gripper_width": 0.0321}
  8.73 s  9  move_gripper(x=0.1571, y=-0.0952, z=0.046)
          返回 {"accepted": true, "finished": true, "reached": true, ……"achieved": true}
```

```bash
python run.py 602 --move-limit 3
python ../harness/record.py out/seed-602/record.jsonl
```

```
done：各个阶段都已完成
……
  5.16 s  决定  放到绿色积木上
  8.41 s  8  move_gripper(x=0.0673, y=-0.1742, z=0.06)
          返回 {……"finished": false, "reason": "超过了 3 秒的时限……101.3 mm", "achieved": false}
          观测 {"gripper_position": [0.1464, -0.1109, 0.0598], "gripper_width": 0.0321}
  9.71 s  9  move_gripper(x=0.0673, y=-0.1742, z=0.06)
          返回 {"accepted": true, "finished": true, "reached": true, ……"achieved": true}
```

> **对照输出想一想**：两段记录第 8 次调用都耗时约 3.25 s（3 s 加 0.25 s 停稳），也都返回 `finished: false`，为什么种子 11 第 9 次直接下降放积木，种子 602 却用相同参数再调用了一次移动？

**超时后的判断与重试条件**

答案在 `achieved` 和实测画面里（图 6）。`move_gripper` 到达目标后会再等 0.25 s 停稳。在默认时限下，种子 11 这趟移动总耗时 3.10 s，3 秒时限恰好落在等待停稳的这 0.25 s 里，此时夹持点距目标仅 0.3 mm，因此循环调用 `verify` 后写入 `achieved: true`。在默认时限下，种子 602 这趟移动总耗时 4.30 s。设成 3 秒时限后，机械臂停在半路，距目标还差 101.3 mm（夹爪宽度仍为 32.1 mm，红色积木没有滑落），`achieved` 为 `false`。可见只看 `finished: false` 分不清这两种情况，必须靠事后观测确认。

<p align="center"><img src="./figs/experiment-04/timeout-compare.svg" alt="同为超时：停在半路与已经到位" width="860" style="width:860px"></p>

图 6 3 秒时限下第 8 次调用超时停稳瞬间。左栏种子 602 中机械臂停在半路，距目标差 101 mm。右栏种子 11 中机械臂在等待停稳时超时，误差仅 0.3 mm。

遇到超时后，循环不会自行盲目重试，而是把带有 `achieved` 的结果交回代码或大模型，由它们决定下一步。[`04/stack_flow.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/04/stack_flow.py) 中除下降抓取外，其余移动都经 `move` 发起：

```python
def move(**target):
    """移动夹爪并返回调用结果。被受理但未达效果时再调用一次，两次均未到位则抛出 Retry。"""
    result = yield "move_gripper", target
    if result["accepted"] and not result["achieved"]:   # 目标为绝对坐标，再调用一次不会产生副作用
        result = yield "move_gripper", target
        if not result["achieved"]:
            raise Retry(f"移动了两次都没有到达，{result['reason']}")
    return result
```

`move` 只看 `achieved`。种子 11 里夹爪已经到位，机械臂直接下降；种子 602 里夹爪尚未到位，程序便用相同参数再调用一次移动（第一步里种子 51 的第 9 次移动同理）。之所以能这样重试，一是因为事后观测已确认未到位，二是因为目标用的是绝对坐标，再调用一次终点不变。如果是向前走一步、按一次按钮或播报一段语音这类重复执行会叠加效果的动作，就不能照搬这种做法。

图 7 汇总了 1000 个回合里全部 6112 次移动的耗时分布。短距离移动多在 1 秒内完成，远距离移动集中在 3 到 5 秒（最长 5.05 s），其中种子 11（3.10 s）落在 3.0–3.25 s 的等待停稳区间，种子 602（4.30 s）则还在移动途中。默认时限下超过 3 秒的共有 230 次。把时限调短到 `--move-limit 3` 后，因仿真步长与停稳边界略有差异，实测触发了 223 次超时，其中 59 次已经到位，164 次重试一次后到位，1000 个回合全部通过（详表见[数据附录](./experiment-04-results.md)）。时限过短会打断正常的远距离移动，过长又会拖慢发现卡死的时机，因此 `move_gripper` 的默认时限取了 8 秒。

<p align="center"><img src="./figs/experiment-04/move-times.svg" alt="单次移动耗时分布与两种时限" width="860" style="width:860px"></p>

图 7 默认时限下 1000 回合 6112 次移动耗时（两栏均为线性纵轴）。右栏放大超过 2.5 s 的尾部，标出等待停稳的 0.25 s 区间与种子 11、602 样本。

**遮挡与未知结果**

除了超时，观测缺失也会造成**未知**（unknown）结果。遇到未知结果时，系统既不能当作成功放行，也不该急着把整段动作当作失败重做，而要先补齐观测再判断。具体来说，`verify` 无法判断或执行报错时会返回 `None`。在叠积木任务里，松手抬起后机械臂有时恰好挡住相机，此时 `locate` 只返回 `{"visible": False}`（不含 `"x"`）。为此，[`04/stack_flow.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/04/stack_flow.py) 的 `look` 函数在定位不到时先调用 `rest()` 收回机械臂，移开遮挡后再重新定位：

```python
def look(color):
    """定位指定颜色的积木；若相机被遮挡，先收回机械臂再重新定位。"""
    block = yield "locate", {"color": color}
    if "x" not in block:
        yield "rest", {}
        block = yield "locate", {"color": color}
    return block
```

要看到 `look` 实际发挥作用，可以找一个松手抬起后机械臂恰好挡住相机的布局。种子 0 就会遇到这种情况，按默认时限运行并查看第 12 到 15 次调用：

```bash
python run.py 0
python ../harness/record.py out/seed-0/record.jsonl
```

```
done：各个阶段都已完成
……
  8.31 s  12  locate(color=red)
          返回 {"accepted": true, "finished": true, "visible": false}
 10.06 s  13  rest()
          返回 {"accepted": true, "finished": true}
 10.06 s  14  locate(color=red)
          返回 {"accepted": true, "finished": true, "x": 0.1769, "y": 0.0316, "z": 0.0477, ……}
 10.06 s  15  locate(color=green)
          返回 {"accepted": true, "finished": true, "visible": false}
```

第 12 次定位被机械臂挡住后，`look` 先用 `rest()` 移开遮挡，随后的第 14、15 次定位测得红色积木处于叠放高度且绿色积木被盖住，从而确认叠放成功。

## 第四步　有上限的恢复和及时止损

Harness ▸ 监控与恢复 ▸ 分层恢复与两道上限（[4.4 节](../theory/chapter-04.md#sec-4-4)）

**目的**：为代码流程加上有上限的阶段重做，为通用循环加上连续失败止损，并验证恢复前为什么要先重新定位。

**看到问题**

遇到超时再调用一次、下降受阻换方向这类局部调整，解决不了红色积木落到桌垫上的问题，必须退回前面的阶段重做。同类调用反复失败时，系统还需要一道统一上限，防止无休止地重复尝试（[4.4 节](../theory/chapter-04.md#sec-4-4)）。

> **运行前想一想**：放置失败后，如果跳过定位，直接从“抓起红色积木”重新开始，机械臂按最初的旧坐标去抓去放会怎样？

**补上机制**

本步在代码流程和通用循环里各设了一道上限。这两道上限防的是两种不同的反复失败，互相替代不了。在种子 594 里，每一步移动和抓放本身都能成功，只有最后才查出没叠上，连续失败计数随时会清零，光靠循环的连续失败上限拦不住反复重做。反过来，如果某个单步调用反复卡住，流程还没走到阶段末尾就会一直停在原地，而且换成大模型编排后代码流程的阶段上限并不生效，因此又离不开循环的连续失败上限。

第一道是阶段重试上限，写在 [`04/decide.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/04/decide.py) 的 `by_code` 中，专门管理代码流程。如果 `move` 两次未到位、夹爪抓空或放置未叠上并抛出 `Retry`，代码就按 `restart`（默认 0，即回到定位阶段）退回重做并扣减剩余次数 `left`，次数耗尽后主动报告 `give_up`（`waiting` 用来依次推进剩余阶段）：

```python
def by_code(stages, retries=0, restart=0):
    # ……（初始化 waiting、left = retries，内层 decide 的 try 循环按阶段推进，name 为当前阶段名）
            except Retry as reason:   # 当前阶段未完成
                if left == 0:
                    used = f"，已经重试 {retries} 次" if retries else ""
                    return {"text": f"{name}：{reason}{used}", "call": None, "finish": "give_up"}
                left -= 1
                waiting, calls = iter(stages[restart:]), None
```

`retries` 只管理代码流程的固定阶段重做。大模型编排没有预定义阶段，每轮都由模型自主决定下一步，需要靠循环层的通用上限来兜底。第二道上限写在 [`04/loop.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/04/loop.py) 里，即对代码和大模型都生效的连续失败上限 `max_failures`（默认 3），由 `failed` 判定单次调用是否失败：

```python
if failures >= max_failures:
    return finish(record, "budget", f"连续 {max_failures} 次调用失败")
# ……（执行调用、检查效果并记录）
failures = failures + 1 if failed(result) else 0
# ……（循环外辅助函数）
def failed(result):
    """判断一次调用是否失败：未被受理或未达效果均算失败；工具无 verify 时，看动作是否执行结束。"""
    if not result["accepted"]:
        return True
    if "achieved" in result:
        return result["achieved"] is False   # None 是未知，不算失败
    return not result["finished"]
```

被门控拒绝、单步动作未达到效果、没有 `verify` 的工具超时，以及被结束前确认驳回的 `finish`，都会计入连续失败次数。只要中间有一次没有失败，计数就会清零。至于超时但已经达到效果，或者结果为 `None`（未知），都不计为失败。阶段重试耗尽时，流程会主动报告 `give_up`。触及连续失败上限时，循环会和用完轮次、时间预算一样，把结束原因记为 `budget` 并退出。

**再运行与重定位对照**

在种子 594 上对比 `--retries 1` 与默认上限 2，并对默认结果评分：

```bash
python run.py 594 --retries 1
python run.py 594
python ../grader/stack.py out/seed-594
```

```
give_up：放到绿色积木上：红色积木的中心高 0.016 米，不在叠放的高度 0.048 米上，已经重试 1 次
done：各个阶段都已完成
成功：红色积木稳定地放在绿色积木上
```

上面验证了阶段重试上限，下面用种子 51 触发循环层的连续失败止损。加上 `--resend` 后，机械臂下降受阻时不换方向，而是用相同参数反复调用，连续失败三次就会触发止损（可用 `python ../harness/record.py out/seed-51/record.jsonl` 查看第 5–7 次调用，误差依次为 9.0、8.0、7.0 mm）：

```bash
python run.py 51 --resend
```

```
budget：连续 3 次调用失败
```

种子 594 首次没有叠上后，两块积木紧挨在一起，第二次抓取时又碰偏了绿色积木，因此重试 1 次仍会放弃，第三次尝试才叠好（共 50 次工具调用）。图 8 上半部分画出这个回合的时间轴，下半部分按代价从低到高串起本章的四级恢复，底栏补充了结果未知时的处理方式。在种子 51 上加上 `--resend` 后，机械臂连续卡住三次并触发 `budget`，说明连续失败时应当更换做法或及时停止。默认配置下 0–999 共 1000 个回合全部通过，只有种子 594 和 968 触发了阶段重试（跨平台差异见[数据附录](./experiment-04-results.md)）。

<p align="center"><img src="./figs/experiment-04/recovery-staircase.svg" alt="种子 594 的时间轴与四级恢复" width="860" style="width:860px"></p>

图 8 种子 594 默认恢复的时间轴（上）与四级真实案例阶梯（下），底栏补充结果未知时的处理。

回到开篇图 1 的种子 968，对比跳过重新定位（`--restart 1`）与默认重新定位（图 9）。跳过重新定位后，机械臂沿用最初测得的旧坐标，第 32 次调用闭合夹爪时直接抓空（宽度 24.8 mm < 28 mm，`achieved: false`），而此时红色积木其实在 88 mm 之外。最终重试耗尽，流程以 `give_up` 退出。默认配置则会先重新定位两块积木，第二次尝试就把红色积木叠在了绿色积木上，说明恢复前必须重新观测当前状态。

<p align="center"><img src="./figs/experiment-04/seed-968-restart.svg" alt="种子 968 跳过重定位与默认重定位" width="860" style="width:860px"></p>

图 9 与图 1 同机位、同布局（种子 968）对照。左栏未重新定位，夹爪在空位抓空。右栏默认重新定位后，机械臂在回合结束时（17.37 s）叠放成功。

<details>
<summary><strong>改一个条件</strong>：在种子 968 上用 <code>--restart 1</code> 跳过重新定位，核对抓空记录</summary>

先跑默认恢复，再只改重启阶段为 1 并查看第 32 次抓空记录（会覆写 `out/seed-968`）：

```bash
python run.py 968
python run.py 968 --restart 1
python ../harness/record.py out/seed-968/record.jsonl
```

```
done：各个阶段都已完成
give_up：抓起红色积木：闭合以后夹爪的宽度是 24.8 mm，两指之间没有夹着物体，已经重试 2 次
……
 17.73 s  32  set_gripper(state=close)
          返回 {……"width": 0.0248, "achieved": false, "reason": "闭合以后夹爪的宽度是 24.8 mm……"}
……
```

默认恢复经一次重新定位后叠放成功（共 36 次工具调用），跳过重新定位则在空位闭合抓空并耗尽重试。另一个碰偏布局种子 594 跳过重新定位还会导致放偏 13.4 mm 却漏检，详见[实验 4 数据附录](./experiment-04-results.md)。

</details>

对比实验 3 章末，本实验 [`04/run.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/04/run.py) 的核心入口新增了阶段重试参数与结束前确认回调（循环层的 `max_failures=3` 沿用 `loop.py` 默认参数）：

```python
decide = by_code(stack_flow.stages(args.resend), args.retries, args.restart)
# ……
end = run(stack.INSTRUCTION, gripper.tools(robot), decide, robot.observe, robot.now, record,
          rules=gripper.rules(robot), max_turns=args.max_turns, confirm=stack_flow.confirm)
```

## 换一台机器人

循环层的 `verified`、`failed`、`unconfirmed` 以及 `by_code` 的阶段重试机制不绑定这台机械臂，表 4 列出了三方分工。本实验里 2 mm 到位容差、28 mm 夹持宽度、48 mm 叠放高度和 8 秒时限都隔离在机器人侧或任务侧，换硬件或物体时只需调整这些阈值与检查函数，循环代码本身不用改。在这个仿真里，放弃任务时直接退出循环即可，但双足机器人等真机卸力后会摔倒，放弃时还须执行专门的安全停稳动作并确认完成（真机上的异步返回、指令丢失等更多迁移情形见[实验 4 数据附录](./experiment-04-results.md)）。

表 4 换一台机器人或任务时的三方分工

| 归属 | 负责内容 | 换机器人或任务时是否修改 |
|---|---|---|
| Harness（[`loop.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/04/loop.py)、[`decide.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/04/decide.py)） | 效果检查入口、结束前确认通道、阶段重试与连续失败止损 | 不修改 |
| 机器人侧（[`robots/gripper/`](https://github.com/datawhalechina/agentic-robotics/tree/main/experiments/robots/gripper)） | 到位与夹持阈值、各工具的 `verify`、动作时限与安全停稳 | 换机器人时重新实现 |
| 任务侧（[`stack_flow.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/04/stack_flow.py)） | 叠放判断 `stacked`、结束前确认 `confirm` 与阶段流程 | 换任务时重新编写 |

## 练习

1. 打开 `04/stack_flow.py`，把 `LEVEL` 临时从 `0.005` 改窄为 `0.00035`，也就是只允许 0.35 mm 的高度偏差，然后运行 `python count.py 0 20`（也可以扩跑 `0 100`）。观察有几个回合触发了重试和 `give_up`，评分器又判了几个成功（千回合归档为 126 个 `give_up` 且评分器全部判为成功）。查看其中一个放弃回合的记录，说明检查阈值过严的代价，并留意放弃记录为何停在“定位”而非“放到绿色积木上”。验证完把 `LEVEL` 改回 `0.005`。
2. 在 `04/stack_flow.py` 的 `place` 函数中，紧接 `green = found["green"]` 下方临时加入以下三行（与该行保持同级缩进），让流程在放下红色积木前主动重定位绿色积木：

   ```text
   fresh = yield "locate", {"color": "green"}
   if "x" in fresh:
       green = fresh
   ```

   运行 `python run.py 594` 并查看 `out/seed-594/record.jsonl` 的工具调用总数（含末尾两次确认），与第四步默认重试 2 次消耗的 50 次工具调用对比。千回合归档里，这一改法做到了 1000 个回合零重试、全部成功，代价是每回合多 1 次定位。讨论“每次放下积木前重测”与“失败后重试”各自的适用场景，完成后删去这三行，把代码恢复原样。

## 小结

- **工具调用的三个环节**：门控写 `accepted`，循环与工具写 `finished`，工具附带的 `verify` 根据动作后的观测写 `achieved`。三者彼此独立，动作可以正常结束却未到位，也可以超时停下却已到位。
- **叠放检查与结束前确认**：每步都达到效果不等于任务完成。`stacked` 与 `confirm` 分别核查代码流程的放置结果与各类完成报告，在大模型 100 个回合的对照里把误报完成从 25 个降到 5 个，成功回合从 75 个升到 89 个。但系统内部的确认只能依赖相机拍到的信息，最终是否成功仍须由外部评分器判定。
- **执行时限与未知结果**：动作超时后机械臂停稳，工具返回 `finished: false`，须结合事后观测决定下一步（只有绝对目标在确认未到位后才允许用相同参数重试）。相机被遮挡等未知结果不计为失败，应先消除遮挡再判断。
- **有上限的分层恢复**：恢复前须重新定位，避免按旧坐标重复失误。代码流程按重试上限回到定位阶段重做，次数用完就主动报告 `give_up`。通用循环对代码和大模型统一设置连续失败上限，达到上限时把结束原因记为 `budget` 并退出。

## 下一个实验

靠阶段重试虽然救回了种子 594 和 968，但在种子 594 上机械臂反复落空，耗费了 50 次工具调用才叠好。问题出在定位结果只存在普通变量里，程序没有记下测得时间，也没追踪后续动作有没有可能碰动积木。同样因为缺少这份记录，红色积木放偏并盖住绿色积木时，结束前确认拿不出被遮挡前的坐标来做比对。在[实验 5 记忆](./experiment-05.md)中，Harness 会把物体位置存成带时间和来源的记忆，附近动作可能碰动积木时及时重测，物体被遮挡时则保留旧坐标，把这类放偏拦下来。
