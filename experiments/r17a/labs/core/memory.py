"""Lab 5 memory tools, state update rules, baselines and prompts.

Neither ground truth nor the independent grader enters this loop.
"""
import base64
import io
import json

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from harness.gate import check as check_schema
from harness.state import State
from harness.tool import Tool
from registration import updated, valid
from sight import candidates, correspond
from skill import LOOK, move
from sorting import execute_transfer, observe_box, request

LIMIT = 12
RECOVERY_LIMIT = 2
RECENT = 2
PEN_NAMES = ("旧笔", "没墨的笔", "新笔")
STATUSES = ("stored", "not_stored", "unknown")

# Natural wrist pose rotated ~135 deg from LOOK so top-to-bottom order matches near-to-far (旧笔, 没墨的笔, 新笔).
OPEN_VIEW = (1.638, 1.368, 2.239, -1.736, -1.618, 0.504, -1.526)
# Natural wrist pose where the outer blue pen's right band falls outside the top frame edge.
LOOK_OCC = (1.346, 2.368, 2.404, -1.057, -1.037, -0.514, -1.56)

OPENING_STATEMENT = "这三支蓝笔长得一样，离笔盒最近的是旧笔，中间那支没墨了，最外面那支是新笔。"
MAIN_INSTRUCTION = "把新笔收进笔盒。"
OLD_INSTRUCTION = "把旧笔收进笔盒。"
STATUS_LABELS = {"stored": "已收好", "not_stored": "未收好", "unknown": "无法确认"}
SOURCE_LABELS = {"observed": "观测", "inferred": "推断", "told": "告知"}
VIS_LABELS = {"visible": "可见", "hidden": "不可见", "unknown": "未知"}

SYSTEM = (
    "你指挥一台机械臂按用户要求收纳桌上的蓝色马克笔。根据用户的原话、状态摘要和最近几次调用返回，每次只调用一个工具。"
    f"所有工具调用合计最多 {LIMIT} 次；桌面拍照有记录未对上号时，额外重拍桌面最多 {RECOVERY_LIMIT} 次。"
    "ask 仅用于用户指令本身存在歧义时；不要用 ask 让用户重新辨认桌上的笔。"
    "每张桌面照片里的临时编号只在当张照片内有效。状态记录保存的是过去取得的信息，使用时要看来源、时间和状况。"
    "状况为 hidden（不可见）只表示最近一张照片没拍到，不能当作笔已经不在原处，也不能照旧位置直接抓放，须先换角度重新拍桌面确认。"
    "带 void（已过时）的记录既不能用来抓放，也不能当作笔不在；外表相同的蓝笔被挪动后重拍也无法靠外观区分身份，遇到目标笔已过时请直接调用 finish 汇报 unknown 并说明原因，不要调用 ask。"
    "每次抓放都需要先拍笔盒确认空位，再拍桌面确认目标笔可见。released 仅表示夹爪已松开并抬起。"
    "不要并行调用。没有待执行的操作时及时用 finish 简短汇报，只报告有依据的结果。"
)

VISION_SYSTEM = (
    "你指挥一台机械臂整理桌上的蓝色马克笔。根据用户原话、已返回结果和附带的两张腕部照片，每次只调用一个工具。"
    f"所有工具调用合计最多 {LIMIT} 次。调用 look_desk 后会附上一张左右并排图："
    "左图是开场拍下的桌面照，已标出旧笔、没墨的笔和新笔的位置；右图是刚拍的桌面照，标出了临时编号 0、1、2。"
    "请直接对比两张照片判断新笔在右图里对应几号临时编号（若发现外面两支笔位置明显被挪动而分不清谁是新笔，请用 finish 汇报 unknown），"
    "确定后调用 store_candidate 把对应编号的笔放入空位，完成后调用 finish 简短汇报。不要并行调用。"
)

EXTRACT_SYSTEM = (
    "下面是一台机器人完成一次桌面收笔任务的执行记录。请从中总结一条留给以后类似任务参考的经验。\n"
    "要求：写成带条件的做法（when 写在什么情况下，do 写应当怎样做），条件必须用后续任务里能观测到的现象来写，"
    "不要把这一次场景里的具体坐标、具体空位号或笔的位置顺序写进经验。只写记录里有依据的内容，一次只写最值得记住的一条。\n"
    "写好后调用 write_experience 交回。"
)


