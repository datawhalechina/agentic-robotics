#!/usr/bin/env bash
# AUPCloud (Basic Python Environment - CPU) 一键初始化脚本
# 用法：bash setup_aupcloud.sh
# 说明：所有文件都会安装到主目录（/home/jovyan）下，关机后保留，重复运行会自动跳过已完成的步骤。

set -euo pipefail

ENV_DIR="${AGENTIC_ENV_DIR:-$HOME/.conda-agentic}"
KERNEL_NAME="agentic-robotics"
KERNEL_DISPLAY="Agentic Robotics"
KERNEL_JSON="$HOME/.local/share/jupyter/kernels/$KERNEL_NAME/kernel.json"

# 自动定位仓库根目录（包含 experiments/requirements.txt）
find_repo_root() {
  local dir
  for start in "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)" "$(pwd)" "$HOME/agentic-robotics"; do
    dir="$start"
    while [ "$dir" != "/" ]; do
      if [ -f "$dir/experiments/requirements.txt" ]; then
        echo "$dir"
        return 0
      fi
      dir="$(dirname "$dir")"
    done
  done
  return 1
}

if ! REPO_ROOT="$(find_repo_root)"; then
  echo "没有找到仓库里的 experiments/requirements.txt，请先进入 agentic-robotics 目录后再运行本脚本。"
  exit 1
fi

echo "仓库目录：$REPO_ROOT"
echo "环境目录：$ENV_DIR"
echo ""

# 选择可用的包管理器（AUPCloud 预装 mamba / conda）
if command -v mamba >/dev/null 2>&1; then
  CONDA_CMD="mamba"
elif command -v conda >/dev/null 2>&1; then
  CONDA_CMD="conda"
else
  echo "没有检测到 mamba 或 conda。本脚本面向 AUPCloud 环境；如果你在自己电脑上运行，请直接使用 Python 虚拟环境安装 experiments/requirements.txt。"
  exit 1
fi

# 1. 准备 Python 3.12、Jupyter 内核、图形库和 git
if [ -x "$ENV_DIR/bin/python" ] \
   && [ -x "$ENV_DIR/bin/git" ] \
   && [ -e "$ENV_DIR/lib/libEGL.so.1" ] \
   && [ -e "$ENV_DIR/lib/libGL.so.1" ] \
   && [ -e "$ENV_DIR/lib/libOpenGL.so.0" ] \
   && "$ENV_DIR/bin/python" -c "import ipykernel" >/dev/null 2>&1; then
  echo "[1/4] 基础环境与图形库已存在，跳过安装。"
else
  echo "[1/4] 正在创建基础环境并安装图形库（首次约需 1–2 分钟，请稍候）……"
  if [ -d "$ENV_DIR/conda-meta" ]; then
    "$CONDA_CMD" install -y -p "$ENV_DIR" -c conda-forge \
      python=3.12 pip ipykernel mesalib libgl libopengl git
  else
    "$CONDA_CMD" create -y -p "$ENV_DIR" -c conda-forge \
      python=3.12 pip ipykernel mesalib libgl libopengl git
  fi
fi

# 2. 安装仿真实验 Python 依赖与课程 harness 包
if "$ENV_DIR/bin/python" -c "import mujoco, numpy, PIL" >/dev/null 2>&1; then
  echo "[2/4] 仿真依赖（mujoco / numpy / pillow）已安装，跳过。"
else
  echo "[2/4] 正在安装仿真依赖（首次约需 1 分钟）……"
  "$ENV_DIR/bin/pip" install --no-input --progress-bar off -r "$REPO_ROOT/experiments/requirements.txt"
fi
if ! "$ENV_DIR/bin/python" -c "import harness" >/dev/null 2>&1; then
  "$ENV_DIR/bin/pip" install --no-input --progress-bar off --no-deps -e "$REPO_ROOT"
fi

# 3. 下载 SO-101 机械臂仿真模型（脚本内置校验，已下载的文件会自动跳过）
echo "[3/4] 正在检查并下载 SO-101 机械臂模型……"
"$ENV_DIR/bin/python" "$REPO_ROOT/experiments/so101/sim/robots/so101/fetch_model.py"

# 4. 注册持久化 Jupyter 内核，并写入图形渲染所需环境变量
echo "[4/4] 正在注册 Jupyter 内核「$KERNEL_DISPLAY」……"
"$ENV_DIR/bin/python" -m ipykernel install --user \
  --name "$KERNEL_NAME" \
  --display-name "$KERNEL_DISPLAY" >/dev/null

"$ENV_DIR/bin/python" - "$KERNEL_JSON" "$ENV_DIR" <<'PY'
import json
import os
import sys
from pathlib import Path

kernel_json = Path(sys.argv[1])
env_dir = sys.argv[2]

data = json.loads(kernel_json.read_text(encoding="utf-8"))
env = data.setdefault("env", {})
env["MUJOCO_GL"] = "egl"
env["LD_LIBRARY_PATH"] = f"{env_dir}/lib"
env["__EGL_VENDOR_LIBRARY_DIRS"] = f"{env_dir}/share/glvnd/egl_vendor.d"

path_parts = [f"{env_dir}/bin"]
for item in os.environ.get("PATH", "").split(":"):
    if item and item not in path_parts:
        path_parts.append(item)
env["PATH"] = ":".join(path_parts)

kernel_json.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
PY

echo ""
echo "============================================================"
echo "环境准备完成！"
echo "下一步："
echo "  1. 刷新一次浏览器页面（若弹出「离开此网站」，直接点「离开」）"
echo "  2. 点击页面右上角的内核名称，切换为「$KERNEL_DISPLAY」"
echo "  3. 回到 00_setup.ipynb，先重新运行第一个代码单元，看到“环境已就绪”后再依次运行其余单元"
echo "============================================================"
