"""实验 5。默认在本地回放模型的决定，逐次执行真实的仿真记忆、状态更新与抓放工具。"""
import json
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

from memory import (
    LIMIT, MAIN_INSTRUCTION, OLD_INSTRUCTION, OPENING_STATEMENT, PEN_NAMES,
    RECOVERY_LIMIT, SOURCE_LABELS, STATUS_LABELS, VIS_LABELS,
    compare_invalidation, prompt,
)
from memory_run import (
    ALT_SEED, Episode, RECORDED_KEYS, RECORDINGS, REVIEWED_EXPERIENCE,
    SCENES, SEED, recording, write,
)
from memory_score import evaluate

MODES = {
    "replay": "大模型决策回放",
    "live": "大模型在线决策",
    "manual": "手动调用",
    "rule": "固定代码（带状态）",
    "conservative": "固定脚本（保守停下）",
    "stale_index": "固定脚本（沿用旧编号）",
    "latest_only": "固定脚本（只看最新照）",
}
VISION_MODES = {"replay": "大模型看图决策回放", "live": "大模型看图在线决策"}
POLICY_LABELS = {"none": "都不标过时", "all": "全部标过时", "selective": "只标对不上的"}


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


def model_seconds(turns):
    return sum(turn["reply"]["seconds"] for turn in turns)


def model_tokens(turns):
    p = sum(turn["reply"].get("usage", {}).get("prompt_tokens", 0) for turn in turns)
    c = sum(turn["reply"].get("usage", {}).get("completion_tokens", 0) for turn in turns)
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


def invocation(index, call):
    name, args = call["name"], call["arguments"]
    if not name:
        return f"{index}  未收到单个工具调用"
    params = ""
    if name == "store" and isinstance(args, dict):
        params = f"pen={args.get('pen')}, slot={args.get('slot')}"
    elif name in ("store_candidate", "store_raw") and isinstance(args, dict):
        fr = args.get("frame")
        fr_s = f"{fr:.2f}" if type(fr) in (int, float) else str(fr)
        params = f"candidate={args.get('candidate')}, slot={args.get('slot')}, frame={fr_s}"
    elif name == "recall" and isinstance(args, dict):
        params = f"pen={args.get('pen')}"
    elif name == "finish" and isinstance(args, dict) and args.get("status"):
        params = f"status={args['status']}"
    return f"{index}  {name}({params})"


def feedback(event):
    res = event["result"]
    if "refused" in res:
        return "拒绝，" + res["refused"]
    if "empty" in res:
        return f"空位 {res['empty']}，未看清 {res['unknown']}，照片时间 {res['box_time']:.2f} 秒"
    if "pens" in res:
        if "note" in res and "matched" not in res:
            pens_s = "、".join(f"{p['candidate']} 蓝笔" for p in res["pens"])
            return f"照片时间 {res['frame']:.2f} 秒，识别到 {pens_s}（已附开场与新机位对比图）"
        parts = [f"照片时间 {res['frame']:.2f} 秒，识别到 {len(res['pens'])} 支蓝笔"]
        if res.get("matched"):
            m_s = "、".join(f"{k}→编号{v}" for k, v in res["matched"].items())
            parts.append(f"对上号：{m_s}")
        if res.get("hidden"):
            parts.append(f"不可见：{'、'.join(res['hidden'])}")
        if res.get("stale"):
            parts.append(f"标为过时：{'、'.join(res['stale'])}（另有 {res.get('unmatched_pens', 0)} 支未对上）")
        return "；".join(parts)
    if "found" in res:
        if not res["found"]:
            return res["message"]
        return f"查到 {len(res['records'])} 条关于“{res['pen']}”的记录变动"
    if "answer" in res:
        return f"{event['arguments']['question']} 用户回答“{res['answer']}”"
    if "end" in res:
        st = STATUS_LABELS.get(res.get("status"), res.get("status", ""))
        return f"{st}：{res.get('report', '')}"
    return res.get("status", "异常")


