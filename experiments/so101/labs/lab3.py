"""SO-101 实验 3（下一步动作该由谁来决定？）教学薄封装层。

默认主线与离线选做均无需 API 密钥：第一、四步本地运行代码编排与 MuJoCo 仿真，
第二、三步默认离线回放预录的大模型决定（循环、门控与物理仿真仍在本地实时运行）。
底层通过隔离子进程调用 experiments/so101/sim/03/run.py 与独立评分器 experiments/so101/sim/grader/stack.py，
绝不改动或污染仓库中的 experiments/so101/sim/03/ 或 robots/so101/。
"""
import importlib.util
import json
import math
import os
import sys
import weakref
from pathlib import Path

_HERE = Path(__file__).resolve().parents[1]
for _p in (str(_HERE), str(_HERE / "sim"), str(_HERE.parent), str(_HERE.parents[1])):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from labs.common import (
    EXPERIMENTS,
    REPO,
    SIM_DIR,
    RECORDINGS_DIR,
    SCORE_HEADER,
    _ensure_experiments_on_path,
    _tab_table,
)
from labs.runner import Task, grade, run_legacy

ASSETS_DIR = RECORDINGS_DIR / "lab3"
REC_DIR_03 = SIM_DIR / "03" / "recorded"
REC_SEED2 = REC_DIR_03 / "seed-2.jsonl"
REC_SEED2_AGAIN = REC_DIR_03 / "seed-2-again.jsonl"

_INPUT_CHAR_CACHE = None
_CARRY_PROFILE_CACHE = None


def _picture(name):
    """仅在 IPython 内核中嵌入实验 3 视觉素材，供 export_so101.py 零偏差解包。"""
    ipython = sys.modules.get("IPython")
    if ipython and getattr(ipython.get_ipython(), "kernel", None):
        path = ASSETS_DIR / name
        if not path.is_file():
            return False
        from IPython.display import Image, SVG, Video, display
        if path.suffix == ".svg":
            fig = SVG(filename=str(path))
        elif path.suffix == ".mp4":
            fig = Video(
                filename=str(path), embed=True, mimetype="video/mp4",
                html_attributes="controls playsinline width=760",
            )
        else:
            fig = Image(filename=str(path))
        display(fig, metadata={"so101": {"file": name}})
        return True
    return False


