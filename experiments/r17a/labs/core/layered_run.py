"""Continuous 500 Hz simulation runtime, fault injections and offline replay for Lab 6."""
from dataclasses import asdict, replace
import json
from pathlib import Path
from time import perf_counter, sleep

import mujoco as mj
import numpy as np
from PIL import Image

import marker_scene
import wrist_camera
from cases import Case, prepare
from guided import tracking
from harness.gate import check as check_schema
from layered import (
    CN_TO_EN, COLORS, CTRL_DT, DEFAULT_LIMIT_S, DEFAULT_VALIDITY_S, EN_TO_CN,
    HEARTBEAT_S, LIMIT, MAIN_INSTRUCTION, RECENT, RECOVERY_LIMIT, SLOT_STALE_S,
    STAGE_LABELS, STATUSES, TOOLS, VISION_TOOLS, by_code, check_resume_gate,
    check_store_gate, compose_scene_pair, encode_jpeg_data_url, prompt,
    stale_photo_gate_check,
)
from measure import scan_box
from parameters import load_config
from registration import updated, valid
from sight import candidates
from skill import CLOSE, LOOK, OPEN, Reading, Turn, compact_turn, move, over_caps, plan_pick, plan_place, pose
from trials import grids

HERE = Path(__file__).resolve().parents[2]
RECORDINGS = HERE / "recordings/lab6"
SEED = 903

# Physical fault parameters verified on seed 903 (visual-series):
# - stall: disconnect starts at pen 2 turn tick 550 (1.10s into 2.20s turn) for 8.0s;
#   1.0s command validity expires at tick 1050 (2.10s, pen nearly vertical).
# - bump: brief downward push on pen 2 at early turn tick 40 (50 ms, -6 N),
#   pen slips out over the desk within ~88 ms (<10 mm gap) and lands cleanly in desk FOV.
STALL_START_TICK = 550
STALL_DURATION_S = 8.0
BUMP_START_TICK = 40
BUMP_FORCE = (0.0, 0.0, -6.0)
BUMP_DURATION_TICKS = 25

SCENES = {
    "serial": dict(overlap=False, fault=None, label="放好后请求"),
    "overlap": dict(overlap=True, fault=None, label="抬起后请求"),
    "stall": dict(overlap=True, fault="stall", label="上层停顿"),
    "bump": dict(overlap=True, fault="bump", label="途中被碰"),
}

RECORDED_KEYS = {
    ("serial", MAIN_INSTRUCTION, False): "serial",
    ("overlap", MAIN_INSTRUCTION, False): "overlap",
    ("stall", MAIN_INSTRUCTION, False): "stall",
    ("bump", MAIN_INSTRUCTION, False): "bump",
    ("serial", MAIN_INSTRUCTION, True): "vision_serial",
    ("overlap", MAIN_INSTRUCTION, True): "vision_overlap",
}

CODE_MAP = {"62": "蓝笔", "11": "红笔", "82": "紫笔"}


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                    encoding="utf-8")


def build_scene(seed=SEED):
    case = Case(6, "layered", "sequence", "按蓝、红、紫的顺序连续收笔。", "blue red purple", "overlap")
    config, ticket, prior = prepare(case, seed, load_config())
    prior = replace(prior, compact=True)
    pen_bodies = {}
    for idx, *_ in config.loose:
        code = config.pens[idx][0]
        pen_bodies[CODE_MAP[code]] = idx
    return config, ticket, prior, pen_bodies