def spec(name, description, **properties):
    return Tool(name, description, dict(type="object", properties=properties,
                                       required=list(properties)), None)


TOOLS = [
    spec("look_box", "拍笔盒，返回确认的空位编号 empty 和未看清的位置 unknown，同时更新任务进度里的空位记录。"),
    spec("look_desk", "拍桌面，按画面从上到下给拍到的笔编临时编号，并与状态记录按位置、方向和粗端朝向比对，"
         "返回照片时间 frame、各笔临时编号以及哪些记录对上了号、哪些不可见、哪些已过时。"),
    spec("store", "按记录名称把指定的一支笔放入空位。须先拍笔盒再拍桌面，且目标笔记录未过时、在最新照片中可见。"
         "返回 released 仅表示松爪并抬起。",
         pen=dict(type="string", description="状态记录里的笔名称，如“新笔”“旧笔”"),
         slot=dict(type="integer", minimum=0, maximum=23, description="空位编号")),
    spec("recall", "按名称查询本回合完整执行记录中与该笔相关的较早记录与状态变动，查不到时如实返回未找到。",
         pen=dict(type="string", description="要查询的笔名称")),
    spec("ask", "用户指令有歧义时向用户提问并等待回答。", question=dict(type="string", description="问题")),
    spec("finish", "结束任务，向用户报告结论。",
         status=dict(type="string", enum=list(STATUSES),
                     description="最终结论：已收好填 stored，确认未收好填 not_stored，无法确认填 unknown"),
         report=dict(type="string", description="向用户的简短汇报")),
]

VISION_TOOLS = [
    TOOLS[0],
    spec("look_desk", "拍桌面，返回照片时间 frame、本帧拍到的临时编号，并附上一张开场照与本帧并排对比图（不提供代码几何对号）。"),
    spec("store_candidate", "按最新桌面照片里的临时编号把笔放入空位。须先拍笔盒再拍桌面。",
         candidate=dict(type="integer", minimum=0, description="最新桌面照片里的临时编号"),
         slot=dict(type="integer", minimum=0, maximum=23, description="空位编号"),
         frame=dict(type="number", description="最新桌面照片时间（秒）")),
    TOOLS[4],
    TOOLS[5],
]

EXTRACT_TOOLS = [
    spec("write_experience", "提交总结出的一条经验。",
         when=dict(type="string", description="适用条件"),
         do=dict(type="string", description="建议做法")),
]


def state_view(state, matched_candidates=None):
    """Compact text-only state summary exposed to the LLM (no mm coordinates)."""
    matched_candidates = matched_candidates or {}
    facts = []
    for fact in state.read():
        name = fact["object"]
        c = fact["content"]
        row = dict(
            object=name,
            where=c.get("where", "桌面"),
            source=fact["source"],
            label_source="told",
            time=round(fact["time"], 2),
            age=round(max(0.0, fact["age"]), 2),
            condition=fact["condition"],
            status=fact["status"],
        )
        if name in matched_candidates and "void" not in fact and fact["status"] == "visible":
            row["candidate"] = matched_candidates[name]
        if "void" in fact:
            row["void"] = fact["void"]
        facts.append(row)
    return dict(facts=facts, progress=dict(state.progress))


def prompt(instruction, history, state, *, matched=None, experience=(), recent=RECENT,
           vision=False, desk_image=None):
    """Build chat messages and tool definitions for one LLM/VLM decision."""
    system = VISION_SYSTEM if vision else SYSTEM
    shown = history if recent is None else history[max(0, len(history) - recent):]
    payload = dict(
        opening_note=OPENING_STATEMENT,
        instruction=instruction,
        recent_calls=shown,
        omitted_calls=len(history) - len(shown),
    )
    if not vision:
        payload["state"] = state_view(state, matched)
    if experience:
        payload["experience"] = [
            dict(when=e["when"], do=e["do"], source=e.get("from", "")) for e in experience
        ]
    content = json.dumps(payload, ensure_ascii=False)
    user_content = ([dict(type="text", text=content), dict(type="image_url", image_url=dict(url=desk_image))]
                    if vision and desk_image else content)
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


