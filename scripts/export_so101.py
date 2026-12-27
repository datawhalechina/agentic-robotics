"""Export saved SO-101 notebooks (labs 1–7) to Markdown without executing code.

默认支持两种目标模式：
- 正式模式（默认）：导出至 docs/simulation/so101/experiment-0N.md，媒体写入 docs/simulation/so101/figs/experiment-0N/。
- 草稿模式（--out-dir <目录>）：开发与审阅期将 Markdown 和媒体导出至指定目录。
"""
import argparse
import base64
import json
import os
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
EXPERIMENTS_DIR = ROOT / "experiments"
HARNESS_DIR = ROOT / "harness"
MEDIA = {".png": "image/png", ".gif": "image/gif", ".svg": "image/svg+xml", ".mp4": "video/mp4"}

LABS = {
    n: dict(
        book=ROOT / f"experiments/so101/0{n}.ipynb",
        page=ROOT / f"docs/simulation/so101/experiment-0{n}.md",
        figs_rel=Path(f"figs/experiment-0{n}"),
        header=f"<!-- 由 experiments/so101/0{n}.ipynb 生成。请修改 Notebook 并重新运行 scripts/export_so101.py {n}。 -->",
        reference=ROOT / f"docs/planning/simulation/so101/experiment-0{n}/main.txt",
    )
    for n in range(1, 8)
}


def fence(kind, text):
    longest = max(map(len, re.findall(r"`+", text)), default=0)
    ticks = "`" * max(3, longest + 1)
    newline = "" if text.endswith("\n") else "\n"
    return f"{ticks}{kind}\n{text}{newline}{ticks}"


def _vitepress_repo_url(root=ROOT):
    cfg = Path(root) / "docs/.vitepress/config.mts"
    if not cfg.is_file():
        return None
    m = re.search(r"const\s+repoUrl\s*=\s*['\"]([^'\"]+)['\"]", cfg.read_text(encoding="utf-8"))
    return m.group(1).rstrip("/") if m else None


def rewrite_links(text, book, page, repo_url=None):
    page_dir = page.parent.resolve()
    in_docs_page = page_dir.is_relative_to(DOCS.resolve())
    if repo_url is None and in_docs_page:
        repo_url = _vitepress_repo_url(ROOT)

    def resolve_rel(raw_target):
        base_target, sep, frag = raw_target.partition("#")
        path = (book.parent / base_target).resolve()
        known_lab_page = any(
            path == cfg["page"].resolve() and cfg["book"].is_file()
            for cfg in LABS.values()
        )
        in_docs = path.is_relative_to(DOCS.resolve()) and (path.is_file() or known_lab_page)
        in_code = (
            (path.is_relative_to(EXPERIMENTS_DIR.resolve()) or path.is_relative_to(HARNESS_DIR.resolve()))
            and path.exists()
        )
        if not (in_docs or in_code):
            raise ValueError(f"找不到教程链接 {raw_target}")
        if in_code and repo_url and in_docs_page:
            kind = "tree" if path.is_dir() else "blob"
            rel_repo = path.relative_to(ROOT.resolve()).as_posix()
            return f"{repo_url}/{kind}/main/{rel_repo}" + (sep + frag if sep else "")
        rel = Path(os.path.relpath(path, page_dir)).as_posix()
        if rel.startswith("figs/"):
            rel = "./" + rel
        return rel + (sep + frag if sep else "")

    text = re.sub(
        r"\]\((\.\.(?:/\.\.)*/(?:docs|experiments|harness)/[^)]+)\)",
        lambda m: f"]({resolve_rel(m[1])})",
        text,
    )
    text = re.sub(r'src="(\.\.(?:/\.\.)*/docs/[^"]+)"', lambda m: f'src="{resolve_rel(m[1])}"', text)
    return text


def convert_details(text):
    pattern = re.compile(r"<details>\s*<summary>(.*?)</summary>\s*\n(.*?)\n\s*</details>", flags=re.S)
    return pattern.sub(lambda m: f"::: details {m[1].strip()}\n{m[2].strip()}\n:::", text)


def _target_paths(lab_id, out_dir=None):
    cfg = LABS[lab_id]
    if out_dir is None:
        return cfg["page"], cfg["figs_rel"], cfg["reference"]
    base = Path(out_dir)
    if not base.is_absolute():
        base = (ROOT / base).resolve()
    return base / f"experiment-0{lab_id}.md", cfg["figs_rel"], base / f"experiment-0{lab_id}-main.txt"


