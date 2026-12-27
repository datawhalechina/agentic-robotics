"""SO-101 实验 1（它说完成了，积木真的叠好了吗？）教学薄封装层。

全部主线与选做均在本地离线运行、免密钥、零费用：底层通过隔离子进程调用
experiments/so101/sim/01/{run.py, run_with_record.py} 与独立评分器 experiments/so101/sim/grader/stack.py，
绝不改动或污染仓库中的 experiments/so101/sim/01/out/。
"""
from concurrent.futures import ThreadPoolExecutor
import json
import math
import sys
import tempfile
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

ASSETS_DIR = RECORDINGS_DIR / "lab1"
KEY_STEPS = (2, 3, 4, 8)
ACTION_LABELS = {
    2: "move_gripper(z=60)",
    3: "move_gripper(z=12)",
    4: "set_gripper(close)",
    8: "set_gripper(open)",
}


def _picture(name):
    """仅在 IPython 内核中嵌入实验 1 视觉素材，供 export_so101.py 零偏差解包。"""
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


def _initial_distance_mm(seed):
    _ensure_experiments_on_path()
    from tasks import stack

    w = stack.World(seed)
    red, green = w.block("red"), w.block("green")
    return math.dist([red.x, red.y], [green.x, green.y]) * 1000.0


def _step_3_contact_summary(seed):
    """在内存中复现到第 3 步下降结束，实测活动夹指外探距离、接触点与压低量。"""
    _ensure_experiments_on_path()
    from robots.so101 import connect
    from tasks import stack

    w = stack.World(seed)
    rob = connect(w)
    red, green0 = w.block("red"), w.block("green")
    dist_mm = math.dist([red.x, red.y], [green0.x, green0.y]) * 1000.0

    rob.set_gripper("open")
    gp_open = rob._where(w.data)[0]
    m_tip_open = w.data.geom("moving_jaw_sph_tip2").xpos
    outreach_mm = math.dist(gp_open[:2], m_tip_open[:2]) * 1000.0

    rob.move_gripper(red.x, red.y, 0.060, red.yaw)
    green2 = w.block("green")
    err_m = rob.move_gripper(red.x, red.y, 0.012, red.yaw)
    obs = rob.observe()
    green3 = w.block("green")

    gb_id = w.model.body("green_block").id
    jaw_id = w.model.body("moving_jaw_so101_v1").id
    contact_pts = []
    for ci in range(w.data.ncon):
        c = w.data.contact[ci]
        b1, b2 = int(w.model.geom_bodyid[c.geom1]), int(w.model.geom_bodyid[c.geom2])
        if {b1, b2} == {gb_id, jaw_id}:
            contact_pts.append(c.pos.copy())

    return {
        "seed": seed,
        "time": round(rob.now(), 2),
        "dist_mm": dist_mm,
        "outreach_mm": outreach_mm,
        "err_mm": err_m * 1000.0,
        "gripper_z_mm": obs["gripper_position"][2] * 1000.0,
        "green_z0_mm": green2.z * 1000.0,
        "green_z3_mm": green3.z * 1000.0,
        "has_jaw_green_contact": bool(contact_pts),
    }


def _format_seed_trace(seed, events):
    """格式化单个种子在第 2/3/4/8 步的执行记录对照表（全部换算为 mm）。"""
    _ensure_experiments_on_path()
    from tasks import stack

    w0 = stack.World(seed)
    red0, green0 = w0.block("red"), w0.block("green")
    init_dist = math.dist([red0.x, red0.y], [green0.x, green0.y]) * 1000.0
    g_end = events[-1]["blocks"]["green"][:2]
    g_shift_end = math.dist([green0.x, green0.y], g_end) * 1000.0

    by_idx = {ev["index"]: ev for ev in events}
    rows = []
    for idx in KEY_STEPS:
        ev = by_idx[idx]
        ret = ev["returned"]
        ret_str = f"{ret * 1000:.1f}" if isinstance(ret, (int, float)) else str(ret)
        gp_z = ev["observation"]["gripper_position"][2] * 1000.0
        g_z = ev["blocks"]["green"][2] * 1000.0
        r_z = ev["blocks"]["red"][2] * 1000.0
        g_shift = math.dist([green0.x, green0.y], ev["blocks"]["green"][:2]) * 1000.0

        if idx == 2:
            note = "到达上方"
        elif idx == 3:
            if isinstance(ret, (int, float)) and ret * 1000 >= 2.0:
                drop = max(0.0, 15.9 - g_z)
                note = f"未到位，绿色积木压低 {drop:.1f}"
            else:
                note = "正常到位"
        elif idx == 4:
            if g_shift >= 5.0:
                note = f"宽度正常，绿色积木偏 {g_shift:.1f}"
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
            ACTION_LABELS[idx],
            ret_str,
            f"{gp_z:.1f}",
            f"{g_z:.1f}",
            note,
        ])

    header = f"种子 {seed}（初始中心间距 {init_dist:.1f} mm，结束时绿色积木位移 {g_shift_end:.1f} mm）"
    table = _tab_table(["步", "时刻", "动作", "返回", "夹爪 z", "绿色 z", "现象"], rows, [8, 8, 24, 8, 8, 8])
    return header, table, by_idx, g_shift_end