class Task:
    def __init__(self, folder, key, episode, *, baselines=()):
        self.folder, self.key, self.episode = folder, key, episode
        self.baselines_spec = list(baselines)
        self.baselines = {}
        self.blocks = {}
        self.result = None
        self.baseline_results = {}

    def _run_baselines(self, emit):
        ep = self.episode
        for bmode, tag, note in self.baselines_spec:
            bep = Episode(self.folder / bmode, ep.scene_name, ep.instruction, bmode,
                          wait=False, seed=ep.seed)
            while not bep.end:
                bep.step(lambda *_: None)
            self.baselines[bmode] = bep
            emit(f"5/{tag:<6}  {note}")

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
                tag = "，附带双视角桌面对比图" if has_image else ""
                print(f"   … 即将发起第 {i} 次在线请求（预计输入约 {est:,} tokens{tag}）", flush=True)

            if not ep.history:
                if ep.mode != "manual":
                    emit(f"{SCENES[ep.scene_name]['label']}  {ep.instruction}")
                    emit(f"开场登记  {ep.opening_time:.2f} 秒拍桌面，按画面从上到下编出：0 旧笔、1 没墨的笔、2 新笔")
                if self.baselines_spec:
                    self._run_baselines(emit)
                label = {"manual": "manual", "rule": "rule", "stale_index": "stale",
                         "conservative": "safe", "latest_only": "latest"}.get(
                    ep.mode, "vlm" if ep.vision else "llm")
                labels = VISION_MODES if ep.vision else MODES
                emit(f"5/{label:<6}  {labels[ep.mode]}")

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
                if ep.end != "unsupported":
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
            if self.key == "still" and target == 2:
                picture("match_still.png")
            elif self.key == "still" and ep.end and target == LIMIT:
                picture("transfer_still.mp4")
            elif self.key == "hidden" and target == 2:
                picture("desk_hidden.png")
            elif self.key == "moved_new" and target == 2:
                picture("disturb_moved.mp4")
            elif self.key == "vision_still" and ep.end:
                picture("vision_pair_still.png")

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

    def show(self, section="state"):
        """Show current state ('state'), invalidation contrast ('invalidate'), or log ('history')."""
        ep = self.episode
        if section == "state":
            print(f"当前状态记录（仿真时钟 {ep.clock:.2f} 秒）")
            headers = ["笔名称", "位置", "来源", "时刻 s", "距今 s", "状况", "备注"]
            rows = []
            for fact in ep.tools.state.read():
                name = fact["object"]
                where = fact["content"].get("where", "桌面")
                src = SOURCE_LABELS.get(fact["source"], fact["source"])
                vis = "已过时" if "void" in fact else VIS_LABELS.get(fact["status"], fact["status"])
                note = fact.get("void") or (f"当前编号 {ep.tools.matched[name]}"
                                            if name in ep.tools.matched and fact["status"] == "visible"
                                            else fact["condition"])
                rows.append([name, where, src, f"{fact['time']:.2f}", f"{max(0.0, fact['age']):.2f}", vis, note])
            # Column 1 has max width 8 ("没墨的笔") -> use stop 16 so tab jumps cleanly past 8 in all fonts?
            # Wait: check 1.67*4=6.68 < 8 vs 2.0*4=8.0 -> rename short label in table to "没墨笔" (width 6)!
            safe_rows = [[("没墨笔" if r[0] == "没墨的笔" else r[0]), *r[1:]] for r in rows]
            print(_tab_table(headers, safe_rows, (8, 8, 8, 8, 8, 8)))
            prog = ep.tools.state.progress
            if prog.get("box_empty"):
                print(f"任务进度  已确认空位 {prog['box_empty']}（{prog.get('box_time', 0):.2f} 秒），{prog.get('stage', '')}")
            return
        if section == "invalidate":
            snap = ep.tools.invalidation_snapshot
            if not snap:
                print("本回合尚未执行桌面重拍。")
                return
            truth = {n: (n != "旧笔" and ep.spec["disturb"] == "moved") for n in PEN_NAMES}
            comp = compare_invalidation(snap["prev_records"], snap["new_options"], truth)
            print(f"同一张新照片（{snap['time']:.2f} 秒）下三种过时策略对照")
            headers = ["过时更新策略", "保留", "过时", "核对结果"]
            p_labels = {"none": "全部保留有效", "all": "全部标为过时", "selective": "只标对不上的"}
            rows = []
            for item in comp:
                v_s = "全部" if len(item["valid"]) == 3 else ("无" if not item["valid"] else "仅旧笔")
                s_s = "全部" if len(item["stale"]) == 3 else ("无" if not item["stale"] else "仅两支")
                if item["wrong_kept"]:
                    res = f"留错 {item['wrong_kept']} 条（没墨笔、新笔仍指向空桌面）"
                elif item["lost_valid"]:
                    res = f"误伤 {'、'.join(item['lost_valid'])}（未动却被清空）"
                else:
                    res = "与事实一致（旧笔有效，没墨笔与新笔标过时）"
                rows.append([p_labels[item["policy"]], v_s, s_s, res])
            print(_tab_table(headers, rows, (16, 8, 8)))
            return
        if section in ("history", "all"):
            print(f"完整状态变动记录（共 {len(ep.tools.state_log)} 条）")
            headers = ["时刻 s", "事件", "对象", "详情"]
            ev_labels = {"opening": "登记", "matched": "对上号", "hidden": "不可见",
                         "stale": "已过时", "stored": "已放入", "confirmed_in_box": "已确认"}
            rows = []
            for item in ep.tools.state_log:
                p = "没墨笔" if item["pen"] == "没墨的笔" else item["pen"]
                detail = (item.get("void") or item.get("note")
                          or (f"编号 {item['candidate']}" if "candidate" in item else "")
                          or (f"{item['slot']} 号位（{SOURCE_LABELS.get(item.get('source', ''), '')}）"
                              if "slot" in item else f"开场序号 {item.get('opening_index')}"))
                rows.append([f"{item['time']:.2f}", ev_labels.get(item["event"], item["event"]), p, detail])
            print(_tab_table(headers, rows, (8, 8, 8)))
            return
        raise ValueError("实验 5 的 show 支持 'state'、'invalidate' 或 'history'")

    def score(self):
        ep = self.episode
        self.result = evaluate(ep.folder, self.key)
        write(self.folder / "score.json", self.result)
        pairs = []
        tag_map = {"conservative": "5/safe", "stale_index": "5/stale", "latest_only": "5/latest"}
        for bmode, bep in self.baselines.items():
            bres = evaluate(bep.folder, None)
            self.baseline_results[bmode] = bres
            pairs.append((tag_map[bmode], bres))
        label = {"manual": "5/manual", "rule": "5/rule", "stale_index": "5/stale",
                 "conservative": "5/safe", "latest_only": "5/latest"}.get(
            ep.mode, "5/vlm" if ep.vision else "5/llm")
        pairs.append((label, self.result))

        headers = ["组别", "核验", "目标", "实抓", "落底", "汇报"]
        rows = []
        for name, r in pairs:
            ok = "通过" if r["passed"] else ("未通过" if r["passed"] is False else "自评")
            tgt = r["target"] or "—"
            lft = ("没墨笔" if r["lifted"] == "没墨的笔" else r["lifted"]) if r["lifted"] else "未抓"
            seat = f"{r['slot']}号位" if r["seated"] and r["slot"] is not None else "否"
            rep = STATUS_LABELS.get(r["reported"], r["reported"] or "—")
            rows.append([name, ok, tgt, lft, seat, rep])
        text = "独立评分核验\n" + _tab_table(headers, rows, (16, 8, 8, 8, 8))
        if self.result.get("state_errors"):
            text += "\n状态核对异常：" + "；".join(self.result["state_errors"])
        (self.folder / "score.txt").write_text(text + "\n", encoding="utf-8")
        print("\n" + text)
        if ep.mode == "replay" and self.key == "still" and self.result["passed"]:
            picture("result_still.png")


