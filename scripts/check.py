"""核对各个实验的代码与公共入口是否一致。写页面和改代码以后运行：python scripts/check.py
只核对一个实验时写上它的目录名，例如 python scripts/check.py 05。
加上 --budget 时，另行输出非 Notebook 实验页的篇幅、代码、命令与输出预算提醒（仅作提示，不影响退出码）。

检查四件事：
1. 实验页面（docs/simulation/so101/experiment-0N.md）：若已迁至 SO-101 Notebook，提示改用 scripts/check_so101.py；
   其余传统脚本页仍在隔离副本中核对命令输出、Python 代码来源与图片路径。
2. 实验目录里的代码（简要版）的每一行，都原样出现在 harness/ 里的同名文件（完整版）里。
   参数表的最后一行和本地路径常量例外。
3. 教程图片、音视频和首页演示每个文件不超过 1 MB。
4. 公共入口 experiments/so101/sim/run.py 与既有实验入口在限定对照范围内保持调用序列与终态一致。
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

_SCRIPTS = str(Path(__file__).resolve().parent)
if _SCRIPTS not in sys.path:
    sys.path.insert(0, _SCRIPTS)

import check_media

REPO = Path(__file__).resolve().parents[1]
EXPERIMENTS = REPO / "experiments"
SIM_ROOT = EXPERIMENTS / "so101" / "sim"
HARNESS_DIR = REPO / "harness"
DOCS_SO101 = REPO / "docs" / "simulation" / "so101"
SHARED = ["robots", "tasks", "grader", "tools"]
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


def _ignore_runtime(_dirpath, names):
    """隔离复制代码与技能时跳过缓存、临时输出、验证记录和隐藏文件（如 .DS_Store）。"""
    return [n for n in names if n in ("__pycache__", "out", "copy", "records", "recorded") or n.startswith(".")]


def stage_isolated_experiments(tmp_root):
    """在临时目录构造完全隔离的仓库子树副本，保持 experiments/so101/sim 与 harness/ 相对层级不变。"""
    iso_repo = Path(tmp_root) / "repo"
    iso_exp = iso_repo / "experiments"
    iso_sim = iso_exp / "so101" / "sim"
    iso_sim.mkdir(parents=True, exist_ok=True)
    if (EXPERIMENTS / "models").exists():
        (iso_exp / "models").symlink_to(EXPERIMENTS / "models")
    if (EXPERIMENTS / "providers.json").is_file():
        shutil.copy2(EXPERIMENTS / "providers.json", iso_exp / "providers.json")
    if HARNESS_DIR.is_dir():
        shutil.copytree(HARNESS_DIR, iso_repo / "harness", ignore=_ignore_runtime)
    shutil.copy2(SIM_ROOT / "run.py", iso_sim / "run.py")
    for name in SHARED:
        src = SIM_ROOT / name
        if src.is_dir():
            shutil.copytree(src, iso_sim / name, ignore=_ignore_runtime)
    skills_src = EXPERIMENTS / "so101" / "skills"
    if skills_src.is_dir():
        shutil.copytree(skills_src, iso_exp / "so101" / "skills", ignore=_ignore_runtime)
    for folder in sorted(p for p in SIM_ROOT.glob("[0-9][0-9]") if p.is_dir()):
        dst = iso_sim / folder.name
        shutil.copytree(folder, dst, ignore=_ignore_runtime)
        rec = folder / "recorded"
        if rec.is_dir():
            (dst / "recorded").symlink_to(rec)
    return iso_repo, iso_sim


def _extract_calls(record_path):
    lines = [json.loads(line) for line in Path(record_path).read_text(encoding="utf-8").splitlines() if line.strip()]
    return [(l["name"], l["arguments"]) for l in lines if l["type"] == "tool_call" and l.get("id")]


def _run_checked(cmd, cwd, env, label, problems):
    done = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True)
    if done.returncode != 0:
        problems.append(f"parity ({label}): 命令失败 {' '.join(map(str, cmd))}\n{done.stderr[-300:]}")
        return None
    return done.stdout.strip()


def check_common_parity(iso_repo, iso_sim, selected_folders, problems):
    """核对公共入口 run.py 与旧入口在限定范围内的调用序列和终态一致性。"""
    py = sys.executable  # 不可 resolve()，保留 .venv
    env = os.environ.copy()
    env["PYTHONPATH"] = str(iso_repo) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    want = set(selected_folders) if selected_folders else {"04", "05", "06"}
    parity_dir = iso_sim / "_parity_out"
    parity_dir.mkdir(exist_ok=True)

    full_pairs = []
    if "05" in want:
        full_pairs.append((
            "05-594", "stack",
            (iso_sim / "05", [py, "run.py", "594"], iso_sim / "05/out/seed-594"),
            (iso_sim, [py, "run.py", "--robot", "so101", "--task", "stack", "--seed", "594",
                       "--without", "lower", "--out", str(parity_dir / "common-05-594")],
             parity_dir / "common-05-594"),
        ))
    if "06" in want:
        full_pairs.append((
            "06-594", "stack",
            (iso_sim / "06", [py, "run.py", "594", "--task", "stack", "--out", str(parity_dir / "06-594")],
             parity_dir / "06-594"),
            (iso_sim, [py, "run.py", "--robot", "so101", "--task", "stack", "--seed", "594",
                       "--out", str(parity_dir / "common-06-594")],
             parity_dir / "common-06-594"),
        ))
        full_pairs.append((
            "06-belt-3", "belt",
            (iso_sim / "06", [py, "run.py", "3", "--task", "belt", "--latency", "1",
                              "--out", str(parity_dir / "06-belt-3")],
             parity_dir / "06-belt-3"),
            (iso_sim, [py, "run.py", "--robot", "so101", "--task", "belt", "--seed", "3",
                       "--latency", "1", "--out", str(parity_dir / "common-06-belt-3")],
             parity_dir / "common-06-belt-3"),
        ))

    for label, task, (cwd_a, cmd_a, out_a), (cwd_b, cmd_b, out_b) in full_pairs:
        if _run_checked(cmd_a, cwd_a, env, f"{label}:legacy", problems) is None:
            continue
        if _run_checked(cmd_b, cwd_b, env, f"{label}:common", problems) is None:
            continue
        if _extract_calls(out_a / "record.jsonl") != _extract_calls(out_b / "record.jsonl"):
            problems.append(f"parity ({label}): 调用序列不一致")
        if (out_a / "final_state.npy").read_bytes() != (out_b / "final_state.npy").read_bytes():
            problems.append(f"parity ({label}): final_state.npy 不一致")
        for tag, out_dir in (("legacy", out_a), ("common", out_b)):
            g = _run_checked([py, str(iso_sim / "grader" / f"{task}.py"), str(out_dir)], iso_sim, env, f"{label}:grade-{tag}", problems)
            if g is not None and not g.startswith("成功"):
                problems.append(f"parity ({label}:{tag}): 独立评分未通过：{g}")

    seq_pairs = []
    if "04" in want:
        seq_pairs.append((
            "replay-04-16",
            (iso_sim / "04", [py, "run.py", "16", "replay"], iso_sim / "04/out/replay-seed-16"),
            (iso_sim, [py, "run.py", "--robot", "so101", "--task", "stack", "--seed", "16",
                       "--decide", "replay", "--record", str(iso_sim / "04/recorded/seed-16.jsonl"),
                       "--without", "lower", "--out", str(parity_dir / "common-replay-16")],
             parity_dir / "common-replay-16"),
        ))
    if "05" in want:
        seq_pairs.append((
            "replay-05-3",
            (iso_sim / "05", [py, "run.py", "3", "replay", "--record", "../04/recorded/seed-3.jsonl"],
             iso_sim / "05/out/replay-seed-3"),
            (iso_sim, [py, "run.py", "--robot", "so101", "--task", "stack", "--seed", "3",
                       "--decide", "replay", "--record", str(iso_sim / "04/recorded/seed-3.jsonl"),
                       "--without", "lower", "--out", str(parity_dir / "common-replay-3")],
             parity_dir / "common-replay-3"),
        ))
        seq_pairs.append((
            "replay-05-4",
            (iso_sim / "05", [py, "run.py", "4", "replay"], iso_sim / "05/out/replay-seed-4"),
            (iso_sim, [py, "run.py", "--robot", "so101", "--task", "stack", "--seed", "4",
                       "--decide", "replay", "--record", str(iso_sim / "05/recorded/seed-4.jsonl"),
                       "--without", "lower", "--out", str(parity_dir / "common-replay-4")],
             parity_dir / "common-replay-4"),
        ))

    for label, (cwd_a, cmd_a, out_a), (cwd_b, cmd_b, out_b) in seq_pairs:
        if _run_checked(cmd_a, cwd_a, env, f"{label}:legacy", problems) is None:
            continue
        if _run_checked(cmd_b, cwd_b, env, f"{label}:common", problems) is None:
            continue
        if _extract_calls(out_a / "record.jsonl") != _extract_calls(out_b / "record.jsonl"):
            problems.append(f"parity ({label}): 回放调用序列不一致")


def budget_notes(label, text):
    """仅作提示的 v6 篇幅与体量体检，不产生阻断错误。"""
    notes = []
    no_code = re.sub(r"```.*?```", "", text, flags=re.S)
    no_details = re.sub(r"<details>.*?</details>", "", no_code, flags=re.S)
    total_cjk = len(re.findall(r"[\u4e00-\u9fff]", no_details))
    if total_cjk > 6500:
        notes.append(f"{label}: 全页正文 {total_cjk} 汉字（建议 ≤ 6500）")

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
        print(f"{label}: 已迁至 SO-101 Notebook，请改用 scripts/check_so101.py 核对")
        return
    blocks = re.findall(r"```(\w*)\n(.*?)```", text, flags=re.S)
    if (folder / "reset.py").exists():
        subprocess.run([sys.executable, "reset.py"], cwd=folder, capture_output=True)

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

    for kind, body in blocks:
        if kind == "python":
            for line in lines_of(body):
                if PY_OMIT.fullmatch(line):
                    continue
                if line not in known:
                    problems.append(f"{label}: 页面上的代码在文件里找不到：{line}")

    for name in re.findall(r'src="([^"]+)"', text):
        image = page.parent / name
        if not image.exists():
            problems.append(f"{label}: 图片不存在：{name}")


def _is_path_constant_line(filename, line):
    if filename == "chat.py" and (
        line.startswith("ROOT = Path(__file__)")
        or line.startswith("env = ROOT /")
        or line.startswith("providers = json.loads((ROOT /")
        or line.startswith("密钥写在 experiments 目录下的")
    ):
        return True
    if filename == "skills.py" and line.startswith("LIBRARY = Path(__file__)"):
        return True
    return False


def main():
    parser = argparse.ArgumentParser(description="核对实验页面与代码是否一致。")
    parser.add_argument("folders", nargs="*", help="仅核对指定实验目录（如 05 06）")
    parser.add_argument("--budget", action="store_true", help="输出 v6 篇幅、代码、命令与输出预算提醒（不阻断）")
    args = parser.parse_args()

    problems, warnings = check_media.problems(), []

    with tempfile.TemporaryDirectory(prefix="so101-check-") as tmp_root:
        iso_repo, iso_sim = stage_isolated_experiments(tmp_root)
        for folder in sorted(p for p in SIM_ROOT.glob("[0-9][0-9]") if p.is_dir()):
            if args.folders and folder.name not in args.folders:
                continue
            page = DOCS_SO101 / f"experiment-{folder.name}.md"
            if not page.exists():
                problems.append(f"{folder.name}: 找不到页面 {page.relative_to(REPO)}")
                continue

            earlier = [p for p in SIM_ROOT.glob("[0-9][0-9]") if p.name <= folder.name]
            sources = [p for one in earlier for p in one.glob("*.py")] + [p for name in SHARED for p in (SIM_ROOT / name).rglob("*.py")]
            sources += list(HARNESS_DIR.rglob("*.py")) + list(SIM_ROOT.glob("*.py"))
            known = {line for p in sources for line in lines_of(p.read_text(encoding="utf-8"))}

            check_page(iso_sim / folder.name, page, known, problems)
            if args.budget and not page.read_text(encoding="utf-8").startswith("<!-- 由 experiments/so101/"):
                warnings += budget_notes(folder.name, page.read_text(encoding="utf-8"))

            for brief in folder.glob("*.py"):
                full = HARNESS_DIR / brief.name
                if full.exists():
                    complete = set(lines_of(full.read_text(encoding="utf-8")))
                    for line in lines_of(brief.read_text(encoding="utf-8")):
                        grown = line.endswith("):") and any(other.startswith(line[:-2] + ",") for other in complete)
                        if line not in complete and not grown and not _is_path_constant_line(brief.name, line):
                            problems.append(f"{folder.name}/{brief.name}: 这一行不在完整版里：{line}")

        check_common_parity(iso_repo, iso_sim, args.folders, problems)

    if warnings:
        print("预算提醒（仅作参考）：\n  " + "\n  ".join(warnings))
    print("\n".join(problems) if problems else "页面和代码一致")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
