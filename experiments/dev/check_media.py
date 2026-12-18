"""检查教程图片、音视频和首页演示。提交前用 --staged 核对 Git 暂存区。"""
import argparse
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]
FOLDERS = ("docs/simulation", "docs/theory", "docs/public/demos",
           "assets/simulation", "assets/theory", "assets/diagrams")
MEDIA = set(".png .apng .jpg .jpeg .gif .svg .webp .avif .bmp .tiff .tif .mp4 .m4v .mov "
            ".webm .avi .mkv .ogv .mp3 .wav .m4a .ogg .opus .flac .aac".split())
LIMIT = 1_000_000


def media_sizes(staged):
    if staged:
        # A compressed working copy may still have the original staged for commit.
        entries = subprocess.check_output(
            ["git", "ls-files", "-z", "--format=%(objectsize) %(path)", "--", *FOLDERS],
            cwd=ROOT,
        )
        for entry in entries.split(b"\0"):
            if entry:
                size, name = entry.split(b" ", 1)
                path = Path(os.fsdecode(name))
                if path.suffix.lower() in MEDIA:
                    yield path, int(size)
    else:
        for folder in FOLDERS:
            for path in (ROOT / folder).rglob("*"):
                if path.suffix.lower() in MEDIA and path.is_file():
                    yield path.relative_to(ROOT), path.stat().st_size


def problems(staged=False):
    return [f"{path} 有 {size:,} 字节，超过 1 MB 上限，请先压缩到 {LIMIT:,} 字节以内。"
            for path, size in media_sizes(staged) if size > LIMIT]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--staged", action="store_true", help="只检查暂存区中的版本")
    errors = problems(parser.parse_args().staged)
    if errors:
        raise SystemExit("\n".join(errors))