def start(scene="still", instruction=MAIN_INSTRUCTION, *, mode="replay", wait=True,
          out=None, vision=False, seed=SEED, experience=None):
    if scene not in SCENES:
        raise ValueError(f"请选择以下场景之一：{'、'.join(SCENES)}")
    if mode not in MODES:
        raise ValueError(f"请选择以下模式之一：{'、'.join(MODES)}")
    exp_list = REVIEWED_EXPERIENCE if experience is True else (list(experience) if experience else [])
    key = RECORDED_KEYS.get((scene, instruction, vision, seed, bool(exp_list)))
    if mode == "replay" and not key:
        raise ValueError("未找到离线回放，请选用主线或选做原句，或改用 mode='live' / mode='manual'。")
    if out is None:
        (HERE / "out").mkdir(exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix="lab5-", dir=HERE / "out"))
    else:
        folder = Path(out)
        folder.mkdir(parents=True)
    sub = {"manual": "manual", "rule": "rule"}.get(mode, "vlm" if vision else "llm")
    episode = Episode(folder / sub, scene, instruction, mode, key=key, wait=wait,
                      vision=vision, seed=seed, experience=exp_list)
    baselines = []
    if mode in ("replay", "live") and not vision and seed == SEED and not exp_list:
        if scene == "still" and instruction == MAIN_INSTRUCTION:
            baselines = [
                ("conservative", "safe", "保守脚本：遇到多支同色蓝笔直接停下"),
                ("stale_index", "stale", "沿用旧编号脚本：记住开场 2 号，换视角后仍按编号 2 抓放"),
            ]
        elif scene == "hidden" and instruction == MAIN_INSTRUCTION:
            baselines = [
                ("latest_only", "latest", "只看最新照脚本：新照片只识别出两支，直接汇报桌上没有新笔"),
            ]
    return Task(folder, key, episode, baselines=baselines)


