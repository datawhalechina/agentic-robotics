"""实验 7 第二步对照用：门控里“夹爪闭合时不能下降到 0.04 米以下”这条前提的另一种写法。

原来的一条在 robots/gripper/tools.py 里，按夹爪的宽度小于 0.050 米判断夹爪闭合着，夹着积木的夹爪也算在里面。
这里改成只管空着的夹爪：宽度小于 0.028 米，才是闭合而且没有夹着东西。共用的文件不动，run.py 加了 --rule empty 才换成这一条。
"""
from robots.gripper.tools import HELD, LOW


def empty_when_low(name, arguments, observation):
    if name == "move_gripper" and arguments["z"] < LOW and observation["gripper_width"] < HELD:
        return f"夹爪空着闭合时不能下降到 {LOW} 米以下，先张开夹爪"
