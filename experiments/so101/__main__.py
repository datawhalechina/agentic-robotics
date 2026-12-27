"""SO-101 仿真实验终端一键入口：python -B experiments/so101 <labN | smoke>。

自动扫描 labs/ 目录下的 lab1.py..lab7.py 动态注册子命令，无需手工维护章节列表。
"""
import argparse
import ast
import importlib
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXPERIMENTS = HERE.parent
for _p in (str(HERE), str(HERE / 'sim'), str(EXPERIMENTS), str(EXPERIMENTS.parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _discover_lab_specs():
    """静态扫描 labs/ 目录 lab1.py..lab7.py 提取 CLI_HELP 与 CLI_TASKS（零导入开销）。"""
    specs = []
    for n in range(1, 8):
        path = HERE / "labs" / f"lab{n}.py"
        if not path.is_file():
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        cli_help = f"实验 {n}（全主线或指定选做）"
        cli_tasks = ()
        for node in tree.body:
            if not isinstance(node, ast.Assign) or len(node.targets) != 1:
                continue
            target = node.targets[0]
            if not isinstance(target, ast.Name):
                continue
            try:
                value = ast.literal_eval(node.value)
            except (ValueError, SyntaxError):
                continue
            if target.id == "CLI_HELP" and isinstance(value, str):
                cli_help = value
            elif target.id == "CLI_TASKS" and isinstance(value, (tuple, list)):
                cli_tasks = tuple(str(x) for x in value)
        specs.append((f"lab{n}", cli_help, cli_tasks))
    return specs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("smoke", help="快速跑一次种子 1 叠积木并核验独立评分")

    lab_specs = _discover_lab_specs()
    for name, cli_help, cli_tasks in lab_specs:
        cmd = sub.add_parser(name, help=cli_help)
        if cli_tasks:
            cmd.add_argument("task", nargs="?", choices=cli_tasks)
        else:
            cmd.add_argument("task", nargs="?")

    args = parser.parse_args()
    if args.action == "smoke":
        from labs.runner import grade, run_legacy
        with run_legacy("01", "run_with_record.py", ["1"]) as r:
            verdict = grade("stack", r.out_dir)
            print("种子 1 叠积木演示完成")
            print(verdict["formatted"])
            if not verdict["passed"]:
                raise SystemExit(1)
        return

    mod = importlib.import_module(f"labs.{args.action}")
    mod.run_lesson(args.task)


if __name__ == "__main__":
    main()
