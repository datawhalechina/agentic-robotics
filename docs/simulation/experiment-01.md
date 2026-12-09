# 实验 1　评分器和执行记录

对应[第 1 章 导论](../theory/chapter-01.md) · 不需要大模型和显卡

Harness 是连接大模型与机器人本体的代码和规则（见第 1 章 [1.2 节](../theory/chapter-01.md#sec-1-2)），负责获取观测、把决定转换成机器人动作并检查执行结果。后面的实验会依次给它加上门控、编排循环、监控与恢复、记忆和下层控制。每加一项机制，都要在相同的任务上对比改动前后的结果，才能确认它有没有起作用。为此先要解决两件事：独立判定每次运行是否真的完成了任务，以及在失败时留下可追溯的过程记录。本实验暂不接入大模型，先用一个按固定步骤执行的脚本驱动仿真机械臂把红色积木叠到绿色积木上，把**独立评分器**和**执行记录**准备好。

<p align="center"><img src="./figs/experiment-01/opening-seed-51.gif" alt="种子 51 脚本运行与评分器、执行记录对照" width="860" style="width:860px"></p>

图 1 同一失败回合（种子 51）的对照，按两倍速播放。左栏直接运行脚本，终端最终只打印一行“完成”；右栏叠出了脚本开头读到的绿色积木位置（虚线框）、实际偏离原位的距离、实时追加的执行记录（标出异常的那一步）以及末尾独立评分器的失败判定。

图 1 右栏的两项工具在系统里各有归属，位置见图 2。**执行记录**属于 Harness，记下每个动作的参数、返回值和观测；**独立评分器**由任务提供，画在智能体之外，只在回合结束后读取保存下来的环境状态，判定任务是否成功。

<p align="center"><img src="./figs/experiment-01/map-exp01.svg" alt="实验 1 新增部分在系统中的位置" width="860" style="width:860px"></p>

图 2 实验 1 新增部分在系统中的位置。后续各章会沿用同一张全局底图，逐章点亮新装入的模块。

## 实验目标

1. 运行叠积木脚本，看到它不管有没有成功都会报告完成，失败后也查不出错在哪一步。
2. 用独立评分器批量检验多个回合，找出脚本误报完成的失败情况。
3. 给脚本加上执行记录，按记录回溯并查明失败回合错在哪一个动作。

## 准备

先按[实验总览](./index.md)配置好环境，然后在 `experiments` 目录下激活虚拟环境并进入实验 1 的目录：

```bash
source .venv/bin/activate
cd 01
```

后面的命令都在这个目录下执行。目录里共有四个代码文件：

```text
run.py                叠积木脚本
count.py              用多个种子批量运行脚本和评分器
record.py             执行记录的精简实现，属于 Harness
run_with_record.py    加上执行记录后的脚本
```

机器人、任务和评分器的共用代码放在上一级目录里，详见[实验总览](./index.md)中的“代码组织”。

## 第一步　运行叠积木脚本

起步 ▸ 叠积木脚本基线（[1.1 节](../theory/chapter-01.md#sec-1-1)）

**目的**：运行叠积木脚本 `run.py`，看清只凭它的输出无法判断任务是否成功，单看结果也查不出错在哪一步。

**认识场景与脚本**

这个实验使用一台末端带夹爪的桌面机械臂（仿真采用开源模型 SO-101）。任务里用**种子**（seed）确定桌垫上红、绿、蓝三块积木的初始摆放位置：种子相同，生成的起始布局就相同。从起始布局到运行结束，称为一个**回合**（episode）。

脚本通过表 1 中的三种底层动作控制机械臂，长度以米为单位，角度以弧度为单位。

表 1 机械臂的三种底层动作

| 动作 | 作用 | 返回值 |
|---|---|---|
| `move_gripper(x, y, z, yaw)` | 把夹持点移到指定坐标，保持夹爪竖直（可选参数 `yaw` 控制水平朝向） | 动作结束时离目标的距离 |
| `set_gripper("open")` / `set_gripper("close")` | 张开或闭合夹爪 | 动作结束时两个夹指之间的宽度 |
| `rest()` | 把机械臂收回到底座旁边 | `"ok"` |

坐标系原点在机械臂底座上，x 轴指向正前方，y 轴指向左侧，z 轴向上，桌垫表面为 z = 0。夹爪有一个固定夹指和一个活动夹指，动作里的位置指两指之间的**夹持点**。张开时活动夹指从夹持点向外探出约 54 mm（图 3 右栏）。

<p align="center"><img src="./figs/experiment-01/frame.svg" alt="坐标系、起始布局与夹持点的四个高度" width="860" style="width:860px"></p>

图 3 坐标系、种子 1 起始布局与夹持点的四个高度档位。左栏标出积木中心可能出现的扇环范围，右栏按真实夹爪外形标出四个高度。

`run.py` 的核心代码如下，省略了路径与命令行参数读取（完整代码见 [`01/run.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/01/run.py)）：

```python
TRAVEL, GRASP, PLACE, CLEAR = 0.060, 0.012, 0.046, 0.075   # 夹爪的四个高度，单位是米

world = stack.World(seed)
robot = connect(world)
# ……

# 观察：直接读取仿真环境里积木的真实位置
red, green = world.block("red"), world.block("green")

# 决定：动作是事先写好的
steps = [
    ("set_gripper", "open"),
    ("move_gripper", red.x, red.y, TRAVEL, red.yaw),
    ("move_gripper", red.x, red.y, GRASP, red.yaw),
    ("set_gripper", "close"),
    ("move_gripper", red.x, red.y, TRAVEL),
    ("move_gripper", green.x, green.y, TRAVEL),
    ("move_gripper", green.x, green.y, PLACE),
    ("set_gripper", "open"),
    ("move_gripper", green.x, green.y, CLEAR),
    ("rest",),
]

# 行动：逐个执行
for action, *arguments in steps:
    returned = getattr(robot, action)(*arguments)

# 检查：这个脚本没有检查
print("完成")

# 把仿真环境最后的状态存下来，供评分器读取
(out / "run.json").write_text(json.dumps({"robot": "gripper", "task": "stack", "seed": seed}))
world.save(out / "final_state.npy")
```

脚本先创建仿真环境并连接机械臂，然后直接读取仿真里红色和绿色积木的坐标（真机上无法直接读取这类真实坐标，需借助相机定位）。抓取时传入 `red.yaw` 让两指正对红色积木侧面，搬运和放下时省略朝向参数保持当前角度。脚本用 `for` 循环依次执行十个动作，虽把返回值赋给了 `returned`，却既没读取也没检查。循环结束后，脚本直接打印“完成”，再把元信息 `run.json` 和结束时的状态 `final_state.npy` 存进 `out/seed-<种子>` 目录。

> **运行前想一想**：`steps` 列表里，同一组水平坐标 `(red.x, red.y)` 和 `(green.x, green.y)` 为什么连续出现好几次？
>
> 这是为了让夹爪在原地竖直升降。夹住红色积木后先升到 `TRAVEL` 再平移，松开后先升到 `CLEAR` 再收回，可以避免水平移动时扫倒桌上的积木。

**运行与观察**

先用种子 1 和种子 51 各运行一次 `run.py`：

```bash
python run.py 1
python run.py 51
```

```
完成
完成
```

两个回合的终端输出一模一样。再用截图工具把两个回合结束时的画面存成图片：

```bash
python ../tools/picture.py out/seed-1
python ../tools/picture.py out/seed-51
```

```
out/seed-1/final.png
out/seed-51/final.png
```

打开生成的两张宽视角画面（图 4），结果截然相反：种子 51 结束时红色积木停在绿色积木旁的桌垫上，而种子 1 的红色积木叠在绿色积木上。

<p align="center"><img src="./figs/experiment-01/finals-51-1.svg" alt="种子 51 与种子 1 的结束画面对照" width="860" style="width:860px"></p>

图 4 种子 51 与种子 1 回合结束时的宽视角画面，对应本地生成的 `final.png`。两边的终端都打印了“完成”，但左栏已经失败。

这一步暴露出两个缺口。首先，`run.py` 跑完动作就打印“完成”，并不检查积木是否叠好，因此只看终端看不出有没有成功，而靠人眼逐张看图又无法应对上百个回合的批量测试。其次，`out/seed-51` 目录里只存了结束时的状态，没有动作过程记录，单凭结束画面查不出究竟错在哪一步。

<details>
<summary><strong>改一个条件</strong>：换用种子 2 运行脚本并导出结束画面</summary>

换一个种子会重新生成桌垫上三块积木的起始布局。用种子 2 运行相同的脚本并截图：

```bash
python run.py 2
python ../tools/picture.py out/seed-2
```

```
完成
out/seed-2/final.png
```

打开 `out/seed-2/final.png` 可以看到，三块积木的位置变了，但脚本依然把红色积木叠到了绿色积木上。

</details>

## 第二步　用独立评分器判定结果

智能体之外 ▸ 独立评分器（[1.3 节](../theory/chapter-01.md#sec-1-3)）

**目的**：用独立于执行脚本的评分器自动判定每个回合是否成功，批量找出脚本误报完成的回合。

**看到问题**

第一步靠人眼看图发现了种子 51 失败，但批量测试几十上百个回合时，逐张看图并不现实。如果直接把检查写进 `run.py` 让它自己当裁判，不仅可能沿用和执行相同的错误假设，后续改动脚本或 Harness 时也难以保证前后验收标准一致。

> **运行前想一想**：如果评分器只检查“红色积木中心在绿色积木正上方”，够不够判定叠放成功？

**补上机制**

第 1 章 [1.3 节](../theory/chapter-01.md#sec-1-3)指出，执行方报告完成后，必须由独立的观测来确认。**评分器**（grader）由任务一侧提供，独立于 Harness 和执行脚本。它只读取回合结束时保存的 `run.json` 和 `final_state.npy` 重建场景，再按事先定好的标准判定是否成功。具体到本实验的仿真环境，评分器可以直接读取积木坐标、查询接触并把仿真向前推进一小段时间，但在真机上没有这类现成的精确坐标，需要靠独立的相机或传感器来确认（见第 9 章 [9.1 节](../theory/chapter-09.md#sec-9-1)）。

[`grader/stack.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/grader/stack.py) 的核心判定逻辑如下（省略开头加载结束状态文件的几行）：

```python
XY, Z, STILL, HOLD = 0.010, 0.005, 0.001, 1.0

def judge(folder):
    # ……
    def on_green():
        offset = data.body("red_block").xpos - data.body("green_block").xpos
        return np.linalg.norm(offset[:2]) <= XY and abs(offset[2] - 2 * stack.HALF) <= Z

    def held():
        red, hand = model.body("red_block").id, model.body("gripper").id
        for contact in data.contact[: data.ncon]:
            bodies = {int(model.geom_bodyid[contact.geom1]), int(model.geom_bodyid[contact.geom2])}
            if red in bodies and any(model.body_rootid[b] == model.body_rootid[hand] for b in bodies - {red}):
                return True
        return False

    if not on_green():
        return False, "红色积木不在绿色积木上"
    if held():
        return False, "夹爪还碰着红色积木"
    before = data.body("red_block").xpos.copy()
    for _ in range(round(HOLD / model.opt.timestep)):
        mujoco.mj_step(model, data)
    if not on_green() or np.linalg.norm(data.body("red_block").xpos - before) > STILL:
        return False, "红色积木没有停稳"
    return True, "红色积木稳定地放在绿色积木上"
```

代码顶部的四个常量依次对应水平容差 10 mm、高度容差 5 mm、静止位移上限 1 mm 和延时 1.0 s。`judge` 按顺序检查三条标准（图 5）：先用 `on_green()` 确认红色积木中心在绿色积木中心正上方（水平差 ≤ 10 mm，高度差与一块积木边长 `2 * stack.HALF` 即 32 mm 相差不超过 5 mm）；再用 `held()` 检查夹爪与红色积木之间是否还有接触（不管是没松手还是夹指仍碰着积木，都会判失败）；最后把仿真往前推进 1.0 s，确认红色积木既没滑下，中心在这 1 秒前后的位移也没超过 1 mm。悬在夹爪里或刚松手正要滑落的积木同样能通过第一条检查，因此只查“正上方”显然不够。

<p align="center"><img src="./figs/experiment-01/grader.svg" alt="独立评分器的交接方式与三条判定标准" width="860" style="width:860px"></p>

图 5 独立评分器的交接方式与三条判定标准。脚本与评分器互不调用，只通过结束状态文件交接，三条标准全部满足才判成功。

**再运行**

先对第一步留下的两个回合运行评分器：

```bash
python ../grader/stack.py out/seed-1
python ../grader/stack.py out/seed-51
```

```
成功：红色积木稳定地放在绿色积木上
失败：红色积木不在绿色积木上
```

两条判定和图 4 的结束画面完全一致。再调用 [`count.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/01/count.py) 批量测试包含种子 51 的一小段连续区间（种子 50 到 59，约 4 秒完成，以便快速看到结果）：

```bash
python count.py 50 60
```

```
种子 50 到 59，共 10 个回合
脚本打印“完成”：10
评分器判为成功：9
两者结果不一致的种子：[51]
```

这 10 个回合里，`run.py` 每次都打印了“完成”，而评分器立刻找出了误报完成的种子 51。把样本扩大到 100 个回合（在终端运行 `python count.py 0 100`，耗时约一分钟），脚本同样全部报告完成，但评分器只判了 98 个成功，不一致的种子为 `[51, 88]`。继续扩大到 1000 个回合（`python count.py 0 1000`），评分器判了 989 个成功、11 个失败。可以看到，执行方自报的完成数并不可靠，后续所有实验都统一用独立评分器判定结果。

<details>
<summary><strong>改一个条件</strong>：扩大种子范围，在 50 个回合里找出第二个误报完成的回合</summary>

保持起始种子 50 不变，把上限参数从 `60` 改到 `100`（约 20 秒，会覆写 `out/seed-50` 到 `out/seed-99` 的状态文件）：

```bash
python count.py 50 100
```

```
种子 50 到 99，共 50 个回合
脚本打印“完成”：50
评分器判为成功：48
两者结果不一致的种子：[51, 88]
```

评分器又找出了第二个误报完成的回合：种子 88。

</details>

## 第三步　用执行记录查明原因

执行记录 ▸ 逐行追踪与重放（[1.3 节](../theory/chapter-01.md#sec-1-3)）

**目的**：给脚本加上执行记录，按记录逐行回溯并查明种子 51 错在哪一个动作。

**看到问题**

评分器已经判出种子 51 失败，但仅看失败结论和结束画面，依然不知道执行过程中哪一步先出了错。

**补上机制**

执行记录是 Harness 的第一个组成部分，本目录的 [`record.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/01/record.py) 放着精简版的 `Record` 类：

```python
class Record:
    def __init__(self, path, clock, **start):
        self.file, self.clock = open(path, "w", encoding="utf-8"), clock
        self._write({"type": "start", **start})

    def add(self, kind, **content):
        """追加一行：这一行的类型，现在的时间，以及要记下的内容。"""
        self._write({"type": kind, "time": round(self.clock(), 3), **content})

    def _write(self, line):
        self.file.write(json.dumps(line, ensure_ascii=False) + "\n")
        self.file.flush()
```

创建 `Record` 时传入文件路径、时钟函数 `clock` 和回合信息，它会在首行写入 `start` 记录。此后每完成一个动作，脚本调用 `add` 在末尾追加一行 JSON 并立即写入文件，不再修改已写内容，因此中途出错也不会丢失先前的记录。`Record` 原样保存传入字段，代码里不限定动作名或观测字段，因此不依赖特定机器人或任务。

给 `run.py` 加上执行记录只需改两处，结果就是目录里的 [`run_with_record.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/01/run_with_record.py)：

```python
from record import Record
# ……
record = Record(out / "record.jsonl", robot.now, robot="gripper", task="stack", seed=seed)
for action, *arguments in steps:
    returned = getattr(robot, action)(*arguments)
    record.add("action", name=action, arguments=arguments, returned=returned,
               observation=robot.observe(), blocks=world.blocks())
```

`robot.now` 提供仿真时间，`robot.observe()` 返回夹爪位置和宽度。脚本还用 `world.blocks()` 顺带记下仿真里三块积木的坐标，方便排查原因（这类坐标在真机上无法直接读取，须靠相机测量）。查看记录时调用上一级目录的 [`../harness/record.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/harness/record.py)，它比本目录的 `record.py` 多了一个打印函数。

**再运行与排查原因**

先用种子 51 运行带记录的脚本：

```bash
python run_with_record.py 51
```

```
完成
```

再打印 `out/seed-51/record.jsonl`。虽然文件里每个动作只存一行 JSON，但打印出来会按首行环境信息、之后每个动作占四行（时间与动作、返回值、观测和三块积木坐标 `blocks`，长度单位为米）展开。下面节选第 2、3、4 个和第 8 个动作的关键行（略去首行、第 1 个动作和中间常规移动）：

```bash
python ../harness/record.py out/seed-51/record.jsonl
```

```
  3.10 s  move_gripper(0.0998, 0.1554, 0.06, 1.8282)
          返回 0.0001
          blocks {"red": [0.0998, 0.1554, 0.0159], "green": [0.1404, 0.0978, 0.0159], ……}
  3.83 s  move_gripper(0.0998, 0.1554, 0.012, 1.8282)
          返回 0.009
          观测 {"gripper_position": [0.1013, 0.1606, 0.0192], "gripper_width": 0.0716}
          blocks {"red": [0.0998, 0.1553, 0.0159], "green": [0.1418, 0.0995, 0.0118], ……}
  4.43 s  set_gripper(close)
          返回 0.033
          blocks {"red": [0.0992, 0.1572, 0.0169], "green": [0.1489, 0.1168, 0.0159], ……}
  ……
  7.24 s  set_gripper(open)
          blocks {"red": [0.1493, 0.0796, 0.0159], "green": [0.1489, 0.1168, 0.0159], ……}
```

> **对照输出想一想**：图 1 里绿色积木在第 4 个动作闭合时才明显偏离原位。但记录中第 4 个动作返回的宽度 `0.033` 正常（刚好夹住 32 mm 积木），反而是第 3 个下降动作（`3.83 s`）在返回距离、夹爪高度和绿色积木高度三处同时出现异常，这是为什么？

还可以用重放工具按记录里的种子重建仿真场景、重新执行各个动作，在本地生成与图 1 同一回合的不带标注近景动画：

```bash
python ../tools/replay.py out/seed-51/record.jsonl
```

```
out/seed-51/replay.gif
```

下面定格第 4、8 个动作结束瞬间的画面，并在角落附上第 3 个动作的俯视特写（图 6），顺着记录串出因果（统一换算为毫米）：

<p align="center"><img src="./figs/experiment-01/seed-51-cause.svg" alt="种子 51 中带偏绿色积木与松手放空的瞬间" width="860" style="width:860px"></p>

图 6 种子 51 中带偏绿色积木与松手放空的两个瞬间，与图 1 同机位。左栏右下角小窗定格第 3 个动作结束时的俯视画面，红圈为实测的活动夹指与绿色积木接触点。

- **第 2 个动作（3.10 s）**：夹爪移到红色积木上方 60 mm 处，返回 `0.0001`（离目标差 0.1 mm），绿色积木仍在原位 `(140.4, 97.8)`。
- **第 3 个动作（3.83 s）**：种子 51 中红、绿积木中心只相距约 70 mm。对照图 3，张开的活动夹指从夹持点向外探出约 54 mm，加上绿色积木半边长 16 mm 正好约 70 mm，两块积木靠得足够近，图 6 左栏小窗也直接标出了活动夹指下降时压在绿色积木边缘的接触点。被积木顶住后，夹爪本应降到 12 mm 却停在 19.2 mm，返回值显示离目标还差 9 mm。同时，受压的绿色积木中心高度也从 15.9 mm 降到了 11.8 mm。
- **第 4 个动作（4.43 s）**：活动夹指向内闭合夹住红色积木，虽然返回宽度 33 mm 看似正常，但夹指在收拢途中把压在底下的绿色积木带翻，让它滚到了 `(148.9, 116.8)`，中心偏离原位约 21 mm（图 6 左栏）。
- **第 7、8 个动作**：执行第 7 个动作时，机械臂仍按旧坐标 `(140.4, 97.8)` 把红色积木送到该处上方。到第 8 个动作（7.24 s）松开夹爪时，绿色积木已不在原处，红色积木便滑落到桌垫上（图 6 右栏）。

最早出错的是第 3 个动作，尽管第 4 个动作时绿色积木已经偏离原位，但叠放失败直到第 8 个动作松开夹爪时才暴露出来。第 3 个动作的返回值其实早已出现 9 mm 偏差，只是脚本既没检查返回值，也没在途中重新观察积木位置。

<details>
<summary><strong>改一个条件</strong>：用种子 1 运行带记录脚本，对照正常回合的下降记录</summary>

为成功回合（种子 1）生成并查看执行记录（节选第 2、3 个动作）：

```bash
python run_with_record.py 1
python ../harness/record.py out/seed-1/record.jsonl
```

```
完成
  2.29 s  move_gripper(0.1447, -0.095, 0.06, 1.5731)
          blocks {"red": [0.1447, -0.095, 0.0159], "green": [0.1761, -0.0064, 0.0159], ……}
  3.02 s  move_gripper(0.1447, -0.095, 0.012, 1.5731)
          返回 0.0001
          观测 {"gripper_position": [0.1447, -0.0949, 0.0119], "gripper_width": 0.0716}
          blocks {"red": [0.1447, -0.0952, 0.0159], "green": [0.1761, -0.0064, 0.0159], ……}
```

种子 1 中红、绿两块积木中心相距 94 mm，明显大于种子 51 的 70 mm，下降时活动夹指没有碰到绿色积木。因此第 3 个动作返回 `0.0001`（误差 0.1 mm），夹爪顺利落到 11.9 mm，绿色积木的坐标也没有变化。

</details>

## 换一台机器人

本实验虽然以机械臂叠积木为例，但 `Record` 和打印记录的代码都不依赖特定机器人或任务。换一台机器人或换一项任务时，各方的职责按表 2 划分：Harness 侧代码保持不变，只需在机器人侧和任务侧做对应适配。

表 2 换一台机器人或任务时的三方分工

| 归属 | 负责内容 | 换机器人或任务时是否修改 |
|---|---|---|
| Harness（[`record.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/01/record.py)、[`harness/record.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/harness/record.py)） | 逐行追加 JSON 记录与格式化打印，不限定动作名和观测字段 | 不修改 |
| 机器人侧（[`robots/gripper/`](https://github.com/datawhalechina/agentic-robotics/tree/main/experiments/robots/gripper)） | 提供 `connect()`、带返回值的底层动作、`observe()` 与 `now()` | 换机器人时重新实现 |
| 任务与评分器侧（[`tasks/stack.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/tasks/stack.py)、[`grader/stack.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/grader/stack.py)、[`run.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/01/run.py)） | 提供仿真环境、独立评分器以及任务动作顺序和高度档位 | 换任务时重新编写，只换机器人时也需核对场景、接触判定和高度档位 |

## 练习

1. 用第三步的方法为种子 88 生成并查看执行记录（`python run_with_record.py 88` 与 `python ../harness/record.py out/seed-88/record.jsonl`）。这个回合最早在第几个动作出现异常？绿色积木最终偏离原位多远？失败原因和种子 51 相同吗？
2. 打开 `01/run.py`，临时删去 `steps` 列表末尾的三个动作条目（`set_gripper("open")`、升起 `CLEAR` 和 `rest()`，保留列表结尾的 `]`），运行 `python run.py 1` 再运行 `python ../grader/stack.py out/seed-1`。评分器返回了哪条理由，对应图 5 的哪一条标准？验证完把 `01/run.py` 恢复原样，再重新跑一次 `python run.py 1` 覆盖临时状态文件。

## 小结

- **独立评分器**：不能凭执行方自己的完成报告判断任务是否成功。评分器由任务一侧提供，独立于 Harness 和执行脚本，按回合结束时的实际状态给出一致的判定结果。评分器的设计与检验见[第 9 章](../theory/chapter-09.md)。
- **执行记录**：Harness 的第一个部分，逐行记下每个动作的参数、返回值与观测。这样哪怕出错发生在早先一步、后果到后面才显现，也能按记录查出原因。后续的监控、记忆与改进环节同样依赖这份记录。
- **固定步骤脚本的结构缺陷**：对照第 1 章 [1.1 节](../theory/chapter-01.md#sec-1-1)“观察、决定、行动、检查”四个环节，`run.py` 只在开头观察了一次，执行每个动作后都不检查结果，因此积木被碰偏后仍会照着旧坐标往下走。

## 下一个实验

`run.py` 现在直接调用机械臂的底层函数，参数含义和合法范围都没有写进统一接口。哪怕把夹持点目标高度直接设成 `z = 0` 让夹指硬顶进桌垫，或者闭着夹爪直接往积木上降，机械臂也会照常执行并发生碰撞。这个问题留到[实验 2 工具和门控](./experiment-02.md)处理。
