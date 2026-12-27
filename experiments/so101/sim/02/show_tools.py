"""实验 2：打印这台机械臂各个工具的说明。

用法：python show_tools.py
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), *([str(HERE.parents[3])] if len(HERE.parents) > 3 else [])]   # 共用的代码在上一级目录

from robots.so101 import connect
from robots.so101.tools import tools as so101_tools
from tasks import stack
from tool import describe

tools = so101_tools(connect(stack.World(1)))
print("\n\n".join(describe(tool) for tool in tools))
