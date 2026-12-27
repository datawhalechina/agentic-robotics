# SO-101 实验准备

第一次做实验，需要获取代码、安装依赖并下载机械臂模型。已经在这台电脑上完成过这些步骤，可以直接看[以后新开终端](#以后新开终端)。

<a id="first-setup"></a>

<a id="环境配置与验证"></a>

## 首次准备

在终端里克隆[课程仓库](https://github.com/datawhalechina/agentic-robotics)并进入仓库根目录：

```bash
git clone https://github.com/datawhalechina/agentic-robotics.git
cd agentic-robotics
```

### 启用课程环境并安装依赖

请先安装 Python 3.12 和 Git。以下命令已在 macOS 与 Linux 的 Bash 或 zsh 上验证通过（Windows 暂未实测）。

在仓库根目录依次运行以下命令，创建并启用虚拟环境，再安装仿真依赖和 JupyterLab。如果已经为 R1-7A 创建过 `experiments/.venv`，可以跳过第一行，两个系列共用同一个虚拟环境。

```bash
python3.12 -m venv experiments/.venv
source experiments/.venv/bin/activate
python -m pip install -r experiments/requirements.txt jupyterlab
```

补充说明：

- 如果本机没有安装 Python 3.12，可以用 [uv](https://docs.astral.sh/uv/) 替代上面创建环境与安装依赖的两步：`uv venv --python 3.12 experiments/.venv`，启用后再运行 `uv pip install -r experiments/requirements.txt jupyterlab`。
- 如果习惯用 VS Code 打开 Notebook，可以把 `jupyterlab` 换成 `ipykernel`。如果只打算从终端运行命令行入口，可以省略 `jupyterlab`。

### 下载并校验机械臂模型

确认能访问 GitHub，在同一个终端里运行以下命令下载 SO-101 模型：

```bash
python experiments/robots/so101/fetch_model.py
```

下载并校验完成后，终端会打印：

```text
模型文件已就绪，共 25 个
```

SO-101 模型取自 [MuJoCo Menagerie](https://github.com/google-deepmind/mujoco_menagerie) 的 `robotstudio_so101` 目录，采用 Apache-2.0 许可，文件清单见 [model-source.json](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/robots/so101/model-source.json)。

## 以后新开终端

每次新开终端，都要先进入仓库根目录，再启用已有的课程环境。刚在当前终端完成首次准备的读者，无需再运行这条命令。

```bash
source experiments/.venv/bin/activate
```

## 无显示器的 Linux

在没有图形界面的 Linux 机器上，首次准备和以后每次新开终端，都要在启用课程环境后设置离屏渲染变量：

```bash
export MUJOCO_GL=egl
```

<a id="experiment-01"></a>

## 进入实验 1

启用课程环境后，在仓库根目录运行以下命令启动 JupyterLab，再从左侧文件栏打开 `experiments/so101/01.ipynb`，按[实验 1　它说完成了，积木真的叠好了吗？](experiment-01.md)的顺序分段执行（请从仓库根目录启动，不要先切进子目录）。

```bash
python -m jupyterlab
```

选中第一个代码单元格，按 `Shift + Enter` 运行，等输出和图画出现后再运行下一格。实验 1 到实验 7 的主线和选做也提供终端命令行入口，例如在仓库根目录运行：

```bash
python -B experiments/so101 lab1
```

其中 `-B` 让 Python 导入模块时不写入 `.pyc` 缓存文件。运行 `python -B experiments/so101 --help` 可查看全部实验和选做命令。

## 在线调用真实大模型（可选）

实验 1 和实验 2 不调用大模型。实验 3 到实验 7 默认离线回放仓库里预录好的大模型决策，无需配置 API 密钥，本机仍会实时运行 MuJoCo 仿真、入口门控、监控确认与下层控制。

如果想改用自己的大模型在线运行，可先将 [`experiments/.env.example`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/.env.example) 复制为 `experiments/.env` 并填入兼容 OpenAI 接口的 API 密钥，再在 [`experiments/providers.json`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/providers.json) 核对模型名称与接口地址，最后按各章的在线选做说明传入 `mode="live"` 或运行 `live` 子命令。

## 代码组织

[`experiments/`](https://github.com/datawhalechina/agentic-robotics/tree/main/experiments) 目录把交互式实验入口、各章精简版模块与共享 Harness 底座分开存放：

| 路径 | 说明 |
|---|---|
| [`so101/`](https://github.com/datawhalechina/agentic-robotics/tree/main/experiments/so101) | SO-101 交互式 Notebook（`01.ipynb`–`07.ipynb`）、各章运行模块（`lab1.py`–`lab7.py`）、可视化脚本与单测 |
| [`01/`](https://github.com/datawhalechina/agentic-robotics/tree/main/experiments/01)–[`07/`](https://github.com/datawhalechina/agentic-robotics/tree/main/experiments/07) | 对应各章的精简版 Harness 源码、脚本与预录决策记录（由 `so101/` 在临时目录隔离调用，不污染仓库） |
| [`harness/`](https://github.com/datawhalechina/agentic-robotics/tree/main/experiments/harness) | 完整版 Harness，汇聚前面各实验的门控、编排、监控、状态、下层与技能库模块 |
| [`robots/so101/`](https://github.com/datawhalechina/agentic-robotics/tree/main/experiments/robots/so101) | SO-101 的动作与观测接口、工具定义、门控前提、下层控制与模型下载脚本 |
| [`tasks/`](https://github.com/datawhalechina/agentic-robotics/tree/main/experiments/tasks) | 叠积木、移动传送带抓取与不同高度积木叠放的任务定义与代码编排流程 |
| [`grader/`](https://github.com/datawhalechina/agentic-robotics/tree/main/experiments/grader) | 与执行方隔离的独立评分器 |
| [`skills/`](https://github.com/datawhalechina/agentic-robotics/tree/main/experiments/skills) | 共享技能库，实验 7 起使用 |
| [`run.py`](https://github.com/datawhalechina/agentic-robotics/blob/main/experiments/run.py) | 按机器人和任务名称加载完整 Harness 的通用入口 |
| [`dev/`](https://github.com/datawhalechina/agentic-robotics/tree/main/experiments/dev) | Notebook 导出器、一致性校验与媒体体积检查脚本 |
| `models/` | 本地下载的机械臂模型文件（不进入仓库） |

<a id="troubleshooting"></a>

## 运行仿真时的故障排查

### 已验证平台

七个实验的输出已在以下两种环境中核对一致（Windows 暂未实测）：

| 系统 | Python | 主要依赖 |
|---|---|---|
| macOS 26（arm64） | 3.12.13 | mujoco 3.8.1、numpy 2.5.5、pillow 12.3.0 |
| Ubuntu 22.04（x86_64，无显示器） | 3.12.16 | 同上 |

### macOS 渲染报错退出

如果在受限沙箱环境里运行，MuJoCo 初始化图形上下文可能报错 `mujoco.cgl.cgl.CGLError: invalid CoreGraphics connection`。换到可正常访问图形界面的本机终端，进入仓库根目录重新[启用课程环境](#以后新开终端)后再启动 JupyterLab 或命令行即可。

### 修改代码或 Notebook 后的校验

修改 SO-101 代码或 Notebook 后，可在仓库根目录运行以下命令，一次核对页面导出一致性、单测与媒体体积：

```bash
python experiments/dev/check_so101.py
```

[返回系列首页](index.md)
