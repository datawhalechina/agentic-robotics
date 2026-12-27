"""SO-101 实验 4（动作发出后，怎么查清结果并应对失败？）教学薄封装层。

默认主线与离线选做均无需 API 密钥：代码编排案例本地实时跑 MuJoCo 仿真，
大模型案例默认离线回放预录决策记录（experiments/so101/sim/04/recorded/），循环、门控、
效果检查与结束前确认仍在本地实时运行。全部底层调用经独立临时目录隔离，
绝不改动或污染仓库中的 experiments/so101/sim/04/、robots/so101/ 或原有旧图目录。
"""
import importlib.util
import json
import math
import os
import subprocess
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
from labs.runner import Task, grade, run_legacy

ASSETS_DIR = RECORDINGS_DIR / "lab4"
REC_DIR_04 = SIM_DIR / "04" / "recorded"
REC_SEED16 = REC_DIR_04 / "seed-16.jsonl"
REC_SEED3 = REC_DIR_04 / "seed-3.jsonl"

_INPUT_CHAR_CACHE = None


def _picture(name):
    """仅在 IPython 内核中嵌入实验 4 视觉素材，供 export_so101.py 零偏差解包。"""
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


def _load_04_helpers():
    """只读加载 experiments/so101/sim/04/decide.py 与 stack_flow.py 构造真实提示词与字符数统计。"""
    _ensure_experiments_on_path()
    dir04 = str(SIM_DIR / "04")

    def _load(name):
        spec = importlib.util.spec_from_file_location(f"_so101_04_{name}", SIM_DIR / "04" / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    prev_decide = sys.modules.get("decide")
    inserted = dir04 not in sys.path
    if inserted:
        sys.path.insert(0, dir04)
    try:
        decide_mod = _load("decide")
        sys.modules["decide"] = decide_mod
        flow_mod = _load("stack_flow")
    finally:
        if prev_decide is None:
            sys.modules.pop("decide", None)
        else:
            sys.modules["decide"] = prev_decide
        if inserted and dir04 in sys.path:
            sys.path.remove(dir04)
    return decide_mod, flow_mod


def _seed16_prompt_bundle(turn):
    """按 04/decide.py 相同口径拼装第 turn 轮发给大模型的纯文本输入，实测字符数。"""
    from robots import so101
    from robots.so101.tools import tools as so101_tools
    from tasks import stack

    decide_mod, flow_mod = _load_04_helpers()
    lines = [json.loads(t) for t in REC_SEED16.read_text(encoding="utf-8").splitlines() if t.strip()]
    decisions = [idx for idx, row in enumerate(lines) if row.get("type") == "decision"]
    if turn < 1 or turn > len(decisions):
        raise ValueError(f"轮次须在 1 到 {len(decisions)} 之间，收到：{turn}")
    before = lines[: decisions[turn - 1]]
    steps = []
    for row in before:
        if row.get("type") == "tool_call" and "within" not in row:
            steps.append({
                "call": {k: row[k] for k in ("id", "name", "arguments")},
                "result": row["result"],
            })
        elif row.get("type") == "confirm" and row.get("achieved") is not True:
            steps.append({
                "call": {"id": row["id"], "name": "finish", "arguments": {"outcome": "done"}},
                "result": {"accepted": False, "reason": row["reason"]},
            })
    view = {
        "instruction": stack.INSTRUCTION,
        "observation": lines[decisions[turn - 1]]["observation"],
        "steps": steps,
    }
    messages, definitions = decide_mod.prompt(view, so101_tools(so101.connect(stack.World(16))), flow_mod.FACTS)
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


def _seed16_char_summary():
    global _INPUT_CHAR_CACHE
    if _INPUT_CHAR_CACHE is None:
        _INPUT_CHAR_CACHE = {
            "t1": _seed16_prompt_bundle(1),
            "t12": _seed16_prompt_bundle(12),
            "t22": _seed16_prompt_bundle(22),
        }
    return _INPUT_CHAR_CACHE


def _recorded_wait_seconds(raw_lines):
    return sum(float(r.get("seconds", 0.0)) for r in raw_lines if r.get("type") == "decision")


def _decision_count(raw_lines):
    return sum(1 for r in raw_lines if r.get("type") == "decision")


def _total_tool_calls(raw_lines):
    return sum(1 for r in raw_lines if r.get("type") == "tool_call")


def _confirm_tool_calls(raw_lines):
    return sum(1 for r in raw_lines if r.get("type") == "tool_call" and r.get("within") == "confirm")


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
    print("  3. 配置完成后调用 lab4.run('llm', 16, mode='live').score()，在线模式实时逐步执行、不提供 until()")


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


class Lab4Session:
    """面向读者的实验 4 会话封装（离线一次运行落盘 + 只读游标分段查看；交互方法均返回 None）。"""

    def __init__(self, agent, seed, task, *, mode="offline", record_name=None,
                 media_on_score=None, preset_kind=None, key_steps_until=None, key_steps_run=None):
        self.agent = agent
        self.seed = seed
        self.mode = mode
        self.record_name = record_name
        self._task = task
        self._media_on_score = media_on_score
        self._preset_kind = preset_kind
        self._key_steps_until = set(key_steps_until) if key_steps_until is not None else None
        self._key_steps_run = set(key_steps_run) if key_steps_run is not None else None
        self._printed_header = False
        self._finalizer = weakref.finalize(self, task.close)

    def _describe_event(self, ev):
        cid = ev.get("call_id", ev["index"])
        if self._preset_kind == "llm16":
            if cid == 6:
                return "未先抬起斜着搬运，撞开绿色积木 32.5"
            if cid == 8:
                return "在旧坐标处松手，红色积木落回桌垫"
            if cid == 10:
                return "收回机械臂并随后报告完成"
            if ev["kind"] == "confirm" and cid == 11:
                return "红色积木不在叠放高度，驳回完成"
            if cid == 12:
                return "读到驳回原因，先重定位红色积木"
            if cid == 13:
                return "接着重定位绿色积木新坐标"
            if cid == 20:
                return "按新坐标松手，红色积木落在上方"
            if ev["kind"] == "confirm" and cid == 22:
                return "高度达标且绿色积木被盖住，放行"
        elif self._preset_kind == "code51_resend":
            if cid == 5:
                return "下降受阻，连续失败 1/3"
            if cid == 6:
                return "原样重发仍受阻，连续失败 2/3"
            if cid == 7:
                return "再次受阻，连续失败 3/3 触及上限"
        elif self._preset_kind == "llm3":
            if cid == 7:
                return "斜着搬运途中把蓝色积木撞到绿色旁"
            if cid == 10:
                return "松手放下，此时红色积木在绿色上方"
            if cid == 12:
                return "未先抬起直接收回，夹指刮偏红色积木 18.0"
            if ev["kind"] == "confirm" and cid == 13:
                return "高度达标且绿色积木被遮住，误判放行"
        if ev["kind"] == "confirm":
            return ev.get("reason", "")
        res = ev.get("result") or {}
        if res.get("accepted") is False:
            return f"门控拒绝：{res.get('reason', '')}"
        if res.get("achieved") is False:
            return res.get("reason", "未达到效果")
        return "正常执行"

    def _row_for_event(self, ev):
        cid = ev.get("call_id", ev["index"])
        return [
            str(cid),
            f"{ev['time']:.2f} s",
            _fmt_action(ev),
            _fmt_status(ev),
            _fmt_reading(ev),
            self._describe_event(ev),
        ]

    def _print_table(self, chunk):
        rows = [self._row_for_event(ev) for ev in chunk]
        print(_tab_table(["步", "时刻", "动作", "结果", "读数", "现象"], rows, [8, 8, 24, 8, 8]))

    def until(self, target):
        """推进只读展示游标到指定事件或里程碑（如 'first_confirm'），返回 None。"""
        chunk = self._task.until(target)
        if not self._printed_header:
            self._printed_header = True
            if self.agent == "llm":
                print(
                    f"大模型决策回放  种子 {self.seed}（{self.record_name}，"
                    "本地实跑循环、门控与确认，长度单位 mm）"
                )
            else:
                print(f"代码编排  种子 {self.seed}（一次跑完存盘，按步骤分段查看，长度单位 mm）")
        shown = [ev for ev in chunk if self._key_steps_until is None or ev["index"] in self._key_steps_until]
        self._print_table(shown or chunk)

        last = chunk[-1] if chunk else None
        if self._preset_kind == "llm16" and last and last["kind"] == "confirm" and last["achieved"] is False:
            print(f"确认驳回  {last['time']:.2f} s  {last['reason']}")
            cs = _seed16_char_summary()
            print(
                f"输入规模  第 1 轮 {cs['t1']['total_chars']} 字符，驳回后第 12 轮增至 {cs['t12']['total_chars']} 字符"
                "（原始录制不含 token 字段，按字符统计）"
            )
        return None

    def run(self):
        """从当前游标展示到回合结束，打印关键步骤与结束原因，返回 None。"""
        from_start = self._task.cursor == 0
        rest, end = self._task.run()
        decisions = _decision_count(self._task.raw)
        total_calls = _total_tool_calls(self._task.raw)
        confirm_calls = _confirm_tool_calls(self._task.raw)
        wait_s = _recorded_wait_seconds(self._task.raw)

        if from_start:
            if self._preset_kind == "code51_resend":
                print("连续失败止损  种子 51（resend=True，下降受阻不换方向，上限 max_failures = 3，长度单位 mm）")
            elif self._preset_kind == "llm3":
                print(
                    f"大模型决策回放  种子 3（{self.record_name}，{decisions} 次决策、"
                    f"离线跳过录制等待 {wait_s:.2f} s，长度单位 mm）"
                )
            else:
                tag = "代码编排" if self.agent == "code" else ("大模型在线运行" if self.mode == "live" else "大模型决策回放")
                print(f"{tag}  种子 {self.seed}（{decisions} 次决策、{total_calls} 次调用，长度单位 mm）")
            shown = [ev for ev in rest if self._key_steps_run is None or ev["index"] in self._key_steps_run]
            if not shown:
                shown = rest if len(rest) <= 8 else (rest[:3] + rest[-3:])
            self._print_table(shown)
        else:
            start_cid = rest[0].get("call_id", rest[0]["index"]) if rest else len(self._task.events)
            end_cid = self._task.events[-1].get("call_id", len(self._task.events))
            if self.agent == "llm":
                print(
                    f"后续第 {start_cid}–{end_cid} 步关键步骤（共 {decisions} 次决策、{total_calls} 次调用含 "
                    f"{confirm_calls} 次确认定位，离线跳过录制等待 {wait_s:.2f} s）"
                )
            else:
                print(f"后续第 {start_cid}–{end_cid} 步关键步骤（完整记录可调 show('all')）")
            shown = [ev for ev in rest if self._key_steps_run is None or ev["index"] in self._key_steps_run]
            self._print_table(shown or rest)

        if end is not None:
            print(f"循环结束  {float(end.get('time', 0.0)):.2f} s  {end.get('reason', '')}：{end.get('text', '')}")
        if self.agent == "llm" and self.mode == "live":
            rob_s = float((end or {}).get("time", 0.0))
            print(f"耗时对照  在线等待大模型 {wait_s:.1f} s（{decisions} 次决策），机械臂仿真运动 {rob_s:.1f} s")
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
        """打印完整执行记录或结束信息，返回 None。"""
        if what == "end":
            print(json.dumps(self._task.end, ensure_ascii=False))
            return None
        events, end = self._task.show("all")
        print(f"种子 {self.seed} 完整教学事件记录（共 {len(events)} 条，长度单位 mm）")
        for ev in events:
            cid = ev.get("call_id", ev["index"])
            if ev["kind"] == "confirm":
                print(f"  {cid:>2}  {ev['time']:5.2f} s  confirm       {_fmt_status(ev)}  {ev['reason']}")
            else:
                print(f"  {cid:>2}  {ev['time']:5.2f} s  {ev['name']:<12}  {_fmt_status(ev)}  {_fmt_reading(ev)}")
        if end:
            print(f"  结束  {end.get('time', 0.0):.2f} s  {end.get('reason')}：{end.get('text')}")
        return None

    def close(self):
        if self._finalizer.alive:
            self._finalizer()
        return None


class _NoopScoredSession:
    """无密钥在线模式占位对象，保证链式 .score() 仍安全返回 None。"""

    def score(self):
        return None

    def close(self):
        return None


def monitor_overview():
    """第一步开场：打印调用三环节与三类检查分工并展示纯概念图，返回 None。"""
    print("监控与确认分工（experiments/so101/sim/04/loop.py 与 experiments/so101/sim/robots/so101/tools.py）")
    print("  调用三环节  请求被受理（accepted）→ 动作执行结束（finished）→ 达到预期效果（achieved）")
    print("  三类检查    单步效果检查（夹爪观测）→ 结束前独立确认（相机定位）→ 回合外独立评分（仿真状态）")
    _picture("monitor_three_links.svg")
    return None


def compare(seed=594, retries=(0, 2)):
    """对比同一布局在不同阶段重试上限下的监控拦截、调用次数与评分结果，返回 None。"""
    seed = int(seed)
    retries = tuple(int(r) for r in retries)
    rows = []
    verdicts = []
    for r_lim in retries:
        with run_legacy("04", "run.py", [str(seed), "--retries", str(r_lim)]) as res:
            task = Task(res, task_name="stack")
            sc = task.score()
            verdicts.append((r_lim, sc))
            total_calls = _total_tool_calls(task.raw)
            top_calls = [x for x in task.raw if x.get("type") == "tool_call" and "within" not in x]
            ver_calls = [x for x in top_calls if "achieved" in x["result"]]
            ok_ver = sum(1 for x in ver_calls if x["result"]["achieved"] is True)
            stages = [x["text"] for x in task.raw if x.get("type") == "decision"]
            restarts = sum(b != "定位" and n == "定位" for b, n in zip(stages, stages[1:]))
            end_r = task.end["reason"]
            end_t = float(task.end["time"])
            if r_lim == 0 and seed == 594:
                red_loc = [x for x in top_calls if x["name"] == "locate" and x["arguments"]["color"] == "red"][-1]
                note = f"9/9 单步达标，红色积木高 {red_loc['result']['z'] * 1000:.1f} 拦误报"
            elif end_r == "give_up":
                note = f"重试 {restarts} 次仍未叠上，主动放弃"
            else:
                note = f"重定位并重试 {restarts} 次后叠好"
            rows.append([
                f"retries={r_lim}",
                f"{total_calls}",
                f"{end_t:.2f} s",
                f"{ok_ver}/{len(ver_calls)}",
                end_r,
                note,
            ])

    print(f"代码编排阶段重试对照  种子 {seed}（长度单位 mm）")
    print(_tab_table(["上限", "调用", "耗时", "单步", "结束", "关键现象"], rows, [16, 8, 8, 8, 8]))
    print(SCORE_HEADER)
    for r_lim, sc in verdicts:
        print(f"  retries={r_lim}：{sc['text']}")
    return None


def start(agent="llm", seed=16, *, mode="offline", retries=2, restart=0,
          move_limit=None, resend=False, max_turns=None, record=None):
    """启动实验 4 隔离会话（离线一次跑完落盘，支持 until -> run -> score 只读分段查看）。"""
    if agent not in ("code", "llm"):
        raise ValueError(f"agent 只支持 'code' 或 'llm'，收到：{agent!r}")
    if mode not in ("offline", "live"):
        raise ValueError(f"mode 只支持 'offline' 或 'live'，收到：{mode!r}")
    seed = int(seed)

    if agent == "llm" and mode == "live":
        print("提示  mode='live' 为实时在线运行，不提供 until() 分段暂停，请直接调用 lab4.run('llm', seed, mode='live').score()")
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
            if not rec_path.is_absolute() and not (SIM_DIR / "04" / rec_path).is_file():
                rec_path = REC_DIR_04 / rec_path.name
            args += ["--record", str(rec_path)]
            rec_label = Path(rec_path).name
        else:
            rec_label = f"seed-{seed}.jsonl"
    else:
        if retries != 2:
            args += ["--retries", str(int(retries))]
        if restart != 0:
            args += ["--restart", str(int(restart))]
        if move_limit is not None:
            args += ["--move-limit", str(float(move_limit))]
        if resend:
            args.append("--resend")
    if max_turns is not None:
        args += ["--max-turns", str(int(max_turns))]

    task = Task(run_legacy("04", "run.py", args), task_name="stack")

    preset_kind = None
    media_on_score = None
    key_u, key_r = None, None
    if agent == "llm" and seed == 16 and rec_label == "seed-16.jsonl" and max_turns is None:
        preset_kind = "llm16"
        media_on_score = "seed16_confirm_recovery.mp4"
        key_u = {6, 8, 10, 11}
        key_r = {12, 13, 20, 22}
    elif agent == "code" and seed == 51 and resend and max_turns is None:
        preset_kind = "code51_resend"
        key_r = {5, 6, 7}
    elif agent == "llm" and seed == 3 and rec_label == "seed-3.jsonl" and max_turns is None:
        preset_kind = "llm3"
        media_on_score = "seed3_confirm_blindspot.png"
        key_r = {7, 10, 12, 13}

    return Lab4Session(
        agent,
        seed,
        task,
        mode=mode,
        record_name=rec_label,
        media_on_score=media_on_score,
        preset_kind=preset_kind,
        key_steps_until=key_u,
        key_steps_run=key_r,
    )


def run(agent="code", seed=51, *, mode="offline", retries=2, restart=0,
        move_limit=None, resend=False, max_turns=None, record=None):
    """运行完整一回合（支持链式 .score()；默认离线隔离运行，可选 mode='live' 在线调用大模型）。"""
    if agent == "llm" and mode == "live":
        has_key, key_name, model_name = _has_live_api_key()
        if not has_key:
            _print_live_config_hint(key_name, model_name)
            return _NoopScoredSession()
        args = [str(int(seed)), "model"]
        if max_turns is not None:
            args += ["--max-turns", str(int(max_turns))]
        print(f"在线调用大模型  种子 {int(seed)}（模型 {model_name}，实时逐步执行，不提供 until()）")
        task = Task(run_legacy("04", "run.py", args), task_name="stack")
        sess = Lab4Session("llm", int(seed), task, mode="live")
        sess.run()
        return sess

    sess = start(
        agent,
        seed,
        mode=mode,
        retries=retries,
        restart=restart,
        move_limit=move_limit,
        resend=resend,
        max_turns=max_turns,
        record=record,
    )
    sess.run()
    return sess


def show_input(turn=12):
    """查看种子 16 第 turn 轮发给大模型的纯文本输入与字符数（默认第 12 轮驳回后输入），返回 None。"""
    bundle = _seed16_prompt_bundle(int(turn))
    print(
        f"第 {int(turn)} 轮大模型纯文本输入（seed-16.jsonl；"
        f"系统 {bundle['sys_chars']} + 用户 {bundle['usr_chars']} + 工具定义 {bundle['tools_chars']} = {bundle['total_chars']} 字符）"
    )
    if int(turn) == 1:
        print("== 系统消息")
        print(bundle["messages"][0]["content"])
    print("== 用户消息")
    print(bundle["messages"][1]["content"])
    return None


def timeout_pair(limit=3.0):
    """第二步对照：相同 3 秒移动时限下，种子 11（0.3 mm 已到位）与种子 602（101.3 mm 停半路），返回 None。"""
    limit = float(limit)
    rows = []
    verdicts = []
    all_timed_out = True
    for seed, default_dur in ((11, "3.10 s"), (602, "4.30 s")):
        with run_legacy("04", "run.py", [str(seed), "--move-limit", f"{limit:g}"]) as res:
            task = Task(res, task_name="stack")
            sc = task.score()
            verdicts.append((seed, sc))
            c8 = [x for x in task.raw if x.get("type") == "tool_call" and x.get("id") == 8][0]
            c9 = [x for x in task.raw if x.get("type") == "tool_call" and x.get("id") == 9][0]
            gp = c8["observation"]["gripper_position"]
            tgt = [c8["arguments"]["x"], c8["arguments"]["y"], c8["arguments"]["z"]]
            err_mm = math.dist(gp, tgt) * 1000.0
            w_mm = c8["observation"]["gripper_width"] * 1000.0
            fin_bool = bool(c8["result"].get("finished"))
            if fin_bool:
                all_timed_out = False
            fin = str(fin_bool).lower()
            ach_val = c8["result"].get("achieved")
            ach = "unknown" if ach_val is None else ("true" if ach_val is True else "false")
            next_z = round(c9["arguments"]["z"] * 1000.0)
            next_act = f"直接下降(z={next_z})" if next_z < 55 else f"再发移动(z={next_z})"
            rows.append([
                f"{seed}",
                default_dur,
                fin,
                f"{err_mm:.1f}",
                ach,
                f"{w_mm:.1f}",
                next_act,
            ])

    if all_timed_out:
        print(f"执行时限对照  move_limit = {limit:g} s（第 8 步搬运超时后均锁关节停稳 0.25 s，长度单位 mm）")
    else:
        print(f"执行时限对照  move_limit = {limit:g} s（第 8 步搬运按当前时限执行并核对位置，长度单位 mm）")
    print(_tab_table(["种子", "默认", "结束", "误差", "达效", "开口", "第 9 步动作"], rows, [8, 8, 8, 8, 8, 8]))
    print(SCORE_HEADER)
    for seed, sc in verdicts:
        print(f"  种子 {seed}：{sc['text']}")
    _picture("timeout_compare.png")
    return None


def occlusion_demo(seed=0):
    """第二步遮挡演示：种子 0 抬离后挡住前视相机，先 rest() 移开遮挡再重定位确认，返回 None。"""
    seed = int(seed)
    with run_legacy("04", "run.py", [str(seed)]) as res:
        task = Task(res, task_name="stack")
        sc = task.score()
        rows = []
        for x in task.raw:
            if x.get("type") == "tool_call" and x.get("id") in (12, 13, 14, 15):
                cid = x["id"]
                t = x["time"]
                name = x["name"]
                args = x.get("arguments") or {}
                r = x["result"]
                if name == "locate":
                    act = f"locate({args['color']})"
                    if "x" in r:
                        st, val = "可见", f"z={r['z'] * 1000:.1f}"
                        note = "收回机械臂后，确认红色积木在叠放高度"
                    else:
                        st, val = "不可见", "-"
                        note = "抬起夹爪挡住视线（未知，不计失败）" if cid == 12 else "绿色积木被盖住，叠放检查通过"
                else:
                    act, st, val, note = "rest()", "完成", "-", "先收回机械臂消除相机遮挡"
                rows.append([str(cid), f"{t:.2f} s", act, st, val, note])

        print(f"相机遮挡与未知结果  种子 {seed}（第 11 步抬离至 75 mm 后进入放置核查，长度单位 mm）")
        print(_tab_table(["步", "时刻", "动作", "结果", "读数", "现象"], rows, [8, 8, 16, 8, 8]))
        print(SCORE_HEADER)
        print(f"  {sc['text']}")
        _picture("seed0_occlusion.png")
    return None


def restart_compare(seed=968):
    """第三步恢复起点对照：种子 968 先重定位（restart=0）vs 跳过重定位（restart=1），返回 None。"""
    seed = int(seed)
    rows = []
    verdicts = []
    for restart, label in ((0, "先重新定位"), (1, "跳过重新定位")):
        args = [str(seed)] if restart == 0 else [str(seed), "--restart", str(restart)]
        with run_legacy("04", "run.py", args) as res:
            task = Task(res, task_name="stack")
            sc = task.score()
            verdicts.append((label, sc))
            total_calls = _total_tool_calls(task.raw)
            end_t = float(task.end["time"])
            end_r = task.end["reason"]
            if restart == 0:
                note = "先重新定位两块积木，6.30 s 落空后第 2 次叠好"
            else:
                c32 = [x for x in task.raw if x.get("type") == "tool_call" and x.get("id") == 32][0]
                w_mm = c32["result"]["width"] * 1000.0
                d_mm = math.dist(c32["observation"]["gripper_position"][:2], c32["blocks"]["red"][:2]) * 1000.0
                note = f"跳过重新定位，第 32 步空位闭合（宽 {w_mm:.1f}，距红色积木 {d_mm:.1f}）"
            rows.append([f"{label}({restart})", f"{total_calls}", f"{end_t:.2f} s", end_r, note])

    print(f"恢复起点对照  种子 {seed}（首次第 6 步闭合推开绿色积木 21.5 mm，6.30 s 落空，长度单位 mm）")
    print(_tab_table(["方式", "调用", "耗时", "结束", "关键现象"], rows, [16, 8, 8, 8]))
    print(SCORE_HEADER)
    for label, sc in verdicts:
        print(f"  {label}：{sc['text']}")
    _picture("seed968_restart_compare.mp4")
    return None


def strict_level(level_mm=0.35, seeds=range(20)):
    """选做 1：仅在隔离临时子进程内存中调窄 LEVEL 容差，观察监控过严的代价（零改动仓库文件），返回 None。"""
    seeds = list(seeds)
    level_m = float(level_mm) / 1000.0
    dir04 = SIM_DIR / "04"
    script = (
        "import json, sys, tempfile\n"
        "from pathlib import Path\n"
        f"sys.path[:0] = [{str(dir04)!r}, {str(SIM_DIR)!r}, {str(_HERE)!r}, {str(EXPERIMENTS)!r}, {str(REPO)!r}]\n"
        "import stack_flow\n"
        "from decide import by_code\n"
        "from loop import run as loop_run\n"
        "from harness.record import Record\n"
        "from robots.so101 import connect\n"
        "from robots.so101 import tools as so101_tools\n"
        "from tasks import stack\n"
        "from labs.runner import grade\n"
        f"stack_flow.LEVEL = {level_m!r}\n"
        f"seeds = {seeds!r}\n"
        "out_rows = []\n"
        "with tempfile.TemporaryDirectory(prefix='so101-lab4-strict-') as td:\n"
        "    for s in seeds:\n"
        "        w = stack.World(s)\n"
        "        rob = connect(w)\n"
        "        od = Path(td) / f's-{s}'\n"
        "        od.mkdir()\n"
        "        rec_p = od / 'record.jsonl'\n"
        "        rec = Record(rec_p, rob.now, robot='so101', task='stack', seed=s)\n"
        "        dec = by_code(stack_flow.stages(False), 2, 0)\n"
        "        end = loop_run(stack.INSTRUCTION, so101_tools.tools(rob), dec, rob.observe, rob.now, rec,\n"
        "                       rules=so101_tools.rules(rob), max_turns=60, confirm=stack_flow.confirm)\n"
        "        (od / 'run.json').write_text(json.dumps({'robot': 'so101', 'task': 'stack', 'seed': s}))\n"
        "        w.save(od / 'final_state.npy')\n"
        "        g = grade('stack', od)\n"
        "        raw = [json.loads(l) for l in rec_p.read_text(encoding='utf-8').splitlines() if l.strip()]\n"
        "        calls = sum(1 for x in raw if x.get('type') == 'tool_call')\n"
        "        rlocs = [x for x in raw if x.get('type') == 'tool_call' and x.get('name') == 'locate' and x.get('arguments', {}).get('color') == 'red' and 'z' in x.get('result', {})]\n"
        "        rz = rlocs[-1]['result']['z'] * 1000.0 if rlocs else 0.0\n"
        "        out_rows.append({'seed': s, 'reason': end['reason'], 'text': end['text'], 'passed': g['passed'], 'calls': calls, 'red_z': round(rz, 2)})\n"
        "print(json.dumps(out_rows, ensure_ascii=False))\n"
    )
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, check=True)
    results = json.loads(done.stdout.strip())
    give_ups = [r for r in results if r["reason"] == "give_up"]
    passed_n = sum(1 for r in results if r["passed"])

    print(
        f"内存调窄高度容差  LEVEL = {level_mm:.2f} mm（默认 5.00 mm，种子 {seeds[0]}–{seeds[-1]} 共 {len(seeds)} 个，"
        "零改动仓库源码）"
    )
    print(f"汇总  done {len(results) - len(give_ups)} 个、give_up {len(give_ups)} 个；独立评分器判成功 {passed_n}/{len(results)} 个")
    if give_ups:
        rows = [
            [
                f"{r['seed']}",
                f"{r['red_z']:.2f}",
                f"{abs(48.0 - r['red_z']):.2f}",
                r["reason"],
                "成功" if r["passed"] else "失败",
                r["text"],
            ]
            for r in give_ups
        ]
        print(_tab_table(["种子", "红高", "差值", "结束", "评分", "退出原因"], rows, [8, 8, 8, 8, 8]))
    return None


