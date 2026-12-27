"""Planar metrology from the two blue bands and the widths of the white ends."""
from dataclasses import dataclass, field
import json
from pathlib import Path

import numpy as np

LENS = json.loads((Path(__file__).resolve().parents[1] / "calibration/jr0002.json").read_text())
K = np.array(LENS["K"])
# Design estimate, Link7 <- optical (right, down, forward). No renderer import.
MOUNT = np.array([[.766044, .556670, .321394, -.044207],
                  [0, .5, -.866025, -.083669],
                  [-.642788, .663414, .383022, -.038682]])


@dataclass(frozen=True)
class Calibration:
    dx: float = 0.  # Link7 x translation error, m
    box: tuple = (-.210, -.160)
    yaw: float = np.pi
    pitch_mm: float = field(default=17.65, kw_only=True)
    standing_mm: float = field(default=156., kw_only=True)


def plane(uv, height, origin, rotation):
    a, b = ((uv - K[:2, 2]) / K.diagonal()[:2]).T
    x, y = a, b
    k1, k2, p1, p2, k3 = LENS["dist"]
    for _ in range(10):
        r = x*x + y*y
        scale = 1 + r*(k1 + r*(k2 + k3*r))
        x, y = ((a - 2*p1*x*y - p2*(r + 2*x*x))/scale,
                (b - 2*p2*x*y - p1*(r + 2*y*y))/scale)
    rays = np.column_stack((x, y, np.ones_like(x))) @ rotation.T
    return origin[:2] + rays[:, :2] * ((height-origin[2])/rays[:, 2])[:, None]


def locate(rgb, link, cal):
    origin = link[0] + link[1] @ (MOUNT[:, 3] + [cal.dx, 0, 0])
    rotation = link[1] @ MOUNT[:, :3]
    r, g, b = rgb.astype(np.int16).transpose(2, 0, 1)
    v, u = np.where((b-r > 95) & (g-r > 65))
    if not 95 <= len(u) <= 600:
        return None
    uv = np.column_stack((u, v))
    return from_bands(uv, (r > 232) & (g > 232) & (b > 225), origin, rotation, [.042, .038])


def from_bands(uv, plastic, origin, rotation, extent):
    axis = np.linalg.eigh(np.cov(uv.T))[1][:, -1]
    side = (uv - uv.mean(0)) @ axis > 0
    groups = [uv[side], uv[~side]]
    if any(len(p) < 38 or np.ptp(p, axis=0).max() > 38 for p in groups):
        return None
    centers = np.array([p.mean(0) for p in groups])
    xy = plane(centers, .014, origin, rotation)
    delta = xy[1]-xy[0]
    length = np.linalg.norm(delta)
    if abs(length-.150) > .005:
        return None
    unit = delta/length
    # Compare transverse spans of bright plastic 8–22 mm inboard of each band.
    v, u = np.where(plastic)
    points = plane(np.column_stack((u, v)), .014, origin, rotation) - xy.mean(0)
    along, across = np.array([unit, [-unit[1], unit[0]]]) @ points.T
    widths = []
    for sign in (-1, 1):
        a = across[(along*sign > .053) & (along*sign < .067) & (abs(across) < .011)]
        widths.append(float(np.ptp(a)) if len(a) > 40 else 0.)
    direction = 0
    if 0.007 < min(widths) < .0115 and .012 < max(widths) < .017:
        direction = 1 if widths[1] > widths[0] else -1
        heights = np.where(np.array(widths) > .012, .015, .0125)
        xy = plane(centers, heights, origin, rotation)
    angle = np.arctan2(*(xy[1]-xy[0])[::-1])
    center = xy.mean(0)
    # Sensitivity to one pixel at either centroid, plus half the length residual.
    shift = plane(centers+1, .014, origin, rotation) - plane(centers, .014, origin, rotation)
    margin = np.linalg.norm(shift, axis=1).max() + abs(length-.150)/2
    if np.any(abs(center - [.12, -.21]) > extent) or margin > .003:
        return None
    return dict(xy=center.tolist(), angle=float(angle % np.pi), bands=centers.tolist(),
                widths=widths, cap=int(direction * np.sign(np.sin(angle))),
                sensitivity_m=float(margin), sensitivity_rad=float(2*margin/length))


