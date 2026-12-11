# Harness 设计与分层系统（SO-101 仿真）

本路线面向 Datawhale《机器人智能体》（Agentic Robotics）组队学习与自学读者，对应教程第 1–6 章和实验 1–6。以 SO-101 机械臂仿真为例，六个任务从固定桌面叠积木走到移动传送带抓取，逐步搭起连接大模型与机器人的中间程序（Harness）。所有任务都写在 Jupyter Notebook 里，不需要显卡，在 AMD Learning Cloud（AUPCloud）或自己电脑上都能运行。

- **在线教程**：<https://datawhalechina.github.io/agentic-robotics/>
- **开源仓库**：<https://github.com/datawhalechina/agentic-robotics>
- **云端平台**：AUPCloud（<https://tpe.aupcloud.io/hub/home>）
- **大模型说明**：Task01–Task02 不需要大模型密钥。Task03–Task06 可用预录记录离线重放，也可按 [AMD 免费大模型接入指南](./amd-llm-guide.md) 接入 Token Factory，或填入自有 OpenAI 兼容 API 密钥（如 DeepSeek、GLM）
- **建议节奏**：共 15 天，每天约 1 小时（组队学习的具体开营与打卡截止时间以当期群公告为准）

---

## 开始前：打开第一个 Notebook（二选一）

### 方式一：在 AUPCloud 云端运行（推荐，免装本地环境）

1. 登录 <https://tpe.aupcloud.io/hub/home>，点击 **`Launch Server`**。
2. 在 **Custom Repos** 分类下选择 **`Basic Python Environment`**（CPU 镜像，仅消耗 1 credit/min，不用排 GPU 队）：
   - **Runtime** 建议选 `60` 分钟（提前关机不扣剩余时间）。
   - **Git Repository URL** 填入 `https://github.com/datawhalechina/agentic-robotics`（首次启动会自动把仓库下载到个人目录 `/home/jovyan/agentic-robotics`，关机后也会保留。下次重启留空即可）。
3. 进入 JupyterLab 后，在左侧文件栏打开 [00_setup.ipynb](./00_setup.ipynb)（路径 `team-learning/01-harness-so101/00_setup.ipynb`），按顺序点击运行即可。首次运行会自动调用 [setup_aupcloud.sh](./setup_aupcloud.sh) 安装环境与机械臂模型，约需 2–4 分钟，装好一次后关机重启不会丢。完成后按提示刷新页面，并把右上角内核切换为 **`Agentic Robotics`**。
4. 每次实验结束后，回到 AUPCloud 主页点击 **`Stop My Server`**，避免闲置扣费。

### 方式二：在自己电脑运行（macOS / Linux）

实验代码依赖 Python 3.12。本地除了仿真依赖，还需要安装 **`jupyterlab`**（如果用 VS Code 打开 `.ipynb`，装 `ipykernel` 即可）。在仓库根目录下运行：

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r experiments/requirements.txt jupyterlab
jupyter lab team-learning/01-harness-so101/00_setup.ipynb
```

> 如本机未预装 Python 3.12，也可用 `uv venv --python 3.12` 替代第一行。

---

## 15 天学习安排与打卡要求

| 任务 | 主题 | 对应教程 | 建议周期 | 核心产出与验证要求 |
| --- | --- | --- | --- | --- |
| [**准备**](./00_setup.ipynb) | 环境配置与仿真验证 | [实验总览](https://datawhalechina.github.io/agentic-robotics/simulation/) | 开始前 | 在本地或 AUPCloud 跑通一次叠积木仿真，生成过程动图。 |
| [**Task01**](./task01.ipynb) | 导论、评分标准与执行记录 | [第 1 章](https://datawhalechina.github.io/agentic-robotics/theory/chapter-01.html) / [实验 1](https://datawhalechina.github.io/agentic-robotics/simulation/experiment-01.html) | 2 天 | 提交成功与失败案例的独立评分结果，结合失败日志指出出错步骤，解释脚本打印「完成」时叠放为何仍可能失败。 |
| [**Task02**](./task02.ipynb) | 能力接口与入口门控 | [第 2 章](https://datawhalechina.github.io/agentic-robotics/theory/chapter-02.html) / [实验 2](https://datawhalechina.github.io/agentic-robotics/simulation/experiment-02.html) | 2 天 | 写清核心工具的参数、单位和取值范围，并列出执行前提，对照门控开关前后的运行记录（参数错误与前提不满足各 1 次），说明门控如何在动作前拦截调用。 |
| [**Task03**](./task03.ipynb) | 从顺序脚本到反馈编排 | [第 3 章](https://datawhalechina.github.io/agentic-robotics/theory/chapter-03.html) / [实验 3](https://datawhalechina.github.io/agentic-robotics/simulation/experiment-03.html) | 3 天 | 对比同一场景下的顺序脚本与反馈编排并指出关键反馈，附 1 次预算耗尽记录与 1 次预录模型重放记录，说明反馈如何调整动作及循环如何结束。 |
| [**Task04**](./task04.ipynb) | 监控、结束确认与恢复 | [第 4 章](https://datawhalechina.github.io/agentic-robotics/theory/chapter-04.html) / [实验 4](https://datawhalechina.github.io/agentic-robotics/simulation/experiment-04.html) | 3 天 | 对比同一失败场景关闭与开启重试的日志和评分，说明如何核查动作效果、何时重试或放弃，以及结束前确认的作用，并结合超时记录区分受理、执行结束与效果达成。 |
| [**Task05**](./task05.ipynb) | 状态记忆、失效与重测 | [第 5 章](https://datawhalechina.github.io/agentic-robotics/theory/chapter-05.html) / [实验 5](https://datawhalechina.github.io/agentic-robotics/simulation/experiment-05.html) | 3 天 | 对比沿用旧坐标与失效后重测的重定位次数、放置次数和评分（并说明为何不必每步重测），指出使旧观测失效的动作，从日志提炼 1 条带适用条件与出处的经验。 |
| [**Task06**](./task06.ipynb) | 分层系统与完整 Harness | [第 6 章](https://datawhalechina.github.io/agentic-robotics/theory/chapter-06.html) / [实验 6](https://datawhalechina.github.io/agentic-robotics/simulation/experiment-06.html) | 2 天 | 在移动传送带与决策延迟下对比单层（开/关位置有效期）与高频下层的结果和评分，解读上层停顿、迟到决定与中途取消三类异常，并完成完整 Harness 重放与两项消融对照（逐个关闭模块检验作用）。 |
