"""Paired physical trials. Only the public request and prior go to the example caller."""
from dataclasses import replace
import numpy as np

import marker_scene
from trials import CODE


def fixture(index):
    """Use the same layout for both views of the experiment."""
    holes, dye, task, desk = [np.random.default_rng(s) for s in np.random.SeedSequence(index).spawn(4)]
    size = 1
    empty = holes.choice(24, size, replace=False).tolist()
    colors = task.permutation(list(CODE)).tolist()[:size]
    palette = marker_scene.scene.PALETTE
    pens = [palette[i] for i in dye.permutation(24)]
    removed = [p for p in pens if p[0] in {CODE[c] for c in colors}]
    others = [p for p in pens if p not in removed]
    pens = tuple(removed.pop() if i in empty else others.pop() for i in range(24))
    x, y, a = desk.uniform([-3, -4, 66], [3, 4, 76])
    loose = ((empty[0], 120+x, -210+y, a+180*int(desk.integers(2))),)
    cfg = replace(marker_scene.scene.Scene.preset("single"), seed=index, goal_mm=None,
                  pens=pens, loose=loose, center=(-210, -160), yaw=180)
    return cfg, dict(operation="sort", colors=colors, pause=True)
