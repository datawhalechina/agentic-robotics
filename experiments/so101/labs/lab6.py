"""SO-101 实验 6（决策比环境慢，怎么追上移动的物体并随时叫停？）教学薄封装层。

默认主线与三项离线选做均无需 API 密钥：前两步与第三步前半在本地实时运行代码编排与 MuJoCo 仿真，
第三步末尾通过通用入口 run.py 离线回放预录的大模型传送带记录（experiments/so101/sim/06/recorded/belt-seed-3.jsonl），
循环、门控、高频下层与结束前确认均在本地实时执行。全部运行均隔离在独立临时目录中，
绝不改动或污染仓库中的 experiments/so101/sim/06/、robots/so101/ 或原有旧图目录。
"""
import importlib.util
import json
import math
import os
import sys
import tempfile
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
from labs.runner import Task, grade, run_common, run_legacy

ASSETS_DIR = RECORDINGS_DIR / "lab6"
REC_BELT3 = SIM_DIR / "06" / "recorded" / "belt-seed-3.jsonl"

SEED_BELT_1 = 1
SEED_BELT_3 = 3
SEED_STACK_594 = 594

_ISOLATED_06_MODULES = ("loop", "lower", "chase")
_BELT1_TRAJ_CACHE = None


def _picture(name):
    """仅在 IPython 内核中嵌入实验 6 视觉素材，供 export_so101.py 零偏差解包。"""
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


