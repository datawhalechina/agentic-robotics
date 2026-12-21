"""Wrist observations in the fixed-fixture workspace. Units are metres and radians."""
import numpy as np

from skill import pose
from vision import MOUNT, K, LENS, plane, from_bands

# Measured reference RGB under the work light. No unique serial numbers.
SWATCH = {"red": (224, 40, 50), "blue": (10, 125, 175), "purple": (89, 58, 130)}


def optical(obs, cal):
    p, r = pose(obs.joints)
    return p + r @ (MOUNT[:, 3] + [cal.dx, 0, 0]), r @ MOUNT[:, :3]


def pixels(points, camera):
    origin, rotation = camera
    d = (points-origin) @ rotation
    x, y = (d[..., :2]/d[..., 2:]).T
    k1, k2, p1, p2, k3 = LENS["dist"]
    r = x*x+y*y
    f = 1+r*(k1+r*(k2+k3*r))
    uv = np.stack((f*x + 2*p1*x*y+p2*(r+2*x*x),
                   f*y + 2*p2*x*y+p1*(r+2*y*y)), axis=-1)
    return uv*K.diagonal()[:2]+K[:2, 2]


def centers(cal):
    c, s = np.cos(cal.yaw), np.sin(cal.yaw)
    i = np.arange(24)
    return cal.box + (cal.pitch_mm/1000)*np.column_stack((i%4-1.5, i//4-2.5)) @ [[c, s], [-s, c]]


def patches(obs, cal):
    # The central 10 mm of each possible cap at normal seating height.
    xy = centers(cal)
    offsets = np.mgrid[-5:6, -5:6].reshape(2, -1).T*.001
    points = (xy[:, None, :] + offsets).reshape(-1, 2)
    uv = pixels(np.c_[points, np.full(len(points), cal.standing_mm/1000)], optical(obs, cal))
    u, v = np.rint(uv).astype(int).T
    if u.min()<0 or v.min()<0 or u.max()>=1280 or v.max()>=720:
        return None
    return obs.rgb[v, u].reshape(24, -1, 3).astype(float)


def color_pixels(rgb, color):
    # Ratios reject neutral plastic and preserve the hue in shadow.
    ref = np.array(SWATCH[color], float)
    mx = rgb.max(axis=-1)
    valid = (mx > 66) & ((mx-rgb.min(axis=-1)) > 43)
    v, u = np.where(valid)
    diff = rgb[v, u] / mx[v, u, None] - ref/ref.max()
    return np.column_stack((u, v))[np.max(abs(diff), axis=1) < .135]


def components(uv):
    # Flood fill only the coarse cells actually touched by coloured pixels.
    cells = {}
    for i, pair in enumerate(uv//4):
        cells.setdefault(tuple(pair), []).append(i)
    while cells:
        todo = [next(iter(cells))]
        indices = []
        while todo:
            x, y = todo.pop()
            if (x, y) not in cells:
                continue
            indices.extend(cells.pop((x, y)))
            todo.extend((x+i, y+j) for i in (-1, 0, 1) for j in (-1, 0, 1))
        if len(indices) >= 38:
            yield uv[indices]


def candidates(obs, cal):
    camera = optical(obs, cal)
    r, g, b = obs.rgb.transpose(2, 0, 1)
    plastic = (r > 232) & (g > 232) & (b > 225)
    result = []
    for color in SWATCH:
        uv = color_pixels(obs.rgb, color)
        blobs = [p for p in components(uv) if np.ptp(p, axis=0).max() < 38]
        for i, p in enumerate(blobs):
            for q in blobs[:i]:
                item = from_bands(np.vstack((p, q)), plastic, *camera, [.089, .069])
                if item is not None and continuous_barrel(item, plastic, camera):
                    result.append(dict(item, color=color, frame=obs.time, index=len(result)))
    return result



def occupancy(obs, cal):
    fields = patches(obs, cal)
    if fields is None:
        return ["unknown"]*24
    result = []
    for p in fields:
        median = np.median(p, axis=0)
        if np.mean(p.max(1) < 10) > .05 or p.mean(axis=1).std() < 5:
            state = "unknown"
        elif (np.ptp(median) > 46 or median.max() < 113
              or np.mean((p.min(1) > 229) & (np.ptp(p, axis=1) < 18)) > .035):
            state = "occupied"
        elif median.min() > 115 and median[0] <= median[2]+6 and median[1] <= median[2]+6:
            state = "empty"
        else:
            state = "unknown"
        result.append(state)
    return result


def correspond(first, second):
    """Match only stationary candidates with one plausible counterpart in both views."""
    def compatible(a, b):
        return (a["color"] == b["color"] and np.linalg.norm(np.subtract(a["xy"], b["xy"])) < .008
                and abs(np.sin(a["angle"]-b["angle"])) < .07 and a["cap"] == b["cap"])
    return [(a["index"], b["index"]) for a in first for b in second if compatible(a, b)
            and sum(compatible(c, b) for c in first) == sum(compatible(a, c) for c in second) == 1]


def continuous_barrel(item, plastic, camera):
    """Reject spurious pairings across adjacent markers of the same colour."""
    c, s = np.cos(item["angle"]), np.sin(item["angle"])
    # Two narrow stripes on either side of the printed centre line.
    offsets = np.mgrid[-40:41:4, -4:5:8].reshape(2, -1).T
    xy = item["xy"] + .001*offsets @ [[c, s], [-s, c]]
    u, v = np.rint(pixels(np.c_[xy, np.full(len(xy), .015)], camera)).astype(int).T
    if u.min() < 0 or v.min() < 0 or u.max() >= plastic.shape[1] or v.max() >= plastic.shape[0]:
        return False
    return np.mean(plastic[v, u]) > .75
