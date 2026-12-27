"""SO-101 实验 2（哪些指令应该在动手前拦住？）教学薄封装层。

全部主线与选做均在本地直接运行，无需大模型与 API 密钥：底层通过隔离子进程调用
experiments/so101/sim/02/{run_bad_calls.py, run_with_gate.py, show_tools.py} 与独立评分器
experiments/so101/sim/grader/stack.py，绝不改动或污染仓库中的 experiments/so101/sim/02/ 或 robots/so101/tools.py。
"""
from concurrent.futures import ThreadPoolExecutor
import copy
from dataclasses import replace
import json
import math
import re
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parents[1]
for _p in (str(_HERE), str(_HERE / "sim"), str(_HERE.parent), str(_HERE.parents[1])):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from labs.common import (
    RECORDINGS_DIR,
    SCORE_HEADER,
    _ensure_experiments_on_path,
    _tab_table,
)
from labs.runner import grade, parse_events, run_legacy

ASSETS_DIR = RECORDINGS_DIR / "lab2"
_BAD_CALL_CACHE = {}

CASE_LABELS = {
    1: "工具名拼写错误",
    2: "缺少必填参数 z",
    3: "高度写成 z=0",
    4: "毫米误作 z=12",
    5: "目标离底座太近",
    6: "夹爪闭合下降",
}
SEED_KEY_STEPS = (4, 5, 6, 10)
SEED_ACTION_LABELS = {
    4: "move_gripper(z=60)",
    5: "move_gripper(z=12)",
    6: "set_gripper(close)",
    10: "set_gripper(open)",
}


def _picture(name):
    """仅在 IPython 内核中嵌入实验 2 视觉素材，供 export_so101.py 零偏差解包。"""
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


def _classify_gate_layer(reason):
    """按 experiments/so101/sim/02/gate.py 的四层顺序识别拒绝原因对应的拦截层级。"""
    if not reason:
        return "全部通过"
    if reason.startswith("没有名为"):
        return "第 1 层 工具名"
    if "没有名为" in reason or reason.startswith("缺少参数"):
        return "第 2 层 参数名"
    if reason.startswith("参数 "):
        return "第 3 层 参数值"
    return "第 4 层 前提"


def _parse_bad_calls_stdout(stdout):
    """解析 experiments/so101/sim/02/run_bad_calls.py 的标准输出，提取 6 个用例的反应与物理指标。"""
    entries = {}
    cur = None
    for raw_line in stdout.splitlines():
        m_head = re.match(r"^(\d+)\s+([^：]+)：(.+)$", raw_line)
        if m_head:
            num = int(m_head.group(1))
            cur = {
                "num": num,
                "mistake": m_head.group(2).strip(),
                "call_text": m_head.group(3).strip(),
                "kind": "",
                "detail": "",
                "moved_mm": 0,
                "pressed_n": 0,
                "pushed_mm": 0,
            }
            entries[num] = cur
            continue
        if cur is None:
            continue
        line = raw_line.strip()
        if line.startswith("异常 "):
            cur["kind"] = "exception"
            cur["detail"] = line[len("异常 "):]
        elif line.startswith("拒绝："):
            cur["kind"] = "rejected"
            cur["detail"] = line[len("拒绝："):]
        elif line.startswith("返回 "):
            cur["kind"] = "returned"
            cur["detail"] = line[len("返回 "):]
        else:
            m_stat = re.match(
                r"^夹爪移动\s+(\d+)\s+mm，对桌垫的压力\s+(\d+)\s+N，红色积木移动\s+(\d+)\s+mm$",
                line,
            )
            if m_stat:
                cur["moved_mm"] = int(m_stat.group(1))
                cur["pressed_n"] = int(m_stat.group(2))
                cur["pushed_mm"] = int(m_stat.group(3))
    return entries


def _run_bad_calls_cached(gate=False, force=False):
    key = bool(gate)
    if key in _BAD_CALL_CACHE and not force:
        return _BAD_CALL_CACHE[key]
    args = ["--gate"] if key else []
    with run_legacy("02", "run_bad_calls.py", args) as res:
        parsed = _parse_bad_calls_stdout(res.stdout)
        records = {}
        suffix = "-gate" if key else ""
        for num in range(1, 7):
            rec_path = res.out_dir / f"bad-call-{num}{suffix}" / "record.jsonl"
            if rec_path.is_file():
                _hdr, events, _end, _raw = parse_events(rec_path)
                records[num] = events
        bundle = {"parsed": parsed, "records": records}
    _BAD_CALL_CACHE[key] = bundle
    return bundle


