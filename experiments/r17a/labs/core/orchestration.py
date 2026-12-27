"""One decision at a time. Neither the scene nor the scoring key enters this loop."""
import base64
import io
import json

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from harness.gate import check
from harness.tool import Tool
from registration import updated, valid
from sight import candidates, centers, optical, pixels
from skill import LOOK, move
from sorting import execute_transfer, observe_box, parse_order, request

LIMIT = 12
SYSTEM = (
    "你指挥一台机械臂整理马克笔。根据用户的原话和已经返回的结果，每次只调用一个工具。"
    f"所有工具调用合计最多 {LIMIT} 次。需要向用户了解情况时可用 ask。"
    "每次抓放都需要先拍笔盒，再拍桌面。拍笔盒会清除桌面编号，抓放后两处观测都要更新才能再次抓放。"
    "不要并行调用。没有待执行的操作时及时用 finish 简短汇报，只报告有依据的结果。"
)
VISION_NOTE = (
    " 拍笔盒后会附上一张标出空位编号的笔盒俯视图，"
    "可结合画面中相邻马克笔的颜色和色号选择空位。"
)


def spec(name, description, **properties):
    return Tool(name, description, dict(type="object", properties=properties,
                                       required=list(properties)), None)


TOOLS = [
    spec("look_box", "拍笔盒，返回确认的空位编号 empty 和未看清的位置 unknown。更新后要重新拍桌面才能抓放。"),
    spec("look_desk", "拍桌面，返回照片时间 frame 和这张照片中的候选编号、颜色。每张照片按画面从上到下重新编号。"),
    spec("store", "把一支笔放入空位。须先拍笔盒再拍桌面。动作后两处观测都失效。released 仅表示松爪并抬起。",
         slot=dict(type="integer", minimum=0, maximum=23, description="空位编号"),
         candidate=dict(type="integer", minimum=0, description="桌面候选编号"),
         frame=dict(type="number", description="该张桌面照片的时间（秒）")),
    spec("ask", "向用户提问，等待回答。", question=dict(type="string", description="问题")),
    spec("finish", "结束任务，向用户报告。",
         report=dict(type="string", description="简短答复"),
         missing=dict(type="integer", minimum=0, description="用户要求报告的空位缺口，未要求或没有缺口填 0")),
]


def prompt(instruction, history, *, vision=False, box_image=None):
    system = SYSTEM + VISION_NOTE if vision else SYSTEM
    content = json.dumps(dict(instruction=instruction, history=history), ensure_ascii=False)
    if vision and box_image:
        user_content = [
            dict(type="text", text=content),
            dict(type="image_url", image_url=dict(url=box_image)),
        ]
    else:
        user_content = content
    messages = [dict(role="system", content=system), dict(role="user", content=user_content)]
    tools = [dict(type="function", function=dict(name=t.name, description=t.description,
                                                parameters=t.parameters)) for t in TOOLS]
    return messages, tools


def annotate_box(obs, cal, empty_slots):
    """Crop the wrist box photo around the 24-slot grid and mark empty slots (Set-of-Mark)."""
    img = Image.fromarray(obs.rgb)
    xy = centers(cal)
    pts = np.c_[xy, np.full(len(xy), cal.standing_mm / 1000)]
    uv = pixels(pts, optical(obs, cal))
    draw = ImageDraw.Draw(img)
    font = None
    for path in ("/System/Library/Fonts/Helvetica.ttc",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        try:
            font = ImageFont.truetype(path, 22)
            break
        except OSError:
            pass
    font = font or ImageFont.load_default()
    for idx in empty_slots:
        u, v = float(uv[idx, 0]), float(uv[idx, 1])
        r = 18
        draw.ellipse((u - r, v - r, u + r, v + r), fill=(255, 255, 255), outline=(29, 59, 52), width=3)
        draw.text((u, v), str(idx), fill=(29, 59, 52), font=font, anchor="mm")
    pad = 48
    x0 = max(0, int(np.floor(uv[:, 0].min())) - pad)
    y0 = max(0, int(np.floor(uv[:, 1].min())) - pad)
    x1 = min(img.width, int(np.ceil(uv[:, 0].max())) + pad)
    y1 = min(img.height, int(np.ceil(uv[:, 1].max())) + pad)
    return img.crop((x0, y0, x1, y1))


def encode_jpeg_data_url(image, quality=90):
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=quality)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def by_code(instruction, history):
    """Use the existing colour template and the lowest confirmed free slot."""
    order = parse_order(instruction)
    count = sum(e["name"] == "store" for e in history)
    if count == len(order) or (history and "refused" in history[-1]["result"]):
        return "finish", dict(report=history[-1]["result"].get("status", "请求未获准"), missing=0)
    color = order[count]
    history = history[3*count:]
    if not history:
        return "look_box", {}
    box = history[0]["result"]
    if not box.get("empty"):
        return "finish", dict(report="未找到空位。", missing=0)
    if len(history) == 1:
        return "look_desk", {}
    if len(history) == 2:
        desk = history[1]["result"]
        matches = [p for p in desk.get("pens", []) if p["color"] == color]
        if len(matches) == 1:
            return "store", dict(slot=min(box["empty"]), candidate=matches[0]["candidate"],
                                 frame=desk["frame"])
        return "finish", dict(report="无法确定是哪支笔。", missing=0)
    return "finish", dict(report=history[-1]["result"].get("status", "请求未获准"), missing=0)


