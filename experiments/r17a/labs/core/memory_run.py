"""Simulation runtime and offline recording replay for Lab 5 (Memory)."""
from dataclasses import asdict, replace
import json
from pathlib import Path
from time import perf_counter, sleep

import mujoco as mj
import numpy as np
from PIL import Image

import marker_scene
import wrist_camera
from memory import (
    LIMIT, MAIN_INSTRUCTION, OLD_INSTRUCTION, OPENING_STATEMENT, OPEN_VIEW, PEN_NAMES,
    RECENT, RECOVERY_LIMIT, Tools, by_conservative, by_latest_only, by_rule,
    by_stale_index, prompt,
)
from parameters import load_config, setup
from skill import Reading, Turn, move
from trials import grids, scenario

HERE = Path(__file__).resolve().parents[2]
RECORDINGS = HERE / "recordings/lab5"
SEED = 903
ALT_SEED = 904

SCENES = {
    "still": dict(occlude_first=False, disturb=None, label="三支笔都没动"),
    "hidden": dict(occlude_first=True, disturb=None, label="新笔一端出画"),
    "moved": dict(occlude_first=False, disturb="moved", label="外面两支笔被挪动"),
    "swapped": dict(occlude_first=False, disturb="swapped", label="新笔与没墨的笔互换位置"),
}

RECORDED_KEYS = {
    ("still", MAIN_INSTRUCTION, False, SEED, False): "still",
    ("hidden", MAIN_INSTRUCTION, False, SEED, False): "hidden",
    ("moved", MAIN_INSTRUCTION, False, SEED, False): "moved_new",
    ("moved", OLD_INSTRUCTION, False, SEED, False): "moved_old",
    ("still", MAIN_INSTRUCTION, True, SEED, False): "vision_still",
    ("moved", MAIN_INSTRUCTION, True, SEED, False): "vision_moved",
    ("hidden", MAIN_INSTRUCTION, False, ALT_SEED, False): "hidden_904_plain",
    ("hidden", MAIN_INSTRUCTION, False, ALT_SEED, True): "hidden_904_exp",
}

REVIEWED_EXPERIENCE = [
    {
        "when": "状态记录中某支笔在最新桌面照片里变为不可见（hidden），且照片里没有多出对不上号的笔时",
        "do": "不要把笔当作已经不在，也不要照旧位置直接抓放。先换一个机位再调用一次 look_desk 补拍确认，重新对上号后再执行抓放。",
        "from": "lab5/hidden（种子 903）",
    }
]


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                    encoding="utf-8")


def build_scene(scene_name, seed=SEED):
    if scene_name not in SCENES:
        raise ValueError(f"未知场景 {scene_name}，可选：{'、'.join(SCENES)}")
    prior = setup(load_config())
    prior = replace(prior, box=tuple(round(x * 2000) / 2000 for x in prior.box))
    config, ticket = scenario(seed, "twins")
    box_xy = np.array(prior.box)
    loose_sorted = sorted(
        (float(np.linalg.norm(np.array([x / 1000, y / 1000]) - box_xy)), idx, x, y, a)
        for idx, x, y, a in config.loose
    )
    pen_bodies = {name: row[1] for name, row in zip(PEN_NAMES, loose_sorted)}
    return config, ticket, prior, pen_bodies, SCENES[scene_name]


def protocol(vision=False):
    from harness.state import State
    messages, tools = prompt("", [], State(lambda: 0.0), vision=vision)
    result = dict(
        seed=SEED, calibration=load_config(), limit=LIMIT,
        recovery_limit=RECOVERY_LIMIT, recent=RECENT,
        opening_statement=OPENING_STATEMENT,
        system=messages[0]["content"], tools=tools,
    )
    if vision:
        result["vision"] = True
    return result


