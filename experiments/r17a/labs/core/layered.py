"""Lab 6 layered-system tools, contracts, gatekeeper, prompts and local baselines.

Neither ground truth nor the independent grader enters this decision loop.
"""
import base64
import io
import json

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from harness.gate import check as check_schema
from harness.tool import Tool
from measure import scan_box
from registration import updated, valid
from sight import candidates
from skill import CLOSE, LOOK, OPEN, compact_turn, move, plan_place
from sorting import permitted as check_legacy_gate

LIMIT = 12
RECOVERY_LIMIT = 2
RECENT = 2
DEFAULT_LIMIT_S = 40.0
DEFAULT_VALIDITY_S = 1.0
HEARTBEAT_S = 0.25
SLOT_STALE_S = 30.0
CTRL_DT = 0.002  # 500 Hz control period

MAIN_INSTRUCTION = "把桌上的三支笔都收进笔盒，红笔留到最后收。"
COLORS = ("蓝笔", "红笔", "紫笔")
CN_TO_EN = {"蓝笔": "blue", "红笔": "red", "紫笔": "purple"}
EN_TO_CN = {v: k for k, v in CN_TO_EN.items()}
STATUSES = ("stored", "not_stored", "unknown")
STATUS_LABELS = {"stored": "已收好", "not_stored": "未收好", "unknown": "无法确认"}
STAGE_LABELS = {
    "inventory": "拍笔盒", "cross": "拍笔盒", "extra": "补拍笔盒", "desk": "拍桌面",
    "approach": "接近", "lower": "下降", "close": "闭合夹爪", "lift": "抬起",
    "carry": "搬运", "turn": "翻转", "align": "对准", "mouth": "对口",
    "guide": "导入", "square": "摆正", "above": "盒口上方", "insert": "下放",
    "release": "松爪", "retreat": "退爪",
}

STORE_CONTRACT = """名称  store
用途  由控制层完成给笔盒和桌面拍照、选空位和整段 500 Hz 抓放，把指定颜色的笔放进笔盒。
参数  pen：目标笔颜色，取值为“蓝笔”“红笔”或“紫笔”。
输入  控制层自己读取腕部相机照片以及 7 个关节和两指的读数（每 2 毫秒更新一次，不经过大模型）。
适用  笔盒固定在桌上，桌上至多三支平放且互不接触的红、蓝、紫马克笔，且笔盒有确认空位。
上限  单次调用最多执行 40 秒（执行上限），超时立即停下并报告 limit。
有效期 1.0 秒。上层在线时每 0.25 秒确认一次，超时未收到确认立即保持姿态并报告 expired。
结束  正常松爪抬起返回 released，或触发有效期到期、执行上限、夹持/跟踪保护、停止请求后停下。
返回  正常返回 status=released 及所用空位，中途停下返回停下原因、停在哪一段、已执行时间和当前夹爪开度。"""

SYSTEM = (
    "你指挥一台分层控制的机械臂按用户要求依次收纳桌上的马克笔。根据用户原话、进度摘要和最近几次调用返回，每次只调用一个工具。"
    f"所有工具调用合计最多 {LIMIT} 次；中途停下后的恢复操作（resume 或重抓同一支笔）合计最多 {RECOVERY_LIMIT} 次。"
    "本系统分决策层和控制层：你只需决定下一步收哪支笔以及停下后如何处理，找空位、拍桌面和 500 Hz 抓放全部由控制层在 store 内完成。"
    "released 只表示夹爪已松开并抬起。"
    "如果控制层中途停下（返回 expired、slip、tracking_stop 或 limit），这份返回既不能当作成功也不能当作失败，"
    "必须先调用 look 重新核对当前现场，再决定调用 resume（当停下原因为 expired 或 limit 且 look 确认笔仍在夹爪里时）、"
    "重新调用 store（当夹爪已空且桌上能看到该笔时），或调用 finish 汇报 unknown。"
    "在抬起后提前请求的模式下，最近一次调用列表里当前 store 可能标为 in_progress（执行中）："
    "你可以按它即将顺利完成先给出下一支要收的笔（直接调用 store 指定下一支颜色）；"
    "这个决定是否采用由 Harness 在当前动作结束后核对，若当前动作中断该决定会自动作废。"
    "不要并行调用。ask 仅用于用户指令本身存在歧义时；无法确认现场情况时直接调用 finish 汇报 unknown。"
    "全部目标笔都收好后，请调用 finish(status='stored', report=...) 简短汇报。"
)