def tools():
    """第一步展示 SO-101 封装好的 5 个工具及其参数规格。"""
    _ensure_experiments_on_path()
    from robots.so101 import connect
    from robots.so101.tools import tools as so101_tools
    from tasks import stack

    offered = so101_tools(connect(stack.World(1)))
    by_name = {t.name: t for t in offered}
    rows = [
        ["get_robot_state", "观测", "返回夹爪当前位置与开口宽度"],
        ["locate", "观测", "定位积木坐标与朝向（color: red/green/blue）"],
        ["move_gripper", "动作", "移动夹持点到目标坐标（必填 x/y/z，单位米，选填 yaw）"],
        ["set_gripper", "动作", "张开或闭合夹爪（state: open/close）"],
        ["rest", "动作", "把机械臂收回至初始姿态"],
    ]
    props = by_name["move_gripper"].parameters["properties"]
    xr = f"{props['x']['minimum']:.2f}..{props['x']['maximum']:.2f} m"
    yr = f"{props['y']['minimum']:.2f}..{props['y']['maximum']:.2f} m"
    zr = f"{props['z']['minimum']:.2f}..{props['z']['maximum']:.2f} m"

    print(f"工具清单（experiments/so101/sim/robots/so101/tools.py，共 {len(offered)} 个工具）")
    print(_tab_table(["工具", "类别", "作用"], rows, [16, 8]))
    print(f"move_gripper 范围  x: {xr}，y: {yr}，z: {zr}（桌垫表面为 0）")
    return None


def show_tools():
    """辅助查看：运行 experiments/so101/sim/02/show_tools.py，打印由工具定义自动生成的完整说明文字。"""
    with run_legacy("02", "show_tools.py") as res:
        print(res.stdout.rstrip())
    return None


def bad_calls(gate=False):
    """第一步（gate=False）与第二步（gate=True）：依次测试 6 类错误调用。"""
    bundle = _run_bad_calls_cached(gate=gate, force=True)
    parsed = bundle["parsed"]

    if not gate:
        rows = []
        for num in range(1, 7):
            item = parsed[num]
            if item["kind"] == "exception":
                exc_name = item["detail"].split("：", 1)[0]
                outcome = f"抛 {exc_name}"
            else:
                outcome = "accepted=true"
            if num == 3:
                block_note = f"{item['pushed_mm']}（压向桌垫）"
            elif num == 6:
                block_note = f"{item['pushed_mm']}（被推偏）"
            else:
                block_note = str(item["pushed_mm"])
            rows.append([
                str(num),
                CASE_LABELS[num],
                outcome,
                str(item["moved_mm"]),
                str(item["pressed_n"]),
                block_note,
            ])
        print("错误调用测试（无门控，experiments/so101/sim/02/run_bad_calls.py，6 组用例均在种子 1 桌面，初始悬停 z = 60 mm）")
        print(_tab_table(
            ["用例", "错误项", "结果", "夹爪位移(mm)", "桌垫压力(N)", "红色积木位移(mm)"],
            rows,
            [8, 16, 16, 16, 16],
        ))
        c3, c6 = parsed[3], parsed[6]
        print(
            f"不报错的碰撞  用例 3 仿真检测到桌垫压力 {c3['pressed_n']} N（仅限仿真），"
            f"用例 6 夹爪闭合下降推偏红色积木 {c6['pushed_mm']} mm"
        )
        _picture("silent_collisions.png")
        return None

    rows = []
    rejected_cnt = 0
    total_moved = 0
    total_pressed = 0
    total_pushed = 0
    for num in range(1, 7):
        item = parsed[num]
        reason = item["detail"]
        is_rejected = item["kind"] == "rejected"
        rejected_cnt += int(is_rejected)
        total_moved += item["moved_mm"]
        total_pressed += item["pressed_n"]
        total_pushed += item["pushed_mm"]
        rows.append([
            str(num),
            CASE_LABELS[num],
            _classify_gate_layer(reason) if is_rejected else "未拦截",
            "false" if is_rejected else "true",
            reason,
        ])
    print("错误调用测试（开启 4 层门控，experiments/so101/sim/02/run_bad_calls.py --gate，种子 1 同一组 6 个用例）")
    print(_tab_table(["用例", "错误项", "拦截层", "受理", "拒绝原因"], rows, [8, 16, 16, 8]))
    all_word = "全部" if rejected_cnt == len(rows) else ""
    print(
        f"门控统计  {rejected_cnt} / {len(rows)} {all_word}在动作前拒绝（accepted=false），"
        f"夹爪位移 {total_moved} mm、桌垫压力 {total_pressed} N、红色积木位移 {total_pushed} mm"
    )
    _picture("gate_layers.svg")
    return None