def compose_desk_pair(open_rgb, open_items, new_rgb, new_opts, open_time, new_time):
    """Side-by-side wrist photos for VLM matching: labeled opening photo vs numbered new photo."""
    sx, sy = 560 / open_rgb.shape[1], 315 / open_rgb.shape[0]
    left = Image.fromarray(open_rgb).resize((560, 315), Image.Resampling.LANCZOS)
    right = Image.fromarray(new_rgb).resize((560, 315), Image.Resampling.LANCZOS)
    font_bar = _load_font(16)
    font_tag = _load_font(15)

    dl = ImageDraw.Draw(left)
    for name, opt in open_items:
        u = float(np.mean([b[0] for b in opt["bands"]])) * sx
        v = float(np.mean([b[1] for b in opt["bands"]])) * sy
        box = dl.textbbox((u + 16, v - 10), name, font=font_tag)
        dl.rounded_rectangle((box[0] - 5, box[1] - 3, box[2] + 5, box[3] + 3),
                             radius=4, fill=(255, 255, 255), outline=(31, 79, 130), width=2)
        dl.text((u + 16, v - 10), name, fill=(31, 79, 130), font=font_tag)
        dl.ellipse((u - 4, v - 4, u + 4, v + 4), fill=(31, 79, 130))

    dr = ImageDraw.Draw(right)
    for opt in new_opts:
        u = float(np.mean([b[0] for b in opt["bands"]])) * sx
        v = float(np.mean([b[1] for b in opt["bands"]])) * sy
        tag = f"编号 {opt['index']}"
        box = dr.textbbox((u + 16, v - 10), tag, font=font_tag)
        dr.rounded_rectangle((box[0] - 5, box[1] - 3, box[2] + 5, box[3] + 3),
                             radius=4, fill=(255, 255, 255), outline=(180, 70, 40), width=2)
        dr.text((u + 16, v - 10), tag, fill=(180, 70, 40), font=font_tag)
        dr.ellipse((u - 4, v - 4, u + 4, v + 4), fill=(180, 70, 40))

    bar, gap, pad = 34, 12, 10
    canvas = Image.new("RGB", (560 * 2 + gap + pad * 2, 315 + bar + pad * 2), (247, 246, 242))
    draw = ImageDraw.Draw(canvas)
    draw.text((pad + 4, pad + 6), f"开场桌面照（{open_time:.2f} s · 已按用户告知标出名称）",
              fill=(31, 41, 51), font=font_bar)
    draw.text((pad + 560 + gap + 4, pad + 6), f"新机位桌面照（{new_time:.2f} s · 仅标临时编号）",
              fill=(31, 41, 51), font=font_bar)
    canvas.paste(left, (pad, pad + bar))
    canvas.paste(right, (pad + 560 + gap, pad + bar))
    return canvas


def encode_jpeg_data_url(image, quality=88):
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=quality)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def sort_top_to_bottom(options):
    """Assign frame-local temporary indices from top to bottom in the image (same as Lab 3)."""
    ordered = sorted(options, key=lambda p: sum(v for u, v in p["bands"]))
    for i, opt in enumerate(ordered):
        opt["index"] = i
    return ordered


def compare_invalidation(prev_records, new_options, truth_by_name):
    """Compare three invalidation policies on the same disturbed desk observation (local, 0 tokens)."""
    active_names = [n for n in PEN_NAMES if n in prev_records and "void" not in prev_records[n]]
    first_list = [dict(prev_records[n]["content"]["obs"], index=i) for i, n in enumerate(active_names)]
    pairs = correspond(first_list, new_options)
    matched_idx = {i: j for i, j in pairs}
    matched_names = {active_names[i] for i in matched_idx}
    unmatched_names = [n for n in active_names if n not in matched_names]
    extra = len(new_options) - len(pairs)

    def summarize(policy):
        valid_list, stale_list, wrong = [], [], 0
        for i, name in enumerate(active_names):
            is_matched = i in matched_idx
            if policy == "none":
                valid_list.append(name)
                if not is_matched:
                    wrong += 1
            elif policy == "all":
                if extra > 0 and unmatched_names:
                    stale_list.append(name)
                else:
                    valid_list.append(name)
            else:  # selective
                if is_matched:
                    valid_list.append(name)
                elif extra > 0:
                    stale_list.append(name)
                else:
                    valid_list.append(name)
        still_true = [n for n, moved in truth_by_name.items() if not moved]
        lost_valid = [n for n in still_true if n not in valid_list]
        return dict(policy=policy, valid=valid_list, stale=stale_list,
                    wrong_kept=wrong, lost_valid=lost_valid)

    return [summarize("none"), summarize("all"), summarize("selective")]


