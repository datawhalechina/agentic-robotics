# 组队学习（Team Learning）

这里收录了 Datawhale《机器人智能体》的组队学习资料，也适合自学。每个专题都配有一组 Jupyter Notebook，你可以边读边运行代码，试着修改程序，观察机器人的动作有什么变化。

## 学习路线

### [SO-101 仿真：Harness 设计与分层系统](./01-harness-so101/README.md)

你会先让机械臂在桌上叠积木，再让它抓取传送带上的积木。在完成这 6 个任务的过程中，你会逐步搭建连接大模型与机器人的 Harness。最后，你可以逐个关闭 Harness 中的模块，每次只关一个，再运行相应的实验，看看原来的问题是否会重现。

这组任务对应[在线教程](https://datawhalechina.github.io/agentic-robotics/)的前 6 章和实验 1–6，建议用 15 天完成，每天约 1 小时。完成后，还可继续学习[第 7 章](https://datawhalechina.github.io/agentic-robotics/theory/chapter-07.html)和[实验 7](https://datawhalechina.github.io/agentic-robotics/simulation/so101/experiment-07.html)（技能与技能库）。

所有实验都在仿真环境中完成，无需准备真机。你可以在 AMD Learning Cloud（AUPCloud）或自己的电脑上运行 Notebook，复用本仓库 [harness](../harness/) 和 [experiments/so101/sim](../experiments/so101/sim/) 中的核心模块与仿真代码。仓库里的 [experiments/so101](../experiments/so101/) 另提供新版随章交互教程（含实验 7），组队学习按本目录的 6 个任务打卡即可，不必重复跑两遍。

**是否接入大模型 API 由你决定。** 前两个任务不调用大模型。从任务 3 开始，你可以重放仓库提供的大模型调用记录，也可以配置 API 密钥，实时调用大模型。即使没有密钥，也能完成全部 6 个任务和打卡要求。