def live_demo(seed=16):
    """可选在线体验：若已配密钥则在线运行种子 16；未配密钥时输出配置提示，返回 None。"""
    has_key, key_name, model_name = _has_live_api_key()
    if not has_key:
        _print_live_config_hint(key_name, model_name)
        return None
    sess = run("llm", int(seed), mode="live")
    try:
        sess.score()
    finally:
        sess.close()
    return None


def build_assets():
    """在独立临时目录中实跑实验 4 案例，生成 recordings/lab4/ 全部 6 份视觉素材。"""
    from sim.rendering.render_lab4 import render_lab4_assets

    with run_legacy("04", "run.py", ["968", "--restart", "1"]) as r_skip, \
         run_legacy("04", "run.py", ["968"]) as r_reloc:
        return render_lab4_assets(
            out_dir=ASSETS_DIR,
            rec_968_skip=r_skip.record_path,
            rec_968_reloc=r_reloc.record_path,
        )


CLI_HELP = "实验 4 监控与恢复（离线全主线或指定选做）"
CLI_TASKS = ("strict", "retries", "live")


def run_lesson(task_name=None):
    """CLI 入口：与 04.ipynb 主线单元格按完全相同顺序与输出逐字节对齐。"""
    if task_name is None:
        monitor_overview()
        compare(594, retries=(0, 2))

        llm16 = start("llm", 16)
        try:
            llm16.until("first_confirm")
            llm16.run()
            llm16.score()
        finally:
            llm16.close()

        timeout_pair()
        occlusion_demo(0)

        restart_compare(968)
        s51 = run("code", 51, resend=True)
        try:
            s51.score()
        finally:
            s51.close()

        s3 = run("llm", 3)
        try:
            s3.score()
        finally:
            s3.close()
        return None

    if task_name == "strict":
        return strict_level()
    if task_name == "retries":
        return compare(594, retries=(1, 2))
    if task_name == "live":
        return live_demo(16)
    if task_name == "assets":
        generated = build_assets()
        for k, p in generated.items():
            print(f"生成 {k} ({p.stat().st_size:,} 字节)")
        return None
    raise ValueError(f"未知的 lab4 子任务：{task_name!r}")