def recording(key, instruction, vision=False):
    data = json.loads((RECORDINGS / f"{key}.json").read_text(encoding="utf-8"))
    expected = (data.get("protocol") if vision
                else json.loads((RECORDINGS / "protocol.json").read_text(encoding="utf-8")))
    if expected != protocol(vision=vision):
        raise ValueError("场景、标定或工具定义与录制时不同")
    if data["instruction"] != instruction or not data["turns"]:
        raise ValueError("指令不符或回放为空")
    return data


def _apply_disturbance(model, data, pen_bodies, kind):
    """Physically shift/rotate or swap two desk pens while wrist camera faces the box."""
    def adr(body_idx):
        jnt_id = model.joint(f"pen{body_idx:02d}_free").id
        return int(model.jnt_qposadr[jnt_id])

    a_dry = adr(pen_bodies["没墨的笔"])
    a_new = adr(pen_bodies["新笔"])
    if kind == "moved":
        data.qpos[a_dry:a_dry + 2] += np.array([0.015, 0.016])
        data.qpos[a_new:a_new + 2] += np.array([0.014, -0.012])
        for a, deg in ((a_dry, 18), (a_new, -16)):
            rad = np.deg2rad(deg) / 2
            qz = np.array([np.cos(rad), 0.0, 0.0, np.sin(rad)])
            q0 = data.qpos[a + 3:a + 7].copy()
            res = np.zeros(4)
            mj.mju_mulQuat(res, qz, q0)
            data.qpos[a + 3:a + 7] = res
        data.qvel[9:] = 0.0
    elif kind == "swapped":
        q_dry = data.qpos[a_dry:a_dry + 7].copy()
        q_new = data.qpos[a_new:a_new + 7].copy()
        data.qpos[a_dry:a_dry + 7] = q_new
        data.qpos[a_new:a_new + 7] = q_dry
        data.qvel[9:] = 0.0
    for _ in range(250):
        mj.mj_step(model, data)
    mj.mj_forward(model, data)