def _load_03_helpers():
    """只读加载 experiments/so101/sim/03/decide.py 与 stack_flow.py 构造真实提示词与字符数统计。"""
    _ensure_experiments_on_path()
    dir03 = str(SIM_DIR / "03")
    if dir03 not in sys.path:
        sys.path.insert(0, dir03)

    def _load(name):
        spec = importlib.util.spec_from_file_location(f"_so101_03_{name}", SIM_DIR / "03" / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    return _load("decide"), _load("stack_flow")


def _seed2_prompt_bundle(turn):
    """按 03/show_input.py 相同口径拼装第 turn 轮发给大模型的消息与工具定义，实测字符数。"""
    from robots import so101
    from robots.so101.tools import tools as so101_tools
    from tasks import stack

    decide_mod, flow_mod = _load_03_helpers()
    lines = [json.loads(t) for t in REC_SEED2.read_text(encoding="utf-8").splitlines() if t.strip()]
    decisions = [idx for idx, row in enumerate(lines) if row.get("type") == "decision"]
    if turn < 1 or turn > len(decisions):
        raise ValueError(f"轮次须在 1 到 {len(decisions)} 之间，收到：{turn}")
    before = lines[: decisions[turn - 1]]
    steps = [
        {"call": {k: row[k] for k in ("id", "name", "arguments")}, "result": row["result"]}
        for row in before
        if row.get("type") == "tool_call"
    ]
    view = {
        "instruction": stack.INSTRUCTION,
        "observation": lines[decisions[turn - 1]]["observation"],
        "steps": steps,
    }
    messages, definitions = decide_mod.prompt(view, so101_tools(so101.connect(stack.World(2))), flow_mod.FACTS)
    sys_chars = len(messages[0]["content"])
    usr_chars = len(messages[1]["content"])
    tools_chars = len(json.dumps(definitions, ensure_ascii=False))
    return {
        "messages": messages,
        "definitions": definitions,
        "sys_chars": sys_chars,
        "usr_chars": usr_chars,
        "tools_chars": tools_chars,
        "total_chars": sys_chars + usr_chars + tools_chars,
    }


def _seed2_char_summary():
    global _INPUT_CHAR_CACHE
    if _INPUT_CHAR_CACHE is None:
        t1 = _seed2_prompt_bundle(1)
        t9 = _seed2_prompt_bundle(9)
        t13 = _seed2_prompt_bundle(13)
        _INPUT_CHAR_CACHE = {"t1": t1, "t9": t9, "t13": t13}
    return _INPUT_CHAR_CACHE


def trace_seed2_carry_profile(record_path):
    """逐仿真步重放种子 2 录制记录，采集第 7 步搬运时红色积木底面高度与柱面路径指标。"""
    _ensure_experiments_on_path()
    import numpy as np
    from harness.tool import call as tool_call
    from robots import so101
    from robots.so101.tools import tools as so101_tools
    from tasks import stack

    lines = [json.loads(t) for t in Path(record_path).read_text(encoding="utf-8").splitlines() if t.strip()]
    seed = lines[0]["seed"]
    world = stack.World(seed)
    rob = so101.connect(world)
    tools = so101_tools(rob)
    g0 = world.block("green")
    gx0, gy0 = g0.x, g0.y
    r_id = world.model.body("red_block").id
    g_id = world.model.body("green_block").id
    half = stack.HALF
    corners = np.array([[sx * half, sy * half, sz * half] for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)])

    samples = []
    state = {"rec": False, "first_contact": None, "at_edge": None}
    gp_start = None
    call7_args = None

    def after_step():
        if not state["rec"]:
            return
        pos = world.data.xpos[r_id]
        rot = world.data.xmat[r_id].reshape(3, 3)
        wc = pos + corners @ rot.T
        min_z = float(wc[:, 2].min()) * 1000.0
        dist_xy = math.hypot(pos[0] - gx0, pos[1] - gy0) * 1000.0
        gp = rob.observe()["gripper_position"]
        hit = False
        for ci in range(world.data.ncon):
            c = world.data.contact[ci]
            b1, b2 = int(world.model.geom_bodyid[c.geom1]), int(world.model.geom_bodyid[c.geom2])
            if {b1, b2} == {r_id, g_id}:
                hit = True
                if state["first_contact"] is None:
                    state["first_contact"] = {
                        "time": round(rob.now(), 2),
                        "dist_mm": round(dist_xy, 1),
                        "red_bottom_mm": round(min_z, 1),
                        "gripper_z_mm": round(gp[2] * 1000.0, 1),
                    }
                break
        if state["at_edge"] is None and dist_xy <= 39.2:
            state["at_edge"] = {
                "time": round(rob.now(), 2),
                "dist_mm": round(dist_xy, 1),
                "red_bottom_mm": round(min_z, 1),
                "gripper_z_mm": round(gp[2] * 1000.0, 1),
            }
        samples.append({
            "time": round(rob.now(), 3),
            "dist_mm": round(dist_xy, 2),
            "red_bottom_mm": round(min_z, 2),
            "gripper_x_mm": round(gp[0] * 1000.0, 2),
            "gripper_y_mm": round(gp[1] * 1000.0, 2),
            "gripper_z_mm": round(gp[2] * 1000.0, 2),
            "hit": hit,
        })

    rob.after_step = after_step
    for row in lines[1:]:
        if row.get("type") == "tool_call" and row.get("result", {}).get("accepted"):
            if row.get("id") == 7:
                gp_start = rob.observe()["gripper_position"]
                call7_args = dict(row["arguments"])
                state["rec"] = True
                tool_call(tools, row["name"], row["arguments"])
                state["rec"] = False
                break
            tool_call(tools, row["name"], row["arguments"])
    rob.after_step = None

    g_end = world.block("green")
    g_shift = math.dist((gx0, gy0), (g_end.x, g_end.y)) * 1000.0
    r0_cyl = math.hypot(gp_start[0], gp_start[1])
    r1_cyl = math.hypot(call7_args["x"], call7_args["y"])
    a0_cyl = math.atan2(gp_start[1], gp_start[0])
    a1_cyl = math.atan2(call7_args["y"], call7_args["x"])
    cyl_mid = (0.5 * (r0_cyl + r1_cyl) * math.cos(0.5 * (a0_cyl + a1_cyl)),
               0.5 * (r0_cyl + r1_cyl) * math.sin(0.5 * (a0_cyl + a1_cyl)))
    lin_mid = (0.5 * (gp_start[0] + call7_args["x"]), 0.5 * (gp_start[1] + call7_args["y"]))
    lateral_bow_mm = math.dist(cyl_mid, lin_mid) * 1000.0

    edge_ref = state["first_contact"] or state["at_edge"]
    return {
        "target_z_mm": round(call7_args["z"] * 1000.0, 1),
        "start_xy_mm": (round(gp_start[0] * 1000.0, 2), round(gp_start[1] * 1000.0, 2)),
        "end_xy_mm": (round(call7_args["x"] * 1000.0, 2), round(call7_args["y"] * 1000.0, 2)),
        "green_xy_mm": (round(gx0 * 1000.0, 2), round(gy0 * 1000.0, 2)),
        "edge": edge_ref,
        "first_contact": state["first_contact"],
        "green_shift_mm": round(g_shift, 1),
        "lateral_bow_mm": round(lateral_bow_mm, 1),
        "samples": samples,
    }


