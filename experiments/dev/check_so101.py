"""独立核对 SO-101 新版 Notebook 实验体系（不与旧版 dev/check.py 耦合）。

用法：
  python experiments/dev/check_so101.py                       # 自动校验全部已建成的 0N.ipynb
  python experiments/dev/check_so101.py 1                     # 仅校验实验 1
  python experiments/dev/check_so101.py 1 --out-dir <草稿目录> # 校验草稿导出目录

检查四项：
1. export_so101.py N --check：Notebook、导出 Markdown 与 figs/so101/0N/ 逐字节一致。
2. 单元测试：experiments/dev/test_export_so101.py 与各章 experiments/so101/test_labN.py。
3. 媒体体积：check_media.py 校验全部教程图片/视频不超过 1 MB。
4. 旧图完好：docs/simulation/figs/experiment-01..07/ 原有 54 张旧图完整未删（若存在基线清单则一并验 SHA-256）。
"""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

DEV_DIR = Path(__file__).resolve().parent
EXPERIMENTS = DEV_DIR.parent
REPO = EXPERIMENTS.parent
SO101_DIR = EXPERIMENTS / "so101"
DOCS_SIM = REPO / "docs/simulation"
PROTECTED_MANIFEST = DEV_DIR / "baseline/so101/protected_figs.json"

if str(DEV_DIR) not in sys.path:
    sys.path.insert(0, str(DEV_DIR))

import check_media


def discover_labs():
    return sorted(
        int(p.stem)
        for p in SO101_DIR.glob("0[1-7].ipynb")
        if p.is_file()
    )


def _run(cmd, label, problems):
    done = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True)
    if done.returncode != 0:
        detail = (done.stderr or done.stdout).strip()
        problems.append(f"{label} 失败（exit={done.returncode}）：\n{detail[-1200:]}")
        return False
    return True


def check_legacy_figs(problems):
    figs_root = DOCS_SIM / "figs"
    total = 0
    for i in range(1, 8):
        folder = figs_root / f"experiment-0{i}"
        if not folder.is_dir():
            problems.append(f"legacy_figs: 缺少旧图目录 {folder.relative_to(REPO)}")
            continue
        total += sum(1 for p in folder.rglob("*") if p.is_file() and not p.name.startswith("."))
    if total < 54:
        problems.append(f"legacy_figs: 原有旧图数量不足（当前 {total}，应至少 54 张）")

    if PROTECTED_MANIFEST.is_file():
        manifest = json.loads(PROTECTED_MANIFEST.read_text(encoding="utf-8"))
        for rel, meta in manifest.get("protected_figs", {}).items():
            fig = REPO / rel
            if not fig.is_file():
                problems.append(f"legacy_figs: 缺少受保护旧图 {rel}")
                continue
            if hashlib.sha256(fig.read_bytes()).hexdigest() != meta["sha256"]:
                problems.append(f"legacy_figs: 受保护旧图被修改 {rel}")


def main():
    parser = argparse.ArgumentParser(description="独立核对 SO-101 Notebook 实验导出、测试与媒体。")
    parser.add_argument("labs", nargs="*", type=int, choices=range(1, 8), help="仅核对指定实验编号（如 1 2）")
    parser.add_argument("--out-dir", help="核对草稿导出目录，而非正式 docs/simulation/experiment-0N.md")
    parser.add_argument("--skip-tests", action="store_true", help="跳过较慢的仿真单测，仅跑导出与静态检查")
    args = parser.parse_args()

    targets = args.labs or discover_labs()
    if not targets:
        print("未在 experiments/so101/ 中发现任何 0N.ipynb。")
        sys.exit(1)

    py = sys.executable  # 保留虚拟环境软链，绝不 .resolve()
    problems = list(check_media.problems())
    check_legacy_figs(problems)

    # 1. 导出一致性核对（export_so101.py --check）
    for lab_id in targets:
        cmd = [py, str(DEV_DIR / "export_so101.py"), str(lab_id), "--check"]
        if args.out_dir:
            cmd += ["--out-dir", args.out_dir]
        _run(cmd, f"export_so101({lab_id})", problems)

    # 2. 导出器与各章自动化单测
    _run([py, "-m", "unittest", str(DEV_DIR / "test_export_so101.py")], "test_export_so101", problems)
    if not args.skip_tests:
        for lab_id in targets:
            test_file = SO101_DIR / f"test_lab{lab_id}.py"
            if not test_file.is_file():
                problems.append(f"test_lab{lab_id}: 缺少单测文件 {test_file.relative_to(REPO)}")
                continue
            _run([py, "-m", "unittest", str(test_file)], f"test_lab{lab_id}", problems)

    if problems:
        print("\n".join(problems))
        sys.exit(1)
    mode = f"草稿目录 {args.out_dir}" if args.out_dir else "正式路径 docs/simulation/"
    print(f"SO-101 Notebook 核对通过（实验 {targets}，{mode}）")


if __name__ == "__main__":
    main()
