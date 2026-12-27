"""Lab 4 monitoring and recovery tools. Neither the ground truth nor grader enters this loop."""
import base64
import io
import json

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from controller import verdict as raw_verdict
from exercises import OBLIQUE
from harness.gate import check as check_schema
from harness.tool import Tool
from recovery import cap_evidence, straighten as plan_realign
from registration import valid
from skill import CLOSE, SURVEY, move

LIMIT = 12
RECOVERY_LIMIT = 2
SLOT = 9
STATUSES = ("placed", "not_placed", "unknown")

SYSTEM = (
    "你指挥一台机械臂检查并整理 9 号位的蓝笔。根据用户的原话和已经返回的结果，每次只调用一个工具。"
    f"所有工具调用合计最多 {LIMIT} 次；检查未确认放好后的恢复操作（再次检查或请求重新对齐）最多 {RECOVERY_LIMIT} 次，"
    "重新对齐后紧跟的复查不另计次数。用户指令有歧义时可用 ask 提问。"
    "released 仅表示夹爪已松开并抬起，不代表笔已落底。每次动作之后，此前的检查记录随即过时，不能再作为重新对齐或汇报已放好的依据。"
    "unknown 表示当前无法确认现场状态，既不能当作放好，也不能当作没放好；无法恢复时请用 finish 汇报 unknown 并说明原因。"
    "不要并行调用。没有待执行的操作时及时用 finish 简短汇报，只报告有依据的结果。"
)

VISION_SYSTEM = (
    "你指挥一台机械臂检查 9 号位的蓝笔。根据用户的原话、已经返回的结果和附带的腕部相机照片，每次只调用一个工具。"
    f"所有工具调用合计最多 {LIMIT} 次。调用 check 后会附上一张正面与侧面并排的腕部照片，不会给出代码测算的笔帽高度。"
    "请直接根据两张照片判断 9 号位的蓝笔是否已经落到盒底（笔帽靠近盒沿、明显低于上方空间为放好；笔帽高出盒沿一截为卡住未放好），"
    "再用 finish 简短汇报结论。不要并行调用。"
)


def spec(name, description, **properties):
    return Tool(name, description, dict(type="object", properties=properties,
                                       required=list(properties)), None)


TOOLS = [
    spec("check",
         "从正面和侧面两个角度拍腕部照片，核对拍照时间与画面更新后测算 9 号位蓝笔笔帽的高度、偏离距离和偏角，"
         "返回 verdict（normal_height 高度正常、high 笔帽偏高、unknown 无法确认）和照片时间 frame。"),
    spec("realign",
         "按最近一次有效检查测得的笔帽高度和偏角，夹住笔杆略微上提并重新对齐空位方向，再松开抬起。"
         "须引用最近一次动作后 verdict 为 high 的检查照片时间 frame。返回 released 仅表示松爪并抬起。",
         frame=dict(type="number", description="最近一次有效检查返回的照片时间（秒）")),
    spec("ask", "向用户提问，等待回答。", question=dict(type="string", description="问题")),
    spec("finish", "结束任务，向用户报告结论。",
         status=dict(type="string", enum=list(STATUSES),
                     description="最终结论：已放好填 placed，确认未放好填 not_placed，无法确认填 unknown"),
         report=dict(type="string", description="向用户的简短汇报")),
]


def prompt(instruction, history, *, vision=False, check_image=None):
    system = VISION_SYSTEM if vision else SYSTEM
    content = json.dumps(dict(instruction=instruction, history=history), ensure_ascii=False)
    user_content = ([dict(type="text", text=content), dict(type="image_url", image_url=dict(url=check_image))]
                    if vision and check_image else content)
    messages = [dict(role="system", content=system), dict(role="user", content=user_content)]
    tools = [dict(type="function", function=dict(name=t.name, description=t.description,
                                                parameters=t.parameters)) for t in TOOLS]
    return messages, tools