def render_lab(lab_id, book, page_path=None, repo_url=None):
    cfg = LABS[lab_id]
    target_page = Path(page_path) if page_path is not None else cfg["page"]
    blocks = [cfg["header"]]
    assets, transcript = {}, []
    for index, cell in enumerate(book["cells"], 1):
        source = "".join(cell["source"])
        if cell["cell_type"] == "markdown":
            blocks.append(convert_details(rewrite_links(source, cfg["book"], target_page, repo_url=repo_url)))
            continue
        if cell["cell_type"] != "code" or cell.get("execution_count") is None:
            raise ValueError(f"实验 {lab_id} 第 {index} 个单元格缺少运行结果，请运行全部单元格并保存")
        blocks.append(fence("python", source))
        pending = []
        alt = cell["metadata"].get("so101_alt")
        for output in cell["outputs"]:
            if output["output_type"] == "stream" and output["name"] == "stdout":
                text = "".join(output["text"])
                pending.append(text)
                transcript.append(text)
                continue
            if pending:
                blocks.append(fence("text", "".join(pending)))
                pending.clear()
            name = output.get("metadata", {}).get("so101", {}).get("file", "")
            if not alt or not re.fullmatch(r"[a-z0-9_-]+\.(?:png|gif|svg|mp4)", name):
                raise ValueError(f"实验 {lab_id} 第 {index} 个单元格有异常输出，或图片缺少名称和替代文字")
            path = cfg["figs_rel"] / name
            mime = MEDIA[path.suffix]
            if mime == "video/mp4":
                html_text = "".join(output["data"].get("text/html", ""))
                match = re.search(r"data:video/mp4;base64,([A-Za-z0-9+/=\s]+)", html_text)
                if path in assets or not match:
                    raise ValueError(f"视频重复或为空 {name}")
                assets[path] = base64.b64decode("".join(match[1].split()), validate=True)
                blocks.append(
                    '<div style="width:min(100%,760px);margin:0 auto">\n'
                    '<video controls playsinline preload="metadata" '
                    'style="display:block;width:100%;height:auto;background:#202529;border-radius:8px" '
                    f'src="./{path.as_posix()}" aria-label="{alt}">如果无法播放视频，请查看上方执行记录。</video>\n'
                    "</div>"
                )
            else:
                payload = "".join(output["data"][mime])
                if path in assets or not payload:
                    raise ValueError(f"图片重复或为空 {name}")
                assets[path] = (payload.encode() if mime == "image/svg+xml"
                                else base64.b64decode("".join(payload.split()), validate=True))
                blocks.append(f"![{alt}](./{path.as_posix()})")
            alt = None
        if pending:
            blocks.append(fence("text", "".join(pending)))
        if alt:
            raise ValueError(f"实验 {lab_id} 第 {index} 个单元格缺少图片输出")
    return "\n\n".join(blocks) + "\n", assets, "".join(transcript)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labs", nargs="*", type=int, choices=sorted(LABS), help="实验编号（默认 1–7）")
    parser.add_argument("--check", action="store_true", help="只核对页面、图片和 main.txt 输出参考（全部 7 章严格必查）")
    parser.add_argument("--out-dir", help="导出或核对至草稿目录，不触碰正式 docs/simulation/so101/experiment-0N.md")
    parser.add_argument("--write-reference", action="store_true", help="导出时同步写入 main.txt 参考文件")
    args = parser.parse_args()
    targets = args.labs or sorted(LABS)
    for lab_id in targets:
        cfg = LABS[lab_id]
        if not cfg["book"].is_file():
            parser.error(f"找不到 Notebook：{cfg['book'].relative_to(ROOT)}")
        target_page, _figs_rel, target_ref = _target_paths(lab_id, args.out_dir)
        page, assets, transcript = render_lab(lab_id, json.loads(cfg["book"].read_bytes()), page_path=target_page)
        files = {target_page: page.encode(), **{target_page.parent / path: data for path, data in assets.items()}}
        if args.check:
            require_ref = bool(args.out_dir) or (ROOT / "docs/planning").is_dir()
            if require_ref:
                if not target_ref.is_file():
                    parser.error(f"缺少输出参考文件（SO-101 全部章节必须核对）：{target_ref}")
                files[target_ref] = transcript.encode()
            elif target_ref.is_file():
                files[target_ref] = transcript.encode()
            stale = [str(p) for p, data in files.items() if not p.is_file() or p.read_bytes() != data]
            if stale:
                parser.error("与 Notebook 不一致的文件：" + "、".join(stale))
        else:
            if args.write_reference:
                files[target_ref] = transcript.encode()
            for path, data in files.items():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
        extra = f" 及 {len(assets)} 幅图" if assets else ""
        try:
            display_path = str(target_page.relative_to(ROOT))
        except ValueError:
            display_path = str(target_page)
        print(("已核对 " if args.check else "已导出 ") + display_path + extra)


if __name__ == "__main__":
    main()