def scene():
    """展示 SO-101 叠积木实验桌面、底层动作与四个高度档位。"""
    _ensure_experiments_on_path()
    from tasks import stack

    print(f"任务：{stack.INSTRUCTION}（SO-101 桌面机械臂，积木边长 32 mm）")
    print("动作：张合夹爪 set_gripper、移动夹持点 move_gripper、收回 rest")
    print("高度：平移 60 mm，抓取 12 mm，放置 46 mm，抬离 75 mm（桌垫表面为 0）")
    _picture("scene.png")
    return None


class Lab1Pair:
    """实验 1 对比会话：保存两个种子的隔离运行结果，支持延迟评分与执行记录倒查。"""

    def __init__(self, seeds, runs):
        self.seeds = tuple(seeds)
        self._runs = runs
        self._records = {}
        self._scores = {}

    def _ensure_recorded(self, seed):
        if seed not in self._records:
            res = run_legacy("01", "run_with_record.py", [str(seed)])
            self._records[seed] = (res, parse_events(res.record_path))
        return self._records[seed]

    def score(self):
        """调用独立评分器核验本组两个回合的最终物理状态，并展示三条判据图。"""
        print(f"{SCORE_HEADER}（experiments/so101/sim/grader/stack.py，只读取结束状态文件）")
        rows = []
        for s in self.seeds:
            if s not in self._scores:
                self._scores[s] = grade("stack", self._runs[s].out_dir)
            v = self._scores[s]
            reason = v["text"].split("：", 1)[1] if "：" in v["text"] else v["text"]
            rows.append([str(s), "完成", "成功" if v["passed"] else "失败", reason])
        print(_tab_table(["种子", "脚本", "评分", "判定理由"], rows, [8, 8, 8]))
        print("标准  正上方（水平 ≤ 10 mm，高度差 32 ± 5 mm）且夹爪脱离，推进 1.0 s 位移 ≤ 1 mm")
        _picture("grader_rules.svg")
        return None

    def show(self, what="first_error"):
        """倒查执行记录：默认对照两个种子的第 2/3/4/8 步，也支持 show('all') 看完整 10 步。"""
        if what == "first_error":
            print("执行记录对照（experiments/so101/sim/01/run_with_record.py，长度单位均为 mm）")
            first_anom = None
            for i, s in enumerate(self.seeds):
                _res, (_hdr, events, _end, _raw) = self._ensure_recorded(s)
                title, table, by_idx, _g_shift = _format_seed_trace(s, events)
                if i > 0:
                    print()
                print(title)
                print(table)
                e3 = by_idx[3]
                if isinstance(e3["returned"], (int, float)) and e3["returned"] * 1000 >= 2.0:
                    e8 = by_idx[8]
                    gap = e8["time"] - e3["time"]
                    first_anom = (
                        f"最早异常  种子 {s} 第 3 步（{e3['time']:.2f} s）位置误差 "
                        f"{e3['returned'] * 1000:.1f} mm，比第 8 步松手早 {gap:.2f} s"
                    )
            if first_anom:
                print(first_anom)
            if self.seeds == (1, 51):
                _picture("seed51_replay.mp4")
            return None

        if what == "all":
            for i, s in enumerate(self.seeds):
                _res, (_hdr, events, _end, _raw) = self._ensure_recorded(s)
                if i > 0:
                    print()
                print(f"种子 {s} 完整执行记录（共 {len(events)} 个动作，长度单位 mm）")
                for ev in events:
                    ret = ev["returned"]
                    ret_s = f"{ret * 1000:.1f} mm" if isinstance(ret, (int, float)) else str(ret)
                    gp_z = ev["observation"]["gripper_position"][2] * 1000.0
                    g_z = ev["blocks"]["green"][2] * 1000.0
                    r_z = ev["blocks"]["red"][2] * 1000.0
                    print(
                        f"  {ev['index']:>2}  {ev['time']:5.2f} s  {ev['name']:<12}"
                        f"  返回 {ret_s:<8}  爪高 {gp_z:4.1f}  红高 {r_z:4.1f}  绿高 {g_z:4.1f}"
                    )
            return None

        raise ValueError(f"不支持的 show 参数：{what!r}（可选：'first_error' / 'all'）")

    def contact(self, seed=None):
        """核查指定种子（默认取第二个种子）第 3 步下降末端的几何接触细节。"""
        target = self.seeds[-1] if seed is None else int(seed)
        return contact(target)

    def close(self):
        for r in self._runs.values():
            r.close()
        self._runs.clear()
        for r, _ in self._records.values():
            r.close()
        self._records.clear()

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass


