# 随章实验总览


这组随章实验对应[理论教程](../theory/index.md)各章，在基于 MuJoCo 的动力学仿真环境里，以“机械臂把红色积木叠到绿色积木上”为主线，逐步搭建一套机器人智能体 Harness。Harness 是连接大模型与机器人本体的代码和规则（见第 1 章 [1.2 节](../theory/chapter-01.md#sec-1-2)），负责获取观测、把决定转换成机器人动作并检查执行结果。

每个实验采用同一套动手节奏：先运行已有代码，观察它在具体任务中暴露出的问题，再给 Harness 补上对应模块，最后在同一任务上对比改动前后的结果。其中前两个实验只用代码运行，从实验 3 起才接入大模型。即便没有 API 密钥，按各实验页给出的重放命令读取预录记录，也能走完全部主线。

## 实验路线

整组实验沿理论教程的章节顺序分三阶段展开（系统结构见图 1）：

- **起步（实验 1）**：建立独立评分器和执行记录，用来判定任务是否完成，并在失败时回溯原因。
- **搭建执行 Harness（实验 2–6）**：按理论顺序装齐门控、编排、监控与恢复、记忆和高频下层控制这五个模块。实验 2 到实验 5 沿用同一桌面叠积木任务，逐步补齐从调用检查到记忆复用的机制。实验 6 把积木放到移动的传送带上，引入高频下层控制，并在末尾逐个关闭已接入的模块，检验各个模块的作用。
- **建立技能库（实验 7）**：前面六个实验里绿色积木高度相同，代码里预先设定的放置高度换到不同高度时就会撞倒积木或判错。实验 7 把“先测高度再放置”的做法整理成可复用的技能，写清什么时候能用、测试通过后再放进技能库供默认调用，为第 8 章按失败记录修订技能做准备。

<p align="center"><img src="./figs/index/map-overview.svg" alt="机器人智能体的系统结构" width="860" style="width:860px"></p>

图 1 机器人智能体的系统结构。卡片编号对应引入该模块的实验，绿色对勾表示实验 1 到实验 7 已装齐的部分，右侧虚线框表示留给第 8 章的技能修订。执行记录留在智能体内，独立评分器在智能体之外判定任务是否成功。

**当前进度：实验 1 到实验 7 的页面与代码已完成（实验 3 到实验 7 另配数据附录），实验 8 及以后待补充。**

| 阶段 | 实验 | 对应理论章 | 大模型密钥 | 先看到什么问题 | 怎么解决 |
|---|---|---|---|---|---|
| 起步 | [实验 1](./experiment-01.md) | [第 1 章 导论](../theory/chapter-01.md) | 不需要 | 脚本跑完动作就打印“完成”，不管红色积木有没有叠上，失败后也查不出错在哪一步 | 用独立评分器核验任务是否成功，并逐行记录动作与观测以回溯原因 |
| 搭建执行 Harness | [实验 2](./experiment-02.md) | [第 2 章 能力接口与门控](../theory/chapter-02.md) | 不需要 | 传入错误坐标或闭合夹爪下降时，机械臂照常执行并撞上桌垫或积木 | 写明每个工具的参数范围与前提，在执行前拦截不合规的调用 |
| 搭建执行 Harness | [实验 3](./experiment-03.md) | [第 3 章 编排](../theory/chapter-03.md) | 可选（可重放） | 脚本按固定顺序发出指令，从不读取返回结果，夹爪受阻时也不会换方向 | 改为按返回结果推进的循环，支持换用大模型并加上预算与取消 |
| 搭建执行 Harness | [实验 4](./experiment-04.md) | [第 4 章 监控与恢复](../theory/chapter-04.md) | 可选（可重放） | 积木滑落时程序或大模型仍报告完成，遇到动作迟迟不到位也会一直等待 | 每次动作后核查效果、结束前再次确认，并为移动加上时限与有限次重试 |
| 搭建执行 Harness | [实验 5](./experiment-05.md) | [第 5 章 记忆](../theory/chapter-05.md) | 可选（可重放） | 绿色积木被碰偏后机械臂仍按旧坐标放置，被盖住后又查不出放偏 | 记录位置并在碰动后重测，凭遮挡前坐标核对偏差，再从失败中提炼经验 |
| 搭建执行 Harness | [实验 6](./experiment-06.md) | [第 6 章 分层系统](../theory/chapter-06.md) | 可选（可重放） | 换成移动传送带后，决策耗时稍长，红色积木便已滑出抓取范围 | 拆分慢速决策与高频追踪两层以追上移动目标，末尾逐个关闭模块检验系统 |
| 建立技能库 | [实验 7](./experiment-07.md) | [第 7 章 技能与技能库](../theory/chapter-07.md) | 可选（可重放） | 绿色积木不再统一高度，按原先的参数放置会撞倒积木或误判结果 | 将按实测高度放置的做法整理为技能，经适用条件检查与测试后默认启用 |

## 环境配置与验证

实验需要 Python 3.12，以下命令已在 macOS 和 Linux 上验证通过（Windows 尚未实测），下载机械臂模型需联网访问 GitHub。先克隆本仓库并进入 `experiments` 目录，创建虚拟环境、安装依赖并下载模型：

```bash
git clone https://github.com/datawhalechina/agentic-robotics.git
cd agentic-robotics/experiments
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python robots/gripper/fetch_model.py
```

最后一条命令下载完成后，终端会打印：

```
模型文件已就绪，共 25 个
```

在同一个 `experiments` 目录下继续运行两条命令，跑完一次叠积木（参数 `1` 为布局种子编号）并导出结束时的桌面截图（在没有显示器的 Linux 机器上，运行截图或动画命令前须先执行 `export MUJOCO_GL=egl`，改用离屏渲染）：

```bash
.venv/bin/python 01/run.py 1
.venv/bin/python tools/picture.py 01/out/seed-1
```

终端依次打印 `完成` 和 `01/out/seed-1/final.png`。打开生成的图片，看到红色积木叠在绿色积木上（图 2），即说明仿真环境与截图功能已经就绪，可以直接开始[实验 1](./experiment-01.md)。

<p align="center"><img src="./figs/index/smoke-seed-1.png" alt="机械臂松开夹爪，红色积木叠在绿色积木上" width="520" style="width:520px"></p>

图 2 种子 1 的回合结束画面，可与本机生成的 `01/out/seed-1/final.png` 对照。

补充说明：

- 如果本机没有安装 Python 3.12，可用 [uv](https://docs.astral.sh/uv/) 替代上面创建环境与安装依赖的两步，自动下载独立的 Python 3.12 并创建同样的 `.venv` 目录：`uv venv --python 3.12 && uv pip install -r requirements.txt`，后续命令保持不变。
- 实验 3 起如需向真实大模型发起请求，按[实验 3 第二步](./experiment-03.md#live-model)的说明配置 `providers.json` 和 `.env` 中的密钥即可。不配置密钥时，按各实验页给出的重放命令使用预录记录即可走完全程，例如在 `experiments/03/` 下运行 `python run.py 2 replay`，程序会读取预录的大模型决定并在本机仿真中执行。

## 代码组织

[`experiments/`](https://github.com/datawhalechina/agentic-robotics/tree/main/experiments) 目录分两层组织：各实验目录（`01/`–`07/`）存放本实验新讲的 Harness 代码（前五个实验为便于通读的精简版，实验 6 和实验 7 与完整版一致），以及对应的运行脚本、分析工具和预录记录。完整版 Harness 放在 `harness/` 里，供后续实验直接调用。

| 路径 | 说明 |
|---|---|
| [`01/`](https://github.com/datawhalechina/agentic-robotics/tree/main/experiments/01)–[`07/`](https://github.com/datawhalechina/agentic-robotics/tree/main/experiments/07) | 各实验的独立目录，包含本实验新讲的 Harness 代码、运行与分析脚本及预录记录 |
| [`run.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/run.py) | 通用运行脚本，按名称加载机器人和任务（实验 6 第四步直接调用，实验 7 由 [`07/run.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/07/run.py) 封装调用） |
| [`harness/`](https://github.com/datawhalechina/agentic-robotics/tree/main/experiments/harness) | 完整版 Harness，汇聚前面各实验的代码供后续实验调用 |
| [`skills/`](https://github.com/datawhalechina/agentic-robotics/tree/main/experiments/skills) | 共用技能库，每条技能一个子目录，实验 7 起使用 |
| [`robots/`](https://github.com/datawhalechina/agentic-robotics/tree/main/experiments/robots) | SO-101 仿真机械臂的动作与观测接口、工具与门控前提，以及下层控制程序 |
| [`tasks/`](https://github.com/datawhalechina/agentic-robotics/tree/main/experiments/tasks) | 任务定义与代码编排流程，包含叠积木、传送带和不同高度三个任务 |
| [`grader/`](https://github.com/datawhalechina/agentic-robotics/tree/main/experiments/grader) | 独立运行的评分器 |
| [`tools/`](https://github.com/datawhalechina/agentic-robotics/tree/main/experiments/tools) | 截图、重放动画、技能入库检查等辅助脚本 |
| [`dev/`](https://github.com/datawhalechina/agentic-robotics/tree/main/experiments/dev) | 核对页面命令、代码切片、输出与图片是否一致的检查脚本 |
| `models/` | 下载的机械臂模型文件（本地生成，不进入仓库） |
| [`providers.json`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/providers.json)、[`.env.example`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/.env.example) | 大模型服务配置与密钥文件模板，实验 3 起使用 |

## 运行环境、重放与校验说明

### 已验证平台

实验 1 到实验 7 各页命令块中展示的输出，已在以下两种环境中核对一致（Windows 尚未实测）：

| 系统 | Python | 主要依赖 |
|---|---|---|
| macOS 26（arm64） | 3.12.13 | mujoco 3.8.1、numpy 2.5.5、pillow 12.3.0 |
| Ubuntu 22.04（x86_64，无显示器） | 3.12.16 | 同上 |

### 重放与跨平台差异

前两个实验不调用大模型，实验 3 到实验 7 中只有涉及大模型决策的步骤才会接入模型，其余步骤由代码驱动。由于大模型每次回复可能不同，这些步骤在页面里展示了预录的执行记录，重放时不发起真实请求，本机仿真与门控的输出在上述两种环境中一致。

部分回合中夹指推开积木或发生碰撞后的轨迹对浮点计算较为敏感，在不同平台上可能略有出入。遇到这类回合时，实验命令会直接读取预录记录，或给出跨平台提示并将批量对照收进对应实验的数据附录。

### 一致性校验与模型来源

修改代码或实验页后，可在 `experiments` 目录下运行 `.venv/bin/python dev/check.py` 核对全部实验，或在末尾加上实验编号（如 `03`）只核对单个实验。脚本会自动核对各实验页与数据附录的命令输出、Python 代码块来源、图片体积，以及前五个实验与 `harness/` 的代码一致性（输出按顺序匹配页面保留行，支持 `……` 省略）。需要 API 密钥的命令与本总览页不在检查范围内。校验实验 7 时会先运行 `07/reset.py`，清空 `07/copy/` 练习副本和技能库的验证记录。

机械臂仿真模型源自 [MuJoCo Menagerie](https://github.com/google-deepmind/mujoco_menagerie) 中的 SO-101 开源资产（`robotstudio_so101`），采用 Apache-2.0 许可，具体版本和文件校验清单见 `robots/gripper/model-source.json`。
