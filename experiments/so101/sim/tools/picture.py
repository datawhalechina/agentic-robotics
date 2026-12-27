"""把一个回合结束时的场景画成图片，存为同一目录下的 final.png。

用法（在某个实验的目录里）：python ../tools/picture.py out/seed-1

任务的名称和种子取自这个目录里的 run.json，镜头对着哪里由任务决定。
"""
import importlib
import json
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parents[4])]

import mujoco
from PIL import Image

folder = Path(sys.argv[1])
run = json.loads((folder / "run.json").read_text())
world = importlib.import_module("tasks." + run["task"]).World(run["seed"])
world.load(folder / "final_state.npy")
world.model.vis.quality.shadowsize = max(world.model.vis.quality.shadowsize, 8192)
world.model.vis.headlight.ambient[:] = 0.46
world.model.vis.headlight.diffuse[:] = 0.40
world.model.light_diffuse[:] *= 0.45
world.model.vis.global_.offwidth = max(world.model.vis.global_.offwidth, 1280)
world.model.vis.global_.offheight = max(world.model.vis.global_.offheight, 960)
view, show = world.view()
with mujoco.Renderer(world.model, 960, 1280) as renderer:
    renderer.update_scene(world.data, camera=view, scene_option=show)
    Image.fromarray(renderer.render()).resize((640, 480), Image.Resampling.LANCZOS).save(folder / "final.png")
print(folder / "final.png")