def run(first=1, second=51):
    """第一步：按固定 10 步脚本跑两个种子，先呈现脚本反馈与同机位结束画面（不剧透评分）。"""
    seeds = (int(first), int(second))
    runs = {}
    rows = []
    for s in seeds:
        r = run_legacy("01", "run.py", [str(s)])
        runs[s] = r
        dist_mm = _initial_distance_mm(s)
        feedback = r.stdout.strip() or "无输出"
        rows.append([str(s), f"{dist_mm:.1f} mm", "10", feedback])

    print("运行方式  固定步骤脚本（experiments/so101/sim/01/run.py，共 10 个动作，间距为红、绿积木初始中心距）")
    print(_tab_table(["种子", "间距", "动作数", "脚本反馈"], rows, [8, 16, 8]))
    print("提示  脚本跑完 10 个动作就打印“完成”，没有检查积木是否叠好")
    if seeds == (1, 51):
        _picture("finals_1_51.png")
    return Lab1Pair(seeds, runs)


def _run_and_grade_one(seed):
    with run_legacy("01", "run.py", [str(seed)]) as r:
        verdict = grade("stack", r.out_dir)
        done = "完成" in r.stdout
        return seed, done, verdict["passed"], verdict["text"]


def _batch_results(first, last):
    first, last = int(first), int(last)
    if last <= first:
        raise ValueError("区间上限必须大于起点")
    seeds = list(range(first, last))
    workers = min(4, len(seeds))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(_run_and_grade_one, seeds))


def batch(first=50, last=60):
    """第二步批量核验：在隔离临时目录中逐个运行 01/run.py 与独立评分器，统计误报完成回合。"""
    results = _batch_results(first, last)
    said = sum(1 for _, d, _, _ in results if d)
    passed = sum(1 for _, _, p, _ in results if p)
    disagree = [(s, txt) for s, d, p, txt in results if d != p]
    total = len(results)

    print(f"批量核验  种子 {int(first)} 到 {int(last) - 1}（共 {total} 个回合）")
    print(f"  脚本自报完成  {said} / {total}")
    print(f"  独立评分通过  {passed} / {total}")
    print(f"  不一致的种子  {[s for s, _ in disagree]}")
    if disagree:
        parts = [f"种子 {s}（{txt.split('：', 1)[-1]}）" for s, txt in disagree]
        print(f"  失败原因      {'、'.join(parts)}")
    else:
        print("  失败原因      无")
    return None


def contact(seed=51):
    """第三步几何接触核查：复现第 3 步下降末端，核对活动夹指外探距离与绿色积木受压细节。"""
    info = _step_3_contact_summary(int(seed))
    print(f"第 3 步下降接触核查（种子 {info['seed']}，t = {info['time']:.2f} s）")
    print(
        f"  中心间距  红色与绿色积木相距 {info['dist_mm']:.1f} mm"
        f"（夹爪张开时活动夹指伸出 {info['outreach_mm']:.1f} mm，加上积木半边长与旋转角点正好顶上）"
    )
    print(f"  夹爪位置  目标高度 12.0 mm，实际停在 {info['gripper_z_mm']:.1f} mm（三维位置误差 {info['err_mm']:.1f} mm）")
    print(
        f"  受压状态  绿色积木中心由 {info['green_z0_mm']:.1f} mm 压低至 {info['green_z3_mm']:.1f} mm"
        f"，{'检测到活动夹指与绿色积木接触' if info['has_jaw_green_contact'] else '未检测到夹指与绿色积木接触'}"
    )
    print("  后续连锁  第 4 步夹爪合拢时将压在底下的绿色积木带偏，第 8 步在旧坐标处松手，红色积木滑落到桌垫上")
    if int(seed) == 51:
        _picture("seed51_contact.png")
    return None