def memory_stream(folder, seed, scene_name, config, ticket, steps, pen_bodies, *,
                  capture=False, cast_shadows=True, **metadata):
    """MuJoCo motion stream supporting an optional desk disturbance command ('__disturb__')."""
    xml, assets = marker_scene.build(config, "d405")
    model = mj.MjModel.from_xml_string(xml, assets=assets)
    if not cast_shadows:
        model.light_castshadow[:] = False
    data = marker_scene.initial(model)
    log = dict(
        index=seed, group="twins", scene=scene_name, layout=asdict(config),
        grids=grids(data), ticket=ticket, pen_bodies=pen_bodies,
        motions=[], disturbances=[], **metadata,
    )
    arm_samples, pen_samples, replay_positions = [], [], []
    ids = [model.body(f"pen{i:02d}").id for i in range(len(config.pens))]
    bottom = model.geom("bottom").id
    fine = np.array([model.geom(f"pen{i:02d}_fine").id for i in range(len(ids))])
    ee = data.site("ee")
    command = yield
    w, h = wrist_camera.buffer_size("d405")
    with mj.Renderer(model, height=h, width=w) as renderer:
        while command is not None:
            if isinstance(command, tuple) and command[0] == "__disturb__":
                kind = command[1]
                _apply_disturbance(model, data, pen_bodies, kind)
                log["disturbances"].append(dict(kind=kind, time=round(float(data.time), 2),
                                                sample=len(arm_samples)))
                command = yield Reading(float(data.time), tuple(data.qpos[:9].tolist()), None)
                continue
            start = data.ctrl.copy()
            delta = np.subtract(command.target, start)
            bend = 2 * (command.control - start[:7]) - delta[:7] if isinstance(command, Turn) else None
            n = round(command.seconds / .002)
            for i in range(1, n + round(command.settle / .002) + 1):
                u = .5 - .5 * np.cos(np.pi * min(i / n, 1.))
                data.ctrl[:] = start + delta * u
                if bend is not None:
                    data.ctrl[:7] += u * (1 - u) * bend
                mj.mj_step(model, data, nstep=4)
                if i % 5 == 0:
                    mj.mj_forward(model, data)
                    if capture:
                        replay_positions.append(data.qpos.copy())
                    arm_samples.append([data.time, *data.ctrl, *data.qpos[:9], *ee.xpos, *ee.xmat])
                    contacts = data.contact.geom
                    support = contacts[(contacts == bottom).any(axis=1)]
                    pen_samples.append(np.column_stack((
                        data.xpos[ids], data.xmat[ids, 2::3],
                        data.qvel[9:].reshape(-1, 6), np.isin(fine, support),
                    )))
            image = name = None
            if command.photo:
                name = f"{len(log['motions']):02d}-{command.name}.png"
                image = wrist_camera.render_wrist(renderer, data).copy()
                Image.fromarray(image).save(folder / name)
            obs = Reading(float(data.time), tuple(data.qpos[:9].tolist()), image)
            log["motions"].append(dict(**asdict(command), time=obs.time, measured=obs.joints,
                                       gap=obs.gap, image=name, end=len(arm_samples) - 1))
            command = yield obs
    log["steps"] = steps
    if capture:
        np.savez_compressed(folder / "poses.npz", qpos=np.asarray(replay_positions))
    np.savez_compressed(folder / "trace.npz", arm=np.array(arm_samples),
                        pens=np.array(pen_samples, dtype=np.float32))
    (folder / "log.json").write_text(json.dumps(log, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return folder


class Episode:
    """One paused world for Lab 5. Only Tools receives sensor readings."""

    def __init__(self, folder, scene_name, instruction, mode, *, key=None, wait=True,
                 interactive=True, vision=False, seed=SEED, experience=()):
        self.scene_name, self.instruction, self.mode = scene_name, instruction, mode
        self.wait, self.interactive, self.vision, self.seed = wait, interactive, vision, seed
        self.experience = list(experience or ())
        self.folder = folder
        self.source = recording(key, instruction, vision=vision) if mode == "replay" else None
        self.history, self.end = [], None
        self.record = dict(
            scene=scene_name, seed=seed, instruction=instruction, mode=mode,
            turns=[], protocol=protocol(vision=vision),
        )
        if self.experience:
            self.record["experience"] = self.experience
        if mode == "live":
            import llm
            self.config = llm.load(vision=vision)
            self.record.update(model=self.config["model"], settings=self.config.get("settings", {}))
        elif self.source:
            self.record["model"] = self.source["model"]
        elif mode not in ("manual", "rule", "conservative", "stale_index", "latest_only"):
            raise ValueError(mode)

        self.folder.mkdir(parents=True)
        config, ticket, prior, pen_bodies, spec = build_scene(scene_name, seed=seed)
        self.prior, self.pen_bodies, self.spec = prior, pen_bodies, spec
        self.motions, self.clock = 0, 0.0
        self.disturbed = False
        self.tools = Tools(
            prior,
            clock_fn=lambda: self.clock,
            occlude_first=spec["occlude_first"],
            vision=vision,
            allow_raw_store=(mode == "stale_index"),
        )
        self.stream = memory_stream(
            folder, seed, scene_name, config, ticket, self.tools.transfers, pen_bodies,
            capture=True, cast_shadows=True, instruction=instruction,
            mode=mode, prior=asdict(prior),
        )
        # Perform opening registration shot at OPEN_VIEW (~135 deg from LOOK) so all three starting state records exist at t0.
        next(self.stream)
        open_obs = self.stream.send(move("opening", OPEN_VIEW, .023, 1.0, .45, True))
        self.clock = open_obs.time
        self.motions += 1
        self.tools.register_opening(open_obs)
        self.opening_time = round(self.clock, 2)
        self.save()

    def save(self):
        self.record["end"] = self.end
        self.record["recoveries"] = self.tools.recoveries
        self.record["opening_time"] = self.opening_time
        self.record["state_log"] = self.tools.state_log
        self.record["final_state"] = [
            {k: v for k, v in f.items() if k != "content"}
            | {"where": f["content"].get("where", "桌面"),
               "slot": f["content"].get("slot"),
               "xy": f["content"].get("obs", {}).get("xy")}
            for f in self.tools.state.read()
        ]
        write(self.folder / "calls.json", self.record)

    def _run_generator(self, program):
        obs = None
        while True:
            try:
                motion = program.send(obs)
            except StopIteration as done:
                return done.value
            obs = self.stream.send(motion)
            self.clock = obs.time
            self.motions += 1

    def decide(self, index, preview=None):
        if self.mode == "live":
            import llm
            img = self.tools.vision_image_url if self.vision else None
            messages, tools = prompt(
                self.instruction, self.history, self.tools.state,
                matched=self.tools.matched, experience=self.experience,
                vision=self.vision, desk_image=img,
            )
            if preview:
                preview(index + 1, llm.estimate_tokens(messages, tools), bool(img))
            return llm.chat(messages, tools, self.config)
        if self.mode == "rule":
            t0 = perf_counter()
            name, args = by_rule(self.instruction, self.history, self.tools.state, self.tools.matched)
            return dict(calls=[dict(name=name, arguments=args)], seconds=perf_counter() - t0)
        if self.mode == "conservative":
            name, args = by_conservative(self.instruction, self.history)
            return dict(calls=[dict(name=name, arguments=args)], seconds=0.0)
        if self.mode == "stale_index":
            target = "新笔" if "新笔" in self.instruction else "旧笔"
            name, args = by_stale_index(self.instruction, self.history, self.tools.opening_index[target])
            return dict(calls=[dict(name=name, arguments=args)], seconds=0.0)
        if self.mode == "latest_only":
            name, args = by_latest_only(self.instruction, self.history)
            return dict(calls=[dict(name=name, arguments=args)], seconds=0.0)
        if index >= len(self.source["turns"]):
            raise ValueError("回放记录不完整")
        reply = self.source["turns"][index]["reply"]
        if self.wait:
            sleep(reply["seconds"])
        return reply

    def stop(self, reason):
        self.end = reason
        next(self.stream, None)
        self.stream.close()
        self.save()

    def step(self, announce, manual=None, preview=None):
        if self.end:
            raise ValueError("本回合已结束")
        index = len(self.history)
        if self.mode == "manual":
            reply = dict(calls=[manual], seconds=0.0)
        else:
            try:
                reply = self.decide(index, preview=preview)
            except ValueError:
                if self.mode != "rule":
                    raise
                self.stop("unsupported")
                return
        calls = reply["calls"]
        call = calls[0] if len(calls) == 1 else dict(name=None, arguments=None)
        announce(index + 1, call)
        if call["name"] == "ask" and (self.source or not self.interactive):
            raise ValueError("需要真实用户回答，不能自动代答")
        start_m, start_t = self.motions, self.clock
        result = self._run_generator(self.tools.execute(call["name"], call["arguments"]))
        # Trigger physical desk disturbance right after the first look_box while camera faces the box!
        if call["name"] == "look_box" and self.spec["disturb"] and not self.disturbed:
            self.disturbed = True
            obs_d = self.stream.send(("__disturb__", self.spec["disturb"]))
            self.clock = obs_d.time
        if self.vision and call["name"] == "look_desk" and self.tools.vision_image is not None:
            self.tools.vision_image.save(self.folder / f"desk_pair_turn_{index + 1}.png")
        event = dict(**call, result=result)
        self.history.append(event)
        turn = dict(
            reply=reply, result=result, motions=[start_m, self.motions],
            times=[round(start_t, 6), round(self.clock, 6)],
        )
        self.record["turns"].append(turn)
        self.save()
        if self.source:
            expected = self.source["turns"][index]["result"]
            if result != expected:
                self.stop("mismatch")
                raise ValueError(f"第 {index + 1} 次反馈不同，停止回放。录制 {expected}，实际 {result}")
        reason = result.get("end")
        if reason or index + 1 == LIMIT:
            if self.source and len(self.source["turns"]) != index + 1:
                self.stop("mismatch")
                raise ValueError("回放结束后还有未执行的记录")
            self.stop(reason or "budget")
        return event
