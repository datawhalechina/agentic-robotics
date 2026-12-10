# 实验 6　分层系统

对应[第 6 章 分层系统](../theory/chapter-06.md) · 不需要显卡 · 第四步涉及大模型决策，无密钥时可按预录记录离线重放

前五个实验的叠积木任务（把红色积木放到绿色积木上）里，积木不会自己移动，而且每次做决策时仿真都会暂停等待。但在真实世界里，环境不会停下来等模型或流程做出决定。一旦物体自己在移动，做一次决策只要花上一两秒，按旧坐标发出的动作就会落空。即便物体不动，夹爪下降途中碰到旁边物体时，等整段动作走完才返回，同样来不及中途叫停。多步决策耗时较长，环境却一直在变化，只靠同一层逐次发指令，在这两种情况下都跟不上。按[第 6 章](../theory/chapter-06.md)的**分层**思路，可以把系统拆成快慢配合的两层：慢速上层负责决定抓哪块积木、放到哪里，高频下层持续读取观测并直接驱动关节。

本实验把任务场景换到持续运转的传送带，先用手写控制程序充当下层，每秒运行 50 次（每 0.02 秒一次），暂不用训练出来的策略模型，让机械臂追上并抓起移动中的红色积木。接着为下层补齐启动、查询和停止三个工具的调用约定与执行时间上限，处理上层停顿、决定迟到和中途取消等异常，最后用通用脚本把前六个实验的模块拼成一套完整的执行 Harness，逐个关闭已有模块来检验它们各自的作用。

<p align="center"><img src="./figs/experiment-06/opening-belt.gif" alt="布局 1 单层抓空与高频下层追踪抓取对照" width="860" style="width:860px"></p>

图 1 传送带布局 1 在 1 秒决策延迟下的对照（截取前 12 秒，两倍速播放，末帧标出整回合评分器结论）。左栏仍由上层一步步调用工具，不检查位置是否过时（图中标为“无时效”），瞄准框一直停在开局测得的旧坐标上。红色积木不断左移，夹爪最终只能抓空。右栏把抓取交给高频下层，启动后下层每 0.02 秒重新定位并追赶，不受上层 1 秒延迟拖累，顺利抓起红色积木并放到绿色积木上。

本实验在系统里的位置见图 2。图里标为“已装好”的模块来自前五个实验，本实验在 Harness 内新增“分层”模块。

<p align="center"><img src="./figs/experiment-06/map-exp06.svg" alt="实验 6 新增部分在系统中的位置" width="860" style="width:860px"></p>

图 2 实验 6 新增部分在系统中的位置。本实验的下层控制先用手写程序实现，后续可以替换为训练出来的策略模型。

## 实验目标

1. 在传送带场景下加入上层决策延迟，对比单层逐次调用与高频下层抓取，看清为何只靠检查位置有效期仍追不上移动物体。
2. 建立启动、查询与停止三个下层工具的调用约定和前提条件，看看把下层动作的时间上限调短，动作在半路停下后，上层怎么根据返回信息接着把任务做完。
3. 依次验证上层停顿、决定迟到与中途取消这三类异常，区分不同层面的时间限制，以及发出停止请求与确认机械臂停稳的差别。
4. 用通用脚本把前六个实验的模块拼成完整的执行 Harness，逐个关闭已有模块确认对应问题重现，并运行脚本检查机器人接入接口。

## 准备

沿用[实验总览](./index.md)配好的环境，在 `experiments` 目录下激活虚拟环境并进入实验 6 的目录：

```bash
source .venv/bin/activate
cd 06
```

后面的命令都在这个目录下执行。目录里包含五个代码文件和一个预录目录：

```text
lower.py     下层通用调度 Lower，按控制周期执行动作并判断是否停下，属于 Harness
loop.py      编排循环代码，属于 Harness，新增拦截迟到决定与结束前停止下层动作
run.py       本实验运行脚本，通过选项切换各步对照条件
count.py     用多个种子或布局批量运行 run.py 与评分器
chase.py     从执行记录梳理每次闭合夹爪时所用坐标何时测得，以及期间积木滑出多远
recorded/    预录的大模型传送带执行记录
```

