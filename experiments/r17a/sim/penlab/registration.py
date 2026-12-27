"""Dense 4 x 6 tray, from synchronized wrist observations only."""
from dataclasses import replace
from itertools import combinations
import numpy as np

from sight import optical, pixels, centers, occupancy, patches

EXTRA = (.64414, 1.49778, -.23929, -1.69906, -1.65503, .44305, -1.47036)
CROSS = (1.55402, 1.42461, .80453, -1.64479, -1.44433, -.45362, -1.54555)


def rectify(obs, cal):
    y, x = np.mgrid[-80:80:.5, -64:64:.5]
    field = np.column_stack((x.ravel(), y.ravel()))
    xyz = np.c_[cal.box + .001*field, np.full(len(field), cal.standing_mm/1000)]
    u, v = np.rint(pixels(xyz, optical(obs, cal))).astype(int).T
    inside = (u >= 0) & (v >= 0) & (u < 1280) & (v < 720)
    rgb = np.zeros((len(field), 3), dtype=np.int16)
    rgb[inside] = obs.rgb[v[inside], u[inside]]
    return rgb.reshape(*x.shape, 3)


def surfaces(rgb):
    """Grow locally even regions away from printed text and the edge of each cap."""
    smooth = np.ones(rgb.shape[:2], bool)
    for axis in (0, 1):
        jump = np.abs(rgb-np.roll(rgb, 1, axis)).max(axis=2) > 14
        smooth &= ~(jump | np.roll(jump, -1, axis))
    smooth[[0, -1], :] = False
    smooth[:, [0, -1]] = False
    w = smooth.shape[1]
    pool = set(np.flatnonzero(smooth).tolist())
    found = []
    while pool:
        todo = [pool.pop()]
        for n in todo:
            for j in (n-1, n+1, n-w, n+w):
                if j in pool:
                    pool.remove(j)
                    todo.append(j)
        if 240 < len(todo) < 910:
            y, x = np.divmod(todo, w)
            xy = np.column_stack((x-128, y-160))*.5
            size = np.ptp(xy, axis=0)
            if np.all((size > 11) & (size < 17)):
                found.append((xy.min(0)+xy.max(0))/2)
    return np.array(found)



def basis(theta):
    c, s = np.cos(theta), np.sin(theta)
    return np.array([[c, -s], [s, c]])


def fit(caps, prior):
    """Estimate orientation from neighbours, index by full extent, refit a rigid grid."""
    if len(caps) < 15:
        return None
    delta = (caps[:, None]-caps).reshape(-1, 2)
    close = delta[abs(np.linalg.norm(delta, axis=1)-prior.pitch_mm) < 1.6]
    if len(close) < 26:
        return None
    angles = np.arctan2(close[:, 1], close[:, 0])
    yaw = np.pi + np.angle(np.exp(4j*angles).mean())/4
    local = caps @ basis(yaw)
    phase = np.exp(2j*np.pi*local/prior.pitch_mm)
    mask = np.max(abs(np.angle(phase/phase.mean(0))), axis=1) < .57
    caps, local = caps[mask], local[mask]
    if len(caps) < 15:
        return None
    cell = np.array([1.5, 2.5])
    indices = np.rint((local-local.min(0))/prior.pitch_mm).astype(int)
    if np.any(indices.max(0) != [3, 5]):
        return None
    numbers = indices @ [1, 4]
    if len(set(numbers)) != len(caps):
        return None
    ideal = (indices-cell)*prior.pitch_mm
    a = ideal-ideal.mean(0)
    b = caps-caps.mean(0)
    yaw = np.pi + np.arctan2((a[:, 1]*b[:, 0]-a[:, 0]*b[:, 1]).sum(), -(a*b).sum())
    offsets = caps-ideal @ basis(yaw).T
    shift = offsets.mean(0)
    rms = np.sqrt(np.mean(np.sum((offsets-shift)**2, axis=1)))
    if rms > .65 or np.max(abs(shift)) > 13 or abs(yaw-prior.yaw) > np.deg2rad(8):
        return None
    return dict(box=(np.array(prior.box)+.001*shift).tolist(), yaw=float(yaw),
                rms_mm=float(rms), caps=numbers.tolist())