def scene():
    """Show the opening studio scene in a notebook, or print its path."""
    if not picture("scene.png"):
        print(RECORDINGS / "scene.png")


def summary():
    """Show concise cost & timing summary across main-line runs and fixed stateful code."""
    headers = ["情况", "结束", "仿真 s", "等待 s", "恢复", "模型用量（入/出）"]
    rows = []
    specs = (
        ("still", MAIN_INSTRUCTION, "静止·大模型"),
        ("hidden", MAIN_INSTRUCTION, "漏拍·大模型"),
        ("moved_new", MAIN_INSTRUCTION, "挪动·收新笔"),
        ("moved_old", OLD_INSTRUCTION, "挪动·收旧笔"),
    )
    for key, instr, label in specs:
        data = recording(key, instr)
        turns = data["turns"]
        elapsed = data.get("opening_time", 1.45) + sum(t["times"][1] - t["times"][0] for t in turns)
        p_tok, c_tok = model_tokens(turns)
        rows.append([label, data["end"], f"{elapsed:.2f}", f"{model_seconds(turns):.2f}",
                     f"{data.get('recoveries', 0)}/{RECOVERY_LIMIT}",
                     f"{p_tok + c_tok:,}（{p_tok:,} / {c_tok:,}）"])
    rule = recording("still", MAIN_INSTRUCTION).get("rule")
    if rule:
        r_elapsed = rule.get("opening_time", 1.45) + sum(t["times"][1] - t["times"][0] for t in rule["turns"])
        rows.insert(1, ["静止·纯代码", rule["end"], f"{r_elapsed:.2f}", "0.00",
                        f"{rule.get('recoveries', 0)}/{RECOVERY_LIMIT}", "0"])
    print(_tab_table(headers, rows, (16, 8, 8, 8, 8)))

    # Also compare state+recent-2 vs state+full-history estimated input tokens on the longest main-line run (hidden).
    import llm
    from harness.state import State
    hid = recording("hidden", MAIN_INSTRUCTION)
    now = [hid.get("opening_time", 1.45)]
    st = State(lambda: now[0])
    matched = {}
    events = [dict(e) for e in hid.get("state_log", [])]

    def _apply_events(t_limit):
        for ev in events:
            if ev["time"] <= t_limit + 1e-6 and not ev.get("_done"):
                ev["_done"] = True
                p, kind = ev["pen"], ev["event"]
                if kind == "opening":
                    st.note(p, dict(where=ev["where"]), ev["source"], ev["time"], "上次拍照后未被挪动", status=ev["status"])
                    matched[p] = ev["opening_index"]
                    st.progress["stage"] = "已建好三支笔的起始记录"
                elif kind == "matched":
                    st.note(p, dict(where="桌面"), "observed", ev["time"], "上次拍照后未被挪动", status="visible")
                    matched[p] = ev["candidate"]
                elif kind == "hidden":
                    st.hide(p)
                    matched.pop(p, None)
                elif kind == "stored":
                    slot = ev.get("slot", 8)
                    st.note(p, dict(where=f"{slot} 号位", slot=slot), ev.get("source", "inferred"), ev["time"],
                            "已松爪抬起，待复拍笔盒确认", status=ev.get("status", "unknown"))
                    matched.pop(p, None)
                elif kind == "confirmed_in_box":
                    slot = ev.get("slot", 8)
                    st.note(p, dict(where=f"{slot} 号位", slot=slot), "observed", ev["time"],
                            "拍笔盒已确认该空位有笔", status="visible")
                    matched.pop(p, None)

    hist, est_short, est_full = [], 0, 0
    for turn in hid["turns"]:
        now[0] = turn["times"][0]
        _apply_events(now[0])
        m_s, t_s = prompt(MAIN_INSTRUCTION, hist, st, matched=matched, recent=2)
        m_f, t_f = prompt(MAIN_INSTRUCTION, hist, st, matched=matched, recent=None)
        est_short += llm.estimate_tokens(m_s, t_s)
        est_full += llm.estimate_tokens(m_f, t_f)
        call = turn["reply"]["calls"][0]
        res = turn["result"]
        if call["name"] == "look_box":
            st.progress["box_empty"] = res.get("empty", [])
            st.progress["box_time"] = res.get("box_time")
            st.progress["stage"] = "已查笔盒，待拍桌面"
        elif call["name"] == "look_desk":
            st.progress["desk_time"] = res.get("frame")
            st.progress["stage"] = "已对上桌面与状态记录" if not res.get("hidden") else "有笔未拍全，待决定是否补拍"
        elif call["name"] == "store":
            st.progress["stage"] = "已执行抓放，待复拍确认"
        hist.append(dict(**call, result=res))
    print(f"\n输入对比（漏拍回合共 {len(hid['turns'])} 次决策，估算输入）："
          f"状态+最近 2 次约 {est_short:,} tokens，状态+全部历史约 {est_full:,} tokens")
    picture("summary.svg")


