"""Physical fixtures, independent job tickets and time-ordered sensor logs."""
from dataclasses import asdict, replace
import json

import mujoco as mj
import numpy as np
from PIL import Image

import marker_scene
import wrist_camera
from skill import Reading, Turn

CODE = {"blue": "62", "red": "11", "purple": "82"}


def scenario(index, group):
    cfg = replace(marker_scene.scene.Scene.preset("single"), seed=index, goal_mm=None)
    rng = np.random.default_rng(index)
    if group in ("seated", "recheck"):
        # Drop a free pen over hole 9 using the asset library's normal initial conditions.
        angle = rng.uniform(39, 51) if group != "seated" else 0
        cfg = replace(cfg, loose=(), drops=((0, 17.65, 35.30, angle, 4),))
        return cfg, dict(operation="inspect", colors=["blue"], destination=9, recheck=group == "recheck")
    if group == "twins":
        palette = marker_scene.scene.PALETTE
        slots = [j for j, p in enumerate(palette) if p[0] in CODE.values()]
        pens = list(palette)
        pens[slots[0]] = pens[slots[1]] = pens[slots[2]] = palette[17]
        loose = []
        for i, j in enumerate(rng.permutation(slots)):
            x, y, a = rng.uniform([-3, -4, 66], [3, 4, 76])
            loose.append((int(j), 70+50*i+x, -190-20*i+y, a+180*rng.integers(2)))
        cfg = replace(cfg, pens=tuple(pens), loose=tuple(loose))
        return cfg, dict(operation="compare", colors=["blue"])
    if group != "single":
        raise ValueError("unknown scenario")
    x, y, a = rng.uniform([90, -235, 45], [150, -185, 85])
    cfg = replace(cfg, loose=((0, x, y, a+180*(index%2)),))
    return cfg, dict(operation="single", retry=False)


