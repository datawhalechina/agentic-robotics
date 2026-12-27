"""实验 6。默认在本地回放模型的决定，以 500 Hz 持续推进真实仿真与分层控制。"""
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

from layered import (
    CTRL_DT, LIMIT, MAIN_INSTRUCTION, RECOVERY_LIMIT, STATUS_LABELS,
    STORE_CONTRACT,
)
from layered_run import (
    Episode, RECORDED_KEYS, RECORDINGS, SCENES, SEED, delay_sweep_table,
    recording, run_hold_comparison, write,
)
from layered_score import evaluate

MODES = {
    "replay": "大模型决策回放",
    "live": "大模型在线决策",
    "manual": "手动调用",
    "code": "固定代码程序",
    "nocheck": "关闭执行中检查",
}
VISION_MODES = {"replay": "大模型看图决策回放", "live": "大模型看图在线决策"}
SCENE_HEADERS = {
    "overlap": "大模型决策回放（抬起后提前请求）",
    "stall": "上层失去连接（中断 8.0 秒）",
    "bump": "途中被碰（翻转时外力碰偏紫笔）",
}


def _width(text):
    return sum(2 if unicodedata.east_asian_width(c) in ("F", "W") else 1 for c in str(text))


def _tab_table(headers, rows, stops):
    """Format a borderless table using 8-char tab stops (zero drift across browser & terminal)."""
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


def model_seconds(record):
    total = sum(t["reply"]["seconds"] for t in record["turns"])
    total += sum(t["discarded_reply"]["seconds"] for t in record["turns"] if "discarded_reply" in t)
    return total


def idle_seconds(record):
    return sum(w.get("idle_s", 0.0) for w in record.get("wait_windows", []))


def between_pen_waits(record):
    """Count intermediate store turns (after pen 1) where the arm waited idle."""
    seen_first_store = False
    count = 0
    for w in record.get("wait_windows", []):
        if w.get("discarded"):
            continue
        cname = (w.get("call") or {}).get("name")
        if cname == "store":
            if seen_first_store and w.get("idle_s", 0.0) > 0.01:
                count += 1
            seen_first_store = True
    return count


def model_tokens(record):
    p = sum(t["reply"].get("usage", {}).get("prompt_tokens", 0) for t in record["turns"])
    c = sum(t["reply"].get("usage", {}).get("completion_tokens", 0) for t in record["turns"])
    for t in record["turns"]:
        if "discarded_reply" in t:
            u = t["discarded_reply"].get("usage", {})
            p += u.get("prompt_tokens", 0)
            c += u.get("completion_tokens", 0)
    return p, c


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


def _short_call(call):
    name, args = call["name"], call["arguments"]
    if not name:
        return "未收到单个工具调用"
    if name == "store" and isinstance(args, dict):
        parts = [str(args.get("pen", ""))]
        if "limit_s" in args:
            parts.append(f"limit_s={args['limit_s']}")
        if "stop_at" in args:
            parts.append(f"stop_at={args['stop_at']}")
        return f"store({', '.join(parts)})"
    if name == "finish" and isinstance(args, dict) and args.get("status"):
        return f"finish({args['status']})"
    return f"{name}()"


def format_turn(index, event, overlapped=False):
    """Compact single-line output for normal turns; expanded lines for stops/refusals."""
    head = f"{index}  {_short_call(event)}"
    tag = "（提前决定）" if overlapped else ""
    res = event["result"]

    if "refused" in res:
        return f"{head}{tag}\n   → 拒绝，{res['refused']}"
    if res.get("mode") == "holding_check":
        st = "在夹爪里" if res["held_confirmed"] else "未确认持笔"
        sd = "已完全停下" if res["settled"] else "仍在减速"
        return f"{head} → {res['pen']}{st}（开度 {res['gap_mm']:.2f} mm，{sd}）"
    if "empty" in res:
        if "pens" in res:
            return f"{head} → 空位 {res['empty']}，桌上 {'、'.join(res['pens'])}"
        return f"{head} → 空位 {res['empty']}（已附笔盒与桌面照片）"
    if "answer" in res:
        return f"{head} → 用户回答“{res['answer']}”"
    if "end" in res:
        st = STATUS_LABELS.get(res.get("status"), res.get("status", ""))
        return f"{head} → {st}"

    status = res.get("status", "异常")
    if status == "released":
        return f"{head} → released，{res['slot']} 号位{tag}"

    note = res.get("note", "").replace("控制层立即停下", "发出停止指令")
    lines = [
        f"{head}{tag}",
        f"   → {status}，停在{res.get('stage', '?')}（开度 {res.get('gap_mm', 0):.2f} mm，{note}）",
    ]
    if "discarded_reply" in res:
        dc = res["discarded_reply"]["call"]
        dc_s = f"{dc['name']}({dc['arguments'].get('pen', '')})" if dc.get("name") else "空"
        lines.append(f"   × 提前回复 {dc_s} 已作废")
    return "\n".join(lines)