VISION_SYSTEM = (
    "你指挥一台分层控制的机械臂按用户要求依次收纳桌上的马克笔。根据用户原话、进度摘要、附带的腕部相机照片和最近几次调用返回，每次只调用一个工具。"
    f"所有工具调用合计最多 {LIMIT} 次。调用 look 后会附上一张左右并排照片：左图是笔盒俯视图，右图是桌面照片。"
    "请直接看图识别桌上还有哪几种颜色的笔（红、蓝、紫），按用户要求的顺序调用 store(pen=...) 收笔。"
    "在抬起后提前请求的模式下，当前 store 标为 in_progress 表示机械臂正在顺利放笔，不要调用 resume，"
    "请直接结合照片与进度摘要调用 store(pen=...) 指定下一支要收的笔颜色（控制层在动手前会自己重拍桌面）。"
    "全部目标笔收好后调用 finish(status='stored', report=...) 简短汇报。不要并行调用。"
)


def spec(name, description, **properties):
    return Tool(name, description, dict(type="object", properties=properties,
                                       required=list(properties)), None)


TOOLS = [
    spec("look", "查看当前现场。夹爪空着时拍笔盒和桌面，返回确认的空位、桌上每支笔的颜色和照片时间；"
                 "夹爪持笔暂停时不移动机械臂，只核对夹爪开度、夹持状态与机械臂是否停稳。"),
    spec("store", "把指定颜色的一支笔收入笔盒。控制层在本次调用内自行拍笔盒、拍桌面、选空位并完成 500 Hz 抓放。"
                  "正常结束返回 released；中途停下返回停下原因、停在哪一段、已执行时间和夹爪开度。",
         pen=dict(type="string", enum=list(COLORS), description="要收的笔颜色：蓝笔、红笔或紫笔")),
    spec("resume", "接着做完被有效期到期或执行上限暂停的那一次 store。须先调用 look 确认笔仍在夹爪里且空位记录未过时。"),
    spec("ask", "用户指令存在歧义时向用户提问并等待回答。",
         question=dict(type="string", description="向用户提出的问题")),
    spec("finish", "结束任务，向用户报告结论。",
         status=dict(type="string", enum=list(STATUSES),
                     description="最终结论：三支都已收好填 stored，有笔未收好填 not_stored，无法确认填 unknown"),
         report=dict(type="string", description="向用户的简短汇报")),
]

VISION_TOOLS = [
    spec("look", "查看当前现场，返回照片时间并附带笔盒与桌面并排照片（不提供颜色文字清单，请直接看图辨认）。"),
    TOOLS[1],
    TOOLS[2],
    TOOLS[3],
    TOOLS[4],
]


def prompt(instruction, history, progress, *, recent=RECENT, vision=False, scene_image=None):
    """Build chat messages and tool schemas for one upper-layer LLM/VLM decision."""
    system = VISION_SYSTEM if vision else SYSTEM
    shown = history if recent is None else history[max(0, len(history) - recent):]
    payload = dict(
        instruction=instruction,
        progress=progress,
        recent_calls=shown,
        omitted_calls=len(history) - len(shown),
    )
    content = json.dumps(payload, ensure_ascii=False)
    user_content = (
        [dict(type="text", text=content), dict(type="image_url", image_url=dict(url=scene_image))]
        if vision and scene_image else content
    )
    tools_def = VISION_TOOLS if vision else TOOLS
    tools = [dict(type="function", function=dict(name=t.name, description=t.description,
                                                parameters=t.parameters)) for t in tools_def]
    return [dict(role="system", content=system), dict(role="user", content=user_content)], tools


