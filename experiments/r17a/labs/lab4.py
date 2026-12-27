"""实验 4。默认在本地回放模型的决定，逐次执行真实的仿真监控与恢复工具。"""
from pathlib import Path
import sys
import tempfile
import unicodedata

HERE = Path(__file__).resolve().parents[1]
SIM = HERE / "sim"
CORE = HERE / "labs" / "core"
for _p in (str(SIM), str(SIM / "penlab"), str(HERE.parent), str(HERE.parents[1]), str(HERE), str(HERE / "labs"), str(CORE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from monitor import LIMIT, RECOVERY_LIMIT
from monitor_run import (
    Episode, LOOK_ONLY_INSTRUCTION, MAIN_INSTRUCTION, RECORDED_KEYS,
    RECORDINGS, SCENES, SEED, recording, write,
)
from monitor_score import STATUS_LABELS, evaluate

MODES = {"replay": "大模型决策回放", "live": "大模型在线决策", "manual": "手动调用",
         "rule": "固定代码检查程序", "wait": "原地等待对照"}
VISION_MODES = {"replay": "大模型看图决策回放", "live": "大模型看图在线决策"}
VERDICT_LABELS = {"normal_height": "高度正常", "high": "笔帽偏高", "unknown": "无法确认"}


def _width(text):
    return sum(2 if unicodedata.east_asian_width(c) in ("F", "W") else 1 for c in str(text))


def _tab_table(headers, rows, stops):
    """Format a borderless column-and-row-header table using 8-char tab stops.

    Tab stops reset cursor alignment at every column so mixed CJK/ASCII fonts
    never accumulate width drift across columns in browsers, JupyterLab or terminals.
    """
    def fmt_row(cells):
        parts = []
        for i, cell in enumerate(cells):
            s = str(cell)
            if i == len(cells) - 1:
                parts.append(s)
            else:
                w = _width(s)
                tabs = max(1, (stops[i] - w + 7) // 8)
                parts.append(s + "\t" * tabs)
        return "".join(parts)

    return "\n".join([fmt_row(headers), *(fmt_row(r) for r in rows)])


def model_seconds(turns):
    return sum(turn["reply"]["seconds"] for turn in turns)


def model_tokens(turns):
    prompt_tok = sum(turn["reply"].get("usage", {}).get("prompt_tokens", 0) for turn in turns)
    completion_tok = sum(turn["reply"].get("usage", {}).get("completion_tokens", 0) for turn in turns)
    return prompt_tok, completion_tok


def picture(name):
    """Show reference figures only in an IPython kernel."""
    ipython = sys.modules.get("IPython")
    if ipython and getattr(ipython.get_ipython(), "kernel", None):
        path = RECORDINGS / name
        if not path.is_file():
            return False
        from IPython.display import Image, SVG, Video, display
        if path.suffix == ".svg":
            figure = SVG(filename=str(path))
        elif path.suffix == ".mp4":
            figure = Video(filename=str(path), embed=True, mimetype="video/mp4",
                           html_attributes="controls playsinline width=520")
        else:
            figure = Image(filename=str(path))
        display(figure, metadata={"r17a": {"file": name}})
        return True
    return False


def invocation(index, call):
    name, args = call["name"], call["arguments"]
    if not name:
        return f"{index}  未收到单个工具调用"
    params = ""
    if name == "realign" and isinstance(args, dict) and args.get("frame") is not None:
        val = args["frame"]
        params = f"frame={val:.2f}" if type(val) in (float, int) else f"frame={val}"
    elif name == "wait" and isinstance(args, dict) and args.get("seconds") is not None:
        params = f"seconds={args['seconds']:.2f}"
    elif name == "finish" and isinstance(args, dict) and args.get("status"):
        params = f"status={args['status']}"
    return f"{index}  {name}({params})"


def feedback(event):
    result = event["result"]
    if "refused" in result:
        return "拒绝，" + result["refused"]
    if "verdict" in result:
        v = result["verdict"]
        label = VERDICT_LABELS.get(v, v)
        if v == "unknown":
            return f"unknown（{label}），{result.get('reason', '证据不足')}"
        return (f"{v}（{label}），笔帽高度 {result['height_mm']:.1f} mm，"
                f"偏离中心 {result['offset_mm']:.1f} mm，偏角 {result['yaw_deg']:.1f}°，"
                f"照片时间 {result['frame']:.2f} 秒")
    if "views" in result:
        return f"照片时间 {result['frame']:.2f} 秒，已附上正面与侧面两张腕部照片"
    if "answer" in result:
        return f"{event['arguments']['question']} 用户回答“{result['answer']}”"
    if "end" in result:
        st = STATUS_LABELS.get(result.get("status"), result.get("status", ""))
        return f"{st}：{result.get('report', '')}"
    if result.get("status") == "waited":
        return f"原地等待 {result['seconds']:.2f} 秒"
    if result.get("status") == "timeout":
        return f"timeout，{result.get('reason', '等待超时')}"
    return f"{result.get('status', '异常')}，{result['reason']}" if "reason" in result else result["status"]


class Task:
    def __init__(self, folder, key, episode, *, show_nocheck=False):
        self.folder, self.key, self.episode = folder, key, episode
        self.show_nocheck = show_nocheck
        self.blocks, self.nocheck = {}, None
        self.result = self.nocheck_result = None

    def _run_nocheck(self):
        ep = self.episode
        self.nocheck = Episode(self.folder / "nocheck", ep.scene_name, ep.instruction,
                               "nocheck", wait=False, seed=ep.seed)
        while not self.nocheck.end:
            self.nocheck.step(lambda *_: None)

    def _advance(self, target, manual=None):
        ep = self.episode
        if target in self.blocks:
            print("\n".join(self.blocks[target]))
        else:
            if ep.end or target <= len(ep.history):
                raise ValueError("这一段没有单独运行过。可重复查看原来的段落，或用 start 新建回合。")
            lines = []

            def emit(line):
                lines.append(line)
                print(line, flush=True)

            def preview(i, est, has_image):
                tag = "，附带双视角腕部图" if has_image else ""
                print(f"   … 即将发起第 {i} 次在线请求（预计输入约 {est:,} tokens{tag}）", flush=True)

            if not ep.history:
                if ep.mode != "manual":
                    emit(f"{SCENES[ep.scene_name]['label']}  {ep.instruction}")
                if self.show_nocheck:
                    self._run_nocheck()
                    emit("4/nocheck 不检查，凭 released 直接汇报：已放好")
                label = {"manual": "manual", "rule": "rule", "wait": "wait"}.get(
                    ep.mode, "vlm" if ep.vision else "llm")
                labels = VISION_MODES if ep.vision else MODES
                emit(f"4/{label:<6}  {labels[ep.mode]}")

            if ep.mode == "wait":
                ep.run_wait_control()
                for idx, event in enumerate(ep.history, 1):
                    emit(invocation(idx, event))
                    emit("   → " + feedback(event))
            else:
                while not ep.end and len(ep.history) < target:
                    try:
                        event = ep.step(lambda i, c: emit(invocation(i, c)), manual,
                                        preview=preview if ep.mode == "live" else None)
                    except BaseException:
                        ep.stream.close()
                        if not ep.end:
                            ep.end = "error"
                            ep.save()
                        raise
                    if event is None and ep.end == "unsupported":
                        emit("   → unsupported，固定代码程序无法识别这条指令。")
                        break
                    emit("   → " + feedback(event))

            if ep.end:
                emit(f"结束原因    {ep.end}")
                if ep.mode == "wait":
                    emit(f"仿真时长    {ep.clock:.2f} 秒")
                elif ep.end != "unsupported":
                    emit(f"决策次数    {len(ep.history)} / {LIMIT}")
                    emit(f"恢复次数    {ep.tools.recoveries} / {RECOVERY_LIMIT}")
                    if ep.mode in ("replay", "live"):
                        emit(f"等待模型    {model_seconds(ep.record['turns']):.2f} 秒")
                        p_tok, c_tok = model_tokens(ep.record["turns"])
                        if p_tok or c_tok:
                            emit(f"模型用量    输入 {p_tok:,} / 输出 {c_tok:,} tokens（共 {p_tok + c_tok:,}）")
                    elif ep.mode == "rule":
                        emit(f"仿真时长    {ep.clock:.2f} 秒")
            self.blocks[target] = lines
            (self.folder / "output.txt").write_text(
                "".join(line + "\n" for block in self.blocks.values() for line in block),
                encoding="utf-8",
            )

        if ep.mode == "replay":
            if self.key == "high" and target in (1, 2):
                picture({1: "check_high.png", 2: "realign.mp4"}[target])
            elif self.key == "frozen" and target == 1:
                picture("check_frozen.png")
            elif self.key == "vision" and ep.end:
                picture("vision_pair.png")

    def until(self, n):
        if self.episode.mode in ("manual", "wait") or type(n) is not int or not 1 <= n <= LIMIT:
            raise ValueError(f"请在非手动模式下指定 1 至 {LIMIT} 的决策次数")
        self._advance(n)

    def run(self):
        if self.episode.mode == "manual":
            raise ValueError("手动模式请用 call 指定工具和参数")
        if self.episode.end and LIMIT not in self.blocks and self.blocks:
            self._advance(next(reversed(self.blocks)))
        else:
            self._advance(LIMIT)

    def call(self, name, **arguments):
        if self.episode.mode != "manual":
            raise ValueError("请用 mode='manual' 新建独立的手动回合")
        self._advance(len(self.episode.history) + 1, dict(name=name, arguments=arguments))

    def show(self, section="realign"):
        """Show focused ('realign') or full ('all') gripper gap records during realign."""
        if section not in (None, "realign", "all"):
            raise ValueError("实验 4 的 show 仅支持默认调用、'realign' 或 'all'")
        gaps = self.episode.tools.realign_gaps
        if not gaps:
            print("本回合尚未执行重新对齐动作。")
            return
        print(f"重新对齐夹爪闭合期共 {len(gaps)} 个动作段（允许范围 13.0–17.0 mm）")
        headers = ["动作", "时间 s", "间距 mm", "状态"]

        def row_for(r):
            status = "正常" if 13.0 <= r["gap_mm"] <= 17.0 else "超限"
            return [r["name"], f"{r['time']:.2f}", f"{r['gap_mm']:.2f}", status]

        if section == "all" or len(gaps) <= 7:
            print(_tab_table(headers, [row_for(r) for r in gaps], (16, 16, 16)))
            return
        mid = gaps[3:-2]
        lo, hi = min(r["gap_mm"] for r in mid), max(r["gap_mm"] for r in mid)
        t0, t1 = mid[0]["time"], mid[-1]["time"]
        mid_row = [f"rotate1–{len(mid)}", f"{t0:.2f}–{t1:.2f}",
                   f"{lo:.2f}–{hi:.2f}", f"全部正常（{len(mid)} 步）"]
        rows = [*(row_for(r) for r in gaps[:3]), mid_row, *(row_for(r) for r in gaps[-2:])]
        print(_tab_table(headers, rows, (16, 16, 16)))

    def score(self):
        ep = self.episode
        self.result = evaluate(ep.folder, self.key)
        write(self.folder / "score.json", self.result)
        pairs = []
        if self.nocheck is not None:
            self.nocheck_result = evaluate(self.nocheck.folder, None)
            pairs.append(("4/nocheck", self.nocheck_result))
        label = {"manual": "4/manual", "rule": "4/rule", "wait": "4/wait"}.get(
            ep.mode, "4/vlm" if ep.vision else "4/llm")
        pairs.append((label, self.result))
        headers = ["组别", "核验", "落底", "动过笔", "真实 mm", "估计 mm", "汇报"]
        rows = []
        for name, r in pairs:
            if r["end"] == "unsupported":
                rows.append([name, "未通过", "—", "—", "—", "—", "unsupported"])
                continue
            ok = "通过" if r["passed"] else ("未通过" if r["passed"] is False else "自评")
            rep = STATUS_LABELS.get(r["reported"], r["reported"] or "—")
            before = "是" if r["before"] else "否"
            final = "是" if r["final"] else "否"
            touched = "是" if r["touched"] else "否"
            th = f"{r['true_final_mm']:.1f}" if r["true_final_mm"] is not None else "—"
            eh = f"{r['est_final_mm']:.1f}" if r["est_final_mm"] is not None else "—"
            rows.append([name, ok, f"{before}→{final}", touched, th, eh, rep])
        text = "独立评分核验\n" + _tab_table(headers, rows, (16, 8, 8, 8, 8, 8))
        (self.folder / "score.txt").write_text(text + "\n", encoding="utf-8")
        print("\n" + text)
        if ep.mode == "wait" and ep.scene_name == "high":
            picture("wait_compare.png")


def start(scene="high", instruction=MAIN_INSTRUCTION, *, mode="replay", wait=True,
          out=None, vision=False, seed=SEED):
    if scene not in SCENES:
        raise ValueError(f"请选择以下场景之一：{'、'.join(SCENES)}")
    if mode not in MODES:
        raise ValueError(f"请选择以下模式之一：{'、'.join(MODES)}")
    key = RECORDED_KEYS.get((scene, instruction, vision))
    if mode == "replay" and not key:
        raise ValueError("未找到离线回放，请选用主线或选做原句，或改用 mode='live' / mode='manual'。")
    if out is None:
        (HERE / "out").mkdir(exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix="lab4-", dir=HERE / "out"))
    else:
        folder = Path(out)
        folder.mkdir(parents=True)
    sub = {"manual": "manual", "rule": "rule", "wait": "wait"}.get(mode, "vlm" if vision else "llm")
    episode = Episode(folder / sub, scene, instruction, mode,
                      key=key, wait=wait, vision=vision, seed=seed)
    show_nocheck = (mode in ("replay", "live") and not vision
                    and scene in ("high", "normal", "frozen") and instruction == MAIN_INSTRUCTION)
    return Task(folder, key, episode, show_nocheck=show_nocheck)


def scene():
    """Show the opening comparison scene in a notebook, or print its path."""
    if not picture("scene.png"):
        print(RECORDINGS / "scene.png")


def summary():
    """Show concise cost & timing summary across main-line cases and fixed code rule."""
    headers = ["情况", "结束", "仿真 s", "等待 s", "恢复", "模型用量（入/出）"]
    rows = []
    for key, label in (("normal", "落底·大模型"), ("high", "卡住·大模型"),
                       ("frozen", "卡帧·大模型")):
        data = recording(key, MAIN_INSTRUCTION)
        turns = data["turns"]
        elapsed = sum(t["times"][1] - t["times"][0] for t in turns)
        p_tok, c_tok = model_tokens(turns)
        rows.append([label, data["end"], f"{elapsed:.2f}", f"{model_seconds(turns):.2f}",
                     f"{data.get('recoveries', 0)}/{RECOVERY_LIMIT}",
                     f"{p_tok + c_tok:,}（{p_tok:,} / {c_tok:,}）"])
    rule = recording("high", MAIN_INSTRUCTION).get("rule")
    if rule:
        r_elapsed = sum(t["times"][1] - t["times"][0] for t in rule["turns"])
        rows.insert(2, ["卡住·固定代码", rule["end"], f"{r_elapsed:.2f}", "0.00",
                        f"{rule.get('recoveries', 0)}/{RECOVERY_LIMIT}", "0"])
    print(_tab_table(headers, rows, (16, 8, 8, 8, 8)))


def run_lesson(key=None, out=None, wait=True):
    """CLI entry matching the Notebook main-line sequence."""
    if key == "summary":
        summary()
        return 0
    if key in ("wait", "rule904"):
        job = start("high", mode="wait" if key == "wait" else "rule",
                    seed=904 if key == "rule904" else SEED, wait=False, out=out)
        job.run()
        job.score()
        return int(not job.result["passed"])
    if key is not None:
        scene_map = {
            "high": ("high", MAIN_INSTRUCTION, False),
            "normal": ("normal", MAIN_INSTRUCTION, False),
            "frozen": ("frozen", MAIN_INSTRUCTION, False),
            "timeout": ("timeout", MAIN_INSTRUCTION, False),
            "look_only": ("high", LOOK_ONLY_INSTRUCTION, False),
            "vision": ("high", LOOK_ONLY_INSTRUCTION, True),
        }
        job = start(*scene_map[key][:2], wait=wait, vision=scene_map[key][2], out=out)
        if key == "high":
            job.until(1)
            job.until(2)
            job.show("realign")
        elif key == "frozen":
            job.until(1)
        job.run()
        job.score()
        return int(not job.result["passed"])

    failed = False
    high = start("high", wait=wait, out=out / "high" if out else None)
    high.until(1)
    normal = start("normal", wait=wait, out=out / "normal" if out else None)
    normal.run()
    normal.score()
    failed |= not normal.result["passed"]
    high.until(2)
    high.show("realign")
    high.run()
    high.score()
    failed |= not high.result["passed"]
    frozen = start("frozen", wait=wait, out=out / "frozen" if out else None)
    frozen.until(1)
    frozen.run()
    frozen.score()
    failed |= not frozen.result["passed"]
    summary()
    return int(failed)