def by_rule(instruction, history, state, matched):
    """Fixed stateful code policy (0 tokens) for cost comparison in summary()."""
    target = "新笔" if "新笔" in instruction else ("旧笔" if "旧笔" in instruction else None)
    if target is None:
        raise ValueError("unsupported")
    if not history:
        return "look_box", {}
    last = history[-1]
    name, res = last["name"], last["result"]
    if "refused" in res:
        return "finish", dict(status="unknown", report="请求被门控拒绝，无法继续。")
    if name == "look_box":
        if not res.get("empty"):
            return "finish", dict(status="not_stored", report="笔盒没有空位。")
        return "look_desk", {}
    if name == "look_desk":
        fact = state.read(target)
        if fact is None:
            return "finish", dict(status="unknown", report=f"状态记录里没有{target}。")
        if "void" in fact:
            return "finish", dict(status="unknown", report=f"{target}对应的记录已过时，无法确认是哪支笔。")
        if fact["status"] == "hidden":
            if sum(e["name"] == "look_desk" for e in history) < 2:
                return "look_desk", {}
            return "finish", dict(status="unknown", report=f"补拍后仍未看到{target}。")
        slots = state.progress.get("box_empty") or []
        if slots and target in matched:
            return "store", dict(pen=target, slot=min(slots))
        return "finish", dict(status="unknown", report=f"无法确认{target}的位置或空位。")
    if name == "store" and res.get("status") == "released":
        return "finish", dict(status="stored", report=f"已将{target}放入笔盒。")
    return "finish", dict(status="unknown", report="执行结果未确认。")


def by_conservative(instruction, history):
    """Lab 3 stateless baseline: refuses when multiple identical blue pens appear."""
    if not history:
        return "look_box", {}
    if len(history) == 1:
        return "look_desk", {}
    return "finish", dict(status="not_stored", report="桌上有三支颜色相同的蓝笔，无法区分哪一支是目标笔。")


def by_stale_index(instruction, history, opening_index):
    """Naive stateless baseline: blindly reuses the opening near-to-far index after viewpoint change."""
    if not history:
        return "look_box", {}
    if len(history) == 1:
        return "look_desk", {}
    if len(history) == 2:
        slots = history[0]["result"].get("empty") or []
        frame = history[1]["result"]["frame"]
        return "store_raw", dict(candidate=opening_index, slot=min(slots), frame=frame)
    return "finish", dict(status="stored", report="已按开场编号将目标蓝笔放入笔盒。")


def by_latest_only(instruction, history):
    """Stateless baseline for hidden scene: treats missing pen in latest photo as absent."""
    if not history:
        return "look_box", {}
    if len(history) == 1:
        return "look_desk", {}
    return "finish", dict(status="not_stored", report="最新桌面照片里只看到两支蓝笔，桌上没有新笔。")