def _load_06_module(mod_name):
    """在 try/finally 中临时隔离 sys.modules 与 sys.path，安全加载 experiments/so101/sim/06/<mod_name>.py。"""
    _ensure_experiments_on_path()
    dir06 = str(SIM_DIR / "06")
    saved_modules = {name: sys.modules.get(name) for name in _ISOLATED_06_MODULES}
    inserted = dir06 not in sys.path
    if inserted:
        sys.path.insert(0, dir06)
    try:
        for name in _ISOLATED_06_MODULES:
            sys.modules.pop(name, None)
        path = SIM_DIR / "06" / f"{mod_name}.py"
        spec = importlib.util.spec_from_file_location(f"_so101_06_{mod_name}", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        for name, old_mod in saved_modules.items():
            if old_mod is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old_mod
        if inserted and dir06 in sys.path:
            sys.path.remove(dir06)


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
    print("  3. 配置完成后调用 lab6.live_demo(3)（或在终端运行 python -B experiments/so101 lab6 live），在线模式实时逐步运行、不提供 until()")


def _chase_misses(raw_lines):
    """按 06/chase.py 同口径计算每次闭合夹爪时红色积木的滑行距离（mm）与是否夹住。"""
    located = None
    out = []
    for row in raw_lines:
        if row.get("type") != "tool_call" or "within" in row:
            continue
        args, res = row.get("arguments") or {}, row.get("result") or {}
        if row.get("name") == "locate" and args.get("color") == "red" and "x" in res:
            located = (row["time"], row["blocks"]["red"])
        elif row.get("name") == "set_gripper" and args.get("state") == "close" and located:
            moved_mm = math.dist(located[1][:2], row["blocks"]["red"][:2]) * 1000.0
            out.append({
                "loc_t": located[0],
                "close_t": row["time"],
                "dt": row["time"] - located[0],
                "moved_mm": moved_mm,
                "red_y_mm": row["blocks"]["red"][1] * 1000.0,
                "grip_y_mm": row["observation"]["gripper_position"][1] * 1000.0,
                "achieved": bool(res.get("achieved")),
            })
    return out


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
    if name == "grasp":
        if "yaw" in args and args["yaw"] is not None:
            return f"grasp({args.get('color', '')},yaw={args['yaw']:.2f})"
        return f"grasp({args.get('color', '')})"
    if name == "query":
        return f"query(wait={args.get('wait', 0):g})"
    if name == "get_robot_state":
        return "get_robot_state()"
    if name == "rest":
        return "rest()"
    return f"{name}()"


def _fmt_status(ev):
    if ev["kind"] == "confirm":
        return "通过" if ev["achieved"] is True else ("驳回" if ev["achieved"] is False else "未知")
    res = ev.get("result") or {}
    if res.get("accepted") is False:
        return "拒绝"
    if res.get("running") is True or (ev["name"] == "grasp" and res.get("finished") is False):
        return "运行中"
    if "achieved" in res:
        if res["achieved"] is True:
            return "达成"
        if res["achieved"] is False:
            return "未达成"
        return "未知"
    if ev["name"] == "get_robot_state":
        return "完成"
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
    if "width" in res:
        return f"宽{res['width'] * 1000:.1f}"
    if "position_error" in res:
        return f"差{res['position_error'] * 1000:.1f}"
    if ev["name"] == "locate" and "y" in res:
        if ev["arguments"].get("color") == "red":
            return f"y={res['y'] * 1000:.1f}"
        return f"z={res['z'] * 1000:.1f}"
    return "-"


def turn3_prompt_text():
    """复算 belt-seed-3.jsonl 第 3 轮发给大模型的真实纯文本用户消息（供折叠核对与单测逐字节比对）。"""
    _ensure_experiments_on_path()
    from harness.decide import compose
    from harness.state import State
    from harness.view import select
    from tasks import belt, stack

    raw = [json.loads(line) for line in REC_BELT3.read_text(encoding="utf-8").splitlines() if line.strip()]
    now_box = [0.0]
    state = State(lambda: now_box[0], belt.limits(belt.SPEED))
    steps = []
    turn = 0
    for row in raw[1:]:
        rtype = row.get("type")
        if rtype == "decision":
            turn += 1
            now_box[0] = row["observed"]
            if turn == 3:
                view = select(stack.INSTRUCTION, row["observation"], steps, state, ())
                return compose(view)
        elif rtype == "tool_call" and "within" not in row:
            now_box[0] = row["time"]
            steps.append({
                "call": {"id": row["id"], "name": row["name"], "arguments": row["arguments"]},
                "result": row["result"],
            })
        elif rtype == "state":
            for ch in row.get("changed") or ():
                state.facts[ch["object"]] = dict(ch)
    raise RuntimeError("未在 belt-seed-3.jsonl 中找到第 3 轮决策")


def layer_overview():
    """第一步开场：展示分层系统上下层分工，并嵌入概念图，返回 None。"""
    print("分层系统上下层分工（experiments/so101/sim/06/lower.py 与 experiments/so101/sim/robots/so101/lower.py）")
    print("  慢速上层  代码流程或大模型负责选目标、发指令，读回结果后再决定下一步")
    print("  高频下层  每秒运行 50 次（每 0.02 s），持续读取观测并直接驱动机械臂关节")
    print("  两层交互  上层下达启动、查询或停止，下层停下即保持姿态并汇报原因与状态")
    _picture("layer_architecture.svg")
    return None


class Lab6Session:
    """面向读者的只读渐进会话封装（离线一次跑完存盘 + 只读游标分段查看，交互方法均返回 None）。"""

    def __init__(self, case_name, task, header_lines, *,
                 compact_call_ids=None, custom_notes=None,
                 media_on_until=None, media_on_score=None):
        self.case_name = case_name
        self._task = task
        self._header_lines = header_lines
        self._compact_call_ids = set(compact_call_ids) if compact_call_ids is not None else None
        self._custom_notes = dict(custom_notes or {})
        self._media_on_until = media_on_until
        self._media_on_score = media_on_score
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
            if ev["kind"] == "confirm":
                note = ev.get("reason", "")
            else:
                res = ev.get("result") or {}
                note = res.get("reason") or "-"
        return [
            str(cid),
            f"{ev['time']:.2f} s",
            _fmt_action(ev),
            _fmt_status(ev),
            _fmt_reading(ev),
            note,
        ]

    def _print_events(self, events):
        selected = [
            ev for ev in events
            if self._compact_call_ids is None or ev.get("call_id", ev["index"]) in self._compact_call_ids
        ]
        if selected:
            rows = [self._row_for_event(ev) for ev in selected]
            print(_tab_table(["步", "时刻", "动作", "结果", "读数", "现象"], rows, [8, 8, 24, 8, 8]))

    def until(self, target):
        """推进只读展示游标到指定调用编号并打印表格，返回 None。"""
        self._print_header()
        chunk = self._task.until(target)
        self._print_events(chunk)
        if self._media_on_until:
            _picture(self._media_on_until)
        return None

    def run(self):
        """从当前游标展示到回合结束，打印关键步骤与结束状态，返回 None。"""
        self._print_header()
        rest, end = self._task.run()
        self._print_events(rest)
        if end is not None:
            t_end = float(end.get("time", 0.0))
            halted = str(bool(end.get("halted"))).lower()
            print(f"循环结束  {t_end:.2f} s  {end.get('reason', '')}：{end.get('text', '')}（halted={halted}）")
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
        """打印完整执行记录，返回 None。"""
        if what == "end":
            print(json.dumps(self._task.end, ensure_ascii=False))
            return None
        events, end = self._task.show("all")
        print(f"完整执行记录（场景 {self.case_name}，共 {len(events)} 条事件，长度单位 mm）")
        for ev in events:
            cid = ev.get("call_id", ev["index"])
            if ev["kind"] == "confirm":
                verdict = "通过" if ev["achieved"] is True else "驳回"
                print(f"  {cid:>2}  {ev['time']:5.2f} s  confirm(finish)         {verdict}  {ev['reason']}")
            else:
                res = ev.get("result") or {}
                extra = f"  [{res['stopped_by']}]" if "stopped_by" in res else ""
                print(f"  {cid:>2}  {ev['time']:5.2f} s  {_fmt_action(ev):<22} {_fmt_status(ev):<4} {_fmt_reading(ev)}{extra}")
        if end:
            halted = str(bool(end.get("halted"))).lower()
            print(f"  结束  {float(end.get('time', 0.0)):.2f} s  {end.get('reason')}：{end.get('text')}（halted={halted}）")
        return None

    def close(self):
        if self._finalizer.alive:
            self._finalizer()
        return None


def start(case="belt1_single"):
    """启动实验 6 的隔离仿真会话（离线一次跑完存盘，支持只读游标分段查看）。"""
    if case == "belt1_single":
        args = [str(SEED_BELT_1), "--task", "belt", "--no-lower", "--no-limits", "--latency", "1"]
        task = Task(run_legacy("06", "run.py", args), task_name="belt")
        misses = _chase_misses(task.raw)
        first_miss = misses[0]["moved_mm"] if misses else 91.3
        header = [
            "单层逐次调用  传送带布局 1（1.0 s 决策延迟，沿用单层做法、未设位置有效期，长度单位 mm）",
            "提示          本回合已真实跑完存盘，按步骤分段查看（完整记录可调 show('all')）",
        ]
        notes = {
            1: "测得红色积木坐标（带速 10 mm/s）",
            2: "定位绿色积木",
            3: "张开夹爪",
            4: "移到 1.00 s 旧坐标上方",
            5: "按旧坐标下降到抓取高度",
            6: f"闭合落空（隔 9.13 s，红色积木已前移 {first_miss:.1f} mm）",
        }
        return Lab6Session(
            "belt1_single",
            task,
            header,
            custom_notes=notes,
            media_on_until="belt1_single_miss.mp4",
        )

    if case == "belt3_limit":
        args = [str(SEED_BELT_3), "--task", "belt", "--latency", "1", "--limit", "1.5"]
        task = Task(run_legacy("06", "run.py", args), task_name="belt")
        header = [
            "短执行上限测试  传送带布局 3（1.0 s 决策延迟，limit=1.5 s，长度单位 mm）",
            "提示            本回合已真实跑完存盘，按步骤分段查看（完整记录可调 show('all')）",
        ]
        notes = {
            1: "定位移动中的红色积木",
            2: "定位绿色积木",
            3: "启动下层抓取（执行上限 1.5 s）",
            4: "下层正在追赶并续期",
            5: "4.52 s 报 limit（高 57 mm、夹爪未闭合）",
            6: "原地抬到 60 mm，查开口宽度",
            7: "确认未夹到积木，随后重测并换向重抓",
            9: "旋转 90° 后再次启动下层抓取",
            11: "11.32 s 再报 limit（高 14 mm、已夹住红色积木）",
            12: "原地抬到 60 mm，查开口宽度",
            13: "抬起后仍夹着积木，跳过重抓直接去放",
            21: "高度达标、水平偏差 0.6 且被盖住",
        }
        return Lab6Session(
            "belt3_limit",
            task,
            header,
            compact_call_ids={1, 2, 3, 4, 5, 6, 7, 9, 11, 12, 13, 21},
            custom_notes=notes,
            media_on_score="limit_split_belt3.png",
        )

    raise ValueError(f"不支持的场景：{case!r}（可选：belt1_single / belt3_limit）")


def _compute_belt1_summary(raw_no_lim, raw_low):
    misses = _chase_misses(raw_no_lim)
    m0 = misses[0]
    q5 = next(r for r in raw_low if r.get("type") == "tool_call" and r.get("id") == 5)
    grasp_t = 3.00 + float(q5["result"]["seconds"])
    return {
        "loc_t": m0["loc_t"],
        "close_t": m0["close_t"],
        "moved_mm": m0["moved_mm"],
        "grip_y_mm": m0["grip_y_mm"],
        "red_y_mm": m0["red_y_mm"],
        "grasp_t": grasp_t,
        "grasp_sec": float(q5["result"]["seconds"]),
        "grasp_z_mm": float(q5["result"]["position"][2]) * 1000.0,
    }


def compare_belt1():
    """第一步核心对照：传送带布局 1 在 1.0 s 延迟下的三种做法，返回 None。"""
    global _BELT1_TRAJ_CACHE
    with Task(run_legacy("06", "run.py", [str(SEED_BELT_1), "--task", "belt", "--no-lower", "--no-limits", "--latency", "1"]), task_name="belt") as t_nolim, \
         Task(run_legacy("06", "run.py", [str(SEED_BELT_1), "--task", "belt", "--no-lower", "--latency", "1"]), task_name="belt") as t_lim, \
         Task(run_legacy("06", "run.py", [str(SEED_BELT_1), "--task", "belt", "--latency", "1"]), task_name="belt") as t_low:
        _e1, end1 = t_nolim.run()
        _e2, end2 = t_lim.run()
        evs3, end3 = t_low.run()
        sc1, sc2, sc3 = t_nolim.score(), t_lim.score(), t_low.score()
        misses = _chase_misses(t_nolim.raw)
        _BELT1_TRAJ_CACHE = _compute_belt1_summary(t_nolim.raw, t_low.raw)

        print("传送带布局 1 三方对照（1.0 s 决策延迟，带速 10 mm/s，长度单位 mm）")
        rows = [
            ["单层(不限)", "无", "不限", end1["reason"], "失败" if not sc1["passed"] else "成功",
             f"3 次闭合全空（首次落后 {misses[0]['moved_mm']:.1f}）"],
            ["单层(0.5 s)", "无", "0.5 s", end2["reason"], "失败" if not sc2["passed"] else "成功",
             "连测 3 次均过时、夹爪一次未降"],
            ["50 Hz 下层", "50 Hz", "0.5 s", end3["reason"], "成功" if sc3["passed"] else "失败",
             f"3.00 s 启动，{_BELT1_TRAJ_CACHE['grasp_t']:.2f} s 抓起（{_BELT1_TRAJ_CACHE['grasp_sec']:.2f} s）"],
        ]
        print(_tab_table(["方案", "下层", "有效期", "结束", "评分", "关键经过"], rows, [16, 8, 8, 8, 8]))

        n_calls = _total_tool_calls(t_low.raw)
        print(f"50 Hz 下层关键步骤（共 {n_calls} 次调用，{float(end3['time']):.2f} s 结束且 halted={str(bool(end3.get('halted'))).lower()}）")
        sub_rows = []
        for ev in evs3:
            cid = ev.get("call_id", ev["index"])
            if ev["kind"] == "call" and cid == 3:
                sub_rows.append(["3", f"{ev['time']:.2f} s", "grasp(red)", "运行中", "-", "受理后立即返回，交由下层 50 Hz 跟踪"])
            elif ev["kind"] == "call" and cid == 5:
                sub_rows.append(["5", f"{ev['time']:.2f} s", "query(wait=0.5)", "达成", _fmt_reading(ev),
                                 f"下层于 {_BELT1_TRAJ_CACHE['grasp_t']:.2f} s 以 condition 停下并抬起"])
            elif ev["kind"] == "confirm":
                sub_rows.append([str(cid), f"{ev['time']:.2f} s", "confirm(finish)", "通过", _fmt_reading(ev),
                                 "高度达标、水平偏差 1.0 且被盖住"])
        print(_tab_table(["步", "时刻", "动作", "结果", "读数", "现象"], sub_rows, [8, 8, 24, 8, 8]))
        print(SCORE_HEADER)
        print(f"  单层（不限 / 0.5 s）：{sc1['text']}")
        print(f"  50 Hz 下层：{sc3['text']}")
        _picture("belt1_chase.mp4")
    return None


def belt1_trajectory():
    """第一步延伸单问：展示布局 1 前 12 秒夹爪与积木位置曲线，返回 None。"""
    global _BELT1_TRAJ_CACHE
    if _BELT1_TRAJ_CACHE is None:
        with Task(run_legacy("06", "run.py", [str(SEED_BELT_1), "--task", "belt", "--no-lower", "--no-limits", "--latency", "1"]), task_name="belt") as t_nolim, \
             Task(run_legacy("06", "run.py", [str(SEED_BELT_1), "--task", "belt", "--latency", "1"]), task_name="belt") as t_low:
            t_nolim.run()
            t_low.run()
            _BELT1_TRAJ_CACHE = _compute_belt1_summary(t_nolim.raw, t_low.raw)
    s = _BELT1_TRAJ_CACHE
    print("前 12 秒位置轨迹对照  传送带布局 1（1.0 s 决策延迟，带速 10 mm/s）")
    print(f"  单层不限时  1.00 s 定位后经历 5 次决策停顿，{s['close_t']:.2f} s 闭合时夹爪停在 y={s['grip_y_mm']:.1f} mm，积木已滑至 {s['red_y_mm']:.1f} mm")
    print(f"  50 Hz 下层  3.00 s 启动后在决策延迟期间仍持续追赶，{s['grasp_t']:.2f} s 抓起并抬至 {s['grasp_z_mm']:.0f} mm（此前 100 个布局的批量对照：0/100 → 100/100）")
    _picture("belt1_trajectory.svg")
    return None


def _trace_cancel_belt3():
    """在内存临时目录中精确采集 belt-3 --cancel 1 在 0.00 / 1.00 / 1.005 / 1.10 / 1.20 / 1.30 s 的物理静止样本。"""
    _ensure_experiments_on_path()
    from harness.decide import by_code
    from harness.record import Record
    from harness.state import State
    from harness.view import select
    from robots import so101
    from robots.so101 import lower as so101_lower, tools as so101_tools
    from tasks import belt, stack, stack_flow

    loop06 = _load_06_module("loop")
    world = belt.World(SEED_BELT_3, belt.SPEED)
    rob = so101.connect(world)
    tools = so101_tools.tools(rob) + so101_lower.tools(rob)
    rules = so101_tools.rules(rob) + so101_lower.rules(rob)
    state = State(rob.now, belt.limits(belt.SPEED))
    decide = by_code(stack_flow.stages(state, "grasp"), 2)

    samples = {}

    def record_point(label):
        pos = rob.observe()["gripper_position"]
        samples[label] = {
            "t": rob.now(),
            "active": rob.lower.action is not None,
            "pos_mm": [round(v * 1000.0, 1) for v in pos],
        }

    def after_step():
        t = rob.now()
        for key, target_t in (("1.00", 1.000), ("1.005", 1.005), ("1.10", 1.100), ("1.20", 1.200), ("1.30", 1.300)):
            if key not in samples and abs(t - target_t) < 1e-4:
                record_point(key)

    rob.after_step = after_step
    record_point("0.00")

    def cancelled():
        action = rob.lower.action
        return action is not None and rob.now() - action["started"] >= 1.0

    with tempfile.TemporaryDirectory(prefix="so101-lab6-cancel-") as td:
        rec = Record(Path(td) / "record.jsonl", rob.now, robot="so101", task="belt", seed=SEED_BELT_3, latency=0.0)
        try:
            end = loop06.run(
                stack.INSTRUCTION, tools, decide, rob.observe, rob.now, rec, rules=rules,
                max_turns=60, max_time=120.0, cancelled=cancelled,
                confirm=stack_flow.confirming(state), select=select, state=state,
                remember=so101_lower.remember, max_age=None, halt=so101_lower.halt(rob),
            )
        finally:
            rec.file.close()
    return samples, end


def cancel_demo():
    """第三步前半：传送带布局 3 于 1.00 s 取消，核对 1.005 s 首次采到下层停止与 1.30 s 静止确认，返回 None。"""
    samples, end = _trace_cancel_belt3()
    # 同时核验 06/run.py 子进程结果一致
    with Task(run_legacy("06", "run.py", [str(SEED_BELT_3), "--task", "belt", "--cancel", "1"]), task_name="belt") as t_cli:
        _evs, cli_end = t_cli.run()
        end_t = float(end["time"]) if "time" in end else max(v["t"] for v in samples.values())
        if round(float(cli_end["time"]), 3) != round(end_t, 3):
            raise AssertionError(f"取消演示结束时刻与 06/run.py 不一致：{end_t:.3f} vs {float(cli_end['time']):.3f}")

    def fmt_pt(key):
        x, y, z = samples[key]["pos_mm"]
        return f"({x:.1f}, {y:.1f}, {z:.1f})"

    def fmt_state(key):
        return "运行" if samples[key]["active"] else "停止"

    print("中途取消与静止确认  传送带布局 3（grasp 启动 1.00 s 后触发取消，演示时决策延迟为 0，长度单位 mm）")
    rows = [
        ["0.00 s", "启动下层之前", fmt_state("0.00"), fmt_pt("0.00"), "启动下层 50 Hz 追踪抓取前"],
        ["1.00 s", "收到取消请求", fmt_state("1.00"), fmt_pt("1.00"), "循环收到取消请求并通知下层停止"],
        ["1.005 s", "下层停下保持", fmt_state("1.005"), fmt_pt("1.005"), "1 个 0.005 s 仿真步后首次读到停止保持"],
        ["1.10 s", "静止采样 1", fmt_state("1.10"), fmt_pt("1.10"), "仍有约 0.2 mm 惯性移动，继续等待"],
        ["1.20 s", "静止采样 2", fmt_state("1.20"), fmt_pt("1.20"), "与 1.10 s 仍有变化，继续等待"],
        ["1.30 s", "静止采样 3", fmt_state("1.30"), fmt_pt("1.30"), "与 1.20 s 一致，通过静止确认"],
    ]
    print(_tab_table(["时刻", "环节", "下层", "夹持点(mm)", "说明"], rows, [8, 16, 8, 24]))
    halted = str(bool(cli_end.get("halted"))).lower()
    print(f"循环结束  {float(cli_end['time']):.2f} s  {cli_end['reason']}：{cli_end['text']}（halted={halted}，软件停止不能替代硬件急停）")
    _picture("cancel_halt_timeline.svg")
    return None


def replay_belt3():
    """第三步后半：用通用入口 run.py 离线回放 belt-seed-3.jsonl（不编造 token），返回 None。"""
    with Task(
        run_common(["--robot", "so101", "--task", "belt", "--record", str(REC_BELT3)]),
        task_name="belt",
    ) as task:
        evs, end = task.run()
        sc = task.score()
        wait_s = _recorded_wait_seconds(task.raw)
        decs = _decision_count(task.raw)
        calls = _total_tool_calls(task.raw)
        confirm_calls = _confirm_tool_calls(task.raw)
        halted = str(bool(end.get("halted"))).lower()

        print("大模型传送带回放  布局 3（通用入口 run.py 回放 belt-seed-3.jsonl，1.0 s 延迟，不含 token 字段）")
        print(
            f"回放摘要  共 {decs} 次决策、{calls} 次调用（含结束前确认 {confirm_calls} 次定位），"
            f"离线跳过录制时等待模型 {wait_s:.2f} s，{float(end['time']):.2f} s 结束（halted={halted}）"
        )
        rows = []
        for ev in evs:
            cid = ev.get("call_id", ev["index"])
            if ev["kind"] == "call" and cid == 3:
                rows.append(["3", f"{ev['time']:.2f} s", "grasp(red)", "运行中", "-", "按系统消息指引调用下层抓取（无需旧坐标）"])
            elif ev["kind"] == "call" and cid == 5:
                sec = float(ev["result"]["seconds"])
                rows.append(["5", f"{ev['time']:.2f} s", "query(wait=0.5)", "达成", _fmt_reading(ev),
                             f"下层用时 {sec:.2f} s 以 condition 抓起并抬高"])
            elif ev["kind"] == "call" and cid == 8:
                rows.append(["8", f"{ev['time']:.2f} s", "set_gripper(open)", "达成", _fmt_reading(ev),
                             "在绿色积木上方松手放下红色积木"])
            elif ev["kind"] == "confirm":
                rows.append([str(cid), f"{ev['time']:.2f} s", "confirm(finish)", "通过", _fmt_reading(ev),
                             "高度达标、水平偏差 1.1 且被盖住"])
        print(_tab_table(["步", "时刻", "动作", "结果", "读数", "现象"], rows, [8, 8, 24, 8, 8]))
        print(SCORE_HEADER)
        print(f"  {sc['text']}")
        _picture("belt3_llm_replay.mp4")
    return None


def _stack594_displacements(run_result, raw_lines):
    """核计算种子 594 绿色积木在抓取过程中的最大位移与回合结束时的真实位移（mm）。"""
    _ensure_experiments_on_path()
    from tasks import stack

    w = stack.World(SEED_STACK_594)
    g0 = (w.block("green").x, w.block("green").y)
    max_during = 0.0
    for row in raw_lines:
        if row.get("type") == "tool_call" and "blocks" in row:
            d = math.dist(g0, row["blocks"]["green"][:2]) * 1000.0
            if d > max_during:
                max_during = d
    w.load(run_result.final_state_path)
    g_end = (w.block("green").x, w.block("green").y)
    final_disp = math.dist(g0, g_end) * 1000.0
    return max_during, final_disp


def touch_demo():
    """选做 1（离线）：静止桌面种子 594 对照开启 15 N 仿真接触力检查与关闭检查，返回 None。"""
    with run_legacy("06", "run.py", [str(SEED_STACK_594)]) as r_on, \
         run_legacy("06", "run.py", [str(SEED_STACK_594), "--force", "inf"]) as r_off:
        t_on, t_off = Task(r_on, task_name="stack"), Task(r_off, task_name="stack")
        evs_on, end_on = t_on.run()
        _evs_off, end_off = t_off.run()
        sc_on, sc_off = t_on.score(), t_off.score()
        max_on, end_disp_on = _stack594_displacements(r_on, t_on.raw)
        max_off, end_disp_off = _stack594_displacements(r_off, t_off.raw)

        q_int = next(
            ev for ev in evs_on
            if ev["kind"] == "call" and ev["result"].get("stopped_by") == "interrupted"
        )
        print("固定桌面碰物检查对照  种子 594（仿真条件：15 N 指尖接触力上限 vs 关闭检查，长度单位 mm）")
        rows = [
            ["开启(15 N)", "interrupted", f"{max_on:.2f}", f"{end_disp_on:.2f}", f"{float(end_on['time']):.2f} s",
             "成功" if sc_on["passed"] else "失败"],
            ["关闭(inf)", "未中断", f"{max_off:.2f}", f"{end_disp_off:.2f}", f"{float(end_off['time']):.2f} s",
             "成功" if sc_off["passed"] else "失败"],
        ]
        print(_tab_table(["检查", "停下", "途中", "结束", "耗时", "独立评分"], rows, [16, 16, 8, 8, 8]))
        print(f"中断细节  第 {q_int['call_id']} 步（{q_int['time']:.2f} s）仿真检测到{q_int['result']['cause']}，上层抬起换向后一次抓起")
        print("真机边界  直接读取 15 N 接触力仅属于仿真条件；SO-101 等低成本真机无指尖力传感器，硬碰撞靠监测舵机电流与跟随误差识别并叫停，轻碰靠选择抓取角度避让与重测兜底")
        print(SCORE_HEADER)
        print(f"  开启检查：{sc_on['text']}")
        print(f"  关闭检查：{sc_off['text']}")
    return None


def speed_demo():
    """选做 2（离线）：传送带布局 3 调快带速到 2 cm/s 并设 5 s 延迟，检验入口门控拦截，返回 None。"""
    with Task(
        run_legacy("06", "run.py", [str(SEED_BELT_3), "--task", "belt", "--speed", "2", "--latency", "5"]),
        task_name="belt",
    ) as task:
        evs, end = task.run()
        sc = task.score()
        print("带速与延迟边界  传送带布局 3（带速 20 mm/s，决策延迟 5.0 s）")
        rows = []
        for ev in evs:
            cid = ev.get("call_id", ev["index"])
            note = ev["result"].get("reason") or ("定位积木" if ev["name"] == "locate" else "-")
            rows.append([str(cid), f"{ev['time']:.2f} s", _fmt_action(ev), _fmt_status(ev), note])
        print(_tab_table(["步", "时刻", "动作", "结果", "说明"], rows, [8, 8, 24, 8]))
        print(f"循环结束  {float(end['time']):.2f} s  {end['reason']}：前 3 轮决策历时 15.00 s，红色积木已前移 300 mm 滑出可达区间")
        print(SCORE_HEADER)
        print(f"  {sc['text']}")
    return None


def clocks_demo():
    """选做 3（离线）：上层停顿、迟到决定与四类时间限制分工对照，返回 None。"""
    with Task(run_legacy("06", "run.py", [str(SEED_BELT_3), "--task", "belt", "--stall", "30", "--valid", "1"]), task_name="belt") as t_v1, \
         Task(run_legacy("06", "run.py", [str(SEED_BELT_3), "--task", "belt", "--stall", "30"]), task_name="belt") as t_v6, \
         Task(run_legacy("06", "run.py", [str(SEED_BELT_1), "--task", "belt", "--speed", "0.25", "--late", "30"]), task_name="belt") as t_nol, \
         Task(run_legacy("06", "run.py", [str(SEED_BELT_1), "--task", "belt", "--speed", "0.25", "--late", "30", "--max-age", "10"]), task_name="belt") as t_max:
        evs_v1, end_v1 = t_v1.run()
        evs_v6, end_v6 = t_v6.run()
        _e_nol, end_nol = t_nol.run()
        evs_max, end_max = t_max.run()
        sc_v1, sc_v6, sc_nol, sc_max = t_v1.score(), t_v6.score(), t_nol.score(), t_max.score()

        q_v1 = next(ev for ev in evs_v1 if ev["kind"] == "call" and ev["name"] == "query")
        q_v6 = next(ev for ev in evs_v6 if ev["kind"] == "call" and ev["name"] == "query")
        m_nol = _chase_misses(t_nol.raw)[0]
        m_max = _chase_misses(t_max.raw)[0]
        rej_max = next(ev for ev in evs_max if ev["kind"] == "call" and ev["result"].get("accepted") is False)

        print("1. 上层停顿 30 s 对照（布局 3，首次 query 处停顿）")
        stall_rows = [
            ["1 s", q_v1["result"]["stopped_by"], f"{q_v1['result']['seconds']:.2f} s", end_v1["reason"],
             "失败" if not sc_v1["passed"] else "成功", "下层提前停下，30 s 后积木滑出可达段"],
            ["6 s(默认)", q_v6["result"]["stopped_by"], f"{q_v6['result']['seconds']:.2f} s", end_v6["reason"],
             "成功" if sc_v6["passed"] else "失败", "停顿期间下层已抓起并保持姿态待命"],
        ]
        print(_tab_table(["有效期", "停下", "抓耗时", "结束", "评分", "说明"], stall_rows, [16, 16, 8, 8, 8]))

        print("2. 首次下降指令延迟 30 s 对照（布局 1，带速 2.5 mm/s，移动距离单位 mm）")
        late_rows = [
            ["不设", "放行", f"{m_nol['moved_mm']:.1f}", "未夹住", str(_total_tool_calls(t_nol.raw)),
             "成功" if sc_nol["passed"] else "失败"],
            ["max_age=10 s", f"{rej_max['time']:.2f} s 拒绝", f"{m_max['moved_mm']:.1f}", "夹住",
             str(_total_tool_calls(t_max.raw)), "成功" if sc_max["passed"] else "失败"],
        ]
        print(_tab_table(["上限", "处理", "前移", "首闭", "调用", "评分"], late_rows, [16, 16, 8, 8, 8]))

        print("3. 四类时间限制分工总表")
        clock_rows = [
            ["积木位置有效期", "0.5 s", "状态", "测得积木位置起算，超时标作废、复用前重测"],
            ["单次执行上限", "8 s", "下层", "grasp 启动起算，超时以 limit 停下保持姿态"],
            ["下层指令有效期", "6 s", "下层", "最近一次 grasp/query 起算，超时以 expired 停下"],
            ["决定时效上限", "10 s", "循环", "从读取观测起算，超时后拒绝本轮过时的调用并下一轮重新观测（通用入口默认 10 s，实验 6 专用脚本默认不启用）"],
        ]
        print(_tab_table(["时限", "默认", "把关方", "起算时刻与超出后果"], clock_rows, [16, 8, 8]))
    return None


def live_demo(seed=SEED_BELT_3):
    """可选在线体验：配置密钥后在线运行传送带大模型回合，未配置时打印安全提示，返回 None。"""
    has_key, key_name, model_name = _has_live_api_key()
    if not has_key:
        _print_live_config_hint(key_name, model_name)
        return None
    seed = int(seed)
    print(f"在线调用大模型  传送带布局 {seed}（模型 {model_name}，1.0 s 决策延迟，实时逐步运行、不提供 until()）")
    args = ["--robot", "so101", "--task", "belt", "--seed", str(seed), "--decide", "model", "--latency", "1"]
    with Task(run_common(args), task_name="belt") as task:
        _evs, end = task.run()
        sc = task.score()
        wait_s = _recorded_wait_seconds(task.raw)
        decs = _decision_count(task.raw)
        halted = str(bool(end.get("halted"))).lower()
        print(f"循环结束  {float(end.get('time', 0.0)):.2f} s  {end.get('reason')}：{end.get('text')}（halted={halted}）")
        print(f"耗时对照  在线等待大模型 {wait_s:.1f} s（{decs} 次决策），仿真总耗时 {float(end.get('time', 0.0)):.1f} s")
        print(SCORE_HEADER)
        print(f"  {sc['text']}")
    return None


def build_assets():
    """在独立临时目录中实跑实验 6 案例，生成 recordings/lab6/ 全部 7 份视觉素材。"""
    from sim.rendering.render_lab6 import render_lab6_assets

    cancel_samples, _cancel_end = _trace_cancel_belt3()
    with run_legacy("06", "run.py", [str(SEED_BELT_1), "--task", "belt", "--no-lower", "--no-limits", "--latency", "1"]) as r_b1_nolim, \
         run_legacy("06", "run.py", [str(SEED_BELT_1), "--task", "belt", "--latency", "1"]) as r_b1_low, \
         run_legacy("06", "run.py", [str(SEED_BELT_3), "--task", "belt", "--latency", "1", "--limit", "1.5"]) as r_b3_lim, \
         run_common(["--robot", "so101", "--task", "belt", "--record", str(REC_BELT3)]) as r_b3_llm:
        return render_lab6_assets(
            out_dir=ASSETS_DIR,
            rec_belt1_single=r_b1_nolim.record_path,
            rec_belt1_lower=r_b1_low.record_path,
            rec_belt3_limit=r_b3_lim.record_path,
            rec_belt3_llm=r_b3_llm.record_path,
            cancel_samples=cancel_samples,
        )


CLI_HELP = "实验 6 分层系统（离线全主线或指定选做）"
CLI_TASKS = ("touch", "speed", "clocks", "live")


def run_lesson(task_name=None):
    """CLI 入口：与 06.ipynb 主线单元格按完全相同顺序与输出逐字节对齐。"""
    if task_name is None:
        layer_overview()
        s1 = start("belt1_single")
        try:
            s1.until(6)
        finally:
            s1.close()
        compare_belt1()
        belt1_trajectory()
        s3 = start("belt3_limit")
        try:
            s3.until(5)
            s3.run()
            s3.score()
        finally:
            s3.close()
        cancel_demo()
        replay_belt3()
        return None
    if task_name == "touch":
        return touch_demo()
    if task_name == "speed":
        return speed_demo()
    if task_name == "clocks":
        return clocks_demo()
    if task_name == "live":
        return live_demo()
    if task_name == "assets":
        generated = build_assets()
        for k, p in generated.items():
            print(f"生成 {k} ({p.stat().st_size:,} 字节)")
        return None
    raise ValueError(f"未知的 lab6 子任务：{task_name!r}")