def compare_case(case=6):
    """第二步对照：比较指定错误用例在无门控与开启门控下的执行记录，并在用例 6 展示双栏动作回放。"""
    case = int(case)
    if case not in CASE_LABELS:
        raise ValueError(f"用例编号须在 1 到 6 之间，收到：{case}")
    raw_b = _run_bad_calls_cached(gate=False)
    gate_b = _run_bad_calls_cached(gate=True)

    ev_raw = raw_b["records"][case][-1]
    ev_gate = gate_b["records"][case][-1]
    hover_ev = gate_b["records"][case][-2]
    hover_z = hover_ev["observation"]["gripper_position"][2] * 1000.0
    hover_t = hover_ev["time"]
    target_z = ev_raw["arguments"].get("z")
    target_str = f"目标 z = {target_z * 1000:.1f} mm，" if isinstance(target_z, (int, float)) else ""

    def _row(label, ev, item):
        res = ev["result"]
        if "exception" in res:
            acc, reached, err_s = "异常", "-", "-"
        else:
            acc = "true" if res.get("accepted") else "false"
            if "reached" in res:
                reached = "true" if res["reached"] else "false"
            else:
                reached = "未执行"
            err = res.get("position_error")
            err_s = f"{err * 1000:.1f}" if isinstance(err, (int, float)) else "-"
        return [
            label,
            f"{ev['time']:.2f} s",
            acc,
            reached,
            err_s,
            str(item["pushed_mm"]),
        ]

    rows = [
        _row("无门控", ev_raw, raw_b["parsed"][case]),
        _row("加门控", ev_gate, gate_b["parsed"][case]),
    ]
    print(f"用例 {case} 执行记录对照（{CASE_LABELS[case]}，{target_str}悬停就位 z = {hover_z:.1f} mm，t = {hover_t:.2f} s）")
    print(_tab_table(
        ["模式", "时刻", "受理", "到位", "三维误差(mm)", "红色积木位移(mm)"],
        rows,
        [8, 8, 8, 8, 16],
    ))
    print("门控返回  " + json.dumps(ev_gate["result"], ensure_ascii=False))
    print("处理原则  直接拒绝并写入执行记录，不自动截断或修改参数")
    if case == 6:
        _picture("closed_descent_compare.mp4")
    return None


def _run_and_grade_gated_one(seed):
    with run_legacy("02", "run_with_gate.py", [str(seed)]) as r:
        verdict = grade("stack", r.out_dir)
        _hdr, events, _end, _raw = parse_events(r.record_path)
        rejected = sum(1 for ev in events if not ev["result"].get("accepted"))
        return seed, len(events), rejected, verdict["passed"], verdict["text"]


def batch(first=0, last=10):
    """第三步批量检验：在独立临时目录中批量运行 02/run_with_gate.py 与独立评分器。"""
    first, last = int(first), int(last)
    if last <= first:
        raise ValueError("区间上限必须大于起点")
    seeds = list(range(first, last))
    workers = min(4, len(seeds))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(_run_and_grade_gated_one, seeds))

    total_calls = sum(c for _, c, _, _, _ in results)
    total_rejected = sum(rej for _, _, rej, _, _ in results)
    passed = sum(1 for _, _, _, ok, _ in results if ok)
    failed = [s for s, _, _, ok, _ in results if not ok]

    print(f"批量核验  种子 {first} 到 {last - 1}（共 {len(results)} 个回合，experiments/so101/sim/02/run_with_gate.py）")
    print(f"  工具调用与门控  共 {total_calls} 次调用，被门控拒绝 {total_rejected} 次")
    print(f"  {SCORE_HEADER}    {passed} / {len(results)} 通过，失败种子 {failed}")
    return None


