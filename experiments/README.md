# 仿真实验代码

按机械臂型号选择对应的实验准备说明与 Notebook 入口：

- **[SO-101 叠积木与动态抓取](../docs/simulation/so101/index.md)**（[实验准备](../docs/simulation/so101/setup.md)）：交互式 Notebook 与主线入口在 `so101/`（`01.ipynb`–`07.ipynb`），底层复用 `01/`–`07/`、`harness/`、`robots/so101/`、`tasks/`、`grader/`、`skills/` 与 `run.py`。
- **[R1-7A 整理马克笔](../docs/simulation/unitree-r17a/index.md)**（[实验准备](../docs/simulation/unitree-r17a/setup.md)）：交互式 Notebook 与主线入口在 `r17a/`（`01.ipynb`–`07.ipynb`），仿真场景与视觉模块在 `simulation/unitree-r17a/`。

公共脚本目录 `dev/` 存放 Notebook 导出与一致性校验脚本（`export_so101.py`、`check_so101.py`、`export_r17a.py`、`check.py` 与 `check_media.py`）。
