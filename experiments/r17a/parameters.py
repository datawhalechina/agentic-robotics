"""Course-specific estimates. No path from this file to scene construction or grading."""
import json
import math
from pathlib import Path

DEFAULT = Path(__file__).with_name("calibration.json")
FIELDS = {"version", "box_center_mm", "box_yaw_deg", "pitch_mm", "standing_mm", "extension_mm"}


def validate(values):
    if (not isinstance(values, dict) or set(values) != FIELDS
            or type(values["version"]) is not int or values["version"] != 1):
        raise ValueError("请按 calibration.json 的字段填写，不能加入当轮任务或答案")
    xy = values["box_center_mm"]
    if not isinstance(xy, list) or len(xy) != 2:
        raise ValueError("box_center_mm 需要两个坐标")
    def check(name, value, low, high):
        if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError(f"{name} 超出课程配置范围 [{low}, {high}]，请检查单位")
    # Reject unit/axis mistakes. These bounds are not guarantees of successful placement.
    for value, center in zip(xy, (-210, -160)):
        check("box_center_mm", value, center-13, center+13)
    check("box_yaw_deg", values["box_yaw_deg"], 172, 188)
    check("pitch_mm", values["pitch_mm"], 17, 18)
    check("standing_mm", values["standing_mm"], 150, 162)
    check("extension_mm", values["extension_mm"], 0, 7)
    return values


def load_config(path=DEFAULT):
    return validate(json.loads(Path(path).read_text(encoding="utf-8")))


def setup(values):
    from guided import Setup
    validate(values)
    return Setup(compact=True, box=tuple(x/1000 for x in values["box_center_mm"]),
                 yaw=math.radians(values["box_yaw_deg"]), pitch_mm=values["pitch_mm"],
                 standing_mm=values["standing_mm"], extension=values["extension_mm"]/1000)


def save_config(path, original, report):
    if report["reason"] != "ok" or report["views"] < 2:
        raise ValueError("没有得到一致的多视角观测，不保存参数")
    # Keep only a coarse prior. No photos, occupied slots, object IDs or scores.
    updated = dict(original, box_center_mm=report["center_mm"],
                   box_yaw_deg=report["yaw_deg"])
    validate(updated)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as file:
        json.dump(updated, file, ensure_ascii=False, indent=2)
        file.write("\n")