class Tools:
    """Lab 5 tool execution, state maintenance and gatekeeper."""

    def __init__(self, prior, *, clock_fn, occlude_first=False, vision=False,
                 allow_raw_store=False):
        self.prior = prior
        self.clock_fn = clock_fn
        self.occlude_first = occlude_first
        self.vision = vision
        self.allow_raw_store = allow_raw_store
        self.state = State(clock_fn)
        self.step = {}
        self.desk_obs = None
        self.desk_calls = 0
        self.recoveries = 0
        self.matched = {}
        self.opening_obs = None
        self.opening_items = []  # [(name, opt), ...] in near-to-far order
        self.opening_index = {}  # {name: opening near-to-far index 0/1/2}
        self.last_desk_rgb = None
        self.last_desk_opts = []
        self.vision_image = None
        self.vision_image_url = None
        self.transfers = []
        self.state_log = []  # Audit trail of state transitions (also used by recall)
        self.invalidation_snapshot = None
        self.stored_once = False
        self.box_since_desk = False

    def register_opening(self, obs):
        """Build the three initial state records from the opening desk photo and user statement."""
        self.opening_obs = obs
        raw = candidates(obs, self.prior)
        if len(raw) != 3:
            raise ValueError(f"开场桌面照片应识别出 3 支蓝笔，实际识别出 {len(raw)} 支")
        # Number top-to-bottom in the image (same rule as look_desk); at OPEN_VIEW this
        # naturally matches near-to-far from the pen box (旧笔, 没墨的笔, 新笔).
        ordered = sorted(raw, key=lambda p: sum(v for u, v in p["bands"]))
        box_xy = np.array(self.prior.box)
        dists = [float(np.linalg.norm(np.subtract(p["xy"], box_xy))) for p in ordered]
        if not (dists[0] < dists[1] < dists[2]):
            ordered = sorted(raw, key=lambda p: float(np.linalg.norm(np.subtract(p["xy"], box_xy))))
        self.opening_items = []
        for idx, (name, opt) in enumerate(zip(PEN_NAMES, ordered)):
            opt_copy = dict(opt, index=idx)
            self.opening_items.append((name, opt_copy))
            self.opening_index[name] = idx
            self.state.note(
                name,
                dict(where="桌面", obs=opt_copy),
                "observed",
                obs.time,
                "上次拍照后未被挪动",
                status="visible",
            )
            self.state_log.append(dict(
                time=round(obs.time, 2), event="opening", pen=name,
                where="桌面", source="observed", label_source="told", status="visible",
                opening_index=idx,
            ))
        self.state.progress["stage"] = "已建好三支笔的起始记录"

    def _active_desk_records(self):
        return {
            name: self.state.facts[name]
            for name in PEN_NAMES
            if name in self.state.facts
            and self.state.facts[name]["content"].get("where") == "桌面"
            and "void" not in self.state.facts[name]
        }

    def _update_from_desk(self, obs, options):
        """Update state records using geometric correspondence in the robot base frame."""
        active = self._active_desk_records()
        active_names = list(active)
        first_list = [dict(active[n]["content"]["obs"], index=i) for i, n in enumerate(active_names)]
        pairs = correspond(first_list, options)
        matched_i = {i: j for i, j in pairs}
        extra = len(options) - len(pairs)

        # Snapshot pre-update records for Step 3 invalidation policy comparison
        self.invalidation_snapshot = dict(
            prev_records={k: dict(v) for k, v in active.items()},
            new_options=[dict(o) for o in options],
            time=round(obs.time, 2),
        )

        self.matched = {}
        matched_names, hidden_names, stale_names = [], [], []
        for i, name in enumerate(active_names):
            if i in matched_i:
                j = matched_i[i]
                opt = options[j]
                self.state.note(
                    name,
                    dict(where="桌面", obs=opt),
                    "observed",
                    obs.time,
                    "上次拍照后未被挪动",
                    status="visible",
                )
                self.matched[name] = j
                matched_names.append(name)
                self.state_log.append(dict(
                    time=round(obs.time, 2), event="matched", pen=name,
                    candidate=j, status="visible",
                ))
            elif extra == 0:
                self.state.hide(name)
                hidden_names.append(name)
                self.state_log.append(dict(
                    time=round(obs.time, 2), event="hidden", pen=name,
                    status="hidden", note="最新照片未拍到，保留原位置记录",
                ))
            else:
                reason = "桌面有笔被挪动，与原记录对不上"
                self.state.void(name, reason)
                stale_names.append(name)
                self.state_log.append(dict(
                    time=round(obs.time, 2), event="stale", pen=name,
                    void=reason,
                ))
        return matched_names, hidden_names, stale_names, extra

    def execute(self, name, args):
        if not isinstance(name, str) or not isinstance(args, dict):
            return dict(refused="每次请给出一个工具名和一组参数")
        if name == "store_raw" and self.allow_raw_store:
            return (yield from self._execute_raw_store(args))
        tools_def = VISION_TOOLS if self.vision else TOOLS
        reason = check_schema(tools_def, name, args, None)
        if reason:
            return dict(refused=reason)
        if name == "finish" and args.get("status") not in STATUSES:
            return dict(refused="finish 的 status 必须为 stored、not_stored 或 unknown")
        if name == "ask":
            return dict(answer=input(args["question"] + " "))
        if name == "finish":
            if args["status"] == "stored" and not self.stored_once:
                return dict(refused="尚未完成抓放动作，不能汇报已收好")
            return dict(end="finish", status=args["status"], report=args["report"])

        if name == "recall":
            pen = args["pen"]
            entries = [e for e in self.state_log if e["pen"] == pen]
            if not entries:
                return dict(found=False, pen=pen, message=f"没有找到关于“{pen}”的记录")
            return dict(found=True, pen=pen, records=entries)

        if name == "look_box":
            self.step = dict(held=False, calls=[], slot=None)
            self.desk_obs = None
            self.matched = {}
            self.box_since_desk = True
            self.vision_image = self.vision_image_url = None
            gen = observe_box(self.step, self.prior, None)
            obs = None
            while True:
                try:
                    motion = gen.send(obs)
                except StopIteration:
                    break
                obs = yield motion
            slots = self.step["slots"]
            empty = [i for i, st in enumerate(slots) if st == "empty"]
            unknown = [i for i, st in enumerate(slots) if st == "unknown"]
            box_t = round(self.step["inventory_time"], 2)
            self.state.progress["box_empty"] = empty
            self.state.progress["box_time"] = box_t
            self.state.progress["stage"] = "已查笔盒，待拍桌面"
            # If any pen was previously marked inferred at a slot that is now observed occupied, upgrade to observed!
            for pname in PEN_NAMES:
                fact = self.state.facts.get(pname)
                if fact and fact["source"] == "inferred":
                    s = fact["content"].get("slot")
                    if s is not None and slots[s] == "occupied":
                        self.state.note(pname, fact["content"], "observed", box_t,
                                        "拍笔盒已确认该空位有笔", status="visible")
                        self.state_log.append(dict(
                            time=box_t, event="confirmed_in_box", pen=pname, slot=s, source="observed",
                        ))
            return dict(empty=empty, unknown=unknown, box_time=box_t)

        if name == "look_desk":
            if self.desk_calls >= 1 and not self.box_since_desk:
                if self.recoveries >= RECOVERY_LIMIT:
                    return dict(refused=f"已用完 {RECOVERY_LIMIT} 次恢复上限，请向用户说明情况或结束任务")
                self.recoveries += 1
            # Alternate pose on hidden first return: LOOK_OCC on 1st call, LOOK on 2nd call!
            if self.occlude_first and self.desk_calls == 0:
                q_pose, label, secs = LOOK_OCC, "desk_occ", 1.4
            else:
                q_pose, label, secs = LOOK, "desk", 1.4
            self.desk_obs = yield move(label, q_pose, .023, secs, .5, True)
            self.desk_calls += 1
            self.box_since_desk = False
            self.step.pop("options", None)
            if not valid(self.desk_obs, self.step.get("inventory_time", 0), True):
                return dict(refused="桌面照片无效")
            options = sort_top_to_bottom(candidates(self.desk_obs, self.prior))
            self.step.update(options=options, frame=self.desk_obs.time)
            self.last_desk_rgb = self.desk_obs.rgb.copy()
            self.last_desk_opts = [dict(o) for o in options]
            frame_t = round(self.desk_obs.time, 2)
            pens_summary = [dict(candidate=p["index"], color=p["color"]) for p in options]

            if self.vision:
                self.vision_image = compose_desk_pair(
                    self.opening_obs.rgb, self.opening_items,
                    self.desk_obs.rgb, options, self.opening_obs.time, self.desk_obs.time,
                )
                self.vision_image_url = encode_jpeg_data_url(self.vision_image)
                return dict(frame=frame_t, pens=pens_summary,
                            note="已附上开场照与本帧对比图，请直接看图辨认并选择临时编号")

            matched_names, hidden_names, stale_names, extra = self._update_from_desk(self.desk_obs, options)
            if stale_names:
                self.state.progress["stage"] = "已拍桌面，部分记录已过时"
            elif hidden_names:
                self.state.progress["stage"] = "已拍桌面，有笔不可见"
            else:
                self.state.progress["stage"] = "已拍桌面，三支笔均可见"
            return dict(
                frame=frame_t,
                pens=pens_summary,
                matched={n: self.matched[n] for n in matched_names},
                hidden=hidden_names,
                stale=stale_names,
                unmatched_pens=extra,
            )

        if name == "store_candidate":
            return (yield from self._execute_raw_store(args))

        # name == "store" (by persistent pen name!)
        pen = args["pen"]
        slot = args["slot"]
        if not self.step.get("registration"):
            return dict(refused="请先调用 look_box 拍笔盒确认空位")
        if self.box_since_desk or not self.step.get("options") or self.desk_obs is None:
            return dict(refused="请先调用 look_desk 重新拍桌面确认目标笔位置")
        fact = self.state.read(pen)
        if fact is None:
            return dict(refused=f"状态记录里没有“{pen}”，无法抓放")
        if "void" in fact:
            return dict(refused=f"“{pen}”的记录已过时（{fact['void']}），不能用来抓放")
        if fact["status"] != "visible" or pen not in self.matched:
            return dict(refused=f"最新桌面照片里未看到“{pen}”（上次观测在 {fact['age']:.2f} 秒前），请先换角度重新观测")
        if slot not in (self.state.progress.get("box_empty") or []):
            return dict(refused=f"没有证据表明 {slot} 号位空着")

        cand_idx = self.matched[pen]
        opt = self.step["options"][cand_idx]
        return (yield from self._transfer_option(opt, slot, pen_label=pen))

    def _execute_raw_store(self, args):
        """Execute transfer by frame-local candidate index (for vision mode & naive baseline)."""
        if not self.step.get("registration") or not self.step.get("options") or self.desk_obs is None:
            return dict(refused="请先拍笔盒，再拍桌面")
        frame = self.desk_obs.time if args["frame"] == round(self.desk_obs.time, 2) else args["frame"]
        if abs(frame - self.desk_obs.time) > 1e-6:
            return dict(refused="桌面照片已过时，请先重新拍桌面")
        cand = args["candidate"]
        if not 0 <= cand < len(self.step["options"]):
            return dict(refused=f"临时编号 {cand} 不在当前照片范围内")
        slot = args["slot"]
        if slot not in (self.state.progress.get("box_empty") or []):
            return dict(refused=f"没有证据表明 {slot} 号位空着")
        opt = self.step["options"][cand]
        return (yield from self._transfer_option(opt, slot, pen_label=None))

    def _transfer_option(self, opt, slot, *, pen_label=None):
        cal = updated(self.prior, self.step["registration"]) if self.step["registration"]["reason"] == "ok" else None
        # Pass only the selected option to sorting.request so Lab 3's multi-blue rule doesn't block a disambiguated pen.
        single_step = dict(self.step, options=[opt], color=opt["color"], calls=[])
        prog = request(single_step, self.desk_obs, cal, slot, 0, self.desk_obs.time)
        if prog is None:
            return dict(refused=single_step["calls"][-1]["reason"])
        yield from execute_transfer(prog, single_step, None)
        self.transfers.append(single_step)
        status = single_step["status"]
        if status == "released":
            self.stored_once = True
            t_now = float(self.clock_fn())
            if pen_label is not None:
                self.state.note(
                    pen_label,
                    dict(where=f"{slot} 号位", slot=slot),
                    "inferred",
                    t_now,
                    "刚松爪放入，尚未复拍笔盒确认",
                    status="unknown",
                )
                self.state_log.append(dict(
                    time=round(t_now, 2), event="stored", pen=pen_label, slot=slot,
                    source="inferred", status="unknown",
                ))
            self.state.progress["stored"] = pen_label or f"candidate {opt['index']}"
            self.state.progress["stage"] = f"已放入 {slot} 号位"
            if slot in (self.state.progress.get("box_empty") or []):
                self.state.progress["box_empty"] = [s for s in self.state.progress["box_empty"] if s != slot]
        self.step, self.desk_obs, self.matched = {}, None, {}
        self.vision_image = self.vision_image_url = None
        return dict(status=status)
