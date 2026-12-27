"""Measure a box from wrist RGB. The standalone command runs a fresh simulation."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys
import tempfile

import numpy as np

HERE = Path(__file__).resolve().parents[2]
SIM = HERE / "sim"
CORE = HERE / "labs" / "core"
for _p in (str(SIM), str(SIM/"penlab"), str(HERE.parents[1]), str(HERE.parent), str(HERE), str(CORE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)
from parameters import DEFAULT, load_config, save_config
from registration import CROSS, EXTRA, inventory, updated, valid
from sight import centers, optical
from skill import SURVEY, move, pose
from vision import measure_rim


def rim_estimate(views, prior):
    """Use known empty-box geometry only. There is no occupancy inference here."""
    result = dict(reason="incomplete", times=[v.time for v in views], fits=[])
    if len(views) not in (1, 2):
        return result
    locations = []
    for i, view in enumerate(views):
        if not valid(view, views[i-1].time if i else 0., True):
            return result
        if i and not .1 < view.time-views[i-1].time < 3.:
            return result
        locations.append(optical(view, prior)[0])
        rim = measure_rim(view.rgb, pose(view.joints), prior)
        if rim is None:
            return dict(result, reason="rim_unclear")
        result["fits"].append(dict(box=rim["center"], yaw=rim["yaw"],
                                   residual_mm=rim["residual_mm"], coverage=rim["coverage"]))
    fits = result["fits"]
    if len(views) == 2:
        if np.linalg.norm(locations[1]-locations[0]) < .035:
            return dict(result, reason="baseline")
        a, b = [centers(updated(prior, fit)) for fit in fits]
        result["spread_mm"] = float(np.linalg.norm(a-b, axis=1).max()*1000)
        if result["spread_mm"] > 1.35:
            return dict(result, reason="disagreement")
    # Both yaw estimates come from the same narrow search interval around pi.
    return dict(result, reason="ok", box=np.mean([f["box"] for f in fits], axis=0).tolist(),
                yaw=float(np.mean([f["yaw"] for f in fits])))


def scan_box(kind, prior, *, views=2, first_name=None):
    """In-episode API. Only the simulator supplies Reading objects via send()."""
    if kind == "empty" and views in (1, 2):
        first = yield move("survey", SURVEY, .023, 1.4, .5, True)
        photos = [first]
        if views == 2:
            photos.append((yield move("rim_side", EXTRA, .023, 1.2, .5, True)))
        return rim_estimate(photos, prior)
    if kind != "dense" or views != 2:
        raise ValueError("empty 支持 1 或 2 个视角，dense 从 2 个视角开始")
    first = yield move(first_name or "inventory", SURVEY, .023, 1.6, .5, True)
    second = yield move("cross", CROSS, .023, 1., .5, True)
    photos = [first, second]
    result = inventory(photos, prior)
    if result["reason"] == "ok" and "empty" not in result["slots"]:
        photos.append((yield move("extra", EXTRA, .023, 1.2, .5, True)))
        result = inventory(photos, prior)
    return result


def measure_box(kind="empty", *, seed=903, views=2, out=None, config=DEFAULT, save=None):
    """Run a measurement only. Returned coordinates refer to this scene alone."""
    from cases import CASES, prepare
    from trials import simulate
    if kind not in ("empty", "dense") or views not in ((1, 2) if kind == "empty" else (2,)):
        raise ValueError("请选择 empty 单/双视角或 dense 双视角")
    case = next(c for c in CASES if c.name == ("B" if kind == "empty" else "open"))
    parameters = load_config(config)
    if save is not None:
        if views < 2:
            raise ValueError("导出需要至少两个视角")
        if Path(save).exists():
            raise FileExistsError(f"文件已存在，请换个文件名：{save}")
    scene, ticket, prior = prepare(case, seed, parameters, teaching=False)

    result = {}

    def observe():
        result.update((yield from scan_box(kind, prior, views=views)))
        return [result]

    if out is None:
        (HERE/"out").mkdir(exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix="measure-", dir=HERE/"out"))
    else:
        folder = Path(out)
        folder.mkdir(parents=True, exist_ok=False)
    simulate(folder, seed, case.group, scene, ticket, observe(), prior=asdict(prior))
    # Do not expose the simulator's diagnostic layout, job or true hole coordinates.
    report = dict(kind=kind, reason=result["reason"], views=len(result["times"]),
                  spread_mm=result.get("spread_mm"), folder=str(folder))
    if result["reason"] == "ok":
        report.update(center_mm=[round(x*1000, 3) for x in result["box"]],
                      yaw_deg=round(float(np.degrees(result["yaw"])), 3))
        if kind == "dense":
            for state in ("empty", "occupied", "unknown"):
                report[state] = [i for i, s in enumerate(result["slots"]) if s == state]
        if save is not None:
            save_config(save, parameters, report)
            report.update(saved=str(save), measured=["box_center_mm", "box_yaw_deg"],
                          copied=["pitch_mm", "standing_mm", "extension_mm"])
    (folder/"measurement.json").write_text(json.dumps(report, indent=2)+"\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("empty", "dense"))
    parser.add_argument("--seed", type=int, default=903)
    parser.add_argument("--views", type=int, choices=(1, 2), default=2)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--config", type=Path, default=DEFAULT, help="用于测量的初值及规格")
    parser.add_argument("--save", type=Path, help="另存可用于 run --config 的文件")
    args = parser.parse_args()
    try:
        report = measure_box(**vars(args))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    sys.exit(0 if report["reason"] == "ok" else 1)