def boundary(rgb, cal, prior):
    """Independent photometric test across the outside edge of each outer cap."""
    sides = []
    xy = 1000*(centers(cal)-prior.box)
    for axis, stride, count in ((0, 1, 4), (1, 4, 6)):
        for end in (-1, 1):
            index = np.arange(24)//stride % count == (0 if end < 0 else count-1)
            normal = basis(cal.yaw)[:, axis]*end
            along = normal[::-1]*[1, -1]
            line = xy[index, None, :]+np.arange(-4, 5)[:, None]*along
            def sample(d):
                x, y = np.rint(2*(line+normal*d)+[128, 160]).astype(int).T
                return rgb[y, x]
            contrast = abs(sample(6)-sample(8.7)).max(2)
            sides.append(int(np.count_nonzero(np.median(contrast, axis=0) > 28)))
    return sides


def updated(prior, estimate):
    return replace(prior, box=tuple(estimate["box"]), yaw=estimate["yaw"])


def valid(view, after, photo):
    return (np.isfinite(view.time) and view.time > after and len(view.joints) == 9
            and np.isfinite(view.joints).all()
            and (not photo or (isinstance(view.rgb, np.ndarray)
                               and view.rgb.shape == (720, 1280, 3)
                               and view.rgb.dtype == np.uint8)))


def localize(views, prior):
    """Two or three distinct views. Return serializable evidence even on refusal."""
    out = dict(reason="incomplete", times=[v.time for v in views], fits=[])
    if len(views) not in (2, 3) or not all(.1 < dt < 3 for dt in np.diff(out["times"])):
        return out
    cameras = []
    for view in views:
        if not valid(view, -np.inf, True):
            return out
        cameras.append(optical(view, prior)[0])
        rgb = rectify(view, prior)
        estimate = fit(surfaces(rgb), prior)
        if estimate is None:
            return dict(out, reason="geometry")
        estimate["edges"] = boundary(rgb, updated(prior, estimate), prior)
        out["fits"].append(estimate)
        if min(estimate["edges"]) < 1:
            return dict(out, reason="edge")
    pairs = list(combinations(range(len(views)), 2))
    if any(np.linalg.norm(cameras[i]-cameras[j]) < .035 for i, j in pairs):
        return dict(out, reason="baseline")
    fits = out["fits"]
    grids = [centers(updated(prior, f)) for f in fits]
    disagreement = max(np.linalg.norm(grids[i]-grids[j], axis=1).max()*1000 for i, j in pairs)
    out.update(spread_mm=float(disagreement))
    if disagreement > 1.35:
        return dict(out, reason="disagreement")
    return dict(out, reason="ok", box=np.mean([f["box"] for f in fits], axis=0).tolist(),
                yaw=float(np.mean([f["yaw"] for f in fits])))


def changed_background(a, b):
    """Compare aligned slot details after removing a uniform color shift."""
    delta = np.subtract(a, b, dtype=float)
    delta -= np.median(delta, axis=0)
    return np.median(abs(delta).max(axis=1)) > 6


def inventory(views, prior):
    """Bind the fit and the per-slot evidence to the same photographs."""
    result = localize(views, prior)
    result["slots"] = ["unknown"]*24
    if result["reason"] != "ok":
        return result
    cal = updated(prior, result)
    states = [occupancy(v, cal) for v in views]
    result["samples"] = states
    fields = [patches(v, cal) for v in views]
    if any(field is None for field in fields):
        return dict(result, reason="out_of_view")
    matched = set().union(*(f["caps"] for f in result["fits"]))
    for i, pair in enumerate(zip(*states)):
        if i in matched or "occupied" in pair:
            result["slots"][i] = "occupied"
        elif pair.count("empty") >= 2:
            # At cap height a flat obstruction may masquerade as an opening.
            # Require a change of appearance between two positive views.
            positive = [field[i] for field, state in zip(fields, pair) if state == "empty"]
            if any(changed_background(a, b) for a, b in combinations(positive, 2)):
                result["slots"][i] = "empty"
    return result