def grids(data):
    return [np.mean([data.geom(f"grid_y{j}_{i%4}").xpos for j in (i//4, i//4+1)], axis=0).tolist()
            for i in range(24)]


def simulate(folder, index, group, config, ticket, program, *, capture=False, cast_shadows=True, **metadata):
    """Run a supplied generator. Its only feedback is a timestamped Reading."""
    xml, assets = marker_scene.build(config, "d405", cover=group == "visual-mask")
    model = mj.MjModel.from_xml_string(xml, assets=assets)
    if not cast_shadows:
        model.light_castshadow[:] = False
    data = marker_scene.initial(model)
    log = dict(index=index, group=group, layout=asdict(config), grids=grids(data),
               ticket=ticket, motions=[], **metadata)
    arm_samples, pen_samples = [], []
    replay_positions = []
    ids = [model.body(f"pen{i:02d}").id for i in range(len(config.pens))]
    bottom = model.geom("bottom").id
    fine = np.array([model.geom(f"pen{i:02d}_fine").id for i in range(len(ids))])
    ee = data.site("ee")
    command = next(program)
    w, h = wrist_camera.buffer_size("d405")
    with mj.Renderer(model, height=h, width=w) as renderer:
        while True:
            start = data.ctrl.copy()
            delta = np.subtract(command.target, start)
            # A quadratic Bezier is the original chord plus u(1-u)(2C-A-B).
            bend = 2*(command.control-start[:7])-delta[:7] if isinstance(command, Turn) else None
            n = round(command.seconds/.002)
            for i in range(1, n+round(command.settle/.002)+1):
                u = .5-.5*np.cos(np.pi*min(i/n, 1.))
                data.ctrl[:] = start + delta*u
                if bend is not None:
                    data.ctrl[:7] += u*(1-u)*bend
                mj.mj_step(model, data, nstep=4)
                if i % 5 == 0:
                    mj.mj_forward(model, data)
                    if capture:
                        replay_positions.append(data.qpos.copy())
                    arm_samples.append([data.time, *data.ctrl, *data.qpos[:9], *ee.xpos, *ee.xmat])
                    contacts = data.contact.geom
                    support = contacts[(contacts == bottom).any(axis=1)]
                    pen_samples.append(np.column_stack((data.xpos[ids], data.xmat[ids, 2::3],
                                         data.qvel[9:].reshape(-1, 6), np.isin(fine, support))))
            image = None
            name = None
            if command.photo:
                name = f"{len(log['motions']):02d}-{command.name}.png"
                image = wrist_camera.render_wrist(renderer, data).copy()
                Image.fromarray(image).save(folder / name)
            obs = Reading(data.time, tuple(data.qpos[:9].tolist()), image)
            log["motions"].append(dict(**asdict(command), time=obs.time, measured=obs.joints,
                                       gap=obs.gap, image=name, end=len(arm_samples)-1))
            try:
                command = program.send(obs)
            except StopIteration as done:
                log["steps"] = done.value
                break
    if capture:
        np.savez_compressed(folder / "poses.npz", qpos=np.asarray(replay_positions))
    np.savez_compressed(folder / "trace.npz", arm=np.array(arm_samples),
                        pens=np.array(pen_samples, dtype=np.float32))
    (folder / "log.json").write_text(json.dumps(log, indent=2)+"\n")
    return folder


def motion_stream(folder, index, group, config, ticket, steps, *, capture=False,
                  cast_shadows=True, **metadata):
    """Send one Motion per Reading. Send None at the end of the job to save its logs."""
    xml, assets = marker_scene.build(config, "d405", cover=group == "visual-mask")
    model = mj.MjModel.from_xml_string(xml, assets=assets)
    if not cast_shadows:
        model.light_castshadow[:] = False
    data = marker_scene.initial(model)
    log = dict(index=index, group=group, layout=asdict(config), grids=grids(data),
               ticket=ticket, motions=[], **metadata)
    arm_samples, pen_samples = [], []
    replay_positions = []
    ids = [model.body(f"pen{i:02d}").id for i in range(len(config.pens))]
    bottom = model.geom("bottom").id
    fine = np.array([model.geom(f"pen{i:02d}_fine").id for i in range(len(ids))])
    ee = data.site("ee")
    command = yield
    w, h = wrist_camera.buffer_size("d405")
    with mj.Renderer(model, height=h, width=w) as renderer:
        while command is not None:
            start = data.ctrl.copy()
            delta = np.subtract(command.target, start)
            bend = 2*(command.control-start[:7])-delta[:7] if isinstance(command, Turn) else None
            n = round(command.seconds/.002)
            for i in range(1, n+round(command.settle/.002)+1):
                u = .5-.5*np.cos(np.pi*min(i/n, 1.))
                data.ctrl[:] = start + delta*u
                if bend is not None:
                    data.ctrl[:7] += u*(1-u)*bend
                mj.mj_step(model, data, nstep=4)
                if i % 5 == 0:
                    mj.mj_forward(model, data)
                    if capture:
                        replay_positions.append(data.qpos.copy())
                    arm_samples.append([data.time, *data.ctrl, *data.qpos[:9], *ee.xpos, *ee.xmat])
                    contacts = data.contact.geom
                    support = contacts[(contacts == bottom).any(axis=1)]
                    pen_samples.append(np.column_stack((data.xpos[ids], data.xmat[ids, 2::3],
                                         data.qvel[9:].reshape(-1, 6), np.isin(fine, support))))
            image = None
            name = None
            if command.photo:
                name = f"{len(log['motions']):02d}-{command.name}.png"
                image = wrist_camera.render_wrist(renderer, data).copy()
                Image.fromarray(image).save(folder / name)
            obs = Reading(data.time, tuple(data.qpos[:9].tolist()), image)
            log["motions"].append(dict(**asdict(command), time=obs.time, measured=obs.joints,
                                       gap=obs.gap, image=name, end=len(arm_samples)-1))
            command = yield obs
    log["steps"] = steps
    if capture:
        np.savez_compressed(folder / "poses.npz", qpos=np.asarray(replay_positions))
    np.savez_compressed(folder / "trace.npz", arm=np.array(arm_samples),
                        pens=np.array(pen_samples, dtype=np.float32))
    (folder / "log.json").write_text(json.dumps(log, indent=2)+"\n")
    return folder
