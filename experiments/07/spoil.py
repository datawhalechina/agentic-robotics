"""实验 7 第三步用：把技能包 place-block 复制一份到 copy/，在副本上改一处，用来看入库检查怎样反应。技能库里的那一份不动。

用法：python spoil.py requires       清单的 requires 里加上这台机械臂没有的工具 get_image
      python spoil.py description    删掉说明文件里的描述
      python spoil.py word           连同验证记录一起复制，把说明文件的正文改一个字，版本号不改
      python spoil.py plain          只复制，不改动，练习里自己修改副本时使用
"""
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
source, copy = HERE.parent / "skills" / "place-block", HERE / "copy" / "place-block"
change = sys.argv[1]
shutil.rmtree(copy, ignore_errors=True)
shutil.copytree(source, copy, ignore=shutil.ignore_patterns("__pycache__") if change == "word" else shutil.ignore_patterns("__pycache__", "records"))
page = copy / "SKILL.md"
if change == "requires":
    manifest = json.loads((copy / "manifest.json").read_text(encoding="utf-8"))
    manifest["requires"].append("get_image")
    (copy / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print("copy/place-block：清单的 requires 里加上了 get_image")
elif change == "description":
    lines = [line for line in page.read_text(encoding="utf-8").splitlines() if not line.startswith("description: ")]
    page.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("copy/place-block：说明文件里的描述删掉了")
elif change == "word":
    page.write_text(page.read_text(encoding="utf-8").replace("依次把夹爪", "逐次把夹爪", 1), encoding="utf-8")
    print("copy/place-block：说明文件的正文改了一个字，版本号没有改")
else:
    print("copy/place-block：技能包的副本，没有改动")