def _carry_profiles():
    global _CARRY_PROFILE_CACHE
    if _CARRY_PROFILE_CACHE is None:
        _CARRY_PROFILE_CACHE = (
            trace_seed2_carry_profile(REC_SEED2),
            trace_seed2_carry_profile(REC_SEED2_AGAIN),
        )
    return _CARRY_PROFILE_CACHE


def _recorded_wait_seconds(raw_lines):
    return sum(float(r.get("seconds", 0.0)) for r in raw_lines if r.get("type") == "decision")


def _decision_count(raw_lines):
    return sum(1 for r in raw_lines if r.get("type") == "decision")


def _green_shift_mm(events, idx=None):
    """按 record.jsonl 首条与目标步骤的 blocks 坐标计算绿色积木水平位移（mm）。"""
    if not events:
        return 0.0
    g0 = (events[0].get("blocks") or {}).get("green")
    ev = events[-1] if idx is None else events[idx - 1]
    g1 = (ev.get("blocks") or {}).get("green")
    if not g0 or not g1:
        return 0.0
    return math.dist(g0[:2], g1[:2]) * 1000.0


def _fmt_action_short(ev):
    name = ev["name"]
    args = ev.get("arguments") or {}
    if name == "locate":
        return f"locate({args.get('color', '')})"
    if name == "set_gripper":
        return f"set_gripper({args.get('state', '')})"
    if name == "move_gripper":
        z_mm = round(float(args.get("z", 0.0)) * 1000.0)
        if "yaw" in args:
            return f"move(z={z_mm},yaw={float(args['yaw']):.2f})"
        return f"move(z={z_mm})"
    if name == "rest":
        return "rest()"
    return f"{name}()"


def _fmt_return_short(ev):
    res = ev.get("result") or {}
    if res.get("accepted") is False:
        return "-"
    if "position_error" in res:
        return f"{res['position_error'] * 1000.0:.1f}"
    if "width" in res:
        return f"{res['width'] * 1000.0:.1f}"
    return "-"


def _fmt_reached_short(ev):
    res = ev.get("result") or {}
    if res.get("accepted") is False:
        return "未执行"
    if "reached" in res:
        return "true" if res["reached"] else "false"
    return "-"


def _has_live_api_key():
    """检查默认大模型服务商所需环境变量或 experiments/.env 是否已配置密钥（绝不打印密钥）。"""
    providers_path = EXPERIMENTS / "providers.json"
    if not providers_path.is_file():
        return False, "API_KEY", "default"
    providers = json.loads(providers_path.read_text(encoding="utf-8"))
    cfg = next(iter(providers.values()))
    key_name = cfg["key"]
    model_name = cfg.get("model", "default")
    if os.environ.get(key_name):
        return True, key_name, model_name
    env_path = EXPERIMENTS / ".env"
    if env_path.is_file():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            name, mark, val = line.partition("=")
            if mark and not name.strip().startswith("#") and name.strip() == key_name and val.strip():
                return True, key_name, model_name
    return False, key_name, model_name


def _print_live_config_hint(key_name, model_name):
    print("在线模式配置提示（未检测到 API 密钥，已跳过在线请求）")
    print("  1. 复制 experiments/.env.example 为 experiments/.env，把 API 密钥填入环境变量 " + key_name)
    print(f"  2. 在 experiments/providers.json 核对默认第一项配置（当前模型：{model_name}）")
    print("  3. 配置完成后调用 lab3.run('llm', 2, mode='live').score()，在线模式实时逐步执行、不提供 until()")


