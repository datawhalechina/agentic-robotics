# Harness 设计与分层系统（SO-101 仿真）

在接下来的 15 天里，我们将用一台仿真的 SO-101 机械臂，学习怎样让大模型控制机器人完成任务。

前五个任务都围绕同一个桌面场景展开：把红色积木叠到绿色积木上。机械臂抓起红色积木时，夹爪可能会碰偏旁边的绿色积木。这时，原来记下的坐标就不准了。程序怎样才能发现这个变化，让机械臂把红色积木放到正确的位置？

我们会从这个问题入手，逐步搭建连接大模型与机器人的 Harness。最后，你会试着让机械臂抓取传送带上的积木，看看当大模型来不及做决定时，机械臂怎样才能跟上移动的目标。

本次组队学习共 6 个任务，对应[《机器人智能体》](https://datawhalechina.github.io/agentic-robotics/)的前 6 章和实验 1–6。所有任务都在 Jupyter Notebook 中完成，无需真机或独立显卡。

> **与仓库中 `experiments/so101/01..07.ipynb` 的关系**　参加组队学习或打卡，按本目录的 `00_setup.ipynb` 和 `task01.ipynb`–`task06.ipynb` 顺序运行即可。仓库里的 `experiments/so101/01..07.ipynb` 是新版随章教程（含第 7 章技能库）的配套交互版，在线教程页面中的示例基于该套文件；两套 Notebook 底层共用 `harness/` 和 `experiments/so101/sim/`，不必重复跑两遍（若在 AUPCloud 中打开 `experiments/so101/01..07.ipynb`，右上角切换为 **Agentic Robotics** 内核即可）。

**没有大模型 API 密钥也可以完成全部 6 个任务。** 前两个任务不调用大模型。从任务 3 开始，你可以重放我们提供的大模型调用记录，观察模型如何根据执行结果调整下一步动作。

如果想直接调用大模型，可以参考 [AMD 免费大模型接入指南](./amd-llm-guide.md) 使用 AMD Token Factory，也可以通过兼容 OpenAI 的接口，用自己的 API 密钥调用 DeepSeek、GLM 等模型。

## 开始前的准备

选择下面任意一种方式打开 [00_setup.ipynb](./00_setup.ipynb)，运行一次叠积木仿真。

### 在 AUPCloud 上运行（推荐）

1. 登录 [AMD Learning Cloud](https://tpe.aupcloud.io/hub/home)，点击 **Launch Server**。
2. 在 **Custom Repos** 下选择 **Basic Python Environment**。这套环境使用 CPU，无需申请 GPU。每分钟消耗的额度以启动页面显示为准。
3. 建议将 **Runtime** 设为 `60` 分钟，在 **Git Repository (optional)** 中填入 `https://github.com/datawhalechina/agentic-robotics`，然后启动服务器。
4. 首次启动时，平台会把仓库下载到 `/home/jovyan/agentic-robotics`。进入 JupyterLab 后，在左侧文件栏打开 `agentic-robotics/team-learning/01-harness-so101/00_setup.ipynb`。
5. 运行第一个代码单元。首次运行时，[安装脚本](./setup_aupcloud.sh)会自动配置环境并下载机械臂模型，约需 2–4 分钟。
6. 看到“环境准备完成”后，刷新页面，点击右上角的内核名称，选择 **Agentic Robotics**。
7. **切换内核后，重新运行第一个代码单元。** 看到“环境已就绪”后，依次运行其余代码单元。

每次实验结束后，记得回到 AUPCloud 主页点击 **Stop My Server**，避免服务器闲置时继续扣费。仓库和安装好的环境会保留在个人主目录中。下次启动时，将 **Git Repository (optional)** 留空，打开 Notebook 并选择 **Agentic Robotics** 内核即可。

### 在自己的电脑上运行（macOS / Linux）

Windows 本地环境暂未实测，建议直接使用上方的 AUPCloud，或在 WSL2 中按下面步骤操作。如果此前已按[实验准备](https://datawhalechina.github.io/agentic-robotics/simulation/so101/setup.html)创建过 `experiments/.venv`，直接复用该环境即可，无需重复建 `.venv`。

先下载[项目仓库](https://github.com/datawhalechina/agentic-robotics)，在终端进入仓库根目录。确认能看到 `experiments` 和 `team-learning` 两个目录后，用 Python 3.12 创建虚拟环境。

```bash
python3.12 -m venv .venv
```

如果电脑上装了 uv，也可以用 `uv venv --python 3.12 --seed` 代替上面的命令。加上 `--seed` 后，新环境里就有了 pip。

接着激活虚拟环境，安装仿真依赖、课程 `harness` 包和 JupyterLab，再打开 `00_setup.ipynb`。

```bash
source .venv/bin/activate
python -m pip install -r experiments/requirements.txt jupyterlab
python -m pip install --no-deps -e .
jupyter lab team-learning/01-harness-so101/00_setup.ipynb
```

如果习惯用 VS Code，可以把安装命令中的 `jupyterlab` 换成 `ipykernel`，跳过最后一条命令，直接在 VS Code 中打开 `00_setup.ipynb`，选择刚创建的 `.venv` 作为内核。

从第一个代码单元开始依次运行。首次运行需要联网从 GitHub 下载机械臂模型。

打开 Task01 至 Task06 的 Notebook 时，如果提示找不到 `Agentic Robotics` 内核，请在 JupyterLab 中选择当前虚拟环境对应的 **Python 3** 内核。如果使用 VS Code，请选择仓库根目录下的 `.venv` 环境。

## 15 天学习安排与打卡要求

当你在 Notebook 里看到机械臂把红色积木叠到绿色积木上的动图，就可以开始 Task01 了。建议每天安排约 1 小时，开营时间和打卡截止时间以当期群公告为准。

| 任务 | 学习内容 | 建议用时 | 学习目标 | 对应教程 |
| --- | --- | --- | --- | --- |
| [**准备**](./00_setup.ipynb) | 环境配置 | 开始前 | 运行一次叠积木仿真，查看整个过程的动图。 | [实验准备](https://datawhalechina.github.io/agentic-robotics/simulation/so101/setup.html) |
| [**Task01**](./task01.ipynb) | 评分与执行记录 | 2 天 | 用独立评分器检查积木是否叠稳，再从执行记录中找出失败的原因。 | [第 1 章](https://datawhalechina.github.io/agentic-robotics/theory/chapter-01.html) / [实验 1](https://datawhalechina.github.io/agentic-robotics/simulation/so101/experiment-01.html) |
| [**Task02**](./task02.ipynb) | 工具与门控 | 2 天 | 为工具设置参数范围和使用条件，在机械臂开始移动前拦截不合理的指令。 | [第 2 章](https://datawhalechina.github.io/agentic-robotics/theory/chapter-02.html) / [实验 2](https://datawhalechina.github.io/agentic-robotics/simulation/so101/experiment-02.html) |
| [**Task03**](./task03.ipynb) | 任务编排 | 3 天 | 让程序或大模型根据上一步的执行结果调整下一步动作，并为尝试次数设定上限。 | [第 3 章](https://datawhalechina.github.io/agentic-robotics/theory/chapter-03.html) / [实验 3](https://datawhalechina.github.io/agentic-robotics/simulation/so101/experiment-03.html) |
| [**Task04**](./task04.ipynb) | 监控与恢复 | 3 天 | 检查动作是否达到了预期效果。遇到积木滑落或动作超时，判断应该重试还是停止。 | [第 4 章](https://datawhalechina.github.io/agentic-robotics/theory/chapter-04.html) / [实验 4](https://datawhalechina.github.io/agentic-robotics/simulation/so101/experiment-04.html) |
| [**Task05**](./task05.ipynb) | 记忆 | 3 天 | 判断何时可以沿用积木的旧坐标，何时需要重新测量，再从记录中总结可供下次参考的经验。 | [第 5 章](https://datawhalechina.github.io/agentic-robotics/theory/chapter-05.html) / [实验 5](https://datawhalechina.github.io/agentic-robotics/simulation/so101/experiment-05.html) |
| [**Task06**](./task06.ipynb) | 分层系统 | 2 天 | 让机械臂跟踪并抓取传送带上的积木。分别关闭高频下层和结束前确认，观察两次实验中各自出现了什么问题。 | [第 6 章](https://datawhalechina.github.io/agentic-robotics/theory/chapter-06.html) / [实验 6](https://datawhalechina.github.io/agentic-robotics/simulation/so101/experiment-06.html) |

每个任务的 Notebook 末尾都附有打卡清单。完成实验后，请按清单整理运行结果、关键日志和自己的分析，提交学习记录。

**结营之后**　这 6 个任务完整覆盖了教程第一部分（搭建执行 Harness，第 1–6 章）。学完后如需继续把有效做法封装为可复用的技能（对应任务系统图中的“7 技能库”），可以接着阅读[第 7 章](https://datawhalechina.github.io/agentic-robotics/theory/chapter-07.html)并运行[实验 7](https://datawhalechina.github.io/agentic-robotics/simulation/so101/experiment-07.html)（`experiments/so101/07.ipynb`）。
