"""不同高度的任务的评分器。单独运行，不被执行任务的代码引用。

用法（在某个实验的目录里）：python ../grader/heights.py out/heights-seed-3

判据比叠积木多一条，高度按两块积木各自的高度算：绿色积木还立着，中心的高度是它自己高度的一半（相差不超过 3 mm）；
红色积木的中心在绿色积木中心的正上方，水平方向相差不超过 10 mm，高出两块积木高度之和的一半（相差不超过 5 mm）；
夹爪没有碰着红色积木；再过 1 秒，上面几条仍然成立，红色积木移动不超过 1 mm。
"""
import json
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parents[4])]

import mujoco
import numpy as np

from tasks import heights

XY, Z, STILL, HOLD = 0.010, 0.005, 0.001, 1.0
UPRIGHT = 0.003   # 绿色积木中心的高度和它立着时相差不超过这么多，算还立着


def judge(folder):
    folder = Path(folder)
    seed = json.loads((folder / "run.json").read_text())["seed"]
    world = heights.World(seed)
    world.load(folder / "final_state.npy")
    model, data = world.model, world.data

    def on_green():
        offset = data.body("red_block").xpos - data.body("green_block").xpos
        return np.linalg.norm(offset[:2]) <= XY and abs(offset[2] - heights.HALF - world.base / 2) <= Z

    def held():
        red, hand = model.body("red_block").id, model.body("gripper").id
        for contact in data.contact[: data.ncon]:
            bodies = {int(model.geom_bodyid[contact.geom1]), int(model.geom_bodyid[contact.geom2])}
            if red in bodies and any(model.body_rootid[b] == model.body_rootid[hand] for b in bodies - {red}):
                return True
        return False

    if abs(data.body("green_block").xpos[2] - world.base / 2) > UPRIGHT:
        return False, "绿色积木被碰倒了"
    if not on_green():
        return False, "红色积木不在绿色积木上"
    if held():
        return False, "夹爪还碰着红色积木"
    before = data.body("red_block").xpos.copy()
    for _ in range(round(HOLD / model.opt.timestep)):
        mujoco.mj_step(model, data)
    if not on_green() or np.linalg.norm(data.body("red_block").xpos - before) > STILL:
        return False, "红色积木没有停稳"
    return True, "红色积木稳定地放在绿色积木上"


if __name__ == "__main__":
    success, reason = judge(sys.argv[1])
    print(("成功" if success else "失败") + "：" + reason)