class Task:
    def __init__(self, folder, key, episode):
        self.folder, self.key, self.episode = folder, key, episode
        self.blocks = {}
        self.result = None
        self.unchecked_result = None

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
                tag = "，附带笔盒与桌面照片" if has_image else ""
                print(f"   … 即将发起第 {i} 次在线请求（预计输入约 {est:,} tokens{tag}）", flush=True)

            if not ep.history:
                label = {"manual": "manual", "code": "code", "nocheck": "nocheck"}.get(
                    ep.mode, "vlm" if ep.vision else ep.scene_name)
                if ep.mode == "replay" and not ep.vision and ep.scene_name == "serial":
                    emit(f"{SCENES[ep.scene_name]['label']}  {ep.instruction}")
                    emit(f"6/{label:<7} {MODES[ep.mode]}")
                elif ep.mode == "replay" and not ep.vision and ep.scene_name in SCENE_HEADERS:
                    emit(f"6/{label:<7} {SCENE_HEADERS[ep.scene_name]}")
                else:
                    if ep.mode != "manual":
                        emit(f"{SCENES[ep.scene_name]['label']}  {ep.instruction}")
                    labels = VISION_MODES if ep.vision else MODES
                    emit(f"6/{label:<7} {labels[ep.mode]}")

            while not ep.end and len(ep.history) < target:
                overlapped_flag = [False]
                try:
                    event = ep.step(
                        lambda _i, _c, ov: overlapped_flag.__setitem__(0, ov),
                        manual,
                        preview=preview if ep.mode == "live" else None,
                    )
                except BaseException:
                    ep.sim.close()
                    if not ep.end:
                        ep.end = "error"
                        ep.save()
                    raise
                emit(format_turn(len(ep.history), event, overlapped_flag[0]))

            if ep.end:
                if ep.mode in ("replay", "live"):
                    extras = []
                    if ep.discarded:
                        extras.append(f"作废 {ep.discarded} 次")
                    if ep.recoveries:
                        extras.append(f"恢复 {ep.recoveries}/{RECOVERY_LIMIT}")
                    extra_s = ("，" + "，".join(extras)) if extras else ""
                    emit(f"仿真 {ep.clock:.2f} 秒，原地等待 {idle_seconds(ep.record):.2f} 秒{extra_s}")
                    p_tok, c_tok = model_tokens(ep.record)
                    if p_tok or c_tok:
                        emit(f"模型用量 {p_tok + c_tok:,} tokens（输入 {p_tok:,}，输出 {c_tok:,}）")
                else:
                    emit(f"结束 {ep.end}，调用 {len(ep.history)}/{LIMIT}，恢复 {ep.recoveries}/{RECOVERY_LIMIT}，仿真 {ep.clock:.2f} 秒")
            self.blocks[target] = lines
            (self.folder / "output.txt").write_text(
                "".join(line + "\n" for block in self.blocks.values() for line in block),
                encoding="utf-8",
            )

        if ep.mode == "replay":
            if self.key == "serial" and target == 1:
                picture("serial_wait.mp4")
            elif self.key == "stall" and target == 2:
                picture("stall_hold.mp4")
            elif self.key == "bump" and target == 2:
                picture("bump_slip.mp4")
            elif self.key in ("vision_serial", "vision_overlap") and ep.end:
                picture("vision_pair.png")

    def until(self, n):
        if self.episode.mode == "manual" or type(n) is not int or not 1 <= n <= LIMIT:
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

    def timeline(self):
        ep = self.episode
        if ep.wait_windows and ep.timeline_events:
            w = ep.wait_windows[0]
            ev = ep.timeline_events[0]
            w_ticks = round(w["seconds"] / CTRL_DT)
            ev_dur = ev["end"] - ev["start"]
            print(
                f"等待回复 {w['seconds']:.2f} 秒（控制层运行 {w_ticks:,} 个周期保持原位），"
                f"抓放蓝笔 {ev_dur:.2f} 秒（{ev['ticks']:,} 个周期）"
            )
        if ep.mode == "replay" and self.key == "serial" and not ep.end:
            picture("serial_timeline.svg")

    def show(self, section="report"):
        ep = self.episode
        if section == "all":
            print(f"完整执行记录（{ep.scene_name}，共 {len(ep.history)} 次调用，仿真 {ep.clock:.2f} 秒）")
            for idx, ev in enumerate(ep.history, 1):
                print(f"{idx}  {_short_call(ev)} → {ev['result']}")
            return
        if section == "contract":
            print(STORE_CONTRACT)
            return
        if section == "gate":
            gd = ep.gate_demo
            if not gd:
                print("尚未收完第二支笔，未触发旧照片门控检验。")
                return
            print(f"旧照片时间 {gd['prev_frame']:.2f} 秒，当前桌面照片 {gd['current_frame']:.2f} 秒")
            print(f"请求 store(slot={gd['slot']}, candidate={gd['candidate']}, frame={gd['prev_frame']:.2f})")
            print(f"→ {'获准' if gd['accepted'] else '拒绝，' + gd['reason']}")
            return
        if section == "report":
            rep = ep.last_stop_report
            if not rep:
                print("本回合尚未发生控制层中途停下。")
                return
            if "detected_s" in rep:
                print(f"{rep['detected_s']:.2f} 秒  检出滑脱，发出停止指令（开度 {rep.get('gap_mm', 0):.2f} mm）")
                print(f"{rep['settled_s']:.2f} 秒  机械臂完全停下")
            elif "last_confirm_s" in rep:
                print(f"{rep['last_confirm_s']:.2f} 秒  最后一次收到上层确认")
                print(f"{rep['expired_s']:.2f} 秒  1.0 秒有效期到期，保持姿态并夹紧（开度 {rep.get('gap_mm', 0):.2f} mm）")
                print(f"{rep['settled_s']:.2f} 秒  机械臂完全停下（连接在 {rep['recover_s']:.2f} 秒恢复）")
            elif rep.get("status") == "limit":
                ts = rep.get("accepted_s", rep.get("settled_s", 0.0))
                print(f"{ts:.2f} 秒  执行上限到期，发出停止指令（阶段 {rep.get('stage', '—')}）")
                print(f"{rep['settled_s']:.2f} 秒  机械臂完全停下（开度 {rep.get('gap_mm', 0):.2f} mm）")
            elif "accepted_s" in rep:
                print(f"{rep['accepted_s']:.2f} 秒  受理停止请求（阶段 {rep.get('stage', '—')}）")
                print(f"{rep['settled_s']:.2f} 秒  机械臂完全停下（开度 {rep.get('gap_mm', 0):.2f} mm）")
            else:
                print(f"{rep['status']}，停在{rep.get('stage', '—')}（已用 {rep.get('elapsed_s', 0):.2f} 秒，开度 {rep.get('gap_mm', 0):.2f} mm）")
            if ep.mode == "replay" and self.key == "bump":
                picture("bump_gap.svg")
            return
        if section == "hold":
            if ep.hold_snapshot is None:
                print("当前回合未触发上层停顿，请先运行 stall 场景至第 2 次决策。")
                return
            if ep.hold_comparison is None:
                hs = ep.hold_snapshot
                ep.hold_comparison = run_hold_comparison(
                    hs, hs["turn_cmd"], hs["cal"], hs["slot"], hs["pen_body"],
                    hs["cap_sign"], hs["offset"], ep.config,
                )
            label_map = {
                "6/noexpire": ("不设有效期继续", "继续放完，进入 16 号位"),
                "6/hold": ("到期保持并夹紧", "到期 2 秒后仍在夹爪里"),
                "6/qpos": ("改写为实测位置", "到期 2 秒后已掉落桌面"),
            }
            headers = ["做法", "紫笔的去向"]
            rows = []
            for r in ep.hold_comparison:
                tag = r["tag"]
                lbl, default_where = label_map.get(tag, (r["label"], r["where"]))
                if tag == "6/hold" and r["pen_z_mm"] <= 50.0:
                    default_where = "已掉落桌面"
                elif tag == "6/qpos" and r["pen_z_mm"] > 100.0:
                    default_where = "仍在夹爪里"
                rows.append([lbl, default_where])
            print(_tab_table(headers, rows, (16,)))
            if ep.mode == "replay" and self.key == "stall":
                picture("stall_compare.png")
            return
        if section == "unchecked":
            if ep.scene_name != "bump":
                print("仅 bump 场景提供关闭执行中检查的对照。")
                return
            if self.unchecked_result is None:
                uc = Episode(self.folder / "nocheck", "bump", ep.instruction, "nocheck", wait=False, seed=ep.seed)
                while not uc.end:
                    uc.step(lambda *_: None)
                self.unchecked_result = evaluate(uc.folder)
            return
        raise ValueError("实验 6 的 show 支持 'all'、'contract'、'gate'、'report'、'hold' 或 'unchecked'")

    def score(self):
        ep = self.episode
        self.result = evaluate(ep.folder, self.key)
        write(self.folder / "score.json", self.result)

        if self.unchecked_result is not None:
            pairs = [("关闭", self.unchecked_result), ("启用", self.result)]
            headers = ["检查", "汇报", "落底", "红笔末", "核验"]
            rows = []
            for name, r in pairs:
                ok = "通过" if r["passed"] else "未通过"
                rep = STATUS_LABELS.get(r["reported"], r["reported"] or "—")
                rows.append([name, rep, f"{r['seated_count']}/3", "是" if r["red_last"] else "否", ok])
            text = "独立评分核验\n" + _tab_table(headers, rows, (8, 8, 8, 8))
        else:
            label = {"manual": "6/manual", "code": "6/code", "nocheck": "6/nocheck"}.get(
                ep.mode, "6/vlm" if ep.vision else f"6/{ep.scene_name}")
            r = self.result
            ok = "通过" if r["passed"] else ("未通过" if r["passed"] is False else "自评")
            rep = STATUS_LABELS.get(r["reported"], r["reported"] or "—")
            headers = ["组别", "核验", "落底", "红笔末", "原笔稳", "汇报"]
            rows = [[label, ok, f"{r['seated_count']}/3", "是" if r["red_last"] else "否",
                     "是" if r["retained"] else "否", rep]]
            text = "独立评分核验\n" + _tab_table(headers, rows, (16, 8, 8, 8, 8))
            if r.get("stall_held_ok") is not None:
                text += f"\n中断期间持笔检查：{'8 秒内紫笔全程留在夹爪里' if r['stall_held_ok'] else '发生滑落'}"
        (self.folder / "score.txt").write_text(text + "\n", encoding="utf-8")
        print(text)
        if ep.mode == "replay" and self.key == "bump" and self.unchecked_result is not None:
            picture("result_bump.png")


