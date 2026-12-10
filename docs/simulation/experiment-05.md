# 实验 5　记忆

对应[第 5 章 记忆](../theory/chapter-05.md) · 不需要显卡 · 第三步与第四步涉及大模型决策，无密钥时可按预录记录与经验离线重放

机器人完成多步任务时，许多关键信息无法只靠当前画面获取：下方积木被盖住后相机拍不到，之前尝试过的做法和失败原因也不会出现在实时图像里。同时，真实机器人每次拍照识别都有时间开销，不可能在每个动作前都重新测量整个场景。因此，Harness 需要把有用的信息保存下来供后续决策使用，这就是[第 5 章](../theory/chapter-05.md)介绍的**记忆**（memory）。

但记下的信息都来自过去，机械臂的动作随时可能改变桌面。在实验 4“把红色积木叠到绿色积木上”的任务里，程序只把定位坐标存在普通变量中，没有记下测得时间，也不追踪夹指下降时有没有碰动绿色积木，碰偏后只能接连落空并反复重试。一旦红色积木放偏并盖住绿色积木，系统里又没有留存被盖住前的旧坐标，结束前确认同样查不出来。本实验在同一个叠积木任务上为 Harness 补齐状态记录与作废、每轮输入整理和跨回合经验。

<p align="center"><img src="./figs/experiment-05/opening-memory.gif" alt="种子 594 旧坐标落空与状态作废重测对照" width="860" style="width:860px"></p>

图 1 种子 594 上实验 4 与实验 5 的对照（截取前 16 秒）。左栏只存旧坐标，夹指碰偏绿色积木后接连落空两次，整回合共耗 50 次工具调用才叠好。右栏在执行第 5 次下降调用时把绿色积木的位置记录作废（虚线框变灰打叉），放置前在第 8 次调用中重新定位并更新坐标，共 17 次工具调用一次叠好。

本实验在系统里的位置见图 2。图里标为“已装好”的模块来自前四个实验，本实验在 Harness 内新增“记忆”模块。

<p align="center"><img src="./figs/experiment-05/map-exp05.svg" alt="实验 5 新增部分在系统中的位置" width="860" style="width:860px"></p>

图 2 实验 5 新增部分在系统中的位置。

## 实验目标

1. 把积木位置记为带来源、时间和成立条件的状态条目，在附近动作可能碰动积木时及时作废并重新定位。
2. 区分物体不可见与离开原处，在遮挡下保留旧坐标，并据此查出水平偏移，拦下误报完成。
3. 在每轮循环中把状态放进决策输入，对比保留全部历史与截断历史对输入长度和纠错能力的影响。
4. 在回合结束后从执行记录中提炼经验并做人工审核，再放进后续回合的输入检验改进效果。

## 准备

沿用[实验总览](./index.md)配好的环境，在 `experiments` 目录下激活虚拟环境并进入实验 5 的目录：

```bash
source .venv/bin/activate
cd 05
```

后面的命令都在这个目录下执行。目录里包含九个代码文件和一个预录目录：

```text
state.py         状态类定义，属于 Harness
loop.py          编排循环代码，属于 Harness，新增状态更新与输入整理两处调用
view.py          每轮输入整理函数，属于 Harness
stack_flow.py    叠积木流程，改从状态读取坐标并核对水平偏移
run.py           运行单个回合的脚本
count.py         用多个种子批量运行 run.py 与评分器
trace.py         从执行记录梳理绿色积木坐标的测得时间与放置偏差
show_input.py    按执行记录重建各轮用户消息，不实际调用大模型
extract.py       把执行记录交给大模型，提取一条经验
recorded/        预录的执行记录与经验文件
```

相比实验 4，负责大模型决策的 `decide.py` 只在拼装用户消息时加入了状态和经验两段文字，因此 `run.py` 直接调用上一级 [`harness/decide.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/harness/decide.py) 的完整版。夹爪机械臂的五个工具、参数范围、两条前提条件和各动作时限都沿用上一级 [`robots/gripper/tools.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/robots/gripper/tools.py)，本实验在里面新增了状态更新函数 `remember`。

## 第一步　记录状态，失效时再重测

