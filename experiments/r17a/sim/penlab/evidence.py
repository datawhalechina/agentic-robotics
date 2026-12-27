"""Check recorded decisions without a scene. Render only what the controller could see."""
import numpy as np
from PIL import Image

from skill import Reading, Turn


def same(got, expected, path):
    if isinstance(expected, dict):
        if got.keys() != expected.keys():
            raise ValueError(f"{path} keys differ")
        for key in got:
            same(got[key], expected[key], f"{path}.{key}")
    elif isinstance(expected, list):
        for i, (a, b) in enumerate(zip(got, expected, strict=True)):
            same(a, b, f"{path}[{i}]")
    elif isinstance(expected, float):
        if not np.isclose(got, expected, atol=1e-8, rtol=0):
            raise ValueError(f"{path} differs")
    elif got != expected:
        raise ValueError(f"{path} differs")


def check_program(folder, log, program):
    """Reconstruct a controller run from RGB, time and the nine measured joints."""
    command = next(program)
    with np.load(folder/"trace.npz") as trace:
        arm = trace["arm"]
    start = -1
    for i, m in enumerate(log["motions"]):
        if command is None or any(getattr(command, k) != m[k] for k in ("name", "seconds", "settle", "photo")):
            raise ValueError(f"motion {i} differs")
        end = m["end"]
        if end-start != round(100*(command.seconds+command.settle)):
            raise ValueError(f"bad sample window at {i}")
        if isinstance(command, Turn):
            np.testing.assert_allclose(m["control"], command.control, rtol=0, atol=1e-8)
            # Verify the interior as well as the endpoint using the 10 ms trace.
            t = np.arange(1, end-start+1)[:, None]/(100*command.seconds)
            u = .5-.5*np.cos(np.pi*np.minimum(1., t))
            curve = ((1-u)**2*arm[start, 1:8] + 2*u*(1-u)*command.control
                     + u**2*command.target[:7])
            np.testing.assert_allclose(arm[start+1:end+1, 1:8], curve, rtol=0, atol=1e-8)
        elif "control" in m:
            raise ValueError(f"unexpected control point at {i}")
        start = end
        np.testing.assert_allclose(arm[end, 1:10], command.target, rtol=0, atol=1e-8)
        np.testing.assert_allclose(arm[end, 1:19], [*m["target"], *m["measured"]], rtol=0, atol=1e-8)
        np.testing.assert_allclose(arm[end, 0], m["time"], rtol=0, atol=1e-8)
        image = None
        if command.photo:
            with Image.open(folder/m["image"]) as source:
                image = np.array(source)
        reading = Reading(float(arm[end, 0]), tuple(arm[end, 10:19].tolist()), image)
        try:
            command = program.send(reading)
        except StopIteration as done:
            steps = done.value
            command = None
    if command is not None or start != len(arm)-1:
        raise ValueError("incomplete replay")
    same(steps, log["steps"], "steps")
    return steps
