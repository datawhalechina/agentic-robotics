# 实验 3　编排

对应[第 3 章 编排](../theory/chapter-03.md) · 不需要显卡 · 第二步与第三步用到大模型，无密钥时可按预录记录离线重放

前两个实验已经搭好了执行记录、独立评分器，以及 Harness 内的工具和入口门控，但脚本里的工具调用仍按固定步骤预先写好，从不查看返回结果。在实验 2 的种子 51 里，下降抓取红色积木的调用通过了入口门控，但夹爪在半途被挡住而未能到达目标。脚本没有读取返回结果，照旧闭合夹爪，把绿色积木带偏并导致叠放失败。要让系统根据每步的观测与返回结果动态决定下一步，并在合适时机停下来，Harness 需要引入**编排**（orchestration，见[第 3 章](../theory/chapter-03.md)）：用逐轮推进的循环替代固定步骤，并把“推进循环”和“做出决定”拆开，这样既可以由代码做决定，也可以换成大模型。

<p align="center"><img src="./figs/experiment-03/opening-orchestration.gif" alt="种子 51 固定步骤脚本与编排循环对照" width="860" style="width:860px"></p>

图 1 种子 51 上固定步骤脚本与编排循环的对照，按两倍速播放并在下降抓取红色积木那一步（第 5 次调用）结束时定格。俯视小窗标出了活动夹指压住绿色积木边缘的接触点。左栏的固定步骤脚本不读返回结果，照旧闭合夹爪，把绿色积木带翻后在空处松手；右栏改用编排循环后，程序读取到“未到达目标”的结果，随即控制机械臂先抬起夹爪，重新定位红色积木并将夹爪转过 90°，最终把红色积木放到绿色积木上并通过评分器检验。

本实验在系统里的位置见图 2。底部的“执行记录”、智能体之外的“独立评分器”，以及 Harness 内的“工具和门控”已在前两个实验就位。本实验在 Harness 内部装入“编排”，补上多步循环、预算与取消机制，以及可替换的决策方式。

<p align="center"><img src="./figs/experiment-03/map-exp03.svg" alt="实验 3 新增部分在系统中的位置" width="860" style="width:860px"></p>

图 2 实验 3 新增部分在系统中的位置。后续各章沿用同一张全局底图，逐章点亮新装入的模块。

## 实验目标

1. 引入编排循环，先由代码决定下一步，根据动作返回结果在受阻时调整方向重试，同时看清靠手写规则穷举意外的局限。
2. 保持循环代码不变，把决定交给大模型，观察门控的拒绝反馈如何帮助模型修正参数，并统计等待模型响应的耗时。
3. 在相同的起始场景下让同一个大模型多跑一遍，观察输出不稳定带来的差异，并找出入口门控依然拦不住的新一类失误。
4. 为循环加上轮次与时间预算、中途取消以及结束原因记录，验证中途停下来的效果，并分清“报告完成”和“任务实际成功”的区别。

## 准备

沿用[实验总览](./index.md)配好的环境，在 `experiments` 目录下激活虚拟环境并进入实验 3 的目录：

```bash
source .venv/bin/activate
cd 03
```

后面的命令都在这个目录下执行。目录里包含以下文件与子目录：

```text
loop.py          编排循环代码，属于 Harness
decide.py        三种决策方式的实现（代码、大模型与记录重放），属于 Harness
chat.py          向大模型发起请求的代码，属于 Harness
stack_flow.py    叠积木的分阶段流程，以及供大模型参考的任务说明
run.py           运行单个回合的脚本
count.py         用多个种子批量运行 run.py 和评分器
show_input.py    打印传给大模型的内容
recorded/        预录的大模型执行记录
```

`loop.py`、`decide.py` 和 `chat.py` 属于 Harness，不绑定特定机器人或任务。夹爪机械臂的工具定义与前提条件沿用上一级目录的 [`robots/gripper/tools.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/robots/gripper/tools.py)。在线调用大模型所需的配置文件留到第二步交代。

## 第一步　引入循环，先用代码编排

Harness ▸ 编排 ▸ 智能体循环与代码编排（[3.1](../theory/chapter-03.md#sec-3-1)–[3.2 节](../theory/chapter-03.md#sec-3-2)）

**目的**：把固定步骤脚本改成逐轮推进的编排循环，先由代码决定下一步，让机械臂在下降受阻时能抬起并调整方向重试，同时看清靠手写规则处理意外的局限。

**看到问题**

在实验 2 的种子 51 里，全部 12 次调用都通过了入口门控，但执行第 5 次调用下降抓取红色积木时，夹爪受阻并返回了 `reached: false`（表示未到达目标，误差 9 mm）。脚本没有读取返回值，继续发出第 6 次调用，闭合的夹爪随即把绿色积木带翻并挪偏了 21 mm。后面再按旧坐标把红色积木放到绿色积木原位时，红色积木直接落空，导致叠放失败。

**补上机制**

要让系统在每步动作结束后根据最新状态决定下一步，需要把固定步骤脚本改造成**智能体循环**（即编排循环）：每一轮先读取机器人当前观测，连同任务指令和前面各步的执行历史交给“做决定”模块。如果它判定任务该结束，循环就收尾退出；如果它给出下一次工具调用，就先经入口门控检查再执行，随后重新读取观测，并将本次调用与结果写入执行记录和历史，再进入下一轮（图 3）。只要循环外框固定，中间的“做决定”模块就可以自由换成代码、大模型或预录记录。

<a id="fig-1"></a>

<p align="center"><img src="./figs/experiment-03/loop-turn.svg" alt="完整的一轮编排循环与五种结束路径" width="860" style="width:860px"></p>

图 3 完整的一轮编排循环与五种结束路径。高亮的 `做决定` 模块可替换为代码、大模型或记录，底部来自循环的出口在第四步展开。

这套循环写在 [`03/loop.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/03/loop.py) 的 `run` 函数里。下面节选每轮推进的核心主干，取消和预算检查留到第四步展开。传入的 `observe` 用来读取夹爪位置和宽度，`now` 读取当前时刻，`rules` 是门控前提条件列表。`decide` 返回的决定包含说明文字 `text`、要执行的调用 `call` 以及表示是否结束的 `finish`：