def run(seed=51):
    """第三步：带门控运行指定种子并核验独立评分，暴露静态入口门控的盲区。"""
    seed = int(seed)
    _ensure_experiments_on_path()
    from tasks import stack

    w0 = stack.World(seed)
    green0 = w0.block("green")

    with run_legacy("02", "run_with_gate.py", [str(seed)]) as r:
        verdict = grade("stack", r.out_dir)
        _hdr, events, _end, _raw = parse_events(r.record_path)
        script_out = r.stdout.strip() or "无输出"

    total = len(events)
    accepted = sum(1 for ev in events if ev["result"].get("accepted"))
    rejected = total - accepted
    by_idx = {ev["index"]: ev for ev in events}

    rows = []
    step5_err_mm = None
    for idx in SEED_KEY_STEPS:
        ev = by_idx[idx]
        res = ev["result"]
        acc_s = "true" if res.get("accepted") else "false"
        if "reached" in res:
            reached_s = "true" if res["reached"] else "false"
            err_mm = res["position_error"] * 1000.0
            ret_s = f"{err_mm:.1f}"
        else:
            reached_s = "-"
            ret_s = f"{res['width'] * 1000:.1f}" if "width" in res else "-"

        gp_z = ev["observation"]["gripper_position"][2] * 1000.0
        g_shift = math.dist([green0.x, green0.y], ev["blocks"]["green"][:2]) * 1000.0
        r_z = ev["blocks"]["red"][2] * 1000.0

        if idx == 4:
            note = "悬停红色积木上方"
        elif idx == 5:
            step5_err_mm = res["position_error"] * 1000.0
            if res.get("reached"):
                note = "下降到位"
            else:
                note = f"停在 {gp_z:.1f} mm，夹指压住绿色积木"
        elif idx == 6:
            if g_shift >= 5.0:
                note = f"未查返回值，照常闭合夹爪，绿色积木偏移 {g_shift:.1f}"
            else:
                note = "夹住红色积木，绿色未动"
        else:
            if r_z >= 40.0:
                note = f"红色积木停在 {r_z:.1f} 高处"
            else:
                note = "在旧坐标处松手，红色积木滑落到桌垫上"

        rows.append([
            str(idx),
            f"{ev['time']:.2f} s",
            SEED_ACTION_LABELS[idx],
            acc_s,
            reached_s,
            ret_s,
            note,
        ])

    print(f"带门控运行  种子 {seed}（{total} 次调用：{accepted} 次受理，{rejected} 次拒绝，长度单位 mm）")
    print(_tab_table(["步", "时刻", "动作", "受理", "到位", "返回", "现象"], rows, [8, 8, 24, 8, 8, 8]))
    print(SCORE_HEADER)
    print(f"  {verdict['text']}（脚本自报：{script_out}）")
    if step5_err_mm is not None and by_idx[5]["result"].get("reached") is False:
        print(
            f"盲区定位  第 5 步 accepted=true 却返回 reached=false（三维位置误差 {step5_err_mm:.1f} mm），"
            "静态门控无法预知运动途中碰撞"
        )
    if seed == 51:
        _picture("seed51_gate_boundary.png")
    return None


def show_record(seed=51):
    """辅助查看：打印带门控脚本在指定种子上的全部 12 次工具调用记录。"""
    seed = int(seed)
    with run_legacy("02", "run_with_gate.py", [str(seed)]) as r:
        _hdr, events, _end, _raw = parse_events(r.record_path)
    print(f"种子 {seed} 完整调用记录（共 {len(events)} 次，长度单位 mm）")
    for ev in events:
        res = ev["result"]
        acc = "受理" if res.get("accepted") else "拒绝"
        if "reached" in res:
            extra = f"reached={str(res['reached']).lower():<5} 误差={res['position_error'] * 1000:4.1f}"
        elif "width" in res:
            extra = f"开口宽度={res['width'] * 1000:4.1f}"
        elif "x" in res:
            color = ev["arguments"].get("color", "")
            c_tag = f"color={color:<5} " if color else ""
            extra = f"{c_tag}x={res['x'] * 1000:5.1f} y={res['y'] * 1000:6.1f}"
        else:
            extra = json.dumps(res, ensure_ascii=False)
        gp_z = ev["observation"]["gripper_position"][2] * 1000.0
        print(f"  {ev['index']:>2}  {ev['time']:5.2f} s  {ev['name']:<12}  {acc}  爪高 {gp_z:4.1f}  {extra}")
    return None