class Lab3Session:
    """面向读者的实验 3 会话封装（离线一次运行落盘 + 只读游标分段查看；交互方法均返回 None）。"""

    def __init__(self, agent, seed, task, *, mode="offline", record_name=None,
                 media_on_score=None, media_on_timing=None, preset_kind=None,
                 key_steps_until=None, key_steps_run=None):
        self.agent = agent
        self.seed = seed
        self.mode = mode
        self.record_name = record_name
        self._task = task
        self._media_on_score = media_on_score
        self._media_on_timing = media_on_timing
        self._preset_kind = preset_kind
        self._key_steps_until = set(key_steps_until) if key_steps_until is not None else None
        self._key_steps_run = set(key_steps_run) if key_steps_run is not None else None
        self._printed_header = False
        self._finalizer = weakref.finalize(self, task.close)

    def _row_for_event(self, ev, all_events):
        cid = ev.get("call_id", ev["index"])
        res = ev.get("result") or {}
        acc = "true" if res.get("accepted") else "false"
        reached = _fmt_reached_short(ev)
        ret = _fmt_return_short(ev)
        gp_z = ev["observation"]["gripper_position"][2] * 1000.0
        note = self._describe_event(ev, all_events, gp_z)
        return [str(cid), f"{ev['time']:.2f} s", _fmt_action_short(ev), acc, reached, ret, note]

    def _describe_event(self, ev, all_events, gp_z):
        cid = ev.get("call_id", ev["index"])
        name = ev["name"]
        args = ev.get("arguments") or {}
        res = ev.get("result") or {}
        if res.get("accepted") is False:
            return "门控拦截，机械臂停在原处"
        if self._preset_kind == "code51":
            if cid == 1:
                return "定位红色积木"
            if cid == 2:
                return "定位绿色积木（中心距 70.5）"
            if cid == 3:
                return "张开夹爪"
            if cid == 4:
                return "悬停红色积木上方"
            if cid == 5:
                return f"停在 {gp_z:.1f}，活动夹指压住绿色积木"
            if cid == 6:
                return "读到未到位，先抬回搬运高度"
            if cid == 7:
                return "重新定位红色积木"
            if cid == 8:
                return "旋转 90°（分支未查 reached）"
            if cid == 9:
                return "新朝向避开绿色积木，下降到位"
            if cid == 10:
                return "闭合夹住红色积木"
            if cid == 14:
                return "在绿色积木上方松手"
            if cid == 16:
                return "收回机械臂"
        elif self._preset_kind == "llm2":
            if cid == 5:
                return "下降到抓取高度"
            if cid == 6:
                return "闭合夹住红色积木"
            if cid == 7:
                return "直接斜移至绿色积木上方"
            if cid == 9:
                return "读拒绝原因，改为 46 mm 到位"
            if cid == 10:
                return "松开夹爪放下红色积木"
            if cid == 11:
                return "抬离至 75 mm"
            if cid == 12:
                return "收回机械臂"
        elif self._preset_kind == "code594":
            g_shift5 = _green_shift_mm(all_events, idx=5) if len(all_events) >= 5 else 0.0
            if cid == 4:
                return "悬停红色积木上方"
            if cid == 5:
                return f"到位但活动夹指推偏绿色积木 {g_shift5:.1f}"
            if cid == 6:
                return "正常夹住红色积木（非抓空）"
            if cid == 10:
                return "在旧坐标处松手"
            if cid == 11:
                return "抬起夹爪，红色积木滑落到桌垫上"
            if cid == 12:
                return "收回机械臂"
        # 通用描述（用于任意种子或选做参数）
        if name == "locate":
            return f"定位{ {'red': '红色', 'green': '绿色', 'blue': '蓝色'}.get(args.get('color'), '') }积木"
        if name == "set_gripper":
            return "张开夹爪" if args.get("state") == "open" else "闭合夹爪"
        if name == "move_gripper":
            if res.get("reached") is False:
                return f"未到位，停在 {gp_z:.1f}"
            return f"到位（z = {gp_z:.1f}）"
        if name == "rest":
            return "收回机械臂"
        return "完成"

    def _print_table(self, chunk):
        rows = [self._row_for_event(ev, self._task.events) for ev in chunk]
        print(_tab_table(["步", "时刻", "动作", "受理", "到位", "误差/宽", "现象"], rows, [8, 8, 24, 8, 8, 8]))

    def until(self, target):
        """推进只读展示游标到指定事件或里程碑，返回 None。"""
        chunk = self._task.until(target)
        if not self._printed_header:
            self._printed_header = True
            if self.agent == "code":
                print(f"代码编排  种子 {self.seed}（一次跑完存盘，按步骤分段查看，长度单位 mm）")
            else:
                print(
                    f"大模型决策回放  种子 {self.seed}（{self.record_name}，"
                    "本地实跑循环与门控，长度单位 mm）"
                )
        shown = [ev for ev in chunk if self._key_steps_until is None or ev["index"] in self._key_steps_until]
        self._print_table(shown or chunk)

        last = chunk[-1] if chunk else None
        if self._preset_kind == "llm2" and last and last["result"].get("accepted") is False:
            print("门控返回  " + json.dumps(last["result"], ensure_ascii=False))
            cs = _seed2_char_summary()
            print(
                f"输入规模  第 1 轮 {cs['t1']['total_chars']} 字符，至第 9 轮增至 {cs['t9']['total_chars']} 字符"
                "（原始录制记录不含 token 字段，按实际字符数统计）"
            )
        return None

    def run(self):
        """从当前游标展示到回合结束，打印关键步骤与结束原因，返回 None。"""
        from_start = self._task.cursor == 0
        rest, end = self._task.run()
        total_calls = len(self._task.events)
        decisions = _decision_count(self._task.raw)
        rejected = sum(1 for ev in self._task.events if ev["result"].get("accepted") is False)

        if from_start:
            tag = "代码编排" if self.agent == "code" else ("大模型在线运行" if self.mode == "live" else "大模型决策回放")
            print(
                f"{tag}  种子 {self.seed}（{total_calls} 次调用：{total_calls - rejected} 次受理，"
                f"{rejected} 次拒绝，长度单位 mm）"
            )
            shown = [ev for ev in rest if self._key_steps_run is None or ev["index"] in self._key_steps_run]
            if not shown:
                shown = rest if len(rest) <= 8 else (rest[:3] + rest[-3:])
            self._print_table(shown)
        else:
            start_idx = rest[0]["index"] if rest else total_calls
            if self.agent == "code":
                print(
                    f"后续第 {start_idx}–{total_calls} 步关键步骤（共 {total_calls} 次调用 / {decisions} 轮决策，"
                    "完整记录可调 task.show('all')）"
                )
            else:
                print(
                    f"后续第 {start_idx}–{total_calls} 步（共 {decisions} 次决策、{total_calls} 次调用："
                    f"{total_calls - rejected} 次受理，{rejected} 次拒绝）"
                )
            shown = [ev for ev in rest if self._key_steps_run is None or ev["index"] in self._key_steps_run]
            self._print_table(shown or rest)

        if end is not None:
            t_end = float(end.get("time", 0.0))
            reason = end.get("reason", "")
            text = end.get("text", "")
            extra = ""
            if self._preset_kind == "code51":
                extra = f"（绿色积木仅移 {_green_shift_mm(self._task.events):.1f} mm）"
            print(f"循环结束  {t_end:.2f} s  {reason}：{text}{extra}")

        if self.agent == "llm" and self.mode == "live":
            wait_s = _recorded_wait_seconds(self._task.raw)
            rob_s = float((end or {}).get("time", 0.0))
            print(f"耗时对照  在线等待大模型 {wait_s:.1f} s（{decisions} 次决策），机械臂仿真运动 {rob_s:.1f} s")
        return None

    def timing(self):
        """展示大模型等待耗时与机械臂仿真运动耗时的构成，并按需嵌入耗时时间轴图，返回 None。"""
        decisions = _decision_count(self._task.raw)
        total_calls = len(self._task.events)
        rejected = sum(1 for ev in self._task.events if ev["result"].get("accepted") is False)
        wait_s = _recorded_wait_seconds(self._task.raw)
        rob_s = float((self._task.end or {}).get("time", 0.0))
        total_s = wait_s + rob_s
        wait_pct = round(wait_s / total_s * 100) if total_s > 0 else 0
        rob_pct = 100 - wait_pct if total_s > 0 else 0
        mode_note = "在线实时等待" if self.mode == "live" else "离线回放跳过录制时等待"
        wait_lbl = "在线等待大模型" if self.mode == "live" else "录制时等待大模型"
        print(f"耗时构成（种子 {self.seed}，{decisions} 次决策、{total_calls} 次调用，{mode_note}）")
        rej_note = f"，其中 {rejected} 次被门控拦截（运动 0.0 s）" if rejected else ""
        print(f"  {wait_lbl} {wait_s:.1f} s（占 {wait_pct}%），机械臂仿真运动 {rob_s:.1f} s（占 {rob_pct}%）{rej_note}")
        if self._media_on_timing:
            _picture(self._media_on_timing)
        return None

    def score(self):
        """调用独立评分器核验最终物理状态并按需嵌入图，返回 None。"""
        verdict = self._task.score()
        print(SCORE_HEADER)
        print(f"  {verdict['text']}")
        if self._preset_kind == "code594":
            g_shift5 = _green_shift_mm(self._task.events, idx=5)
            print(f"共同盲区  第 5 步返回 reached=true 却在下降途中推偏绿色积木 {g_shift5:.1f} mm，代码编排同样报 done")
        if self._media_on_score:
            _picture(self._media_on_score)
        return None

    def show(self, what="all"):
        """打印完整执行记录或结束信息，返回 None。"""
        if what == "end":
            print(json.dumps(self._task.end, ensure_ascii=False))
            return None
        events, end = self._task.show("all")
        print(f"种子 {self.seed} 完整调用记录（共 {len(events)} 次，长度单位 mm）")
        for ev in events:
            res = ev["result"]
            acc = "受理" if res.get("accepted") else "拒绝"
            gp_z = ev["observation"]["gripper_position"][2] * 1000.0
            if res.get("accepted") is False:
                extra = f"原因={res.get('reason', '')}"
            elif "reached" in res:
                extra = f"reached={str(res['reached']).lower():<5} 误差={res['position_error'] * 1000:4.1f}"
            elif "width" in res:
                extra = f"开口宽度={res['width'] * 1000:4.1f}"
            elif "x" in res:
                extra = f"color={ev['arguments'].get('color', ''):<5} x={res['x'] * 1000:5.1f} y={res['y'] * 1000:6.1f}"
            else:
                extra = json.dumps(res, ensure_ascii=False)
            print(f"  {ev['index']:>2}  {ev['time']:5.2f} s  {ev['name']:<12}  {acc}  爪高 {gp_z:4.1f}  {extra}")
        if end:
            print(f"  结束  {end.get('time', 0.0):.2f} s  {end.get('reason')}：{end.get('text')}")
        return None

    def close(self):
        if self._finalizer.alive:
            self._finalizer()
        return None


