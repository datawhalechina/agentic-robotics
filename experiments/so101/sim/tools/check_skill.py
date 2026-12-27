"""入库检查：一个技能包在一台机器人上依次过四层检查，结果写成验证记录。

用法（在某个实验的目录里）：
      python ../tools/check_skill.py ../skills/place-block --robot so101 --task stack --flow place_flow
选项：--robot so101       在哪一台机器人上检查
      --task stack          试运行和回归用哪个任务
      --flow place_flow     用到这条技能的流程，tasks/ 下的一个文件。不带技能的一边用任务自己指定的流程
      --runs 30             试运行看前多少个回合，默认 30
      --seeds 100           回归用种子 0 到多少（不含），默认 100
      --by 操作者           检查的人，写进验证记录

四层依次是：格式，依赖，试运行，回归。前两层不需要机器人运动。前面的一层没有通过，后面的就不做。
试运行和回归各运行一批由代码做决定的回合，所以只对可执行技能做；文本技能要由大模型做决定才用得上，到依赖这一层为止。
四层都通过，这个版本在这台机器人上的状态记为 verified（已验证），否则是 trial（试用）。
验证记录写在技能包的 records/ 下，一台机器人一个版本一个文件。试运行和回归的执行记录存在当前目录的 out/ 下。
"""
import argparse
import ast
import datetime
import importlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT.parents[2])]

from harness import skills
from harness.gate import TYPES

parser = argparse.ArgumentParser()
parser.add_argument("folder")
parser.add_argument("--robot", required=True)
parser.add_argument("--task", default="stack")
parser.add_argument("--flow")
parser.add_argument("--runs", type=int, default=30)
parser.add_argument("--seeds", type=int, default=100)
parser.add_argument("--by", default="操作者")
args = parser.parse_args()
folder = Path(args.folder).resolve()
REQUIRED = ("id", "version", "robots", "requires", "scope", "records")   # 清单里必须有的键


def report(layer, passed, note):
    print(f"第 {layer} 层　{'通过' if passed else '没有通过'}　{note}")
    return passed


def form():
    """第 1 层，格式：说明文件有名称、描述和正文，清单读得出来、必填的键都在，标识在技能库里不重复。"""
    page = folder / "SKILL.md"
    text = page.read_text(encoding="utf-8") if page.exists() else ""
    head = text.split("---\n", 2)[1] if text.count("---\n") >= 2 else ""
    missing = [key for key in ("name", "description") if not any(line.startswith(key + ": ") for line in head.splitlines())]
    if missing:
        return None, f"说明文件的开头没有 {'、'.join(missing)}"
    try:
        skill = skills.parse(folder)
    except Exception as error:
        return None, f"技能包读不出来，{type(error).__name__}：{error}"
    manifest = skill["manifest"]
    missing = [key for key in REQUIRED if key not in manifest]
    if missing:
        return None, f"清单缺少 {'、'.join(missing)}"
    if not 0 < len(skill["name"]) <= 64 or not 0 < len(skill["description"]) <= 1024 or not skill["body"]:
        return None, "说明文件要有名称（不超过 64 个字符）、描述（不超过 1024 个字符）和正文"
    if not skill["name"] == manifest["id"] == folder.name:
        return None, f"说明文件的名称 {skill['name']}、清单的标识 {manifest['id']} 和文件夹的名称 {folder.name} 要相同"
    same = [other.name for other in folder.parent.iterdir()
            if other != folder and (other / "manifest.json").exists()
            and json.loads((other / "manifest.json").read_text(encoding="utf-8")).get("id") == manifest["id"]]
    if same:
        return None, f"标识 {manifest['id']} 和技能库里的 {'、'.join(same)} 重复"
    return skill, f"名称 {skill['name']}，版本 {manifest['version']}，描述 {len(skill['description'])} 个字符，正文 {len(skill['body'])} 个字符"


def depends(skill):
    """第 2 层，依赖：依赖的工具这台机器人都有；入口的函数能导入，参数合乎规定；代码只用清单里列出的工具，不引用机器人和任务的代码。"""
    manifest = skill["manifest"]
    task = importlib.import_module(f"tasks.{args.task}")
    package = importlib.import_module(f"robots.{args.robot}")
    robot = package.connect(task.World(0))
    tools = importlib.import_module(f"robots.{args.robot}.tools").tools(robot)
    if (Path(package.__file__).parent / "lower.py").exists():
        tools += importlib.import_module(f"robots.{args.robot}.lower").tools(robot)
    names = {tool.name for tool in tools}
    if args.robot not in manifest["robots"]:
        return False, f"清单里适用的机器人是 {'、'.join(manifest['robots'])}，没有 {args.robot}"
    missing = [name for name in manifest["requires"] if name not in names]
    if missing:
        return False, f"依赖的工具 {'、'.join(missing)} 这台机器人没有"
    if "entry" not in manifest:
        return True, f"依赖的 {len(manifest['requires'])} 个工具都有；这是一条文本技能，没有代码"
    entry = manifest["entry"]
    tree = ast.parse((folder / entry["file"]).read_text(encoding="utf-8"))
    defined = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}
    lacking = [name for name in (entry["tool"], "applicable", "achieved") if name not in defined]
    if lacking:
        return False, f"{entry['file']} 里没有函数 {'、'.join(lacking)}"
    properties = entry["parameters"].get("properties", {})
    wrong = [key for key, spec in properties.items() if spec.get("type") not in TYPES or not spec.get("description")]
    if wrong or not set(entry["parameters"].get("required", [])) <= set(properties):
        return False, f"入口的参数不合规定：{'、'.join(wrong) or 'required 里有 properties 里没有的参数'}"
    imported = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    imported |= {node.module.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module}
    outside = sorted(imported & {"robots", "tasks", "harness", "mujoco"})
    if outside:
        return False, f"代码引用了 {'、'.join(outside)}，技能的代码只能通过工具接触机器人"
    used = {node.args[0].value for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("call", "allowed")
            and node.args and isinstance(node.args[0], ast.Constant)}
    undeclared = sorted(used - set(manifest["requires"]))
    if undeclared:
        return False, f"代码里用到的工具 {'、'.join(undeclared)} 没有写进清单的 requires"
    return True, f"依赖的 {len(manifest['requires'])} 个工具都有；入口 {entry['tool']} 可以导入，代码里用到的工具都在清单里"