def try_call(name, gripper="open", **arguments):
    """选做 1 交互接口：自由构造工具名、夹爪开合状态与参数，检验是否通过 4 层门控及拦截层级。"""
    _ensure_experiments_on_path()
    from harness.gate import check
    from harness.tool import call
    from robots.so101 import connect
    from robots.so101.tools import rules as so101_rules
    from robots.so101.tools import tools as so101_tools
    from tasks import stack

    if gripper not in ("open", "close"):
        raise ValueError("gripper 只接受 'open' 或 'close'")

    world = stack.World(1)
    robot = connect(world)
    offered = so101_tools(robot)
    rules = so101_rules(robot)
    red = world.block("red")
    x0, y0, yaw0 = round(red.x, 4), round(red.y, 4), round(red.yaw, 4)

    call(offered, "set_gripper", {"state": gripper})
    call(offered, "move_gripper", {"x": x0, "y": y0, "z": 0.06, "yaw": yaw0})
    obs = robot.observe()
    reason = check(offered, name, arguments, obs, rules)
    layer = _classify_gate_layer(reason)
    arg_str = ", ".join(f"{k}={v!r}" for k, v in arguments.items())

    print(f"入口门控测试  {name}({arg_str})")
    print(f"  当前状态  夹爪={gripper}（开口宽度 {obs['gripper_width'] * 1000:.1f} mm），夹持点 z = {obs['gripper_position'][2] * 1000:.1f} mm")
    if reason:
        print(f"  门控判定  accepted=false（{layer} 拦截）")
        print(f"  拒绝原因  {reason}")
    else:
        print("  门控判定  accepted=true（全部 4 层门控通过，仅做入口检查未驱动机械臂）")
    return None


def try_demo():
    """选做 1 命令行示例：用 4 组自定义参数集中测试第 3 层枚举/下限与第 4 层可达性/闭合低降拦截。"""
    _ensure_experiments_on_path()
    from harness.gate import check
    from harness.tool import call
    from robots.so101 import connect
    from robots.so101.tools import rules as so101_rules
    from robots.so101.tools import tools as so101_tools
    from tasks import stack

    probes = [
        ("枚举越界测试", "open", "set_gripper", {"state": "half"}),
        ("高度低于下限", "open", "move_gripper", {"x": 0.145, "y": -0.095, "z": 0.005}),
        ("目标超出可达", "open", "move_gripper", {"x": 0.08, "y": 0.0, "z": 0.06}),
        ("夹爪闭合低降", "close", "move_gripper", {"x": 0.145, "y": -0.095, "z": 0.02}),
    ]
    rows = []
    for label, state, name, arguments in probes:
        world = stack.World(1)
        robot = connect(world)
        offered = so101_tools(robot)
        rules = so101_rules(robot)
        red = world.block("red")
        call(offered, "set_gripper", {"state": state})
        call(offered, "move_gripper", {"x": round(red.x, 4), "y": round(red.y, 4), "z": 0.06, "yaw": round(red.yaw, 4)})
        reason = check(offered, name, arguments, robot.observe(), rules)
        rows.append([label, _classify_gate_layer(reason), "false" if reason else "true", reason or "通过"])

    print("自定义参数门控测试（独立内存仿真，不驱动错误动作）")
    print(_tab_table(["测试项", "拦截层", "受理", "门控反馈"], rows, [16, 16, 8]))
    return None