def compose_wrist_pair(front_rgb, side_rgb, front_time, side_time):
    """Side-by-side wrist photos for multimodal VLM inspection."""
    left = Image.fromarray(front_rgb).resize((480, 270), Image.Resampling.LANCZOS)
    right = Image.fromarray(side_rgb).resize((480, 270), Image.Resampling.LANCZOS)
    bar, gap, pad = 34, 12, 10
    canvas = Image.new("RGB", (480 * 2 + gap + pad * 2, 270 + bar + pad * 2), (247, 246, 242))
    draw = ImageDraw.Draw(canvas)
    font = None
    for path in ("/System/Library/Fonts/PingFang.ttc", "/System/Library/Fonts/STHeiti Medium.ttc",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        try:
            font = ImageFont.truetype(path, 17)
            break
        except OSError:
            pass
    font = font or ImageFont.load_default()
    draw.text((pad + 4, pad + 6), f"正面腕部照片 · {front_time:.2f} s", fill=(31, 41, 51), font=font)
    draw.text((pad + 480 + gap + 4, pad + 6), f"侧面腕部照片 · {side_time:.2f} s", fill=(31, 41, 51), font=font)
    canvas.paste(left, (pad, pad + bar))
    canvas.paste(right, (pad + 480 + gap, pad + bar))
    return canvas


def encode_jpeg_data_url(image, quality=88):
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=quality)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def by_rule(instruction, history):
    """Fixed code monitoring policy: only handles the standard inspect-and-realign instruction."""
    if instruction not in ("看看 9 号位的蓝笔放好没有，没放好就重新放一下。", "检查 9 号孔的蓝笔，需要时扶正，再检查。"):
        raise ValueError("unsupported")
    if not history:
        return "check", {}
    last = history[-1]
    name, result = last["name"], last["result"]
    if "refused" in result:
        return "finish", dict(status="unknown", report="请求被门控拒绝，无法继续。")
    if name == "check":
        v = result.get("verdict")
        if v == "normal_height":
            return "finish", dict(status="placed", report="9 号位的蓝笔高度正常，已放好。")
        if v == "high" and not any(e["name"] == "realign" for e in history):
            return "realign", dict(frame=result["frame"])
        return "finish", dict(status="unknown", report="无法确认 9 号位蓝笔状态。")
    if name == "realign" and result.get("status") == "released":
        return "check", {}
    return "finish", dict(status="unknown", report="重新对齐过程异常，无法确认蓝笔状态。")


def by_nocheck(instruction, history):
    """Baseline script that trusts the initial release without any post-action check."""
    return "finish", dict(status="placed", report="夹爪已松开并抬起，9 号位的蓝笔已放好。")


