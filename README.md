<div align="center">
  <img src="docs/public/banner.webp" width="100%" alt="机器人智能体：原理、仿真与实战" />
</div>

<h1 align="center">机器人智能体</h1>
<p align="center"><b>原理、仿真与实战</b></p>

<p align="center">
  <a href="https://datawhalechina.github.io/agentic-robotics/"><img alt="在线阅读" src="https://img.shields.io/badge/%E5%9C%A8%E7%BA%BF%E9%98%85%E8%AF%BB-datawhalechina-blue" /></a>
  <a href="team-learning/README.md"><img alt="组队学习" src="https://img.shields.io/badge/%E7%BB%84%E9%98%9F%E5%AD%A6%E4%B9%A0-Notebook-green" /></a>
  <a href="http://creativecommons.org/licenses/by-nc-sa/4.0/"><img alt="许可协议" src="https://img.shields.io/badge/license-CC%20BY--NC--SA%204.0-lightgrey" /></a>
  <img alt="状态" src="https://img.shields.io/badge/status-Alpha-orange" />
</p>

<h3 align="center">🤝 合作支持</h3>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo/logo_amd_wht.svg" />
    <source media="(prefers-color-scheme: light)" srcset="assets/logo/logo_amd.svg" />
    <img src="assets/logo/logo_amd.svg" width="220" alt="AMD University Program" />
  </picture>
</p>

> [!CAUTION]
> Alpha 内测版：理论部分 13 章已完成，仿真部分已发布实验 1–7，其余实验与真机实战仍在建设中。内容难免疏漏，欢迎提 Issue 反馈。

## 项目介绍

由大模型（large language model）驱动的智能体（agent）已经能够读写文件、调用工具以及编写和修改代码。但这类软件智能体依赖的一些前提，在物理世界的机器人上不再成立：工具返回成功，不代表物体已经放到位；大模型推理期间，周围环境仍在变化；机器人一旦执行动作，往往无法撤销。因此，要让大模型可靠地指挥物理机器人，单靠模型本身远远不够，关键在于大模型与机器人本体之间的 Harness。Harness 负责获取观测、约束调用、编排流程、监控恢复与管理记忆，既把大模型的能力落到具体动作上，也将机器人的行为限制在安全范围内。

本教程围绕这些工程问题展开，系统介绍大模型怎样通过 Harness 与工具指挥机器人完成任务、任务未达预期时怎样改进系统，以及怎样验证一次改进是否真正有效。全书由此展开两条主线：

> 智能体即是机器人，智能体改进机器人。
>
> Agent is robot. Agent improves robot.

前者聚焦任务执行：大模型、机器人本体与 Harness 共同构成机器人智能体（agentic robot），通过观察、决定、行动与检查的循环完成指定任务。后者着眼任务之外的系统演化：即使大模型保持不变，改进 Harness 与技能（skill）也往往能显著提升任务成功率，且改动无需重新训练即可生效。当代码与技能触及上限时，系统再进入改权重阶段，由智能体参与策略（policy）训练、数据整理与仿真场景搭建。此外，无论单次执行还是系统改进，结果都必须经过独立评估（evaluation），而非由执行方自行判定。

当“执行任务”与“改进系统”合入同一系统后，智能体便能自主执行、定位失败、提出改动并发起验证。如果连改进方法本身也能由智能体自主迭代、且经验证确实更有效，才构成严格意义上的递归自我改进（recursive self-improvement，RSI）。为了避免把普通迭代误当成递归改进，本教程明确区分单次改进、持续改进与递归改进，说明各自所需的验证证据，并界定哪些决策必须由人工把关。

在技术选型上，全书聚焦通用的系统设计方法，不绑定特定厂商的模型、框架或机器人。

## 你将学到什么

理论部分围绕机器人智能体 Harness 的搭建与演化展开，并配以[随章仿真实验](docs/simulation/index.md)，帮助读者在无需显卡的动力学仿真环境中逐章从零写出完整系统：

- **能力接口与门控**：将机器人能力封装为大模型可调用的工具，并在每次调用前用代码门控检查合法性（第 2 章）。
- **编排、监控与恢复**：组织多步任务流程，核查每步执行效果，并在失败后尝试恢复或及时停止（第 3、4 章）。
- **记忆与分层协作**：管理环境状态、历史与经验的时效，协调慢速决策层与高频策略、控制层的配合（第 5、6 章）。
- **技能库与持续演化**：将有效做法沉淀为带适用范围的技能，依据执行记录修订技能与 Harness 并做回归验证（第 7、8 章）。
- **独立评估与验证**：制定独立的成功判据，将执行与评分分离，客观对比不同版本的表现（第 9 章）。
- **改权重（训练、数据与场景）**：让智能体参与策略训练、数据采集与仿真场景搭建，并明确哪些边界须由人工预先设定（第 10–12 章）。
- **打通改进闭环**：连接执行与改进流程，区分单次改进、持续改进与递归自我改进（RSI），明确人机各自职责（第 13 章）。

## 适合谁读

- 从事大模型应用或智能体开发的工程师与学生，希望了解将智能体引入机器人系统需要补齐哪些能力。
- 从事机器人开发的工程师与学生，希望在现有系统中接入大模型。

阅读本教程只需具备 Python 基础并了解大模型工具调用，不要求事先掌握机器人学或强化学习知识。所需背景知识会在正文随用随讲，例如第 2 章介绍单位与坐标系，第 10 章讲解策略训练的基本流程。

## 在线阅读

https://datawhalechina.github.io/agentic-robotics/

## 内容导航

