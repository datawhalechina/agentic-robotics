"""Extra observations on paired trials. Never changes the physical verdict."""
import numpy as np

from audit import seated


def free_at(snapshot, grid, yaw):
    """Project actual upright shafts at grid height, independent of order or colour."""
    z = grid[0, 2]
    base = snapshot[:, :3].astype(float)
    axes = snapshot[:, 3:6].astype(float)
    upright = (axes[:, 2] > 0) & (abs(z-base[:, 2]) < .077*axes[:, 2])
    points = base[upright, :2]+axes[upright, :2]*((z-base[upright, 2])/axes[upright, 2])[:, None]
    c, s = np.cos(yaw), np.sin(yaw)
    delta = (points[:, None]-grid[:, :2]) @ [[c, -s], [s, c]]
    taken = (abs(delta).max(2) < .008).any(0)
    return np.flatnonzero(~taken).tolist()


def describe(log, pens, result):
    layout = log["layout"]
    yaw = np.deg2rad(layout["yaw"])
    grid = np.array(log["grids"])
    original = sorted(set(range(24))-{j for j, *_ in layout["loose"]})
    result["original_unconfirmed"] = [j for j in original if not seated(pens[:, j], grid[j], yaw)]
    result["original_outside"] = [j for j in original if j in free_at(pens[-1, j:j+1], grid, yaw)]
    result["original_no_bottom"] = [j for j in original if not np.all(pens[-20:, j, 12])]
    motions = log["motions"]
    start = [i for i, m in enumerate(motions) if m["name"] == "inventory"]
    for first, last, step, row in zip(start, start[1:]+[len(motions)],
                                      log["steps"], result["rounds"], strict=True):
        views = motions[first:last]
        time = max(m["end"] for m in views if m["name"] in ("inventory", "cross", "extra"))
        end = views[-1]["end"]
        free = free_at(pens[time], grid, yaw)
        slot = row["slot"]
        choice = "none" if slot is None else "correct" if slot in free else "wrong"
        arrived = []
        if row["right"]:
            shaft = pens[:end+1, row["lifted"][0]]
            arrived = [j for j, hole in enumerate(grid) if seated(shaft, hole, yaw)]
        info = step.get("registration", {})
        row.update(physical_open=free, choice=choice, seated_at=arrived,
                   reason=info.get("reason", "fixed"), spread_mm=info.get("spread_mm"))
        if info.get("reason") in (None, "ok"):
            location = info or log["prior"]
            diff = np.subtract(np.multiply(location["box"], 1000), layout["center"])
            row.update(center_mm=round(float(np.linalg.norm(diff)), 4),
                       yaw_deg=round(float(np.rad2deg(location["yaw"]-yaw)), 4))
        feedback = step.get("feedback", [])
        if feedback:
            row.update(peak_tracking_mm=round(float(max(np.linalg.norm(f["tip_delta_mm"])
                                                       for f in feedback)), 4))
    return result
