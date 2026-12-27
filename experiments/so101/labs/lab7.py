"""SO-101 实验 7（有效的做法怎么变成可复用的技能，又由谁来把关？）教学薄封装层。

默认主线与三项离线选做均无需 API 密钥：前三步在独立临时副本中实时运行代码流程、前置检查、
静态入库校验与 MuJoCo 仿真，第四步离线回放预录的大模型决策记录（heights-seed-{8,10,15}.jsonl，
均不含 token 字段），入口门控、技能前后置检查、状态更新与结束前确认均在本地实时执行。
全部运行与技能副本改字测试均在独立临时目录中完成，绝不改动或污染仓库中的 experiments/so101/skills/、
experiments/so101/sim/07/ 或原有旧图目录。
"""
import json
import math
import os
import subprocess
import sys
import tempfile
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
    check_skill_static,
    load_archived_skill_record,
    stage_skill_library,
)
from labs.runner import grade, parse_events, run_legacy

ASSETS_DIR = RECORDINGS_DIR / "lab7"
REC_DIR_07 = SIM_DIR / "07" / "recorded"
REC_SEED8 = REC_DIR_07 / "heights-seed-8.jsonl"
REC_SEED10 = REC_DIR_07 / "heights-seed-10.jsonl"
REC_SEED15 = REC_DIR_07 / "heights-seed-15.jsonl"

MAIN_HEIGHT_SEEDS = (0, 1, 2, 4)  # 对应 16 / 24 / 32 / 48 mm（避开跨平台微差的 40 mm）
SEED_TALL_4 = 4
SEED_NEAR_19 = 19
SEED_SHORT_0 = 0
SEED_SHORT_1 = 1
SEED_LLM_8 = 8
SEED_LLM_10 = 10
SEED_LLM_15 = 15


def _picture(name):
    """仅在 IPython 内核中嵌入实验 7 视觉素材，供 export_so101.py 零偏差解包。"""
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
    print("  3. 配置完成后调用 lab7.live_demo(8)（或在终端运行 python -B experiments/so101 lab7 live），在线模式实时逐步运行")