```python
def run(instruction, tools, decide, observe, now, record, rules=(),
        max_turns=60, max_time=120.0, cancelled=None):
    steps, turns, start = [], 0, now()
    while True:
        # ……（取消检查，后文展开）
        observation, observed = observe(), now()
        # ……（轮次与时间预算检查，后文展开）
        decision = decide({"instruction": instruction, "observation": observation, "steps": steps}, tools)
        record.add("decision", observation=observation, observed=round(observed, 3), **decision)
        if decision["finish"]:
            return finish(record, decision["finish"], decision["text"])
        call = {"id": len(steps) + 1, **decision["call"]}
        result = execute(tools, call, observation, rules)
        after = observe()
        record.add("tool_call", **call, result=result, observation=after)
        steps.append({"call": call, "result": result})
```

这里的 `execute` 合并了实验 2 的入口门控与工具执行：通过门控并执行完后，结果会附带 `finished: True`；如果工具执行报错，则捕获异常并把 `finished` 设为 `False`，不让整个循环崩溃。

第 3 章 [3.1 节](../theory/chapter-03.md#sec-3-1)按**阶段**（带可观测完成条件）和**步骤**（单次工具调用）组织任务。入口脚本 [`03/run.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/03/run.py) 在默认的 `code` 模式下，用 [`03/decide.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/03/decide.py) 的 `by_code` 把 [`03/stack_flow.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/03/stack_flow.py) 的四个阶段封装成决策函数传给 `loop.run`。它每轮取出下一次调用，并在每个阶段结束时核对完成条件。四个阶段依次是：

- **定位**（`locate`）：定位红、绿两块积木，两块都返回坐标即成立。
- **抓起红色积木**（`pick`）：张开夹爪 → 移到上方 → 下降 → 闭合 → 抬起。夹爪宽度大于 28 mm 且回到搬运高度附近即成立。
- **放到绿色积木上**（`place`）：移到上方 → 下降 → 张开 → 抬起。夹爪张开且位于先前记下的绿色积木上方即成立（不检查积木实际位置）。
- **收回**（`retract`）：调用 `rest()` 被受理即成立。

实验 1 提到张开的活动夹指从夹持点探出约 54 mm，而种子 51 中两块积木中心仅距 70.5 mm。沿原朝向 `yaw = 1.83 rad` 下降时，活动夹指正好压在绿色积木上，转过 90° 后便转向空旷一侧（图 4）。

<p align="center"><img src="./figs/experiment-03/gripper-yaw.svg" alt="种子 51 夹爪朝向与换向避开绿色积木" width="860" style="width:860px"></p>

图 4 种子 51 两次下降的俯视几何对比。左栏沿原朝向下降时，活动夹指压住绿色积木边缘。右栏旋转 90° 并把角度折回 `[-π, π]` 后，活动夹指避开绿色积木。

`stack_flow.py` 的 `pick` 正是据此依次尝试 `TURNS` 中的四个方向，全部方向用完时抛出 `GiveUp` 放弃。代码里的搬运高度 `TRAVEL` 为 0.060 m，抓取高度 `GRASP` 为 0.012 m：

```python
TURNS = (0, math.pi / 2, math.pi / 4, -math.pi / 4)        # 下降去抓时依次试的方向，相对积木的朝向
for turn in TURNS:
    yaw = (red["yaw"] + turn + math.pi) % (2 * math.pi) - math.pi
    above = yield "move_gripper", {"x": red["x"], "y": red["y"], "z": TRAVEL, "yaw": yaw}
    if not above["accepted"]:
        continue
    down = yield "move_gripper", {"x": red["x"], "y": red["y"], "z": GRASP, "yaw": yaw}
    if down.get("reached"):
        break
    yield "move_gripper", {"x": red["x"], "y": red["y"], "z": TRAVEL}
    red = yield "locate", {"color": "red"}
    # ……（定位不到红色积木时抛 GiveUp 放弃）
else:
    raise GiveUp(f"换了 {len(TURNS)} 个方向，夹爪都没有下降到红色积木的高度")
```

<details>
<summary><strong>选读</strong>：生成器 <code>yield</code> 如何与循环交接调用和结果</summary>

`pick` 写成 Python 生成器函数。执行到 `yield` 时，函数把工具名与参数交给 `by_code` 并暂停在当前行，由外层 `run` 经门控执行。下一轮 `by_code` 用生成器的 `send(result)` 方法把上一次调用的返回字典送回暂停处，赋给左侧变量（如 `down`），函数随即往下判断 `if down.get("reached"):`。这样写既像从上到下执行的普通脚本一样直观，又能在每步后读取反馈，实际上对应第 3 章 [3.2 节](../theory/chapter-03.md#sec-3-2)提到的状态机。

</details>

**再运行与查明边界**

下面用种子 51 运行 `run.py`，调用评分器，再查看执行记录（节选第 5 至 9 次调用和结束行）：

```bash
python run.py 51
python ../grader/stack.py out/seed-51
python ../harness/record.py out/seed-51/record.jsonl
```

```
done：各个阶段都已完成
成功：红色积木稳定地放在绿色积木上
……
  3.83 s  5  move_gripper(x=0.0998, y=0.1554, z=0.012, yaw=1.8282)
          返回 {"accepted": true, "finished": true, "reached": false, "position_error": 0.009}
  4.56 s  6  move_gripper(x=0.0998, y=0.1554, z=0.06)
  4.56 s  7  locate(color=red)
  4.82 s  8  move_gripper(x=0.0998, y=0.1553, z=0.06, yaw=-2.8839)
          返回 {"accepted": true, "finished": true, "reached": false, "position_error": 0.0056}
  5.62 s  9  move_gripper(x=0.0998, y=0.1553, z=0.012, yaw=-2.8839)
          返回 {"accepted": true, "finished": true, "reached": true, "position_error": 0.0001}
 11.32 s  结束  done  各个阶段都已完成
```

> **对照输出想一想**：`move_gripper` 规定误差超过 2 mm 时 `reached` 为 `false`。第 8 次原地转向后误差达 5.6 mm，为什么代码没有让机械臂像第 5 次那样抬起重试，而是直接往下执行了第 9 次下降？

对照上面的 `pick` 代码，程序对 `above` 只检查了 `accepted`，对 `down` 才核对 `reached`。在代码编排里，程序只会处理预先写进分支的异常，其余情况都会照常往下执行（见第 3 章 [3.2 节](../theory/chapter-03.md#sec-3-2)）。

种子 51 全程共 16 次调用（比实验 2 的脚本多 4 次），绿色积木仅微移 2.3 mm，最终叠放成功。运行 `python count.py 0 100` 时，全部 100 个回合均通过。把样本扩至 0 到 999 共 1000 个回合后，成功数从实验 2 的 989 升至 998，仅剩种子 594 和 968 失败（详表见[实验 3 数据附录](./experiment-03-results.md)）。

<details>
<summary><strong>改一个条件</strong>：用 <code>--directions 1</code> 限制只试原朝向，触发主动放弃</summary>

把可尝试方向限制为 1 个并重跑种子 51（会覆写 `out/seed-51`）：

```bash
python run.py 51 --directions 1
python ../grader/stack.py out/seed-51
```

```
give_up：抓起红色积木：换了 1 个方向，夹爪都没有下降到红色积木的高度
失败：红色积木不在绿色积木上
```

第一次下降未到达目标后，机械臂先抬起并重新定位红色积木。此时唯一允许尝试的方向已经用完，`pick` 随即抛出 `GiveUp`，经 `by_code` 转成放弃决定后，循环便以 `give_up` 结束。

</details>

## 第二步　不改循环，换大模型编排

Harness ▸ 编排 ▸ 大模型编排与耗时代价（[3.2](../theory/chapter-03.md#sec-3-2)–[3.3 节](../theory/chapter-03.md#sec-3-3)）

**目的**：保持循环代码不变，只把决策部分换成大模型，观察门控返回的拒绝原因如何帮助模型修正参数，并统计等待大模型响应的耗时。

**看到问题**

代码编排只能处理写程序时预先考虑到的情况，一旦遇到分支里没有写到的意外，机械臂还是只能照常往下执行或直接放弃。要让系统面对这类意外也能灵活调整，可以把决策交给大模型。不过在本实验的设定里，我们既不给模型看预设流程，也不传入现场相机图像，只把纯文本的任务指令和工具说明，连同当前观测与前面各步的执行历史传给大模型。在这种情况下，模型算错参数时门控能不能帮它纠偏？每轮等待模型回复又会带来多大的时间开销？

**补上机制**

换用大模型时，`loop.run` 保持不变，只需在 `run.py` 里把传给循环的决策函数换成 [`03/decide.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/03/decide.py) 的 `by_model`。每一轮，它把任务指令、当前观测和历史步骤拼成文本，连同工具定义（外加一个用来宣布结束的 `finish` 工具）一起发给大模型，取回模型选定的下一次调用。每次只执行一个工具，拿到反馈后再进入下一轮。发给模型的请求由三部分组成：固定的系统消息（通用规则加上 `stack_flow.py` 里写明积木尺寸与常用高度的 `FACTS`）、每轮重拼的用户消息，以及补齐了前提条件、用法和失败说明的工具定义。[`chat.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/03/chat.py) 的重试与参数单位拼接细节见[实验 3 数据附录](./experiment-03-results.md)。

为了在没有 API 密钥时也能稳定复现，本实验提供了**预录重放**（`by_record`）。`by_record` 按顺序读取预录记录里大模型当时返回的决定，不发起任何网络请求，而编排循环、入口门控和物理仿真仍在本地现场运行。只要起始布局与决定一致，就能复现相同过程。下面是 `decide.py` 里重拼用户消息的 `compose` 与 `by_record`：

```python
def compose(view):
    """把输入拼成用户消息：任务的指令，这一轮的观测，前面各轮的调用和结果。"""
    lines = [f"任务：{view['instruction']}", f"现在的观测：{short(view['observation'])}"]
    if not view["steps"]:
        lines.append("还没有执行过调用。")
    else:
        lines.append(f"已经执行的调用和结果，共 {len(view['steps'])} 次：")
        for step in view["steps"]:
            call = step["call"]
            lines.append(f"{call['id']}. {call['name']} {short(call['arguments'])} → {short(step['result'])}")
    return "\n".join(lines)

def by_record(path):
    """按一份执行记录重放：每一轮返回记录里的下一个决定，不调用大模型。"""
    lines = [json.loads(text) for text in open(path, encoding="utf-8")]
    decisions = iter([line for line in lines if line["type"] == "decision"])

    def decide(view, tools):
        line = next(decisions, None)
        if line is None:
            raise RuntimeError("记录已到末尾，没有后续决策")
        return {key: line[key] for key in ("text", "call", "finish", "seconds") if key in line}

    return decide
```

**再运行与耗时观察**

先运行 [`show_input.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/03/show_input.py)（默认读取 [`recorded/seed-2.jsonl`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/03/recorded/seed-2.jsonl)），查看第 1 轮传给大模型的系统消息、用户消息和 `move_gripper` 的工具定义（节选关键行）：

```bash
python show_input.py
```

```
== 系统消息
你控制一台机器人，按任务一步一步调用工具。每次回复只调用一个工具，下一次你会看到它的结果。
结果里的 accepted 为 false 时，这次调用没有被受理，也没有执行，reason 是原因。
……
- 把夹着的积木放到另一块积木上：移到下面那块积木的正上方，下降到它顶面的高度加 0.014 米……
== 用户消息
任务：把红色的放到绿色的上面
现在的观测：{"gripper_position": [0.1886, -0.0084, 0.0894], "gripper_width": 0.0716}
还没有执行过调用。
== 工具的定义，共 6 个，下面是 move_gripper 的用途和各个参数
……
前提：目标位置要在机械臂够得到的范围以内。夹爪闭合时不能下降到 0.04 米以下。
```

> **运行前想一想**：接下来运行大模型重放时，模型在下降放置阶段给出了过低的目标高度，调用被门控拦下，门控返回“夹爪闭合时不能下降到 0.04 米以下，先张开夹爪”。下一轮看到这条拒绝原因后，模型会照着后半句提示张开夹爪，还是原样重发，或是把高度改对？

`glm-5.3-flash`（关闭思考模式）在种子 51 上没有跑通，因此这里改用仓库预录了成功记录的种子 2 运行重放，先看看大模型如何配合门控完成任务。命令默认读取 `recorded/seed-2.jsonl` 并把结果写入 `out/replay-seed-2`。跑完后接着调用评分器，再查看这份记录的第 7 至 9 次调用和结束行：

```bash
python run.py 2 replay
python ../grader/stack.py out/replay-seed-2
python ../harness/record.py recorded/seed-2.jsonl
```

```
done：红色积木已抓取并放置到绿色积木上，机械臂已收回。
成功：红色积木稳定地放在绿色积木上
……
  3.42 s  决定  Red 已被夹住。现在将其移动到绿色积木上方……0.046 m 的位置。  用时 1.5 s
  5.55 s  7  move_gripper(x=0.1637, y=0.0408, z=0.07)
          返回 {"accepted": true, "finished": true, "reached": true, "position_error": 0.0001}
  5.55 s  决定    用时 1.07 s
  5.55 s  8  move_gripper(x=0.1637, y=0.0408, z=0.03, yaw=1.4361)
          返回 {"accepted": false, "reason": "夹爪闭合时不能下降到 0.04 米以下，先张开夹爪"}
  5.55 s  决定    用时 1.57 s
  6.04 s  9  move_gripper(x=0.1637, y=0.0408, yaw=1.4361, z=0.046)
  8.94 s  结束  done  红色积木已抓取并放置到绿色积木上，机械臂已收回。
```

第 7 轮的决策说明里，模型明明已经算出放置高度应为 `0.046 m`（绿色积木顶面 `0.032` 加 `0.014`），但到第 8 次实际调用时，它还是算错了参数，发出了 `z = 0.03`（正好相当于把中心高度 `0.016` 当成顶面去加 `0.014`）。入口门控当场拦下这次调用，机械臂停在原地。这条拒绝原因随历史传入第 9 轮后，模型没有盲从提示里的“先张开夹爪”，而是把高度改回 `0.046` 并顺利完成叠放。当前门控只检查了“夹爪闭合且高度低于 0.04 米”，还没有区分空爪闭合和夹着积木两种情况，因此拒绝提示里才带上了“先张开夹爪”。

<a id="live-model"></a>

> **在线调用大模型**：如果手头有 API 密钥，可以把 [`../.env.example`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/.env.example) 复制为 `../.env` 并填入密钥，程序默认读取 [`../providers.json`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/providers.json) 的第一段配置（即 `glm-5.3-flash`，也可以改换其他兼容 OpenAI 接口的模型）。配好后运行 `python run.py 2 model` 即可在线调用，输出写入 `out/model-seed-2`。

把这一回合全部 13 次模型决策和 12 次工具调用按先后排到同一条时间轴上（图 5），等待大模型回复一共花了 17.2 s，几乎是机械臂运动耗时 8.9 s 的两倍。在仿真里，等待模型回复期间物理时间会暂停，但换成真机，现实世界不会停下来等模型思考，周围的物体和环境都在继续变化（见第 3 章 [3.3 节](../theory/chapter-03.md#sec-3-3)）。

<p align="center"><img src="./figs/experiment-03/turn-times.svg" alt="种子 2 大模型决策与机械臂运动耗时" width="860" style="width:860px"></p>

图 5 种子 2 预录记录的耗时时间轴。前两次定位在仿真里不耗时，用短竖线表示。约 15.5 秒处的红叉对应被门控拒绝的第 8 次调用，机械臂没有移动，因此上方两轮大模型决策紧挨在一起。

<details>
<summary><strong>改一个条件</strong>：查看第 9 轮发给大模型的用户消息，看看门控拒绝原因如何传给模型</summary>

只改变 `show_input.py` 的轮次参数，打印第 9 轮发给大模型的用户消息（节选开头与末尾两步）：

```bash
python show_input.py 9
```

```
== 用户消息
任务：把红色的放到绿色的上面
现在的观测：{"gripper_position": [0.1636, 0.0408, 0.0699], "gripper_width": 0.0322}
已经执行的调用和结果，共 8 次：
……
7. move_gripper {"x": 0.1637, "y": 0.0408, "z": 0.07} → {"accepted": true, ……}
8. move_gripper {"x": 0.1637, "y": 0.0408, "z": 0.03, "yaw": 1.4361} → {"accepted": false, "reason": "夹爪闭合时不能下降到 0.04 米以下，先张开夹爪"}
```

第 8 次调用被拒后，门控返回的拒绝原因原样附在已执行记录的最后一行。大模型正是看到这条反馈，才在第 9 轮把 `z` 改回 `0.046`。

</details>

## 第三步　大模型编排的盲区与波动

Harness ▸ 编排 ▸ 大模型输出波动与门控盲区（[3.2 节](../theory/chapter-03.md#sec-3-2)）

**目的**：沿用现有代码，在相同的起始布局下重放同一个大模型的另一遍运行记录，观察输出不稳定带来的差异，并找出入口门控依然拦不住的新一类失误。

**看到问题**

第二步里，模型借助门控改对了过低的放置高度，顺利完成了叠放。但如果保持起始布局（种子 2）和模型配置完全不变，甚至把控制采样随机性的 `temperature` 都设为 0，再让同一个模型跑一遍，结果还会一样稳定吗？如果一次调用的参数和前提条件都合规，入口门控还能发现其中的失误吗？

**运行对照与排查**

换用同一模型在种子 2 上另一次运行的预录记录 [`recorded/seed-2-again.jsonl`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/03/recorded/seed-2-again.jsonl) 重放一遍，命令会覆写 `out/replay-seed-2`。跑完后接着调用评分器，再查看第 6 至 10 次调用。下面特意保留了记录里附记的 `blocks` 行：它由 `run.py` 直接从仿真环境写入记录，只用来画图和事后排查，并不会放进观测传给大模型（对比第二步 `show_input.py` 的输入即可看出，真机上也没有这类读数）：

```bash
python run.py 2 replay --record recorded/seed-2-again.jsonl
python ../grader/stack.py out/replay-seed-2
python ../harness/record.py recorded/seed-2-again.jsonl
```

```
done：红色积木已成功抓取并放到绿色积木上方，机械臂已收回。
失败：红色积木不在绿色积木上
……
  3.42 s  6  locate(color=green)
          blocks {"red": [0.1536, -0.0814, 0.0158], "green": [0.1637, 0.0408, 0.0159], ……}
  5.47 s  7  move_gripper(x=0.1637, y=0.0408, z=0.06, yaw=1.9743)
          blocks {"red": [0.1625, 0.0427, 0.0636], "green": [0.1676, 0.0732, 0.0159], ……}
  5.47 s  8  move_gripper(x=0.1637, y=0.0408, yaw=1.9743, z=0.03)
          返回 {"accepted": false, "reason": "夹爪闭合时不能下降到 0.04 米以下，先张开夹爪"}
  5.86 s  9  move_gripper(x=0.1637, y=0.0408, yaw=1.9743, z=0.046)
  6.46 s  10  set_gripper(state=open)
          blocks {"red": [0.1778, 0.0138, 0.0159], "green": [0.1676, 0.0732, 0.0159], ……}
```

> **对照输出想一想**：两次运行里，模型同样在第 8 次调用时被门控拦下，又同样在第 9 次把高度改回了 `0.046 m`，但第二遍却被评分器判为失败。对照输出里的 `blocks` 坐标看，真正出错的是哪一次调用？出错之后，为什么模型末尾仍报告完成？

顺着记录里的 `blocks` 就能看出问题出在第 7 次调用。第 6 次定位时，绿色积木还在 `[0.1637, 0.0408]`，但第 7 次搬运结束后已经被撞到了 `[0.1676, 0.0732]`，偏离原位约 33 mm。随后模型虽然改对了放置高度，却仍让机械臂在绿色积木原来的位置松开夹爪，红色积木便直接落回桌垫，中心高度只有 `0.0159 m`。因为模型看不到 `blocks`，只能凭第 6 次定位记下的坐标以为绿色积木还在原位，所以末尾依然报告了 `done`。

但第 7 次调用的目标高度明明是 `0.06 m`（60 mm，远高于 32 mm 高的绿色积木），怎么会在搬运途中把它撞偏？把两遍运行第 7 次搬运时红色积木底面的高度轨迹画出来对照（图 6），原因就清楚了。

<a id="fig-8"></a>

<p align="center"><img src="./figs/experiment-03/carry-height.svg" alt="种子 2 两遍搬运时红色积木高度变化" width="860" style="width:860px"></p>

图 6 两遍运行第 7 次搬运时红色积木底面最低点的高度轨迹，横轴为红色积木中心到绿色积木中心的水平距离。两条轨迹均由逐仿真步重放测得。

从图 6 可以看出，机械臂夹住红色积木后，模型两次都没有先让夹爪竖直抬起，而是直接命令夹爪斜着移向绿色积木上方。由于 `move_gripper` 沿直线从起点移向终点，高度随水平路程均匀上升，在水平靠近绿色积木时，红色积木还没升到目标高度。第一遍目标高度选了 `0.07 m`，红色积木抵达绿色积木边缘时，底面高出绿色积木顶面 5 mm，刚好越过；第二遍目标高度选了系统消息里写明的搬运下限 `0.06 m`，抵达边缘时底面还低于绿色积木顶面 2 mm，当场撞偏了绿色积木。这次调用的目标参数和当前观测都完全符合入口门控的检查规则，但门控只看起点和终点，不会推演途中轨迹，因此根本拦不住这类半途碰撞。

把测试扩大到 50 个种子，用 `glm-5.3-flash`（`temperature = 0`）连跑两遍，分别成功了 37 个和 38 个，而同一批种子上代码编排成功了 48 个。即便每个种子的起始布局和模型配置完全相同，仍有 9 个种子一遍成功、另一遍失败，说明把 `temperature` 设为 0 也不能保证在线大模型每次输出完全一致。这两遍测试加起来共有 25 次失败，全部发生在没先竖直抬起就直接斜着搬运的回合里，而且模型全都报告了 `done`。

换用更强、开启思考模式的模型能不能解决问题？在 `glm-5.3-flash` 两遍都失败的种子 51 上，改用开启思考模式的 DeepSeek V4.1 Flash 后，模型确实通过重新定位发现了放偏，并指挥机械臂重新抓取把任务救回，但单回合等待模型回复的时间拉长到了近 6 分钟（完整统计与案例见[实验 3 数据附录](./experiment-03-results.md)）。

## 第四步　加预算、取消和结束原因

Harness ▸ 编排 ▸ 预算、取消与结束原因（[3.3](../theory/chapter-03.md#sec-3-3)–[3.4 节](../theory/chapter-03.md#sec-3-4)）

**目的**：为循环补上轮次与时间预算、中途取消以及结束原因记录，验证循环触达上限或收到取消请求后能按时停下，并分清“报告完成”和“任务实际成功”的区别。

**看到问题**

前三步里，循环什么时候结束完全取决于 `decide` 什么时候主动返回结束。但第三步已经看到，换用思考模型时，单回合等待就会拉长到近 6 分钟；遇上完不成的任务，大模型还可能反复试错一直耗下去；现场出现异常时，操作者也需要中途叫停。因此，不能只等 `decide` 自己宣布结束，循环本身必须加上预算上限和取消出口，并记清每次停下的原因（见第 3 章 [3.3 节](../theory/chapter-03.md#sec-3-3)和 [3.4 节](../theory/chapter-03.md#sec-3-4)）。

**补上机制**

这些退出控制就写在 [`03/loop.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/03/loop.py) 的同一套 `run` 循环里（第一步展示主干时暂未展开）。每轮开头依次检查取消请求，读取观测，并核对轮次与时间预算，读取失败或超出预算都会立刻退出。拿到决定后，如果模型只回复了文字而没有发出工具调用，也照常计入一轮并进入下一轮。无论哪条路径退出，最后都由 `finish` 把结束原因写入执行记录的最后一行：

```python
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
# ……（decide 同样包在 try/except 里，出错时返回 error）
if decision["call"] is None:
    continue   # 只有文字，没有调用：已经记下，算一轮，继续
# ……（循环外辅助函数）

def finish(record, reason, text):
    """把结束的原因写成执行记录的最后一行。"""
    record.add("finish", reason=reason, text=text)
    return {"reason": reason, "text": text}
```

每轮调用 `decide` 前，循环都会先检查 `turns >= max_turns`，通过后再把 `turns` 加 1。在代码编排里，`by_code` 会在同一轮里完成阶段切换，也不会出现只回复文字不调用工具的情况，因此每次工具调用都恰好对应一轮，直到全部阶段结束后才用最后一轮返回 `done`。时间预算默认 120 s，已用时长由 `now()` 测得。仿真时钟在等待 `decide` 期间暂停，只累计机械臂的运动时长。换到真机使用真实时钟时，则会把等待决策的时间一并计入。

取消条件 `cancelled` 由 `--cancel-at` 构造，到达指定时刻后返回 `True`。由于取消检查写在每轮开头，如果取消请求在某个动作执行到一半时到达，循环不会中途打断，而是等当前调用返回并进入下一轮开头检查时才退出（至于如何在动作途中立刻停下机械臂，留到实验 6 讨论）。所有退出路径归为五类结束原因（表 1），对应[图 3](#fig-1)底部的五条虚线出口。

表 1 循环结束的五种原因

| `reason` | 含义 | 来源 |
|---|---|---|
| `done` | 代码或大模型认为任务已完成 | `decide` |
| `give_up` | 代码或大模型判断做不成而放弃 | `decide` |
| `budget` | 轮次或时间预算耗尽 | 循环 |
| `cancelled` | 操作者请求取消 | 循环 |
| `error` | 取不到观测或 `decide` 抛出异常 | 循环 |

验证轮次预算和中途取消不需要大模型，下面切回第一步的代码编排与种子 51（完整跑完需要 16 次调用、共 17 轮，用时约 11.3 秒，正好用来观察中途停下的效果）。

> **运行前算一算**：代码里 `turns` 从 0 起算，每轮先判断 `turns >= max_turns` 再加 1。在种子 51 上，代码编排的前 10 次调用依次为：1–2 定位红色和绿色积木 → 3 张开夹爪 → 4 移到上方 → 5 首次下降受阻 → 6 抬起 → 7 重新定位红色积木 → 8 旋转 90° → 9 再次下降到位 → 10 闭合夹爪。若用 `--max-turns 10` 把上限设为 10 轮，循环会停在第 9 次还是第 10 次调用之后？预算用完退出时，机械臂会自动收回，还是直接停在当时的状态？

**再运行与验证**

先用 `--max-turns 10` 运行种子 51 验证手算（会覆写 `out/seed-51`）：

```bash
python run.py 51 --max-turns 10
```

```
budget：用完了 10 轮的预算
```

`turns` 从 0 数到 9 正好跑完第 1 至 10 次调用，进入第 11 轮开头时 `turns` 达到 10，循环随即以 `budget` 退出。运行 `python ../harness/record.py out/seed-51/record.jsonl` 可以看到，记录停在第 10 次 `set_gripper(state=close)`（`6.22 s`，夹爪宽 33 mm）。预算用完退出时，循环不会自动收回机械臂，夹爪直接夹着红色积木停在原地，尚未抬起。

再用 `--cancel-at 4`（单位为秒，不是第 4 轮）模拟操作者在仿真第 4 秒发出取消请求，命令同样会覆写 `out/seed-51`：

```bash
python run.py 51 --cancel-at 4
```

```
cancelled：收到了取消的请求
```

对照图 7 可以看出，取消请求在第 4.00 s 到达时，第 6 次调用（抬起夹爪，`3.83–4.56 s`）正在执行。循环没有中途打断，等该调用在 `4.56 s` 返回后，才在下一轮开头检测到取消标志并以 `cancelled` 退出。

<p align="center"><img src="./figs/experiment-03/cancel-timeline.svg" alt="种子 51 中途取消的退出时间轴" width="860" style="width:860px"></p>

图 7 种子 51 在 `--cancel-at 4` 下的工具调用时间轴。取消请求落在第 6 次调用（抬起）途中，循环等该调用返回后，在下一轮开头才退出。

第三步里大模型把积木放空却依然报告 `done`，但这并不是大模型独有的毛病。换成代码编排，运行第一步千回合测试中失败的种子 594 并交给评分器核验：

```bash
python run.py 594
python ../grader/stack.py out/seed-594
```

```
done：各个阶段都已完成
失败：红色积木不在绿色积木上
```

在种子 594 里，第 5 次调用（下降抓取红色积木）虽然返回了 `reached: true`，活动夹指却在途中把绿色积木推偏了 17.4 mm。`place` 阶段的完成条件只检查夹爪有没有在旧坐标上方张开，不核对两块积木的实际位置，因此所有阶段照常跑完，循环以 `done` 退出，评分器却判定失败。可见问题并不只出在大模型身上。只要编排循环只转述 `decide` 返回的 `done`，既不在动作后检查实际效果，也不在结束前独立核实，代码和大模型都会把失败报成完成。循环的结束原因只说明“为什么停下”，并不代表任务实际完成。如何在运行中发现放偏并拦下误报，正是实验 4 要补上的监控与确认。

至此，编排循环成为 Harness 的核心入口。[`03/run.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/03/run.py) 传入的参数如下，后续实验 4 到 6 会在同一个 `run(...)` 上依次增加新参数：

```python
decide = by_code(stack_flow.stages())
end = run(stack.INSTRUCTION, gripper_tools(robot), decide, robot.observe, robot.now, record,
          rules=gripper_rules(robot), max_turns=args.max_turns, cancelled=cancelled)
```

## 换一台机器人

`loop.py`、`decide.py` 和 `chat.py` 属于 Harness，不绑定特定机器人（重放机制 `by_record` 同样通用，只是单份记录文件绑定原场景）。换机器人或换任务时的三方分工见表 2。至于工具异步返回、与机器人自带功能争抢控制权，以及真机上放宽时间预算等迁移情形，见[实验 3 数据附录](./experiment-03-results.md)。

表 2 换一台机器人或任务时的三方分工

| 归属 | 负责内容 | 换机器人或任务时是否修改 |
|---|---|---|
| Harness（[`loop.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/03/loop.py)、[`decide.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/03/decide.py)、[`chat.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/03/chat.py)） | 编排循环、预算与取消控制、结束原因记录，以及三种决策方式 | 不修改 |
| 机器人侧（[`robots/gripper/tools.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/robots/gripper/tools.py) 与机器人连接函数） | 工具定义（含前提条件、用法和失败说明）、门控规则，以及连接时的模式切换 | 换机器人时重新实现 |
| 任务流程（与具体机器人相关，[`stack_flow.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/03/stack_flow.py)） | 分阶段代码流程与交给大模型的任务说明 `FACTS` | 换任务或换机器人时重写 |

## 练习

1. 打开 `03/stack_flow.py`，把 `TURNS` 临时改为 `(0,)`（不再换方向），运行 `python count.py 50 60`（约 4 秒），对比全方向时全部成功的结果，观察种子 51 的结束原因发生了什么变化。我们在 0 到 999 共 1000 个回合里测得的结果为成功 983 个、`give_up` 15 个，另有 2 个以 `done` 退出但实际失败（种子 594 和 968）。对照实验 1 和实验 2 的千回合数据（固定步骤脚本成功 989 个），想想这 15 个放弃回合里有多少个本来靠固定步骤脚本也能成功，以及这说明了什么。验证完把 `03/stack_flow.py` 恢复原样。
2. 用种子 2 运行一次代码编排（`python run.py 2`），把生成的 `out/seed-2/record.jsonl` 与预录的大模型记录 `recorded/seed-2.jsonl` 对照，看看两者在调用次数、抓起后的抬升顺序和耗时结构上有什么差别。手头有密钥的读者可按[第二步在线配置说明](#live-model)配好 `../.env`，任选一个种子连续运行两次 `python run.py <种子> model`，观察两遍的调用顺序与结果是否一致（第二次会覆盖 `out/model-seed-<种子>`，建议先查看或另存第一次记录）。

## 小结

- **智能体循环与可换决策**：编排循环固定负责每轮读取观测并调用 `decide`，经门控执行工具后再写入记录。只需替换 `decide`，就能在代码编排、大模型编排和预录重放之间切换。
- **代码编排的收益与边界**：分阶段代码借助生成器在每步读取反馈，让机械臂在下降受阻时抬起并调整方向重试，在 1000 个回合里把成功数从 989 提高到 998。但代码只处理预先写好的异常分支，遇到没写进分支的情况仍会照常往下执行。
- **大模型编排的收益与代价**：大模型凭工具定义与任务说明即可自主组织调用，也能根据门控的拒绝原因把高度从 `0.03 m` 改回 `0.046 m`。但等待模型回复的时间远超机械臂运动耗时，相同起始布局与配置下仍存在输出波动，且入口门控拦不住参数合规却因没先竖直抬起而在半途撞偏积木的失误。
- **预算、取消与结束原因**：预算、中途取消和异常捕获保证循环能及时停下并记下结束原因，而 `done` 只代表代码或大模型认为已完成，任务最终是否成功仍须由循环之外的评分器判定。

## 下一个实验

在种子 594 的代码编排和种子 2 第二遍的大模型编排里，机械臂都在中途碰偏了绿色积木，红色积木落空后，循环却照常报告了 `done`。要想在动作出错后及时发现并尝试补救，同时在程序或大模型声称完成时再做一次独立核实，光靠编排循环还不够。这些问题留到[实验 4 监控与恢复](./experiment-04.md)处理。