def loop_overview():
    """第一步开场：打印编排循环职责结构并展示纯概念循环图，返回 None。"""
    print("编排循环流程（experiments/so101/sim/03/loop.py）")
    print("  每轮流转  读取观测 → 决定下一步（代码规则 / 大模型）→ 门控并执行 → 写入执行记录")
    _picture("orchestration_loop.svg")
    return None


def start(agent="code", seed=51, *, mode="offline", max_turns=None, cancel_at=None,
          directions=None, record=None):
    """启动实验 3 隔离会话（离线一次跑完落盘，支持 until -> run -> score 只读分段查看）。"""
    if agent not in ("code", "llm"):
        raise ValueError(f"agent 只支持 'code' 或 'llm'，收到：{agent!r}")
    if mode not in ("offline", "live"):
        raise ValueError(f"mode 只支持 'offline' 或 'live'，收到：{mode!r}")
    seed = int(seed)

    if agent == "llm" and mode == "live":
        print("提示  mode='live' 为实时在线运行，不提供 until() 分段暂停，请直接调用 lab3.run('llm', seed, mode='live').score()")
        has_key, key_name, model_name = _has_live_api_key()
        if not has_key:
            _print_live_config_hint(key_name, model_name)
        return None

    args = [str(seed)]
    rec_label = None
    if agent == "llm":
        args.append("replay")
        if record is not None:
            rec_path = Path(record)
            if not rec_path.is_absolute() and not (SIM_DIR / "03" / rec_path).is_file():
                rec_path = REC_DIR_03 / rec_path.name
            args += ["--record", str(rec_path)]
            rec_label = Path(rec_path).name
        else:
            rec_label = f"seed-{seed}.jsonl"
    if max_turns is not None:
        args += ["--max-turns", str(int(max_turns))]
    if cancel_at is not None:
        args += ["--cancel-at", str(float(cancel_at))]
    if directions is not None:
        args += ["--directions", str(int(directions))]

    task = Task(run_legacy("03", "run.py", args), task_name="stack")

    preset_kind = None
    media_on_score = None
    media_on_timing = None
    key_u, key_r = None, None
    if agent == "code" and seed == 51 and max_turns is None and cancel_at is None and directions is None:
        preset_kind = "code51"
        media_on_score = "seed51_code_recovery.mp4"
        key_u = {1, 2, 3, 4, 5}
        key_r = {6, 7, 8, 9, 10, 14}
    elif agent == "llm" and seed == 2 and rec_label == "seed-2.jsonl":
        preset_kind = "llm2"
        media_on_timing = "llm_turn_times.svg"
        key_u = {5, 6, 7, 8}
        key_r = {9, 10, 11, 12}
    elif agent == "code" and seed == 594 and max_turns is None and cancel_at is None and directions is None:
        preset_kind = "code594"
        media_on_score = "seed594_descent_nudge.png"
        key_r = {4, 5, 6, 10, 11, 12}

    return Lab3Session(
        agent,
        seed,
        task,
        mode=mode,
        record_name=rec_label,
        media_on_score=media_on_score,
        media_on_timing=media_on_timing,
        preset_kind=preset_kind,
        key_steps_until=key_u,
        key_steps_run=key_r,
    )