def rim_profile(rgb, link, cal):
    """Measure all four inner lip edges at the known rim height, in millimetres."""
    origin = link[0] + link[1] @ (MOUNT[:, 3] + [cal.dx, 0, 0])
    rotation = link[1] @ MOUNT[:, :3]
    # Rectify to the base plane. Rows follow base y, columns follow base x.
    y, x = np.mgrid[-80:80:.25, -62:62:.25]
    points = np.column_stack((x.ravel(), y.ravel(), np.full(x.size, 126.)))
    rays = (points*.001 + [*cal.box, 0.] - origin) @ rotation
    if np.min(rays[:, 2]) < .08:
        return None
    a, b = (rays[:, :2]/rays[:, 2:]).T
    k1, k2, p1, p2, k3 = LENS["dist"]
    r = a*a + b*b
    scale = 1 + r*(k1 + r*(k2 + k3*r))
    u = K[0, 2] + K[0, 0]*(a*scale + 2*p1*a*b + p2*(r+2*a*a))
    v = K[1, 2] + K[1, 1]*(b*scale + 2*p2*a*b + p1*(r+2*b*b))
    valid = (u >= 0) & (v >= 0) & (u < rgb.shape[1]-1) & (v < rgb.shape[0]-1)
    u, v = np.where(valid, u, 0), np.where(valid, v, 0)
    i, j = u.astype(int), v.astype(int)
    red = rgb[:, :, 0]
    intensity = sum(red[j+dy, i+dx]*(1-abs(u-i-dx))*(1-abs(v-j-dy))
                    for dx in (0, 1) for dy in (0, 1))
    return np.where(valid, intensity, np.nan).reshape(x.shape)


def measure_rim(rgb, link, cal):
    image = rim_profile(rgb, link, cal)
    if image is None:
        return None
    sides = []
    # Each scan goes from the darker inner wall toward the bright horizontal lip.
    for axis, (half, span) in enumerate(((35.1, 32), (52.75, 15))):
        view = image if axis == 0 else image.T
        along = np.arange(-span, span+1)
        for sign in (-1, 1):
            cross = sign * (half + np.arange(-20, 20, .25))
            strips = view[(view.shape[0]//2 + 4*along)[:, None],
                          (view.shape[1]//2 + np.rint(4*cross)).astype(int)]
            # Keep subpixel crossings with a sustained dark-to-bright step.
            row, col = np.where((strips[:, 6:-7] < 165) & (strips[:, 7:-6] >= 165)
                                & (strips[:, 3:-10] < 151) & (strips[:, 10:-3] > 175))
            col += 6
            f = (165-strips[row, col])/(strips[row, col+1]-strips[row, col])
            p = np.column_stack((cross[col]+sign*.25*f, along[row]))
            if len(p) < len(along)*.65:
                return None
            sides.append((p if axis == 0 else p[:, ::-1], axis, sign*half, row, len(along)))

    # Opposite sides must give the same translation at one common orientation.
    best = None
    for theta in np.deg2rad(np.arange(-8., 8.01, .1)):
        c, s = np.cos(theta), np.sin(theta)
        basis = np.array([[c, -s], [s, c]])
        offsets = [p @ basis[:, axis] - d for p, axis, d, _, _ in sides]
        local = np.array([np.median(np.concatenate(offsets[i:i+2])) for i in (0, 2)])
        # Multiple transitions on one scan count only once.
        residual = []
        for i, values in enumerate(offsets):
            rows, count = sides[i][-2:]
            err = np.full(count, np.inf)
            np.minimum.at(err, rows, abs(values-local[i//2]))
            residual.append(err)
        support = [np.mean(e < .6) for e in residual]
        loss = np.mean([np.median(e) for e in residual])
        if min(support) >= .7 and loss < .35 and (best is None or loss < best[0]):
            best = loss, theta, basis @ local, support
    if best is None:
        return None
    loss, theta, shift, support = best
    return dict(center=(cal.box + .001*shift).tolist(), yaw=float(np.pi+theta),
                residual_mm=float(loss), coverage=list(map(float, support)))
