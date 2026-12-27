"""Simulation and after-the-fact evaluation for the orchestration tasks."""
from dataclasses import asdict, replace
import json
from pathlib import Path
from time import perf_counter, sleep

from cases import prepare, Case
from orchestration import LIMIT, Tools, by_code, prompt
from parameters import load_config
from trials import motion_stream

HERE = Path(__file__).resolve().parents[2]
TASKS = {
    "keep": "红笔我还要用，其余的收起来。",
    "space": "空位要是放不下桌上所有的笔，就一支都别动，告诉我差几个。",
    "order": "先把紫笔放进 16 号位，再把蓝笔放进 8 号位。",
    "green": "请把桌上的绿笔收进笔盒。如果找不到，就告诉我。",
    "blue": "把蓝笔收进笔盒。",
}
VISION_TASKS = {
    "vision": "把蓝笔放进挨着 76 号浅蓝笔的空位，紫笔放进另一个空位。",
}
SEED = 1252


def scene():
    config, _, prior = prepare(Case(3, "plan", "choice", ""), SEED, load_config())
    # Fill one of the three vacancies with a spare dark marker. The displaced
    # pen has no home cell, but remains on the desk as a free body.
    (slot, *pose), *others = config.loose
    pens = list(config.pens)
    pens.append(pens[slot])
    pens[slot] = next(p for p in pens if p[0] == "120")
    return replace(config, pens=tuple(pens), loose=(*others, (24, *pose))), prior


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)+"\n",
                    encoding="utf-8")


def protocol(vision=False):
    messages, tools = prompt("", [], vision=vision)
    result = dict(seed=SEED, calibration=load_config(), limit=LIMIT,
                  system=messages[0]["content"], tools=tools)
    if vision:
        result["vision"] = True
    return result


def recording(task, instruction, vision=False):
    base = HERE / "recordings"
    data = json.loads((base/f"{task}.json").read_text())
    expected = data.get("protocol") if vision else json.loads((base/"protocol.json").read_text())
    if expected != protocol(vision=vision):
        raise ValueError("场景、标定或工具定义与录制时不同")
    if data["instruction"] != instruction or not data["turns"]:
        raise ValueError("指令不符或回放为空")
    return data


class Episode:
    """One paused world. Only Tools receives the sensor readings."""
    def __init__(self, folder, instruction, mode, task=None, wait=True, interactive=True, vision=False):
        self.mode, self.wait, self.interactive, self.vision = mode, wait, interactive, vision
        self.instruction = instruction
        self.source = recording(task, instruction, vision=vision) if mode == "replay" else None
        self.folder = folder
        self.history = []
        self.end = None
        self.record = dict(instruction=instruction, mode=mode, turns=[], protocol=protocol(vision=vision))
        if mode == "live":
            import llm
            self.config = llm.load(vision=vision)
            self.record.update(model=self.config["model"], settings=self.config.get("settings", {}))
        elif self.source:
            self.record["model"] = self.source["model"]
        elif mode not in ("manual", "code"):
            raise ValueError(mode)
        self.folder.mkdir(parents=True)
        config, prior = scene()
        self.tools = Tools(prior)
        self.stream = motion_stream(folder, SEED, "plan", config, {}, self.tools.transfers,
                                    capture=True, cast_shadows=False, instruction=instruction,
                                    mode=mode, prior=asdict(prior))
        self.motions, self.clock = 0, 0.
        self.save()

    def save(self):
        self.record["end"] = self.end
        write(self.folder/"calls.json", self.record)

    def decide(self, index, preview=None):
        if self.mode == "live":
            import llm
            box_image = self.tools.box_image_url if self.vision else None
            messages, tools = prompt(self.instruction, self.history, vision=self.vision, box_image=box_image)
            if preview:
                preview(index+1, llm.estimate_tokens(messages, tools), bool(box_image))
            return llm.chat(messages, tools, self.config)
        if self.mode == "code":
            start = perf_counter()
            name, args = by_code(self.instruction, self.history)
            return dict(calls=[dict(name=name, arguments=args)], seconds=perf_counter()-start)
        if index >= len(self.source["turns"]):
            raise ValueError("回放记录不完整")
        reply = self.source["turns"][index]["reply"]
        if self.wait:
            sleep(reply["seconds"])
        return reply

    def execute(self, name, args):
        program = self.tools.execute(name, args)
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
            reply = dict(calls=[manual], seconds=0.)
        else:
            try:
                reply = self.decide(index, preview=preview)
            except ValueError:
                if self.mode != "code":
                    raise
                self.stop("unsupported")
                return
        calls = reply["calls"]
        call = calls[0] if len(calls) == 1 else dict(name=None, arguments=None)
        announce(index+1, call)
        if call["name"] == "ask" and (self.source or not self.interactive):
            raise ValueError("需要真实用户回答，不能自动代答")
        start, t = self.motions, self.clock
        result = self.execute(call["name"], call["arguments"])
        if self.vision and call["name"] == "look_box" and self.tools.box_image is not None:
            out_img = self.folder / f"box_turn_{index+1}.png"
            self.tools.box_image.save(out_img)
        event = dict(**call, result=result)
        self.history.append(event)
        turn = dict(reply=reply, result=result, motions=[start, self.motions],
                    times=[round(t, 6), round(self.clock, 6)])
        if call["name"] == "look_desk" and "pens" in result:
            turn["bands"] = [p["bands"] for p in self.tools.step["options"]]
        self.record["turns"].append(turn)
        self.save()
        if self.source:
            expected = self.source["turns"][index]["result"]
            if result != expected:
                self.stop("mismatch")
                raise ValueError(f"第 {index+1} 次反馈不同，停止回放。录制 {expected}，实际 {result}")
        reason = result.get("end")
        if result.get("status", "released") != "released":
            reason = "tool_failed"
        if reason or index+1 == LIMIT:
            if self.source and len(self.source["turns"]) != index+1:
                self.stop("mismatch")
                raise ValueError("回放结束后还有未执行的记录")
            self.stop(reason or "budget")
        return event