class _NoopScoredSession:
    """无密钥在线模式占位对象，保证链式 .score() 仍安全返回 None。"""

    def score(self):
        return None

    def close(self):
        return None


def run(agent="code", seed=594, *, mode="offline", max_turns=None, cancel_at=None,
        directions=None, record=None):
    """运行完整一回合（支持链式 .score()；默认离线隔离运行，可选 mode='live' 在线调用大模型）。"""
    if agent == "llm" and mode == "live":
        has_key, key_name, model_name = _has_live_api_key()
        if not has_key:
            _print_live_config_hint(key_name, model_name)
            return _NoopScoredSession()
        args = [str(int(seed)), "model"]
        if max_turns is not None:
            args += ["--max-turns", str(int(max_turns))]
        if cancel_at is not None:
            args += ["--cancel-at", str(float(cancel_at))]
        print(f"在线调用大模型  种子 {int(seed)}（模型 {model_name}，实时逐步执行，不提供 until()）")
        task = Task(run_legacy("03", "run.py", args), task_name="stack")
        sess = Lab3Session("llm", int(seed), task, mode="live")
        sess.run()
        return sess

    sess = start(
        agent,
        seed,
        mode=mode,
        max_turns=max_turns,
        cancel_at=cancel_at,
        directions=directions,
        record=record,
    )
    sess.run()
    return sess


