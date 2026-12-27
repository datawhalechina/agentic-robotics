"""实验 7：读入技能库，打印各条技能的状态和筛选的结果。不让机器人运动，不发请求。

用法：python library.py                   只提供在这台机械臂上已验证的技能
      python library.py --trial           试用的技能也提供
      python library.py --library copy    读入另一个目录里的技能库，默认是上一级目录的 skills/
      python library.py --trial --input   另外打印技能目录的长度，以及带技能目录的第一轮用户消息
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[3])]   # 共用的代码在上一级目录

import skills
from harness.decide import compose
from harness.state import State
from harness.view import select
from robots.so101 import connect, lower
from robots.so101 import tools as so101
from tasks import heights

trial = "--trial" in sys.argv
robot = connect(heights.World(3))
tools = so101.tools(robot) + lower.tools(robot)
library = HERE / sys.argv[sys.argv.index("--library") + 1] if "--library" in sys.argv else skills.LIBRARY
offered, dropped = skills.load("so101", tools, trial, library)
print(f"技能库里有 {len(offered) + len(dropped)} 条技能，在这台机械臂上：")
reasons = {skill["name"]: reason for skill, reason in dropped}
for skill in sorted(offered + [skill for skill, _ in dropped], key=lambda skill: skill["name"]):
    kind = "可执行" if "entry" in skill["manifest"] else "文本　"
    verdict = "不提供，" + reasons[skill["name"]] if skill["name"] in reasons else "提供"
    print(f"  {skill['name']:18}{skill['manifest']['version']}  {kind}  {skills.STATUS[skill['status']]}  {verdict}")

if "--input" in sys.argv:   # 第一轮的用户消息有多长：不带技能，带技能目录，各条技能的正文都读过
    state, chosen = State(robot.now), skills.selecting(select, offered)
    plain = compose(select(heights.INSTRUCTION, robot.observe(), [], state))
    listed = compose(chosen(heights.INSTRUCTION, robot.observe(), [], state))
    view = chosen(heights.INSTRUCTION, robot.observe(), [], state)
    view["skills"] = [{**item, "body": skill["body"]} for item, skill in zip(view["skills"], offered)]
    print(f"技能目录有 {len(offered)} 条，名称和描述共 {sum(len(skill['name']) + len(skill['description']) for skill in offered)} 个字符，"
          f"正文共 {sum(len(skill['body']) for skill in offered)} 个字符")
    print(f"第一轮的用户消息：不带技能 {len(plain)} 个字符，带技能目录 {len(listed)} 个字符，各条的正文都读过以后 {len(compose(view))} 个字符")
    print(listed)
