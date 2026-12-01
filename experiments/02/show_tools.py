"""实验 2：打印这台机械臂各个工具的说明。

用法：python show_tools.py
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))   # 共用的代码在上一级目录

from robots.gripper import connect
from robots.gripper.tools import tools as gripper_tools
from tasks import stack
from tool import describe

tools = gripper_tools(connect(stack.World(1)))
print("\n\n".join(describe(tool) for tool in tools))
