"""SO-101 仿真实验终端一键入口：python -B experiments/so101 lab1 / smoke。"""
import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXPERIMENTS = HERE.parent
if str(EXPERIMENTS) not in sys.path:
    sys.path.insert(0, str(EXPERIMENTS))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)

    sub.add_parser("smoke", help="快速跑一次种子 1 叠积木并核验独立评分")

    l1 = sub.add_parser("lab1", help="实验 1 评分器与执行记录（全主线或指定选做）")
    l1.add_argument("task", nargs="?", choices=("more", "hold", "assets"))

    args = parser.parse_args()
    if args.action == "smoke":
        from so101.runner import grade, run_legacy
        with run_legacy("01", "run_with_record.py", ["1"]) as r:
            verdict = grade("stack", r.out_dir)
            print("种子 1 叠积木演示完成")
            print(verdict["formatted"])
            if not verdict["passed"]:
                raise SystemExit(1)
        return

    if args.action == "lab1":
        from so101 import lab1
        lab1.run_lesson(args.task)


if __name__ == "__main__":
    main()
