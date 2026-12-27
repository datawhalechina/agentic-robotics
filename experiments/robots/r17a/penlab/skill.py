"""Generator protocol: send only timestamped joint readings and requested RGB."""
from dataclasses import dataclass, replace

import mujoco as mj
import numpy as np

import arm
from vision import Calibration

SURVEY = (1.678, 1.4, .807, -1.57, -1.623, .154, -1.455)
LOOK = (1.346, 2.368, 2.404, -1.207, -1.037, -.52, -1.56)
OPEN, CLOSE = .012, -.020
SLIDE_ALLOWANCE = .0018  # m, fixed turn path, development calibration


@dataclass(frozen=True)
class Reading:
    time: float
    joints: tuple
    rgb: np.ndarray | None = None

    @property
    def gap(self):
        return .0459 + sum(self.joints[7:])


@dataclass(frozen=True)
class Motion:
    name: str
    target: tuple
    seconds: float
    settle: float = .32
    photo: bool = False


@dataclass(frozen=True, kw_only=True)
class Turn(Motion):
    """Quadratic Bezier control point for the seven arm joints (radians)."""
    control: tuple


def compact_turn(start, sign):
    """Pre-align in free space. The final alignment still uses the measured box.

    via is the end of the turn, bend the desired midpoint deviation from
    linear joint interpolation, both in degrees. Fit for this fixed workcell.
    """
    if sign not in (-1, 1):
        raise ValueError("pen direction unavailable")
    if sign > 0:
        via = [89, 24, 68, -48, 104, -21, 29]
        bend = [5, -21, 10, 14, -6, -15, -33]
    else:
        via = [84, 40, 63, -56, -47, -4, -68]
        bend = [-3, -6, 10, -1, 0, -4, -23]
    end = np.deg2rad(via)
    # At u=.5 the Bezier control point has weight .5. Clipping it keeps the
    # whole curve in the convex joint limits, including extreme pickup poses.
    control = .5*(np.asarray(start[:7])+end) + 2*np.deg2rad(bend)
    control = np.clip(control, *arm.kinematics().jnt_range[:7].T)
    return Turn("turn", (*map(float, end), CLOSE, CLOSE), 2.2,
                control=tuple(map(float, control)))


def pose(q, body="Link7"):
    model = arm.kinematics()
    data = mj.MjData(model)
    data.qpos[:7] = q[:7]
    mj.mj_forward(model, data)
    b = data.body(body)
    return b.xpos.copy(), b.xmat.reshape(3, 3).copy()


def move(name, q, slide, seconds, settle=.32, photo=False):
    return Motion(name, (*map(float, q), slide, slide), seconds, settle, photo)


def plan_pick(estimate, start, opening=OPEN):
    angle = estimate["angle"]
    z = [np.cos(angle), np.sin(angle), 0.]
    x = [0., 0., -1.]
    rotation = np.array([x, np.cross(z, x), z]).T
    p = np.r_[estimate["xy"], .145]
    model = arm.kinematics()
    down = arm.solve(model, start[:7], p, rotation)
    up = arm.solve(model, down, p+[0, 0, .085], rotation)
    carry = arm.solve(model, up, p+[-.035, 0, .085], rotation)
    return [move("approach", up, opening, 1.15), move("lower", down, opening, .85),
            move("close", down, CLOSE, .38), move("lift", up, CLOSE, .85),
            move("carry", carry, CLOSE, .62)]


