# 实验 7 的代码

页面：[实验 7　技能](../../../../docs/simulation/so101/experiment-07.md)。

这个目录里只有技能文件的代码，以及运行、统计和演示用的脚本。这个实验新增的其余代码在上一级目录（`skills/`、`tasks/heights.py`、`tasks/place_flow.py`、`grader/heights.py` 和 `tools/check_skill.py`）以及仓库根目录的 `harness/skills.py`。`recorded/` 里是三份由大模型编排的执行记录，在不同高度的任务的种子 8、10 和 15 上录下，页面的第四步按它们重放，不发请求。要让大模型实际做决定时，按[实验 3 的说明](../03/README.md)准备密钥，再运行 `python run.py 8 --decide model --skills --trial`。页面的第三步会在 `skills/` 下各个技能包的 `records/` 里写验证记录，在这个目录下建立 `copy/`，两处都不进入仓库，运行 `python reset.py` 可以删掉它们。
