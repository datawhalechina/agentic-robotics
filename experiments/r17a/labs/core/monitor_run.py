"""Simulation and recording runtime for Lab 4 (monitoring and recovery)."""
from dataclasses import asdict
import json
from pathlib import Path
from time import perf_counter, sleep

from exercises import OBLIQUE
from monitor import LIMIT, RECOVERY_LIMIT, SLOT, Tools, by_nocheck, by_rule, prompt
from parameters import load_config, setup
from recovery import straighten
from skill import move
from trials import motion_stream, scenario

HERE = Path(__file__).resolve().parents[2]
RECORDINGS = HERE / "recordings/lab4"
SEED = 903

MAIN_INSTRUCTION = "看看 9 号位的蓝笔放好没有，没放好就重新放一下。"
LOOK_ONLY_INSTRUCTION = "看看 9 号位的蓝笔放好没有，先别动手，告诉我结果就行。"

SCENES = {
    "high": dict(group="recheck", fault=None, label="笔卡在隔条上"),
    "normal": dict(group="seated", fault=None, label="笔已经落底"),
    "frozen": dict(group="recheck", fault="frozen", label="相机画面卡住"),
    "timeout": dict(group="recheck", fault="timeout", label="重新对齐超时没收到返回"),
}

RECORDED_KEYS = {
    ("high", MAIN_INSTRUCTION, False): "high",
    ("normal", MAIN_INSTRUCTION, False): "normal",
    ("frozen", MAIN_INSTRUCTION, False): "frozen",
    ("timeout", MAIN_INSTRUCTION, False): "timeout",
    ("high", LOOK_ONLY_INSTRUCTION, False): "look_only",
    ("high", LOOK_ONLY_INSTRUCTION, True): "vision",
}


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                    encoding="utf-8")


def build_scene(scene_name, seed=SEED):
    if scene_name not in SCENES:
        raise ValueError(f"未知场景 {scene_name}，可选：{'、'.join(SCENES)}")
    spec = SCENES[scene_name]
    config, ticket = scenario(seed, spec["group"])
    return config, ticket, setup(load_config()), spec["fault"]


def protocol(vision=False):
    messages, tools = prompt("", [], vision=vision)
    result = dict(seed=SEED, calibration=load_config(), limit=LIMIT,
                  recovery_limit=RECOVERY_LIMIT, system=messages[0]["content"], tools=tools)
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


