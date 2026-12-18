<div align="center">
  <img src="docs/public/banner.webp" width="100%" alt="机器人智能体：原理、仿真与实战" />
</div>

<h1 align="center">机器人智能体</h1>
<p align="center"><b>原理、仿真与实战</b></p>

<p align="center">
  <strong>中文</strong> | <a href="./README_EN.md">English</a>
</p>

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
> Alpha 内测版。理论部分 13 章已完成，已发布 SO-101 实验 1–7 和 [R1-7A 实验 1–2](docs/simulation/unitree-r17a/index.md)。其余实验和真机实战仍在编写中。内容难免有疏漏，欢迎提交 Issue。

## 项目介绍

“把红色积木叠到绿色积木上。”

大模型能理解这条指令。可即使机械臂按计划做完了所有动作，红色积木也可能在半路就从夹爪里滑落了。大模型怎么知道积木掉了，又怎么让机械臂重新抓取？

本教程以 SO-101 叠积木和 R1-7A 整理马克笔为例，介绍智能体在机器人系统中扮演的两种角色。

**智能体怎样执行任务？** 我们先用程序把相机拍到的画面送给大模型。大模型看到积木掉在桌上，可以发出重新抓取的指令。程序会先检查指令是否可行，再调用工具控制机械臂，随后检查积木有没有抓稳。这套程序和相应的规则统称为 **Harness**。大模型、Harness 和机器人本体共同构成了机器人智能体（agentic robot）。

**智能体怎样改进机器人系统？** 如果积木总在同一步滑落，我们可以让智能体分析多次抓取的记录，找出可能的原因，提出新的抓取方法。要知道改动是否有效，还得让机械臂在相同条件下分别用新旧两种方法抓取积木，再由独立的评分程序检查结果。

教程介绍的系统设计方法不依赖特定厂商的模型、框架或机器人。

## 仿真实验展示

### SO-101 · 机械臂怎样抓住传送带上的积木？

<p align="center">
  <a href="docs/simulation/experiment-06.md"><img src="docs/public/demos/so101-belt.gif" alt="左侧夹爪抓空，右侧夹爪将红色积木叠在绿色积木上" width="560" /></a>
</p>

左图中的虚线框标出了红色积木最初的位置。等夹爪合拢时，积木已经移到了框外。右图中，机械臂根据积木的位置不断调整抓取点，顺利抓住了积木。