def start(scene="serial", instruction=MAIN_INSTRUCTION, *, mode="replay", wait=True,
          vision=False, out=None, seed=SEED):
    if scene not in SCENES:
        raise ValueError(f"请选择以下场景之一：{'、'.join(SCENES)}")
    if mode not in MODES:
        raise ValueError(f"请选择以下模式之一：{'、'.join(MODES)}")
    key = RECORDED_KEYS.get((scene, instruction, vision))
    if mode == "replay" and not key:
        raise ValueError("未找到离线回放，请选用主线原句，或改用 mode='live' / mode='manual'。")
    if out is None:
        (HERE / "out").mkdir(exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix="lab6-", dir=HERE / "out"))
    else:
        folder = Path(out)
        folder.mkdir(parents=True, exist_ok=True)
    sub = {"manual": "manual", "code": "code", "nocheck": "nocheck"}.get(
        mode, "vlm" if vision else scene)
    episode = Episode(folder / sub, scene, instruction, mode, key=key, wait=wait,
                      vision=vision, seed=seed)
    return Task(folder, key, episode)


def scene():
    """Show the opening 3/4 studio scene in a notebook, or print its path."""
    if not picture("scene.png"):
        print(RECORDINGS / "scene.png")


def compare(serial_task, overlap_task):
    """Compare serial vs overlap timing, between-pen waits and independent grading."""
    if serial_task.result is None:
        serial_task.result = evaluate(serial_task.episode.folder, serial_task.key)
        write(serial_task.folder / "score.json", serial_task.result)
    if overlap_task.result is None:
        overlap_task.result = evaluate(overlap_task.episode.folder, overlap_task.key)
        write(overlap_task.folder / "score.json", overlap_task.result)
    sr, or_ = serial_task.result, overlap_task.result

    headers = ["方式", "笔间等", "原地等待 s", "仿真总时 s", "核验"]
    rows = []
    for label, task, res in (("放好后", serial_task, sr), ("抬起后", overlap_task, or_)):
        rec = task.episode.record
        ok = "通过" if res["passed"] else "未通过"
        rows.append([
            label, f"{between_pen_waits(rec)} 次", f"{idle_seconds(rec):.2f}",
            f"{res['seconds']:.2f}", ok,
        ])
    print(_tab_table(headers, rows, (8, 8, 16, 16)))
    if (sr["seated_count"] == 3 and or_["seated_count"] == 3
            and sr["red_last"] and or_["red_last"]
            and sr["retained"] and or_["retained"]):
        print("两组均有 3/3 支笔落底，红笔最后收，原有 21 支笔未受影响。")
    else:
        print(f"物理核验：放好后 {sr['seated_count']}/3，抬起后 {or_['seated_count']}/3。")
    picture("compare_timeline.svg")


