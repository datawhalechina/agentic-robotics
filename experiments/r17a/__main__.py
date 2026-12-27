"""R1-7A 教学实验。先运行，再看记录，最后独立评分。"""
import argparse
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
SIM = HERE / "sim"
sys.path[:0] = [str(HERE/"labs"), str(HERE/"labs"/"core"), str(SIM/"penlab"), str(SIM), str(HERE.parent), str(HERE.parents[1])]
from cases import CASES, YAW_OFFSETS_DEG, display_instruction, run_case
from parameters import DEFAULT, load_config


def run(args):
    chosen = [c for c in CASES if args.chapter == c.chapter]
    if args.out:
        root = args.out
        root.mkdir(parents=True, exist_ok=False)
    else:
        (HERE/"out").mkdir(exist_ok=True)
        root = Path(tempfile.mkdtemp(prefix="course-", dir=HERE/"out"))
    print(f"本次记录保存在 {root}", flush=True)
    spec = dict(fixed_grid=True, route=args.route, calibration=args.calibration, seed=args.seed,
                chapter=args.chapter, delay=0, views=args.views,
                cases=[f"{c.chapter}/{c.name}" for c in chosen])
    if args.chapter == 1:
        spec.update(contrast=args.contrast, yaw_offsets_deg=YAW_OFFSETS_DEG[args.contrast])
    if args.chapter == 2:
        spec["opening_probe"] = "unique_unknown"
    (root/"run.json").write_text(json.dumps(spec, indent=2)+"\n")
    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
        tasks = [pool.submit(run_case, root, c, args.seed, args.views,
                             args.calibration, args.route, args.contrast) for c in chosen]
        for task in tasks:
            folder = task.result()
            data = json.loads((folder/"log.json").read_text())
            print(folder.relative_to(root), display_instruction(data["lesson"]),
                  [s["status"] for s in data["steps"]], flush=True)
    print(f"查看记录或评分：{sys.executable} -B {HERE} show {root}（将 show 换成 score 或 verify）")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    lab = commands.add_parser("lab3", help="实验 3 编排，离线回放大模型决策并运行仿真")
    lab.add_argument("task", nargs="?", choices=("keep", "space", "blue", "order", "green", "timeline"))
    lab.add_argument("--fast", action="store_true", help="跳过录制的等待时间，仍执行仿真")
    lab.add_argument("--out", type=Path, help="另存到新目录")
    lab4 = commands.add_parser("lab4", help="实验 4 监控与恢复，离线回放大模型决策并运行仿真")
    lab4.add_argument("task", nargs="?", choices=("high", "normal", "frozen", "wait", "timeout",
                                                  "look_only", "vision", "rule904", "summary"))
    lab4.add_argument("--fast", action="store_true", help="跳过录制的等待时间，仍执行仿真")
    lab4.add_argument("--out", type=Path, help="另存到新目录")
    lab5 = commands.add_parser("lab5", help="实验 5 记忆，离线回放大模型决策并运行仿真")
    lab5.add_argument("task", nargs="?", choices=("still", "hidden", "moved_new", "moved_old",
                                                  "vision_still", "vision_moved", "hidden_904_plain",
                                                  "hidden_904_exp", "extract", "summary"))
    lab5.add_argument("--fast", action="store_true", help="跳过录制的等待时间，仍执行仿真")
    lab5.add_argument("--out", type=Path, help="另存到新目录")
    lab6 = commands.add_parser("lab6", help="实验 6 分层系统，离线回放大模型决策并运行 500 Hz 仿真")
    lab6.add_argument("task", nargs="?", choices=("serial", "overlap", "stall", "bump",
                                                  "vision_serial", "vision_overlap",
                                                  "sweep", "summary"))
    lab6.add_argument("--fast", action="store_true", help="跳过录制的等待时间，仍执行仿真")
    lab6.add_argument("--out", type=Path, help="另存到新目录")
    lab7 = commands.add_parser("lab7", help="实验 7 技能与技能库，离线回放大模型写程序、入库与复用技能")
    lab7.add_argument("task", nargs="?", choices=("summary", "programs"))
    lab7.add_argument("--fast", action="store_true", help="跳过录制的等待时间，仍执行仿真")
    lab7.add_argument("--out", type=Path, help="另存到新目录")
    start = commands.add_parser("run", help="运行实验 1 或 2，输出目录不能已存在")
    start.add_argument("chapter", type=int, choices=(1, 2), help="实验编号")
    start.add_argument("--seed", type=int, default=903)
    start.add_argument("--route", choices=("compact", "baseline"), default="compact",
                       help="抓放路线。baseline 复现原先的关节插值对照")
    start.add_argument("--views", type=int, choices=(1, 2), default=2, help="仅控制实验 1 空盒测量视角数")
    start.add_argument("--contrast", choices=tuple(YAW_OFFSETS_DEG), default="angle",
                       help="实验 1 默认比较放笔角度。选 center 可比较沿用初始坐标和用照片重新定位笔盒的结果")
    start.add_argument("--jobs", type=int, choices=range(1, 5), default=1)
    start.add_argument("--out", type=Path)
    start.add_argument("--config", type=Path, default=DEFAULT, help="控制端标定文件")
    for op, desc in (("show", "查看实验 1–2 运行记录"),
                     ("score", "对实验 1–2 运行记录独立评分"),
                     ("verify", "核对实验 1–2 验收结论")):
        command = commands.add_parser(op, help=desc)
        command.add_argument("root", type=Path)
        command.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.action == "lab3":
        from lab3 import run_lesson
        try:
            return run_lesson(args.task, args.out, not args.fast)
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
    if args.action == "lab4":
        from lab4 import run_lesson
        try:
            return run_lesson(args.task, args.out, not args.fast)
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
    if args.action == "lab5":
        from lab5 import run_lesson
        try:
            return run_lesson(args.task, args.out, not args.fast)
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
    if args.action == "lab6":
        from lab6 import run_lesson
        try:
            return run_lesson(args.task, args.out, not args.fast)
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
    if args.action == "lab7":
        from lab7 import run_lesson
        try:
            return run_lesson(args.task, args.out, not args.fast)
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
    if args.action == "run":
        if args.seed < 0:
            parser.error("种子必须非负")
        if args.out and args.out.exists():
            parser.error("已存在该路径，请换新目录或省略 --out")
        try:
            args.calibration = load_config(args.config)
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
        return run(args)
    from review import review
    try:
        return review(args.root, args.action, args.json)
    except (ValueError, AssertionError, OSError, KeyError) as exc:
        parser.error(f"检查记录时出错，{exc}")


if __name__ == "__main__":
    sys.exit(main())