`lower.py` 和 `loop.py` 与上一级 [`harness/`](https://github.com/datawhalechina/agentic-robotics/tree/main/experiments/harness) 目录里的版本完全相同。上一级目录还新增了机械臂下层实现 [`robots/gripper/lower.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/robots/gripper/lower.py)、传送带任务 [`tasks/belt.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/tasks/belt.py) 与评分器 [`grader/belt.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/grader/belt.py)，以及供两类任务共用的流程 [`tasks/stack_flow.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/tasks/stack_flow.py)、通用运行脚本 [`run.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/run.py) 和机器人接入检查脚本 [`tools/check_robot.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/tools/check_robot.py)。

## 第一步　追上移动中的积木

Harness ▸ 下层 ▸ 决策延迟与高频跟踪（[6.1](../theory/chapter-06.md#sec-6-1)–[6.2 节](../theory/chapter-06.md#sec-6-2)）

**目的**：在传送带场景下加入决策延迟，对比单层逐次调用和高频下层抓取，看清为何只靠检查位置有效期仍追不上移动物体。

**认识场景与看到问题**

传送带任务（`tasks/belt.py`）的指令和评判标准与叠积木一致，只多出一条匀速传送带。如图 3 所示，红色积木以 10 mm/s 向左移动，绿色和蓝色积木留在桌垫上不动。下文把命令行传入的随机种子称作布局编号，输出目录名仍沿用 `seed`。按 [6.2 节](../theory/chapter-06.md#sec-6-2)，从读取观测到做出决定的耗时称为**决策延迟**。

<p align="center"><img src="./figs/experiment-06/belt.svg" alt="传送带任务布局 1 的开局俯视图" width="860" style="width:860px"></p>

图 3 传送带布局 1 的开局俯视图。标尺标出了搬运和抓取两个高度下夹爪都能到达的 320 mm 区间。红色积木以 10 mm/s 向左移动，从当前起点移出这段区间约需 27 秒。

> **运行前算一算**：传送带速度为 10 mm/s，积木边长 32 mm。在 1 秒决策延迟下，单层流程从定位红色积木到首次闭合夹爪，中间要经过 5 次决策停顿和机械臂移动（一共约 9 秒）。如果不检查位置有效期，闭合时夹爪会落后多远？如果按 5 mm 的允许漂移量把位置有效期设为 0.5 秒，同样加上 1 秒决策延迟，夹爪还会下降几次？

先在布局 1 上跑一遍单层无有效期检查的对照。命令里用 `--no-lower` 关闭高频下层，用 `--no-limits` 关闭位置有效期检查，用 `--latency 1` 加入 1 秒决策延迟。跑完后用 [`chase.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/06/chase.py) 查看每次闭合时积木滑出的距离（脚本读取仿真器附带的积木真实坐标，仅用于事后分析，机器人运行时无法直接获取）：

```bash
python run.py 1 --task belt --no-lower --no-limits --latency 1
python chase.py out/belt-seed-1/record.jsonl
```

```
give_up：抓起红色积木：闭合以后夹爪的宽度是 24.9 mm，两指之间没有夹着物体，已经重试 2 次
  1.00 s 定位， 10.13 s 闭合，隔了 9.13 秒，积木走了  91.3 mm，没有夹住
 12.86 s 定位， 24.45 s 闭合，隔了 11.59 秒，积木走了 115.9 mm，没有夹住
 27.18 s 定位， 36.22 s 闭合，隔了 9.04 秒，积木走了  90.4 mm，没有夹住
```

三次闭合全在旧坐标处落空，分别落后 91.3 mm、115.9 mm 和 90.4 mm，都远超 32 mm 的积木边长。直觉上，既然问题出在沿用旧坐标，打开位置有效期，过时就作废重测，似乎就能避开抓空。下面去掉 `--no-limits`，启用默认的 0.5 秒位置有效期重跑同一布局（会覆盖 `out/belt-seed-1`），看看单靠有效期能不能解决：

```bash
python run.py 1 --task belt --no-lower --latency 1
```

```
give_up：抓起红色积木：重新定位了 3 次，到用的时候它的位置都已经作废（取得以后过了 1 秒，超过了 0.5 秒的时效）
```

刚测得的坐标经过 1 秒决策延迟，就已经超过了 0.5 秒的有效期（程序提示里写作“时效”）。程序连续重测了三次，每次测完坐标都一样过时，直到最终放弃，夹爪连一次都没下降。只要单次决策耗时比有效期长，反复重测也追不上移动中的积木。

**补上机制**

单层追不上，是因为每走一步都要等耗时 1 秒的决策。要避开这个时间差，可以把追踪和抓取整段交给每秒运行 50 次（每 0.02 秒一次）的下层来做。这样上层只需发一条 `grasp(color="red")` 指定目标，不再一步步回传坐标。下层则按 0.02 秒的周期在本地读取相机定位并估算积木移动速度，直接驱动夹爪去追。遇到夹爪下降挡住视野或开始闭合的情况，再让下层改按最后测得的位置和速度往前推算，并留出一点提前量来抵消机械臂的跟随滞后。

下面节选机器人侧 [`robots/gripper/lower.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/robots/gripper/lower.py) 抓取函数里的状态字典和每周期目标估计函数 `target`：

```python
    memo = {"closed": None, "holding": False}   # closed 是开始闭合的时刻
    def target():
        block, now = robot.locate(color), robot.now()
        if block is not None and memo["closed"] is None and not memo["holding"]:
            if "seen" in memo and now > memo["time"]:
                speed = [(block.x - memo["seen"][0]) / (now - memo["time"]), (block.y - memo["seen"][1]) / (now - memo["time"])]
                memo["speed"] = [0.8 * old + 0.2 * new for old, new in zip(memo.get("speed", speed), speed)]
            memo["seen"], memo["time"] = (block.x, block.y, block.z), now
        x, y, z = memo["seen"]
        vx, vy = memo.get("speed", (0.0, 0.0))
        ahead = now - memo["time"] + LEAD
        return x + vx * ahead, y + vy * ahead, z
```

相机能看到红色积木且夹爪尚未闭合时，`target` 持续更新位置，并把旧速度和新测出的速度按 0.8 和 0.2 做加权平滑，减少单次定位抖动。开始闭合后不再采纳新定位，避免夹指推挤积木时越追越偏。最后三行按经过时间加上 0.06 秒的提前量 `LEAD` 向前推算目标点，在视野被遮挡时衔接位置（真实相机的帧率通常低于 50 Hz 且识别有耗时，需要往前推算的时间会更长），同时抵消机械臂的跟随滞后。随后下层每周期驱动夹爪追上积木，对准后下降闭合，夹稳再抬起。

另外，上面对照实验里用来模拟决策延迟的 `delayed` 写在 Harness 侧 [`harness/decide.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/harness/decide.py)，在每次决策前推进仿真时钟：

```python
def delayed(decide, wait, seconds):
    def slow(view, tools):
        wait(seconds)
        return decide(view, tools)
    return slow
```

任务侧 [`tasks/belt.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/tasks/belt.py) 则按允许漂移 `DRIFT`（5 mm）与带速 `SPEED`（10 mm/s）算出红色积木 0.5 秒的位置有效期：

```python
def limits(speed=SPEED):
    """各个对象的位置过多久算过时，建状态时传进去。红色积木跟着带子走，默认的速度下是 0.5 秒。"""
    return {"red_block": DRIFT / speed} if speed else {}
```

**再运行与轨迹对比**

去掉 `--no-lower`，在布局 1 同样的 1 秒决策延迟下把抓取交给下层（会覆盖 `out/belt-seed-1`）：

```bash
python run.py 1 --task belt --latency 1
```

```
done：各个阶段都已完成
```

图 4 把刚跑过的不设位置有效期的单层对照与下层抓取画在同一时间轴上。上栏里，夹爪按 1.00 s 的旧坐标移过去后下降，在 10.13 s 闭合时，红色积木已经滑出 91.3 mm。下栏里，下层在 3.00 s 启动后，即便在上层做决定的 1 秒耗时（浅色竖带）内，夹爪曲线也持续向红色积木靠拢，在 5.94 s 追上并抓起积木。把对照扩到 0 到 99 共 100 个布局，1 秒延迟下单层开不开位置有效期，成功率都是 0 / 100，交给下层则达到 100 / 100（延迟 0 秒和 5 秒的 100 布局详表见[数据附录](./experiment-06-results.md)）。

<p align="center"><img src="./figs/experiment-06/chase.svg" alt="红色积木与夹爪沿传送带方向的位置" width="860" style="width:860px"></p>

图 4 布局 1、1 秒决策延迟下红色积木与夹爪沿传送带方向的位置（截自前 12 秒）。上栏采用单层逐次调用，夹爪在 10.13 s 闭合时落后 91.3 mm 而抓空。下栏高频下层在上层做决定期间也持续追赶，在 5.94 s 追上并抓起红色积木，随后搬向绿色积木。

<details>
<summary><strong>改一个条件</strong>：把决策延迟拉大到 10 秒，看下层的边界</summary>

先用评分器核实刚才跑通的 `out/belt-seed-1`，避免下一步覆盖目录后看不到结果，再把 `--latency` 改为 `10` 秒重跑布局 1：

```bash
python ../grader/belt.py out/belt-seed-1
python run.py 1 --task belt --latency 10
```

```
成功：红色积木稳定地放在绿色积木上
give_up：抓起红色积木：抓不了红色积木：机械臂无法到达这块积木现在的位置
```

决策延迟拉到 10 秒后，前两次定位加上准备发起 `grasp` 的第三次决策一共耗去 30 秒，已经超过图 3 里红色积木从起点移出可达段所需的约 27 秒。等 `grasp` 真正发出时，红色积木早已滑出可达段，门控直接拒绝了这次请求。

</details>

## 第二步　下层工具、门控与执行时间上限

Harness ▸ 下层 ▸ 下层工具、门控与执行时间上限（[6.2](../theory/chapter-06.md#sec-6-2)–[6.3 节](../theory/chapter-06.md#sec-6-3)）

**目的**：理清管理下层的三个工具约定和前提条件，看看把下层动作的时间上限调短，动作在半路停下后，上层怎么根据返回信息接着把任务做完。

**看到问题**

把抓取交给后台持续运行的下层后，随之出现三个问题。第一，上层发出 `grasp` 之后怎么知道下层做完没有，中途想放弃时又怎么叫停？第二，下层正在驱动机械臂时，如果上层同时再调用 `move_gripper` 之类会移动机械臂的工具，两边指令就会互相冲突。第三，按 [6.3 节](../theory/chapter-06.md#sec-6-3)的原则，下层动作不负责判断整个任务有没有成功，万一追不上或卡住也不能无休止地跑下去，需要为单次执行设一个最长耗时，即**执行上限**（`limit`）。

> **运行前想一想**：下层抓起移动中的红色积木通常需要近 3 秒。如果把默认的 8 秒执行上限调短到 1.5 秒，动作在半路停下，整回合会直接失败，还是上层能接手完成？

**补上机制**

要解决这三个问题，可以把机制拆成三块来配合（图 5）。第一，把下层包装成启动、查询和停止三个工具：上层发完启动指令就先返回，后续再查询进展或中途叫停，等下层停下后再按实际观测判断有没有抓成。第二，由下层调度在每个控制周期先检查结束条件、时间上限和途中异常，一旦触发就原地保持姿态并上报停下原因，把下一步交给上层决定。第三，由门控拦住冲突调用，下层正在执行时禁止上层再调用移动机械臂的工具，启动前也先确认积木可见且机械臂能够到达。

三个工具的具体约定见表 1。调用 `grasp` 后，工具一经受理就立刻返回 `finished: false`，表示动作已交给下层执行，效果先记作未知（`achieved: null`，不计入连续失败止损）。之后上层靠 `query` 等待并查询进展，同时顺带重置下层的有效期，防止上层长时间失联后下层继续独自运行。

动作停下后，`verify` 并不直接把停下原因当作成功，而是根据停下后的观测来判断：只有夹爪宽度落在 28 mm 到 50 mm 之间，并且夹持点高度 ≥ 55 mm，才判为 `achieved: true`。前者表示确实夹着 32 mm 积木（既不是约 25 mm 的空爪闭合态，也不是张开态），后者表示已抬起到搬运高度。此外，每当 `query` 报告动作停下，机器人侧的 `remember` 会把所抓积木以及距夹爪停下位置 75 mm 内的邻近积木一并作废。

表 1 管理下层的三个工具

| 工具 | 作用与约定要点 | 关键返回字段 |
|---|---|---|
| `grasp(color, yaw)` | 启动下层抓取，写明 50 Hz 控制频率、适用范围、8 秒上限与 6 秒有效期 | `accepted`、`finished: false`、`achieved: null` |
| `query(wait)` | 最多等 `wait` 秒查询状态，每次调用顺带重置有效期 | `running`，停下后附 `stopped_by`、`cause`、`seconds`、`position`、`width`、`achieved` |
| `stop()` | 向正在执行的下层动作发出停止请求 | `running`（请求时是否有动作在执行） |

<p align="center"><img src="./figs/experiment-06/layers.svg" alt="上层、下层调度与机械臂的三层交互" width="860" style="width:860px"></p>

图 5 上层、下层调度与机械臂三层交互。单步工具做完才返回并直通机械臂，下层每 0.02 s 先查五种停下原因，全不成立才继续执行。

Harness 侧通用调度 [`06/lower.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/06/lower.py) 的 `Lower.tick` 在每个控制周期依次检查五类停下条件，全不成立才调用 `step`：

```python
    def tick(self):
        action = self.action
        if action is None:
            return
        if action["cancelled"]:
            return self.end("cancelled")
        if action["done"]():
            return self.end("condition")
        if self.now() - action["started"] >= action["limit"]:
            return self.end("limit")
        if self.now() - action["renewed"] >= action["valid"]:
            return self.end("expired")
        for check in action["checks"]:
            cause = check()
            if cause:
                return self.end("interrupted", cause)
        action["step"]()
```

这五种停下原因（`stopped_by`）只描述这一段下层动作怎么结束，和上层循环的结束原因（`done`、`give_up` 等）彼此独立。前四项依次对应请求停止、满足结束条件、触及执行上限和超过有效期，最后的 `checks` 是一组可选的途中检查函数。本仿真用 `robot.touch()` 在闭合前读取夹指接触力，超过 15 牛就以 `interrupted` 停下。SO-101 这类低成本真机没有指尖力传感器，撞桌或卡死通常靠舵机电流和跟随误差拦截，轻碰小积木则靠选角避让与重测兜底（桌面叠积木的碰物中断案例留在练习 1 与数据附录）。

这五种停下条件都不成立时，`tick` 会在末尾调用一次 `action["step"]()`。`step` 不会一次把整段抓取做完，也不推进仿真时间，而是根据当前观测只算出下一个 0.02 秒周期的关节目标角度或夹爪开关指令，交给仿真物理步（真机上对应电机伺服）驱动机械臂走这一小步。

为防止上层和下层抢夺机械臂控制权，机器人侧 [`robots/gripper/lower.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/robots/gripper/lower.py) 新增了两条前提条件：`not_busy` 和 `can_grasp`：

```python
    def not_busy(name, arguments, observation):
        if name in MOVING and lower.action:
            return f"下层正在执行 {lower.action['about']['name']}，先用 query 等它停下，或者用 stop 让它停下"
    def can_grasp(name, arguments, observation):
        # ……
        if HELD < observation["gripper_width"] < CLOSED:
            return "夹爪里夹着东西，先放下"
        block = robot.locate(arguments["color"])
        if block is None:
            return "相机看不见这块积木，先把机械臂移开"
        if facing(robot, block) is None and facing(robot, block, 0.0) is None:
            return "机械臂无法到达这块积木现在的位置"
```

只要下层还有动作在执行，`not_busy` 就会拦下 `MOVING` 里的四个运动工具（`move_gripper`、`set_gripper`、`rest` 和 `grasp`）。`can_grasp` 则依次核对夹爪当前没有夹着物体（宽度不在 `HELD` 到 `CLOSED` 即 28 mm 到 50 mm 之间），相机能看见目标积木，以及机械臂能够到达积木所在位置。其中 `facing` 检查夹爪沿积木对边在搬运和抓取两个高度下是否都能到达，不可达时再试 0 弧度朝向（代码末尾还略去了显式传入 `yaw` 时的朝向检查）。

**再运行与关键帧验证**

在传送带布局 3、1 秒决策延迟下，把执行上限调短到 1.5 秒（`--limit 1.5`），随后运行评分器并查看执行记录的关键行（略去开局定位、中间移动与常规查询）：

```bash
python run.py 3 --task belt --latency 1 --limit 1.5
python ../grader/belt.py out/belt-seed-3
python ../harness/record.py out/belt-seed-3/record.jsonl
```

```
done：各个阶段都已完成
成功：红色积木稳定地放在绿色积木上
……
  5.52 s  5  query(wait=0.5)
          返回 {……"stopped_by": "limit", ……"seconds": 1.52, ……"width": 0.0716, "achieved": false, ……}
 12.30 s  11  query(wait=0.5)
          返回 {……"stopped_by": "limit", ……"seconds": 1.52, ……"width": 0.0333, "achieved": false, ……}
 14.02 s  12  move_gripper(x=0.2249, y=-0.011, z=0.06)
 15.02 s  13  get_robot_state()
          返回 {"accepted": true, ……"z": 0.0599, "width": 0.0322}
 28.75 s  结束  done  各个阶段都已完成
          halted true
```

虽然下层两次被 1.5 秒上限打断，整回合还是通过了评分。上层按 [`tasks/stack_flow.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/tasks/stack_flow.py) 的逻辑收到 `achieved: false` 后，会先命令夹爪原地抬到 60 mm 搬运高度（`z=0.06`）再读取宽度（见图 6）。第 5 次调用读回首次触及上限的结果时，夹爪停在 57 mm 高处，张开宽 71.6 mm（日志里记为 `0.0716` 米）。确认是空爪后，上层重新定位并让夹爪转过 90° 换方向重抓。第 11 次调用读回第二次触及上限的结果时，夹爪已经在 14 mm 低处夹住了红色积木（宽 33.3 mm），只是还没来得及抬起。夹爪原地抬起后再次测得宽度 32.2 mm，确认已夹住，上层便指挥机械臂直接把积木搬到绿色积木上。可见下层只负责上报停下原因、位置与夹爪宽度，单次触及执行上限不等于回合失败（100 个布局上的统计见[数据附录](./experiment-06-results.md)）。

<p align="center"><img src="./figs/experiment-06/limit-split.svg" alt="两次触及执行上限时夹爪的状态" width="860" style="width:860px"></p>

图 6 布局 3 把执行上限调短到 1.5 秒时，下层两次停下的瞬间（分别为 4.52 s 和 11.32 s，1 秒延迟后由第 5、11 次调用的 `query` 返回）。两栏虽然都报告 `stopped_by: limit`，但左栏张开着停在高处，右栏已经夹住红色积木，上层只需抬起确认宽度就能搬去放置。

<details>
<summary><strong>改一个条件</strong>：调快带速并加大延迟，观察环境变化触发门控拒收</summary>

在布局 3 上把 `--speed`（单位厘米每秒，默认 `1` 即 10 mm/s）调快到 `2`，同时把决策延迟设为 5 秒，再查看第 3 次调用。注意该命令会覆盖 `out/belt-seed-3`：

```bash
python run.py 3 --task belt --speed 2 --latency 5
python ../harness/record.py out/belt-seed-3/record.jsonl
```

```
give_up：抓起红色积木：抓不了红色积木：机械臂无法到达这块积木现在的位置
……
 15.00 s  3  grasp(color=red)
          返回 {"accepted": false, "reason": "机械臂无法到达这块积木现在的位置"}
 20.10 s  结束  give_up  抓起红色积木：抓不了红色积木：机械臂无法到达这块积木现在的位置
```

代码流程本身没有写错，但前两次定位加上准备发起 `grasp` 的第三次决策一共耗去 15 秒，红色积木已经随传送带前移 300 mm 滑出可达段，门控依据最新观测当场拦下了过时请求。

</details>

## 第三步　上层停顿、迟到决定与中途取消

Harness ▸ 下层与循环 ▸ 四类时间限制与三类异常（[6.4 节](../theory/chapter-06.md#sec-6-4)）

**目的**：分清不同层面的时间限制，依次验证上层停顿、决定迟到与中途取消这三类异常，以及发出停止请求与确认机械臂停稳的差别。

**三类异常与四类时间限制**

两层异步配合时，时间差和中途打断会带来三类典型异常（[6.4 节](../theory/chapter-06.md#sec-6-4)）。第一，**上层停顿**：下层已经开始执行，但上层因大模型卡顿或网络延迟几十秒没来查询。为防上层失联后下层继续独自运行，需要给下层设一个**有效期**（`valid`），上层每次调用 `query` 续一次期，超过这段时间上层还没来查询，下层就自动停下并保持姿态。第二，**决定迟到**：上层花了几十秒才做出决定，送达时所依据的观测早已过时，循环需要按**决定时效上限**（`max_age`）直接拒收这份过时调用，下一轮重新观测。第三，**中途取消或回合结束**：不管回合因什么原因退出，下层可能还在驱动机械臂，循环不能只发一句停止请求就立刻结束，必须通过 `halt` 等机械臂物理停稳后再结束回合。

加上前两步的位置有效期和执行上限，系统里一共有四类不同层面的时间限制。图 7 把它们画在同一条相对时间轴上，职责分工见表 2。

<p align="center"><img src="./figs/experiment-06/four-clocks.svg" alt="四类时间限制的统一相对时间轴" width="860" style="width:860px"></p>

图 7 四类时间限制在统一相对时间轴上的对照（起算时间为零点，执行上限与有效期按演示值 1.5 s、1 s 画出，默认值见表 2）。实心条表示下层正在执行，空心条表示保持姿态，竖虚线表示上限。

表 2 四类时间限制的分工

| 限制 | 默认值 | 把关方 | 起算时间与超出后果 |
|---|---|---|---|
| 位置有效期（图 7 标作“位置时效”，`limits`） | 0.5 s | `State` | 测得物体时起算，超时标为 `void`，复用前重测 |
| 执行上限（`LIMIT`） | 8 s | `Lower.tick` | `grasp` 启动时起算，超时以 `limit` 停下并保持姿态 |
| 有效期（`VALID`） | 6 s | `Lower.tick` | 最近一次 `grasp` 或 `query` 起算，超时以 `expired` 停下并保持姿态 |
| 决定时效上限（`max_age`） | 10 s | `loop.run` | 读取观测时起算，超时拒收该调用并由下一轮重测 |

**补上机制**

首先看有效期续期：机器人侧 [`robots/gripper/lower.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/robots/gripper/lower.py) 的 `query` 每次被调用时，都会先调用 Harness 侧 [`06/lower.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/06/lower.py) 的 `renew` 重置计时起点：

```python
    def renew(self):
        if self.action:
            self.action["renewed"] = self.now()
```

```python
    def query(wait=0.0):
        lower.renew()
        # ……
```

接着看迟到决定拦截：[`06/loop.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/06/loop.py) 在读取观测时记下时间 `observed`，等决定送达后算出耗时 `took`，一旦超过 `max_age` 就直接拒收，不再进入门控与执行：

```python
        took = now() - observed   # 从取观测到决定作出用了多久
        if max_age is not None and took > max_age:   # 决定来迟了：不执行，下一轮重新取观测
            result = {"accepted": False, "reason": f"做这个决定用了 {took:g} 秒，超过了 {max_age:g} 秒，它依据的观测已经过时"}
        else:
            result = execute(tools, call, observation, rules)
```

最后看结束前确认停稳：[`06/loop.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/06/loop.py) 用 `ending(halt)` 包装结束函数，不论回合以哪种原因退出，写最后一行记录前都会先调用机器人侧 [`robots/gripper/lower.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/robots/gripper/lower.py) 提供的 `halt`（其中 `SETTLE` 为 0.1 秒）：

```python
def ending(halt):
    if halt is None:
        return finish
    def halted(record, reason, text):
        stopped = halt()
        record.add("finish", reason=reason, text=text, halted=stopped)
        return {"reason": reason, "text": text, "halted": stopped}
    return halted
```

```python
    def halt():
        lower.stop()
        for _ in range(round(1.0 / SETTLE)):   # 最多等 1 秒
            before = robot.observe()["gripper_position"]
            robot.wait(SETTLE)
            if lower.action is None and robot.observe()["gripper_position"] == before:
                return True
        return False
```

`observe()` 返回的坐标保留四位小数（0.1 mm），因此在仿真里机械臂静止后可以直接用 `==` 判断停稳。真机传感器有噪声，需要改用允许波动阈值来判断。另外，软件层面的停止不能代替硬件急停开关。

**依次验证三类异常**

**上层停顿**：在布局 3 首次调用 `query` 时模拟上层停顿 30 秒（`--stall 30`），并把有效期调短到 1 秒（`--valid 1`）。脚本遇到延迟或停顿会自动把回合时间预算放宽到 900 秒：

```bash
python run.py 3 --task belt --stall 30 --valid 1
```

```
give_up：抓起红色积木：抓不了红色积木：机械臂无法到达这块积木现在的位置
```

下层刚跑 1.00 秒就因 `expired` 停下并保持姿态，红色积木在随后的 29 秒里滑出了可达段，上层恢复后重新发出的 `grasp` 请求被门控拒收。改用默认 6 秒有效期时，下层在 3.16 秒就能抓起积木原地待命（对照见下方折叠区与[数据附录](./experiment-06-results.md)）。对原地保持姿态的机械臂来说，这个例子主要说明有效期不能设得太短。换成持续行驶的移动底盘，上层失联后若有效期过长、底盘继续往前开，反而会带来安全风险。

**迟到决定**：如果在默认带速下迟到 30 秒，积木早滑出可达段被门控拦下，看不出按旧坐标下降抓空的现象。因此这里把带速降到四分之一（`--speed 0.25`，即 2.5 mm/s），加上 `--late 30` 后，脚本会自动退回单层逐次调用，并让第一次下降的决定迟到 30 秒。下面对比不设上限与加上 `--max-age 10` 的结果（后一条命令会覆盖 `out/belt-seed-1`）：

```bash
python run.py 1 --task belt --speed 0.25 --late 30
python run.py 1 --task belt --speed 0.25 --late 30 --max-age 10
```

```
done：各个阶段都已完成
done：各个阶段都已完成
```

> **对照输出想一想**：两遍终端都打印了完成且都能通过评分，那两遍的第一次闭合分别夹住了什么？

两遍的差别见图 8。不设上限时，机械臂按 30 秒前的旧坐标下降，到 34.31 s 闭合时红色积木已经滑出 78.6 mm，夹爪抓空（宽 24.9 mm），只能退回重测再抓。加上 `--max-age 10` 后，循环在 32.88 s 拒收了迟到调用，上层重新定位后，夹爪在 35.77 s 首次闭合便一次夹住（期间只滑出 1.7 mm）。在 100 个布局上，加上决定时效上限后，按旧坐标下降抓空的次数从 100 次降到了 0 次（详表见[数据附录](./experiment-06-results.md)）。

<p align="center"><img src="./figs/experiment-06/late-decision.svg" alt="迟到决定之后首次闭合的两种结果" width="860" style="width:860px"></p>

图 8 布局 1 在慢带速、下降决定迟到 30 秒时的首次闭合对照。左栏不设上限，按旧坐标下降偏出 78.6 mm 抓空。右栏设 10 秒上限，拒收迟到调用并重测后一次夹住。

**中途取消**：在布局 3 上，于 `grasp` 启动 1 秒后发起取消（会覆盖 `out/belt-seed-3`）：

```bash
python run.py 3 --task belt --cancel 1
```

```
cancelled：收到了取消的请求
```

图 9 展示了取消后的时间过程。1.00 s 收到取消请求并调用 `halt` 后，因为 1.00 s 正落在控制周期边界，下层立刻响应并在单个 0.005 s 仿真步内（1.005 s）停下并保持姿态，但机械臂惯性仍有约 0.2 mm 余动。`halt` 每 0.1 秒读一次夹持点位置，直到 1.20 s 和 1.30 s 连续两次读数完全一致才返回 `True`，再由循环在结束记录里写入 `halted: true`。发出停止请求与确认机械臂停稳是两个独立环节。

<p align="center"><img src="./figs/experiment-06/cancel-halt.svg" alt="中途取消后的请求停止与确认停稳" width="860" style="width:860px"></p>

图 9 布局 3 中途取消时间轴。1.00 s 发出停止请求后，下层在 0.005 s 后（1.005 s）停下，但确认机械臂物理停稳一共耗时 0.30 s。

<details>
<summary><strong>改一个条件与逐行核验</strong>：查看取消和拦截记录，对比默认有效期与放宽决定时效上限</summary>

先查看刚才留下的取消记录（`out/belt-seed-3`）和拦截迟到决定后的追踪结果（`out/belt-seed-1`）：

```bash
python ../harness/record.py out/belt-seed-3/record.jsonl
python chase.py out/belt-seed-1/record.jsonl
```

```
……
  1.00 s  5  query(wait=0.5)
          返回 {"accepted": true, "finished": true, "running": true, ……}
  1.30 s  结束  cancelled  收到了取消的请求
          halted true
 33.23 s 定位， 35.77 s 闭合，隔了 2.54 秒，积木走了   1.7 mm，夹住了
```

再对照默认 6 秒有效期（去掉 `--valid 1`），以及把 `--max-age` 放宽到 `40` 秒（大于 30 秒迟到）后的结果：

```bash
python run.py 3 --task belt --stall 30
python run.py 1 --task belt --speed 0.25 --late 30 --max-age 40
python chase.py out/belt-seed-1/record.jsonl
```

```
done：各个阶段都已完成
done：各个阶段都已完成
  2.88 s 定位， 34.31 s 闭合，隔了 31.43 秒，积木走了  78.6 mm，没有夹住
 35.04 s 定位， 38.23 s 闭合，隔了 3.20 秒，积木走了   7.7 mm，夹住了
```

在默认 6 秒有效期内，下层顺利抓起积木，上层恢复后完成了整个回合。把 `max_age` 放宽到 40 秒后，迟到调用没有被拦下，立刻退回偏出 78.6 mm 抓空的情况。

</details>

## 第四步　拼齐六个实验的执行 Harness

执行 Harness ▸ 统一装配、消融验证与接口检查（[6.1](../theory/chapter-06.md#sec-6-1) / [1.2](../theory/chapter-01.md#sec-1-2) / [2.4 节](../theory/chapter-02.md#sec-2-4)）

**目的**：用通用脚本拼齐前六个实验的完整执行 Harness，先跑通传送带大模型重放，再通过消融实验逐个关闭已有模块确认对应问题重现，最后运行脚本检查机器人接入接口。

**补上机制**

前六个实验的目录里各自维护了一个专用运行脚本，这一步要把它们收进上一级通用入口 [`experiments/run.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/run.py)，同时完成三件事。第一，按名称动态加载任意任务、机器人和可选下层，把前六个实验的所有模块拼成一套完整的执行 Harness。第二，做**消融实验**（ablation）：系统拼齐后，为了确认前面每一步加入的模块确实不可或缺，脚本提供 `--without` 开关，固定其余部分不变，每次只关闭一个模块（下层、结束前确认、状态或门控），回到它原本要解决的典型场景重跑，看对应问题会不会立刻重现。第三，提供不驱动机械臂的接口检查脚本 [`tools/check_robot.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/tools/check_robot.py)，方便换机器人时先核对必备方法和返回字段。

下面是 [`experiments/run.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/run.py) 的核心装配代码与末尾三行 `run(...)` 调用（相比实验 5，主循环新接上了 `max_age` 和 `halt` 两个参数）：

```python
task = importlib.import_module(f"tasks.{args.task}")
if args.robot not in task.ROBOTS:
    sys.exit(f"任务 {args.task} 建在 {'、'.join(task.ROBOTS)} 的模型上，不支持 {args.robot}")
flow = importlib.import_module(f"tasks.{getattr(task, 'FLOW', args.task + '_flow')}")
# ……
world = task.World(args.seed)
package = importlib.import_module(f"robots.{args.robot}")
robot = package.connect(world)
part = importlib.import_module(f"robots.{args.robot}.tools")
tools, rules, remember, halt = part.tools(robot), part.rules(robot), part.remember, None
layered = (Path(package.__file__).parent / "lower.py").exists() and "lower" not in without
if layered:
    lower = importlib.import_module(f"robots.{args.robot}.lower")
    tools, rules = tools + lower.tools(robot), rules + lower.rules(robot)
    remember, halt = lower.remember, lower.halt(robot)
# ……
if "gate" in without:
    rules = ()
if "state" in without:
    remember, select = None, None
confirm = None if "confirm" in without else flow.confirming(state)
# ……
end = run(task.INSTRUCTION, tools, decide, robot.observe, robot.now, record, rules=rules,
          max_time=args.max_time, confirm=confirm, select=select, state=state, remember=remember,
          max_age=getattr(task, "MAX_AGE", None), halt=halt)
```

**完整运行与消融实验**

先用完整 Harness 重放预录的大模型传送带回合 [`recorded/belt-seed-3.jsonl`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/06/recorded/belt-seed-3.jsonl)。传入 `--record` 时脚本会自动切到重放模式，并从记录首行读出布局编号，默认写入 `out/replay-belt-seed-3`。如果想改跑代码流程，可执行 `python ../run.py --robot gripper --task belt --latency 1`（省略 `--seed` 默认取 0 号布局）。已配好密钥时也可换成 `--decide model` 在线试跑：

```bash
python ../run.py --robot gripper --task belt --record recorded/belt-seed-3.jsonl
```

```
done：红色积木已成功放置在绿色积木之上，机械臂已收回。
```

接着开始消融实验，逐个关闭前几个实验装入的模块。主线里先关闭实验 6 的下层与实验 4 的结束前确认（默认输出分别写入 `out/belt-seed-0-without-lower` 和 `out/replay-stack-seed-16-without-confirm`）：

```bash
python ../run.py --robot gripper --task belt --latency 1 --without lower
python ../run.py --robot gripper --task stack --record ../04/recorded/seed-16.jsonl --without confirm
```

```
give_up：抓起红色积木：重新定位了 3 次，到用的时候它的位置都已经作废（取得以后过了 1 秒，超过了 0.5 秒的时效）
done：已把红色积木放到绿色积木上面并收回机械臂
```

关闭下层后，1 秒延迟的传送带任务立刻退回坐标过期、夹爪无法下降的状态。关闭结束前确认后，在实验 4 里原本会被驳回重做的种子 16 上，回合直接误报完成并退出（评分器会判失败）。表 3 汇总了四项模块关闭后的重现现象，关闭状态与门控的命令放在下方折叠区。

表 3 逐个关闭 Harness 模块后的消融结果

| 关闭的模块 | 对应实验 | 测试场景 | 重现的问题 |
|---|---|---|---|
| `--without lower` | 实验 6 | 传送带延迟 1 秒 | 坐标还没用就过期，夹爪未下降便放弃 |
| `--without confirm` | 实验 4 | 种子 16 预录重放 | 首次落空后未被驳回，直接误报完成退出 |
| `--without state` | 实验 5 | 种子 3 预录重放 | 遮挡下无旧坐标可比，放偏 18 mm 仍误报完成 |
| `--without gate` | 实验 2 | 种子 2 预录重放 | 第 8 次夹爪闭合低位下降到 `z = 0.03` 被放行并硬压绿色积木（仅因预录第 9 次抬高才仍报 `done`） |

最后运行不驱动机械臂的接入检查脚本，核对机器人侧全部接口约定（折叠中段常规通过项）：

```bash
python ../tools/check_robot.py --robot gripper --task stack
```

```
通过　　  connect 返回的对象有 observe() 和 now()
通过　　  观测是一个能写成 JSON 的字典：gripper_position、gripper_width
……
通过　　  rules(robot) 返回的每一条前提接受三个参数：名称、参数和观测：4 条
通过　　  带 verify 的工具，verify 接受四个参数……move_gripper、set_gripper、grasp、query
通过　　  remember 接受五个参数：状态、调用、结果、观测和时刻
通过　　  有下层时提供 query 和 stop 两个工具
通过　　  没有动作在执行时，query 返回 running 为 false：{"running": false}
通过　　  没有动作在执行时，stop 可以调用
通过　　  halt() 返回下层是否已经停下
各项都通过了。这个脚本没有让机器人运动，各个工具的行为是否正确，要另外运行回合来检查。
```

**完整装配与残余失误**

到这里，前六个实验的执行 Harness 已经全部装齐（图 10，各实验模块与 `run` 参数的对应关系见表 4）。静态检查只能核对接口签名和空闲返回，动作准确度与时间限制仍须靠实际运行检验。

<p align="center"><img src="./figs/experiment-06/map-exp06-complete.svg" alt="前六个实验拼齐后的完整执行 Harness" width="860" style="width:860px"></p>

图 10 前六个实验拼齐后的完整执行 Harness。除右侧待接入的技能库外，记录、评分器与 Harness 内五个核心模块均已就位。

表 4 前六个实验执行 Harness 装配总表

| 实验 | 装入的模块 | 接入 `run(...)` 的核心参数 |
|---|---|---|
| 1 | 执行记录与独立评分器 | `record`、`observe`、`now` |
| 2 | 工具定义与入口门控 | `tools`、`rules` |
| 3 | 编排循环、预算与取消 | `instruction`、`decide`、`max_turns`、`max_time`、`cancelled` |
| 4 | 效果检查、确认与恢复 | 工具 `verify`、`confirm`、`max_failures` |
| 5 | 状态、作废、输入与经验 | `state`、`remember`、`select`、`experience` |
| 6 | 高频下层与异常处置 | `max_age`、`halt`（加三个下层工具与两条前提条件） |

我们汇总了大模型的 120 个归档回合（图 11），包含无延迟的叠积木（种子 0–29 各跑两遍）与 1 秒延迟的传送带（布局 0–29 各跑两遍）。全部 120 次首次下层 `grasp` 都顺利抓起（120 / 120），最终 114 / 120 通过评分。仅存的 6 次失误全部出在抓起之后由大模型逐次调用放置的阶段：松手后未先抬起 3 次，撞偏积木 2 次，连续移向不可达位置 1 次（详表与评测条件见[数据附录](./experiment-06-results.md)）。

<p align="center"><img src="./figs/experiment-06/llm-outcomes.svg" alt="大模型传送带回合与归档失误统计" width="860" style="width:860px"></p>

图 11 左栏为预录大模型传送带回合（`belt-seed-3`）第 5 次调用抓起瞬间，右栏为两任务合并的 120 回合归档汇总。

<details>
<summary><strong>补做其余消融并检验接口缺项</strong>：评分核验、关闭状态与门控，以及去掉 <code>stop</code> 跑接口检查</summary>

先对主线的完整重放回合与关闭结束前确认的回合分别运行评分器：

```bash
python ../grader/belt.py out/replay-belt-seed-3
python ../grader/stack.py out/replay-stack-seed-16-without-confirm
```

```
成功：红色积木稳定地放在绿色积木上
失败：红色积木不在绿色积木上
```

再补做关闭状态（实验 5）与关闭门控（实验 2）两项消融，并查看关闭门控后第 8 次调用的记录：

```bash
python ../run.py --robot gripper --task stack --record ../04/recorded/seed-3.jsonl --without state
python ../grader/stack.py out/replay-stack-seed-3-without-state
python ../run.py --robot gripper --task stack --record ../03/recorded/seed-2.jsonl --without gate
python ../harness/record.py out/replay-stack-seed-2-without-gate/record.jsonl
```

```
done：红色积木已成功叠放在绿色积木上方，机械臂已收回。
失败：红色积木不在绿色积木上
done：红色积木已抓取并放置到绿色积木上，机械臂已收回。
……
  6.21 s  8  move_gripper(x=0.1637, y=0.0408, z=0.03, yaw=1.4361)
          返回 {"accepted": true, "finished": true, "reached": false, ……"achieved": false, ……}
          blocks {"red": [0.1685, 0.0449, 0.0394], "green": [0.1659, 0.0419, 0.0112], ……}
```

最后故意去掉 `stop` 工具重跑静态接口检查：

```bash
python ../tools/check_robot.py --robot gripper --task stack --without stop
```

```
……
没有通过  有下层时提供 query 和 stop 两个工具：缺少 stop
有 1 项没有通过。这个脚本没有让机器人运动，各个工具的行为是否正确，要另外运行回合来检查。
```

关闭状态后，实验 4 种子 3 放偏 18 mm 的回合不再被驳回，直接误报完成。关闭门控后，种子 2 第 8 次闭合低位下降未被拦截，闭合的夹爪把绿色积木从正常的 `0.0159` 米压低到 `0.0112` 米。去掉 `stop` 后，接口检查也准确标出了缺项。

</details>

## 换一台机器人

通用下层调度 `Lower`、迟到决定拦截与结束前停稳确认均不绑定这台机械臂，运动与安全阈值也全部隔离在机器人侧和任务侧，三方分工见表 5。若厂商控制器自带下层，可直接绕过 `Lower`，只需让三个工具按相同约定返回。日后替换为训练出来的策略模型时，只改下层的 `step` 函数即可（注意本仿真下层未计入策略推理耗时）。断联后保持平衡、缺少指尖力传感器和指令须持续刷新等九类迁移情形，见[实验 6 数据附录](./experiment-06-results.md)。

表 5 换一台机器人或任务时的三方分工

| 归属 | 负责内容 | 换机器人或任务时是否修改 |
|---|---|---|
| Harness（[`lower.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/06/lower.py)、[`loop.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/06/loop.py)、[`run.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/run.py)） | 通用下层周期调度、迟到决定拦截、结束前停稳确认与动态装配 | 不修改 |
| 机器人侧（[`robots/gripper/lower.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/robots/gripper/lower.py)） | 下层动作、三个下层工具的调用约定、忙碌与可达前提条件、`halt` 及各项运动与安全阈值 | 换机器人时重新实现 |
| 任务侧（[`tasks/belt.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/tasks/belt.py)、[`stack_flow.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/tasks/stack_flow.py)） | 动态场景、对象位置有效期 `limits`、决定时效上限 `MAX_AGE` 与评分器 | 换任务时重新编写 |

## 练习

1. **桌面叠积木的途中碰物检查**：运行 `python run.py 594`（默认接触力上限 15 牛）与 `python run.py 594 --force inf`（关闭途中检查），每次跑完后分别用 `python ../harness/record.py out/stack-seed-594/record.jsonl` 查看抓取阶段 `blocks` 中绿色积木的坐标变化。两遍评分器都判成功，但开启默认检查时，第 6 次调用的 `query` 返回了 `interrupted`，绿色积木的位移控制在 0.45 mm 左右，关闭检查后被推开了多远？结合 SO-101 没有指尖力传感器的特点，讨论真机上可以用什么方式弥补。
2. **降低下层视觉更新频率**：打开 `../robots/gripper/lower.py` 的 `target()`，临时加一个从 0 开始计数的计数器（保证第 0 拍先调用 `robot.locate(color)` 初始化 `memo["seen"]`），每 5 个控制周期（10 Hz）才调用一次 `robot.locate(color)`，其余周期按最后记录的位置和速度向前推算。随后运行 `python run.py 1 --task belt --latency 1` 与 `python ../grader/belt.py out/belt-seed-1`，并可顺手在 `Lower.tick()` 与 `target()` 计次打印，确认抓取依然成功且停下检查仍保持 50 Hz 运行。验证完把 `../robots/gripper/lower.py` 恢复原样。
3. **探测传送带速度边界**：保持默认 8 秒执行上限和 1 秒决策延迟不变，在布局 1 上依次运行 `python run.py 1 --task belt --latency 1 --speed 5`（5 厘米每秒）与 `--speed 10`（10 厘米每秒），并查看每次执行记录的 `grasp` 和 `query` 返回。为什么 5 厘米每秒时先触及执行上限并丢失目标，而 10 厘米每秒时在 `grasp` 入口就被门控直接拒收？

## 小结

- **高频下层追上移动物体**：在传送带与 1 秒决策延迟下，只要单次决策耗时比位置有效期长，反复重测也追不上移动中的积木。将抓取交给每秒运行 50 次的下层后，下层在本地持续定位并按速度向前推算，100 个布局上的成功率从 0 升至 100。
- **下层工具、门控与执行时间上限**：上层用 `grasp`、`query`、`stop` 管理下层动作，门控在忙碌或不可达时直接拒收。下层只汇报停下原因、位置与夹爪宽度，不判断任务是否完成，因此动作触及执行上限停在半路时，上层仍可原地抬起并读取宽度，再决定重抓还是直接放置。
- **四类时间限制与三类异常**：位置有效期、执行上限、有效期与决定时效上限分别对应状态过期、单段耗时、上层停顿和迟到调用。中途取消时，还要分清发出停止请求与确认机械臂停稳两个环节。
- **六个实验的完整装配与消融检验**：通用运行脚本将前六个实验的模块按名称组装起来。通过消融实验逐个关闭下层、结束前确认、状态或门控中的任意一项，对应实验的问题都会立刻重现。静态接口检查则在不驱动机械臂的前提下核对新机器人的接入接口。

## 下一个实验

高频下层解决了移动抓取问题，但代码流程里的放置步骤依然写死了固定高度（按 32 mm 高的绿色积木下降到 0.046 米，并按 0.048 米核对结果），一旦下方绿色积木高度改变就会撞倒或误判。大模型编排时，120 个归档回合中仅存的 6 次失误也全部出在抓起之后逐次调用工具放置的阶段。在[实验 7 技能](./experiment-07.md)里，我们会把这套放置做法写成可复用的独立技能，配齐适用条件和验证流程，补上系统图右侧待接入的“技能库”。