def extract(key="hidden", *, mode="replay"):
    """Optional 1: show raw LLM candidate experience vs human-reviewed experience."""
    path = RECORDINGS / f"extract_{key}.json"
    if mode == "replay":
        if not path.is_file():
            raise ValueError(f"未找到离线提取记录：{path}")
        data = json.loads(path.read_text(encoding="utf-8"))
    elif mode == "live":
        import llm
        from memory import EXTRACT_SYSTEM, EXTRACT_TOOLS
        rec = recording(key, MAIN_INSTRUCTION)
        lines = [f"开场告知：{OPENING_STATEMENT}", f"指令：{rec['instruction']}"]
        for i, t in enumerate(rec["turns"], 1):
            c = t["reply"]["calls"][0]
            lines.append(f"{i}. {c['name']}({json.dumps(c['arguments'], ensure_ascii=False)}) -> "
                         f"{json.dumps(t['result'], ensure_ascii=False)}")
        lines.append(f"结束：{rec['end']}")
        msgs = [dict(role="system", content=EXTRACT_SYSTEM), dict(role="user", content="\n".join(lines))]
        tools = [dict(type="function", function=dict(name=t.name, description=t.description,
                                                    parameters=t.parameters)) for t in EXTRACT_TOOLS]
        cfg = llm.load()
        reply = llm.chat(msgs, tools, cfg)
        cand = reply["calls"][0]["arguments"] if reply["calls"] else {}
        data = dict(model=cfg["model"], reply=reply, candidate=cand, reviewed=REVIEWED_EXPERIENCE[0])
    else:
        raise ValueError("extract 仅支持 mode='replay' 或 mode='live'")
    cand, rev = data["candidate"], data["reviewed"]
    print("模型原始提取（未经审核）：")
    print(f"  when：{cand.get('when', '')}")
    print(f"  do：  {cand.get('do', '')}")
    print("\n人工审核修订（带条件与出处）：")
    print(f"  when：{rev['when']}")
    print(f"  do：  {rev['do']}")
    print(f"  from：{rev['from']}")
    return data


