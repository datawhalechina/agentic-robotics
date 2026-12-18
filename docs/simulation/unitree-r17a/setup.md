# R1-7A 实验准备

第一次做实验，需要获取代码、安装依赖，再下载并校验仿真模型。已经在这台电脑上完成过这些步骤，可以直接看[以后新开终端](#以后新开终端)。

<a id="first-setup"></a>

## 首次准备

请先安装 Python 3.12 和 Git。下面的命令适用于 Bash 或 zsh。

如果还没有[课程代码](https://github.com/datawhalechina/agentic-robotics)，在终端里运行以下命令，下载代码并进入仓库根目录。已有代码的读者直接进入仓库根目录即可。

```bash
git clone https://github.com/datawhalechina/agentic-robotics.git
cd agentic-robotics
```

### 启用课程环境并安装依赖

依次运行以下命令，创建并启用课程环境，再安装实验需要的软件包。如果已经创建过 `experiments/.venv`，可以跳过第一行。

```bash
python3.12 -m venv experiments/.venv
source experiments/.venv/bin/activate
python -m pip install -r simulation/unitree-r17a/requirements.txt
```

### 下载并校验模型

确认能访问 GitHub 和 Google Drive，在同一个终端里运行以下命令。

```bash
python simulation/unitree-r17a/assets.py
```

程序会下载机械臂、腕部相机和支架的模型以及马克笔场景，在本地生成支架网格。已有的文件会直接复用。如果下载中断，恢复网络连接后再运行一次这条命令。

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

## 进入实验

第一次做实验，请从[实验 1　判断笔有没有放好](experiment-01.md)开始。做完实验 1 后，可以接着做[实验 2　找空位](experiment-02.md)。

在当前终端里运行仿真。程序会把结果打印在终端里，不会自动弹出回放窗口。

<a id="troubleshooting"></a>

## 运行仿真时的故障排查

### 只看到目录路径

如果程序还在运行，请再等一会儿。我们在 macOS 上运行实验 2 时，从看到路径到出现第一组反馈等了约 10 秒。

### macOS 报错退出

我们在 macOS 的沙箱里运行实验 2 时，MuJoCo 初始化渲染器失败，报错的最后一行如下。

```text
mujoco.cgl.cgl.CGLError: invalid CoreGraphics connection
```

如果看到这条报错，可以换用能访问图形界面的本机终端。进入仓库根目录，重新[启用课程环境](#以后新开终端)，再运行原来的实验命令。

### 重新运行后用哪个目录？

用这次重跑生成的新目录。等各组反馈和末行“查看记录或评分”都出现，再把首行“本次记录保存在”后的完整路径赋给 `run_dir`。路径末尾不用加组名。

[返回系列首页](index.md)
