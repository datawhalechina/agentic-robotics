"""Offline accounting for a whole job. No skill or scene imports."""
import numpy as np

# Physical labels used only to audit the colour requested by the caller.
LABEL = {"red": "11", "blue": "62", "purple": "82"}


def seated(trace, grid, yaw):
    tail = trace[-20:].astype(float)
    z = tail[-1, 5]
    intersection = tail[-1, :2] + tail[-1, 3:5]*(grid[2]-tail[-1, 2])/max(z, 1e-8)
    c, s = np.cos(yaw), np.sin(yaw)
    offset = np.array([[c, s], [-s, c]]) @ (intersection-grid[:2])
    return bool(z > 0 and max(abs(offset)) < .008 and np.all(tail[:, 12])
                and np.linalg.norm(tail[:, 6:9], axis=1).max() < .001
                and np.linalg.norm(tail[:, 9:12], axis=1).max() < .02)


def follow(arm, pens, ends):
    if "carry" not in ends:
        return []
    lo, high, end = [ends[name] for name in ("close", "lift", "carry")]
    ee = arm[:, 19:22] + .137*arm[:, 22:31:3]
    relative = pens[lo:end+1, :, :3] - ee[lo:end+1, None, :]
    drift = np.linalg.norm(relative-relative[0], axis=2).max(0)
    travel = np.linalg.norm(pens[end, :, :2]-pens[high, :, :2], axis=1)
    above = pens[high:end+1, :, 2].min(0)
    return np.flatnonzero((above > .065) & (drift < .010) & (travel > .025)).tolist()


def evaluate(folder, log):
    with np.load(folder / "trace.npz") as trace:
        arm, pens = trace["arm"], trace["pens"]
    ticket = log["ticket"]
    group = log["group"]
    motions = log["motions"]
    status = [s["status"] for s in log["steps"]]
    result = dict(group=group, index=log["index"], status=status, seconds=round(float(arm[-1, 0]), 2))
    yaw = np.deg2rad(log["layout"]["yaw"])
    grid = np.array(log["grids"])
    labels = [p[0] for p in log["layout"]["pens"]]
    loose = {p[0] for p in log["layout"]["loose"]}
    step = log["steps"][0]
    if "destination" in ticket:
        slot = ticket["destination"]
        if type(slot) is not int or not 0 <= slot < len(grid):
            raise ValueError("invalid requested slot")

    def clear(end):
        return bool(arm[end, 17:19].min() > .005 and
                    arm[end, 21]+.137*arm[end, 28] > .19)

    starts = [0]
    occupied = {i: i for i in range(len(labels)) if i not in loose}
    rounds = []
    assigned = {}
    peak = 0.
    for n, (step, start, stop) in enumerate(zip(log["steps"], starts, starts[1:]+[len(motions)], strict=True)):
        section = motions[start:stop]
        ends = {m["name"]: m["end"] for m in section}
        begin, end = section[0]["end"], section[-1]["end"]
        selected = ticket["colors"][n]
        requested = ticket.get("destination", step.get("slot"))
        lifted = follow(arm, pens, ends)
        states = step.get("slots", [])
        taken = {j for j in occupied.values()}
        wrong_empty = [i for i, s in enumerate(states) if s == "empty" and i in taken]
        vacancies = [i for i, s in enumerate(states) if s == "empty" and i not in taken]
        eligible = type(requested) is int and 0 <= requested < 24 and requested not in taken
        if ticket["operation"] == "sort":
            eligible = eligible and len(states) == 24 and requested in vacancies
        right = len(lifted) == 1 and lifted[0] in loose and labels[lifted[0]] == LABEL[selected]
        released = "retreat" in ends and "release" in ends and clear(end)
        placed = bool(right and released and eligible and
                      seated(pens[:end+1, lifted[0]], grid[requested], yaw))
        details = {}
        if right:
            tail = pens[end-19:end+1, lifted[0]].astype(float)
            details = dict(tilt_deg=round(float(np.degrees(np.arccos(np.clip(tail[-1, 5], -1, 1)))), 3),
                           bottom=bool(np.all(tail[:, 12])),
                           max_mm_s=round(float(np.linalg.norm(tail[:, 6:9], axis=1).max()*1000), 4),
                           max_rad_s=round(float(np.linalg.norm(tail[:, 9:12], axis=1).max()), 5))
        if occupied:
            neighbors = list(occupied)
            shift = pens[begin:end+1, neighbors, :3]-pens[begin, neighbors, :3]
            peak = max(peak, float(np.linalg.norm(shift, axis=2).max()))
        if right and eligible and released:
            assigned[lifted[0]] = requested
        if placed:
            occupied[lifted[0]] = requested
        rounds.append(dict(request=selected, slot=requested, open=vacancies, false_open=wrong_empty,
                           executed="carry" in ends, held=step["held"], lifted=lifted,
                           right=right, released=released, placed=placed, **details))
    retained = all(seated(pens[:, j], grid[k], yaw) for j, k in occupied.items())
    passed = (len(rounds) == len(ticket["colors"]) and all(r["placed"] for r in rounds)
              and retained and not any(r["false_open"] for r in rounds))
    final_count = sum(seated(pens[:, j], grid[k], yaw) for j, k in assigned.items())
    return dict(result, rounds=rounds, retained=retained, final_count=final_count,
                neighbor_peak_mm=round(peak*1000, 3),
                passed=passed)
