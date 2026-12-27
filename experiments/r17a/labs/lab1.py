"""实验 1：判断笔有没有放好。供 Notebook 与交互式脚本直接调用。"""
import json
from pathlib import Path
import sys
import tempfile

import numpy as np

HERE = Path(__file__).resolve().parents[1]
SIM = HERE / "sim"
CORE = HERE / "labs" / "core"
for _p in (str(SIM), str(SIM / "penlab"), str(HERE.parents[1]), str(HERE.parent), str(HERE), str(HERE / "labs"), str(CORE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from cases import CASES, YAW_OFFSETS_DEG, display_instruction, run_case
from parameters import DEFAULT, load_config
from review import contrast, display, grade, meets, replay, validate_inputs


def _width(text):
    return sum(2 if ord(ch) >= 128 else 1 for ch in str(text))


def _pad(text, width):
    s = str(text)
    return s + " " * max(0, width - _width(s))


def _table(headers, rows):
    widths = [max(_width(h), *(_width(r[i]) for r in rows)) for i, h in enumerate(headers)]
    lines = ["  ".join(_pad(h, w) for h, w in zip(headers, widths)).rstrip()]
    for row in rows:
        lines.append("  ".join(_pad(c, w) for c, w in zip(row, widths)).rstrip())
    return "\n".join(lines)


class Lab1Run:
    """一次实验 1 对照运行（1/A 与 1/B）。保存记录目录并提供精简的查看、评分与核验输出。"""

    def __init__(self, folder, spec, logs):
        self.folder = folder
        self.spec = spec
        self.logs = logs
        self.scores = None
        self.check = None

    def _first_diff_index(self):
        a, b = self.logs["1/A"]["motions"], self.logs["1/B"]["motions"]
        for i, (ma, mb) in enumerate(zip(a, b)):
            if float(np.max(np.abs(np.subtract(ma["target"], mb["target"])))) > 1e-8:
                return i
        return None

    def score(self):
        self.scores = {}
        rows = []
        for key in ("1/A", "1/B"):
            res = self.scores[key] = grade(self.folder / key, self.logs[key])
            r = res["rounds"][0]
            rows.append([
                key,
                "原判据通过" if res["passed"] else "原判据未通过",
                r["slot"],
                r["right"],
                r["placed"],
                r["bottom"],
                f"{r['tilt_deg']:.3f}",
                f"{r['max_mm_s']:.4f}",
                f"{r['max_rad_s']:.5f}",
            ])
        print(_table(["组别", "结果", "slot", "right", "placed", "bottom", "tilt_deg", "max_mm_s", "max_rad_s"], rows))

    def show(self, section=None):
        if section == "all":
            for key in ("1/A", "1/B"):
                display(key, self.logs[key])
            return
        if section not in (None, "focus"):
            raise ValueError("实验 1 的 show 仅支持默认调用或 'all'")
        pivot = self._first_diff_index()
        for key in ("1/A", "1/B"):
            log = self.logs[key]
            motions = log["motions"]
            total = len(motions)
            if pivot is None or total <= 6:
                lo, hi = 0, total
            else:
                lo = max(0, pivot - 2)
                hi = min(total, pivot + 2)
            shown = hi - lo
            print(f"{key} {display_instruction(log['lesson'])}（共 {total} 个动作，以下显示分歧前后 {shown} 步）")
            if lo > 0:
                print(
                    f"  … {motions[0]['time']:.2f}s–{motions[lo - 1]['time']:.2f}s "
                    f"前 {lo} 个动作（{motions[0]['name']} 至 {motions[lo - 1]['name']}）两组目标相同，已略"
                )
            for m in motions[lo:hi]:
                print(f"  {m['time']:5.2f}s {m['name']:10}", *[f"{v:7.3f}" for v in m["target"][:7]])
            if hi < total:
                rest = total - hi
                print(
                    f"  … {motions[hi]['time']:.2f}s–{motions[-1]['time']:.2f}s "
                    f"后 {rest} 个动作（{motions[hi]['name']} 至 {motions[-1]['name']}）已略"
                )
            step = log["steps"][0]
            if "yaw_offset_deg" in step:
                print(f"  绕笔轴的转角（设定值）  {step['yaw_offset_deg']} °")
            if "goal_m" in step:
                coords = ", ".join(f"{v:.3f}" for v in step["goal_m"])
                print(f"  空位目标 (m)            [{coords}]")

    def verify(self, section=None):
        if section not in (None, "focus", "all"):
            raise ValueError("实验 1 的 verify 仅支持默认调用或 'all'")
        selected = [c for c in CASES if c.chapter == 1]
        scores = {}
        for case in selected:
            key = f"1/{case.name}"
            folder = self.folder / key
            log = self.logs[key]
            validate_inputs(case, self.spec, log)
            replay(folder, log)
            scores[key] = grade(folder, log)
        details = contrast(1, self.folder, self.logs, scores)
        expected = all(s["passed"] == (k != "1/A") for k, s in scores.items())
        confirmed = expected and meets(1, details)
        self.scores = scores
        self.check = dict(confirmed=confirmed, **details)

        print(f"confirmed       {confirmed}")
        same_goal = details.get("same_goal")
        extra = f"    same_goal    {same_goal}" if same_goal is not None else ""
        print(f"same_inputs     {details['same_inputs']}{extra}")
        print(f"first_change    {details['first_change']}")
        print("target_deltas（各动作最大目标差值，弧度）")
        items = list(details["target_deltas"].items())
        pivot = self._first_diff_index()
        if section == "all" or pivot is None or len(items) <= 6:
            lo, hi = 0, len(items)
        else:
            lo = max(0, pivot - 2)
            hi = min(len(items), pivot + 2)
        if lo > 0:
            print(f"  … {items[0][0]} 至 {items[lo - 1][0]}（前 {lo} 步）均为 0.000")
        for name, delta in items[lo:hi]:
            print(f"  {name:<8} {delta:.3f}")
        if hi < len(items):
            tail = [d for _, d in items[hi:]]
            print(
                f"  … {items[hi][0]} 至 {items[-1][0]}（后 {len(items) - hi} 步）"
                f"在 {min(tail):.3f}–{max(tail):.3f} 之间"
            )


def run(*, seed=903, route="compact", views=2, contrast_kind="angle", out=None):
    """运行实验 1 的 A、B 两组仿真并返回 Lab1Run 对象。"""
    chosen = [c for c in CASES if c.chapter == 1]
    if out is None:
        (HERE / "out").mkdir(exist_ok=True)
        root = Path(tempfile.mkdtemp(prefix="lab1-", dir=HERE / "out"))
    else:
        root = Path(out)
        root.mkdir(parents=True, exist_ok=False)
    calibration = load_config(DEFAULT)
    spec = dict(
        fixed_grid=True,
        route=route,
        calibration=calibration,
        seed=seed,
        chapter=1,
        delay=0,
        views=views,
        cases=[f"1/{c.name}" for c in chosen],
        contrast=contrast_kind,
        yaw_offsets_deg=YAW_OFFSETS_DEG[contrast_kind],
    )
    (root / "run.json").write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")
    logs = {}
    for case in chosen:
        folder = run_case(root, case, seed, views, calibration, route, contrast_kind)
        key = f"1/{case.name}"
        data = logs[key] = json.loads((folder / "log.json").read_text(encoding="utf-8"))
        print(key, display_instruction(data["lesson"]), [s["status"] for s in data["steps"]], flush=True)
    return Lab1Run(root, spec, logs)
