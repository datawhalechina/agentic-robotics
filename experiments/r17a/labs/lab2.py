"""实验 2：找空位。供 Notebook 与交互式脚本直接调用。"""
import json
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parents[1]
SIM = HERE / "sim"
CORE = HERE / "labs" / "core"
for _p in (str(SIM), str(SIM / "penlab"), str(HERE.parents[1]), str(HERE.parent), str(HERE), str(HERE / "labs"), str(CORE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from cases import CASES, display_instruction, run_case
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


class Lab2Run:
    """一次实验 2 对照运行（2/open 与 2/mask）。支持按任务环节查看记录并核验评分。"""

    def __init__(self, folder, spec, logs):
        self.folder = folder
        self.spec = spec
        self.logs = logs
        self.scores = None
        self.check = None

    def show(self, section="all"):
        if section in (None, "all"):
            for key in ("2/open", "2/mask"):
                display(key, self.logs[key])
            return
        if section == "box":
            for key in ("2/open", "2/mask"):
                step = self.logs[key]["steps"][0]
                reg = step["registration"]
                times = " ".join(f"{t:.2f}" for t in reg["times"])
                print(f"{key}  笔盒照片 (s) {times}")
                print(f"        笔盒定位 {reg['reason']}")
                if reg["reason"] == "ok":
                    for i, state in enumerate(step["slots"]):
                        if state == "occupied":
                            continue
                        if sum(view[i] == "empty" for view in reg["samples"]) < 2:
                            detail = "可供比较的照片不足"
                        else:
                            detail = "细节变化明显" if state == "empty" else "细节变化不明显"
                        print(f"        {i} 号位  {detail} → {state}")
            return
        if section == "store":
            for key in ("2/open", "2/mask"):
                step = self.logs[key]["steps"][0]
                options = step.get("options", [])
                if options:
                    for item in options:
                        print(f"{key}  桌面照片 (s) {item['frame']:.2f}  候选 {item['index']} {item['color']}")
                else:
                    print(f"{key}  桌面照片  未拍摄")
                for call in step["calls"]:
                    args = call["arguments"]
                    print(
                        f"        {call['name']}(slot={args['slot']}, "
                        f"candidate={args['candidate']}, frame={args['frame']:.2f})"
                    )
                    if call["accepted"]:
                        print(f"          → 获准，执行反馈为 {call['outcome']}")
                    else:
                        reason = call["reason"]
                        if reason == "没有空孔证据":
                            reason = f"没有证据表明 {args['slot']} 号位空着"
                        print(f"          → 拒绝，{reason}")
            return
        if section == "motions":
            for key in ("2/open", "2/mask"):
                motions = self.logs[key]["motions"]
                names = " ".join(m["name"] for m in motions)
                print(f"{key}  动作  {names}")
                for m in motions:
                    if m["name"] in ("close", "release"):
                        print(f"        {m['time']:.2f}s {m['name']:<7} 两指实测间距 {1000 * m['gap']:.1f} mm")
            return
        raise ValueError("实验 2 的 show 仅支持 'box'、'store'、'motions' 或 'all'")

    def score(self):
        self.scores = {}
        rows = []
        for key in ("2/open", "2/mask"):
            res = self.scores[key] = grade(self.folder / key, self.logs[key])
            r = res["rounds"][0]
            rows.append([
                key,
                "原判据通过" if res["passed"] else "原判据未通过",
                r["slot"],
                r["bottom"] if "bottom" in r else "—",
                r["placed"],
                f"{r['tilt_deg']:.3f}" if "tilt_deg" in r else "—",
            ])
        print(_table(["组别", "结果", "slot", "bottom", "placed", "tilt_deg"], rows))

    def verify(self):
        selected = [c for c in CASES if c.chapter == 2]
        scores = {}
        rows = []
        for case in selected:
            key = f"2/{case.name}"
            folder = self.folder / key
            log = self.logs[key]
            validate_inputs(case, self.spec, log)
            replay(folder, log)
            res = scores[key] = grade(folder, log)
            r = res["rounds"][0]
            rows.append([
                key,
                "原判据通过" if res["passed"] else "原判据未通过",
                r["slot"],
                r["bottom"] if "bottom" in r else "—",
                r["placed"],
                f"{r['tilt_deg']:.3f}" if "tilt_deg" in r else "—",
            ])
        details = contrast(2, self.folder, self.logs, scores)
        expected = all(s["passed"] == (k != "2/mask") for k, s in scores.items())
        confirmed = expected and meets(2, details)
        self.scores = scores
        self.check = dict(confirmed=confirmed, **details)
        print(_table(["组别", "结果", "slot", "bottom", "placed", "tilt_deg"], rows))
        print(
            f"核验    confirmed={confirmed}  calls={details['calls']}  "
            f"masked={details['masked']}  no_grasp={details['no_grasp']}"
        )


def run(*, seed=903, route="compact", out=None):
    """运行实验 2 的无遮挡与遮挡两组仿真并返回 Lab2Run 对象。"""
    chosen = [c for c in CASES if c.chapter == 2]
    if out is None:
        (HERE / "out").mkdir(exist_ok=True)
        root = Path(tempfile.mkdtemp(prefix="lab2-", dir=HERE / "out"))
    else:
        root = Path(out)
        root.mkdir(parents=True, exist_ok=False)
    calibration = load_config(DEFAULT)
    spec = dict(
        fixed_grid=True,
        route=route,
        calibration=calibration,
        seed=seed,
        chapter=2,
        delay=0,
        views=2,
        cases=[f"2/{c.name}" for c in chosen],
        opening_probe="unique_unknown",
    )
    (root / "run.json").write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")
    logs = {}
    for case in chosen:
        folder = run_case(root, case, seed, 2, calibration, route, "angle")
        key = f"2/{case.name}"
        data = logs[key] = json.loads((folder / "log.json").read_text(encoding="utf-8"))
        print(key, display_instruction(data["lesson"]), [s["status"] for s in data["steps"]], flush=True)
    return Lab2Run(root, spec, logs)