def show_input(turn=9):
    """查看第 turn 轮发给大模型的真实纯文本输入与字符数统计（默认读取 seed-2.jsonl），返回 None。"""
    bundle = _seed2_prompt_bundle(int(turn))
    print(
        f"第 {int(turn)} 轮大模型纯文本输入（seed-2.jsonl；"
        f"系统 {bundle['sys_chars']} + 用户 {bundle['usr_chars']} + 工具定义 {bundle['tools_chars']} = {bundle['total_chars']} 字符）"
    )
    if int(turn) == 1:
        print("== 系统消息")
        print(bundle["messages"][0]["content"])
    print("== 用户消息")
    print(bundle["messages"][1]["content"])
    return None


def compare(what="two_replays"):
    """第三步核心对照：同配置两次大模型回放（seed-2.jsonl vs seed-2-again.jsonl），返回 None。"""
    if what != "two_replays":
        raise ValueError(f"不支持的对照名称：{what!r}（可选：'two_replays'）")

    with Task(run_legacy("03", "run.py", ["2", "replay"]), task_name="stack") as t1, \
         Task(run_legacy("03", "run.py", ["2", "replay", "--record", "recorded/seed-2-again.jsonl"]), task_name="stack") as t2:
        t1.run()
        t2.run()
        sc1, sc2 = t1.score(), t2.score()
        w1, w2 = _recorded_wait_seconds(t1.raw), _recorded_wait_seconds(t2.raw)
        r1, r2 = float(t1.end["time"]), float(t2.end["time"])
        z7_1 = round(t1.events[6]["arguments"]["z"] * 1000.0)
        z7_2 = round(t2.events[6]["arguments"]["z"] * 1000.0)
        gs1, gs2 = _green_shift_mm(t1.events), _green_shift_mm(t2.events)
        red_z1 = t1.events[-1]["blocks"]["red"][2] * 1000.0
        red_z2 = t2.events[-1]["blocks"]["red"][2] * 1000.0

        print("同配置两次大模型回放对照（种子 2，glm-5.3-flash，temperature = 0，长度单位 mm，离线跳过录制时等待）")
        rows = [
            ["第一遍", f"{w1:.1f}", f"{r1:.1f}", f"{z7_1}", f"{gs1:.1f}", t1.end["reason"], "成功" if sc1["passed"] else "失败"],
            ["第二遍", f"{w2:.1f}", f"{r2:.1f}", f"{z7_2}", f"{gs2:.1f}", t2.end["reason"], "成功" if sc2["passed"] else "失败"],
        ]
        print(_tab_table(["记录", "录制等待(s)", "仿真运动(s)", "第7步z(mm)", "绿色积木位移", "自报", "评分"], rows, [8, 16, 16, 16, 16, 8]))
        print(f"结束时红色积木高度  第一遍 {red_z1:.1f} mm（叠在绿色积木上），第二遍 {red_z2:.1f} mm（落回桌垫上）")
        print("门控与到位  两遍第 7 步均 accepted=true 且 reached=true，入口门控不推演途中路径")
        print(SCORE_HEADER)
        print(f"  第一遍：{sc1['text']}")
        print(f"  第二遍：{sc2['text']}")
        _picture("two_replays_carry.mp4")
    return None


def carry_profile():
    """第三步物理机制核查：逐仿真步读取第 7 步绕底座柱面插值搬运时的红色积木底面高度，返回 None。"""
    p1, p2 = _carry_profiles()
    print(
        f"第 7 步柱面插值高度轨迹（仿真逐帧读取，绕底座弧线中点横向偏出 {p1['lateral_bow_mm']:.1f} mm，"
        "抵达绿色积木边缘 39.2 mm 处）"
    )
    rows = [
        [
            "第一遍",
            f"{p1['target_z_mm']:.0f}",
            f"{p1['edge']['red_bottom_mm']:.1f}",
            f"+{p1['edge']['red_bottom_mm'] - 32.0:.1f}",
            "无接触越过",
        ],
        [
            "第二遍",
            f"{p2['target_z_mm']:.0f}",
            f"{p2['edge']['red_bottom_mm']:.1f}",
            f"{p2['edge']['red_bottom_mm'] - 32.0:.1f}",
            f"4.63 s 撞开绿色积木 {p2['green_shift_mm']:.1f} mm",
        ],
    ]
    print(_tab_table(["记录", "目标 z(mm)", "底面高度(mm)", "相对顶面(mm)", "途中后果"], rows, [8, 16, 16, 16]))
    _picture("carry_height_profile.svg")
    return None


