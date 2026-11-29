"""核对各个实验的页面和代码是否一致。写页面和改代码以后运行：python dev/check.py
只核对一个实验时写上它的目录名，例如 python dev/check.py 01。

检查四件事：
1. 页面上的每一条命令都能运行，页面上写的输出确实是这些命令打印的。
2. 页面上的每一行 Python 代码都能在这个实验、前面的实验或者共用的代码文件里找到。
3. 实验目录里的代码（简要版）的每一行，都原样出现在 harness/ 里的同名文件（完整版）里。
   参数表的最后一行例外：后面的实验可以在它后面加参数，完整版里以它开头的一行也算。
4. 页面用到的图片都在，每个文件不超过 1 MB。
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHARED = ["harness", "robots", "tasks", "grader", "tools", "skills"]
problems = []


def lines_of(text):
    return [line.strip() for line in text.splitlines() if line.strip()]


for folder in sorted(p for p in ROOT.glob("[0-9][0-9]") if p.is_dir()):
    if sys.argv[1:] and folder.name not in sys.argv[1:]:   # 只核对指定的实验，例如 python dev/check.py 05
        continue
    # 页面在 docs/simulation/ 下，代码在这个目录下
    page = ROOT.parent / "docs" / "simulation" / f"experiment-{folder.name}.md"
    if not page.exists():
        problems.append(f"{folder.name}: 找不到页面 {page.relative_to(ROOT.parent)}")
        continue
    blocks = re.findall(r"```(\w*)\n(.*?)```", page.read_text(encoding="utf-8"), flags=re.S)
    if (folder / "reset.py").exists():
        subprocess.run([sys.executable, "reset.py"], cwd=folder, capture_output=True)

    # 1. 命令和输出
    for index, (kind, body) in enumerate(blocks):
        if kind != "bash":
            continue
        printed = ""
        for command in lines_of(body):
            if command.startswith(("source ", "cd ")):
                continue
            words = command.split()
            if words[0] == "python":
                words[0] = sys.executable
            done = subprocess.run(words, cwd=folder, capture_output=True, text=True)
            if done.returncode != 0:
                problems.append(f"{folder.name}: 命令出错：{command}\n{done.stderr[-300:]}")
            printed += done.stdout
        expected = blocks[index + 1][1] if index + 1 < len(blocks) and blocks[index + 1][0] == "" else ""
        remaining = iter(lines_of(printed))
        for line in lines_of(expected):
            if "……" not in line and not any(line == got for got in remaining):
                problems.append(f"{folder.name}: 页面上的输出没有出现：{line}")
                break

    # 2. 页面上的代码
    earlier = [p for p in ROOT.glob("[0-9][0-9]") if p.name <= folder.name]   # 页面也会引用前面实验的代码
    sources = [p for one in earlier for p in one.glob("*.py")] + [p for name in SHARED for p in (ROOT / name).rglob("*.py")]
    sources += list(ROOT.glob("*.py"))
    known = {line for p in sources for line in lines_of(p.read_text(encoding="utf-8"))}
    for kind, body in blocks:
        if kind == "python":
            problems += [f"{folder.name}: 页面上的代码在文件里找不到：{line}" for line in lines_of(body) if line not in known]

    # 3. 简要版和完整版
    for brief in folder.glob("*.py"):
        full = ROOT / "harness" / brief.name
        if full.exists():
            complete = set(lines_of(full.read_text(encoding="utf-8")))
            for line in lines_of(brief.read_text(encoding="utf-8")):
                grown = line.endswith("):") and any(other.startswith(line[:-2] + ",") for other in complete)
                if line not in complete and not grown:
                    problems.append(f"{folder.name}/{brief.name}: 这一行不在完整版里：{line}")

    # 4. 图片
    for name in re.findall(r'src="([^"]+)"', page.read_text(encoding="utf-8")):
        image = page.parent / name
        if not image.exists():
            problems.append(f"{folder.name}: 图片不存在：{name}")
        elif image.stat().st_size > 1_000_000:
            problems.append(f"{folder.name}: 图片超过 1 MB：{name}")

print("\n".join(problems) if problems else "页面和代码一致")
sys.exit(1 if problems else 0)