def summary():
    """Summarize all main-line runs and fixed-code baseline."""
    headers = ["情况", "仿真 s", "原地等待 s", "作废", "恢复", "模型用量（入/出）"]
    rows = []
    specs = (
        ("serial", MAIN_INSTRUCTION, "放好后·大模型"),
        ("overlap", MAIN_INSTRUCTION, "抬起后·大模型"),
        ("stall", MAIN_INSTRUCTION, "停顿·大模型"),
        ("bump", MAIN_INSTRUCTION, "被碰·大模型"),
    )
    for key, instr, label in specs:
        data = recording(key, instr)
        sim_s = data["turns"][-1]["times"][1] if data["turns"] else 0.0
        p_tok, c_tok = model_tokens(data)
        rows.append([
            label, f"{sim_s:.2f}", f"{idle_seconds(data):.2f}",
            str(data.get("discarded", 0)),
            f"{data.get('recoveries', 0)}/{RECOVERY_LIMIT}",
            f"{p_tok + c_tok:,}（{p_tok:,} / {c_tok:,}）",
        ])
    code_rec = recording("serial", MAIN_INSTRUCTION).get("code")
    if code_rec:
        rows.insert(2, [
            "固定代码程序", f"{code_rec['seconds']:.2f}", "0.00",
            "0", f"0/{RECOVERY_LIMIT}", "0",
        ])
    print(_tab_table(headers, rows, (16, 8, 16, 8, 8)))
    picture("summary.svg")