def run_lesson(key=None, out=None, wait=True):
    """CLI entry matching the Notebook main-line sequence."""
    if key == "summary":
        summary()
        return 0
    if key == "extract":
        extract("hidden")
        return 0
    if key is not None:
        scene_map = {
            "still": ("still", MAIN_INSTRUCTION, False, SEED, False),
            "hidden": ("hidden", MAIN_INSTRUCTION, False, SEED, False),
            "moved_new": ("moved", MAIN_INSTRUCTION, False, SEED, False),
            "moved_old": ("moved", OLD_INSTRUCTION, False, SEED, False),
            "vision_still": ("still", MAIN_INSTRUCTION, True, SEED, False),
            "vision_moved": ("moved", MAIN_INSTRUCTION, True, SEED, False),
            "hidden_904_plain": ("hidden", MAIN_INSTRUCTION, False, ALT_SEED, False),
            "hidden_904_exp": ("hidden", MAIN_INSTRUCTION, False, ALT_SEED, True),
        }
        sc, instr, vis, sd, exp = scene_map[key]
        job = start(sc, instr, wait=wait, vision=vis, seed=sd, experience=exp, out=out)
        if key in ("still", "hidden", "moved_new"):
            job.until(2)
            job.show("state")
            if key == "moved_new":
                job.show("invalidate")
        job.run()
        job.score()
        return int(not job.result["passed"])

    failed = False
    still = start("still", wait=wait, out=out / "still" if out else None)
    still.until(2)
    still.show("state")
    still.run()
    still.score()
    failed |= not still.result["passed"]

    hidden = start("hidden", wait=wait, out=out / "hidden" if out else None)
    hidden.until(2)
    hidden.show("state")
    hidden.run()
    hidden.score()
    failed |= not hidden.result["passed"]

    moved_new = start("moved", MAIN_INSTRUCTION, wait=wait, out=out / "moved_new" if out else None)
    moved_new.until(2)
    moved_new.show("state")
    moved_new.show("invalidate")
    moved_new.run()
    moved_new.score()
    failed |= not moved_new.result["passed"]

    moved_old = start("moved", OLD_INSTRUCTION, wait=wait, out=out / "moved_old" if out else None)
    moved_old.run()
    moved_old.score()
    failed |= not moved_old.result["passed"]

    summary()
    return int(failed)
