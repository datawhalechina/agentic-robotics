# 随章实验总览

这组随章实验对应[理论教程](../theory/index.md)各章，在不需要显卡的动力学仿真环境里，以“机械臂叠积木”为主线，从零搭建一套机器人智能体 Harness。Harness 是机器人智能体中大模型和机器人本体之外的部分（见第 1 章 [1.2 节](../theory/chapter-01.md#sec-1-2)），负责取得观测、把决策变成机器人动作以及检查执行结果。

每个实验采用统一的动手节奏：先运行已有代码，亲眼看到它在具体回合里暴露出的问题；再给 Harness 补上对应的模块；最后在同样的任务上对比改动前后的结果。实验 1 和实验 2 不需要大模型；实验 3 起接入大模型，没有 API 密钥也可以直接按录好的执行记录重放，顺利走完全部实验。

## 实验路线

**当前进度：已发布实验 1–3，其余实验随润色进度陆续上线。**

| 实验 | 对应理论章 | 先看到的问题 | 新加的部分 |
|---|---|---|---|
| [实验 1](./experiment-01.md) | [第 1 章 导论](../theory/chapter-01.md) | 脚本每次都打印“完成”，无法区分成败，失败后也无从查因 | 评分器、执行记录 |
| [实验 2](./experiment-02.md) | [第 2 章 能力接口与门控](../theory/chapter-02.md) | 写错的调用照样执行，导致脚本中断或夹爪压在桌垫上 | 工具定义、入口门控 |
| [实验 3](./experiment-03.md) | [第 3 章 编排](../theory/chapter-03.md) | 夹爪下降未到达目标，脚本不读结果仍照常继续执行 | 编排循环、阶段与预算、代码与大模型两种决策方式 |

## 环境配置

实验需要 Python 3.12。先克隆本仓库并进入 `experiments` 目录，再依次执行以下命令创建虚拟环境、安装依赖并下载机械臂模型：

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

- 如果本机没有安装 Python 3.12，也可以用 [uv](https://docs.astral.sh/uv/) 替代创建虚拟环境和安装依赖两步，自动下载独立的 Python 3.12 并创建同样的 `.venv` 目录：`uv venv --python 3.12 && uv pip install -r requirements.txt`，后续命令保持不变。
- 在没有显示器的 Linux 机器上，渲染截图或动画之前需要先执行 `export MUJOCO_GL=egl`，让 MuJoCo 改用不依赖图形界面的离屏渲染。
- 实验 3 起如需向真实大模型发起请求，按对应实验页说明配置 `providers.json` 和 `.env` 中的密钥即可；不配置密钥时默认使用录好的记录重放。

## 代码组织

`experiments/` 目录采用两层结构：每个实验目录（`01/`、`02/`、`03/`）只放本实验新讲的精简版 Harness 代码和运行脚本，篇幅短小，便于从头读完；完整版 Harness 统一汇聚在 `harness/` 里，供后续实验直接调用，且只在各实验精简版的基础上增量扩展。

| 路径 | 说明 |
|---|---|
| `01/`–`03/` | 各实验的独立目录，包含本实验新讲的精简代码和运行脚本 |
| `harness/` | 完整版 Harness，汇聚前面各实验的代码供后续实验调用 |
| `robots/` | 机器人适配代码，目前提供夹爪机械臂（仿真采用 SO-101 模型）的动作、观测、工具与前提 |
| `tasks/` | 任务定义，目前包含叠积木任务 |
| `grader/` | 独立运行的评分器 |
| `tools/` | 截图、重放动画等辅助脚本 |
| `dev/` | 核对页面命令、代码与输出是否一致的检查脚本 |
| `models/` | 下载的机械臂模型文件（本地生成，不进入仓库） |
| `providers.json`、`.env.example` | 大模型服务配置与密钥文件模板，实验 3 起使用 |

## 环境验证与说明

### 已验证环境

所有实验均基于动力学仿真，不涉及真机。实验 1 到实验 3 已在以下两种环境中逐条核对过页面命令与输出，结果一致（Windows 尚未实测）：

| 系统 | Python | 主要依赖 |
|---|---|---|
| macOS 26（arm64） | 3.12.13 | mujoco 3.8.1，numpy 2.5.5，pillow 12.3.0 |
| Ubuntu 22.04（x86_64，无显示器） | 3.12.16 | 同上 |

### 重放说明

实验 1、实验 2 以及实验 3 的前三步不调用大模型。实验 3 第四步涉及大模型决策，由于大模型每次回复可能不同，页面展示的是录好的执行记录，按记录重放时不发起真实请求，输出已在上述两种环境中核对一致。

### 一致性校验与模型来源

修改代码或页面后，可在 `experiments` 目录下运行 `.venv/bin/python dev/check.py`。脚本会重新执行已发布实验页中的命令块，并与页面所列输出逐行比对（需要 API 密钥的命令不写成命令块，不在检查范围内）。

机械臂仿真模型采用 [MuJoCo Menagerie](https://github.com/google-deepmind/mujoco_menagerie) 中的 SO-101 开源资产（`robotstudio_so101`），许可为 Apache-2.0，具体版本和文件校验清单见 `robots/gripper/model-source.json`。