def delay_sweep():
    """Optional 1: compare idle wait vs simulated decision delay (0 tokens)."""
    rows_data = delay_sweep_table()
    headers = ["延迟 s", "放好后等待 s", "抬起后等待 s", "每步请求等 s", "省时 s"]
    rows = [
        [str(r["delay_s"]), f"{r['total_serial_s']:.2f}", f"{r['total_overlap_s']:.2f}",
         f"{r['total_per_step_s']:.2f}", f"{r['saved_s']:.2f}"]
        for r in rows_data
    ]
    print("决策延迟与原地等待对照（三支笔，抬起后剩余动作 11.46 秒，0 tokens）")
    print(_tab_table(headers, rows, (8, 16, 16, 16)))
    picture("delay_sweep.svg")


def run_lesson(key=None, out=None, wait=True):
    """CLI entry matching the Notebook main-line sequence."""
    if key == "summary":
        summary()
        return 0
    if key == "sweep":
        delay_sweep()
        return 0
    if key is not None:
        scene_map = {
            "serial": ("serial", MAIN_INSTRUCTION, False),
            "overlap": ("overlap", MAIN_INSTRUCTION, False),
            "stall": ("stall", MAIN_INSTRUCTION, False),
            "bump": ("bump", MAIN_INSTRUCTION, False),
            "vision_serial": ("serial", MAIN_INSTRUCTION, True),
            "vision_overlap": ("overlap", MAIN_INSTRUCTION, True),
        }
        sc, instr, vis = scene_map[key]
        job = start(sc, instr, wait=wait, vision=vis, out=out)
        if key == "serial":
            job.until(1)
            job.timeline()
        elif key == "stall":
            job.until(2)
            job.show("hold")
        elif key == "bump":
            job.until(2)
            job.show("report")
        job.run()
        if key == "bump":
            job.show("unchecked")
        job.score()
        return int(not job.result["passed"])

    failed = False
    serial = start("serial", wait=wait, out=out / "serial" if out else None)
    serial.until(1)
    serial.timeline()
    serial.run()

    overlap = start("overlap", wait=wait, out=out / "overlap" if out else None)
    overlap.run()
    compare(serial, overlap)
    failed |= not serial.result["passed"] or not overlap.result["passed"]
    overlap.show("gate")

    stall = start("stall", wait=wait, out=out / "stall" if out else None)
    stall.until(2)
    stall.show("hold")
    stall.run()
    stall.score()
    failed |= not stall.result["passed"]

    bump = start("bump", wait=wait, out=out / "bump" if out else None)
    bump.until(2)
    bump.show("report")
    bump.run()
    bump.show("unchecked")
    bump.score()
    failed |= not bump.result["passed"]

    summary()
    return int(failed)