def transfer(obs, estimate, cal, slot, result, *, crowded=False, pause=False,
             extension=SLIDE_ALLOWANCE):
    """One selected observation and one requested destination. No choice of task order."""
    try:
        moves = plan_pick(estimate, obs.joints, -.004 if crowded else OPEN)
    except ValueError:
        return dict(result, status="unreachable")
    carry_target = moves[-1].target
    for motion in moves:
        obs = yield motion
        if motion.name == "close":
            # Project the observed pen center into the measured hand at closure.
            p, rotation = pose(obs.joints, "dex1_base_link")
            grasp = rotation.T @ (np.r_[estimate["xy"], .0075]-p)
            result.update(grasp=grasp.tolist(), closure=obs.time)
        if motion.name in ("close", "lift", "carry"):
            if obs.gap < .010:
                return dict(result, status="empty" if motion.name == "close" else "slip")
            if not .013 <= obs.gap <= .017:
                return dict(result, status="uncertain")
    result.update(held=True, status="held")
    if slot is None:
        return result
    if not estimate["cap"]:
        return dict(result, status="direction_unknown")
    try:
        grasp[0] += extension
        grasp[1] = (obs.joints[8]-obs.joints[7])/2
        result.update(offset=grasp.tolist())
        moves = plan_place(cal, slot, estimate["cap"], grasp, crowded)
        if getattr(cal, "compact", False):
            # Keep the original IK branch for alignment and descent. The
            # upright IK solution now only seeds the next solve.
            moves[0] = compact_turn(carry_target, estimate["cap"])
    except ValueError:
        return dict(result, status="place_unreachable")
    for motion in moves:
        if pause and motion.name == "retreat":
            motion = replace(motion, settle=motion.settle+2.)
        obs = yield motion
        if motion.name not in ("release", "retreat") and not .013 <= obs.gap <= .017:
            return dict(result, status="slip")
    return dict(result, status="released")


def plan_place(cal, slot, sign, offset, crowded=False):
    row, col = divmod(slot, 4)
    if not 0 <= row < 6:
        raise ValueError("invalid slot")
    c, s = np.cos(cal.yaw), np.sin(cal.yaw)
    grid = np.array([[c, -s], [s, c]])
    goal = cal.box + grid @ (np.array([col-1.5, row-2.5])*(cal.pitch_mm/1000))
    x = np.r_[grid[:, 0], 0.]
    z = np.array([0., 0., sign])
    rotation = np.array([x, np.cross(z, x), z]).T
    seed = [1.64, .32, 1.2, -1.14, 2.04 if sign == 1 else -1.11, .19*sign, .98*sign]

    def solve(q, center):
        return arm.solve(arm.kinematics(), q, center-rotation@offset, rotation)

    turn = solve(seed, np.array([-.08, -.24, .24]))
    if crowded:
        return over_caps(turn, goal, rotation, offset, sign)
    # In the elbow-up branch J5 can saturate near the high approach.
    # Try a more folded shoulder before rejecting this box pose.
    approach = []
    folded = [1.62, .05, .96, -.46, 2.15, .1, .26]
    try:
        align = solve(turn, np.r_[goal, .211])
    except ValueError:
        if sign < 0:
            raise
        try:
            align = solve(folded, np.r_[goal, .211])
        except ValueError:
            # Enter above the open end of the box before lowering the hand.
            entry = solve(folded, np.r_[goal + .030*grid[:, 1], .214])
            approach.append(move("entry", entry, CLOSE, 1.15))
            align = solve(folded, np.r_[goal, .197])
    above = solve(align, np.r_[goal, .178])
    near = solve(above, np.r_[goal, .165])
    insert = solve(near, np.r_[goal, .151])
    return [move("turn", turn, CLOSE, 2.2), *approach, move("align", align, CLOSE, 1.25),
            move("above", above, CLOSE, .55), move("near", near, CLOSE, .35),
            move("insert", insert, CLOSE, .35), move("release", insert, OPEN, .35),
            move("retreat", align, OPEN, .85, .8)]


def over_caps(turn, goal, rotation, offset, sign):
    """Clear 156 mm neighbours, unwind over the thin end, release above the caps."""
    path = [move("turn", turn, CLOSE, 2.2)]
    q = turn
    for name, h, angle, duration in [
        ("align", .246, -18, 1.4), ("mouth", .233, -14, .38),
        ("guide", .220, -9, .38), ("square", .207, -5, .38),
        ("above", .195, 0, .38), ("insert", .182, 0, .38),
    ]:
        yaw = np.deg2rad(angle if sign > 0 else 0)
        c, s = np.cos(yaw), np.sin(yaw)
        r = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]]) @ rotation
        p = np.r_[goal, h] - r@offset
        try:
            q = arm.solve(arm.kinematics(), q, p, r)
        except ValueError:
            q = arm.solve(arm.kinematics(), [1.62, .05, .96, -.46, 2.15, .1, .26], p, r)
        path.append(move(name, q, CLOSE, duration, .22))
    return path + [move("release", q, OPEN, .35),
                   move("retreat", path[1].target[:7], OPEN, .85, .8)]