class Tools:
    def __init__(self, prior):
        self.prior = prior
        self.step = {}
        self.desk = None
        self.box_image = None
        self.box_image_url = None
        self.transfers = []

    def execute(self, name, args):
        if not isinstance(name, str) or not isinstance(args, dict):
            return dict(refused="每次请给出一个工具名和一组参数")
        reason = check(TOOLS, name, args, None)
        if reason:
            return dict(refused=reason)
        if name == "look_box":
            self.step = dict(held=False, calls=[], slot=None)
            self.desk = None
            self.box_image = None
            self.box_image_url = None
            first_obs = None
            gen = observe_box(self.step, self.prior, None)
            obs = None
            while True:
                try:
                    motion = gen.send(obs)
                except StopIteration:
                    break
                obs = yield motion
                if first_obs is None:
                    first_obs = obs
            slots = self.step["slots"]
            empty = [i for i, state in enumerate(slots) if state == "empty"]
            if first_obs is not None and self.step.get("registration", {}).get("reason") == "ok":
                cal = updated(self.prior, self.step["registration"])
                self.box_image = annotate_box(first_obs, cal, empty)
                self.box_image_url = encode_jpeg_data_url(self.box_image)
            return {key: [i for i, state in enumerate(slots) if state == key]
                    for key in ("empty", "unknown")}
        if name == "look_desk":
            self.desk = yield move("desk", LOOK, .023, 1.4, .5, True)
            self.step.pop("options", None)
            if not valid(self.desk, self.step.get("inventory_time", 0), True):
                return dict(refused="桌面照片无效")
            # A number belongs to this image alone. Use the same order for display and dispatch.
            options = sorted(candidates(self.desk, self.prior),
                             key=lambda p: sum(v for u, v in p["bands"]))
            for index, option in enumerate(options):
                option["index"] = index
            self.step.update(options=options, frame=self.desk.time)
            return dict(frame=round(self.desk.time, 2),
                        pens=[dict(candidate=p["index"], color=p["color"]) for p in options])
        if name == "ask":
            return dict(answer=input(args["question"] + " "))
        if name == "finish":
            return dict(end="finish")

        step = self.step
        if not step.get("registration") or not step.get("options"):
            return dict(refused="请先拍笔盒，再拍桌面")
        # Translate the displayed timestamp back to the exact sensor time only on a match.
        frame = self.desk.time if args["frame"] == round(self.desk.time, 2) else args["frame"]
        i = args["candidate"]
        # The caller selects the pen. As in lesson 2, the gate checks the observation,
        # not the user's intended colour. The independent grader checks the latter.
        step["color"] = step["options"][i]["color"] if i < len(step["options"]) else None
        cal = updated(self.prior, step["registration"]) if step["registration"]["reason"] == "ok" else None
        program = request(step, self.desk, cal, args["slot"], i, frame)
        if program is None:
            return dict(refused=step["calls"][-1]["reason"])
        yield from execute_transfer(program, step, None)
        self.transfers.append(step)
        self.step, self.desk, self.box_image, self.box_image_url = {}, None, None, None
        return dict(status=step["status"])
