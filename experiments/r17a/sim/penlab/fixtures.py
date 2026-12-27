"""Paired physical trials. Only the public request and prior go to the example caller."""
from dataclasses import replace
import numpy as np

import marker_scene
from trials import CODE


def fixture(index, group=None):
    """Use the same layout for both views of the experiment, or three pens for lab 3."""
    series = group == "visual-series"
    seed = [index, 1] if series else index
    holes, dye, task, desk = [np.random.default_rng(s) for s in np.random.SeedSequence(seed).spawn(4)]
    size = 3 if series else 1
    empty = holes.choice(24, size, replace=False).tolist()
    colors = task.permutation(list(CODE)).tolist()[:size]
    palette = marker_scene.scene.PALETTE
    pens = [palette[i] for i in dye.permutation(24)]
    removed = [p for p in pens if p[0] in {CODE[c] for c in colors}]
    others = [p for p in pens if p not in removed]
    pens = tuple(removed.pop() if i in empty else others.pop() for i in range(24))
    loose = []
    for j, slot in enumerate(empty):
        lateral = j - size // 2
        x, y, a = desk.uniform([-3, -4, 66], [3, 4, 76])
        loose.append((slot, 120 + 50 * lateral + x, -210 - 20 * lateral + y, a + 180 * int(desk.integers(2))))
    cfg = replace(marker_scene.scene.Scene.preset("single"), seed=index, goal_mm=None,
                  pens=pens, loose=tuple(loose), center=(-210, -160), yaw=180)
    return cfg, dict(operation="sort", colors=colors, pause=True)