def _load_font(size):
    for path in ("/System/Library/Fonts/PingFang.ttc", "/System/Library/Fonts/STHeiti Medium.ttc",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return ImageFont.load_default()


def compose_scene_pair(box_rgb, desk_rgb, box_time, desk_time):
    """Side-by-side box + desk wrist photos for VLM mode (no text color list)."""
    left = Image.fromarray(box_rgb).resize((560, 315), Image.Resampling.LANCZOS)
    right = Image.fromarray(desk_rgb).resize((560, 315), Image.Resampling.LANCZOS)
    font_bar = _load_font(16)
    bar, gap, pad = 34, 12, 10
    canvas = Image.new("RGB", (560 * 2 + gap + pad * 2, 315 + bar + pad * 2), (247, 246, 242))
    draw = ImageDraw.Draw(canvas)
    draw.text((pad + 4, pad + 6), f"笔盒照片（{box_time:.2f} s）", fill=(31, 41, 51), font=font_bar)
    draw.text((pad + 560 + gap + 4, pad + 6), f"桌面照片（{desk_time:.2f} s）", fill=(31, 41, 51), font=font_bar)
    canvas.paste(left, (pad, pad + bar))
    canvas.paste(right, (pad + 560 + gap, pad + bar))
    return canvas


def encode_jpeg_data_url(image, quality=88):
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=quality)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def stale_photo_gate_check(prev_frame, current_step):
    """Demonstrate Lab 2/3 gate rejecting a stale desktop photo timestamp on pen 2."""
    slot = current_step.get("slot")
    cand = current_step.get("candidate", 0)
    args = dict(slot=slot, candidate=cand, frame=prev_frame)
    reason = check_legacy_gate("store", args, current_step)
    return dict(
        prev_frame=round(float(prev_frame), 2),
        current_frame=round(float(current_step.get("frame", 0.0)), 2),
        slot=slot,
        candidate=cand,
        accepted=reason is None,
        reason=reason,
    )


def by_code(history, progress):
    """Fixed-code baseline (0 wait, 0 tokens): blue -> purple -> red sequentially."""
    order = ["蓝笔", "紫笔", "红笔"]
    stored = set(progress.get("stored", []))
    for pen in order:
        if pen not in stored:
            return "store", dict(pen=pen)
    return "finish", dict(status="stored", report="已按蓝、紫、红顺序将三支笔收进笔盒。")


def check_resume_gate(paused, looked_after_stop, now, *, recoveries, recovery_limit=RECOVERY_LIMIT):
    """Explicit layered gate for resume()."""
    if paused is None:
        return "当前没有被暂停的抓放任务，夹爪是空的"
    if paused["reason"] not in ("expired", "limit", "stopped"):
        return f"停下原因为 {paused['reason']}，不能直接续接，请先重新观测并视情况重抓"
    if not looked_after_stop:
        return "控制层中途停下后尚未重新核对现场，请先调用 look"
    if not paused.get("held_confirmed"):
        return "复核未确认笔仍在夹爪里，不能直接续接"
    age = now - paused["box_time"]
    if age > SLOT_STALE_S:
        return f"空位照片已过 {age:.1f} 秒，超过 {SLOT_STALE_S:.0f} 秒时效，不能直接续接"
    if recoveries >= recovery_limit:
        return f"已用完 {recovery_limit} 次恢复上限，请向用户说明情况或结束任务"
    return None


def check_store_gate(args, *, lower_busy, holding_pen, stored_pens, recoveries, recovery_limit=RECOVERY_LIMIT):
    """Explicit layered gate for store()."""
    if lower_busy:
        return "控制层正在执行动作，完成或停下前不受理新的 store"
    if holding_pen:
        return "夹爪里仍夹着笔，放好或确认空爪前不受理新的 store"
    pen = args.get("pen")
    if pen not in CN_TO_EN:
        return f"不支持的笔颜色：{pen}"
    if pen in stored_pens:
        return f"{pen}已经收进笔盒，不能重复抓取"
    return None
