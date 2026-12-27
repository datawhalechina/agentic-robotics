"""实验 7：把技能库恢复到还没有验证记录的状态，并删掉 copy/。要从头重做这一页时运行：python reset.py"""
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
for records in (HERE.parent / "skills").glob("*/records"):
    shutil.rmtree(records)
shutil.rmtree(HERE / "copy", ignore_errors=True)
print("技能库里的验证记录和 copy/ 都删掉了")
