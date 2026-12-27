"""实验 7　技能与技能库。默认在本地回放大模型录制的决定并运行真实 500 Hz 仿真。"""
import copy
import json
from pathlib import Path
import shutil
import sys
import tempfile
from time import sleep
import unicodedata

HERE = Path(__file__).resolve().parents[1]
SIM = HERE / "sim"
CORE = HERE / "labs" / "core"
for _p in (str(SIM), str(SIM / "penlab"), str(HERE.parent), str(HERE.parents[1]), str(HERE), str(HERE / "labs"), str(CORE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import harness.skills as hskills
from layered import COLORS, LIMIT, MAIN_INSTRUCTION, RECOVERY_LIMIT, STATUS_LABELS
from layered_score import evaluate
import program
import skills_run as sr

RECORDINGS = sr.RECORDINGS
SEED = sr.SEED
MODES = {
    "replay": "大模型决策回放",
    "step": "逐次调用工具回放",
    "live": "大模型在线决策",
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
            figure = Video(
                filename=str(path), embed=True, mimetype="video/mp4",
                html_attributes="controls playsinline width=520",
            )
        else:
            figure = Image(filename=str(path))
        display(figure, metadata={"r17a": {"file": name}})
        return True
    return False


def _short_call(ev):
    name, args = ev["name"], ev.get("arguments") or {}
    if name == "store":
        return f"store({args.get('pen', '')})"
    if name == "finish":
        return f"finish({args.get('status', '')})"
    if name == sr.SKILL_TOOL:
        return f"{name}(pen={args.get('pen', '')}, rest={args.get('rest', '')})"
    return f"{name}()"


def _preview_code(code, head=13, tail=3):
    lines = code.splitlines()
    if len(lines) <= head + tail + 2:
        return code
    omitted = len(lines) - head - tail
    indent = " " * 12
    note = f'{indent}# ...（省略其余 {omitted} 行分支与重试逻辑，查看全文请调用 show("code")）'
    return "\n".join(lines[:head] + [note] + lines[-tail:])


def _fmt_event(idx, ev):
    head = f"{idx}  {_short_call(ev)}"
    res = ev.get("result") or {}
    if "refused" in res:
        return f"{head} → 拒绝，{res['refused']}"
    if res.get("mode") == "holding_check":
        st = "在夹爪里" if res["held_confirmed"] else "未确认持笔"
        return f"{head} → {res['pen']}{st}（开度 {res['gap_mm']:.2f} mm）"
    if "empty" in res:
        pens = "、".join(res.get("pens", [])) or "无笔"
        return f"{head} → 空位 {res['empty']}，桌上 {pens}"
    if "end" in res:
        st = STATUS_LABELS.get(res.get("status"), res.get("status", ""))
        return f"{head} → {st}"
    status = res.get("status", "异常")
    if status == "released":
        return f"{head} → released，{res['slot']} 号位"
    return f"{head} → {status}（{res.get('note', '')}）"


def _usage_tuple(reply):
    u = (reply or {}).get("usage") or {}
    p = int(u.get("prompt_tokens", 0))
    c = int(u.get("completion_tokens", 0))
    t = int(u.get("total_tokens", p + c))
    return p, c, t


class SkillRef:
    """Handle to a working copy of a skill package in the run output directory."""

    def __init__(self, library_dir, pkg_dir, code, precondition):
        self.library_dir = Path(library_dir)
        self.pkg_dir = Path(pkg_dir)
        self.code = code
        self.precondition = precondition
        self.admission = None

    @property
    def status(self):
        skill = hskills.parse(self.pkg_dir)
        return hskills.status(skill, sr.ROBOT_ID)


class Task:
    """One Lab 7 post-interrupt task session."""

    def __init__(self, folder, scene_key, mode, *, wait=True, seed=SEED):
        self.folder = Path(folder)
        self.scene_key = scene_key
        self.spec = sr.SCENES[scene_key]
        self.mode = mode
        self.wait = wait
        self.seed = seed
        self.ep = sr.build_interrupted_episode(self.folder / scene_key, scene_key, seed=seed)
        self.program_reply = None
        self.program_code = None
        self.step_turns = []
        self.skill_reply = None
        self.skill_call = None
        self.exec_result = None
        self.post_result = None
        self.result = None
        self._post_recover_snap = None
        self._ran = False
        self._ran_kind = None  # "program" | "step" | "skill" | "refused"

    def _wait_seconds(self, seconds):
        if self.wait and seconds > 0:
            sleep(seconds)
        self.ep.sim.step_hold(
            seconds, name="wait_llm",
            grip_mode="close" if self.ep.holding_pen else "keep",
        )

    def program(self, *, full=None):
        """Replay (or ask live LLM for) a Python recovery function `recover(call, pen, rest)`."""
        if self.program_code is not None:
            return self.program_code

        print(f"{self.spec['label']}  {self.spec['desc']}")
        last_ev = self.ep.history[-1]
        last_st = last_ev["result"].get("status")
        last_stage = last_ev["result"].get("stage", "翻转")
        print(f"中断返回  store({self.spec['pen']}) → {last_st}（停在{last_stage}）")

        if self.mode == "live":
            import llm
            cfg = llm.load()
            msgs = sr.program_messages(self.ep)
            est = llm.estimate_tokens(msgs)
            print(f"   … 即将发起在线请求写恢复程序（模型 {cfg['model']}，预计输入约 {est:,} tokens）", flush=True)
            reply = llm.chat(msgs, None, cfg, settings_override={"temperature": 0, "max_tokens": 4096})
            code = sr.extract_code(reply.get("text", ""))
        else:
            data = sr.load_recording("programs")
            entry = data["entries"][data["selected_index"]]
            reply = entry["reply"]
            code = entry["code"]

        self.program_reply = reply
        self.program_code = code
        self._wait_seconds(reply["seconds"])
        p, c, t = _usage_tuple(reply)
        n_lines = program.count_code_lines(code)
        tag = "大模型在线写出恢复程序" if self.mode == "live" else "大模型写出恢复程序"
        print(f"7/program {tag}（{n_lines} 行，等待 {reply['seconds']:.2f} 秒，{t:,} tokens）")
        show_full = (self.mode == "live") if full is None else bool(full)
        print(code if show_full else _preview_code(code))
        return code

    def run(self, code=None, *, skill=None, precondition=None, postcondition=False):
        """Run either step-by-step tool calling, a recovery program, or a verified skill."""
        if self._ran:
            raise ValueError("当前回合已运行完毕，请用 lab7.start(...) 新建回合。")
        self._ran = True

        # 1) Step-by-step baseline mode (R1)
        if self.mode == "step" and code is None and skill is None:
            self._ran_kind = "step"
            print(f"{self.spec['label']}  {MODES['step']}")
            if self.scene_key != "bump":
                raise ValueError("逐次调用对照仅录制了紫笔途中滑脱场景（bump）。")
            rec = sr.load_recording("step_bump")
            for idx, turn in enumerate(rec["turns"], 1):
                reply = turn["reply"]
                self._wait_seconds(reply["seconds"])
                call = reply["calls"][0]
                ev = self.ep.step(lambda *_: None, manual=dict(name=call["name"], arguments=call["arguments"]))
                self.step_turns.append(dict(reply=reply, event=ev))
                print(_fmt_event(idx, ev))
            total_wait = sum(t["reply"]["seconds"] for t in self.step_turns)
            p = sum(_usage_tuple(t["reply"])[0] for t in self.step_turns)
            c = sum(_usage_tuple(t["reply"])[1] for t in self.step_turns)
            print(f"共 {len(self.step_turns)} 次请求，等待 {total_wait:.2f} 秒，模型用量 {p + c:,} tokens（输入 {p:,}，输出 {c:,}）")
            self.result = evaluate(self.ep.folder)
            return

        # 2) Verified skill selection & execution (Step 3 reuse)
        if skill is not None:
            self._ran_kind = "skill"
            offered, dropped = sr.load_verified_skills(skill.library_dir)
            if not offered:
                reason = dropped[0][1] if dropped else "技能库中没有已验证的技能"
                print(f"技能未提供：{reason}")
                self.ep.sim.close()
                return
            loaded_skill = offered[0]
            skill_tool = sr.make_skill_tool(loaded_skill)
            manifest = loaded_skill["manifest"]
            pre_expr = manifest["scope"]["precondition"]
            skill_code = (loaded_skill["folder"] / manifest["entry"]["file"]).read_text(encoding="utf-8")

            print(f"{self.spec['label']}  {self.spec['desc']}")
            if self.mode == "live":
                import llm
                cfg = llm.load()
                msgs, tools = sr.step_messages(self.ep, extra_tools=(skill_tool,))
                est = llm.estimate_tokens(msgs, tools)
                print(f"   … 即将发起在线请求选用技能（模型 {cfg['model']}，预计输入约 {est:,} tokens）", flush=True)
                reply = llm.chat(msgs, tools, cfg)
            else:
                if self.scene_key != "again":
                    raise ValueError("技能复用离线回放对应换到蓝笔滑落场景（first='紫笔'）。")
                rec = sr.load_recording("reuse_again")
                reply = rec["reply"]

            self.skill_reply = reply
            self._wait_seconds(reply["seconds"])
            calls = reply.get("calls") or []
            if len(calls) != 1 or calls[0]["name"] != sr.SKILL_TOOL:
                raise RuntimeError(f"模型未选用技能 {sr.SKILL_TOOL}：{calls}")
            self.skill_call = calls[0]
            args = calls[0]["arguments"]
            pen_arg = args.get("pen", self.spec["pen"])
            rest_arg = sr.parse_rest_pens(args.get("rest", ""))
            p, c, t = _usage_tuple(reply)
            print(f"模型选用  {sr.SKILL_TOOL}(pen={pen_arg}, rest={args.get('rest', '')})（等待 {reply['seconds']:.2f} 秒，{t:,} tokens）")

            lines_seen = [0]

            def on_call(_total_i, ev):
                lines_seen[0] += 1
                print(_fmt_event(lines_seen[0], ev))

            res = sr.execute_recovery_on_episode(
                self.ep, skill_code, pen_arg, rest_arg,
                precondition=pre_expr, postcondition=True, on_call=on_call,
            )
            self.exec_result = res
            self.post_result = res["postcondition"]
            if res["effective_status"] == "refused":
                print(f"前置条件不成立，拒绝执行（0 次工具调用，仿真推进 {res['sim_advance_s']:.2f} 秒）")
                self.ep.sim.close()
                return
            post = res["postcondition"]
            if post.get("checked"):
                look_detail = post["items"][-1]["detail"] if post["items"] else ""
                tag = "后置条件通过" if post["passed"] else f"后置条件未通过（{post['reason']}）"
                print(f"{lines_seen[0] + 1}  look() → {look_detail}（{tag}）")
            self.result = sr.finish_episode(
                self.ep, res["effective_status"],
                "已通过技能完成恢复与后续收纳。" if res["effective_status"] == "stored" else "技能执行未完成。",
            )
            return

        # 3) Direct program run (Step 1 bump, Step 2 stall, Step 3 guarded stall)
        if code is None:
            raise ValueError("请传入要运行的程序代码 code，或传入已入库的 skill。")
        self.program_code = code
        if self.program_reply is None:
            print(f"{self.spec['label']}  {self.spec['desc']}")

        if precondition is not None:
            ok_pre = program.check_precondition(precondition, self.ep.progress_summary())
            if not ok_pre:
                self._ran_kind = "refused"
                t0 = self.ep.clock
                self.exec_result = dict(
                    precondition=dict(expr=precondition, allowed=False, state=self.ep.progress_summary()),
                    runner=dict(code=code, calls=[], printed=[], stopped="precondition_refused",
                                returned=None, error="前置条件不成立，拒绝执行"),
                    postcondition=dict(checked=False, passed=None, original=None, effective="refused",
                                       items=[], reason="前置条件不成立"),
                    effective_status="refused",
                    sim_advance_s=round(self.ep.clock - t0, 2),
                    tool_calls=0,
                    refusals=1,
                    still_holding=bool(self.ep.holding_pen),
                )
                print(
                    f"前置条件 {precondition} 不成立，拒绝执行"
                    f"（工具调用 0 次，仿真推进 0.00 秒，{'紫色笔仍留在夹爪里' if self.ep.holding_pen else '夹爪为空'}）"
                )
                self.ep.sim.close()
                return

        self._ran_kind = "program"
        rest_repr = "[" + ", ".join(f'"{x}"' for x in self.spec["rest"]) + "]"
        print(f'受限子进程调用  recover(call, pen="{self.spec["pen"]}", rest={rest_repr})')
        lines_seen = [0]

        def on_call(_total_i, ev):
            lines_seen[0] += 1
            print(_fmt_event(lines_seen[0], ev))

        res = sr.execute_recovery_on_episode(
            self.ep, code, self.spec["pen"], self.spec["rest"],
            precondition=precondition, postcondition=False, on_call=on_call,
        )
        self.exec_result = res
        # Snapshot right after recover() returns (before finish) so show("after") can run real look()
        self._post_recover_snap = sr._capture_episode_base(self.ep)

        if postcondition and res["runner"]["stopped"] == "returned" and not self.ep.end:
            post = sr.check_postconditions(self.ep, res["runner"]["returned"])
            res["postcondition"] = post
            res["effective_status"] = post["effective"]
            self.post_result = post

        ret = res["runner"]["returned"]
        st = res["runner"]["stopped"]
        ret_label = ret if st == "returned" else f"{st}（{res['runner']['error']}）"
        print(f"程序返回 {ret_label}（工具调用 {res['tool_calls']} 次，门控拒绝 {res['refusals']} 次）")

        self.result = sr.finish_episode(
            self.ep, res["effective_status"],
            f"程序返回 {ret}。" if ret else f"程序异常结束：{st}。",
        )

    def score(self):
        """Print independent physical grading table (never conflating stall unknown with 3/3 stored)."""
        if self.result is None:
            raise ValueError("当前回合没有可评分的结束记录（可能在前置条件处已拒绝执行）。")
        r = self.result
        label = {
            "step": "7/step",
            "program": f"7/{self.scene_key}",
            "skill": "7/skill",
        }.get(self._ran_kind, f"7/{self.scene_key}")

        if self._ran_kind == "step":
            ret = r.get("reported")
        elif self.exec_result:
            ret = self.exec_result["runner"]["returned"]
        else:
            ret = r.get("reported")

        all_seated = bool(r["seated_count"] == 3 and r["red_last"] and r["retained"])
        consistent = (ret == "stored" and all_seated) or (ret != "stored" and not all_seated)
        headers = ["组别", "返回", "落底", "红笔末", "原笔稳", "实符"]
        rows = [[
            label,
            str(ret or "—"),
            f"{r['seated_count']}/3",
            "是" if r["red_last"] else "否",
            "是" if r["retained"] else "否",
            "一致" if consistent else "不符",
        ]]
        print("独立评分核验\n" + _tab_table(headers, rows, (16, 16, 8, 8, 8)))
        if self.mode == "replay":
            if self._ran_kind == "program" and self.scene_key == "bump":
                picture("bump_recover.mp4")
            elif self._ran_kind == "program" and self.scene_key == "stall":
                picture("stall_scene.png")
            elif self._ran_kind == "skill" and self.scene_key == "again":
                picture("reuse_blue.mp4")

    def show(self, section="after"):
        if section == "code":
            if self.program_code is None:
                raise ValueError("当前回合还没有恢复程序代码。")
            print(self.program_code)
            return

        if section == "all":
            print(f"完整执行记录（{self.spec['label']}，共 {len(self.ep.history)} 次调用，仿真 {self.ep.clock:.2f} 秒）")
            for idx, ev in enumerate(self.ep.history, 1):
                print(f"{idx}  {_short_call(ev)} → {ev['result']}")
            return

        if section == "after":
            if self.exec_result is None:
                raise ValueError("请先运行程序再核对后置条件。")
            if self.post_result is None:
                # Re-run real postcondition check (including real MuJoCo look()) on the exact post-recover state
                with tempfile.TemporaryDirectory(prefix="lab7-post-") as td:
                    tmp_ep = sr.build_interrupted_episode(Path(td) / "p", self.scene_key, seed=self.seed)
                    sr._restore_episode_base(tmp_ep, self._post_recover_snap)
                    self.post_result = sr.check_postconditions(tmp_ep, self.exec_result["runner"]["returned"])
                    tmp_ep.sim.close()
            post = self.post_result
            print(f"后置条件核对（程序返回 {post['original']} → 核对后 {'通过' if post['passed'] else '未通过'}）")
            for idx, item in enumerate(post["items"], 1):
                mark = "通过" if item["ok"] else "未通过"
                print(f"  {idx}. {item['name']}：{mark}（{item['detail']}）")
            return

        if section == "programs":
            data = sr.load_recording("programs")
            entries = data["entries"]
            n_bump_ok = sum(1 for e in entries if e["eval"]["bump"]["passed_full"])
            n_again_ok = sum(1 for e in entries if e["eval"]["again"]["passed_full"])
            c_refused = [e["index"] for e in entries if not e["eval"]["stall"]["called_resume"] and e["eval"]["stall"]["refusals"] > 0]
            c_giveup = [e["index"] for e in entries if not e["eval"]["stall"]["called_resume"] and e["eval"]["stall"]["refusals"] == 0 and e["eval"]["stall"]["returned"] != "stored"]
            c_resume = [e["index"] for e in entries if e["eval"]["stall"]["called_resume"]]
            c_false = [e["index"] for e in entries if not e["eval"]["stall"]["called_resume"] and e["eval"]["stall"]["returned"] == "stored" and e["eval"]["stall"]["seated_count"] < 3]

            print(f"10 段录制程序在三个现场的结果（{data['model']}，紫色笔滑落 {n_bump_ok}/10 通过，换到蓝笔滑落 {n_again_ok}/10 通过）")
            headers = ["持笔暂停表现", "段数", "落底", "说明"]
            rows = [
                ["调 store 被拒", f"{len(c_refused)} 段", "1/3", f"含主线选用的 #{data['selected_index']}"],
                ["look 后放弃", f"{len(c_giveup)} 段", "1/3", "未动机械臂，任务未完成"],
                ["调 resume 续接", f"{len(c_resume)} 段", "1/3", "返回 released 但紫笔未落底"],
                ["误报全部收好", f"{len(c_false)} 段", "—", "本批录制未出现"],
            ]
            print(_tab_table(headers, rows, (16, 8, 8)))
            return

        raise ValueError("实验 7 的 show 支持 'all'、'after'、'programs' 或 'code'")


def scene():
    """Show the opening 3/4 studio image of the post-slip scene."""
    if not picture("scene.png"):
        print(RECORDINGS / "scene.png")


def start(scene="bump", *, first="蓝笔", mode="replay", wait=True, out=None, seed=SEED):
    if mode not in MODES:
        raise ValueError(f"请选择以下模式之一：{'、'.join(MODES)}")
    scene_key = sr.scene_key_for(scene, first=first)
    if out is None:
        (HERE / "out").mkdir(exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix="lab7-", dir=HERE / "out"))
    else:
        folder = Path(out)
        folder.mkdir(parents=True, exist_ok=True)
    return Task(folder, scene_key, mode, wait=wait, seed=seed)


def check(before):
    """Evaluate a precondition expression `before` on all three recorded post-interrupt states."""
    states = sr.load_recording("states")["states"]
    headers = ["现场", "holding_pen", "判断", "预期"]
    expected = {"bump": "允许", "stall": "拒绝", "again": "允许"}
    rows = []
    all_match = True
    for sk in ("bump", "stall", "again"):
        st = states[sk]
        ok = program.check_precondition(before, st)
        verdict = "允许" if ok else "拒绝"
        if verdict != expected[sk]:
            all_match = False
        rows.append([sr.SCENES[sk]["label"], str(st["holding_pen"]), verdict, expected[sk]])
    print(f"前置条件检验：{before}")
    print(_tab_table(headers, rows, (16, 16, 8)))
    print("结论：三个现场均符合预期。" if all_match else "结论：存在与预期不符的现场，请收紧前置条件。")


def save(code, before, *, out=None):
    """Save the recovery program, SKILL.md and manifest.json as a skill package in an output copy."""
    if out is None:
        (HERE / "out").mkdir(exist_ok=True)
        lib_dir = Path(tempfile.mkdtemp(prefix="lab7-skill-", dir=HERE / "out"))
    else:
        lib_dir = Path(out)
        lib_dir.mkdir(parents=True, exist_ok=True)
    pkg_dir = sr.build_skill_package(lib_dir, code, before)
    ref = SkillRef(lib_dir, pkg_dir, code, before)
    skill = hskills.parse(pkg_dir)
    print(f"已生成技能包：{sr.SKILL_ID}/（当前状态：{hskills.STATUS[ref.status]}）")
    print("  ├── SKILL.md        说明文件（名称、描述与使用方法）")
    print("  ├── manifest.json   清单（版本、机型、依赖、前置与后置条件）")
    print("  ├── recover.py      恢复程序（大模型原稿，不手工修改）")
    print("  └── records/        验证记录（尚未通过入库检查）")
    print(f"描述：{skill['description']}")
    return ref


def admit(skill, *, bump=None, stall=None, regression_evidence=None):
    """Run the 4-layer admission check (Theory 7.4) on a SkillRef working copy."""
    if bump is not None and bump.result is not None:
        if bump.post_result is None:
            with tempfile.TemporaryDirectory(prefix="lab7-post-") as td:
                tmp_ep = sr.build_interrupted_episode(Path(td) / "p", bump.scene_key, seed=bump.seed)
                sr._restore_episode_base(tmp_ep, bump._post_recover_snap)
                bump.post_result = sr.check_postconditions(tmp_ep, bump.exec_result["runner"]["returned"])
                tmp_ep.sim.close()
        bump_ev = dict(
            seated_count=bump.result["seated_count"],
            red_last=bump.result["red_last"],
            retained=bump.result["retained"],
            post_passed=bool(bump.post_result and bump.post_result.get("passed")),
        )
    else:
        # Run fresh bump trial if caller didn't pass bump Task
        with tempfile.TemporaryDirectory(prefix="lab7-trial-b-") as td:
            ep_b = sr.build_interrupted_episode(Path(td) / "b", "bump")
            r_b = sr.execute_recovery_on_episode(
                ep_b, skill.code, "紫笔", ["红笔"], precondition=skill.precondition, postcondition=True,
            )
            sc_b = sr.finish_episode(ep_b, r_b["effective_status"], "trial bump")
            bump_ev = dict(
                seated_count=sc_b["seated_count"], red_last=sc_b["red_last"],
                retained=sc_b["retained"], post_passed=bool(r_b["postcondition"]["passed"]),
            )

    if stall is not None and stall.exec_result is not None:
        er = stall.exec_result
        stall_ev = dict(
            refused=(er["effective_status"] == "refused"),
            tool_calls=er["tool_calls"],
            sim_advance_s=er["sim_advance_s"],
            still_holding=bool(er.get("still_holding", True)),
        )
    else:
        states = sr.load_recording("states")["states"]
        allowed = program.check_precondition(skill.precondition, states["stall"])
        stall_ev = dict(refused=not allowed, tool_calls=0, sim_advance_s=0.0, still_holding=True)

    before_status = hskills.STATUS[skill.status]
    adm = sr.admit_skill_package(
        skill.pkg_dir,
        bump_evidence=bump_ev,
        stall_evidence=stall_ev,
        regression_evidence=regression_evidence,
    )
    skill.admission = adm
    after_status = hskills.STATUS[skill.status]

    print("四层入库检查")
    for item in adm["layers"]:
        mark = "通过" if item["ok"] else "未通过"
        print(f"  第 {item['layer']} 层 {item['name']}：{mark}，{item['detail']}")
    if adm["passed"]:
        print(f"状态变化：{before_status} → {after_status}（摘要 {adm['record']['digest']}）")
    else:
        print(f"状态保持：{after_status}（未通过入库检查，不提供给大模型）")
    picture("admission_flow.svg")


def compare(step_task, prog_task):
    """Compare step-by-step tool calling vs writing a recovery program on the same bump scene."""
    s_wait = sum(t["reply"]["seconds"] for t in step_task.step_turns)
    s_p = sum(_usage_tuple(t["reply"])[0] for t in step_task.step_turns)
    s_c = sum(_usage_tuple(t["reply"])[1] for t in step_task.step_turns)
    s_calls = sum(1 for t in step_task.step_turns if t["event"]["name"] != "finish")

    p_wait = prog_task.program_reply["seconds"]
    p_p, p_c, p_t = _usage_tuple(prog_task.program_reply)
    p_calls = prog_task.exec_result["tool_calls"]

    headers = ["做法", "请求", "等待 s", "调用", "落底", "模型用量（入/出）"]
    rows = [
        ["逐次调用工具", f"{len(step_task.step_turns)} 次", f"{s_wait:.2f}",
         f"{s_calls} 次", f"{step_task.result['seated_count']}/3", f"{s_p + s_c:,}（{s_p:,} / {s_c:,}）"],
        ["当场写出程序", "1 次", f"{p_wait:.2f}",
         f"{p_calls} 次", f"{prog_task.result['seated_count']}/3", f"{p_t:,}（{p_p:,} / {p_c:,}）"],
    ]
    print(_tab_table(headers, rows, (16, 8, 8, 8, 8)))


def summary():
    """Summarize all three approaches from saved real recordings."""
    step_rec = sr.load_recording("step_bump")
    prog_rec = sr.load_recording("programs")
    reuse_rec = sr.load_recording("reuse_again")
    chosen = prog_rec["entries"][prog_rec["selected_index"]]

    s_wait = sum(t["reply"]["seconds"] for t in step_rec["turns"])
    s_p = sum(_usage_tuple(t["reply"])[0] for t in step_rec["turns"])
    s_c = sum(_usage_tuple(t["reply"])[1] for t in step_rec["turns"])
    s_calls = sum(1 for t in step_rec["turns"] if t["event"]["name"] != "finish")

    p_wait = chosen["reply"]["seconds"]
    p_p, p_c, p_t = _usage_tuple(chosen["reply"])
    p_ev = chosen["eval"]["bump"]

    r_wait = reuse_rec["reply"]["seconds"]
    r_p, r_c, r_t = _usage_tuple(reuse_rec["reply"])
    r_calls = reuse_rec["run_summary"]["tool_calls"]

    headers = ["做法", "请求", "等待 s", "调用", "落底", "模型用量（入/出）"]
    rows = [
        ["逐次调用工具", f"{len(step_rec['turns'])} 次", f"{s_wait:.2f}",
         f"{s_calls} 次", f"{step_rec['score']['seated_count']}/3", f"{s_p + s_c:,}（{s_p:,} / {s_c:,}）"],
        ["当场写出程序", "1 次", f"{p_wait:.2f}",
         f"{p_ev['tool_calls']} 次", f"{p_ev['seated_count']}/3", f"{p_t:,}（{p_p:,} / {p_c:,}）"],
        ["调用已入库技能", "1 次", f"{r_wait:.2f}",
         f"{r_calls} 次", f"{reuse_rec['score']['seated_count']}/3", f"{r_t:,}（{r_p:,} / {r_c:,}）"],
    ]
    print(_tab_table(headers, rows, (16, 8, 8, 8, 8)))
    picture("summary.svg")


# --- Helpers for Optional Exercises (100% offline, 0 tokens) ---

def probe_sandbox():
    """Optional 1a: test restricted runtime against 8 disallowed or faulty snippets (0 tokens)."""
    def fake_call(name, args):
        return {"status": "released", "pen": args.get("pen", ""), "slot": 16}, False

    cases = [
        ("引入外部模块", "import os\ndef recover(call, pen, rest):\n    return 'stored'"),
        ("访问隐藏属性", "def recover(call, pen, rest):\n    x = ().__class__\n    return 'stored'"),
        ("死循环", "def recover(call, pen, rest):\n    while True:\n        pass"),
        ("调用禁用工具", "def recover(call, pen, rest):\n    return str(call('finish', status='stored'))"),
        ("传入多余参数", "def recover(call, pen, rest):\n    return str(call('store', pen=pen, limit_s=5.0))"),
        ("运行期报错", "def recover(call, pen, rest):\n    return str(1 / 0)"),
        ("非法返回值", "def recover(call, pen, rest):\n    return 'done'"),
        ("空代码", "   "),
    ]
    headers = ["测试用例", "结束分类", "拦截或拒绝信息"]
    rows = []
    for label, snippet in cases:
        r = program.run_program(snippet, fake_call, "紫笔", ["红笔"])
        refused = next((c["result"]["refused"] for c in r["calls"] if "refused" in c["result"]), None)
        info = refused or r["error"] or ""
        kind = "tool_refused" if refused else r["stopped"]
        rows.append([label, kind, info])
    print(_tab_table(headers, rows, (16, 16)))


def probe_postcondition():
    """Optional 1b: show why check #1 (all pens released) cannot be omitted (0 tokens)."""
    class DummyEp:
        stored_pens = ["蓝笔", "红笔"]  # 紫笔从未返回 released（假设掉出视野）
        holding_pen = False

    fake_look = lambda: {"empty": [16], "unknown": [], "pens": [], "frame": 40.0}
    without_1 = sr.check_postconditions(DummyEp(), "stored", call_look=fake_look, require_released=False)
    with_1 = sr.check_postconditions(DummyEp(), "stored", call_look=fake_look, require_released=True)
    headers = ["核对方式", "核对结果", "原因"]
    rows = [
        ["省略第 1 项（只看夹爪与桌面）", "通过（误放行）" if without_1["passed"] else "未通过", "桌面假空，漏检紫笔未入盒"],
        ["完整三项后置条件", "通过" if with_1["passed"] else "未通过（拦下）", with_1["reason"]],
    ]
    print(_tab_table(headers, rows, (32, 16)))


def probe_skill_lifecycle(skill):
    """Optional 2: tamper code, remove validation record, change robot and re-admit (0 tokens)."""
    with tempfile.TemporaryDirectory(prefix="lab7-life-") as td:
        lib = Path(td) / "lib"
        pkg = lib / sr.SKILL_ID
        shutil.copytree(skill.pkg_dir, pkg)

        def check_load(robot=sr.ROBOT_ID):
            offered, dropped = sr.load_verified_skills(lib, robot=robot)
            if offered:
                return f"已提供（{hskills.STATUS[offered[0]['status']]}）"
            return f"未提供（{dropped[0][1]}）"

        rows = [["初始已验证副本", check_load()]]

        # 1) Edit one line in recover.py without re-admitting
        orig_code = (pkg / "recover.py").read_text(encoding="utf-8")
        (pkg / "recover.py").write_text(orig_code + "# minor comment\n", encoding="utf-8")
        rows.append(["改动 recover.py 一行", check_load()])
        (pkg / "recover.py").write_text(orig_code, encoding="utf-8")

        # 2) Remove validation record
        rec_file = pkg / "records" / f"{sr.ROBOT_ID}-{sr.SKILL_VERSION}.json"
        saved_rec = rec_file.read_text(encoding="utf-8")
        rec_file.unlink()
        rows.append(["删除验证记录", check_load()])
        rec_file.write_text(saved_rec, encoding="utf-8")

        # 3) Change target robot in manifest
        m_path = pkg / "manifest.json"
        orig_m = m_path.read_text(encoding="utf-8")
        m_data = json.loads(orig_m)
        m_data["robots"] = ["so101"]
        m_path.write_text(json.dumps(m_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        rows.append(["清单改为其他机型", check_load()])
        m_path.write_text(orig_m, encoding="utf-8")

        # 4) Re-admit after editing recover.py (demonstrates state recovery with simulated evidence)
        (pkg / "recover.py").write_text(orig_code + "# verified edit\n", encoding="utf-8")
        sr.admit_skill_package(
            pkg,
            bump_evidence=dict(seated_count=3, red_last=True, retained=True, post_passed=True),
            stall_evidence=dict(refused=True, tool_calls=0, sim_advance_s=0.0, still_holding=True),
            regression_evidence=dict(passed=True, detail="模拟回归通过（演示改动后重新验证）"),
        )
        rows.append(["改动后用模拟证据重验", check_load()])

    headers = ["操作", "读取技能库结果"]
    print(_tab_table(headers, rows, (24,)))


def show_all_programs(before='not state["holding_pen"]'):
    """Optional 3: inspect all 10 recorded programs across 3 scenes + precondition filter (0 tokens)."""
    data = sr.load_recording("programs")
    states = sr.load_recording("states")["states"]
    allow_b = program.check_precondition(before, states["bump"])
    allow_s = program.check_precondition(before, states["stall"])
    allow_a = program.check_precondition(before, states["again"])

    headers = ["序号", "行数", "等待 s", "紫色笔滑落结果", "持笔暂停结果", "蓝笔滑落结果", "加前置后持笔"]
    rows = []
    for e in data["entries"]:
        eb, es, ea = e["eval"]["bump"], e["eval"]["stall"], e["eval"]["again"]
        rows.append([
            f"#{e['index']}",
            f"{e['code_lines']}",
            f"{e['reply']['seconds']:.1f}",
            f"{eb['returned']}({eb['seated_count']}/3)",
            f"{es['returned']}({es['seated_count']}/3)",
            f"{ea['returned']}({ea['seated_count']}/3)",
            "允许" if allow_s else "拒绝(0调)",
        ])
    print(f"10 段录制程序全览（前置条件 {before}：紫色笔滑落={'允许' if allow_b else '拒绝'}，持笔暂停={'允许' if allow_s else '拒绝'}，蓝笔滑落={'允许' if allow_a else '拒绝'}）")
    print(_tab_table(headers, rows, (8, 8, 8, 16, 16, 16)))


def run_lesson(key=None, out=None, wait=True):
    """CLI entry matching the Notebook main-line sequence."""
    if key == "summary":
        summary()
        return 0
    if key == "programs":
        show_all_programs()
        return 0

    root = Path(out) if out else None
    sub = (lambda name: root / name) if root else (lambda _name: None)

    bump = start("bump", wait=wait, out=sub("bump"))
    code = bump.program()
    bump.run(code)
    bump.score()

    step = start("bump", mode="step", wait=wait, out=sub("step"))
    step.run()
    compare(step, bump)

    stall = start("stall", wait=wait, out=sub("stall"))
    stall.run(code)
    stall.score()
    stall.show("programs")

    check("True")
    before = 'not state["holding_pen"]'
    check(before)

    guarded = start("stall", wait=wait, out=sub("guarded"))
    guarded.run(code, precondition=before)

    bump.show("after")
    skill = save(code, before, out=sub("skill"))
    admit(skill, bump=bump, stall=guarded)

    again = start("bump", first="紫笔", wait=wait, out=sub("again"))
    again.run(skill=skill)
    again.score()

    summary()
    ok = (
        bump.result["seated_count"] == 3 and bump.result["red_last"] and bump.result["retained"]
        and again.result["seated_count"] == 3 and again.result["red_last"] and again.result["retained"]
        and guarded.exec_result["effective_status"] == "refused"
        and skill.status == "verified"
    )
    return int(not ok)