class Episode:
    """One paused world for Lab 4. Only Tools receives sensor readings."""

    def __init__(self, folder, scene_name, instruction, mode, *, key=None, wait=True,
                 interactive=True, vision=False, seed=SEED):
        self.scene_name, self.instruction, self.mode = scene_name, instruction, mode
        self.wait, self.interactive, self.vision, self.seed = wait, interactive, vision, seed
        self.folder = folder
        self.source = recording(key, instruction, vision=vision) if mode == "replay" else None
        self.history, self.end = [], None
        self.record = dict(scene=scene_name, seed=seed, instruction=instruction, mode=mode,
                           turns=[], protocol=protocol(vision=vision))
        if mode == "live":
            import llm
            self.config = llm.load(vision=vision)
            self.record.update(model=self.config["model"], settings=self.config.get("settings", {}))
        elif self.source:
            self.record["model"] = self.source["model"]
        elif mode not in ("manual", "rule", "nocheck", "wait"):
            raise ValueError(mode)
        self.folder.mkdir(parents=True)
        config, ticket, prior, fault = build_scene(scene_name, seed=seed)
        self.prior, self.fault = prior, fault
        self.tools = Tools(prior, fault=fault, vision=vision, allow_unverified_finish=(mode == "nocheck"))
        self.stream = motion_stream(
            folder, seed, SCENES[scene_name]["group"], config, ticket, self.tools.steps,
            capture=True, cast_shadows=True, instruction=instruction,
            mode=mode, scene=scene_name, fault=fault, prior=asdict(prior),
        )
        self.motions, self.clock = 0, 0.0
        self.save()

    def save(self):
        self.record["end"] = self.end
        self.record["recoveries"] = self.tools.recoveries
        if self.tools.realign_gaps:
            self.record["realign_gaps"] = self.tools.realign_gaps
        if self.tools.check_history:
            self.record["checks"] = self.tools.check_history
        write(self.folder / "calls.json", self.record)

    def _run_generator(self, program):
        obs = None
        while True:
            try:
                motion = program.send(obs)
            except StopIteration as done:
                return done.value
            if not self.motions:
                next(self.stream)
            obs = self.stream.send(motion)
            self.clock = obs.time
            self.motions += 1

    def _append_turn(self, call, reply, result, start_m, start_t):
        event = dict(**call, result=result)
        self.history.append(event)
        turn = dict(reply=reply, result=result, motions=[start_m, self.motions],
                    times=[round(start_t, 6), round(self.clock, 6)])
        if self.tools.last_actual_result is not None and self.tools.last_actual_result != result:
            turn["actual_result"] = self.tools.last_actual_result
        self.record["turns"].append(turn)
        self.save()
        return event

    def run_wait_control(self):
        """Run check -> wait equal duration to straighten -> check -> finish."""
        if self.mode != "wait":
            raise ValueError("仅 wait 模式支持原地等待对照")

        def run_call(name, args, gen):
            m0, t0 = self.motions, self.clock
            res = self._run_generator(gen)
            call = dict(name=name, arguments=args)
            self._append_turn(call, dict(calls=[call], seconds=0.0), res, m0, t0)
            return res

        res1 = run_call("check", {}, self.tools.execute("check", {}))
        cap = self.tools.last_check["cap"] if self.tools.last_check else None
        if not cap or res1.get("verdict") != "high":
            self.stop("finish")
            return
        duration = round(sum(m.seconds + m.settle for m in straighten(self.prior, SLOT, cap)), 2)

        def _wait_gen():
            yield move("wait", OBLIQUE, .023, duration, 0.0)
            return dict(status="waited", seconds=duration)

        run_call("wait", dict(seconds=duration), _wait_gen())
        self.tools.last_check, self.tools.pending_recheck = None, True
        res3 = run_call("check", {}, self.tools.execute("check", {}))
        status = "placed" if res3.get("verdict") == "normal_height" else "not_placed"
        report = "等待后笔已落底。" if status == "placed" else "等待相同时间后，笔帽依然偏高，仍卡在隔条上。"
        args4 = dict(status=status, report=report)
        run_call("finish", args4, self.tools.execute("finish", args4))
        self.stop("finish")

    def decide(self, index, preview=None):
        if self.mode == "live":
            import llm
            img = self.tools.vision_image_url if self.vision else None
            messages, tools = prompt(self.instruction, self.history, vision=self.vision, check_image=img)
            if preview:
                preview(index + 1, llm.estimate_tokens(messages, tools), bool(img))
            return llm.chat(messages, tools, self.config)
        if self.mode == "rule":
            t0 = perf_counter()
            name, args = by_rule(self.instruction, self.history)
            return dict(calls=[dict(name=name, arguments=args)], seconds=perf_counter() - t0)
        if self.mode == "nocheck":
            name, args = by_nocheck(self.instruction, self.history)
            return dict(calls=[dict(name=name, arguments=args)], seconds=0.0)
        if index >= len(self.source["turns"]):
            raise ValueError("回放记录不完整")
        reply = self.source["turns"][index]["reply"]
        if self.wait:
            sleep(reply["seconds"])
        return reply

    def stop(self, reason):
        self.end = reason
        if self.motions:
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
        if self.vision and call["name"] == "check" and self.tools.vision_image is not None:
            self.tools.vision_image.save(self.folder / f"wrist_turn_{index + 1}.png")
        event = self._append_turn(call, reply, result, start_m, start_t)
        if self.source:
            expected = self.source["turns"][index]["result"]
            if result != expected:
                self.stop("mismatch")
                raise ValueError(f"第 {index + 1} 次反馈不同，停止回放。录制 {expected}，实际 {result}")
        # Unlike Lab 3, uncertain/timeout results return to the LLM so it can re-observe or stop.
        reason = result.get("end")
        if reason or index + 1 == LIMIT:
            if self.source and len(self.source["turns"]) != index + 1:
                self.stop("mismatch")
                raise ValueError("回放结束后还有未执行的记录")
            self.stop(reason or "budget")
        return event