[SO-101 实验路线](docs/simulation/index.md#so-101-实验路线) · [实验准备](docs/simulation/setup.md) · [进入实验 6](docs/simulation/experiment-06.md)

### R1-7A · 怎样判断机械臂有没有把马克笔放好？

<p align="center">
  <a href="docs/simulation/unitree-r17a/experiment-01.md"><img src="docs/public/demos/r17a-marker.gif" alt="A 组的蓝笔卡在隔条上，B 组的蓝笔落到盒底" width="560" /></a>
</p>

两次放笔时，机械臂都松开了夹爪。仔细看，左图（A）中的蓝色笔帽比右图（B）高出一截。为什么评分器只判定 B 组把笔放好了？在实验 1 中，我们会对照两次放笔的执行记录，找出原因。

[R1-7A 系列首页](docs/simulation/unitree-r17a/index.md) · [实验准备](docs/simulation/unitree-r17a/setup.md) · [实验 1　判断笔有没有放好](docs/simulation/unitree-r17a/experiment-01.md) · [实验 2　找空位](docs/simulation/unitree-r17a/experiment-02.md)

## 你将学到什么

- **工具调用（第 2 章）**　怎样把移动、抓取等动作封装成大模型可以调用的工具？如果大模型给出的坐标超出了机械臂的工作范围，程序该怎样拦截这次调用？
- **任务编排与异常处理（第 3、4 章）**　根据每一步的结果安排下一步动作。遇到抓取失败或动作超时，判断什么时候可以重试，什么时候应该停下来。
- **记忆与分层控制（第 5、6 章）**　夹爪碰到物体后，机器人还能按原来记下的位置去抓吗？传送带上的物体一直在移动，大模型选定目标后，下层程序怎样实时跟踪并抓住它？
- **技能的复用与改进（第 7、8 章）**　把有效的做法写成可以反复使用的技能，说明它适用于哪些情况。根据失败记录修订技能后，再检查原来能完成的任务是否仍能完成。
- **评估与验证（第 9 章）**　怎样判断评分程序本身是否可靠？换了抓取方法后，成功率有所提高，怎么判断这种变化是不是偶然的？
- **策略训练（第 10–12 章）**　有些动作很难用几条规则写清楚，例如抓取时怎样调整力度。你会学到如何让智能体协助采集和整理数据、搭建仿真场景，并用这些数据和场景训练机器人策略。
- **从持续改进到递归自我改进（第 13 章）**　智能体可以根据失败记录不断修订技能。如果连分析失败、提出改动的方法也由智能体自己改进，怎样验证新方法更有效？哪些决定仍须由人来做？

## 适合谁读

本教程面向对大模型和机器人感兴趣的工程师与学生。如果你做过大模型应用，可以从这里了解怎样让智能体控制机器人。如果你熟悉机器人开发，可以看看怎样在现有系统中接入大模型。

只要你有 Python 基础，了解大模型如何调用工具，就可以开始学习。机器人学和强化学习的知识会随用随讲，例如第 2 章介绍单位与坐标系，第 10 章讲解策略训练的基本流程。

## 如何学习

- **边读边做**　从[第 1 章](docs/theory/chapter-01.md)开始按顺序阅读。前 7 章都有[随章仿真实验](docs/simulation/index.md)。第 1 章可以选 [SO-101 叠积木](docs/simulation/experiment-01.md)或 [R1-7A 整理马克笔](docs/simulation/unitree-r17a/experiment-01.md)。两项实验都会用独立的评分器检查任务是否完成，再对照执行记录，找出哪一步出了问题。
- **从任务入手**　打开[组队学习的 SO-101 仿真教程](team-learning/01-harness-so101/README.md)，按顺序运行 Jupyter Notebook 中的代码。这六个任务对应前 6 章。你会先让机械臂在桌上叠积木，最后再试着抓取传送带上的积木。

这些仿真实验不需要真机或独立显卡。R1-7A 和 SO-101 的前两个实验都不调用大模型。从 SO-101 实验 3 开始，如果没有 API 密钥，可以重放大模型的调用记录。

## 在线阅读

https://datawhalechina.github.io/agentic-robotics/

## 内容导航

| 章节 | 关键内容 | 状态 |
| ---- | ---- | ---- |
| **导论** | | |
| [第 1 章 导论](docs/theory/chapter-01.md) | 机器人智能体定义、Harness、从执行到改进。随章实验可选 [SO-101 叠积木](docs/simulation/experiment-01.md)或 [R1-7A 放笔](docs/simulation/unitree-r17a/experiment-01.md) | 已完成 |
| **第一部分 搭建 Harness** | | |
| [第 2 章 能力接口与门控](docs/theory/chapter-02.md) | 原子能力与工具、调用契约、入口门控、能力适配。随章实验可选 [SO-101 工具和门控](docs/simulation/experiment-02.md)或 [R1-7A 找空位](docs/simulation/unitree-r17a/experiment-02.md) | 已完成 |
| [第 3 章 编排](docs/theory/chapter-03.md) | 任务与步骤、代码编排与大模型编排、控制权交接 | 已完成 |
| [第 4 章 监控与恢复](docs/theory/chapter-04.md) | 受理、执行与效果；超时与未知结果；恢复与放弃 | 已完成 |
| [第 5 章 记忆](docs/theory/chapter-05.md) | 历史、状态与经验；来源与时效；更新与检索 | 已完成 |
| [第 6 章 分层系统](docs/theory/chapter-06.md) | 决策层、策略层与控制层；时间尺度；策略作为工具 | 已完成 |
| **第二部分 改技能** | | |
| [第 7 章 技能与技能库](docs/theory/chapter-07.md) | 文本技能与可执行技能、技能包、适用范围、入库与复用 | 已完成 |
| [第 8 章 技能与 Harness 的演化](docs/theory/chapter-08.md) | 根据失败记录修订技能、候选版本、回归与留出评估、保留与回滚 | 已完成 |
| **第三部分 改权重** | | |
| [第 9 章 评估与验证](docs/theory/chapter-09.md) | 成功判据、执行与评分分离、假成功与评分漏洞、结果比较 | 已完成 |
| [第 10 章 智能体驱动的机器人策略训练](docs/theory/chapter-10.md) | 模仿学习与强化学习、智能体承担的工作、固定预算循环、大模型微调 | 已完成 |
| [第 11 章 智能体采集与整理机器人数据](docs/theory/chapter-11.md) | 数据来源、采集循环、标注与质量检查、数据版本 | 已完成 |
| [第 12 章 智能体搭建仿真场景与任务](docs/theory/chapter-12.md) | 场景与资产、任务配置、生成方式、可用性检查 | 已完成 |
| **收尾 闭环与证据** | | |
| [第 13 章 闭环：递归自我改进与证据](docs/theory/chapter-13.md) | 选择改进对象、改进记录、人机分工、递归自我改进（RSI）的含义与边界 | 已完成 |
| **动手部分** | | |
| [仿真实验](docs/simulation/index.md) | [SO-101 叠积木与动态抓取](docs/simulation/index.md)（实验 1–7） · [R1-7A 整理马克笔](docs/simulation/unitree-r17a/index.md)（实验 1–2） | 进行中 |
| [组队学习](team-learning/README.md) | 用 Jupyter Notebook 完成 [SO-101 仿真的六个任务](team-learning/01-harness-so101/README.md) | 进行中 |
| 真机实战 | 在真机上完成任务并持续改进 | 建设中 |

各章核心问题与小节提纲详见[理论目录](docs/theory/index.md)。

每章开头列出要解决的问题，章末附有小结和参考文献。正文中的数字大多用来举例。对于实测数据，文中会特别注明，并给出相应的脚本路径。

## 参与贡献

发现问题，欢迎提交 Issue。想直接修改内容或代码，可以提交 Pull Request。如果一直没有收到回复，可以联系[保姆团队](https://github.com/datawhalechina/DOPMC/blob/main/OP.md)的同学帮忙跟进。

如果你想在 Datawhale 发起新项目，可以参考 [Datawhale 开源项目指南](https://github.com/datawhalechina/DOPMC/blob/main/GUIDE.md)。

## 贡献者名单

| 姓名 | 职责 |
| :---- | :---- |
| 罗如意 | |
| 康博 | |
| 周鸿章 | |

## 引用

如果本教程对你的研究或工作有帮助，欢迎引用。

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
<p>扫描下方二维码，关注 Datawhale 公众号</p>
<img src="https://raw.githubusercontent.com/datawhalechina/pumpkin-book/master/res/qrcode.jpeg" width = "180" height = "180">
</div>

## 许可协议

<a rel="license" href="http://creativecommons.org/licenses/by-nc-sa/4.0/"><img alt="知识共享许可协议" style="border-width:0" src="https://img.shields.io/badge/license-CC%20BY--NC--SA%204.0-lightgrey" /></a><br />本作品采用<a rel="license" href="http://creativecommons.org/licenses/by-nc-sa/4.0/">知识共享署名-非商业性使用-相同方式共享 4.0 国际许可协议</a>进行许可。
