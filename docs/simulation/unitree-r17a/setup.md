# R1-7A 实验准备

第一次做实验，需要获取代码、安装依赖，再下载并校验仿真模型。已经在这台电脑上完成过这些步骤，可以直接看[以后新开终端](#以后新开终端)。

<a id="first-setup"></a>

## 首次准备

在终端里克隆[课程仓库](https://github.com/datawhalechina/agentic-robotics)并进入仓库根目录：

```bash
git clone https://github.com/datawhalechina/agentic-robotics.git
cd agentic-robotics
```

### 启用课程环境并安装依赖

请先安装 Python 3.12 和 Git。下面的命令适用于 macOS 与 Linux 的 Bash 或 zsh（Windows 暂未实测）。

在终端里进入仓库根目录，依次运行以下命令，创建并启用课程环境，再安装实验需要的软件包。如果已经创建过 `experiments/.venv`，可以跳过第一行。

```bash
python3.12 -m venv experiments/.venv
source experiments/.venv/bin/activate
python -m pip install -r experiments/r17a/sim/requirements.txt
python -m pip install -e .
```

### 下载并校验模型

确认能访问 GitHub 和 Google Drive，在同一个终端里运行以下命令。

```bash
python experiments/r17a/sim/assets.py
```

程序会下载机械臂、腕部相机和支架的模型以及马克笔场景，在本地生成支架网格。已有的文件会直接复用。如果下载中断，恢复网络连接后再运行一次这条命令。如果无法访问 Google Drive，可以手动获取腕部相机支架文件并放到 `experiments/models/realsense/dex1.step`，再重新运行 `assets.py`，程序会直接校验并使用这个本地文件。

看到下面三条提示，说明模型已经准备好了。每条提示后面还会显示本机的文件路径。

```text
模型校验通过
腕部相机和支架校验通过
马克笔资产校验通过
```

## 以后新开终端

每次新开终端，都要先进入仓库根目录，再启用已有的课程环境。刚在当前终端完成首次准备的读者，无需再运行下面这条命令。

```bash
source experiments/.venv/bin/activate
```

## 无显示器的 Linux

如果系统支持 EGL，可以用它在后台生成相机画面。首次准备和以后每次新开终端，都要在启用课程环境后运行以下命令。

```bash
export MUJOCO_GL=egl
```

<a id="experiment-01"></a>

<a id="先试试实验-1"></a>

## 进入实验 1

课程依赖已经包含 JupyterLab。启用课程环境后，在仓库根目录运行以下命令启动 JupyterLab，再从左侧文件栏打开 `experiments/r17a/01.ipynb` 即可按[实验 1　判断笔有没有放好](experiment-01.md)的顺序分段运行（不要先进入 `experiments/` 或 `experiments/r17a/` 再启动，否则相对路径下的教学配图无法加载）。

```bash
python -m jupyterlab
```

仿真结果会直接打印在 Notebook 单元格或终端里，不会自动弹出实时渲染窗口。打开 Notebook 后，选中第一个代码单元格，按 `Shift + Enter` 执行，等下方出现输出后再依次运行后面的单元格。如果只想从终端运行，每篇实验的第 1 步也都附有对应的命令行入口。

<a id="troubleshooting"></a>

## 运行仿真时的故障排查

### 运行后暂时没有输出

如果程序仍在运行，请再等一会儿。我们在 macOS 上运行实验 2 时，等待约 10 秒才出现第一批输出；实验 5 到实验 7 的单个单元格可能需要运行 20 到 40 秒（使用终端命令行时，这期间只看得到前几行提示）。

### macOS 报错退出

我们在 macOS 的沙箱里运行实验 2 时，MuJoCo 初始化渲染器失败，报错的最后一行如下。

```text
mujoco.cgl.cgl.CGLError: invalid CoreGraphics connection
```

如果看到这条报错，可以换用能访问图形界面的本机终端。进入仓库根目录，重新[启用课程环境](#以后新开终端)，再启动 JupyterLab 或重新运行实验命令。

### 重新运行后看哪份记录？

在 Notebook 里重新执行 `run = lab1.run()`（或 `lab2.run()` / `lab3.start(...)` / `lab4.start(...)` / `lab5.start(...)` / `lab6.start(...)` / `lab7.start(...)`）后，变量会自动指向新生成的记录目录。如果使用终端命令行重跑，实验 1 和实验 2（`run 1`、`run 2`）会在末尾打印供继续查看记录的新命令，直接复制运行即可；实验 3 到实验 7（`lab3` 到 `lab7`）会一次跑完主线并直接打印全部结果。

[返回系列首页](index.md)
