# 随章实验总览

这组随章实验对应[理论教程](../theory/index.md)各章，在不需要显卡的动力学仿真环境里，以“机械臂叠积木”为主线，从零搭建一套机器人智能体 Harness。Harness 是机器人智能体中大模型和机器人本体之外的部分（见第 1 章 [1.2 节](../theory/chapter-01.md#sec-1-2)），负责取得观测、把决策变成机器人动作以及检查执行结果。

每个实验采用统一的动手节奏：先运行已有代码，亲眼看到它在具体回合里暴露出的问题；再给 Harness 补上对应的模块；最后在同样的任务上对比改动前后的结果。实验 1 和实验 2 不需要大模型。

## 实验路线

整组实验沿理论教程的分部逐步展开，从建立评估与执行记录的基准起步，再依次补齐执行 Harness 的各个组成部分，后续再进入技能整理、修订、评估与训练。

**当前进度：实验 1 和实验 2 的页面与代码已完成，其余实验陆续补充。**

| 实验 | 对应理论章 | 先看到的问题 | 新加的部分 |
|---|---|---|---|
| [实验 1](./experiment-01.md) | [第 1 章 导论](../theory/chapter-01.md) | 脚本每次都打印“完成”，无法区分成败，失败后也无从查因 | 评分器、执行记录 |
| [实验 2](./experiment-02.md) | [第 2 章 能力接口与门控](../theory/chapter-02.md) | 写错的调用照样执行，导致脚本中断或夹爪压在桌垫上 | 工具定义、入口门控 |

## 环境配置

实验需要 Python 3.12。先克隆仓库并进入 `experiments` 目录，再依次创建虚拟环境、安装依赖并下载机械臂模型：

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

补充说明：

- 如果本机没有安装 Python 3.12，也可以用 [uv](https://docs.astral.sh/uv/) 替代中间创建环境和安装依赖的两步，自动下载独立的 Python 3.12 并创建同样的 `.venv` 目录：`uv venv --python 3.12 && uv pip install -r requirements.txt`，后续命令保持不变。
- 在没有显示器的 Linux 机器上，渲染截图或动画之前需要先执行 `export MUJOCO_GL=egl`，让 MuJoCo 改用不依赖图形界面的离屏渲染。

## 代码组织

`experiments/` 目录采用两层结构：每个实验目录（目前为 `01/`、`02/`）只放本实验新讲的精简版 Harness 代码和运行脚本，篇幅短小，便于从头读完；完整版 Harness 统一汇聚在 `harness/` 里，供后续实验直接调用，且只在各实验精简版的基础上增量扩展。

| 路径 | 说明 |
|---|---|
| `01/`、`02/` | 各实验的独立目录，包含本实验新讲的精简代码和运行脚本 |
| `harness/` | 完整版 Harness，当前包含执行记录、工具与门控模块 |
| `robots/` | 机器人适配代码，目前提供夹爪机械臂的动作、观测、工具与前提 |
| `tasks/` | 仿真任务定义，当前包含叠积木任务 |
| `grader/` | 独立运行的评分器 |
| `tools/` | 截图、重放动画等辅助脚本 |
| `dev/` | 核对页面命令、代码与输出是否一致的检查脚本 |
| `models/` | 下载的机械臂模型文件（本地生成，不进入仓库） |

## 环境验证与说明

### 已验证环境

所有实验均基于动力学仿真，不涉及真机。实验 1 和实验 2 已在以下两种环境中逐条核对过页面命令与输出，结果一致（Windows 尚未实测）：

| 系统 | Python | 主要依赖 |
|---|---|---|
| macOS 26（arm64） | 3.12.13 | mujoco 3.8.1，numpy 2.5.5，pillow 12.3.0 |
| Ubuntu 22.04（x86_64，无显示器） | 3.12.16 | 同上 |

### 一致性校验与模型来源

修改代码或页面后，可在 `experiments` 目录下运行 `.venv/bin/python dev/check.py`。脚本会重新执行各实验页中的命令块，并与页面所列输出逐行比对。

机械臂模型采用 [MuJoCo Menagerie](https://github.com/google-deepmind/mujoco_menagerie) 的开源资产，许可为 Apache-2.0，具体版本和文件校验清单见 `robots/gripper/model-source.json`。