def try_limits():
    """选做 1：在种子 51 上实测轮次预算（max_turns=10）与中途取消（cancel_at=4.0）的退出边界，返回 None。"""
    with Task(run_legacy("03", "run.py", ["51", "--max-turns", "10"]), task_name="stack") as t_b, \
         Task(run_legacy("03", "run.py", ["51", "--cancel-at", "4"]), task_name="stack") as t_c:
        t_b.run()
        t_c.run()
        sc_b, sc_c = t_b.score(), t_c.score()
        lb, lc = t_b.events[-1], t_c.events[-1]
        wb = lb["observation"]["gripper_width"] * 1000.0
        zb = lb["observation"]["gripper_position"][2] * 1000.0
        wc = lc["observation"]["gripper_width"] * 1000.0
        zc = lc["observation"]["gripper_position"][2] * 1000.0

        print("预算与取消边界检验（种子 51 代码编排，完整回合需 16 次调用 / 11.32 s）")
        rows = [
            ["max_turns=10", t_b.end["reason"], f"{t_b.end['time']:.2f} s", f"{lb['index']}", f"z={zb:.1f} 开口宽度={wb:.1f}（原地停下）"],
            ["cancel_at=4", t_c.end["reason"], f"{t_c.end['time']:.2f} s", f"{lc['index']}", f"z={zc:.1f} 开口宽度={wc:.1f}（等当前调用返回）"],
        ]
        print(_tab_table(["条件", "原因", "时刻", "末步", "停下时夹爪状态(mm)"], rows, [16, 16, 8, 8]))
        print(f"独立评分核验  max_turns=10：{'成功' if sc_b['passed'] else '失败'}；cancel_at=4：{'成功' if sc_c['passed'] else '失败'}")
    return None


def thinking_tradeoff():
    """选做 2 辅助：展示 50 种子×2 遍波动与种子 51 思考模型耗时权衡的归档对照表，返回 None。"""
    print("归档对照（非本机现场调用，原归档记录不含 token 字段）")
    rows = [
        ["代码编排(默认)", "50 种子", "12–16", "0.0", "48 / 50 成功"],
        ["glm-5.3-flash(关)", "同50×2", "中位13", "1.25/轮", "37、38 / 50（9 个波动）"],
        ["DeepSeek(关)", "种子 51", "多轮", "19.8", "叠放成功（有重复移动）"],
        ["DeepSeek(开)", "种子 51", "33 轮", "357.0", "自主重定位后叠放成功（运动 14.2 s）"],
    ]
    print(_tab_table(["方案", "样本", "轮次", "录制等待(s)", "结果与权衡"], rows, [24, 16, 8, 16]))
    return None


def directions_demo():
    """选做 2 命令行示例：种子 51 限制单向触发 give_up，并展示归档思考模型权衡，返回 None。"""
    s = run("code", 51, directions=1)
    try:
        s.score()
    finally:
        s.close()
    print()
    thinking_tradeoff()
    return None


def live_demo(seed=2):
    """选做 3 命令行示例：若已配密钥，在线连跑同一配置两次对比波动；未配密钥时输出配置指引，返回 None。"""
    has_key, key_name, model_name = _has_live_api_key()
    if not has_key:
        _print_live_config_hint(key_name, model_name)
        return None
    for idx in (1, 2):
        print(f"--- 在线第 {idx} 遍 ---")
        s = run("llm", seed, mode="live")
        try:
            s.score()
        finally:
            s.close()
    return None


CLI_HELP = "实验 3 编排（离线全主线或指定选做）"
CLI_TASKS = ("limits", "directions", "live")


def run_lesson(task_name=None):
    """CLI 入口：与 03.ipynb 主线单元格按完全相同顺序与输出逐字节对齐。"""
    if task_name is None:
        loop_overview()
        task = start("code", 51)
        try:
            task.until(5)
            task.run()
            task.score()
        finally:
            task.close()

        llm = start("llm", 2)
        try:
            llm.until(8)
            llm.run()
            llm.score()
            llm.timing()
        finally:
            llm.close()

        compare("two_replays")
        carry_profile()

        s594 = run("code", 594)
        try:
            s594.score()
        finally:
            s594.close()
        return None

    if task_name == "limits":
        return try_limits()
    if task_name == "directions":
        return directions_demo()
    if task_name == "live":
        return live_demo(2)
    raise ValueError(f"未知的 lab3 子任务：{task_name!r}")