def episode(seed, with_skill):
    """运行一个回合和评分器。返回评分器是否判为成功，以及执行记录的各行。"""
    out = Path("out") / f"check-{folder.name}" / ("with" if with_skill else "without") / f"seed-{seed}"
    command = [sys.executable, str(ROOT / "run.py"), "--robot", args.robot, "--task", args.task, "--seed", str(seed), "--out", str(out)]
    if with_skill:
        command += ["--flow", args.flow, "--skills", str(folder.parent), "--trial"]
    subprocess.run(command, capture_output=True, text=True)
    grade = subprocess.run([sys.executable, str(ROOT / "grader" / f"{args.task}.py"), str(out)], capture_output=True, text=True)
    lines = [json.loads(text) for text in open(out / "record.jsonl", encoding="utf-8")]
    return grade.stdout.startswith("成功"), lines


def trial_and_regression(skill):
    """第 3 层和第 4 层。带技能的一边运行一遍，前 runs 个回合用来看后置条件，全部的回合和不带技能的一边比较。"""
    tool = skill["manifest"]["entry"]["tool"]
    with_skill = {seed: episode(seed, True) for seed in range(args.seeds)}
    calls = {seed: [line for line in with_skill[seed][1] if line["type"] == "tool_call" and line.get("id") and line["name"] == tool]
             for seed in range(args.runs)}
    held = [seed for seed, lines in calls.items() if lines and all(line["result"].get("achieved") is not False for line in lines)
            and with_skill[seed][0]]
    failed = [seed for seed in calls if seed not in held]
    trial = {"task": args.task, "flow": args.flow, "seeds": f"0-{args.runs - 1}", "runs": args.runs, "achieved": len(held), "failed": failed}
    passed = report(3, not failed, f"试运行：种子 0 到 {args.runs - 1}，{args.runs} 个回合里后置条件成立并且评分器判为成功的 {len(held)} 个"
                    + (f"，不成立的种子 {failed}" if failed else ""))
    if not passed:
        return trial, None
    without = {seed: episode(seed, False)[0] for seed in range(args.seeds)}
    both = [seed for seed in without if without[seed] and with_skill[seed][0]]
    only_without = [seed for seed in without if without[seed] and not with_skill[seed][0]]
    only_with = [seed for seed in without if not without[seed] and with_skill[seed][0]]
    regression = {"task": args.task, "seeds": f"0-{args.seeds - 1}", "both": len(both), "only_without": only_without, "only_with": only_with}
    report(4, not only_without, f"回归：种子 0 到 {args.seeds - 1}，带和不带这条技能都成功的 {len(both)} 个，"
           f"原来成功、现在失败的种子 {only_without}，原来失败、现在成功的种子 {only_with}")
    return trial, regression


skill, note = form()
passed = report(1, skill is not None, "格式：" + note)
trial = regression = None
if passed:
    passed, note = depends(skill)
    report(2, passed, "依赖：" + note)
if passed and "entry" not in skill["manifest"]:
    print("第 3 层和第 4 层没有做：文本技能要由大模型做决定才用得上，这个脚本不发请求")
    passed = False
elif passed:
    if not args.flow:
        sys.exit("试运行和回归要用 --flow 指明用到这条技能的流程")
    trial, regression = trial_and_regression(skill)
    passed = regression is not None and not regression["only_without"]
if skill is not None:
    manifest = skill["manifest"]
    record = {"skill": manifest["id"], "version": manifest["version"], "robot": args.robot,
              "status": "verified" if passed else "trial", "digest": skills.digest(folder),
              "environment": f"仿真环境，机器人 {args.robot}，任务 {args.task}",
              "trial": trial, "regression": regression,
              "date": datetime.date.today().isoformat(), "checked_by": args.by}
    path = folder / manifest["records"] / f"{args.robot}-{manifest['version']}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"状态：{skills.STATUS[record['status']]}（{record['status']}）。验证记录写在 {path.relative_to(folder.parent.parent) if folder.parent.parent in path.parents else path}")