def _load_record_lines(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def _recorded_stats(record_path):
    raw = _load_record_lines(record_path)
    decs = [r for r in raw if r.get("type") == "decision"]
    wait_s = sum(float(r.get("seconds") or 0.0) for r in decs)
    return len(decs), wait_s


def _stage_and_load_skills(trial=True, include_archived=True):
    """在独立临时目录加载白名单技能库，返回 (offered, dropped, plain_msg, listed_msg, full_msg)。"""
    _ensure_experiments_on_path()
    from harness import skills as hskills
    from harness.decide import compose
    from harness.state import State
    from harness.view import select
    from robots.so101 import connect, lower, tools as so101_tools
    from tasks import heights

    with tempfile.TemporaryDirectory(prefix="so101-lab7-cat-") as td:
        lib = stage_skill_library(Path(td) / "skills", include_archived=include_archived)
        rob = connect(heights.World(SEED_LLM_8))
        tools = so101_tools.tools(rob) + lower.tools(rob)
        offered, dropped = hskills.load("so101", tools, trial=trial, library=lib)
        state = State(rob.now)
        chosen = hskills.selecting(select, offered)
        obs = rob.observe()
        plain = compose(select(heights.INSTRUCTION, obs, [], state))
        listed = compose(chosen(heights.INSTRUCTION, obs, [], state))
        view_full = chosen(heights.INSTRUCTION, obs, [], state)
        view_full["skills"] = [{**item, "body": sk["body"]} for item, sk in zip(view_full["skills"], offered)]
        full = compose(view_full)
        return offered, dropped, plain, listed, full


def turn1_prompt_text():
    """复算带技能目录的首轮真实纯文本用户消息（462 字符，供折叠核对与单测逐字节比对）。"""
    _offered, _dropped, _plain, listed, _full = _stage_and_load_skills(trial=True, include_archived=True)
    return listed


def compare_old_flow():
    """第一步（上）：用既有固定高度流程跑 16/24/32/48 mm 四种高度，暴露双错，返回 None。"""
    _ensure_experiments_on_path()
    from tasks import heights

    rows = []
    seed4_grade = ""
    seed4_g0 = seed4_g1 = seed4_shift = 0.0
    notes = {
        0: "红色积木已叠好，程序却在放置后放弃",
        1: "红色积木已叠好，程序却在放置后放弃",
        2: "红色积木正常叠好，程序报告完成",
        4: "绿色积木已倒在桌垫上，红色积木叠在上方，程序却报告完成",
    }
    for seed in MAIN_HEIGHT_SEEDS:
        h_mm = round(heights.height(seed) * 1000)
        with run_legacy("07", "run.py", [str(seed), "--flow", "stack_flow"]) as res:
            verdict = grade("heights", res.out_dir)
            _hdr, _evs, end, raw = parse_events(res.record_path)
            calls = [r for r in raw if r.get("type") == "tool_call"]
            red_z = calls[-1]["blocks"]["red"][2] * 1000.0
            rows.append([
                f"{h_mm} mm",
                str(seed),
                f"{red_z:.1f}",
                end["reason"],
                "成功" if verdict["passed"] else "失败",
                notes[seed],
            ])
            if seed == SEED_TALL_4:
                seed4_grade = verdict["text"]
                g0 = calls[0]["blocks"]["green"]
                g1 = calls[-1]["blocks"]["green"]
                seed4_g0, seed4_g1 = g0[2] * 1000.0, g1[2] * 1000.0
                seed4_shift = math.dist(g0[:2], g1[:2]) * 1000.0

    print("原有固定高度程序对照  不同高度绿色积木（固定按 32 mm 预设高度，长度单位 mm）")
    print(_tab_table(["高度", "种子", "红高(z)", "结束", "评分", "关键现象"], rows, [8, 8, 8, 8, 8]))
    print(f"评分细节  种子 4 独立评分：{seed4_grade}（绿色积木中心由 {seed4_g0:.1f} 降至 {seed4_g1:.1f} mm，移位 {seed4_shift:.1f} mm）")
    return None


def skill_overview():
    """第一步（中）：说明可执行技能包与外侧挂载通道，并嵌入图 1，返回 None。"""
    print("可执行技能包接入方式（experiments/so101/skills/place-block 与 experiments/so101/sim/07/skills.py）")
    print("  技能包组成  说明文件、清单、放置代码与验证记录同目录管理，对外提供工具 place_on")
    print("  外侧挂载    在编排循环外侧包装工具与门控，不改动循环代码与原有机器人工具")
    print("  内部通道    技能内每次定位、移动和开合仍经原有门控、效果检查并写入执行记录")
    _picture("skill_architecture.svg")
    return None


def compare_seed4():
    """第一步（下）：种子 4 换用可执行技能 place-block，验证 within=place_on 仍走门控并附视频 1，返回 None。"""
    with run_legacy("07", "run.py", [str(SEED_TALL_4), "--flow", "stack_flow"]) as res_old, \
         run_legacy("07", "run.py", [str(SEED_TALL_4), "--trial"], skills_mode="staged", include_archived_skills=False) as res_sk:
        sc_old = grade("heights", res_old.out_dir)
        sc_sk = grade("heights", res_sk.out_dir)
        _h0, _e0, end_old, _raw0 = parse_events(res_old.record_path)
        _h1, _e1, end_sk, raw_sk = parse_events(res_sk.record_path)

        # 直接按 raw 时序提取 within="place_on" 内部移动调用、外层 place_on 与结束确认
        sub_moves = [
            r for r in raw_sk
            if r.get("type") == "tool_call" and r.get("within") == "place_on" and r.get("name") == "move_gripper"
        ]
        outer_place = next(
            r for r in raw_sk
            if r.get("type") == "tool_call" and r.get("name") == "place_on" and "id" in r
        )
        confirm_row = next(r for r in raw_sk if r.get("type") == "confirm")
        confirm_red = next(
            r for r in raw_sk
            if r.get("type") == "tool_call" and r.get("within") == "confirm"
            and r.get("arguments", {}).get("color") == "red"
        )

        move_notes = (
            "按推算顶面 47.8 抬升至搬运高度",
            "越过 48 mm 绿色积木移到正上方",
            "下降到放下高度并核对夹爪仍夹紧",
            "松手后抬至 90.8，再定位两块积木",
        )
        rows = []
        for mv, note in zip(sub_moves, move_notes):
            z_mm = mv["arguments"]["z"] * 1000.0
            err_mm = mv["result"]["position_error"] * 1000.0
            acc = "通过" if mv["result"]["accepted"] else "拒绝"
            rows.append(["技能内", f"{mv['time']:.2f} s", f"move(z={z_mm:.1f})", acc, f"差{err_mm:.1f}", note])

        off_mm = outer_place["result"]["offset"] * 1000.0
        above_mm = outer_place["result"]["above"] * 1000.0
        outer_acc = "通过" if outer_place["result"].get("accepted") else "拒绝"
        outer_ach = outer_place["result"].get("achieved")
        outer_note = (
            f"达到预期效果（高出顶面 {above_mm:.1f}，覆盖绿色积木）"
            if outer_ach is True
            else f"未达到预期效果（achieved={outer_ach}）"
        )
        rows.append([
            "外层",
            f"{outer_place['time']:.2f} s",
            "place_on(red,green)",
            outer_acc,
            f"偏{off_mm:.1f}",
            outer_note,
        ])
        red_z = confirm_red["result"]["z"] * 1000.0
        conf_ok = confirm_row.get("achieved") is True
        rows.append([
            "确认",
            f"{confirm_row['time']:.2f} s",
            "confirm(finish)",
            "通过" if conf_ok else "驳回",
            f"z={red_z:.1f}",
            "结束前确认按推算顶面核对通过" if conf_ok else f"结束前确认未通过（{confirm_row.get('reason', '')}）",
        ])

        print("种子 4 换用可执行技能  48 mm 绿色积木（place-block 试用加载，长度单位 mm）")
        print(_tab_table(["层级", "时刻", "动作", "门控", "读数", "说明"], rows, [8, 8, 24, 8, 8]))
        print(SCORE_HEADER)
        print(f"  原有固定高度程序（{float(end_old['time']):.2f} s）：{sc_old['text']}")
        print(f"  放置技能（place-block，{float(end_sk['time']):.2f} s）：{sc_sk['text']}")
        _picture("seed4_old_vs_skill.mp4")
    return None


def height_gate_overview():
    """第二步（上）：对照四种高度算出的搬运/放下/抬起高度与 40 mm 门控下限，嵌入图 2，返回 None。"""
    rows = [
        ["16 mm", "60", "30", "59", "放下低于 40 mm 夹爪闭合下降下限，必然被门控拒绝"],
        ["24 mm", "60", "38", "67", "放下低于 40 mm 夹爪闭合下降下限，必然被门控拒绝"],
        ["32 mm", "60", "46", "75", "各目标均高于 40 mm，常规布局可达"],
        ["48 mm", "68", "62", "91", "高于 40 mm，但离底座较近时抬至 91 mm 可能超出可达范围"],
    ]
    print("高度公式与 40 mm 门控下限对照（放下=顶面+14，抬起=顶面+43，长度单位 mm）")
    print(_tab_table(["高度", "搬运", "放下", "抬起", "与机械臂既有门控的关系"], rows, [8, 8, 8, 8]))
    _picture("heights_gate_boundary.svg")
    return None


def compare_scope():
    """第二步（下）：种子 19 关/开前置检查与种子 0 拦截对照，嵌入图 3，返回 None。"""
    with run_legacy("07", "run.py", [str(SEED_NEAR_19), "--trial", "--no-scope"],
                    skills_mode="staged", include_archived_skills=False) as r19_off, \
         run_legacy("07", "run.py", [str(SEED_NEAR_19), "--trial"],
                    skills_mode="staged", include_archived_skills=False) as r19_on, \
         run_legacy("07", "run.py", [str(SEED_SHORT_0), "--trial"],
                    skills_mode="staged", include_archived_skills=False) as r0_on:
        sc19_off = grade("heights", r19_off.out_dir)
        sc19_on = grade("heights", r19_on.out_dir)
        sc0_on = grade("heights", r0_on.out_dir)
        _, _, e19_off, raw19_off = parse_events(r19_off.record_path)
        _, _, e19_on, raw19_on = parse_events(r19_on.record_path)
        _, _, e0_on, raw0_on = parse_events(r0_on.record_path)

        p19_off = next(r for r in raw19_off if r.get("type") == "tool_call" and r.get("name") == "place_on" and "id" in r)
        p19_on = next(r for r in raw19_on if r.get("type") == "tool_call" and r.get("name") == "place_on" and "id" in r)
        p0_on = next(r for r in raw0_on if r.get("type") == "tool_call" and r.get("name") == "place_on" and "id" in r)
        sub19_on = sum(1 for r in raw19_on if r.get("type") == "tool_call" and r.get("within") == "place_on")
        sub0_on = sum(1 for r in raw0_on if r.get("type") == "tool_call" and r.get("within") == "place_on")

        rows = [
            ["种子 19", "关闭", "48 mm", "受理" if p19_off["result"]["accepted"] else "拒绝",
             p19_off["result"].get("stopped_at", "-"), f"{float(e19_off['time']):.2f} s",
             "松手后 90.8 不可达，张开的夹爪两指困在红色积木两侧"],
            ["种子 19", "开启", "48 mm", "受理" if p19_on["result"]["accepted"] else "拒绝",
             "入口", f"{float(e19_on['time']):.2f} s",
             "提前查出 91 不可达，原处放回桌垫"],
            ["种子 0", "开启", "16 mm", "受理" if p0_on["result"]["accepted"] else "拒绝",
             "入口", f"{float(e0_on['time']):.2f} s",
             "提前查出 30 低于 40 下限，原处放回桌垫"],
        ]
        print("前置条件检查与门控分工对照（种子 19 关/开前置检查 + 种子 0，长度单位 mm）")
        print(_tab_table(["场景", "前置", "高度", "受理", "停下", "时刻", "关键经过与结局"], rows, [8, 8, 8, 8, 8, 8]))
        print(f"拒绝原因  种子 19：{p19_on['result']['reason']}")
        print(f"拒绝原因  种子 0：{p0_on['result']['reason']}")
        print(SCORE_HEADER)
        print(f"  种子 19（关闭前置检查）：{sc19_off['text']}")
        print(f"  种子 19（开启前置检查）：{sc19_on['text']}")
        print(f"  种子 0（16 mm 开启前置检查）：{sc0_on['text']}")
        _picture("seed19_scope_split.png")
    return None


def admission_demo():
    """第三步：在独立副本中实跑第 1–2 层并核对归档第 3–4 层，再演示改 1 字失效与恢复，嵌入图 4，返回 None。"""
    _ensure_experiments_on_path()
    from harness import skills as hskills

    arch = load_archived_skill_record("place-block", "so101", "1.0.0")
    with tempfile.TemporaryDirectory(prefix="so101-lab7-admit-") as td:
        td = Path(td)
        lib = stage_skill_library(td / "skills", include_archived=True)
        pkg = lib / "place-block"

        static = check_skill_static(pkg)
        digest_clean = static["digest"]
        status_clean = hskills.status(hskills.parse(pkg), "so101")
        with run_legacy("07", "run.py", [str(SEED_TALL_4), "--skills", str(lib)]) as r_clean:
            sc_clean = grade("heights", r_clean.out_dir)
            _, _, e_clean, _ = parse_events(r_clean.record_path)

        # 在独立副本中只改说明正文 1 个字，版本号与记录文件均不动
        sk_md = pkg / "SKILL.md"
        orig_bytes = sk_md.read_bytes()
        sk_md.write_text(sk_md.read_text(encoding="utf-8").replace("依次把夹爪", "逐次把夹爪", 1), encoding="utf-8")
        digest_tampered = hskills.digest(pkg)
        status_tampered = hskills.status(hskills.parse(pkg), "so101")
        with run_legacy("07", "run.py", [str(SEED_TALL_4), "--skills", str(lib)]) as r_tamp:
            sc_tamp = grade("heights", r_tamp.out_dir)
            _, _, e_tamp, _ = parse_events(r_tamp.record_path)

        # 恢复原字节，旧摘要重新匹配
        sk_md.write_bytes(orig_bytes)
        digest_restored = hskills.digest(pkg)
        status_restored = hskills.status(hskills.parse(pkg), "so101")

        l1_ok, l1_note = static["layer1"]
        l2_ok, l2_note = static["layer2"]
        tr = arch["trial"]
        rg = arch["regression"]
        layer_rows = [
            ["第 1 层", "现场", "通过" if l1_ok else "失败", l1_note],
            ["第 2 层", "现场", "通过" if l2_ok else "失败", l2_note],
            ["第 3 层", "归档", "通过",
             f"试运行 {tr['achieved']}/{tr['runs']}（取自已归档 32 mm 叠积木带技能那组的前 {tr['runs']} 回合，不覆盖其他高度或真机）"],
            ["第 4 层", "归档", "通过",
             f"回归 {rg['both']}/100，退步 {len(rg['only_without'])}（同批 100 个种子带技能与不带技能各跑 1 遍，共 200 回合）"],
        ]
        tamper_rows = [
            ["未改动", digest_clean, hskills.STATUS[status_clean], f"{e_clean['reason']}（默认提供 place_on，不开试用开关直接通过）"],
            ["改 1 字", digest_tampered, hskills.STATUS[status_tampered], f"{e_tamp['reason']}（没有名为 place_on 的工具，原记录未改写）"],
            ["已恢复", digest_restored, hskills.STATUS[status_restored], "旧摘要重新匹配（若要保留新版，须升级版本号并重跑完整入库检查）"],
        ]

        print("四层入库检查与内容摘要校验（place-block 1.0.0，在独立副本中执行、不改动仓库）")
        print(_tab_table(["层级", "方式", "结果", "核验内容与覆盖边界"], layer_rows, [8, 8, 8]))
        print("副本改字与恢复对照（版本号与记录文件均不改动，不开试用开关运行种子 4）")
        print(_tab_table(["操作", "摘要", "状态", "加载结果与运行结局"], tamper_rows, [8, 24, 8]))
        print(SCORE_HEADER)
        print(f"  未改动副本（不开试用开关，种子 4）：{sc_clean['text']}")
        print(f"  改 1 字副本（不开试用开关，种子 4）：{sc_tamp['text']}")
        _picture("admission_digest_flow.svg")
    return None


def catalog_and_seed8():
    """第四步（上）：展示 4→3 目录筛选与种子 8 精炼回放，返回 None。"""
    offered, dropped, plain, listed, full = _stage_and_load_skills(trial=True, include_archived=True)
    decs, wait_s = _recorded_stats(REC_SEED8)
    with run_legacy("07", "run.py", [str(SEED_LLM_8), "--record", str(REC_SEED8), "--trial"],
                    skills_mode="staged", include_archived_skills=True) as res8:
        sc8 = grade("heights", res8.out_dir)
        _, _, end8, raw8 = parse_events(res8.record_path)
        read_names = [
            r["arguments"]["name"] for r in raw8
            if r.get("type") == "tool_call" and r.get("name") == "read_skill"
        ]
        place8 = next(r for r in raw8 if r.get("type") == "tool_call" and r.get("name") == "place_on" and "id" in r)
        off_mm = place8["result"]["offset"] * 1000.0
        halted = str(bool(end8.get("halted"))).lower()
        dropped_name = dropped[0][0]["name"] if dropped else "check-by-image"

        print("技能目录筛选与种子 8 回放摘要（40 mm 绿色积木，沿用录制条件开启试用开关，不含 token 字段）")
        print(f"  目录筛选  共 {len(offered) + len(dropped)} 条技能，{dropped_name} 因缺 get_image 被筛掉，余 {len(offered)} 条进入目录")
        print(f"  字符对比  首轮用户消息：不带技能 {len(plain)} 字符 → 带技能目录 {len(listed)} 字符 → 附带全部正文 {len(full)} 字符")
        print(f"  种子 8    {decs} 次决策（跳过录制等待 {wait_s:.2f} s），依次读 {' → '.join(read_names)} 后调 place_on（偏 {off_mm:.1f} mm），未读无关技能")
        stop_note = "机械臂已停止移动" if end8.get("halted") else "机械臂未确认停止"
        print(f"  独立评分  {sc8['text']}（{float(end8['time']):.2f} s 结束，{stop_note}）")
    return None


def compare_seed10_15():
    """第四步（下）：全系列压轴对决种子 10 vs 种子 15，明标 --trial 与 24 回合分母，嵌入视频 2，返回 None。"""
    decs10, wait10 = _recorded_stats(REC_SEED10)
    decs15, wait15 = _recorded_stats(REC_SEED15)
    with run_legacy("07", "run.py", [str(SEED_LLM_10), "--record", str(REC_SEED10), "--trial"],
                    skills_mode="staged", include_archived_skills=True) as res10, \
         run_legacy("07", "run.py", [str(SEED_LLM_15), "--record", str(REC_SEED15), "--trial"],
                    skills_mode="staged", include_archived_skills=True) as res15:
        sc10 = grade("heights", res10.out_dir)
        sc15 = grade("heights", res15.out_dir)
        _, _, end10, raw10 = parse_events(res10.record_path)
        _, _, end15, raw15 = parse_events(res15.record_path)
        p10 = next(r for r in raw10 if r.get("type") == "tool_call" and r.get("name") == "place_on" and "id" in r)
        p15 = next(r for r in raw15 if r.get("type") == "tool_call" and r.get("name") == "place_on" and "id" in r)

        rows = [
            ["种子 10", f"{decs10} 次", f"{wait10:.1f} s", f"{p10['time']:.2f} s",
             "在原处 40 mm 放回桌垫", end10["reason"], "失败" if not sc10["passed"] else "成功"],
            ["种子 15", f"{decs15} 次", f"{wait15:.1f} s", f"{p15['time']:.2f} s",
             "移到上方 40 mm 处松手", end15["reason"], "成功" if sc15["passed"] else "失败"],
        ]
        print("文本技能约束对照  种子 10 vs 种子 15（均为 16 mm，沿用录制条件开启试用开关，不含 token 字段）")
        print(_tab_table(["种子", "决策", "等待", "拒绝", "后续", "结束", "评分"], rows, [8, 8, 8, 8, 24, 8]))
        print("关键分叉  两回合 place_on 均因放下 0.030 米低于 0.04 米门控被拒，种子 10 里大模型遵守禁止说明原处放回并放弃")
        print("绕开经过  种子 15 里大模型违背禁止说明，指挥机械臂移到绿色积木正上方 40 mm 处松手（门控仅拦低于 40 mm，未拦在 40 mm 处张开），红色积木落在上面（偏 3.5 mm）")
        print("批量统计  此前 24 个 16/24 mm 回合中 place_on 均被拒：17 个放回放弃，7 个自行指挥机械臂松手（仅 4 个落在上面、2 个没放上、1 个撞倒绿色积木）")
        print("边界结论  文本技能只是建议，大模型可能照办也可能绕开，不能逾越的安全红线必须写进代码门控")
        print(SCORE_HEADER)
        print(f"  种子 10（遵从说明放回，{float(end10['time']):.2f} s）：{sc10['text']}")
        print(f"  种子 15（违背说明在 40 mm 处松手，{float(end15['time']):.2f} s）：{sc15['text']}")
        _picture("seed10_vs_seed15.mp4")
    return None


def catalog_demo():
    """选做 1（离线）：完整查看 4 条技能筛选、首轮提示词字符增长与种子 8 逐轮按需读正文轨迹，返回 None。"""
    _ensure_experiments_on_path()
    from harness import skills as hskills

    offered, dropped, plain, listed, full = _stage_and_load_skills(trial=True, include_archived=True)
    reasons = {sk["name"]: rsn for sk, rsn in dropped}
    all_sk = sorted(offered + [sk for sk, _ in dropped], key=lambda s: s["name"])
    cat_rows = []
    for sk in all_sk:
        kind = "可执行" if "entry" in sk["manifest"] else "文本"
        st_cn = hskills.STATUS[sk["status"]]
        verdict = "不提供：" + reasons[sk["name"]] if sk["name"] in reasons else "进入目录"
        cat_rows.append([sk["name"], kind, st_cn, f"{len(sk['body'])} 字", verdict])

    print("1. 四条技能筛选结果（SO-101，允许 --trial，含 place-block 归档已验证记录）")
    print(_tab_table(["技能", "形式", "状态", "正文", "筛选结果"], cat_rows, [24, 8, 8, 8]))
    desc_chars = sum(len(s["name"]) + len(s["description"]) for s in offered)
    body_chars = sum(len(s["body"]) for s in offered)
    print(f"字符统计  目录 3 条名称与描述共 {desc_chars} 字符，三条正文共 {body_chars} 字符")
    print(f"首轮用户消息  不带技能 {len(plain)} 字符 → 带技能目录 {len(listed)} 字符 → 附带全部正文 {len(full)} 字符")

    with run_legacy("07", "run.py", [str(SEED_LLM_8), "--record", str(REC_SEED8), "--trial"],
                    skills_mode="staged", include_archived_skills=True) as res8:
        sc8 = grade("heights", res8.out_dir)
        _, _, end8, raw8 = parse_events(res8.record_path)
        trace_rows = []
        for r in raw8:
            if r.get("type") == "tool_call" and "id" in r:
                nm = r["name"]
                args = r.get("arguments") or {}
                if nm == "read_skill":
                    trace_rows.append([str(r["id"]), f"{r['time']:.2f} s", f"read_skill({args['name']})", "下轮起把该技能正文加入输入"])
                elif nm == "grasp":
                    trace_rows.append([str(r["id"]), f"{r['time']:.2f} s", "grasp(red)", "按 stack-blocks 调用下层抓取"])
                elif nm == "query" and r["result"].get("running") is False:
                    trace_rows.append([str(r["id"]), f"{r['time']:.2f} s", "query(wait=2)", "红色积木抓起并抬至搬运高度"])
                elif nm == "place_on":
                    off_mm = r["result"]["offset"] * 1000.0
                    trace_rows.append([str(r["id"]), f"{r['time']:.2f} s", "place_on(red,green)", f"按 40 mm 顶面一次放上（偏 {off_mm:.1f} mm）"])
                elif nm == "rest":
                    trace_rows.append([str(r["id"]), f"{r['time']:.2f} s", "rest()", "收回机械臂准备结束确认"])
        print("2. 种子 8 按需读正文关键轨迹（pick-moving-block 全程未读入）")
        print(_tab_table(["步", "时刻", "调用", "按需读入与执行经过"], trace_rows, [8, 8, 32]))
        print(SCORE_HEADER)
        print(f"  种子 8（{float(end8['time']):.2f} s）：{sc8['text']}")
    return None


def rule_demo():
    """选做 2（离线）：把低位下降门控换为 --rule empty（只拦空夹爪），在 16/24 mm 上对照前后结局，返回 None。"""
    rows = []
    scores = []
    for seed, h_lbl in ((SEED_SHORT_0, "16 mm"), (SEED_SHORT_1, "24 mm")):
        for label, extra in (("默认", []), ("--rule empty", ["--rule", "empty"])):
            with run_legacy("07", "run.py", [str(seed), "--trial", *extra],
                            skills_mode="staged", include_archived_skills=False) as res:
                sc = grade("heights", res.out_dir)
                _, _, end, raw = parse_events(res.record_path)
                pl = next(r for r in raw if r.get("type") == "tool_call" and r.get("name") == "place_on" and "id" in r)
                acc = "受理" if pl["result"]["accepted"] else "拒绝"
                ach = pl["result"].get("achieved")
                if not pl["result"]["accepted"]:
                    note = "入口前置检查被 40 mm 夹爪闭合下降门控拒绝，放回桌垫"
                elif ach is None:
                    note = "放下后机械臂遮挡相机（achieved=None），收回重测后确认通过"
                else:
                    off_mm = pl["result"]["offset"] * 1000.0
                    note = f"一次放上并确认通过（水平偏差 {off_mm:.1f} mm）"
                rows.append([f"{h_lbl}({seed})", label, acc, end["reason"], "成功" if sc["passed"] else "失败", note])
                scores.append((f"{h_lbl} 种子 {seed}（{label}）", sc["text"]))

    print("替换 40 mm 夹爪闭合下降门控对照（默认 open_when_low 拦开口宽度 <50 mm vs --rule empty 仅拦开口宽度 <28 mm）")
    print(_tab_table(["高度", "门控", "受理", "结束", "评分", "关键经过"], rows, [16, 16, 8, 8, 8]))
    print(SCORE_HEADER)
    for tag, txt in scores:
        print(f"  {tag}：{txt}")
    return None


def check_full_demo(runs=30, seeds=100):
    """选做 3（离线）：在独立临时副本目录中实跑完整 check_skill.py 四层入库检查（默认 200 回合，不改动仓库），返回 None。"""
    runs, seeds = int(runs), int(seeds)
    total_ep = seeds * 2
    print(f"独立副本完整入库检查  place-block（回归 {seeds} 个种子有无技能对照共 {total_ep} 回合，试运行复用带技能那组的前 {runs} 回合，不改动仓库）")
    if total_ep >= 100:
        print("运行提示  完整 200 回合约需 1.5–2 分钟，全部记录仅写入临时目录并在结束后自动清理")
    with tempfile.TemporaryDirectory(prefix="so101-lab7-fullcheck-") as td:
        td = Path(td)
        staged = stage_skill_library(td / "skills", include_archived=False)
        done = subprocess.run(
            [
                sys.executable,
                str(SIM_DIR / "tools/check_skill.py"),
                str(staged / "place-block"),
                "--robot", "so101",
                "--task", "stack",
                "--flow", "place_flow",
                "--runs", str(runs),
                "--seeds", str(seeds),
            ],
            cwd=td,
            capture_output=True,
            text=True,
            check=True,
        )
        for line in done.stdout.strip().splitlines():
            print("  " + line)
        rec_file = staged / "place-block" / "records" / "so101-1.0.0.json"
        rec = json.loads(rec_file.read_text(encoding="utf-8"))
        arch = load_archived_skill_record("place-block", "so101", "1.0.0")
        same = (rec.get("digest") == arch.get("digest") and rec.get("status") == arch.get("status"))
        cmp_note = "与归档记录一致" if same else f"与归档记录不一致（归档为 {arch.get('status')} / {arch.get('digest')}）"
        print(f"副本核对  状态={rec['status']}，16 位摘要={rec['digest']}（{cmp_note}，仓库内 skills/ 未作任何改动）")
    return None


def live_demo(seed=SEED_LLM_8):
    """可选在线体验：配置密钥后在线调用大模型运行不同高度回合，未配置时打印安全提示，返回 None。"""
    has_key, key_name, model_name = _has_live_api_key()
    if not has_key:
        _print_live_config_hint(key_name, model_name)
        return None
    seed = int(seed)
    print(f"在线调用大模型  不同高度任务种子 {seed}（模型 {model_name}，允许 --trial 加载试用文本技能，实时逐步运行）")
    with run_legacy("07", "run.py", [str(seed), "--decide", "model", "--trial"],
                    skills_mode="staged", include_archived_skills=True) as res:
        sc = grade("heights", res.out_dir)
        _, _, end, raw = parse_events(res.record_path)
        decs = sum(1 for r in raw if r.get("type") == "decision")
        wait_s = sum(float(r.get("seconds") or 0.0) for r in raw if r.get("type") == "decision")
        halted = str(bool(end.get("halted"))).lower()
        print(f"循环结束  {float(end.get('time', 0.0)):.2f} s  {end.get('reason')}：{end.get('text')}（halted={halted}）")
        print(f"耗时对照  在线等待大模型 {wait_s:.1f} s（{decs} 次决策），仿真总耗时 {float(end.get('time', 0.0)):.1f} s")
        print(SCORE_HEADER)
        print(f"  {sc['text']}")
    return None


def build_assets():
    """在独立临时目录中实跑实验 7 案例，生成 recordings/lab7/ 全部 6 份视觉素材。"""
    from sim.rendering.render_lab7 import render_lab7_assets

    return render_lab7_assets(out_dir=ASSETS_DIR)


CLI_HELP = "实验 7 技能与技能库（离线全主线或指定选做）"
CLI_TASKS = ("catalog", "rule", "check-full", "live")


def run_lesson(task_name=None):
    """CLI 入口：与 07.ipynb 主线单元格按完全相同顺序与输出逐字节对齐。"""
    if task_name is None:
        compare_old_flow()
        skill_overview()
        compare_seed4()
        height_gate_overview()
        compare_scope()
        admission_demo()
        catalog_and_seed8()
        compare_seed10_15()
        return None
    if task_name == "catalog":
        return catalog_demo()
    if task_name == "rule":
        return rule_demo()
    if task_name in ("check-full", "check_full"):
        return check_full_demo()
    if task_name == "live":
        return live_demo()
    if task_name == "assets":
        built = build_assets()
        for path in built:
            print(f"已生成 {Path(path).name} ({Path(path).stat().st_size / 1024:.1f} KB)")
        return None
    raise ValueError(f"未知的实验 7 子命令：{task_name!r}")
