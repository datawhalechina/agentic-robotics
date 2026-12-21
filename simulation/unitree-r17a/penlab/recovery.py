"""Check the lone visible blue cap from two wrist positions and straighten a high shoulder."""
import numpy as np

import arm
from sight import centers, color_pixels, components, optical, plane
from skill import CLOSE, OPEN, move


def cap_evidence(views, cal, slot):
    observations = []
    for obs in views:
        blobs = [p for p in components(color_pixels(obs.rgb, "blue"))
                 if len(p) > 550 and np.ptp(p, axis=0).min() > 25]
        if len(blobs) != 1:
            return None
        observations.append((blobs[0], optical(obs, cal)))
    lines = []
    for pixels, camera in observations:
        ray = plane(pixels.mean(0, keepdims=True), 0., *camera)[0]
        d = np.r_[ray, 0.] - camera[0]
        lines.append(np.eye(3)-np.outer(d, d)/(d@d))
    if np.linalg.cond(sum(lines)) > 300:
        return None
    center = np.linalg.solve(sum(lines), sum(m@o[1][0] for m, o in zip(lines, observations)))
    residual = max(np.linalg.norm(m@(center-o[1][0])) for m, o in zip(lines, observations))
    if residual > .002 or not .13 < center[2] < .26:
        return None
    # The square face is invariant under quarter turns. Find its enclosing rectangle.
    pts = plane(observations[0][0], center[2], *observations[0][1])
    def span(a):
        c, s = np.cos(a), np.sin(a)
        return np.ptp(pts @ [[c, -s], [s, c]], axis=0).sum()
    angle = min(np.deg2rad(np.arange(-89., 1., .5)), key=span)
    return dict(xyz=center.tolist(), yaw=float(angle), residual_m=float(residual),
                distance_m=float(np.linalg.norm(center[:2]-centers(cal)[slot])),
                times=[o.time for o in views])


def straighten(cal, slot, cap):
    """Pinch above the rim, unload the shoulder, then unwind about the slot axis."""
    q = [2.4, .4, 1.3, -1.3, -1.1, -.15, -1.2]
    xy = centers(cal)[slot]
    angle = cap["yaw"]
    height = cap["xyz"][2] - .025

    def waypoint(name, h, a, opening, duration, settle=.32):
        nonlocal q
        c, s = np.cos(a), np.sin(a)
        rot = np.array([[-c, -s, 0], [-s, c, 0], [0, 0, -1.]])
        if name == "center":
            xy[0] += .00195  # tip drifts toward the wrist during the quarter-face correction
        q = arm.solve(arm.kinematics(), q, np.r_[xy, h]-.137*rot[:, 0], rot)
        return move(name, q, opening, duration, settle)

    route = [waypoint("reach", .25, angle, OPEN, 1.6),
             waypoint("straddle", height, angle, OPEN, .9),
             move("pinch", q, CLOSE, .42),
             waypoint("unload", height+.007, angle, CLOSE, .35)]
    for i, a in enumerate(np.linspace(angle, 0., 13)[1:]):
        route.append(waypoint(f"rotate{i}", height+.007, a, CLOSE, .16, .04))
    route += [waypoint("center", height+.006, 0., CLOSE, .32),
              move("release", q, OPEN, .35),
              waypoint("retreat", .245, 0., OPEN, .75, .8)]
    return route
