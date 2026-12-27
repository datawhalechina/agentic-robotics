"""把一份执行记录重放成动画，存为同一目录下的 replay.gif，文件不超过 1 MB。

用法（在某个实验的目录里）：python ../tools/replay.py out/seed-51/record.jsonl

重放时按记录第一行里的名称取得任务和机器人，按种子重新建立仿真环境，再逐个执行记录里的动作或者工具调用。
记录里别的行（实验 3 起有决定和结束的原因）不重放。
镜头对着哪里由任务决定。动画按两倍的速度播放。
"""
import importlib
import json
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parents[4])]

import mujoco
from PIL import Image

from harness.tool import call

LIMIT = 1_000_000   # 字节
record = Path(sys.argv[1])
lines = [json.loads(text) for text in record.read_text(encoding="utf-8").splitlines()]
start = lines[0]
world = importlib.import_module("tasks." + start["task"]).World(start["seed"])
package = importlib.import_module("robots." + start["robot"])
robot = package.connect(world)
tools = importlib.import_module("robots." + start["robot"] + ".tools").tools(robot)
if (Path(package.__file__).parent / "lower.py").exists():
    tools = tools + importlib.import_module("robots." + start["robot"] + ".lower").tools(robot)

view, show = world.view(close=True)
world.model.vis.quality.shadowsize = max(world.model.vis.quality.shadowsize, 8192)
world.model.vis.headlight.ambient[:] = 0.46
world.model.vis.headlight.diffuse[:] = 0.40
world.model.light_diffuse[:] *= 0.45
frames, steps = [], 0
with mujoco.Renderer(world.model, 360, 480) as renderer:
    def grab():
        global steps
        steps += 1
        if steps % 30 == 0:   # 每 0.15 秒仿真时间取一帧
            renderer.update_scene(world.data, camera=view, scene_option=show)
            frames.append(Image.fromarray(renderer.render()))

    robot.after_step = grab
    for line in lines[1:]:
        if line["type"] == "action":            # 实验 1 的记录，一行是一个动作
            getattr(robot, line["name"])(*line["arguments"])
        elif line["type"] == "decision":        # 有决策延迟时，按记录推进仿真时间
            gap = line["time"] - robot.now()
            if gap > 1e-6:
                robot.wait(gap)
        elif line["type"] == "tool_call" and line["result"].get("accepted"):    # 实验 2 起是工具调用，只重放执行过的
            try:
                call(tools, line["name"], line["arguments"])
            except Exception:   # 当时工具的函数出了错，重放时也会出错，不影响后面的调用
                pass

target = record.parent / "replay.gif"
colours = 128
sample = Image.new("RGB", (480 * 4, 360))   # 从过程中取四帧拼在一起，用来选颜色
for k in range(4):
    sample.paste(frames[k * (len(frames) - 1) // 3], (480 * k, 0))
while True:
    palette = sample.quantize(colours)
    small = [frame.quantize(palette=palette, dither=Image.Dither.NONE) for frame in frames]
    small[0].save(target, save_all=True, append_images=small[1:], duration=[75] * (len(small) - 1) + [1500], loop=0)
    if target.stat().st_size <= LIMIT or colours <= 8:
        break
    colours //= 2   # 超过上限就减少颜色，再存一次
print(target)
