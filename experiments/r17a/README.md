# R1-7A 随章实验（整理马克笔）

本目录包含 R1-7A 随章实验的 Jupyter Notebook、Python 接口与离线录制数据。

## 快速开始

先按[实验准备](../../docs/simulation/unitree-r17a/setup.md)配置课程环境并校验模型。在**仓库根目录**启动 JupyterLab，再从左侧文件栏打开对应 Notebook 即可分段运行（不要 `cd experiments/r17a` 后启动，否则教学配图会越过服务器根目录）：

```bash
python -m jupyterlab
```

- [`01.ipynb`](01.ipynb)：实验 1　判断笔有没有放好（`labs/lab1.py`）
- [`02.ipynb`](02.ipynb)：实验 2　找空位（`labs/lab2.py`）
- [`03.ipynb`](03.ipynb)：实验 3　编排（`labs/lab3.py`，默认免密钥离线回放）
- [`04.ipynb`](04.ipynb)：实验 4　监控与恢复（`labs/lab4.py`，默认免密钥离线回放）
- [`05.ipynb`](05.ipynb)：实验 5　记忆（`labs/lab5.py`，默认免密钥离线回放）
- [`06.ipynb`](06.ipynb)：实验 6　分层系统（`labs/lab6.py`，默认免密钥离线回放）
- [`07.ipynb`](07.ipynb)：实验 7　技能与技能库（`labs/lab7.py`，默认免密钥离线回放）

## 目录说明

- `01.ipynb`–`07.ipynb`：正式实验 Notebook，同时是对应教程页面的唯一源头。
- `labs/`：面向 Notebook 与终端入口（`python -B experiments/r17a`）的各章运行接口（`lab1.py`–`lab7.py`），以及 `core/` 下的控制、门控、视觉测量、独立物理评分器与标定文件（`calibration.json`）。
- `recordings/`：实验 3–7 的真实大模型/多模态离线录制与教学配图。
- `skills/`：实验 7 的技能包基线（`recover-after-slip/`）。
- `sim/`：R1-7A 机械臂与腕部相机模型、马克笔场景、视觉与评分底层模块（`penlab/`）及模型下载脚本（`assets.py`）。
- `tests/`：自动化回归单测（`test_lab3.py`–`test_lab7.py`）。
