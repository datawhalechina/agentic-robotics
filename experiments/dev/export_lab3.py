"""Export the saved lesson 3 notebook without executing code or importing Jupyter."""
import argparse
import base64
import json
import os
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
BOOK = ROOT / "experiments/r17a-03.ipynb"
PAGE = ROOT / "docs/simulation/unitree-r17a/experiment-03.md"
REFERENCE = ROOT / "docs/planning/simulation/unitree-r17a/experiment-03/main.txt"
MEDIA = {".png": "image/png", ".gif": "image/gif", ".svg": "image/svg+xml", ".mp4": "video/mp4"}


def fence(kind, text):
    # Only insert the newline required by a closing fence. Keep blank lines and spaces.
    longest = max(map(len, re.findall(r"`+", text)), default=0)
    ticks = "`" * max(3, longest + 1)
    newline = "" if text.endswith("\n") else "\n"
    return f"{ticks}{kind}\n{text}{newline}{ticks}"


def local_link(match):
    path = (BOOK.parent / match[1]).resolve()
    if not path.is_relative_to(ROOT / "docs") or not path.is_file():
        raise ValueError(f"找不到教程链接 {match[1]}")
    rel = Path(os.path.relpath(path, PAGE.parent)).as_posix()
    if rel.startswith("figs/"):
        rel = "./" + rel
    return "](" + rel + ")"


def convert_details(text):
    pattern = re.compile(r"<details>\s*<summary>(.*?)</summary>\s*\n(.*?)\n\s*</details>", flags=re.S)
    return pattern.sub(lambda m: f"::: details {m[1].strip()}\n{m[2].strip()}\n:::", text)


def render(book):
    blocks = ["<!-- 由 experiments/r17a-03.ipynb 生成。请修改 Notebook 并重新运行 experiments/dev/export_lab3.py。 -->"]
    assets, transcript = {}, []
    for index, cell in enumerate(book["cells"], 1):
        source = "".join(cell["source"])
        if cell["cell_type"] == "markdown":
            blocks.append(convert_details(re.sub(r"\]\((\.\./docs/[^)]+)\)", local_link, source)))
            continue
        if cell["cell_type"] != "code" or cell.get("execution_count") is None:
            raise ValueError(f"第 {index} 个单元格缺少运行结果，请运行全部单元格并保存")
        blocks.append(fence("python", source))
        pending = []
        alt = cell["metadata"].get("r17a_alt")
        for output in cell["outputs"]:
            if output["output_type"] == "stream" and output["name"] == "stdout":
                text = "".join(output["text"])
                pending.append(text)
                transcript.append(text)
                continue
            if pending:
                blocks.append(fence("text", "".join(pending)))
                pending.clear()
            name = output.get("metadata", {}).get("r17a", {}).get("file", "")
            if not alt or not re.fullmatch(r"[a-z0-9_-]+\.(?:png|gif|svg|mp4)", name):
                raise ValueError(f"第 {index} 个单元格有异常输出，或图片缺少名称和替代文字")
            path = Path("figs/experiment-03") / name
            mime = MEDIA[path.suffix]
            if mime == "video/mp4":
                html_text = "".join(output["data"].get("text/html", ""))
                match = re.search(r"data:video/mp4;base64,([A-Za-z0-9+/=\s]+)", html_text)
                if path in assets or not match:
                    raise ValueError(f"视频重复或为空 {name}")
                assets[path] = base64.b64decode("".join(match[1].split()), validate=True)
                blocks.append(
                    '<div style="width:min(100%,480px,54vh);margin:0 auto;container-type:inline-size">\n'
                    '<video controls playsinline preload="metadata" width="768" height="752" '
                    'style="display:block;width:100%;height:auto;height:calc(100cqw * 47 / 48 + 54px);'
                    'object-fit:contain;object-position:center top;background:#202529;border-radius:8px" '
                    f'src="./{path.as_posix()}" aria-label="{alt}">如果无法播放回放，请对照动作记录。</video>\n'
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
            raise ValueError(f"第 {index} 个单元格缺少图片输出")
    return "\n\n".join(blocks) + "\n", assets, "".join(transcript)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="只核对页面、图片和终端输出")
    args = parser.parse_args()
    page, assets, transcript = render(json.loads(BOOK.read_bytes()))
    files = {PAGE: page.encode(), **{PAGE.parent / path: data for path, data in assets.items()}}
    if args.check:
        if REFERENCE.is_file():
            files[REFERENCE] = transcript.encode()
        stale = [str(p.relative_to(ROOT)) for p, data in files.items() if not p.is_file() or p.read_bytes() != data]
        if stale:
            parser.error("与 Notebook 不一致的文件 " + "、".join(stale))
    else:
        for path, data in files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    print("已核对" if args.check else "已导出", PAGE.relative_to(ROOT), f"及 {len(assets)} 幅图")


if __name__ == "__main__":
    main()
