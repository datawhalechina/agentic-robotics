# 仿真实验代码

通用机器人智能体框架库位于仓库根目录的 [`harness/`](../harness/)（通过根目录 `pyproject.toml` 安装后可随处 `import harness`）。本目录只按机械臂型号存放各自独立的实验包及共享环境配置（`requirements.txt`、`providers.json`、`.env.example` 与本地 `models/`）：

- **[SO-101 叠积木与动态抓取](../docs/simulation/so101/index.md)**（[实验准备](../docs/simulation/so101/setup.md)）：交互式 Notebook 与主线入口在 `so101/`（`01.ipynb`–`07.ipynb`），仿真场景、各章精简脚本、独立评分器与技能库在 `so101/sim/`。
- **[R1-7A 整理马克笔](../docs/simulation/unitree-r17a/index.md)**（[实验准备](../docs/simulation/unitree-r17a/setup.md)）：交互式 Notebook 与主线入口在 `r17a/`（`01.ipynb`–`07.ipynb`），仿真场景与视觉模块在 `r17a/sim/`。

Notebook 导出、一致性校验与媒体体积检查脚本统一放在仓库根目录的 [`scripts/`](../scripts/)。
