"""Tray calibration, from synchronized wrist observations only."""
from dataclasses import replace
import numpy as np

EXTRA = (.64414, 1.49778, -.23929, -1.69906, -1.65503, .44305, -1.47036)


def basis(theta):
    c, s = np.cos(theta), np.sin(theta)
    return np.array([[c, -s], [s, c]])


def updated(prior, estimate):
    return replace(prior, box=tuple(estimate["box"]), yaw=estimate["yaw"])


def valid(view, after, photo):
    return (np.isfinite(view.time) and view.time > after and len(view.joints) == 9
            and np.isfinite(view.joints).all()
            and (not photo or (isinstance(view.rgb, np.ndarray)
                               and view.rgb.shape == (720, 1280, 3)
                               and view.rgb.dtype == np.uint8)))
