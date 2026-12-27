# SO-101 随章实验（叠积木与动态抓取）

本目录包含 SO-101 随章实验的 Jupyter Notebook、Python 接口、离线录制数据与 MuJoCo 仿真底座。

## 快速开始

先按[实验准备](../../docs/simulation/so101/setup.md)配置课程环境并下载机械臂模型。在**仓库根目录**启动 JupyterLab，再从左侧文件栏打开对应 Notebook 即可分段运行（也可运行 `python -B experiments/so101 lab1` 从终端执行）。如在 AUPCloud 上打开本目录 Notebook，请先在右上角切换为 **Agentic Robotics** 内核；首次打开未运行前的预存回放视频可能提示 `Unable to play media.`，运行单元格后图片与视频即可正常显示和播放。

```bash
python -m jupyterlab
```

- [`01.ipynb`](01.ipynb)：实验 1　它说完成了，积木真的叠好了吗？（`labs/lab1.py`）
- [`02.ipynb`](02.ipynb)：实验 2　哪些指令应该在动手前拦住？（`labs/lab2.py`）
- [`03.ipynb`](03.ipynb)：实验 3　下一步动作该由谁来决定？（`labs/lab3.py`，默认免密钥离线回放）
- [`04.ipynb`](04.ipynb)：实验 4　动作发出后，怎么查清结果并应对失败？（`labs/lab4.py`，默认免密钥离线回放）
- [`05.ipynb`](05.ipynb)：实验 5　机器人该记住什么，又该何时更新记忆？（`labs/lab5.py`，默认免密钥离线回放）
- [`06.ipynb`](06.ipynb)：实验 6　决策比环境慢，怎么追上移动的物体并随时叫停？（`labs/lab6.py`，默认免密钥离线回放）
- [`07.ipynb`](07.ipynb)：实验 7　有效的做法怎么变成可复用的技能，又由谁来把关？（`labs/lab7.py`，默认免密钥离线回放）

## 目录说明

- `01.ipynb`–`07.ipynb`：正式实验 Notebook，同时是对应教程页面的唯一源头。
- `labs/`：面向 Notebook 与终端入口（`python -B experiments/so101`）的各章运行接口（`lab1.py`–`lab7.py`）以及共享排版与隔离执行器（`common.py`、`runner.py`）。
- `recordings/`：各章教学静态图、回放视频以及实验 7 技能入库归档验证记录。
- `skills/`：实验 7 的技能包基线（`place-block/`、`stack-blocks/` 等）。
- `sim/`：SO-101 底层 MuJoCo 仿真与各章精简脚本（`01/`–`07/`、`robots/so101/`、`tasks/`、`grader/`、`tools/`、`run.py`），由 `labs/runner.py` 在临时目录中隔离调用。
- `tests/`：自动化回归单测（`test_lab1.py`–`test_lab7.py`）。