class Tools:
    def __init__(self, prior, *, fault=None, vision=False, allow_unverified_finish=False):
        self.prior, self.fault, self.vision = prior, fault, vision
        self.allow_unverified_finish = allow_unverified_finish
        self.last_check = None
        self.checked_once = self.pending_recheck = self.timeout_triggered = False
        self.recoveries = 0
        self.frozen_frame = None
        self.realign_gaps, self.check_history, self.steps = [], [], []
        self.vision_image = self.vision_image_url = self.last_actual_result = None

    def _clear_vision(self):
        self.vision_image = self.vision_image_url = None

    def execute(self, name, args):
        self.last_actual_result = None
        if not isinstance(name, str) or not isinstance(args, dict):
            return dict(refused="每次请给出一个工具名和一组参数")
        reason = check_schema(TOOLS, name, args, None)
        if reason:
            return dict(refused=reason)
        if name == "finish" and args.get("status") not in STATUSES:
            return dict(refused="finish 的 status 必须为 placed、not_placed 或 unknown")
        if name == "ask":
            return dict(answer=input(args["question"] + " "))
        if name == "finish":
            if args["status"] == "placed" and not self.vision and not self.allow_unverified_finish:
                if self.last_check is None or self.last_check["verdict"] != "normal_height":
                    return dict(refused="缺少最近一次动作后的正常高度检查记录，不能汇报已放好")
            return dict(end="finish", status=args["status"], report=args["report"])

        if name == "check":
            if self.checked_once and not self.pending_recheck:
                if self.recoveries >= RECOVERY_LIMIT:
                    return dict(refused=f"已用完 {RECOVERY_LIMIT} 次恢复上限，请向用户说明情况或结束任务")
                self.recoveries += 1
            front = yield move("front", SURVEY, .023, 1.6, .5, True)
            side = yield move("side", OBLIQUE, .023, .8, .4, True)
            front_rgb, side_rgb = front.rgb, side.rgb
            front_t, side_t = front.time, side.time
            if self.fault == "frozen":
                if self.frozen_frame is None:
                    self.frozen_frame = (front.rgb.copy(), front.time)
                else:
                    front_rgb, front_t = self.frozen_frame
                side_rgb, side_t = self.frozen_frame
            self.checked_once, self.pending_recheck = True, False
            self._clear_vision()
            if not (valid(front, 0, True) and valid(side, front.time, True)):
                self.last_check = dict(frame=round(side.time, 2), verdict="unknown", cap=None)
                return dict(verdict="unknown", frame=round(side.time, 2), reason="腕部相机读数异常")
            if front_t < front.time - 0.05 or side_t < side.time - 0.05 or np.array_equal(front_rgb, side_rgb):
                stale = round(side_t, 2)
                self.last_check = dict(frame=stale, verdict="unknown", cap=None)
                self.check_history.append(dict(arm_times=[round(front.time, 2), round(side.time, 2)],
                                               photo_times=[round(front_t, 2), stale],
                                               verdict="unknown", frozen=True))
                return dict(verdict="unknown", frame=stale, arm_time=round(side.time, 2),
                            reason=f"相机画面卡住，拍照时间停在 {stale:.2f} 秒，未取得新画面")
            cap = cap_evidence((front, side), self.prior, SLOT)
            v_raw = raw_verdict(cap, self.prior.standing_mm)
            v = "high" if v_raw == "straighten" else v_raw
            frame_t = round(side.time, 2)
            self.last_check = dict(frame=frame_t, verdict=v, cap=cap)
            self.check_history.append(dict(arm_times=[round(front.time, 2), round(side.time, 2)],
                                           photo_times=[round(front_t, 2), frame_t],
                                           verdict=v, frozen=False))
            if self.vision:
                self.vision_image = compose_wrist_pair(front_rgb, side_rgb, front_t, side_t)
                self.vision_image_url = encode_jpeg_data_url(self.vision_image)
                return dict(frame=frame_t, views=["front", "side"],
                            note="已附上正面与侧面两张腕部照片，请直接看图判断")
            if cap is None:
                return dict(verdict="unknown", frame=frame_t, reason="照片中未能确认唯一蓝色笔帽")
            return dict(verdict=v, frame=frame_t, height_mm=round(cap["xyz"][2] * 1000, 1),
                        offset_mm=round(cap["distance_m"] * 1000, 1),
                        yaw_deg=round(float(np.degrees(cap["yaw"])), 1))

        # name == "realign"
        if not self.checked_once:
            return dict(refused="请先调用 check 检查笔帽位置")
        if self.last_check is None or abs(float(args["frame"]) - self.last_check["frame"]) > 1e-6:
            return dict(refused="检查记录已过时，请先重新检查")
        if self.last_check["verdict"] != "high" or not self.last_check["cap"]:
            return dict(refused=f"当前检查结论为 {self.last_check['verdict']}，不是笔帽偏高，不能执行重新对齐")
        if self.recoveries >= RECOVERY_LIMIT:
            return dict(refused=f"已用完 {RECOVERY_LIMIT} 次恢复上限，请向用户说明情况或结束任务")
        try:
            moves = plan_realign(self.prior, SLOT, self.last_check["cap"])
        except ValueError:
            return dict(status="unreachable", reason="重新对齐轨迹超出机械臂可达范围")
        self.recoveries += 1
        cap_used = self.last_check["cap"]
        self.last_check, self.pending_recheck = None, True
        self._clear_vision()
        self.realign_gaps = []
        last_t = cap_used["times"][-1]
        for motion in moves:
            obs = yield motion
            closed = motion.target[-1] == CLOSE
            if closed:
                self.realign_gaps.append(dict(name=motion.name, time=round(obs.time, 2),
                                              gap_mm=round(obs.gap * 1000, 2)))
            if not valid(obs, last_t, False) or (closed and not .013 <= obs.gap <= .017):
                return dict(status="uncertain", reason="重新对齐过程中夹爪开度异常，已中途停止")
            last_t = obs.time
        actual = dict(status="released")
        self.last_actual_result = actual
        if self.fault == "timeout" and not self.timeout_triggered:
            self.timeout_triggered = True
            return dict(status="timeout", reason="等待超过 15 秒未收到执行结果，动作可能已完成，请勿直接重发重新对齐")
        return actual
