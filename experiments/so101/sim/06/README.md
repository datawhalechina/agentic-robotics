# 实验 6 的代码

页面：[实验 6　分层系统](../../../../docs/simulation/so101/experiment-06.md)。

这个目录里只有下层和循环的代码，以及运行和统计用的脚本。这个实验新增的其余代码在上一级目录：`robots/so101/lower.py`、`tasks/belt.py`、`tasks/stack_flow.py`、`grader/belt.py`、`run.py` 和 `tools/check_robot.py`。`recorded/` 里是一份由大模型编排的执行记录，在传送带的布局 3 上录下，页面的第四步按它重放，不发请求。要让大模型实际做决定时，按[实验 3 的说明](../03/README.md)准备密钥，再运行 `python run.py 3 model --task belt --latency 1`。
