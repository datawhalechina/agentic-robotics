"""核对各个实验的页面和代码是否一致。写页面和改代码以后运行：python dev/check.py
只核对一个实验时写上它的目录名，例如 python dev/check.py 05。
加上 --budget 时，另行输出实验页的篇幅、代码、命令与输出预算提醒（仅作提示，不影响退出码）。

检查四件事：
1. 页面（含同编号的 -results.md 附录）上的每一条命令都能运行，页面上写的输出确实是这些命令打印的。
   输出行中的“……”（可带“（……）”说明）作为行内通配符比对其余保留片段；纯省略行跳过。
2. 页面上的每一行 Python 代码（除“# ……”省略注释外）都能在这个实验、前面的实验或者共用的代码文件里找到。
3. 实验目录里的代码（简要版）的每一行，都原样出现在 harness/ 里的同名文件（完整版）里。
   参数表的最后一行例外：后面的实验可以在它后面加参数，完整版里以它开头的一行也算。
4. 页面用到的图片都在，教程图片、音视频和首页演示每个文件不超过 1 MB。
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

import check_media

ROOT = Path(__file__).resolve().parents[1]
SHARED = ["harness", "robots", "tasks", "grader", "tools", "skills"]
ELLIPSIS = re.compile(r"……(?:（[^）]*）)?")
PY_OMIT = re.compile(r"#\s*……(?:（[^）]*）)?")


def lines_of(text):
    return [line.strip() for line in text.splitlines() if line.strip()]


def output_pattern(line):
    """将含“……”的输出预期行转为行内通配正则；纯省略行返回 None。"""
    if "……" not in line:
        return None
    parts = ELLIPSIS.split(line)
    if not any(parts):
        return None
    return re.compile("^" + ".*".join(re.escape(part) for part in parts) + "$")


def budget_notes(label, text):
    """仅作提示的 v6 篇幅与体量体检，不产生阻断错误。"""
    notes = []
    no_code = re.sub(r"```.*?```", "", text, flags=re.S)
    no_details = re.sub(r"<details>.*?</details>", "", no_code, flags=re.S)
    total_cjk = len(re.findall(r"[\u4e00-\u9fff]", no_details))
    if total_cjk > 6500:
        notes.append(f"{label}: 全页正文 {total_cjk} 汉字（建议 ≤ 6500）")

    # 按二级标题切分检查各步与“换一台机器人”
    sections = re.split(r"(^## .*$)", text, flags=re.M)
    heading = "开篇"
    for chunk in sections:
        if chunk.startswith("## "):
            heading = chunk.strip()[3:].strip()
            continue
        visible = re.sub(r"<details>.*?</details>", "", chunk, flags=re.S)
        prose = re.sub(r"```.*?```", "", visible, flags=re.S)
        cjk = len(re.findall(r"[\u4e00-\u9fff]", prose))
        if heading.startswith("第") and "步" in heading:
            if cjk > 1000:
                notes.append(f"{label} [{heading}]: 正文 {cjk} 汉字（建议 ≤ 1000）")
            py_lines = sum(len(lines_of(code)) for code in re.findall(r"```python\n(.*?)```", visible, flags=re.S))
            if py_lines > 30:
                notes.append(f"{label} [{heading}]: 展示代码 {py_lines} 行（建议 ≤ 30）")
            cmds = [
                line for body in re.findall(r"```bash\n(.*?)```", visible, flags=re.S)
                for line in lines_of(body) if not line.startswith(("#", "source ", "cd "))
            ]
            if len(cmds) > 4:
                notes.append(f"{label} [{heading}]: 主线命令 {len(cmds)} 条（建议 ≤ 4）")
        elif heading == "换一台机器人":
            prose_no_table = "\n".join(l for l in prose.splitlines() if not l.strip().startswith("|"))
            mig_cjk = len(re.findall(r"[\u4e00-\u9fff]", prose_no_table))
            if mig_cjk > 200:
                notes.append(f"{label} [换一台机器人]: 说明正文 {mig_cjk} 汉字（建议 ≤ 200）")

    # 输出块行数与行宽检查
    blocks = re.findall(r"```(\w*)\n(.*?)```", text, flags=re.S)
    for idx, (kind, body) in enumerate(blocks):
        if kind == "" and idx > 0 and blocks[idx - 1][0] == "bash":
            out_lines = [line for line in body.splitlines() if line.strip()]
            if len(out_lines) > 12:
                notes.append(f"{label}: 输出块 #{idx} 有 {len(out_lines)} 行（建议 ≤ 12）")
            too_long = [len(line) for line in out_lines if len(line) > 100]
            if too_long:
                notes.append(f"{label}: 输出块 #{idx} 最长行 {max(too_long)} 字符（建议 ≤ 100）")
    return notes


def check_page(folder, page, known, problems):
    label = f"{folder.name} ({page.name})" if page.name.endswith("-results.md") else folder.name
    text = page.read_text(encoding="utf-8")
    if text.startswith("<!-- 由 experiments/so101/"):
        print(f"{label}: 已迁至 SO-101 Notebook，请改用 dev/check_so101.py 核对")
        return
    blocks = re.findall(r"```(\w*)\n(.*?)```", text, flags=re.S)
    if (folder / "reset.py").exists():   # 实验 7 起：页面上的命令会留下文件，核对之前先恢复原状
        subprocess.run([sys.executable, "reset.py"], cwd=folder, capture_output=True)

    # 1. 命令和输出
    for index, (kind, body) in enumerate(blocks):
        if kind != "bash":
            continue
        printed = ""
        for command in lines_of(body):
            if command.startswith(("source ", "cd ", "#")):
                continue
            words = command.split()
            if words[0] == "python":
                words[0] = sys.executable
            done = subprocess.run(words, cwd=folder, capture_output=True, text=True)
            if done.returncode != 0:
                problems.append(f"{label}: 命令出错：{command}\n{done.stderr[-300:]}")
            printed += done.stdout
        expected = blocks[index + 1][1] if index + 1 < len(blocks) and blocks[index + 1][0] == "" else ""
        remaining = iter(lines_of(printed))
        for line in lines_of(expected):
            if "……" in line:
                pattern = output_pattern(line)
                if pattern is not None and not any(pattern.match(got) for got in remaining):
                    problems.append(f"{label}: 页面上的输出没有出现：{line}")
                    break
            elif not any(line == got for got in remaining):
                problems.append(f"{label}: 页面上的输出没有出现：{line}")
                break

    # 2. 页面上的代码
    for kind, body in blocks:
        if kind == "python":
            for line in lines_of(body):
                if PY_OMIT.fullmatch(line):
                    continue
                if line not in known:
                    problems.append(f"{label}: 页面上的代码在文件里找不到：{line}")

    # 4. 图片
    for name in re.findall(r'src="([^"]+)"', text):
        image = page.parent / name
        if not image.exists():
            problems.append(f"{label}: 图片不存在：{name}")


def main():
    parser = argparse.ArgumentParser(description="核对实验页面与代码是否一致。")
    parser.add_argument("folders", nargs="*", help="仅核对指定实验目录（如 05 06）")
    parser.add_argument("--budget", action="store_true", help="输出 v6 篇幅、代码、命令与输出预算提醒（不阻断）")
    args = parser.parse_args()

    problems, warnings = check_media.problems(), []
    for folder in sorted(p for p in ROOT.glob("[0-9][0-9]") if p.is_dir()):
        if args.folders and folder.name not in args.folders:
            continue
        page = ROOT.parent / "docs" / "simulation" / f"experiment-{folder.name}.md"
        if not page.exists():
            problems.append(f"{folder.name}: 找不到页面 {page.relative_to(ROOT.parent)}")
            continue

        earlier = [p for p in ROOT.glob("[0-9][0-9]") if p.name <= folder.name]
        sources = [p for one in earlier for p in one.glob("*.py")] + [p for name in SHARED for p in (ROOT / name).rglob("*.py")]
        sources += list(ROOT.glob("*.py"))
        known = {line for p in sources for line in lines_of(p.read_text(encoding="utf-8"))}

        check_page(folder, page, known, problems)
        if args.budget:
            warnings += budget_notes(folder.name, page.read_text(encoding="utf-8"))

        results = page.with_name(f"experiment-{folder.name}-results.md")
        if results.exists():
            check_page(folder, results, known, problems)

        # 3. 简要版和完整版
        for brief in folder.glob("*.py"):
            full = ROOT / "harness" / brief.name
            if full.exists():
                complete = set(lines_of(full.read_text(encoding="utf-8")))
                for line in lines_of(brief.read_text(encoding="utf-8")):
                    grown = line.endswith("):") and any(other.startswith(line[:-2] + ",") for other in complete)
                    if line not in complete and not grown:
                        problems.append(f"{folder.name}/{brief.name}: 这一行不在完整版里：{line}")

    if warnings:
        print("预算提醒（仅作参考）：\n  " + "\n  ".join(warnings))
    print("\n".join(problems) if problems else "页面和代码一致")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
