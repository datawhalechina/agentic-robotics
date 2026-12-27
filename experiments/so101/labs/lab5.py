"""SO-101 实验 5（机器人该记住什么，又该何时更新记忆？）教学薄封装层。

默认主线与离线选做均无需 API 密钥：代码编排案例在本地实时运行 MuJoCo 仿真，
大模型案例默认离线回放预录决策记录（experiments/so101/sim/04/recorded/ 与 experiments/so101/sim/05/recorded/），
循环、门控、状态更新与结束前确认仍在本地实时执行。全部底层调用经独立临时目录隔离，
绝不改动或污染仓库中的 experiments/so101/sim/05/、robots/so101/ 或原有旧图目录。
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
from labs.runner import Task, run_legacy

ASSETS_DIR = RECORDINGS_DIR / "lab5"
REC_DIR_05 = SIM_DIR / "05" / "recorded"
REC_SEED4 = REC_DIR_05 / "seed-4.jsonl"
REC_SEED4_EXP = REC_DIR_05 / "seed-4-exp.jsonl"
EXP_REVIEWED = REC_DIR_05 / "experience-reviewed.json"

SEED_594 = 594
SEED_3 = 3
SEED_4 = 4
SEED_43 = 43

_ISOLATED_05_MODULES = ("state", "view", "stack_flow", "loop", "decide", "show_input", "extract", "trace")
_SEED4_STATS_CACHE = None


def _picture(name):
    """仅在 IPython 内核中嵌入实验 5 视觉素材，供 export_so101.py 零偏差解包。"""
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


def _load_05_module(mod_name):
    """在 try/finally 中临时隔离 sys.modules 与 sys.path，安全加载 experiments/so101/sim/05/<mod_name>.py。"""
    _ensure_experiments_on_path()
    dir05 = str(SIM_DIR / "05")
    saved_modules = {name: sys.modules.get(name) for name in _ISOLATED_05_MODULES}
    inserted = dir05 not in sys.path
    if inserted:
        sys.path.insert(0, dir05)
    try:
        for name in _ISOLATED_05_MODULES:
            sys.modules.pop(name, None)
        path = SIM_DIR / "05" / f"{mod_name}.py"
        spec = importlib.util.spec_from_file_location(f"_so101_05_{mod_name}", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        for name, old_mod in saved_modules.items():
            if old_mod is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old_mod
        if inserted and dir05 in sys.path:
            sys.path.remove(dir05)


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
    print("  3. 配置完成后调用 lab5.live_demo(4)（或在终端运行 python -B experiments/so101 lab5 live），在线模式实时逐步运行、不提供 until()")


def _place_offsets(raw_lines):
    """按 05/trace.py 同口径计算每次放置下降时相对绿色积木真实位置的水平偏差（mm）。"""
    measured = None
    offsets = []
    for row in raw_lines:
        if row.get("type") != "tool_call" or "id" not in row:
            continue
        args, res = row.get("arguments") or {}, row.get("result") or {}
        if row.get("name") == "locate" and args.get("color") == "green" and "x" in res:
            measured = row
        elif row.get("name") == "move_gripper" and 0.04 < args.get("z", 0) < 0.05 and measured:
            off_mm = math.dist([args["x"], args["y"]], row["blocks"]["green"][:2]) * 1000.0
            offsets.append((row["id"], row["time"], off_mm))
    return offsets


def _recorded_wait_seconds(raw_lines):
    return sum(float(r.get("seconds") or 0.0) for r in raw_lines if r.get("type") == "decision")


def _decision_count(raw_lines):
    return sum(1 for r in raw_lines if r.get("type") == "decision")


def _total_tool_calls(raw_lines):
    return sum(1 for r in raw_lines if r.get("type") == "tool_call")


def _confirm_tool_calls(raw_lines):
    return sum(1 for r in raw_lines if r.get("type") == "tool_call" and r.get("within") == "confirm")


def _fmt_action(ev):
    if ev["kind"] == "confirm":
        return "confirm(finish)"
    name = ev["name"]
    args = ev.get("arguments") or {}
    if name == "locate":
        return f"locate({args.get('color', '')})"
    if name == "set_gripper":
        return f"set_gripper({args.get('state', '')})"
    if name == "move_gripper":
        z_mm = round(float(args.get("z", 0.0)) * 1000.0)
        return f"move(z={z_mm})"
    if name == "rest":
        return "rest()"
    return f"{name}()"


def _fmt_status(ev):
    if ev["kind"] == "confirm":
        return "通过" if ev["achieved"] is True else ("驳回" if ev["achieved"] is False else "未知")
    res = ev.get("result") or {}
    if res.get("accepted") is False:
        return "拒绝"
    if "achieved" in res:
        if res["achieved"] is True:
            return "达成"
        if res["achieved"] is False:
            return "未达成"
        return "未知"
    if "x" in res:
        return "可见"
    if res.get("visible") is False:
        return "不可见"
    return "完成"


def _fmt_reading(ev):
    if ev["kind"] == "confirm":
        for sub in ev.get("subcalls") or ():
            if sub.get("name") == "locate" and sub.get("arguments", {}).get("color") == "red":
                z = sub.get("result", {}).get("z")
                if isinstance(z, (int, float)):
                    return f"z={z * 1000:.1f}"
        return "-"
    res = ev.get("result") or {}
    if "position_error" in res:
        return f"差{res['position_error'] * 1000:.1f}"
    if "width" in res:
        return f"宽{res['width'] * 1000:.1f}"
    if "z" in res:
        return f"z={res['z'] * 1000:.1f}"
    return "-"


def _fmt_state_summary(ev):
    changes = [ch for ch in (ev.get("state_changes") or ()) if isinstance(ch, dict)]
    if not changes:
        return "-"
    parts = []
    for ch in changes:
        obj = {
            "red_block": "红色积木",
            "green_block": "绿色积木",
            "blue_block": "蓝色积木",
        }.get(ch.get("object"), ch.get("object", ""))
        if "void" in ch:
            if "下降" in ch["void"]:
                parts.append(f"{obj}记录标为作废（夹爪在附近下降）")
            else:
                parts.append(f"{obj}记录标为作废（{ch['void']}）")
        elif ch.get("status") == "hidden":
            parts.append(f"{obj}标为不可见（hidden，保留旧坐标）")
        elif ch.get("source") == "inferred":
            parts.append(f"{obj}记为松手推断（inferred）")
        elif ch.get("source") == "observed":
            parts.append(f"{obj}记为观测坐标（observed）")
    return "；".join(parts) if parts else "-"


def memory_overview():
    """第一步开场：展示记忆三类内容与状态条目分工，并嵌入概念图，返回 None。"""
    print("记忆三类内容与分工（experiments/so101/sim/05/state.py、view.py 与 extract.py）")
    print("  三类记忆  状态（当前环境事实与任务进度）· 历史（本回合调用经过）· 经验（跨回合带条件的做法）")
    print("  状态条目  记录位置、来源（observed/inferred/told）、时间、成立条件与是否可见，失效时标为作废（void）")
    print("  三方职责  Harness 存取状态与整理输入，机器人侧维护作废与遮挡，任务侧核对水平偏差")
    _picture("memory_overview.svg")
    return None


class Lab5Session:
    """面向读者的只读渐进会话封装（离线一次跑完存盘 + 只读游标分段查看，交互方法均返回 None）。"""

    def __init__(self, case_name, task, header_lines, *, friendly_error=False,
                 compact_call_ids=None, note_after_until=None,
                 media_on_until=None, media_on_score=None, custom_notes=None):
        self.case_name = case_name
        self._task = task
        self._header_lines = header_lines
        self._friendly_error = friendly_error
        self._compact_call_ids = set(compact_call_ids) if compact_call_ids is not None else None
        self._note_after_until = note_after_until
        self._media_on_until = media_on_until
        self._media_on_score = media_on_score
        self._custom_notes = dict(custom_notes or {})
        self._printed_header = False
        self._finalizer = weakref.finalize(self, task.close)

    def _print_header(self):
        if not self._printed_header:
            for line in self._header_lines:
                print(line)
            self._printed_header = True

    def _row_for_event(self, ev):
        cid = ev.get("call_id", ev["index"])
        note = self._custom_notes.get(cid)
        if note is None:
            note = ev.get("reason", "") if ev["kind"] == "confirm" else _fmt_state_summary(ev)
        return [
            str(cid),
            f"{ev['time']:.2f} s",
            _fmt_action(ev),
            _fmt_status(ev),
            _fmt_reading(ev),
            note,
        ]

    def _print_call_table(self, events):
        calls = [
            ev for ev in events
            if ev["kind"] == "call"
            and (self._compact_call_ids is None or ev.get("call_id", ev["index"]) in self._compact_call_ids)
        ]
        if calls:
            rows = [self._row_for_event(ev) for ev in calls]
            print(_tab_table(["步", "时刻", "动作", "结果", "读数", "状态变化"], rows, [8, 8, 24, 8, 8]))

    def until(self, target):
        """推进只读展示游标到指定调用编号，打印状态变化表并按需嵌入静图，返回 None。"""
        self._print_header()
        chunk = self._task.until(target)
        self._print_call_table(chunk)
        for ev in chunk:
            if ev["kind"] == "confirm":
                verdict = "通过" if ev["achieved"] is True else ("驳回" if ev["achieved"] is False else "未知")
                print(f"确认结果  {ev['time']:.2f} s  {verdict}  {ev['reason']}")
        if self._note_after_until:
            for line in self._note_after_until:
                print(line)
        if self._media_on_until:
            _picture(self._media_on_until)
        return None

    def run(self):
        """从当前游标展示到回合结束，打印结束前确认与结束原因，返回 None。"""
        self._print_header()
        rest, end = self._task.run()
        self._print_call_table(rest)
        for ev in rest:
            if ev["kind"] == "confirm":
                verdict = "通过" if ev["achieved"] is True else ("驳回" if ev["achieved"] is False else "未知")
                print(f"确认结果  {ev['time']:.2f} s  {verdict}  {ev['reason']}")
                if self.case_name == "seed3":
                    print("状态边界  确认内部的 locate 不经过状态更新，不会把绿色积木改写为 hidden")
        if end is not None:
            t_end = float(end.get("time", 0.0))
            if self._friendly_error and end.get("reason") == "error":
                print(f"循环结束  {t_end:.2f} s  error：完成请求已驳回，原录制到此结束、缺少后续决定")
            else:
                print(f"循环结束  {t_end:.2f} s  {end.get('reason', '')}：{end.get('text', '')}")
        return None

    def score(self):
        """调用独立评分器核验最终物理状态并按需嵌入图/视频，返回 None。"""
        verdict = self._task.score()
        print(SCORE_HEADER)
        print(f"  {verdict['text']}")
        if self._media_on_score:
            _picture(self._media_on_score)
        return None

    def show(self, what="all"):
        """打印完整执行记录与状态变动，返回 None。"""
        if what == "end":
            print(json.dumps(self._task.end, ensure_ascii=False))
            return None
        events, end = self._task.show("all")
        print(f"完整执行记录（场景 {self.case_name}，共 {len(events)} 条事件，长度单位 mm）")
        for ev in events:
            cid = ev.get("call_id", ev["index"])
            if ev["kind"] == "confirm":
                verdict = "通过" if ev["achieved"] is True else "驳回"
                print(f"  {cid:>2}  {ev['time']:5.2f} s  confirm(finish)   {verdict}  {ev['reason']}")
            else:
                st_note = _fmt_state_summary(ev)
                extra = f"  [{st_note}]" if st_note != "-" else ""
                print(f"  {cid:>2}  {ev['time']:5.2f} s  {_fmt_action(ev):<18} {_fmt_status(ev):<4} {_fmt_reading(ev)}{extra}")
        if end:
            print(f"  结束  {float(end.get('time', 0.0)):.2f} s  {end.get('reason')}：{end.get('text')}")
        return None

    def close(self):
        if self._finalizer.alive:
            self._finalizer()
        return None


def start(case="seed594", *, relocate="void", retries=0, near=None, centred=None):
    """启动实验 5 的隔离仿真或离线回放会话（离线一次跑完落盘，支持只读游标分段查看）。"""
    if case == "seed594":
        args = [str(SEED_594), "--relocate", relocate, "--retries", str(int(retries))]
        if near is not None:
            args += ["--near", str(float(near))]
        task = Task(run_legacy("05", "run.py", args), task_name="stack")
        policy_zh = {"never": "不重测（never）", "void": "作废后重测（void）", "always": "每次重测（always）"}[relocate]
        ring_mm = round((float(near) if near is not None else 0.075) * 1000.0)
        header = [
            f"代码编排  种子 594（重试 {int(retries)} 次，{policy_zh}，警戒环 20–{ring_mm} mm，长度单位 mm）",
            "提示      本回合已真实跑完存盘，按步骤分段查看（完整记录可调 show('all')）",
        ]
        note_u = None
        media_u = None
        if relocate == "void" and int(retries) == 0 and near is None:
            note_u = ["作废判据  第 5 步结束时绿色积木原中心距夹持点 71.9 mm（落入 20–75 mm 警戒环），标为 void"]
            media_u = "caution_ring_594.png"
        return Lab5Session(
            "seed594",
            task,
            header,
            note_after_until=note_u,
            media_on_until=media_u,
        )

    if case == "seed3":
        args = [str(SEED_3), "replay", "--record", "../04/recorded/seed-3.jsonl"]
        task = Task(run_legacy("05", "run.py", args), task_name="stack")
        rec_wait = _recorded_wait_seconds(task.raw)
        header = [
            f"大模型决策回放  种子 3（复用实验 4 seed-3.jsonl，离线跳过等待模型回复 {rec_wait:.2f} s，长度单位 mm）",
        ]
        return Lab5Session(
            "seed3",
            task,
            header,
            friendly_error=True,
            compact_call_ids={2, 10, 11, 12},
            media_on_score="confirm_seed3.png",
            custom_notes={
                2: "绿色积木记为观测坐标（observed）",
                10: "红色积木记为松手推断（inferred）",
                11: "红色积木更新为观测坐标（observed）",
                12: "未先抬起直接收回，夹指刮偏红色积木",
            },
        )

    if case == "seed43":
        args = [str(SEED_43)]
        if centred is not None:
            args += ["--centred", str(float(centred))]
        task = Task(run_legacy("05", "run.py", args), task_name="stack")
        lim_mm = (float(centred) if centred is not None else 0.013) * 1000.0
        header = [f"代码编排  种子 43（水平偏差上限 {lim_mm:.1f} mm，长度单位 mm）"]
        return Lab5Session("seed43", task, header, compact_call_ids={2, 12, 13, 24, 27, 28})

    raise ValueError(f"不支持的场景：{case!r}（可选：seed594 / seed3 / seed43）")


def compare_594(retries=0):
    """第一步核心对照：种子 594 零重试下 never vs void（与真机复现指南同组命令），返回 None。"""
    retries = int(retries)
    with Task(run_legacy("05", "run.py", [str(SEED_594), "--relocate", "never", "--retries", str(retries)]), task_name="stack") as t_never, \
         Task(run_legacy("05", "run.py", [str(SEED_594), "--relocate", "void", "--retries", str(retries)]), task_name="stack") as t_void:
        _evs_n, end_n = t_never.run()
        evs_v, end_v = t_void.run()
        sc_n, sc_v = t_never.score(), t_void.score()
        off_n = _place_offsets(t_never.raw)[0][2]
        off_v = _place_offsets(t_void.raw)[0][2]
        n_total = _total_tool_calls(t_never.raw)
        v_total = _total_tool_calls(t_void.raw)

        print(f"同一布局对照  种子 594（重试 {retries} 次，只改作废后是否重新定位，长度单位 mm）")
        rows = [
            ["never", "不重测", f"{off_n:.1f}", str(n_total), end_n["reason"], "失败" if not sc_n["passed"] else "成功"],
            ["void", "先重测", f"{off_v:.1f}", str(v_total), end_v["reason"], "成功" if sc_v["passed"] else "失败"],
        ]
        print(_tab_table(["策略", "第 8 步", "偏差", "调用", "结束", "独立评分"], rows, [8, 8, 8, 8, 8]))

        print("作废后重测（void）关键后续步骤")
        sub_rows = []
        for ev in evs_v:
            cid = ev.get("call_id", ev["index"])
            if ev["kind"] == "call" and cid == 8:
                sub_rows.append(["8", f"{ev['time']:.2f} s", "locate(green)", "可见", _fmt_reading(ev), "见作废先重新定位，更新为观测坐标"])
            elif ev["kind"] == "call" and cid == 10:
                sub_rows.append(["10", f"{ev['time']:.2f} s", "move(z=46)", "达成", _fmt_reading(ev), f"按新坐标降到放置高度（偏差 {off_v:.1f}）"])
            elif ev["kind"] == "confirm":
                sub_rows.append([str(cid), f"{ev['time']:.2f} s", "confirm(finish)", "通过", _fmt_reading(ev), "高度达标、水平偏差 0.8 且被盖住"])
        print(_tab_table(["步", "时刻", "动作", "结果", "读数", "现象"], sub_rows, [8, 8, 24, 8, 8]))
        print(SCORE_HEADER)
        print(f"  never：{sc_n['text']}")
        print(f"  void：{sc_v['text']}")
        _picture("compare_594.mp4")
    return None


def _seed4_input_stats():
    """复用 05/show_input.py 实算种子 4 各轮真实纯文本字符数（绝不编造 token 数）。"""
    global _SEED4_STATS_CACHE
    if _SEED4_STATS_CACHE is not None:
        return dict(_SEED4_STATS_CACHE)

    mod = _load_05_module("show_input")
    exp_items = json.loads(EXP_REVIEWED.read_text(encoding="utf-8"))
    lines_plain = [json.loads(l) for l in REC_SEED4.read_text(encoding="utf-8").splitlines() if l.strip()]
    lines_exp = [json.loads(l) for l in REC_SEED4_EXP.read_text(encoding="utf-8").splitlines() if l.strip()]

    t21_r3 = t21_all = t60_r3 = t60_all = 0
    for turn, (_hist, full, short3) in enumerate(mod.inputs(lines_plain, recent=3), start=1):
        if turn == 21:
            t21_r3, t21_all = len(short3), len(full)
        t60_r3, t60_all = len(short3), len(full)

    t21_r12 = t60_r12 = 0
    for turn, (_hist, _full, short12) in enumerate(mod.inputs(lines_plain, recent=12), start=1):
        if turn == 21:
            t21_r12 = len(short12)
        t60_r12 = len(short12)

    exp_t7 = exp_last = 0
    for turn, (_hist, _full, short3) in enumerate(mod.inputs(lines_exp, recent=3, experience=exp_items), start=1):
        if turn == 7:
            exp_t7 = len(short3)
        exp_last = len(short3)

    _SEED4_STATS_CACHE = {
        "turn21_recent3": t21_r3,
        "turn21_recent12": t21_r12,
        "turn21_all": t21_all,
        "turn60_recent3": t60_r3,
        "turn60_recent12": t60_r12,
        "turn60_all": t60_all,
        "exp_turn7_recent3": exp_t7,
        "exp_last_recent3": exp_last,
    }
    return dict(_SEED4_STATS_CACHE)


def _count_dropped_releases(raw_lines):
    """统计持块后松手（set_gripper open）且红色积木未叠在绿色积木上的次数。"""
    dropped = 0
    prev_width = None
    for r in raw_lines:
        if r.get("type") != "tool_call":
            continue
        obs = r.get("observation") or {}
        if (
            r.get("name") == "set_gripper"
            and (r.get("arguments") or {}).get("state") == "open"
            and prev_width is not None
            and 0.028 < prev_width < 0.050
        ):
            blocks = r.get("blocks") or {}
            red = blocks.get("red")
            green = blocks.get("green")
            if red and green:
                stacked_on_green = (
                    red[2] >= green[2] + 0.020
                    and math.dist(red[:2], green[:2]) <= 0.015
                )
                if not stacked_on_green:
                    dropped += 1
        if "gripper_width" in obs:
            prev_width = float(obs["gripper_width"])
    return dropped


def window_compare():
    """第三步前半：实测种子 4 不同历史窗口长度的纯文本字符数与第 21 轮线索视野，返回 None。"""
    with Task(run_legacy("05", "run.py", [str(SEED_4), "replay"]), task_name="stack") as t_plain:
        _evs, end_p = t_plain.run()
        wait_p = _recorded_wait_seconds(t_plain.raw)
        decs_p = _decision_count(t_plain.raw)
        calls_p = _total_tool_calls(t_plain.raw)
        drops_p = _count_dropped_releases(t_plain.raw)
        stats = _seed4_input_stats()

        print("历史窗口长度对照  种子 4（seed-4.jsonl，不含 token 字段，按用户消息纯文本字符数统计）")
        rows = [
            ["21", "状态+最近3步", str(stats["turn21_recent3"]), "18–20", "看不到第 11 步首次落空"],
            ["21", "状态+最近12步", str(stats["turn21_recent12"]), "9–20", "同时看到第 11 与 20 步"],
            ["21", "状态+全部历史", str(stats["turn21_all"]), "1–20", "保留开局至今完整经过"],
            ["60", "状态+最近3步", str(stats["turn60_recent3"]), "57–59", "输入最短但反复在旧坐标松手，积木掉回桌垫"],
            ["60", "状态+最近12步", str(stats["turn60_recent12"]), "48–59", "比全部历史省约四分之三"],
            ["60", "状态+全部历史", str(stats["turn60_all"]), "1–59", "完整保留但随轮次线性增长"],
        ]
        print(_tab_table(["轮次", "配置", "字符", "可见步", "可见范围变化"], rows, [8, 16, 8, 8]))
        print(
            f"回放摘要  最近 3 步共 {decs_p} 次决策（{calls_p} 次调用、{drops_p} 次松手落空），"
            f"离线跳过等待模型回复 {wait_p:.2f} s，以 {end_p['reason']} 结束"
        )
        _picture("input_window.svg")
    return None


def compare_seed4():
    """第三步后半：种子 4 在 --recent 3 下对照无经验与带人工审核经验，返回 None。"""
    with Task(run_legacy("05", "run.py", [str(SEED_4), "replay"]), task_name="stack") as t_plain, \
         Task(run_legacy("05", "run.py", [str(SEED_4), "replay", "--record", "recorded/seed-4-exp.jsonl"]), task_name="stack") as t_exp:
        t_plain.run()
        evs_e, _end_e = t_exp.run()
        sc_p, sc_e = t_plain.score(), t_exp.score()
        wait_p = _recorded_wait_seconds(t_plain.raw)
        wait_e = _recorded_wait_seconds(t_exp.raw)
        decs_p = _decision_count(t_plain.raw)
        decs_e = _decision_count(t_exp.raw)
        calls_p = _total_tool_calls(t_plain.raw)
        calls_e = _total_tool_calls(t_exp.raw)
        confirm_e = _confirm_tool_calls(t_exp.raw)
        drops_p = _count_dropped_releases(t_plain.raw)
        drops_e = _count_dropped_releases(t_exp.raw)
        stats = _seed4_input_stats()

        print("跨回合经验对照  种子 4（历史均裁至最近 3 步，离线回放不计等待模型回复耗时）")
        rows = [
            ["无经验", f"{wait_p:.2f}", str(decs_p), str(calls_p), f"{drops_p} 次", str(stats["turn60_recent3"]),
             "成功" if sc_p["passed"] else "失败"],
            ["有经验", f"{wait_e:.2f}", str(decs_e), str(calls_e), f"{drops_e} 次", str(stats["exp_last_recent3"]),
             "成功" if sc_e["passed"] else "失败"],
        ]
        print(_tab_table(["方案", "录制等待(s)", "决策", "调用", "落空", "末轮字", "独立评分"], rows, [8, 16, 8, 8, 8, 8]))

        print(f"经审核的经验关键步骤（共 {calls_e} 次调用，含结束前确认内部 {confirm_e} 次定位，第 7 轮输入 {stats['exp_turn7_recent3']} 字符）")
        exp_rows = []
        for ev in evs_e:
            cid = ev.get("call_id", ev["index"])
            if ev["kind"] == "call" and cid == 7:
                exp_rows.append(["7", f"{ev['time']:.2f} s", "move(z=60)", "达成", _fmt_reading(ev), "保持原 xy 先竖直抬高，避开绿色积木"])
            elif ev["kind"] == "call" and cid == 8:
                exp_rows.append(["8", f"{ev['time']:.2f} s", "move(z=60)", "达成", _fmt_reading(ev), "水平平移到绿色积木上方（位移 0.0）"])
            elif ev["kind"] == "confirm":
                exp_rows.append([str(cid), f"{ev['time']:.2f} s", "confirm(finish)", "通过", _fmt_reading(ev), "高度达标、水平偏差 0.1 且被盖住"])
        print(_tab_table(["步", "时刻", "动作", "结果", "读数", "现象"], exp_rows, [8, 8, 24, 8, 8]))
        print("验证边界  这份经审核的经验提炼自种子 4，不能单凭这一回合推断对未见布局泛化（留待第 8 章评估）")
        print(SCORE_HEADER)
        print(f"  无经验：{sc_p['text']}")
        print(f"  经审核的经验：{sc_e['text']}")
        _picture("carry_seed4.mp4")
    return None


def hidden_demo(centred=0.010):
    """选做 1：在种子 43 上对比默认 13 mm 与收紧到 10 mm 的水平偏差上限，观察 hidden 状态，返回 None。"""
    centred = float(centred)
    with Task(run_legacy("05", "run.py", [str(SEED_43)]), task_name="stack") as t_def, \
         Task(run_legacy("05", "run.py", [str(SEED_43), "--centred", f"{centred:g}"]), task_name="stack") as t_strict:
        t_def.run()
        evs_s, end_s = t_strict.run()
        sc_d, sc_s = t_def.score(), t_strict.score()
        rows = [
            ["13.0", str(_total_tool_calls(t_def.raw)), f"{t_def.end['time']:.2f} s", "一次过", "成功" if sc_d["passed"] else "失败"],
            [f"{centred * 1000:.1f}", str(_total_tool_calls(t_strict.raw)), f"{end_s['time']:.2f} s", "需重做", "成功" if sc_s["passed"] else "失败"],
        ]
        print(f"水平偏差上限对照  种子 43（默认 13.0 mm vs 收紧至 {centred * 1000:.1f} mm，长度单位 mm）")
        print(_tab_table(["上限", "调用", "耗时", "结果", "独立评分"], rows, [8, 8, 8, 8]))
        print("收紧上限后的关键状态与重新放置步骤")
        step_rows = []
        for ev in evs_s:
            cid = ev.get("call_id", ev["index"])
            if ev["kind"] == "call" and cid == 13:
                step_rows.append(["13", f"{ev['time']:.2f} s", "locate(green)", "不可见", "-", "绿色积木标为 hidden，保留 0.00 s 旧坐标"])
            elif ev["kind"] == "call" and cid == 24:
                step_rows.append(["24", f"{ev['time']:.2f} s", "move(z=46)", "达成", _fmt_reading(ev), "复用 hidden 旧坐标重新放置"])
            elif ev["kind"] == "confirm":
                step_rows.append([str(cid), f"{ev['time']:.2f} s", "confirm(finish)", "通过", _fmt_reading(ev), ev["reason"]])
        print(_tab_table(["步", "时刻", "动作", "结果", "读数", "说明"], step_rows, [8, 8, 24, 8, 8]))
        print(SCORE_HEADER)
        print(f"  收紧至 {centred * 1000:.1f} mm：{sc_s['text']}")
    return None


def near_demo(near=0.05):
    """选做 2：在种子 594 上把警戒环外半径从 75 mm 缩小到 50 mm，检验作废边界，返回 None。"""
    near = float(near)
    s = start("seed594", relocate="void", retries=0, near=near)
    try:
        s.run()
        s.score()
    finally:
        s.close()
    return None


def inspect_input(turn=21):
    """选做 3a：对照种子 4 第 turn 轮 recent=3 与 recent=12 发给大模型的真实纯文本消息，返回 None。"""
    turn = int(turn)
    mod = _load_05_module("show_input")
    lines_plain = [json.loads(l) for l in REC_SEED4.read_text(encoding="utf-8").splitlines() if l.strip()]
    for idx, (_h, _f, s3) in enumerate(mod.inputs(lines_plain, recent=3), start=1):
        if idx == turn:
            print(f"== 第 {turn} 轮：状态 + 最近 3 步（{len(s3)} 字符）==")
            print(s3)
            break
    for idx, (_h, _f, s12) in enumerate(mod.inputs(lines_plain, recent=12), start=1):
        if idx == turn:
            print(f"\n== 第 {turn} 轮：状态 + 最近 12 步（{len(s12)} 字符，仅展示历史片段）==")
            pos = s12.find("已经执行了")
            print(s12[pos:] if pos >= 0 else s12)
            break
    return None


def preview_extract():
    """选做 3b：展示去掉仿真真实坐标 blocks 后发给经验提取器的纯文本摘要（不发网络请求），返回 None。"""
    mod = _load_05_module("extract")
    lines_plain = [json.loads(l) for l in REC_SEED4.read_text(encoding="utf-8").splitlines() if l.strip()]
    body = mod.text_of(lines_plain).splitlines()
    print("== 发给经验提取器的记录（已去掉仿真真实坐标 blocks，节选前 8 行与末 3 行）==")
    for line in body[:8]:
        print(" ", line)
    print("  ……")
    for line in body[-3:]:
        print(" ", line)
    return None


def live_demo(seed=SEED_4):
    """可选在线体验：配置密钥后在线运行带审核经验的种子 4，未配置时打印安全配置提示，返回 None。"""
    has_key, key_name, model_name = _has_live_api_key()
    if not has_key:
        _print_live_config_hint(key_name, model_name)
        return None
    seed = int(seed)
    print(f"在线调用大模型  种子 {seed}（模型 {model_name}，--recent 3 + 经审核的经验，实时逐步运行、不提供 until()）")
    args = [str(seed), "model", "--recent", "3", "--experience", str(EXP_REVIEWED)]
    with Task(run_legacy("05", "run.py", args), task_name="stack") as task:
        _evs, end = task.run()
        sc = task.score()
        wait_s = _recorded_wait_seconds(task.raw)
        decs = _decision_count(task.raw)
        print(f"循环结束  {float(end.get('time', 0.0)):.2f} s  {end.get('reason')}：{end.get('text')}")
        print(f"耗时对照  在线等待大模型 {wait_s:.1f} s（{decs} 次决策），机械臂仿真运动 {float(end.get('time', 0.0)):.1f} s")
        print(SCORE_HEADER)
        print(f"  {sc['text']}")
    return None


def build_assets():
    """在独立临时目录中实跑实验 5 案例，生成 recordings/lab5/ 全部 6 份视觉素材。"""
    from sim.rendering.render_lab5 import render_lab5_assets

    with run_legacy("05", "run.py", ["594", "--relocate", "never", "--retries", "0"]) as r_n, \
         run_legacy("05", "run.py", ["594", "--relocate", "void", "--retries", "0"]) as r_v, \
         run_legacy("05", "run.py", ["3", "replay", "--record", "../04/recorded/seed-3.jsonl"]) as r_3, \
         run_legacy("05", "run.py", ["4", "replay"]) as r_4p, \
         run_legacy("05", "run.py", ["4", "replay", "--record", "recorded/seed-4-exp.jsonl"]) as r_4e:
        return render_lab5_assets(
            out_dir=ASSETS_DIR,
            rec_594_never=r_n.record_path,
            rec_594_void=r_v.record_path,
            rec_seed3=r_3.record_path,
            rec_seed4_plain=r_4p.record_path,
            rec_seed4_exp=r_4e.record_path,
            show_input_counts=_seed4_input_stats(),
        )


CLI_HELP = "实验 5 记忆（离线全主线或指定选做）"
CLI_TASKS = ("hidden", "near", "input", "extract", "live")


def run_lesson(task_name=None):
    """CLI 入口：与 05.ipynb 主线单元格按完全相同顺序与输出逐字节对齐。"""
    if task_name is None:
        memory_overview()
        s594 = start("seed594", relocate="void", retries=0)
        try:
            s594.until(5)
        finally:
            s594.close()
        compare_594(retries=0)
        s3 = start("seed3")
        try:
            s3.until(12)
            s3.run()
            s3.score()
        finally:
            s3.close()
        window_compare()
        compare_seed4()
        return None
    if task_name == "hidden":
        return hidden_demo()
    if task_name == "near":
        return near_demo()
    if task_name == "input":
        return inspect_input()
    if task_name == "extract":
        return preview_extract()
    if task_name == "live":
        return live_demo()
    if task_name == "assets":
        generated = build_assets()
        for k, p in generated.items():
            print(f"生成 {k} ({p.stat().st_size:,} 字节)")
        return None
    raise ValueError(f"未知的 lab5 子任务：{task_name!r}")