Harness ▸ 记忆 ▸ 状态条目与作废重测（[5.1](../theory/chapter-05.md#sec-5-1)–[5.2 节](../theory/chapter-05.md#sec-5-2)）

**目的**：查明旧坐标引发连续落空的经过，把积木位置记成状态条目，在附近动作可能碰动积木时及时作废并重新定位。

**看到问题**

[5.1 节](../theory/chapter-05.md#sec-5-1)把记忆分为历史、状态和经验三类。实验 4 只保留了历史（执行记录里的各轮调用和观测），程序只能把坐标存在局部变量 `found` 里，没有记下测得时间，也不追踪积木有没有被碰动过。下面用 [`trace.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/05/trace.py) 分析实验 4 种子 594 的预录记录（用预录文件可避免跨机器浮点微差改变调用编号）。输出坐标的单位为米，脚本读取的仿真真实坐标 `blocks` 只用于事后分析，真机上无法直接获取：

```bash
python trace.py recorded/experiment-4-seed-594.jsonl
```

```
第 2 次调用测得 (0.1398, -0.1049)，时间 0.00 s；第 9 次调用按它放下，时间 5.32 s，相隔 5.32 s，这时绿色积木离这个位置 17.5 mm
第 15 次调用测得 (0.1315, -0.1203)，时间 6.46 s；第 30 次调用按它放下，时间 14.84 s，相隔 8.38 s，这时绿色积木离这个位置 32.4 mm
第 36 次调用测得 (0.1550, -0.1428)，时间 15.98 s；第 43 次调用按它放下，时间 20.59 s，相隔 4.61 s，这时绿色积木离这个位置 0.0 mm
```

> **对照输出想一想**：首次落空触发重试时，流程已在第 15 次调用重测了绿色积木，为什么第二次放置的偏差反而从 17.5 mm 扩大到 32.4 mm？

首次落空后，红色积木落在绿色积木旁边。重试时机械臂下降抓红色积木，张开的活动夹指再次推远了绿色积木，而代码直接读取局部变量里的旧坐标，无法判断它已经失效。

每次放置前一律重测虽然能避开问题，但在真机上每步拍照识别的时间开销太高。因此需要在“从不重测”和“每次重测”之间取折中：**记录状态，只在可能失效时重测**。

**补上机制**

每个回合开始时，状态都是空的，分为**任务进度**（`progress`，各阶段完成情况）与**环境事实**（`facts`，物体位置与状况）两部分。按 [5.2 节](../theory/chapter-05.md#sec-5-2)，环境事实包含表 1 的六个字段，读取时动态计算距今秒数 `age`。成立条件不再满足或超过时效时，条目会补上 `void` 字段写明原因，称为**作废**。作废后旧坐标仍然保留供排查，但再次使用前必须重新测量。

表 1 环境事实条目的六个字段

| 字段 | 含义 | 取值示例 |
|---|---|---|
| `object` | 对象名 | `green_block` |
| `content` | 坐标朝向 | 位置（米）与 `yaw`（弧度） |
| `source` | 来源 | `observed`（观测）、`inferred`（推断）、`told`（告知） |
| `time` | 取得时间 | 机器人时钟（秒） |
| `condition` | 成立条件 | “测得以后没有被碰过” |
| `status` | 可见状况 | `visible`（可见）、`hidden`（不可见）、`unknown`（未知） |

Harness 侧 [`05/state.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/05/state.py) 的 `State` 类提供写入（`note`）、标不可见（`hide`）、作废（`void`）和读取（`read`）四个方法。每次写入都会记录取得时间 `time`，读取时再算出距今秒数 `age`。初始化 `State` 时还可以额外传入 `limits` 为对象设定有效期上限，一旦 `age` 超过上限，读取时就会自动作废。本实验桌上的积木不会自行移动，因此 `run.py` 不传 `limits`，不按经过的时间自动作废。下面是 `void` 与 `read` 的核心代码：

```python
    def void(self, name, reason):
        if name in self.facts:
            self.facts[name] = {**self.facts[name], "void": reason}

    def read(self, name=None):
        if name is None:
            return [self.read(each) for each in self.facts]
        if name not in self.facts:
            return None
        fact = {**self.facts[name], "age": round(self.clock() - self.facts[name]["time"], 3)}
        limit = self.limits.get(name)
        if limit is not None and fact["age"] > limit and "void" not in fact:
            fact["void"] = f"取得以后过了 {fact['age']:g} 秒，超过了 {limit:g} 秒的时效"
        return fact
```

每次工具调用结束并完成效果检查后，[`05/loop.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/05/loop.py) 会调用机器人侧的 `remember` 更新状态，并把发生变化的条目写入执行记录（类型为 `state`）：

```python
        if remember:   # 根据本次调用结果更新状态，并将变动条目写入执行记录
            before = dict(state.facts)
            remember(state, call, result, after, now())
            changed = [fact for name, fact in state.facts.items() if fact != before.get(name)]
            if changed:
                record.add("state", changed=changed)
```

机器人侧的 `remember`（[`robots/gripper/tools.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/robots/gripper/tools.py)）会先跳过未被门控受理的调用，定位成功则用 `state.note` 把结果记为 `observed`。夹爪降到 `LOW`（40 mm）以下时，程序计算夹持点 `point` 到各条已记录坐标的水平距离 `distance(fact)`，据此判断是否可能碰动旁边的积木。距离不足 `UNDER`（20 mm）的是正要抓取的目标，不作废。张开的活动夹指伸出 54 mm，加上积木半边长 16 mm 并留出余量，因此距离落在 `UNDER` 到 `NEAR`（75 mm）之间的积木可能被夹指碰动，程序按 `PUSHED`（“夹爪在旁边下降过，可能碰动了它”）将其作废：

```python
    elif name == "move_gripper" and point[2] < LOW:
        for fact in state.read():
            if "void" not in fact and UNDER < distance(fact) < NEAR:
                state.void(fact["object"], PUSHED)
```

警戒环的范围和绿色积木状态记录的三次变化见图 3。低成本真机通常没有指尖力传感器，因此这条规则只表示“可能碰动”，并不是物理接触检测。

<p align="center"><img src="./figs/experiment-05/caution-ring.svg" alt="低位下降警戒环与绿色积木状态变化" width="860" style="width:860px"></p>

图 3 种子 594 第 5 次调用下降结束时（2.42 s）的俯视警戒环与绿色积木状态变化。左栏半透明显示夹爪以便看清红色积木，标注出 20 mm 目标区与 75 mm 警戒环。右栏展示绿色积木状态条目的三次更新。

任务侧 [`05/stack_flow.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/05/stack_flow.py) 的 `place` 支持三种重测模式：`void` 只在作废时重测，`always` 每次放置前都重测，`never` 从不重测。默认 `void` 模式下，流程只在条目作废时调用 `look` 重新定位：

```python
    green = state.read("green_block")
    if relocate == "always" or (relocate == "void" and "void" in green):
        yield from look("green")   # 使用前检查：条目已作废时重新定位
        green = state.read("green_block")
        if "void" in green:
            raise GiveUp(f"绿色积木的位置作废了（{green['void']}），重新定位又看不见它")
```

**再运行**

在种子 594 上运行本实验流程，查看执行记录（节选第 2、5、8 次调用及末尾）并核对偏差：

```bash
python run.py 594
python ../harness/record.py out/seed-594/record.jsonl
python trace.py out/seed-594/record.jsonl
```

```
done：各个阶段都已完成
……
  0.00 s  2  locate(color=green)
          状态 {"object": "green_block", "content": {"x": 0.1398, "y": -0.1049, ……"status": "visible"}
  2.42 s  5  move_gripper(x=0.1903, y=-0.0536, z=0.012, yaw=-2.7887)
          blocks {"red": [0.1885, -0.0535, 0.0159], "green": [0.1316, -0.1203, 0.0159], ……}
          状态 {"object": "green_block", ……"void": "夹爪在旁边下降过，可能碰动了它"}
  3.75 s  8  locate(color=green)
          状态 {"object": "green_block", "content": {"x": 0.1316, "y": -0.1203, ……"time": 3.75, ……}
  8.37 s  确认  成立  红色积木的中心高 0.048 米，离绿色积木记下的位置 0.8 mm，绿色积木被它盖住了
  8.37 s  结束  done  各个阶段都已完成
第 8 次调用测得 (0.1316, -0.1203)，时间 3.75 s；第 10 次调用按它放下，时间 5.47 s，相隔 1.72 s，这时绿色积木离这个位置 0.0 mm
```

执行第 5 次下降调用时，绿色积木距夹持点 71.9 mm，条目随之作废。放置前，流程在第 8 次调用中重新定位拿到新坐标，放下时目标坐标与绿色积木实际位置的偏差为 0.0 mm，共 17 次工具调用（含 2 次确认）一次叠好。在 0–99 共 100 个回合里，按作废重测与每次必重测（`--relocate always`）都做到了零重试且全部成功，但放置前的重测从 100 次降到了 6 次，总调用数也从 1721 次降到 1627 次。扩展到 1000 个回合则比每次必重测省下 949 次调用。在 71 次作废中，有 9 次绿色积木的实际位移超过 2 mm，另有 2 次下降时绿色积木距夹持点略超 75 mm、未触发作废却被推开了数毫米，详细对比见[数据附录](./experiment-05-results.md)。

<details>
<summary><strong>改一个条件</strong>：把警戒环半径缩小到 50 mm，观察漏判后的重试</summary>

只把 `--near` 从默认 `0.075` 米缩为 `0.05` 米（50 mm）重跑种子 594（会覆盖 `out/seed-594`）：

```bash
python run.py 594 --near 0.05
python trace.py out/seed-594/record.jsonl
```

```
done：各个阶段都已完成
第 2 次调用测得 (0.1398, -0.1049)，时间 0.00 s；第 9 次调用按它放下，时间 5.32 s，相隔 5.32 s，这时绿色积木离这个位置 17.5 mm
第 29 次调用测得 (0.1549, -0.1427)，时间 13.78 s；第 31 次调用按它放下，时间 15.20 s，相隔 1.42 s，这时绿色积木离这个位置 0.2 mm
```

半径缩到 50 mm 后，执行第 5 次下降调用时夹持点距绿色积木 71.9 mm，没有触发作废，流程沿用旧坐标放下后偏了 17.5 mm，没有叠上，只能退回阶段重试。

</details>

## 第二步　看不见不等于不在，用状态查出偏移

Harness ▸ 记忆 ▸ 遮挡保留、来源变化与水平对齐核对（[5.2](../theory/chapter-05.md#sec-5-2)–[5.3 节](../theory/chapter-05.md#sec-5-3)）

**目的**：区分物体不可见与离开原处，看清抓取与松开后状态来源如何从推断变为观测，并用状态保留的旧坐标查出水平偏移，拦下误报完成。

**看到问题**

先把实验 4 种子 3 里发生的事按时间顺一遍：开局时桌面空旷，相机清清楚楚地测出了绿色积木的位置。随后机械臂抓起红色积木并放到了绿色积木上，但在收回机械臂（`rest()`）前忘了先抬高，夹指把红色积木刮偏了 18 mm。红色积木没有掉回桌面，而是一边压在绿色积木边缘，一边搭在了旁边的蓝色积木上，高度仍然接近叠好时的 48 mm，同时把绿色积木的顶面盖得严严实实。

接着模型报告任务完成，系统调用相机做结束前确认，画面里只能看到在高处的红色积木，绿色积木已经被挡住，相机拍不到。实验 4 的结束前确认只检查“红色积木够高”和“绿色积木不可见”，于是误判成立并放行了这次错误的完成报告。先重放这个回合的预录记录并评分（下面两条命令读写上一级 `../04/out/replay-seed-3`）：

```bash
python ../04/run.py 3 replay
python ../grader/stack.py ../04/out/replay-seed-3
```

```
done：红色积木已成功叠放在绿色积木上方，机械臂已收回。
失败：红色积木不在绿色积木上
```

想判断红色积木有没有水平放偏，必须算出它和绿色积木中心的水平距离。可就在需要确认的时候，绿色积木偏偏被盖住了，相机拍不到，系统又不能像外部评分器那样直接读取仿真真实坐标。如果只看当前画面，这个问题根本无解。

> **运行前想一想**：当前画面已经拍不到绿色积木了，系统又不能读取仿真真实坐标，要想算出红色积木水平偏了多少，还能靠哪份信息？相机定位不到绿色积木时，系统应该怎样处理这份信息？

**补上机制**

[5.2 节](../theory/chapter-05.md#sec-5-2)强调，看不见不等于不在。机器人侧 [`robots/gripper/tools.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/robots/gripper/tools.py) 的 `remember` 除了第一步的低位作废规则，还有另外三条规则负责定位、夹起和松开：

- **定位不到**：调用 `state.hide` 只把 `status` 改为 `hidden`，坐标、来源和时间原样保留。如果定位成功，则写入新坐标，并将 `condition` 记为 `MEASURED`（“测得以后没有被碰过”）。
- **夹住积木**：积木已经离开原位，因此把离夹持点最近那块积木的状态记录按 `HOLDING`（“在夹爪里”）作废。
- **松开夹爪**：把原本被夹住的积木暂按当前夹持点坐标写入，来源记为 `inferred`（推断），状况记为 `unknown`，成立条件记为 `RELEASED`（“松开以后没有再定位”），直到随后 `locate` 实测后才更新为 `observed`。

对应代码如下：

```python
    if name == "locate":
        block = arguments["color"] + "_block"
        if "x" in result:
            state.note(block, {key: result[key] for key in ("x", "y", "z", "yaw")}, "observed", time, MEASURED)
        else:
            state.hide(block)
    # ……
    elif name == "set_gripper" and arguments["state"] == "close" and result.get("achieved"):
        near = [fact for fact in state.read() if distance(fact) < NEAR]
        if near:
            state.void(min(near, key=distance)["object"], HOLDING)
    elif name == "set_gripper" and arguments["state"] == "open":
        for fact in state.read():
            if fact.get("void") == HOLDING:
                x, y, z = point
                state.note(fact["object"], {"x": x, "y": y, "z": z}, "inferred", time, RELEASED, status="unknown")
```

在第一步种子 594 的第 14 次调用中，绿色积木被盖住后正是按第一条规则转为 `hidden`。

有了被遮挡前留下的绿色积木坐标，[`05/stack_flow.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/05/stack_flow.py) 的 `stacked` 就能在“高度达标”和“绿色积木不可见”之外，追加第三项水平对齐核对：算出红色积木与记录坐标的水平距离，超过阈值 `CENTRED`（13 mm）就判为不成立。结束前确认 `confirming(state)` 与流程的放置阶段共用这个函数：

```python
    under = state.read("green_block")
    if under is None or "void" in under:   # 无可用状态条目时，仅按前两项依据判断
        return True, f"红色积木的中心高 {red['z']:.3f} 米，绿色积木被它盖住了；绿色积木的位置没有可用的记录，没有比较水平位置"
    offset = math.dist([red["x"], red["y"]], [under["content"]["x"], under["content"]["y"]])
    if offset > CENTRED:
        return False, (f"红色积木在叠放的高度上，可是它的中心离绿色积木的位置 {offset * 1000:.1f} mm，放偏了。"
                       f"绿色积木的位置是 {under['age']:.1f} 秒以前测得的")
    return True, f"红色积木的中心高 {red['z']:.3f} 米，离绿色积木记下的位置 {offset * 1000:.1f} mm，绿色积木被它盖住了"
```

阈值 `CENTRED` 定为 13 mm（`0.013`），比评分器的 10 mm 多留 3 mm 余量，用来容忍放置接触时绿色积木的微小滑动。如果状态里还没有绿色积木的记录，或者记录已经作废，函数无法比较水平位置，会退回前两条依据并如实注明。

**再运行与偏移确认对照**

下面用本实验的 [`run.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/05/run.py) 重放实验 4 的同一份预录记录，并查看末尾日志。这里刻意复用实验 4 录下来的模型决策（当时大模型还看不到状态），让机械臂走完全相同的动作，只单独检验 Harness 侧补上“状态记录”和“水平对齐核对”后的拦截效果。`replay` 模式默认读取本目录下的 `recorded/seed-<种子>.jsonl`，如果要读取其他文件，需要加上 `--record` 参数（结果写入本目录 `out/replay-seed-3`）：

```bash
python run.py 3 replay --record ../04/recorded/seed-3.jsonl
python ../harness/record.py out/replay-seed-3/record.jsonl
```

```
error：做决定时出错：记录已到末尾，没有后续决策
……
  8.58 s  10  set_gripper(state=open)
          状态 {"object": "red_block", ……"source": "inferred", "time": 8.58, ……"status": "unknown"}
  8.58 s  11  locate(color=red)
          状态 {"object": "red_block", ……"x": 0.1914, "y": -0.0513, ……"source": "observed", ……}
 10.33 s  12  rest()
          blocks {"red": [0.1955, -0.033, 0.0477], "green": [0.1925, -0.0507, 0.0158], ……}
 10.33 s  confirm  locate(color=red)
 10.33 s  confirm  locate(color=green)
          返回 {"accepted": true, "finished": true, "visible": false}
 10.33 s  确认  不成立  红色积木在叠放的高度上，可是它的中心离绿色积木的位置 18.3 mm，放偏了。绿色积木的位置是 10.3 秒以前测得的
```

第 10 次调用中夹爪松开后，红色积木先记为 `inferred`，第 11 次调用重新定位后更新为 `observed`。第 12 次调用中，模型没有先抬高就直接执行 `rest()`，收回的夹指把红色积木刮偏到了 `(0.1955, -0.0330)`。10.33 s 时，结束前确认虽然看不到绿色积木，但从状态读出了 10.3 秒前测得的旧坐标，算出水平偏出 18.3 mm 并当场驳回（图 4）。由于确认内部的定位不经过 `remember`，输出里两次 `confirm` 定位后没有打印状态更新。另外，由于放置时绿色积木滑动了约 0.3 mm，按旧坐标算出的 18.3 mm 比实验 4 评分器按结束时真实坐标算出的 18.0 mm 多出 0.3 mm。预录记录到模型报告完成就结束了，因此重放随后报 `error` 退出。改为在线运行时，模型会收到驳回理由并继续补救。

<p align="center"><img src="./figs/experiment-05/confirm-offset-seed-3.svg" alt="同一遮挡画面下的两种确认判定" width="860" style="width:860px"></p>

图 4 种子 3 结束时（10.33 s）同一遮挡画面下的两种确认判定。左栏没有旧坐标可比，误判成立并放行。右栏结合状态里保留的绿色积木旧坐标算出偏出 18.3 mm 并当场驳回，右上角俯视小窗标出 13 mm 的允许偏差范围。

不过，收回动作 `rest()` 不在 `remember` 的更新规则里，夹指刮偏红色积木后，它的状态记录并没有作废。这说明预设规则只能覆盖事先想到的风险，结束前重新定位依然必不可少。用这套检查离线重判实验 4 的 100 个大模型回合（同样不重跑模型，只用新规则重审原记录），89 个成功回合零误拦。在 5 个因没放正而失败的回合里，新规则拦下了种子 3，另有 3 个因为绿色积木的记录早已作废而退回旧判定，其余 1 个则是因为绿色积木已被移走却未触发作废，旧坐标已经失准（详表与千回合偏差统计见[数据附录](./experiment-05-results.md)）。这 3 个回合的记录来自实验 4，当时大模型还看不到状态，无从得知旧坐标已经作废，也就没有在放下前重测。想让大模型自己根据作废提示主动重测，就需要把状态放进每轮的决策输入里。

<details>
<summary><strong>改一个条件</strong>：把水平偏差上限调小到 10 mm，看遮挡下如何复用旧坐标重新放正</summary>

在种子 43 上，红色积木首次放下时水平偏了 11.1 mm，在默认 13 mm 上限下会直接通过。先按默认参数跑一次，再把 `--centred` 调小到 `0.010` 米（10 mm）重跑并查看记录（会覆盖 `out/seed-43`）：

```bash
python run.py 43
python run.py 43 --centred 0.010
python ../harness/record.py out/seed-43/record.jsonl
```

```
done：各个阶段都已完成
done：各个阶段都已完成
……
  9.71 s  13  locate(color=green)
          返回 {"accepted": true, "finished": true, "visible": false}
          状态 {"object": "green_block", ……0.1941, "y": 0.042, ……"time": 0.0, ……"status": "hidden"}
 15.55 s  24  move_gripper(x=0.1941, y=0.042, z=0.046)
 18.44 s  确认  成立  红色积木的中心高 0.048 米，离绿色积木记下的位置 0.4 mm，绿色积木被它盖住了
```

把上限调小到 10 mm 后，首次偏出 11.1 mm 的放置被拒，第 13 次调用定位绿色积木时因被遮挡，它的状态记录转为 `hidden`，但仍保留 0.00 s 测得的旧坐标。流程重试时照旧读出这份 `hidden` 记录，在第 24 次调用中把红色积木放到了 0.4 mm 误差内。

</details>

## 第三步　把状态放进输入，看截断历史的代价

Harness ▸ 记忆 ▸ 每轮输入整理与历史截断（[5.3 节](../theory/chapter-05.md#sec-5-3)）

**目的**：把状态放进每轮决策输入，再结合一个失败回合，看清截断历史虽然缩短了输入，却会丢掉早期的失败线索。

**补上机制**

前两步里，代码流程和结束前确认可以直接读取 `state`，但大模型每轮只能看到发给它的提示词。实验 3 和实验 4 的循环每轮只把任务指令、当前观测和全部历史交给负责决策的代码或大模型。按 [5.3 节](../theory/chapter-05.md#sec-5-3)，本实验在 [`05/loop.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/05/loop.py) 中新增了输入整理函数 `select`：

```python
            if select:   # 由 select 整理本轮输入
                decision = decide(select(instruction, observation, steps, state, experience), tools)
            else:        # 未提供 select 时，传入指令、观测与全部历史
                decision = decide({"instruction": instruction, "observation": observation, "steps": steps}, tools)
```

[`05/view.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/05/view.py) 中的 `select` 会把状态和经验完整放进输入，历史则按 `RECENT` 控制只留最近几次调用（默认为 `None`，表示不截断）。就算截断了发给模型的历史，完整过程也依然保存在执行记录里，`omitted` 字段会记下被省略的调用次数：

```python
RECENT = None   # 历史仅保留最近若干步；None 表示不截断，保留全部历史
def select(instruction, observation, steps, state=None, experience=()):
    recent = steps if RECENT is None else steps[max(0, len(steps) - RECENT):]
    view = {"instruction": instruction, "observation": observation, "steps": recent, "omitted": len(steps) - len(recent)}
    if state is not None:
        view["state"] = {"facts": state.read(), "progress": dict(state.progress)}
    if experience:
        view["experience"] = list(experience)
    return view
```

代码流程直接调用 `state.read()`，大模型决策时则由 [`harness/decide.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/harness/decide.py) 的 `compose` 调用新增的 `remembered`，把状态和经验插入观测与历史之间（`short` 把字典格式化成单行 JSON 字符串）：

```python
def remembered(view):
    lines = []
    if view.get("state"):
        lines.append("状态，是前面各次调用以后记下的。time 是取得这一条的时刻，age 是它距现在多少秒。"
                     "带 void 的一条已经作废，void 是原因，用它之前先重新定位：")
        lines += [short(fact) for fact in view["state"]["facts"]] or ["（还没有记下内容）"]
        if view["state"]["progress"]:
            lines.append(f"任务进度：{short(view['state']['progress'])}")
    if view.get("experience"):
        lines.append("以往任务留下的经验，只作参考，以现在的观测为准：")
        lines += [f"- {item['when']}：{item['do']}（出处 {short(item['from'])}）" for item in view["experience"]]
    return lines
```

**运行与排查**

把状态放进输入后，如果为了压缩字数把历史截短到只剩最近 3 次调用（`--recent 3`），模型还能正常纠错吗？下面重放 `--recent 3` 模式下录制的大模型回合 [`recorded/seed-4.jsonl`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/05/recorded/seed-4.jsonl)（种子 4），并用 `trace.py` 查每次放下的偏差。`--recent` 只在实时调用大模型时影响提示词，`replay` 会默认读取本目录下的 `recorded/seed-4.jsonl` 并现场运行门控与仿真，因此不用再传 `--recent`。让 `trace.py` 直接读取预录文件，可以避免不同机器上的浮点微差：

```bash
python run.py 4 replay
python trace.py recorded/seed-4.jsonl
```

```
budget：用完了 60 轮的预算
第 2 次调用测得 (0.1921, -0.0568)，时间 0.00 s；第 9 次调用按它放下，时间 5.92 s，相隔 5.92 s，这时绿色积木离这个位置 35.0 mm
第 2 次调用测得 (0.1921, -0.0568)，时间 0.00 s；第 18 次调用按它放下，时间 10.03 s，相隔 10.03 s，这时绿色积木离这个位置 35.0 mm
……
第 2 次调用测得 (0.1921, -0.0568)，时间 0.00 s；第 55 次调用按它放下，时间 28.77 s，相隔 28.77 s，这时绿色积木离这个位置 35.0 mm
```

追踪脚本打印了 8 行，其中第 39、40 次调用连着往同一高度下降了两次才松手，实际落空 7 次。在这 7 次放置中，机械臂每次都把红色积木往第 2 次调用测得的 `(0.1921, -0.0568)` 放下，可绿色积木早已偏离那个位置 35.0 mm。

> **对照输出想一想**：这一回合已经把状态放进了每轮输入，为什么大模型还是一遍遍往同一个空坐标放积木，直到耗尽 60 轮预算？

用 [`show_input.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/05/show_input.py) 重建第 21 轮发给大模型的用户消息：

```bash
python show_input.py recorded/seed-4.jsonl 21 --recent 3
```

```
== 状态加最近 3 步，968 个字符
……
{"object": "red_block", "content": {"x": 0.1881, "y": -0.0615, "z": 0.0159, ……"age": 0.0}
{"object": "green_block", "content": {"x": 0.1921, "y": -0.0568, "z": 0.016, ……"age": 10.625}
已经执行了 20 次调用，下面是最近的 3 次和它们的结果：
18. move_gripper {"x": 0.1921, "y": -0.0568, "z": 0.046} → {……"achieved": true}
19. set_gripper {"state": "open"} → {……"width": 0.0716, "achieved": true}
20. locate {"color": "red"} → {……"x": 0.1881, "y": -0.0615, "z": 0.0159, ……}
```

看这份发给大模型的消息，绿色积木仍然标着 `visible`，并没有作废。这是因为在第 7 次调用时，机械臂夹住红色积木后没有先竖直抬高，而是直接斜着移向绿色积木上方，途中把绿色积木撞偏了 35.0 mm。那次移动的终点高度高于 40 mm，没有触发 `remember` 的低位下降作废规则。与此同时，消息里的历史只保留了最近 3 次调用，里面只有刚结束的这一次放下以及红色积木落回桌面的记录（`z = 0.0159`），模型根本看不出此前已经在这里失手过。现在只把窗口拉长到 `--recent 12` 再看同一轮：

```bash
python show_input.py recorded/seed-4.jsonl 21 --recent 12
```

```
== 状态加最近 12 步，2201 个字符
……
已经执行了 20 次调用，下面是最近的 12 次和它们的结果：
9. move_gripper {"x": 0.1921, "y": -0.0568, "yaw": 2.906, "z": 0.046} → {……"achieved": true}
10. set_gripper {"state": "open"} → {……"width": 0.0716, "achieved": true}
11. locate {"color": "red"} → {……"x": 0.195, "y": -0.0566, "z": 0.0159, ……}
……
17. move_gripper {"x": 0.1921, "y": -0.0568, "z": 0.03} → {"accepted": false, ……}
18. move_gripper {"x": 0.1921, "y": -0.0568, "z": 0.046} → {……"achieved": true}
19. set_gripper {"state": "open"} → {……"width": 0.0716, "achieved": true}
20. locate {"color": "red"} → {……"x": 0.1881, "y": -0.0615, "z": 0.0159, ……}
```

窗口拉长后，早期的失败记录立刻出现在消息里，可以看到红色积木在第 9–11 次和第 18–20 次调用中两次都在 `(0.1921, -0.0568)` 放下并落回桌面。从图 5 的字符增长曲线与第 21 轮可见范围可以看到，截断到最近 3 次调用把末轮消息从 8984 字符压平到 1042 字符，却也把首次落空（第 11 次）挡在了视野之外。

<p align="center"><img src="./figs/experiment-05/input-length.svg" alt="四种输入的长度与第 21 轮可见调用" width="860" style="width:860px"></p>

图 5 种子 4 全部 60 轮的字符数曲线（上）与第 21 轮前 20 次调用的可见范围对比（下，三条横条均含状态）。最近 3 次调用只看到第 18–20 次，拉长到最近 12 次才能同时看到第 11 次与第 20 次两次落回桌面的记录。

在 20 个种子上让 `glm-5.3-flash` 各跑两遍，三档历史长度的对比非常清楚（详表见[数据附录](./experiment-05-results.md)）：

- **状态 + 全部历史**：两遍分别成功 17 个和 19 个，与同样带着全部历史的实验 4（两遍均为 18 个）基本持平。
- **状态 + 最近 12 次调用（`--recent 12`）**：两遍分别成功 19 个和 17 个，成功率与保留全部历史完全持平，同时把种子 4 末轮的输入从 8984 字符压到 2305 字符，省下约四分之三的输入量。
- **状态 + 最近 3 次调用（`--recent 3`）**：窗口裁得过短，丢掉了早期失败线索，两遍成功数跌到 12 个和 14 个，耗尽预算的回合升到 7 个和 6 个。

这组对照说明状态和历史各有分工。状态只占固定长度，就能保住当前坐标和作废提示，因此可以通过截断历史来节省 token。历史则负责留住“之前试过哪些做法，哪里失败过”，窗口不能短到把失败线索裁掉。本任务纯文本输入本身不大，60 轮也不足 9000 字符，因此默认保留全部历史。在轮数更多或每轮附带图像的长任务里，可以采用“状态 + 适当长度的最近历史”来压低开销。如果窗口还要继续缩短，就需要把失败尝试摘要补进状态，或者给模型提供按需查询历史的工具。

不过，只要移动没有触发作废规则，状态条目就会一直保持有效。例如在种子 4 末尾，绿色积木的坐标记录已距今超过 30 秒，却仍未标作废。

<details>
<summary><strong>补充查看</strong>：记录作废时，发给大模型的用户消息长什么样</summary>

种子 4 没触发 `void`，可以借第一步的预录记录重建第 40 轮短消息，看看作废提示在用户消息里的样子：

```bash
python show_input.py recorded/experiment-4-seed-594.jsonl 40 --recent 3
```

```
== 状态加最近 3 步，1058 个字符
……
{"object": "green_block", ……"void": "夹爪在旁边下降过，可能碰动了它", "age": 2.015}
已经执行了 39 次调用，下面是最近的 3 次和它们的结果：
……
```

状态记录标记作废后，用户消息里的 `void` 原因会连同 `age` 一起展示给大模型，提醒它先重新定位。

</details>

## 第四步　回合后提炼经验，改进搬运动作

Harness ▸ 记忆 ▸ 经验提取、审核与复用（[5.4 节](../theory/chapter-05.md#sec-5-4)）

**目的**：在回合结束后从失败记录中提炼经验并做人工审核，再把经验带入后续回合，检验它能否让第三步失败的回合顺利完成。

**看到问题**

状态和历史只在单回合内有效，跨回合留存的是完整执行记录。[5.4 节](../theory/chapter-05.md#sec-5-4)把记录整理成经验分为提取与整合两步，本实验重点演示单次提取和人工审核。每条经验写成带条件的 JSON，包含三个字段：`when`（适用条件）、`do`（具体做法）和 `from`（任务、种子与记录路径），不记具体场景坐标。

要把第三步种子 4 的失败记录 [`recorded/seed-4.jsonl`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/05/recorded/seed-4.jsonl) 交给大模型自动提取经验，可以先用 [`extract.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/05/extract.py) 把记录整理成对话文本。由于真机上没有仿真器附带的真实坐标 `blocks`，脚本在整理文本时会刻意去掉这一字段，只留下机器人自己拿到的调用记录和观测结果。

> **运行前想一想**：去掉 `blocks` 后，大模型从记录里看不到绿色积木其实被撞偏了 35 mm，只看得到红色积木每次松手后又落回桌面。在这种情况下，大模型自动总结出的失败原因和建议可能会偏到哪里？

先用 `extract.py --show` 预览发给大模型的文本（不调用大模型）：

```bash
python extract.py recorded/seed-4.jsonl --show
```

```
== 系统消息
下面是一台机器人执行一次任务的记录。请从里面总结一条经验，留给以后的任务使用。
……
== 用户消息
任务：把红色的放到绿色的上面
0.00 秒　决定：
0.00 秒　1. locate {"color": "red"} → {"accepted": true, "finished": true, ……}
……
31.27 秒　结束：budget，用完了 60 轮的预算
```

去掉 `blocks` 后，模型只能看到红色积木落回桌面，实际调用大模型提取时，容易误以为是放置高度太高导致滑落，抓不住“夹起后没有先抬高，途中把绿色积木撞偏”的真正原因。另外，用同一份记录多次提取，模型总结的侧重点也不稳定，有时还会混进具体数值。因此 `extract.py` 只打印候选结果，必须经人工核查修订后再投入使用。仓库里的 [`recorded/experience-reviewed.json`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/05/recorded/experience-reviewed.json) 就是审核后的两条经验（这里把 `from` 折叠成了一行）：

```json
[
  {
    "when": "夹住积木后准备把它搬运到目标上方时",
    "do": "先保持当前 (x, y) 不变，垂直抬高到 z = 0.06 米，再水平移动到目标上方，最后下降放下；不要从抓取高度直接斜移向目标，以免途中撞偏桌上的积木。",
    "from": {"task": "stack", "seed": 4, "record": "recorded/seed-4.jsonl"}
  },
  {
    "when": "松开夹爪后发现目标积木仍落在桌面上（没有叠放成功），或准备放置前不确定下方积木是否被碰动时",
    "do": "不要沿用旧坐标重复放置，先重新 locate 下方积木获取最新位置，再按新坐标移动并放下。",
    "from": {"task": "stack", "seed": 4, "record": "recorded/seed-4.jsonl"}
  }
]
```

**补上机制**

[`05/extract.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/05/extract.py) 在回合结束后独立运行，不占用控制循环时间。系统消息 `SYSTEM` 要求模型调用 `write_experience` 交回 `when` 与 `do`，再由脚本补全 `from`：

```python
SYSTEM = ("下面是一台机器人执行一次任务的记录。请从里面总结一条经验，留给以后的任务使用。\n"
          "经验写成带条件的做法：when 写在什么情况下，do 写怎样做。条件要用以后的任务里观测得到的量来写。\n"
          "不要写这一次场景里的具体坐标。只写记录里有依据的内容，一次只写最值得记下的一条。\n"
          "写好以后调用 write_experience 交回。")
```

运行新回合时，`run.py` 通过 `--experience` 读入经验文件并交给循环，再由第三步的 `select` 和 `remembered` 拼进每轮用户消息，开头附上“只作参考，以现在的观测为准”。代码流程不会读自然语言经验，下面先用大模型在审核经验下录制的记录做重放演示（配好密钥后也可以改用 `model` 模式在线检验）。

**再运行与轨迹对照**

先用 `show_input.py` 查看 [`recorded/seed-4-exp.jsonl`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/05/recorded/seed-4-exp.jsonl) 第 7 轮的用户消息（第 6 次调用刚闭合夹住红色积木，第 7 轮正要决定如何搬运）：

```bash
python show_input.py recorded/seed-4-exp.jsonl 7 --recent 3 --experience recorded/experience-reviewed.json
```

```
== 状态加最近 3 步，1392 个字符
……
{"object": "red_block", ……"void": "在夹爪里", "age": 3.775}
{"object": "green_block", "content": {"x": 0.1921, "y": -0.0568, ……"age": 3.175}
以往任务留下的经验，只作参考，以现在的观测为准：
- 夹住积木后准备把它搬运到目标上方时：先保持当前 (x, y) 不变，垂直抬高到 z = 0.06 米……
- 松开夹爪后发现目标积木仍落在桌面上……先重新 locate 下方积木获取最新位置……
已经执行了 6 次调用，下面是最近的 3 次和它们的结果：
……
6. set_gripper {"state": "close"} → {……"width": 0.033, "achieved": true}
```

两条审核经验已经出现在状态和历史之间，提醒模型搬运前先垂直抬高。下面重放这份记录并用评分器检查最终结果（重放不用再传 `--recent` 和 `--experience`，会覆盖 `out/replay-seed-4`）。如果已配好 `../.env` 密钥，也可以改跑 `python run.py 4 model --recent 3 --experience recorded/experience-reviewed.json` 在线检验，或运行 `python extract.py recorded/seed-4.jsonl` 试提经验：

```bash
python run.py 4 replay --record recorded/seed-4-exp.jsonl
python ../grader/stack.py out/replay-seed-4
```

```
done：红色积木（z=0.0477）已经叠放在绿色积木（z=0.0159）之上，机械臂已收回，任务完成。
成功：红色积木稳定地放在绿色积木上
```

在第 7 次调用中，大模型指示机械臂先原地垂直抬升到 `z = 0.06` 米，此时红色积木底面高 48 mm，越过了 32 mm 高的绿色积木顶面。执行第 8 次调用时，机械臂再水平平移，全程绿色积木位移 0.0 mm，共 18 次工具调用（含末尾 2 次确认，最终水平偏差 0.1 mm）一次叠好（图 6）。

<p align="center"><img src="./figs/experiment-05/carry-experience.gif" alt="种子 4 无经验斜移与带审核经验先抬后移对照" width="860" style="width:860px"></p>

图 6 种子 4 从夹住红色积木（3.77 s）开始的搬运轨迹对照，线条标出红色积木底面中心的路径。左栏直接斜着移过去，撞过 32 mm 顶面高度线并把绿色积木推开 35 mm。右栏先垂直抬高再水平平移，一次叠好。

在第三步同一批 20 个种子上连跑两遍（`--recent 3`），带上审核经验后，两遍成功数从 12 个和 14 个升到 18 个和 17 个，耗尽预算的回合从 7 个和 6 个降到 2 个和 2 个，几乎追平保留全部历史和 `--recent 12` 的表现。换用取自种子 594、未经筛选的 [`recorded/experience.json`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/05/recorded/experience.json) 则效果有限，两遍分别只成功 15 个和 13 个。它出自代码编排回合，写的是抓取或移动前重定位和遮挡高度核对，没有针对夹起后斜移撞偏的问题（详表与多次提取试跑案例见[数据附录](./experiment-05-results.md)）。不过，审核经验提取自这 20 个种子里的种子 4，不能单靠这组对照就断定它对新场景同样有效，严格的留出评估会在[第 8 章](../theory/chapter-08.md)展开。

和实验 4 相比，本实验 [`05/run.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/05/run.py) 在调用主循环 `run` 时新接上了五个参数：带状态的结束前确认 `confirming(state)`、输入整理函数 `select`、状态对象 `state`、状态更新函数 `remember` 以及经验列表 `experience`（`--history all` 时换用 `everything`，只作不带状态和经验的对照）：

```python
end = run(stack.INSTRUCTION, gripper.tools(robot), decide, robot.observe, robot.now, record,
          rules=gripper.rules(robot), max_turns=args.max_turns, confirm=stack_flow.confirming(state),
          select=everything if args.history == "all" else select, state=state, remember=gripper.remember,
          experience=experience)
```

## 换一台机器人

`State`、`select`、`remembered` 以及循环挂接状态更新和经验拼装的逻辑不依赖这台机械臂，三方分工见表 2。本实验里的 40 mm 下降高度、75 mm 警戒环半径、20 mm 目标区和 13 mm 水平偏差上限都隔离在机器人侧或任务侧，Harness 不含任何硬件尺寸假设。面对会自主移动的对象（如传送带上的物体或走动的访客），只需在初始化 `State` 时通过 `limits` 设定有效期上限，超时读取就会自动作废。其余五类迁移情形见[实验 5 数据附录](./experiment-05-results.md)。

表 2 换一台机器人或任务时的三方分工

| 归属 | 负责内容 | 换机器人或任务时是否修改 |
|---|---|---|
| Harness（[`state.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/05/state.py)、[`view.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/05/view.py)、[`loop.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/05/loop.py)、[`decide.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/harness/decide.py)） | 存取状态、按有效期作废、整理每轮输入与拼装经验 | 不修改 |
| 机器人侧（[`robots/gripper/tools.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/robots/gripper/tools.py)） | `remember` 写入、隐藏与几何作废规则，或换用视觉/力传感器检测 | 换机器人时重新实现 |
| 任务侧（[`stack_flow.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/05/stack_flow.py)、[`run.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/05/run.py)） | 有效期上限 `limits`、水平偏差上限 `CENTRED`、`stacked` 与重测策略 | 换任务时重新编写 |

## 练习

1. `05/stack_flow.py` 中的 `ordered` 实现了另一条人工经验：旁边 75 mm 内有其他积木时，优先避开夹指朝向邻近积木的抓取方向。运行 `run.py` 时加上 `--avoid` 即可启用它。启用后开局会多定位一次蓝色积木，且 `--near` 不会同步修改该函数里的距离阈值。运行 `python run.py 594 --avoid --relocate never`，再用 `python ../grader/stack.py out/seed-594` 和 `python trace.py out/seed-594/record.jsonl` 检查是否一次叠好。按 `when`、`do`、`from` 三字段写出这条经验，并与 `recorded/experience-reviewed.json` 对比，说明两者分别作用于失败链条的哪一环。
2. 依次运行 `python count.py 0 20`、`python count.py 0 20 --relocate always` 和 `python count.py 0 20 --near 0.1`（`0.1` 米即 100 mm），记录三种配置的总调用数与放置前重定位次数，结合[数据附录](./experiment-05-results.md)里的千回合测试结果，讨论保守作废与感知开销之间的权衡。
3. 运行 `python show_input.py recorded/seed-4.jsonl --recent 1` 与 `--recent 6`，省略轮次号后会逐轮打印不同配置下的字符数，看末行最右列即可对比第 60 轮的长度。再运行 `python show_input.py recorded/seed-4.jsonl 12 --recent 6`，检查第 12 轮消息里能否看出第 9–11 次的首次落空。如果你配好了 API 密钥，可对同一份 `recorded/seed-4.jsonl` 连跑两次 `python extract.py recorded/seed-4.jsonl`，观察自动提取的盲区与波动。

## 小结

- **状态条目与作废重测**：环境事实由 `State` 统一保存，附带来源、时间、成立条件、可见状况和动态计算的 `age`。机器人侧 `remember` 在低位下降可能碰动邻近积木时将记录作废，流程按需重测，把种子 594 的工具调用从 50 次降到 17 次并一次叠好，在千回合测试里也比每次必重测省下 949 次调用。
- **遮挡保留与水平对齐核对**：定位不到时只标为 `hidden` 并保留旧坐标，补全了水平偏差核对，拦下实验 4 种子 3 偏出 18.3 mm 时的误报完成。预设规则覆盖不到收回刮碰等意外，关键节点仍须重新观测兜底。
- **每轮输入整理与历史截断**：`select` 将状态和经验拼进每轮输入。20 个种子上，状态配 `--recent 12` 的成功率（两遍分别成功 19 个和 17 个）与保留全部历史（17 个和 19 个）持平，并省下约四分之三的末轮输入量。但窗口裁短到最近 3 次调用会让模型看不见早先落空而反复失手，成功数跌到 12 个和 14 个。短纯文本任务保留全部历史更稳妥，长任务截断时要留足窗口，或补充失败摘要与历史查询工具。
- **回合后提炼与审核经验**：`extract.py` 去掉仿真真实坐标，辅助从记录中提炼带条件与出处的经验。经人工修订后，针对搬运时未先抬高问题的经验使模型在种子 4 上用 18 次调用一次叠好，但自动提取存在盲区与波动，投入使用前仍须人工审核并做留出评估。

## 下一个实验

补上状态和经审核的经验后，面对积木不会自己移动的桌面任务，系统已经能应付大部分意外。但前面五个实验有一个隐藏前提：大模型思考或流程做决定时，仿真画面始终暂停，真实世界却不会停下来等耗时数秒的决策。另外，夹爪下降抓取途中可能把旁边的积木推偏，这类碰撞发生在动作执行过程中，光靠动作结束后作废重测只能事后补救，还需要在运动途中以更高频率持续监测和调整。在[实验 6 分层系统](./experiment-06.md)中，任务会换到持续运转的传送带，系统会把慢速的多步决策和快速连续的运动控制拆成两层来配合。