def relax_z_limit(min_z=0.0):
    """选做 2 辅助：在独立内存配置中临时放宽 move_gripper 的高度下限，对照用例 3 的后果（不改仓库文件）。"""
    _ensure_experiments_on_path()
    from harness.gate import check
    from harness.tool import call
    from robots.so101 import connect
    from robots.so101.tools import rules as so101_rules
    from robots.so101.tools import tools as so101_tools
    from tasks import stack

    min_z = float(min_z)

    def _run_case3(limit_z):
        world = stack.World(1)
        robot = connect(world)
        offered = []
        for tool in so101_tools(robot):
            if tool.name == "move_gripper":
                params = copy.deepcopy(tool.parameters)
                params["properties"]["z"]["minimum"] = limit_z
                offered.append(replace(tool, parameters=params))
            else:
                offered.append(tool)
        rules = so101_rules(robot)
        red = world.block("red")
        x, y, yaw = round(red.x, 4), round(red.y, 4), round(red.yaw, 4)
        call(offered, "set_gripper", {"state": "open"})
        call(offered, "move_gripper", {"x": x, "y": y, "z": 0.06, "yaw": yaw})
        world.watch(robot)
        gp0 = robot.observe()["gripper_position"]
        args = {"x": x, "y": y, "z": 0.0, "yaw": yaw}
        reason = check(offered, "move_gripper", args, robot.observe(), rules)
        if reason:
            return False, reason, 0, 0
        res = call(offered, "move_gripper", args)
        moved = round(math.dist(gp0, robot.observe()["gripper_position"]) * 1000)
        return True, f"reached={str(res['reached']).lower()}，三维位置误差 {res['position_error'] * 1000:.1f} mm", moved, round(world.pressed)

    rows = []
    for label, limit_z in (("默认", 0.01), ("放宽", min_z)):
        accepted, note, moved, pressed = _run_case3(limit_z)
        rows.append([
            label,
            f"{limit_z:.2f} m",
            "true" if accepted else "false",
            str(moved),
            str(pressed),
            note,
        ])

    print("内存副本对照  放宽 move_gripper 高度下限后重跑用例 3（z = 0.0，不改动仓库文件，仅限仿真）")
    print(_tab_table(["配置", "z 下限", "受理", "夹爪位移(mm)", "桌垫压力(N)", "结果说明"], rows, [8, 8, 8, 16, 16]))
    return None


def boundary_demo():
    """选做 2 命令行示例：先在种子 50–99 中找出另一失败种子并复核门控盲区，再在内存中放宽高度下限对照。"""
    seeds = list(range(50, 100))
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_run_and_grade_gated_one, seeds))
    total_calls = sum(c for _, c, _, _, _ in results)
    total_rejected = sum(rej for _, _, rej, _, _ in results)
    passed = sum(1 for _, _, _, ok, _ in results if ok)
    failed = [s for s, _, _, ok, _ in results if not ok]
    print(f"批量核验  种子 50 到 99（共 {len(results)} 个回合，experiments/so101/sim/02/run_with_gate.py）")
    print(f"  工具调用与门控  共 {total_calls} 次调用，被门控拒绝 {total_rejected} 次")
    print(f"  {SCORE_HEADER}    {passed} / {len(results)} 通过，失败种子 {failed}")
    for s in failed:
        if s != 51:
            print()
            run(s)
    print()
    relax_z_limit(0.0)
    return None


def build_assets():
    """在独立临时目录中实跑实验 2 案例，生成 recordings/lab2/ 全部 4 份视觉素材。"""
    from sim.rendering.render_lab2 import render_lab2_assets

    with run_legacy("02", "run_bad_calls.py") as r_raw, \
         run_legacy("02", "run_bad_calls.py", ["--gate"]) as r_gate:
        return render_lab2_assets(
            out_dir=ASSETS_DIR,
            rec_case6_raw=r_raw.out_dir / "bad-call-6" / "record.jsonl",
            rec_case6_gate=r_gate.out_dir / "bad-call-6-gate" / "record.jsonl",
        )


CLI_HELP = "实验 2 工具与入口门控（全主线或指定选做）"
CLI_TASKS = ("try", "boundary")


def run_lesson(task_name=None):
    """CLI 入口：与 02.ipynb 主线单元格按完全相同顺序与输出逐字节对齐。"""
    if task_name is None:
        tools()
        bad_calls(gate=False)
        bad_calls(gate=True)
        compare_case(6)
        batch(0, 10)
        run(51)
        return None
    if task_name == "try":
        return try_demo()
    if task_name == "boundary":
        return boundary_demo()
    if task_name == "assets":
        generated = build_assets()
        for k, p in generated.items():
            print(f"生成 {k} ({p.stat().st_size:,} 字节)")
        return None
    raise ValueError(f"未知的 lab2 子任务：{task_name!r}")