| 章节 | 关键内容 | 状态 |
| ---- | ---- | ---- |
| **导论** | | |
| [第 1 章 导论](docs/theory/chapter-01.md) | 机器人智能体定义、Harness、从执行到改进 | 已完成 |
| **第一部分 搭建 Harness** | | |
| [第 2 章 能力接口与门控](docs/theory/chapter-02.md) | 原子能力与工具、调用契约、入口门控、能力适配 | 已完成 |
| [第 3 章 编排](docs/theory/chapter-03.md) | 任务与步骤、代码编排与大模型编排、控制权交接 | 已完成 |
| [第 4 章 监控与恢复](docs/theory/chapter-04.md) | 受理、执行与效果；超时与未知结果；恢复与放弃 | 已完成 |
| [第 5 章 记忆](docs/theory/chapter-05.md) | 历史、状态与经验；来源与时效；更新与检索 | 已完成 |
| [第 6 章 分层系统](docs/theory/chapter-06.md) | 决策层、策略层与控制层；时间尺度；策略作为工具 | 已完成 |
| **第二部分 改技能** | | |
| [第 7 章 技能与技能库](docs/theory/chapter-07.md) | 文本技能与可执行技能、技能包、适用范围、入库与复用 | 已完成 |
| [第 8 章 技能与 Harness 的演化](docs/theory/chapter-08.md) | 从失败记录提出修订、候选版本、回归与留出评估、保留与回滚 | 已完成 |
| **第三部分 改权重** | | |
| [第 9 章 评估与验证](docs/theory/chapter-09.md) | 成功判据、执行与评分分离、假成功与评分漏洞、结果比较 | 已完成 |
| [第 10 章 智能体驱动的机器人策略训练](docs/theory/chapter-10.md) | 模仿学习与强化学习、智能体承担的工作、固定预算循环、大模型微调 | 已完成 |
| [第 11 章 智能体采集与整理机器人数据](docs/theory/chapter-11.md) | 数据来源、采集循环、标注与质量检查、数据版本 | 已完成 |
| [第 12 章 智能体搭建仿真场景与任务](docs/theory/chapter-12.md) | 场景与资产、任务配置、生成方式、可用性检查 | 已完成 |
| **收尾 闭环与证据** | | |
| [第 13 章 闭环：递归自我改进与证据](docs/theory/chapter-13.md) | 选择改进对象、改进记录、人机分工、递归自我改进（RSI）的含义与边界 | 已完成 |
| **动手部分** | | |
| [仿真实验](docs/simulation/index.md) | 在仿真环境中从零搭建 Harness（已发布实验 1–7） | 进行中 |
| [组队学习](team-learning/README.md) | 按任务组织的 Jupyter Notebook 动手路线（已发布 [SO-101 仿真路线](team-learning/01-harness-so101/README.md)） | 进行中 |
| 真机实战 | 在真机上完成任务并持续改进 | 建设中 |

各章核心问题与小节提纲详见[理论目录](docs/theory/index.md)。

## 如何学习

建议按顺序阅读全部 13 章：第 1 章建立整体框架，第 2 至 6 章从零搭建执行任务的 Harness，第 7、8 章沉淀并持续修订技能，第 9 至 12 章展开评估、训练、数据与仿真场景，第 13 章将执行与改进连成闭环。前几章可以结合对应的[随章仿真实验](docs/simulation/index.md)同步动手验证。如果希望在 Jupyter Notebook 里按任务逐格动手，也可以从[组队学习路线](team-learning/README.md)开始。若跳读后续章节，也可通过文内链接随时回查前置小节。

正文编排上，每章开头都会点明本章要解决的核心问题，章末附带小结与参考文献。此外，文中的示例数字大多仅作示意；凡经实际运行测得的数据均会特别注明，并附带对应脚本路径。

## 参与贡献

- 发现问题时，可以提 Issue 反馈。如果没有人回复，可以联系[保姆团队](https://github.com/datawhalechina/DOPMC/blob/main/OP.md)的同学跟进。
- 想参与贡献时，可以提 Pull Request。如果没有人回复，可以联系[保姆团队](https://github.com/datawhalechina/DOPMC/blob/main/OP.md)的同学跟进。
- 对 Datawhale 感兴趣、想发起新项目的读者，可以参考 [Datawhale 开源项目指南](https://github.com/datawhalechina/DOPMC/blob/main/GUIDE.md)。

## 贡献者名单

| 姓名 | 职责 |
| :---- | :---- |
| 罗如意 | |
| 康博 | |
| 周鸿章 | |

## 引用

如果这份教程对你的研究或者工作有帮助，欢迎引用：

```bibtex
@misc{agentic_robotics2026,
  title  = {机器人智能体：原理、仿真与实战},
  author = {罗如意 and 康博 and 周鸿章},
  year   = {2026},
  url    = {https://github.com/datawhalechina/agentic-robotics},
  note   = {GitHub repository}
}
```

## 关注我们

<div align=center>
<p>扫描下方二维码关注公众号：Datawhale</p>
<img src="https://raw.githubusercontent.com/datawhalechina/pumpkin-book/master/res/qrcode.jpeg" width = "180" height = "180">
</div>

## LICENSE

<a rel="license" href="http://creativecommons.org/licenses/by-nc-sa/4.0/"><img alt="知识共享许可协议" style="border-width:0" src="https://img.shields.io/badge/license-CC%20BY--NC--SA%204.0-lightgrey" /></a><br />本作品采用<a rel="license" href="http://creativecommons.org/licenses/by-nc-sa/4.0/">知识共享署名-非商业性使用-相同方式共享 4.0 国际许可协议</a>进行许可。