def protocol(vision=False):
    messages, tools = prompt("", [], {}, vision=vision)
    result = dict(
        seed=SEED, calibration=load_config(), limit=LIMIT,
        recovery_limit=RECOVERY_LIMIT, recent=RECENT,
        limit_s=DEFAULT_LIMIT_S, validity_s=DEFAULT_VALIDITY_S,
        slot_stale_s=SLOT_STALE_S,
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


class ContinuousSim:
    """500 Hz MuJoCo simulator that never freezes during upper-layer waits."""

    def __init__(self, folder, seed, scene_name, config, ticket, prior, pen_bodies, *,
                 capture=True, cast_shadows=True, metadata=None):
        self.folder = folder
        self.config = config
        self.prior = prior
        self.pen_bodies = pen_bodies
        self.capture = capture
        xml, assets = marker_scene.build(config, "d405")
        self.model = mj.MjModel.from_xml_string(xml, assets=assets)
        if not cast_shadows:
            self.model.light_castshadow[:] = False
        self.data = marker_scene.initial(self.model)
        self.ids = [self.model.body(f"pen{i:02d}").id for i in range(len(config.pens))]
        self.bottom = self.model.geom("bottom").id
        self.fine = np.array([self.model.geom(f"pen{i:02d}_fine").id for i in range(len(self.ids))])
        self.ee = self.data.site("ee")
        w, h = wrist_camera.buffer_size("d405")
        self.renderer = mj.Renderer(self.model, height=h, width=w)
        self.arm_samples = []
        self.pen_samples = []
        self.replay_positions = []
        self.tick_count = 0
        self.log = dict(
            index=seed, group="sequence", scene=scene_name, layout=asdict(config),
            grids=grids(self.data), ticket=ticket, pen_bodies=pen_bodies,
            motions=[], steps=[], **(metadata or {}),
        )
        self.closed = False

    @property
    def time(self):
        return float(self.data.time)

    @property
    def gap(self):
        return float(0.0459 + self.data.qpos[7] + self.data.qpos[8])

    def _record_sample(self):
        mj.mj_forward(self.model, self.data)
        if self.capture:
            self.replay_positions.append(self.data.qpos.copy())
        self.arm_samples.append([
            self.data.time, *self.data.ctrl, *self.data.qpos[:9], *self.ee.xpos, *self.ee.xmat,
        ])
        contacts = self.data.contact.geom
        support = contacts[(contacts == self.bottom).any(axis=1)]
        self.pen_samples.append(np.column_stack((
            self.data.xpos[self.ids], self.data.xmat[self.ids, 2::3],
            self.data.qvel[9:].reshape(-1, 6), np.isin(self.fine, support),
        )))

    def _step_one_tick(self):
        mj.mj_step(self.model, self.data, nstep=4)
        self.tick_count += 1
        if self.tick_count % 5 == 0:
            self._record_sample()

    def reading(self, rgb=None):
        return Reading(self.time, tuple(self.data.qpos[:9].tolist()), rgb)

    def snapshot(self):
        return dict(
            qpos=self.data.qpos.copy(),
            qvel=self.data.qvel.copy(),
            ctrl=self.data.ctrl.copy(),
            time=float(self.data.time),
            tick_count=self.tick_count,
        )

    def step_hold(self, seconds, *, name="hold", grip_mode="keep"):
        """Advance simulation at 500 Hz while holding arm pose."""
        ticks = max(0, round(seconds / CTRL_DT))
        if ticks == 0:
            return self.reading()
        t0 = self.time
        if grip_mode == "qpos":
            self.data.ctrl[:7] = self.data.qpos[:7].copy()
        elif grip_mode == "close":
            self.data.ctrl[7:9] = CLOSE
        elif grip_mode == "release":
            self.data.ctrl[7:9] = OPEN
        for _ in range(ticks):
            if grip_mode == "qpos":
                self.data.ctrl[7:9] = self.data.qpos[7:9].copy()
            self._step_one_tick()
        mj.mj_forward(self.model, self.data)
        obs = self.reading()
        self.log["motions"].append(dict(
            name=name, target=self.data.ctrl.tolist(), seconds=round(seconds, 4),
            settle=0.0, photo=False, time=obs.time, measured=obs.joints,
            gap=obs.gap, image=None, end=max(0, len(self.arm_samples) - 1),
            ticks=ticks, start_time=round(t0, 4),
        ))
        return obs

    def settle_after_stop(self, *, max_s=0.45, vel_tol=0.02, grip_close=True):
        """Hold current arm targets until arm joint velocities fall below threshold."""
        self.data.ctrl[:7] = self.data.ctrl[:7].copy()
        if grip_close:
            self.data.ctrl[7:9] = CLOSE
        max_ticks = round(max_s / CTRL_DT)
        t0 = self.time
        ticks = 0
        for ticks in range(1, max_ticks + 1):
            self._step_one_tick()
            if float(np.max(np.abs(self.data.qvel[:7]))) < vel_tol and ticks >= 25:
                break
        mj.mj_forward(self.model, self.data)
        obs = self.reading()
        self.log["motions"].append(dict(
            name="stop_settle", target=self.data.ctrl.tolist(),
            seconds=round(self.time - t0, 4), settle=0.0, photo=False,
            time=obs.time, measured=obs.joints, gap=obs.gap, image=None,
            end=max(0, len(self.arm_samples) - 1), ticks=ticks, start_time=round(t0, 4),
        ))
        return obs

    def run_motion(self, cmd, *, check_slip=False, limit_deadline=None, on_tick=None):
        """Execute one Motion/Turn at 500 Hz, supporting real-time interruptions."""
        t0 = self.time
        start = self.data.ctrl.copy()
        delta = np.subtract(cmd.target, start)
        bend = 2 * (cmd.control - start[:7]) - delta[:7] if isinstance(cmd, Turn) else None
        n = max(1, round(cmd.seconds / CTRL_DT))
        total = n + round(cmd.settle / CTRL_DT)
        interrupted = None
        executed = 0
        for i in range(1, total + 1):
            u = 0.5 - 0.5 * np.cos(np.pi * min(i / n, 1.0))
            self.data.ctrl[:] = start + delta * u
            if bend is not None:
                self.data.ctrl[:7] += u * (1 - u) * bend
            self._step_one_tick()
            executed = i
            if on_tick is not None:
                ev = on_tick(i, self)
                if ev is not None:
                    interrupted = ev
                    break
            if limit_deadline is not None and self.time >= limit_deadline:
                interrupted = dict(reason="limit", tick=i, time=self.time)
                break
            if check_slip and self.gap < 0.010:
                interrupted = dict(reason="slip", tick=i, time=self.time, gap_mm=round(self.gap * 1000, 2))
                break
        self.data.xfrc_applied[:] = 0.0
        mj.mj_forward(self.model, self.data)
        image = name = None
        if cmd.photo and interrupted is None:
            name = f"{len(self.log['motions']):02d}-{cmd.name}.png"
            image = wrist_camera.render_wrist(self.renderer, self.data).copy()
            Image.fromarray(image).save(self.folder / name)
        obs = self.reading(image)
        self.log["motions"].append(dict(
            **asdict(cmd), time=obs.time, measured=obs.joints, gap=obs.gap,
            image=name, end=max(0, len(self.arm_samples) - 1),
            ticks=executed, start_time=round(t0, 4),
            interrupted=interrupted["reason"] if interrupted else None,
        ))
        return obs, interrupted

    def close(self, steps=None):
        if self.closed:
            return
        self.closed = True
        self.renderer.close()
        if steps is not None:
            self.log["steps"] = steps
        if self.capture and self.replay_positions:
            np.savez_compressed(self.folder / "poses.npz", qpos=np.asarray(self.replay_positions))
        np.savez_compressed(
            self.folder / "trace.npz",
            arm=np.array(self.arm_samples),
            pens=np.array(self.pen_samples, dtype=np.float32),
        )
        write(self.folder / "log.json", self.log)


def run_hold_comparison(snapshot, turn_cmd, cal, slot, pen_body, cap_sign, offset, config):
    """Run local 0-token physical comparison of 3 timeout handlers from the exact outage moment."""
    xml, assets = marker_scene.build(config, "d405")
    model = mj.MjModel.from_xml_string(xml, assets=assets)
    pen_bid = model.body(f"pen{pen_body:02d}").id
    results = []

    def reset_to_snap(data):
        data.qpos[:] = snapshot["qpos"]
        data.qvel[:] = snapshot["qvel"]
        data.ctrl[:] = snapshot["ctrl"]
        data.time = snapshot["time"]
        mj.mj_forward(model, data)

    def advance_turn(data, start_tick, end_tick):
        start = snapshot["turn_start_ctrl"]
        delta = np.subtract(turn_cmd.target, start)
        bend = 2 * (turn_cmd.control - start[:7]) - delta[:7]
        n = max(1, round(turn_cmd.seconds / CTRL_DT))
        for i in range(start_tick, end_tick + 1):
            u = 0.5 - 0.5 * np.cos(np.pi * min(i / n, 1.0))
            data.ctrl[:] = start + delta * u
            data.ctrl[:7] += u * (1 - u) * bend
            mj.mj_step(model, data, nstep=4)
        mj.mj_forward(model, data)

    # 1) noexpire: ignores 1.0s validity and runs rest of turn + over_caps into box
    data = mj.MjData(model)
    reset_to_snap(data)
    n_turn = round(turn_cmd.seconds / CTRL_DT) + round(turn_cmd.settle / CTRL_DT)
    advance_turn(data, STALL_START_TICK + 1, n_turn)
    moves = plan_place(cal, slot, cap_sign, np.array(offset), crowded=True)[1:]
    for m in moves:
        s0 = data.ctrl.copy()
        dl = np.subtract(m.target, s0)
        nm = max(1, round(m.seconds / CTRL_DT))
        for i in range(1, nm + round(m.settle / CTRL_DT) + 1):
            u = 0.5 - 0.5 * np.cos(np.pi * min(i / nm, 1.0))
            data.ctrl[:] = s0 + dl * u
            mj.mj_step(model, data, nstep=4)
    mj.mj_forward(model, data)
    gap_mm = (0.0459 + float(data.qpos[7] + data.qpos[8])) * 1000
    z_mm = float(data.xpos[pen_bid][2] * 1000)
    results.append(dict(
        tag="6/noexpire", label="不设有效期继续",
        gap_mm=round(gap_mm, 2), pen_z_mm=round(z_mm, 1),
        where=f"放入 {slot} 号位", note="8 秒内上层失控，无法中途叫停",
        qpos_2s=None,
    ))

    # 2) hold & 3) qpos: both run 1.0s countdown (500 ticks to tick 1050), then hold 2.0s
    expire_tick = STALL_START_TICK + round(DEFAULT_VALIDITY_S / CTRL_DT)
    for tag, label, grip_mode, note in (
        ("6/hold", "到期保持并夹紧", "hold", "笔留在夹爪里，夹紧力保持"),
        ("6/qpos", "改写为实测位置", "qpos", "夹紧力归零，笔滑落桌面"),
    ):
        data = mj.MjData(model)
        reset_to_snap(data)
        advance_turn(data, STALL_START_TICK + 1, expire_tick)
        if grip_mode == "hold":
            data.ctrl[7:9] = CLOSE
        else:
            data.ctrl[:7] = data.qpos[:7].copy()
        for _ in range(round(2.0 / CTRL_DT)):
            if grip_mode == "qpos":
                data.ctrl[7:9] = data.qpos[7:9].copy()
            mj.mj_step(model, data, nstep=4)
        mj.mj_forward(model, data)
        gap_mm = (0.0459 + float(data.qpos[7] + data.qpos[8])) * 1000
        z_mm = float(data.xpos[pen_bid][2] * 1000)
        where = "夹爪里" if z_mm > 150.0 else "掉落桌面"
        results.append(dict(
            tag=tag, label=label, gap_mm=round(gap_mm, 2), pen_z_mm=round(z_mm, 1),
            where=where, note=note, qpos_2s=data.qpos.copy(),
        ))
    return results


class Episode:
    """One non-paused 500 Hz world for Lab 6."""

    def __init__(self, folder, scene_name, instruction=MAIN_INSTRUCTION, mode="replay", *,
                 key=None, wait=True, interactive=True, vision=False, seed=SEED):
        if scene_name not in SCENES:
            raise ValueError(f"未知场景 {scene_name}，可选：{'、'.join(SCENES)}")
        self.scene_name, self.instruction, self.mode = scene_name, instruction, mode
        self.wait, self.interactive, self.vision, self.seed = wait, interactive, vision, seed
        self.spec = SCENES[scene_name]
        self.overlap = self.spec["overlap"] and mode not in ("manual", "code")
        self.fault = self.spec["fault"]
        self.check_slip = (mode != "nocheck")
        self.folder = folder
        self.source = recording(key, instruction, vision=vision) if mode == "replay" else None
        self.source_idx = 0
        self.history, self.end = [], None
        self.recoveries = 0
        self.discarded = 0
        self.stored_pens = []
        self.desk_pens = list(COLORS)
        self.empty_slots = []
        self.last_obs_time = 0.0
        self.last_desk_frame = None
        self.gate_demo = None
        self.paused = None  # info needed to resume an interrupted store
        self.looked_after_stop = False
        self.lower_busy = False
        self.holding_pen = False
        self.scene_image = None
        self.scene_image_url = None
        self.fault_triggered = False
        self.hold_snapshot = None
        self.hold_comparison = None
        self.bump_trace = []
        self.last_stop_report = None
        self.transfers = []
        self.wait_windows = []
        self.timeline_events = []
        self.pending_prefetch = None  # (turn_record, call, reply) ready for next step

        self.record = dict(
            scene=scene_name, seed=seed, instruction=instruction, mode=mode,
            overlap=self.overlap, turns=[], llm_replies=[], wait_windows=[], timeline=[],
            transfers=[], protocol=protocol(vision=vision),
        )
        if mode == "live":
            import llm
            self.llm_config = llm.load(vision=vision)
            self.record.update(model=self.llm_config["model"], settings=self.llm_config.get("settings", {}))
        elif self.source:
            self.record["model"] = self.source["model"]
        elif mode not in ("manual", "code", "nocheck"):
            raise ValueError(mode)

        self.folder.mkdir(parents=True, exist_ok=True)
        config, ticket, prior, pen_bodies = build_scene(seed=seed)
        self.config, self.prior, self.pen_bodies = config, prior, pen_bodies
        self.sim = ContinuousSim(
            folder, seed, scene_name, config, ticket, prior, pen_bodies,
            capture=True, cast_shadows=True,
            metadata=dict(instruction=instruction, mode=mode, prior=asdict(prior)),
        )
        self.save()

    @property
    def clock(self):
        return self.sim.time

    def progress_summary(self, *, in_progress_pen=None):
        summary = dict(
            stored=list(self.stored_pens),
            remaining_desk=[c for c in self.desk_pens if c not in self.stored_pens],
            empty_count=len(self.empty_slots) if self.empty_slots else 3 - len(self.stored_pens),
            last_obs_time=round(self.last_obs_time, 2),
            sim_clock=round(self.clock, 2),
            holding_pen=self.holding_pen,
        )
        if in_progress_pen:
            summary["in_progress"] = in_progress_pen
        if self.paused:
            summary["paused_pen"] = self.paused["pen"]
            summary["paused_reason"] = self.paused["reason"]
        return summary

    def save(self):
        self.record["end"] = self.end
        self.record["recoveries"] = self.recoveries
        self.record["discarded"] = self.discarded
        self.record["wait_windows"] = self.wait_windows
        self.record["timeline"] = self.timeline_events
        self.record["transfers"] = self.transfers
        if self.gate_demo:
            self.record["gate_demo"] = self.gate_demo
        if self.last_stop_report:
            self.record["last_stop_report"] = self.last_stop_report
        if self.bump_trace:
            self.record["bump_trace"] = self.bump_trace
        write(self.folder / "calls.json", self.record)

    def _next_reply(self, history_for_llm, progress, *, preview=None, turn_num=None):
        if self.mode == "live":
            import llm
            img = self.scene_image_url if self.vision else None
            messages, tools = prompt(
                self.instruction, history_for_llm, progress,
                vision=self.vision, scene_image=img,
            )
            if preview:
                preview(turn_num or (len(self.history) + 1), llm.estimate_tokens(messages, tools), bool(img))
            reply = llm.chat(messages, tools, self.llm_config)
            self.record["llm_replies"].append(reply)
            return reply
        if self.mode in ("code", "nocheck"):
            name, args = by_code(history_for_llm, progress)
            return dict(calls=[dict(name=name, arguments=args)], seconds=0.0)
        # replay mode: consume recorded replies in exact chronological order
        replies = self.source.get("llm_replies") or [t["reply"] for t in self.source["turns"]]
        if self.source_idx >= len(replies):
            raise ValueError("回放记录不完整")
        reply = replies[self.source_idx]
        self.source_idx += 1
        self.record["llm_replies"].append(reply)
        if self.wait:
            sleep(reply["seconds"])
        return reply

    def _run_look(self):
        t0 = self.clock
        if self.holding_pen and self.paused is not None:
            # Holding pen mid-air: do NOT move arm; verify clamping gap, velocity & box slot age
            gap_mm = round(self.sim.gap * 1000, 2)
            max_vel = round(float(np.max(np.abs(self.sim.data.qvel[:7]))), 4)
            clamping = bool(np.allclose(self.sim.data.ctrl[7:9], CLOSE, atol=1e-3))
            held_ok = bool(clamping and 13.0 <= gap_mm <= 17.0)
            settled = bool(max_vel < 0.02)
            slot_age = round(self.clock - self.paused["box_time"], 2)
            self.paused["held_confirmed"] = held_ok
            self.looked_after_stop = True
            self.last_obs_time = self.clock
            self.timeline_events.append(dict(
                kind="lower", name="look_hold", start=round(t0, 2), end=round(self.clock, 2),
                ticks=0, detail=f"gap={gap_mm}mm",
            ))
            return dict(
                mode="holding_check",
                pen=self.paused["pen"],
                gap_mm=gap_mm,
                clamping=clamping,
                held_confirmed=held_ok,
                settled=settled,
                slot_age_s=slot_age,
                time=round(self.clock, 2),
            )

        # Empty gripper: scan box & desk
        gen = scan_box("dense", self.prior)
        obs = None
        box_rgb = None
        while True:
            try:
                cmd = gen.send(obs)
            except StopIteration as done:
                reg = done.value
                break
            obs, _ = self.sim.run_motion(cmd)
            if box_rgb is None and obs.rgb is not None:
                box_rgb = obs.rgb.copy()
        empty = [i for i, s in enumerate(reg["slots"]) if s == "empty"]
        unknown = [i for i, s in enumerate(reg["slots"]) if s == "unknown"]
        box_t = round(reg["times"][-1], 2)
        desk_obs, _ = self.sim.run_motion(move("desk", LOOK, 0.023, 1.4, 0.5, True))
        opts = candidates(desk_obs, self.prior)
        pens_cn = [EN_TO_CN[p["color"]] for p in opts if p["color"] in EN_TO_CN]
        self.empty_slots = empty
        self.desk_pens = pens_cn
        self.last_obs_time = desk_obs.time
        self.looked_after_stop = True
        self.timeline_events.append(dict(
            kind="lower", name="look", start=round(t0, 2), end=round(self.clock, 2),
            ticks=round((self.clock - t0) / CTRL_DT),
        ))
        if self.vision and box_rgb is not None and desk_obs.rgb is not None:
            pair = compose_scene_pair(box_rgb, desk_obs.rgb, box_t, desk_obs.time)
            self.scene_image = pair
            self.scene_image_url = encode_jpeg_data_url(pair)
            pair.save(self.folder / f"scene_pair_{len(self.history) + 1}.png")
            return dict(
                empty=empty, unknown=unknown, frame=round(desk_obs.time, 2),
                note="已附上笔盒与桌面并排照片，请直接看图辨认桌上剩余笔的颜色",
            )
        return dict(empty=empty, unknown=unknown, pens=pens_cn, frame=round(desk_obs.time, 2))

    def _run_place_moves(self, moves, *, pen_cn, slot, cal, estimate, offset,
                         step_info, limit_deadline, is_pen2, stop_at=None,
                         prefetch_ctx=None):
        """Execute turn -> ... -> retreat at 500 Hz with tracking, slip, stall, bump and stop."""
        pen_body = self.pen_bodies[pen_cn]
        pen_bid = self.sim.model.body(f"pen{pen_body:02d}").id
        t_start = step_info["t_start"]

        for m in moves:
            if m.name == "retreat":
                m = replace(m, settle=m.settle + 2.0)

            on_tick = None
            non_interruptible = (m.name == "release")
            manual_stop_accepted = None

            if stop_at == m.name:
                if non_interruptible:
                    # Release cannot be interrupted mid-open; record request accepted, stop after release!
                    manual_stop_accepted = round(self.clock + 0.10, 2)
                else:
                    def stop_hook(i, sim):
                        if i == 300:
                            return dict(reason="stopped", tick=i, time=sim.time)
                        return None
                    on_tick = stop_hook
            elif is_pen2 and not self.fault_triggered and m.name == "turn":
                if self.fault == "stall":
                    turn_start_ctrl = self.sim.data.ctrl.copy()
                    expire_tick = STALL_START_TICK + round(DEFAULT_VALIDITY_S / CTRL_DT)
                    outage_info = {}

                    def stall_hook(i, sim):
                        if i == STALL_START_TICK:
                            outage_info["outage_start"] = sim.time
                            outage_info["last_hb"] = sim.time
                            outage_info["sample_start"] = len(sim.arm_samples)
                            self.hold_snapshot = dict(
                                **sim.snapshot(),
                                turn_start_ctrl=turn_start_ctrl,
                                turn_cmd=m,
                                cal=cal,
                                slot=slot,
                                pen_body=pen_body,
                                cap_sign=estimate["cap"],
                                offset=list(offset),
                            )
                        if i >= expire_tick:
                            outage_info["expired_at"] = sim.time
                            return dict(reason="expired", tick=i, time=sim.time, **outage_info)
                        return None

                    on_tick = stall_hook
                elif self.fault == "bump":
                    bump_samples = []

                    def bump_hook(i, sim):
                        if BUMP_START_TICK <= i < BUMP_START_TICK + BUMP_DURATION_TICKS:
                            sim.data.xfrc_applied[pen_bid, :3] = BUMP_FORCE
                        else:
                            sim.data.xfrc_applied[pen_bid, :] = 0.0
                        if BUMP_START_TICK - 25 <= i <= BUMP_START_TICK + 200 and i % 2 == 0:
                            bump_samples.append(dict(
                                t=round(sim.time, 4),
                                gap_mm=round(sim.gap * 1000, 2),
                                pen_z_mm=round(float(sim.data.xpos[pen_bid][2] * 1000), 1),
                            ))
                        if i == BUMP_START_TICK:
                            self.bump_trace.append(dict(event="push_start", t=round(sim.time, 4)))
                        return None

                    on_tick = bump_hook

            obs, intr = self.sim.run_motion(
                m,
                check_slip=self.check_slip and (m.name not in ("release", "retreat")),
                limit_deadline=limit_deadline if not non_interruptible else None,
                on_tick=on_tick,
            )

            if self.fault == "bump" and is_pen2 and not self.fault_triggered and m.name == "turn":
                self.fault_triggered = True
                if intr and intr["reason"] == "slip":
                    self.bump_trace.append(dict(event="lower_stop", t=round(intr["time"], 4),
                                                gap_mm=intr["gap_mm"]))
                if bump_samples:
                    self.record["bump_samples"] = bump_samples

            if manual_stop_accepted is not None:
                # Non-interruptible release finished; now stop cleanly
                obs_s = self.sim.settle_after_stop(grip_close=False)
                self.holding_pen = False
                self.paused = None
                return dict(
                    status="stopped_after_release",
                    stage=STAGE_LABELS.get(m.name, m.name),
                    accepted_s=manual_stop_accepted,
                    settled_s=round(obs_s.time, 2),
                    elapsed_s=round(obs_s.time - t_start, 2),
                    gap_mm=round(obs_s.gap * 1000, 2),
                    note="松爪动作一旦开始不可中途打断，在松爪完成后才停下",
                )

            if intr is not None:
                reason = intr["reason"]
                accepted_s = round(intr["time"], 2)
                if reason == "expired":
                    self.fault_triggered = True
                    # Hold pose & keep CLOSE clamping for remaining outage (7.0s)
                    obs_settle = self.sim.settle_after_stop(grip_close=True)
                    settled_s = round(obs_settle.time, 2)
                    rem_outage = max(0.0, intr["outage_start"] + STALL_DURATION_S - self.clock)
                    obs_after = self.sim.step_hold(rem_outage, name="stall_hold", grip_mode="close")
                    self.sim.log["outage"] = dict(
                        start_s=round(intr["outage_start"], 2),
                        expired_s=round(intr["expired_at"], 2),
                        end_s=round(obs_after.time, 2),
                        sample_start=intr["sample_start"],
                        sample_end=len(self.sim.arm_samples),
                        pen_body=pen_body,
                    )
                    self.holding_pen = True
                    self.looked_after_stop = False
                    self.paused = dict(
                        pen=pen_cn, slot=slot, cal=cal, estimate=estimate, offset=list(offset),
                        box_time=step_info["box_time"], reason="expired", held_confirmed=False,
                    )
                    rep = dict(
                        status="expired",
                        stage=STAGE_LABELS.get(m.name, m.name),
                        last_confirm_s=round(intr["last_hb"], 2),
                        expired_s=round(intr["expired_at"], 2),
                        settled_s=settled_s,
                        recover_s=round(obs_after.time, 2),
                        elapsed_s=round(obs_after.time - t_start, 2),
                        gap_mm=round(obs_after.gap * 1000, 2),
                        note="超过 1.0 秒未收到上层确认，控制层已保持姿态并维持夹紧",
                    )
                    self.last_stop_report = rep
                    return rep

                if reason == "slip":
                    obs_settle = self.sim.settle_after_stop(grip_close=True)
                    # Let dropped pen finish bouncing and settle on the desk
                    self.sim.step_hold(1.5, name="slip_settle", grip_mode="close")
                    self.holding_pen = False
                    self.looked_after_stop = False
                    self.paused = None
                    rep = dict(
                        status="slip",
                        stage=STAGE_LABELS.get(m.name, m.name),
                        detected_s=accepted_s,
                        settled_s=round(obs_settle.time, 2),
                        elapsed_s=round(self.clock - t_start, 2),
                        gap_mm=intr["gap_mm"],
                        note="控制周期检测到夹爪开度小于 10 毫米，笔已滑脱，控制层立即停下",
                    )
                    self.last_stop_report = rep
                    return rep

                # reason in ("limit", "stopped")
                obs_settle = self.sim.settle_after_stop(grip_close=True)
                self.holding_pen = True
                self.looked_after_stop = False
                self.paused = dict(
                    pen=pen_cn, slot=slot, cal=cal, estimate=estimate, offset=list(offset),
                    box_time=step_info["box_time"], reason=reason, held_confirmed=False,
                )
                rep = dict(
                    status=reason,
                    stage=STAGE_LABELS.get(m.name, m.name),
                    accepted_s=accepted_s,
                    settled_s=round(obs_settle.time, 2),
                    elapsed_s=round(obs_settle.time - t_start, 2),
                    gap_mm=round(obs_settle.gap * 1000, 2),
                    note="达到执行上限停下" if reason == "limit" else "收到停止请求后减速停稳",
                )
                self.last_stop_report = rep
                return rep

            # Segment-end tracking check (from guided.py)
            if self.check_slip and m.name in ("turn", "align", "mouth", "guide", "square", "above", "insert"):
                chk = tracking(m, obs, step_info)
                if chk["suspect"]:
                    obs_settle = self.sim.settle_after_stop(grip_close=True)
                    self.holding_pen = bool(obs.gap >= 0.010)
                    self.looked_after_stop = False
                    self.paused = None
                    rep = dict(
                        status="tracking_stop",
                        stage=STAGE_LABELS.get(m.name, m.name),
                        settled_s=round(obs_settle.time, 2),
                        elapsed_s=round(obs_settle.time - t_start, 2),
                        gap_mm=round(obs.gap * 1000, 2),
                        note="跟踪偏差或开度超出阈值，控制层停下",
                    )
                    self.last_stop_report = rep
                    return rep

        # Reached end of retreat cleanly!
        self.holding_pen = False
        self.paused = None
        if pen_cn not in self.stored_pens:
            self.stored_pens.append(pen_cn)
        if slot in self.empty_slots:
            self.empty_slots = [s for s in self.empty_slots if s != slot]
        return dict(status="released", pen=pen_cn, slot=slot, elapsed_s=round(self.clock - t_start, 2))

    def _run_store(self, args, *, preview=None):
        pen_cn = args["pen"]
        limit_s = float(args.get("limit_s", DEFAULT_LIMIT_S))
        stop_at = args.get("stop_at")
        t_start = self.clock
        limit_deadline = t_start + limit_s
        self.lower_busy = True

        try:
            # 1) Lower layer scans pen box
            gen = scan_box("dense", self.prior)
            obs = None
            while True:
                try:
                    cmd = gen.send(obs)
                except StopIteration as done:
                    reg = done.value
                    break
                obs, _ = self.sim.run_motion(cmd)
            if reg["reason"] != "ok" or "empty" not in reg["slots"]:
                return dict(status="no_opening", elapsed_s=round(self.clock - t_start, 2))
            box_time = reg["times"][-1]
            empties = [i for i, s in enumerate(reg["slots"]) if s == "empty"]
            slot = empties[0]
            cal = updated(self.prior, reg)

            # 2) Lower layer scans desk
            desk_obs, _ = self.sim.run_motion(move("desk", LOOK, 0.023, 1.4, 0.5, True))
            opts = candidates(desk_obs, cal)
            en_color = CN_TO_EN[pen_cn]
            matches = [p for p in opts if p["color"] == en_color]
            if len(matches) != 1 or not matches[0]["cap"]:
                return dict(status="unclear", elapsed_s=round(self.clock - t_start, 2),
                            note=f"当前桌面照片未能唯一识别{pen_cn}")
            estimate = matches[0]
            self.last_obs_time = desk_obs.time

            # Demonstrate Lab 2/3 gate rejecting previous pen's stale photo timestamp on pen 2
            if self.last_desk_frame is not None and self.gate_demo is None:
                step_for_gate = dict(
                    registration=reg, slots=reg["slots"], inventory_time=box_time,
                    options=opts, frame=desk_obs.time, color=en_color,
                    slot=slot, candidate=estimate["index"],
                )
                self.gate_demo = stale_photo_gate_check(self.last_desk_frame, step_for_gate)
            self.last_desk_frame = desk_obs.time

            # 3) Pick & lift & carry
            pick_moves = plan_pick(estimate, desk_obs.joints, -0.004)
            grasp = None
            carry_target = pick_moves[-1].target
            for pm in pick_moves:
                obs, intr = self.sim.run_motion(
                    pm,
                    check_slip=self.check_slip and pm.name in ("lift", "carry"),
                    limit_deadline=limit_deadline,
                )
                if intr is not None:
                    held_now = pm.name in ("lift", "carry") and obs.gap >= 0.010
                    obs_s = self.sim.settle_after_stop(grip_close=held_now)
                    self.holding_pen = held_now
                    self.looked_after_stop = False
                    if held_now and grasp is not None:
                        grasp_copy = grasp.copy()
                        grasp_copy[0] += cal.extension
                        grasp_copy[1] = (obs_s.joints[8] - obs_s.joints[7]) / 2
                        self.paused = dict(
                            pen=pen_cn, slot=slot, cal=cal, estimate=estimate,
                            offset=grasp_copy.tolist(), box_time=box_time,
                            reason=intr["reason"], held_confirmed=False,
                        )
                    else:
                        self.paused = None
                    rep = dict(
                        status=intr["reason"], stage=STAGE_LABELS.get(pm.name, pm.name),
                        accepted_s=round(intr["time"], 2), settled_s=round(obs_s.time, 2),
                        elapsed_s=round(obs_s.time - t_start, 2), gap_mm=round(obs_s.gap * 1000, 2),
                        note="达到执行上限停下" if intr["reason"] == "limit" else "夹持异常停下",
                    )
                    self.last_stop_report = rep
                    self.transfers.append(dict(pen=pen_cn, slot=slot, status=rep["status"],
                                               start=round(t_start, 2), end=round(self.clock, 2)))
                    return rep
                if pm.name == "close":
                    p_hand, rot_hand = pose(obs.joints, "dex1_base_link")
                    grasp = rot_hand.T @ (np.r_[estimate["xy"], 0.0075] - p_hand)
                if self.check_slip and pm.name in ("close", "lift", "carry") and obs.gap < 0.010:
                    self.holding_pen = False
                    return dict(status="empty" if pm.name == "close" else "slip",
                                stage=STAGE_LABELS.get(pm.name, pm.name),
                                elapsed_s=round(self.clock - t_start, 2), gap_mm=round(obs.gap * 1000, 2))

            self.holding_pen = True
            grasp[0] += cal.extension
            grasp[1] = (obs.joints[8] - obs.joints[7]) / 2
            offset = grasp.tolist()
            step_info = dict(estimate=estimate, offset=offset, box_time=box_time, t_start=t_start)

            # 4) If overlap mode and >= 1 other pen remains on desk (not yet last pen),
            #    submit next upper-layer decision right after carry!
            is_pen2 = (len(self.stored_pens) == 1)
            prefetch = None
            remaining_after = [c for c in COLORS if c not in self.stored_pens and c != pen_cn]
            if self.overlap and remaining_after:
                t_submit = self.clock
                in_prog_history = list(self.history) + [dict(
                    name="store", arguments=dict(pen=pen_cn),
                    result=dict(status="in_progress", pen=pen_cn, stage="搬运完成，正在翻转入盒"),
                )]
                prog = self.progress_summary(in_progress_pen=pen_cn)
                next_reply = self._next_reply(
                    in_prog_history, prog, preview=preview, turn_num=len(self.history) + 2,
                )
                calls = next_reply["calls"]
                next_call = calls[0] if len(calls) == 1 else dict(name=None, arguments=None)
                t_ready = t_submit + next_reply["seconds"]
                prefetch = dict(
                    submitted=round(t_submit, 4),
                    ready=round(t_ready, 4),
                    seconds=next_reply["seconds"],
                    reply=next_reply,
                    call=next_call,
                )

            # 5) Place (turn -> align -> ... -> retreat)
            place_moves = plan_place(cal, slot, estimate["cap"], np.array(offset), crowded=True)
            place_moves[0] = compact_turn(carry_target, estimate["cap"])
            result = self._run_place_moves(
                place_moves, pen_cn=pen_cn, slot=slot, cal=cal, estimate=estimate,
                offset=offset, step_info=step_info, limit_deadline=limit_deadline,
                is_pen2=is_pen2, stop_at=stop_at, prefetch_ctx=prefetch,
            )

            # 6) Resolve overlapped prefetch!
            if prefetch is not None:
                if result["status"] == "released":
                    t_end = self.clock
                    idle_s = max(0.0, round(prefetch["ready"] - t_end, 2))
                    if idle_s > 0:
                        self.sim.step_hold(idle_s, name="wait_overlap")
                    self.wait_windows.append(dict(
                        submitted=round(prefetch["submitted"], 2),
                        ready=round(prefetch["ready"], 2),
                        consumed=round(self.clock, 2),
                        seconds=prefetch["seconds"],
                        idle_s=idle_s,
                        overlapped=True,
                        discarded=False,
                        call=prefetch["call"],
                    ))
                    self.pending_prefetch = prefetch
                else:
                    # Interruption occurred: discard overlapped reply!
                    self.discarded += 1
                    ready_t = max(prefetch["ready"], self.clock) if result["status"] == "expired" else prefetch["ready"]
                    if self.fault == "bump":
                        self.bump_trace.append(dict(event="reply_arrived", t=round(prefetch["ready"], 4)))
                    reason_text = (
                        "控制层因有效期到期已停下，回复依据的进度已过时"
                        if result["status"] == "expired"
                        else f"控制层因 {result['status']} 已停下，提前发出的请求作废"
                    )
                    self.wait_windows.append(dict(
                        submitted=round(prefetch["submitted"], 2),
                        ready=round(ready_t, 2),
                        consumed=None,
                        seconds=prefetch["seconds"],
                        idle_s=0.0,
                        overlapped=True,
                        discarded=True,
                        reason=reason_text,
                        call=prefetch["call"],
                    ))
                    result["discarded_reply"] = dict(
                        call=prefetch["call"],
                        seconds=prefetch["seconds"],
                        usage=prefetch["reply"].get("usage", {}),
                        ready_s=round(ready_t, 2),
                        reason=reason_text,
                    )
                    # Store discarded reply inside record["turns"] metadata via Episode.step
                    self._last_discarded_reply = prefetch["reply"]

            self.transfers.append(dict(pen=pen_cn, slot=slot, status=result["status"],
                                       start=round(t_start, 2), end=round(self.clock, 2)))
            self.timeline_events.append(dict(
                kind="lower", name=f"store({pen_cn})", start=round(t_start, 2),
                end=round(self.clock, 2), ticks=round((self.clock - t_start) / CTRL_DT),
                status=result["status"],
            ))
            return result
        finally:
            self.lower_busy = False

    def _run_resume(self):
        p = self.paused
        t_start = self.clock
        self.lower_busy = True
        self.recoveries += 1
        try:
            obs_now = self.sim.reading()
            moves = plan_place(p["cal"], p["slot"], p["estimate"]["cap"], np.array(p["offset"]), crowded=True)
            moves[0] = compact_turn(obs_now.joints, p["estimate"]["cap"])
            step_info = dict(estimate=p["estimate"], offset=p["offset"], box_time=p["box_time"], t_start=t_start)
            result = self._run_place_moves(
                moves, pen_cn=p["pen"], slot=p["slot"], cal=p["cal"], estimate=p["estimate"],
                offset=p["offset"], step_info=step_info, limit_deadline=t_start + DEFAULT_LIMIT_S,
                is_pen2=False,
            )
            self.transfers.append(dict(pen=p["pen"], slot=p["slot"], status=result["status"],
                                       resumed=True, start=round(t_start, 2), end=round(self.clock, 2)))
            self.timeline_events.append(dict(
                kind="lower", name=f"resume({p['pen']})", start=round(t_start, 2),
                end=round(self.clock, 2), ticks=round((self.clock - t_start) / CTRL_DT),
                status=result["status"],
            ))
            return result
        finally:
            self.lower_busy = False

    def execute_tool(self, name, args, *, preview=None):
        if not isinstance(name, str) or not isinstance(args, dict):
            return dict(refused="每次请给出一个工具名和一组参数")
        # Manual-mode extra args (limit_s, stop_at) are allowed on store
        check_args = ({k: v for k, v in args.items() if k not in ("limit_s", "stop_at")}
                      if self.mode == "manual" and name == "store" else args)
        tools_def = VISION_TOOLS if self.vision else TOOLS
        reason = check_schema(tools_def, name, check_args, None)
        if reason:
            return dict(refused=reason)
        if name == "finish" and args.get("status") not in STATUSES:
            return dict(refused="finish 的 status 必须为 stored、not_stored 或 unknown")
        if name == "ask":
            return dict(answer=input(args["question"] + " "))
        if name == "finish":
            if args["status"] == "stored" and len(self.stored_pens) < 1:
                return dict(refused="尚未收好任何一支笔，不能汇报已收好")
            return dict(end="finish", status=args["status"], report=args["report"])
        if name == "look":
            return self._run_look()
        if name == "resume":
            gate_err = check_resume_gate(
                self.paused, self.looked_after_stop, self.clock,
                recoveries=self.recoveries, recovery_limit=RECOVERY_LIMIT,
            )
            if gate_err:
                return dict(refused=gate_err)
            return self._run_resume()
        if name == "store":
            gate_err = check_store_gate(
                args, lower_busy=self.lower_busy, holding_pen=self.holding_pen,
                stored_pens=self.stored_pens, recoveries=self.recoveries,
                recovery_limit=RECOVERY_LIMIT,
            )
            if gate_err:
                return dict(refused=gate_err)
            # Count re-storing a pen that previously slipped as 1 recovery
            if any(t["pen"] == args["pen"] and t["status"] != "released" for t in self.transfers):
                if self.recoveries >= RECOVERY_LIMIT:
                    return dict(refused=f"已用完 {RECOVERY_LIMIT} 次恢复上限，请向用户说明情况或结束任务")
                self.recoveries += 1
            return self._run_store(args, preview=preview)
        return dict(refused=f"未知工具：{name}")

    def stop(self, reason):
        self.end = reason
        self.sim.close(steps=self.transfers)
        self.save()

    def step(self, announce, manual=None, preview=None):
        if self.end:
            raise ValueError("本回合已结束")
        index = len(self.history)
        self._last_discarded_reply = None

        if self.pending_prefetch is not None:
            pf = self.pending_prefetch
            self.pending_prefetch = None
            reply = pf["reply"]
            call = pf["call"]
            overlapped = True
        elif self.mode == "manual":
            reply = dict(calls=[manual], seconds=0.0)
            call = manual
            overlapped = False
        else:
            t_req = self.clock
            reply = self._next_reply(
                self.history, self.progress_summary(), preview=preview, turn_num=index + 1,
            )
            calls = reply["calls"]
            call = calls[0] if len(calls) == 1 else dict(name=None, arguments=None)
            overlapped = False
            # Non-paused clock: hold arm pose at 500 Hz during upper-layer wait!
            wait_s = float(reply.get("seconds", 0.0))
            if wait_s > 0:
                self.sim.step_hold(wait_s, name="wait_llm",
                                   grip_mode="close" if self.holding_pen else "keep")
            self.wait_windows.append(dict(
                submitted=round(t_req, 2),
                ready=round(self.clock, 2),
                consumed=round(self.clock, 2),
                seconds=wait_s,
                idle_s=round(wait_s, 2),
                overlapped=False,
                discarded=False,
                call=call,
            ))

        announce(index + 1, call, overlapped)
        if call["name"] == "ask" and (self.source or not self.interactive):
            raise ValueError("需要真实用户回答，不能自动代答")
        start_t = self.clock
        result = self.execute_tool(call["name"], call["arguments"], preview=preview)
        event = dict(**call, result=result)
        self.history.append(event)
        turn = dict(
            reply=reply, result=result, overlapped=overlapped,
            times=[round(start_t, 4), round(self.clock, 4)],
        )
        if self._last_discarded_reply is not None:
            turn["discarded_reply"] = self._last_discarded_reply
        self.record["turns"].append(turn)
        self.save()

        # In replay mode, check tool result consistency (allowing tiny floating-point rounding)
        if self.source:
            if index >= len(self.source["turns"]):
                self.stop("mismatch")
                raise ValueError("回放步数超出录制范围")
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


def delay_sweep_table(delays=(0, 1, 2, 4, 6, 8, 10, 12, 16, 20)):
    """Compute exact idle-wait vs decision-delay curves across 3 scheduling strategies (0 tokens).

    Uses real R1-7A measured durations from seed 903:
      look_box=3.60s, look_desk=1.90s, pick..carry=5.45s, turn..retreat=11.46s (total 22.41s/pen).
    Strategies for 3 pens:
      - serial:   4 blocking waits (initial look->pen1, pen1->pen2, pen2->pen3, pen3->finish)
                  Actually compare the 2 inter-pen transitions + initial + final (4 decisions total):
                  wait before pen 1 (1), between pen 1->2 (1), between pen 2->3 (1), before finish (1).
      - overlap:  inter-pen decisions (pen 1->2 and pen 2->3) run during the 11.46s carry->retreat window!
                  Idle wait per inter-pen transition = max(0, delay - 11.46).
      - per_step: Lab 3 fine-grained style (look_box, look_desk, store = 3 LLM calls/pen + finish = 10 calls),
                  every call blocks the arm!
    """
    overlap_window = 11.46
    rows = []
    for d in delays:
        # Inter-pen idle wait (2 transitions between the 3 pens) and total idle wait (all decisions)
        inter_serial = round(2 * d, 2)
        inter_overlap = round(2 * max(0.0, d - overlap_window), 2)
        total_serial = round(4 * d, 2)       # initial + 2 inter-pen + final finish
        total_overlap = round(2 * d + 2 * max(0.0, d - overlap_window), 2)
        total_per_step = round(10 * d, 2)    # 3 calls/pen * 3 + finish
        saved = round(total_serial - total_overlap, 2)
        rows.append(dict(
            delay_s=d,
            inter_serial_s=inter_serial,
            inter_overlap_s=inter_overlap,
            total_serial_s=total_serial,
            total_overlap_s=total_overlap,
            total_per_step_s=total_per_step,
            saved_s=saved,
        ))
    return rows
