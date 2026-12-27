# R1-7A 随章实验（整理马克笔）

本目录包含 R1-7A 随章实验的 Jupyter Notebook、Python 接口与离线录制数据。

## 快速开始

先按[实验准备](../../docs/simulation/unitree-r17a/setup.md)配置课程环境并校验模型。在**仓库根目录**启动 JupyterLab，再从左侧文件栏打开对应 Notebook 即可分段运行（不要 `cd experiments/r17a` 后启动，否则教学配图会越过服务器根目录）：

```bash
python -m jupyterlab
```

- [`01.ipynb`](01.ipynb)：实验 1　判断笔有没有放好（`lab1.py`）
- [`02.ipynb`](02.ipynb)：实验 2　找空位（`lab2.py`）
- [`03.ipynb`](03.ipynb)：实验 3　编排（`lab3.py`，默认免密钥离线回放）
- [`04.ipynb`](04.ipynb)：实验 4　监控与恢复（`lab4.py`，默认免密钥离线回放）
- [`05.ipynb`](05.ipynb)：实验 5　记忆（`lab5.py`，默认免密钥离线回放）
- [`06.ipynb`](06.ipynb)：实验 6　分层系统（`lab6.py`，默认免密钥离线回放）
- [`07.ipynb`](07.ipynb)：实验 7　技能与技能库（`lab7.py`，默认免密钥离线回放）

## 目录说明

- `01.ipynb`–`07.ipynb`：正式实验 Notebook，同时是对应教程页面的唯一源头。
- `lab1.py`–`lab7.py`：面向 Notebook 的精简运行、查看、评分与核验接口。
- `recordings/`：实验 3、实验 4（`recordings/lab4/`）、实验 5（`recordings/lab5/`）、实验 6（`recordings/lab6/`）与实验 7（`recordings/lab7/`）的真实大模型/多模态离线录制与教学配图。
- `skills/`：实验 7 的技能包基线（`recover-after-slip/`）。
- `sim/`：R1-7A 机械臂与腕部相机模型、马克笔场景、视觉与评分底层模块（`penlab/`）及模型下载脚本（`assets.py`）。
- 其余 `.py` 文件与 `calibration.json`：仿真控制、门控、独立物理评分器及终端入口（`python -B experiments/r17a`）。
