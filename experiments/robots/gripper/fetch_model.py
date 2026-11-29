"""下载机械臂的模型文件，并核对每个文件的校验值。

模型来自 mujoco_menagerie（Apache-2.0），版本和文件清单写在同一目录的 model-source.json 里。
"""
import hashlib
import json
from pathlib import Path
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent


def blob_sha(data):
    return hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()


def main():
    manifest = json.loads((HERE / "model-source.json").read_text())
    revision = manifest["revision"]
    for name, expected in manifest["files"].items():
        target = HERE.parents[1] / "models" / name
        if target.is_file() and blob_sha(target.read_bytes()) == expected:
            continue
        url = f"{manifest['repository'].replace('github.com', 'raw.githubusercontent.com')}/{revision}/{name}"
        with urlopen(url, timeout=60) as response:
            data = response.read()
        if blob_sha(data) != expected:
            raise RuntimeError(f"校验值不符：{name}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    print(f"模型文件已就绪，共 {len(manifest['files'])} 个")


if __name__ == "__main__":
    main()
