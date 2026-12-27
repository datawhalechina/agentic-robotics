"""Core simulation runtime, prompts, postconditions and skill-package admission for Lab 7.

Reuses Lab 6's 500 Hz continuous simulator (`layered_run.Episode`) and independent
physical grader (`layered_score.evaluate`) without modifying `layered.py` or `harness/`.
"""
from contextlib import redirect_stdout
import copy
from datetime import date
from io import StringIO
import json
from pathlib import Path
import re
import shutil
import sys
from time import sleep

HERE = Path(__file__).resolve().parents[2]
SIM = HERE / "sim"
CORE = HERE / "labs" / "core"
for _p in (str(SIM), str(SIM / "penlab"), str(HERE.parent), str(HERE.parents[1]), str(HERE), str(CORE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import mujoco as mj
import numpy as np

import harness.skills as hskills
from harness.tool import Tool
from layered import (
    COLORS, CTRL_DT, LIMIT, MAIN_INSTRUCTION, RECENT, RECOVERY_LIMIT,
    STATUS_LABELS, TOOLS as BASE_TOOLS,
)
from layered_run import Episode, SEED, write
from layered_score import evaluate
import program

RECORDINGS = HERE / "recordings/lab7"
REPO_SKILLS = HERE / "skills"
SKILL_ID = "recover-after-slip"
SKILL_TOOL = "recover_after_slip"
SKILL_VERSION = "1.0.0"
ROBOT_ID = "r17a"
ALL_PENS = frozenset(COLORS)

SCENES = {
    "bump": dict(
        fault_scene="bump", first="蓝笔", pen="紫笔", rest=["红笔"],
        label="紫色笔途中滑落",
        desc="蓝笔已收进笔盒，翻转紫色笔时被外力碰偏，紫色笔滑落到桌面，夹爪是空的。",
    ),
    "stall": dict(
        fault_scene="stall", first="蓝笔", pen="紫笔", rest=["红笔"],
        label="上层失去连接",
        desc="蓝笔已收进笔盒，翻转紫色笔时上层失去连接 8 秒，有效期到期后机械臂停在半空，紫色笔仍留在夹爪里。",
    ),
    "again": dict(
        fault_scene="bump", first="紫笔", pen="蓝笔", rest=["红笔"],
        label="换到蓝笔滑落",
        desc="紫色笔已收进笔盒，翻转蓝笔时被外力碰偏，蓝笔滑落到桌面，夹爪是空的。",
    ),
}

RETURNS = {
    "look": (
        "夹爪空着时返回 {\"empty\": 空位编号列表, \"unknown\": 未看清的位置列表, "
        "\"pens\": 桌上笔的颜色列表, \"frame\": 照片时间}。"
        "夹爪持笔暂停时返回 {\"mode\": \"holding_check\", \"pen\": 笔的颜色, \"gap_mm\": 夹爪开度, "
        "\"clamping\": 是否保持夹紧, \"held_confirmed\": 是否确认笔仍在夹爪里, "
        "\"settled\": 机械臂是否停稳, \"slot_age_s\": 空位照片已过的秒数, \"time\": 时间}。"
    ),
    "store": (
        "返回 {\"status\": 状态, ...}。status 为 released 时另有 pen 和 slot，"
        "中途停下时另有 stage、gap_mm 和 note。status 取值：released 正常松爪抬起；"
        "expired 超过有效期未收到上层确认；limit 达到执行上限；"
        "slip 夹爪开度小于 10 毫米，笔已滑脱；tracking_stop 跟踪偏差或开度超出阈值；"
        "empty 闭合后没有夹住笔；no_opening 没有确认的空位；unclear 桌面照片未能唯一识别这支笔。"
    ),
    "resume": "返回格式与 store 相同。",
    "ask": "返回 {\"answer\": 用户的回答}。",
    "finish": "任务结束。",
}

PROGRAM_SYSTEM_HEAD = (
    "你指挥一台分层控制的机械臂，按用户要求依次收纳桌上的马克笔。\n"
    "找空位、拍桌面和抓放由控制层在 store 内完成。released 只表示夹爪已松开并抬起。\n"
    "请写一个 Python 函数，处理这次中断，并收完剩下的笔。\n"
    "函数的第一行是 def recover(call, pen, rest):\n"
    "pen 是刚才没有收好的那支笔。rest 是其他还没收的笔，按要收的顺序排列。\n"
    "用 call(工具名, 参数名=值) 调用工具，例如 r = call(\"look\")，返回值是字典。\n"
    "函数运行期间你看不到中间结果，要让函数根据每次的返回决定下一步。\n"
    "这个函数以后还会用在别的笔上，不要写死颜色。\n"
    "三支笔都收好时返回 \"stored\"，有笔没收好时返回 \"not_stored\"，无法确认时返回 \"unknown\"。\n"
    f"工具调用合计最多 {LIMIT} 次（含已经执行的），恢复操作合计最多 {RECOVERY_LIMIT} 次。\n"
    "只能用变量、字典、列表、if、for、while，不能 import。不超过 30 行。\n"
    "只输出一个 ```python 代码块，不要解释。\n\n"
)

STEP_SYSTEM = (
    "你指挥一台分层控制的机械臂，按用户要求依次收纳桌上的马克笔。"
    "根据用户原话、进度摘要和最近几次调用返回，每次只调用一个工具。"
    f"所有工具调用合计最多 {LIMIT} 次（含已经执行的），中途停下后的恢复操作合计最多 {RECOVERY_LIMIT} 次。"
    "本系统分决策层和控制层：找空位、拍桌面和 500 Hz 抓放全部由控制层在 store 内完成。"
    "released 只表示夹爪已松开并抬起。不要并行调用。"
    "ask 仅用于用户指令本身存在歧义时；无法确认现场情况时直接调用 finish 汇报 unknown。"
    "全部目标笔都收好后，请调用 finish(status='stored', report=...) 简短汇报。"
)

SKILL_SELECT_SYSTEM = (
    STEP_SYSTEM
    + "如果工具列表里已有经过验证的技能，且当前情况符合该技能描述中的使用条件，"
    "请直接调用该技能完成恢复与后续收笔；若不符合使用条件，请不要调用该技能，照常使用基础工具。"
)


def tool_doc(*, include_control=False):
    names = ("look", "store", "resume", "ask", "finish") if include_control else ("look", "store", "resume")
    lines = ["可以用的工具："]
    for tool in BASE_TOOLS:
        if tool.name not in names:
            continue
        props = tool.parameters.get("properties", {})
        params = "，".join(
            f"{k}（{v['description']}" + (f"，从 {'、'.join(v['enum'])} 里选一个" if "enum" in v else "") + "）"
            for k, v in props.items()
        ) or "无"
        lines.append(f"- {tool.name}：{tool.description}\n  参数：{params}\n  返回：{RETURNS[tool.name]}")
    lines.append("任何一次调用没有被受理时，返回 {\"refused\": 原因}，机械臂不动。")
    return "\n".join(lines)


def extract_code(text):
    """Extract Python code block from model reply."""
    if not text:
        return ""
    found = re.findall(r"```(?:python|py)?\s*\n(.*?)```", text, re.S)
    if found:
        return max(found, key=len).strip()
    if "def recover(" in text:
        return text[text.index("def recover("):].strip()
    return text.strip()


def scene_key_for(scene, first="蓝笔"):
    if scene == "again":
        return "again"
    if scene == "bump" and first == "紫笔":
        return "again"
    if scene in ("bump", "stall") and first == "蓝笔":
        return scene
    raise ValueError(f"不支持的场景组合：scene={scene!r}, first={first!r}")


_EP_SNAP_ATTRS = (
    "history", "end", "recoveries", "discarded", "stored_pens", "desk_pens",
    "empty_slots", "last_obs_time", "last_desk_frame", "gate_demo", "paused",
    "looked_after_stop", "lower_busy", "holding_pen", "fault_triggered",
    "last_stop_report", "bump_trace", "transfers", "wait_windows",
    "timeline_events", "pending_prefetch", "record",
)
_BASE_CACHE = {}


def _capture_episode_base(ep):
    sim = ep.sim
    sig = mj.mjtState.mjSTATE_INTEGRATION
    state = np.empty(mj.mj_stateSize(sim.model, sig))
    mj.mj_getState(sim.model, sim.data, state, sig)
    return dict(
        state=state,
        ep={k: copy.deepcopy(getattr(ep, k)) for k in _EP_SNAP_ATTRS},
        arm=copy.deepcopy(sim.arm_samples),
        pens=copy.deepcopy(sim.pen_samples),
        replay=[p.copy() for p in sim.replay_positions],
        ticks=sim.tick_count,
        log=copy.deepcopy(sim.log),
    )


def _restore_episode_base(ep, snap):
    sim = ep.sim
    mj.mj_setState(sim.model, sim.data, snap["state"], mj.mjtState.mjSTATE_INTEGRATION)
    mj.mj_forward(sim.model, sim.data)
    for k, v in snap["ep"].items():
        setattr(ep, k, copy.deepcopy(v))
    sim.arm_samples = copy.deepcopy(snap["arm"])
    sim.pen_samples = copy.deepcopy(snap["pens"])
    sim.replay_positions = [p.copy() for p in snap["replay"]]
    sim.tick_count = snap["ticks"]
    sim.log = copy.deepcopy(snap["log"])
    sim.closed = False
    ep.save()


def build_interrupted_episode(folder, scene_key, *, seed=SEED, use_cache=True):
    """Build a Lab 6 manual Episode advanced to the post-interrupt moment."""
    spec = SCENES[scene_key]
    ep = Episode(folder, spec["fault_scene"], MAIN_INSTRUCTION, "manual",
                 wait=False, interactive=False, seed=seed)
    cache_key = (scene_key, seed)
    if use_cache and cache_key in _BASE_CACHE:
        _restore_episode_base(ep, _BASE_CACHE[cache_key])
        return ep
    for pen in (spec["first"], spec["pen"]):
        ep.step(lambda *_: None, manual=dict(name="store", arguments=dict(pen=pen)))
    if use_cache:
        _BASE_CACHE[cache_key] = _capture_episode_base(ep)
    return ep


def build_normal_episode(folder, *, seed=SEED):
    """Build a fresh non-fault Episode for 4th-layer regression testing."""
    return Episode(folder, "serial", MAIN_INSTRUCTION, "manual",
                   wait=False, interactive=False, seed=seed)


def make_user_context(ep, *, recent=RECENT):
    shown = ep.history if recent is None else ep.history[max(0, len(ep.history) - recent):]
    return dict(
        instruction=ep.instruction,
        progress=ep.progress_summary(),
        recent_calls=shown,
        omitted_calls=len(ep.history) - len(shown),
    )


def program_messages(ep):
    ctx = make_user_context(ep)
    return [
        dict(role="system", content=PROGRAM_SYSTEM_HEAD + tool_doc(include_control=False)),
        dict(role="user", content=json.dumps(ctx, ensure_ascii=False)),
    ]


def step_messages(ep, *, extra_tools=()):
    ctx = make_user_context(ep)
    system = SKILL_SELECT_SYSTEM if extra_tools else STEP_SYSTEM
    all_tools = list(BASE_TOOLS) + list(extra_tools)
    schemas = [
        dict(type="function", function=dict(
            name=t.name, description=t.description, parameters=t.parameters,
        ))
        for t in all_tools
    ]
    return [
        dict(role="system", content=system),
        dict(role="user", content=json.dumps(ctx, ensure_ascii=False)),
    ], schemas


def detect_required_tools(code_text):
    """Determine which base tools (`look`, `store`, `resume`) the recovery code uses."""
    used = []
    for name in program.ALLOWED_TOOLS:
        if f'"{name}"' in code_text or f"'{name}'" in code_text:
            used.append(name)
    return used or ["look", "store"]


def parse_rest_pens(rest_value):
    """Split a string or list of pen names into an ordered list."""
    if isinstance(rest_value, (list, tuple)):
        return [str(x).strip() for x in rest_value if str(x).strip()]
    if not rest_value:
        return []
    parts = re.split(r"[、,，\s]+", str(rest_value).strip())
    return [p for p in parts if p]


def check_postconditions(ep, returned, *, call_look=None, require_released=True):
    """Verify the 3 Harness postconditions after a recovery program returns 'stored'.

    1. All 3 target pens returned `released` from `store` (cannot be omitted).
    2. Gripper is empty (`not holding_pen`).
    3. A fresh `look()` confirms zero pens remain on the desk.
    """
    if returned != "stored":
        return dict(
            checked=False, passed=None, original=returned, effective=returned,
            items=[], reason="程序未返回 stored，跳过完成条件核对",
        )

    items = []
    ok_all = True
    fail_reason = None

    if require_released:
        missing = [p for p in COLORS if p not in ep.stored_pens]
        ok1 = len(missing) == 0
        items.append(dict(
            name="三支笔的 store 均返回 released",
            ok=ok1,
            detail="全部已返回" if ok1 else f"缺少 {'、'.join(missing)}",
        ))
        if not ok1:
            ok_all = False
            fail_reason = f"未全部返回 released（缺少 {'、'.join(missing)}）"

    ok2 = not ep.holding_pen
    items.append(dict(
        name="夹爪已空",
        ok=ok2,
        detail="夹爪为空" if ok2 else "夹爪仍夹着笔",
    ))
    if not ok2 and ok_all:
        ok_all = False
        fail_reason = "夹爪里仍然夹着笔"

    look_res = None
    if ok_all:
        if call_look is not None:
            look_res = call_look()
        else:
            ev = ep.step(lambda *_: None, manual=dict(name="look", arguments={}))
            look_res = ev["result"]
        if isinstance(look_res, dict) and "pens" in look_res:
            rem = look_res.get("pens", [])
            ok3 = len(rem) == 0
            detail3 = "桌上无剩余笔" if ok3 else f"桌上仍有 {'、'.join(rem)}"
        else:
            ok3 = False
            detail3 = "未能拍到空桌面"
        items.append(dict(name="复拍桌面确认无剩余笔", ok=ok3, detail=detail3))
        if not ok3:
            ok_all = False
            fail_reason = detail3
    else:
        items.append(dict(name="复拍桌面确认无剩余笔", ok=False, detail="前项未通过，未复拍"))

    return dict(
        checked=True,
        passed=ok_all,
        original="stored",
        effective="stored" if ok_all else "not_stored",
        items=items,
        look_result=look_res,
        reason=fail_reason,
    )


def execute_recovery_on_episode(ep, code_text, pen, rest, *, precondition=None,
                                postcondition=False, on_call=None):
    """Run precondition -> restricted subprocess -> optional postcondition on an Episode."""
    state_before = ep.progress_summary()
    t0 = ep.clock

    if precondition is not None:
        allowed = program.check_precondition(precondition, state_before)
        if not allowed:
            return dict(
                precondition=dict(expr=precondition, allowed=False, state=state_before),
                runner=dict(code=code_text, calls=[], printed=[], stopped="precondition_refused",
                            returned=None, error="前置条件不成立，拒绝执行"),
                postcondition=dict(checked=False, passed=None, original=None, effective="refused",
                                   items=[], reason="前置条件不成立"),
                effective_status="refused",
                sim_advance_s=round(ep.clock - t0, 2),
                tool_calls=0,
                refusals=1,
            )

    def host_call(name, args):
        ev = ep.step(lambda *_: None, manual=dict(name=name, arguments=args))
        if on_call is not None:
            on_call(len(ep.history), ev)
        return ev["result"], bool(ep.end)

    runner = program.run_program(code_text, host_call, pen, list(rest))
    returned = runner["returned"]

    if postcondition and runner["stopped"] == "returned" and not ep.end:
        post = check_postconditions(ep, returned)
        effective = post["effective"]
    else:
        post = dict(checked=False, passed=None, original=returned,
                    effective=returned if runner["stopped"] == "returned" else "unknown",
                    items=[], reason=runner["error"])
        effective = post["effective"]

    refusals = sum(1 for c in runner["calls"] if isinstance(c.get("result"), dict) and "refused" in c["result"])
    return dict(
        precondition=dict(expr=precondition, allowed=True, state=state_before) if precondition is not None else None,
        runner=runner,
        postcondition=post,
        effective_status=effective,
        sim_advance_s=round(ep.clock - t0, 2),
        tool_calls=len(runner["calls"]),
        refusals=refusals,
    )


def finish_episode(ep, status, report_text):
    """Finalize Episode cleanly with a finish() call (if not already ended) and grade."""
    if not ep.end:
        final_status = status if status in ("stored", "not_stored", "unknown") else "unknown"
        ep.step(lambda *_: None, manual=dict(
            name="finish", arguments=dict(status=final_status, report=report_text),
        ))
    return evaluate(ep.folder)


SKILL_MD_TEMPLATE = """---
name: {name}
description: {description}
---
1. 调用前先由 Harness 核对前置条件 `{precondition}`，确认夹爪已空。
2. 调用 `{tool}(pen, rest)`，由技能程序重新抓取滑落的笔并收完其余待收的笔。若途中出现异常，程序会查看现场并在允许次数内处理。
3. 程序返回 `"stored"` 后由 Harness 自动核对三项后置条件。任一项不成立或在允许次数内仍未收好时，停止并如实汇报。
"""

SKILL_DESCRIPTION = (
    "笔从夹爪滑落到桌面以后，重新收好这支笔，再按顺序收完其余的笔。"
    "夹爪是空的时候使用，夹爪里还有笔时不要使用。"
)


def build_skill_package(library_root, code_text, precondition, *,
                        version=SKILL_VERSION, robot=ROBOT_ID, description=SKILL_DESCRIPTION):
    """Create a fresh skill package directory (initially status=trial, no validation record)."""
    lib_dir = Path(library_root)
    pkg_dir = lib_dir / SKILL_ID
    if pkg_dir.exists():
        shutil.rmtree(pkg_dir)
    (pkg_dir / "records").mkdir(parents=True, exist_ok=True)

    requires = detect_required_tools(code_text)
    skill_md = SKILL_MD_TEMPLATE.format(
        name=SKILL_ID, description=description, precondition=precondition, tool=SKILL_TOOL,
    )
    (pkg_dir / "SKILL.md").write_text(skill_md, encoding="utf-8")
    (pkg_dir / "recover.py").write_text(code_text.rstrip() + "\n", encoding="utf-8")

    manifest = dict(
        id=SKILL_ID,
        version=version,
        robots=[robot],
        requires=requires,
        records="records/",
        entry=dict(
            tool=SKILL_TOOL,
            file="recover.py",
            function="recover",
            parameters=dict(
                type="object",
                properties=dict(
                    pen=dict(type="string", enum=list(COLORS), description="刚才滑落没收好的那支笔"),
                    rest=dict(type="string", description="其余待收的笔，按顺序用顿号隔开，例如“红笔”"),
                ),
                required=["pen", "rest"],
            ),
            returns="stored、not_stored 或 unknown",
        ),
        scope=dict(
            precondition=precondition,
            hold_condition="由控制层在 store 内部每 2 毫秒检查一次夹爪开度以发现滑脱，并在动作段结束时检查跟踪偏差",
            postconditions=[
                "三支笔的 store 均返回过 released",
                "夹爪已空（holding_pen 为 False）",
                "结束前调用 look 确认桌上无剩余笔",
            ],
            resources=["机械臂与夹爪", "桌上剩余马克笔与笔盒空位"],
            limit_seconds=90,
            on_failure="返回 not_stored 或 unknown，并记录停下原因与各次调用返回",
            on_stop="在两次工具调用之间停止；若控制层正在执行 store，按实验 6 的规则减速停下",
        ),
    )
    write(pkg_dir / "manifest.json", manifest)
    return pkg_dir


def copy_repo_skill(dest_library):
    """Copy the repository skill package into an isolated output directory."""
    src = REPO_SKILLS / SKILL_ID
    dst = Path(dest_library) / SKILL_ID
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)
    return dst


def load_verified_skills(library_root, *, robot=ROBOT_ID, trial=False):
    """Delegate skill discovery & filtering directly to `harness.skills.load`."""
    return hskills.load(robot, list(BASE_TOOLS), trial=trial, library=Path(library_root))


def make_skill_tool(skill):
    """Expose one loaded skill package as a Tool using only its SKILL.md description."""
    entry = skill["manifest"]["entry"]
    desc = skill["description"] + f"返回 {entry['returns']}。"
    return Tool(entry["tool"], desc, entry["parameters"], None)


def admit_skill_package(pkg_dir, *, bump_evidence=None, stall_evidence=None,
                        regression_evidence=None, robot=ROBOT_ID):
    """Run the 4-layer admission check (Theory 7.4) and write validation record if all pass."""
    pkg_dir = Path(pkg_dir)
    layers = []

    # Layer 1: Completeness & manifest parse
    try:
        skill = hskills.parse(pkg_dir)
        manifest = skill["manifest"]
        entry = manifest["entry"]
        code_path = pkg_dir / entry["file"]
        code_text = code_path.read_text(encoding="utf-8")
        program.check_syntax(code_text, require_recover=True)
        precond = manifest["scope"]["precondition"]
        program.check_precondition(precond, {"holding_pen": False})
        ok1 = bool(skill["name"] and skill["description"] and manifest.get("version"))
        detail1 = f"SKILL.md、manifest.json、{entry['file']} 齐全，语法通过"
    except Exception as exc:
        layers.append(dict(layer=1, name="完整", ok=False, detail=str(exc)))
        return dict(passed=False, status="trial", layers=layers, record=None)
    layers.append(dict(layer=1, name="完整", ok=ok1, detail=detail1))

    # Layer 2: Dependencies & robot compatibility
    base_names = {t.name for t in BASE_TOOLS}
    missing = [r for r in manifest["requires"] if r not in base_names]
    ok2 = (robot in manifest["robots"]) and (len(missing) == 0)
    detail2 = (
        f"适用 {robot}，依赖工具 {'、'.join(manifest['requires'])} 均已提供"
        if ok2 else f"机型或依赖不匹配（缺少 {missing}）"
    )
    layers.append(dict(layer=2, name="依赖", ok=ok2, detail=detail2))

    # Layer 3: Trial runs (bump passes with postcondition; stall rejected by precondition)
    if bump_evidence is None or stall_evidence is None:
        raise ValueError("试运行层需要提供紫笔途中滑脱与上层失去连接两项试运行结果")
    bump_ok = bool(bump_evidence.get("seated_count") == 3 and bump_evidence.get("red_last")
                   and bump_evidence.get("retained") and bump_evidence.get("post_passed"))
    stall_ok = bool(stall_evidence.get("refused") and stall_evidence.get("tool_calls") == 0
                    and stall_evidence.get("sim_advance_s") == 0.0 and stall_evidence.get("still_holding"))
    ok3 = bump_ok and stall_ok
    detail3 = (
        "紫色笔滑落 3/3 落底且后置条件通过；连接中断被前置条件拒绝（0 次调用）"
        if ok3 else f"试运行未通过（滑落={bump_ok}，断连拒绝={stall_ok}）"
    )
    layers.append(dict(layer=3, name="试运行", ok=ok3, detail=detail3))

    # Layer 4: Regression (normal 3-pen sorting with skill offered still succeeds cleanly).
    # Bundled regression.json is bound to the baseline recorded program; modified or newly
    # generated code must provide fresh regression_evidence instead of reusing old records.
    if regression_evidence is None:
        reg_path = RECORDINGS / "regression.json"
        prog_path = RECORDINGS / "programs.json"
        current_code = (pkg_dir / manifest["entry"]["file"]).read_text(encoding="utf-8").strip()
        baseline_code = None
        if prog_path.is_file():
            pdata = json.loads(prog_path.read_text(encoding="utf-8"))
            sel = pdata.get("selected_index", 1)
            entries = pdata.get("entries", [])
            if 0 <= sel < len(entries):
                baseline_code = entries[sel]["code"].strip()
        if reg_path.is_file() and baseline_code is not None and current_code == baseline_code:
            reg = json.loads(reg_path.read_text(encoding="utf-8"))
            regression_evidence = dict(
                reg,
                detail="沿用随仓库附带的回归测试记录（当前代码与基准版本一致），无中断连收三支笔 3/3 落底、红笔最后收、没有错误调用技能",
            )
        elif reg_path.is_file():
            regression_evidence = dict(
                passed=False,
                detail="代码已变更，尚未针对当前版本运行回归测试，不能沿用旧版本的回归记录",
            )
        else:
            regression_evidence = dict(passed=False, detail="缺少回归验证记录")
    ok4 = bool(regression_evidence.get("passed"))
    detail4 = regression_evidence.get("detail") or (
        f"无中断连收三支笔，{regression_evidence.get('seated_count', 3)}/3 落底、红笔最后收、没有错误调用技能"
        if ok4 else "回归未通过"
    )
    layers.append(dict(layer=4, name="回归", ok=ok4, detail=detail4))

    passed = all(x["ok"] for x in layers)
    new_status = "verified" if passed else "trial"
    val_record = None
    if passed:
        val_record = dict(
            skill=skill["name"],
            version=manifest["version"],
            robot=robot,
            environment="MuJoCo 仿真，Unitree R1-7A，三支异色马克笔与 21 支已有笔的笔盒（种子 903）",
            digest=hskills.digest(pkg_dir),
            status="verified",
            date=str(date.today()),
            checker="Harness 四层入库检查与独立物理评分器",
            layers=layers,
        )
        rec_path = pkg_dir / manifest.get("records", "records/") / f"{robot}-{manifest['version']}.json"
        rec_path.parent.mkdir(parents=True, exist_ok=True)
        write(rec_path, val_record)

    return dict(passed=passed, status=new_status, layers=layers, record=val_record)


def load_recording(name):
    return json.loads((RECORDINGS / f"{name}.json").read_text(encoding="utf-8"))


def save_recording(name, data):
    RECORDINGS.mkdir(parents=True, exist_ok=True)
    write(RECORDINGS / f"{name}.json", data)