def inspect_seed(seed=88):
    """选做 1 辅助：单独对指定种子运行带记录脚本，输出关键 4 步与第 3 步接触核查。"""
    seed = int(seed)
    with run_legacy("01", "run_with_record.py", [str(seed)]) as r:
        verdict = grade("stack", r.out_dir)
        _hdr, events, _end, _raw = parse_events(r.record_path)
        title, table, by_idx, _ = _format_seed_trace(seed, events)
        print(title)
        print(table)
        e3 = by_idx[3]
        print(f"最早异常  第 3 步（{e3['time']:.2f} s）位置误差 {e3['returned'] * 1000:.1f} mm")
        print(verdict["formatted"])
    return None


def more_failures_demo():
    """选做 1：扫描种子 50–99 找出除种子 51 之外误报完成的回合，并自动打印其关键动作记录。"""
    results = _batch_results(50, 100)
    said = sum(1 for _, d, _, _ in results if d)
    passed = sum(1 for _, _, p, _ in results if p)
    disagree = [(s, txt) for s, d, p, txt in results if d != p]
    total = len(results)
    print(f"批量核验  种子 50 到 99（共 {total} 个回合）")
    print(f"  脚本自报完成  {said} / {total}")
    print(f"  独立评分通过  {passed} / {total}")
    print(f"  不一致的种子  {[s for s, _ in disagree]}")
    if disagree:
        parts = [f"种子 {s}（{txt.split('：', 1)[-1]}）" for s, txt in disagree]
        print(f"  失败原因      {'、'.join(parts)}")
    for s, _ in disagree:
        if s != 51:
            print()
            inspect_seed(s)
    return None


def before_release(seed=1):
    """选做 2（离线，0 费用）：在临时副本中省略最后 3 步（松手前结束），观察评分器 held() 判失败。"""
    _ensure_experiments_on_path()
    from robots.so101 import connect
    from tasks import stack

    seed = int(seed)
    with tempfile.TemporaryDirectory(prefix="so101-lab1-hold-") as td:
        out = Path(td)
        world = stack.World(seed)
        robot = connect(world)
        red, green = world.block("red"), world.block("green")
        steps = [
            ("set_gripper", "open"),
            ("move_gripper", red.x, red.y, 0.060, red.yaw),
            ("move_gripper", red.x, red.y, 0.012, red.yaw),
            ("set_gripper", "close"),
            ("move_gripper", red.x, red.y, 0.060),
            ("move_gripper", green.x, green.y, 0.060),
            ("move_gripper", green.x, green.y, 0.046),
        ]
        for action, *arguments in steps:
            getattr(robot, action)(*arguments)
        (out / "run.json").write_text(
            json.dumps({"robot": "so101", "task": "stack", "seed": seed}),
            encoding="utf-8",
        )
        world.save(out / "final_state.npy")
        r_end, g_end = world.block("red"), world.block("green")
        xy_mm = math.dist([r_end.x, r_end.y], [g_end.x, g_end.y]) * 1000.0
        dz_mm = (r_end.z - g_end.z) * 1000.0
        verdict = grade("stack", out)

    print(f"临时模拟  种子 {seed} 只执行前 7 步（送到绿色积木上方后不松手，不改动仓库文件）")
    print(f"  位置测量  水平中心差 {xy_mm:.1f} mm（≤ 10 mm），高度差 {dz_mm:.1f} mm（32 ± 5 mm）→ 满足第 1 条判据")
    print(verdict["formatted"])
    return None


def build_assets():
    """在隔离临时目录实跑实验 1 案例，生成 recordings/lab1/ 全部 5 份视觉素材。"""
    from sim.rendering.render_lab1 import render_lab1_assets

    with run_legacy("01", "run_with_record.py", ["1"]) as r1, \
         run_legacy("01", "run_with_record.py", ["51"]) as r51:
        return render_lab1_assets(
            out_dir=ASSETS_DIR,
            state_seed1=r1.final_state_path,
            state_seed51=r51.final_state_path,
            rec_seed51=r51.record_path,
        )


CLI_HELP = "实验 1 评分器与执行记录（全主线或指定选做）"
CLI_TASKS = ("more", "hold")


def run_lesson(task_name=None):
    """CLI 入口：与 01.ipynb 主线单元格按完全相同顺序与输出逐字节对齐。"""
    if task_name is None:
        scene()
        with run(1, 51) as pair:
            pair.score()
            batch(50, 60)
            pair.show("first_error")
            pair.contact()
        return None
    if task_name == "more":
        return more_failures_demo()
    if task_name == "hold":
        return before_release(1)
    if task_name == "assets":
        generated = build_assets()
        for k, p in generated.items():
            print(f"生成 {k} ({p.stat().st_size:,} 字节)")
        return None
    raise ValueError(f"未知的 lab1 子任务：{task_name!r}")
