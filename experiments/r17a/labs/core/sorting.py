"""Find one empty slot and check each store request before dispatch."""
import re

from guided import guarded
from harness.gate import check
from harness.tool import Tool, call
from registration import updated, valid
from measure import scan_box
from sight import candidates
from skill import LOOK, Motion, move

COLORS = {"蓝": "blue", "红": "red", "紫": "purple"}


def parse_order(text):
    """The offline decision maker supports two explicit command forms."""
    single = re.fullmatch(r"把([蓝红紫])笔收进笔盒[。]?", text)
    if single:
        return [COLORS[single[1]]]
    sequence = re.fullmatch(r"按([蓝红紫])、([蓝红紫])、([蓝红紫])的顺序连续收笔[。]?", text)
    if sequence and len(set(sequence.groups())) == 3:
        return [COLORS[c] for c in sequence.groups()]
    raise ValueError("指令超出当前中文模板范围")


def permitted(name, arguments, state):
    if not state or state.get("registration", {}).get("reason") != "ok":
        return "还没有可靠的笔盒定位"
    if state["slots"][arguments["slot"]] != "empty":
        return "没有空孔证据"
    if not state.get("options"):
        return "缺少桌面观测"
    if arguments["frame"] != state["frame"] or state["frame"] <= state["inventory_time"]:
        return "照片已失效"
    i = arguments["candidate"]
    if i >= len(state["options"]):
        return "这一帧没有该候选"
    item = state["options"][i]
    if item["frame"] != state["frame"] or not item["cap"]:
        return "无法确认本帧的笔和方向"
    if item["color"] != state["color"]:
        return "颜色与指令不符"
    if sum(p["color"] == item["color"] for p in state["options"]) != 1:
        return "同色候选不唯一"


def request(step, desk, cal, slot, candidate, frame):
    def dispatch(slot, candidate, frame):
        selected = step["options"][candidate]
        step.update(estimate=selected, slot=slot)
        return dict(program=guarded(desk, selected, cal, slot, step))

    fields = dict(slot=dict(type="integer", minimum=0, maximum=23, description="孔号"),
                  candidate=dict(type="integer", minimum=0, description="本帧候选"),
                  frame=dict(type="number", description="照片时间"))
    tool = Tool("store", "抓取本帧一支笔并放入已确认的空孔",
                dict(type="object", properties=fields, required=list(fields)), dispatch)
    args = dict(slot=slot, candidate=candidate, frame=frame)
    reason = check([tool], tool.name, args, step, [permitted])
    entry = dict(name=tool.name, arguments=args, accepted=reason is None, reason=reason)
    step["calls"].append(entry)
    if reason is None:
        return call([tool], tool.name, args)["program"]


def observe_box(step, prior, hold=None):
    if hold:
        target, duration = hold
        yield Motion("inventory", target, duration, 0., False)
    result = yield from scan_box("dense", prior, first_name="survey" if hold else "inventory")
    step.update(registration=result, slots=result["slots"], inventory_time=result["times"][-1])


def execute_transfer(program, step, plan_early=None):
    try:
        command = next(program)
        while True:
            reading = yield command
            if command.name == "carry" and plan_early:
                step["next"] = plan_early(reading.time)
            if command.name == "retreat":
                step["hold_target"] = command.target
            command = program.send(reading)
    except StopIteration as done:
        step.update(done.value)


def sort(prior):
    step = dict(color=None, held=False, calls=[], slot=None)
    # Challenge the gate once before the arm has seen the case.
    request(step, None, None, 0, 0, 0.)
    result = yield from scan_box("dense", prior)
    step.update(registration=result, slots=result["slots"], inventory_time=result["times"][-1])
    if result["reason"] != "ok" or "empty" not in step["slots"]:
        if result["reason"] == "ok" and step["slots"].count("unknown") == 1:
            # Challenge the gate with the one unresolved cell, never a scene label.
            request(step, None, None, step["slots"].index("unknown"), 0, 0.)
        step.update(status="no_opening")
        return [step]
    slot = step["slots"].index("empty")
    cal = updated(prior, result)
    desk = yield move("desk", LOOK, .023, 1.4, .5, True)
    if not valid(desk, step["inventory_time"], True):
        step.update(status="feedback_invalid")
        return [step]
    options = candidates(desk, cal)
    step.update(options=options, frame=desk.time)
    if len(options) == 1:
        step["color"] = options[0]["color"]
    matches = [p for p in options if p["color"] == step["color"]]
    step["matches"] = [p["index"] for p in matches]
    if len(matches) != 1:
        step.update(status="ambiguous" if matches else "unclear")
        return [step]
    candidate = matches[0]["index"]
    program = request(step, desk, cal, slot, candidate, desk.time)
    if program is None:
        step.update(status="denied")
        return [step]

    yield from execute_transfer(program, step)
    step["calls"][-1]["outcome"] = step["status"]
    return [step]
