# 随章实验总览

[第 1 章](../theory/chapter-01.md)到[第 7 章](../theory/chapter-07.md)各配有两种仿真任务可选，均以交互式 Jupyter Notebook 为主线，同时提供命令行入口。两套实验都能在自己的电脑上直接运行，无需真机、独立显卡或大模型 API 密钥（实验 3 到实验 7 默认在本地离线重放大模型决策）。

<a id="环境配置与验证"></a>

- **SO-101 · 叠积木与动态抓取**：围绕桌面叠积木、移动传送带抓取和不同高度积木叠放，逐步搭建完整 Harness 与技能库。从[系列首页](so101/index.md)或[实验准备](so101/setup.md)开始。
- **R1-7A · 整理马克笔**：用带腕部相机的 7 自由度机械臂按自然语言指令把马克笔收进笔盒，体验多模态视觉定位、卡帧应对、多物体状态记忆与临场编写恢复程序。从[系列首页](unitree-r17a/index.md)或[实验准备](unitree-r17a/setup.md)开始。

## 章节对照

| 理论章节 | SO-101 · 叠积木与动态抓取 | R1-7A · 整理马克笔 |
|---|---|---|
| [第 1 章 导论](../theory/chapter-01.md) | [实验 1　它说完成了，积木真的叠好了吗？](so101/experiment-01.md) | [实验 1　判断笔有没有放好](unitree-r17a/experiment-01.md) |
| [第 2 章 能力接口与门控](../theory/chapter-02.md) | [实验 2　哪些指令应该在动手前拦住？](so101/experiment-02.md) | [实验 2　找空位](unitree-r17a/experiment-02.md) |
| [第 3 章 编排](../theory/chapter-03.md) | [实验 3　下一步动作该由谁来决定？](so101/experiment-03.md) | [实验 3　编排](unitree-r17a/experiment-03.md) |
| [第 4 章 监控与恢复](../theory/chapter-04.md) | [实验 4　动作发出后，怎么查清结果并应对失败？](so101/experiment-04.md) | [实验 4　监控与恢复](unitree-r17a/experiment-04.md) |
| [第 5 章 记忆](../theory/chapter-05.md) | [实验 5　机器人该记住什么，又该何时更新记忆？](so101/experiment-05.md) | [实验 5　记忆](unitree-r17a/experiment-05.md) |
| [第 6 章 分层系统](../theory/chapter-06.md) | [实验 6　决策比环境慢，怎么追上移动的物体并随时叫停？](so101/experiment-06.md) | [实验 6　分层系统](unitree-r17a/experiment-06.md) |
| [第 7 章 技能与技能库](../theory/chapter-07.md) | [实验 7　有效的做法怎么变成可复用的技能，又由谁来把关？](so101/experiment-07.md) | [实验 7　技能与技能库](unitree-r17a/experiment-07.md) |

## 仿真实验展示

下面两组实验都由程序控制机械臂。实验结束后，独立评分器会检查任务是否完成，评分结果见动图的最后一帧。

**SO-101 · 机械臂怎样抓住传送带上的积木？**

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="./so101/figs/overview.png">
    <img src="./so101/figs/overview.gif" width="804" alt="左侧夹爪抓空，右侧夹爪将红色积木移到绿色积木上方">
  </picture>
</p>

左图中的虚线框标出了红色积木最初的位置。等夹爪合拢时，积木已经移到了框外。右图中，机械臂根据积木的位置不断调整抓取点，顺利抓住了积木。

[SO-101 系列首页](so101/index.md) · [实验准备](so101/setup.md) · [动手做实验 6 · 分层系统](so101/experiment-06.md)

**R1-7A · 机器人怎样按指令把蓝笔收进笔盒？**

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="./unitree-r17a/figs/overview.png">
    <img src="./unitree-r17a/figs/overview.gif" width="664" alt="机械臂用腕部相机拍摄笔盒和桌面，夹起蓝笔翻转并竖着放进空位">
  </picture>
</p>

“把桌上的蓝笔收进笔盒。”收到这条指令后，机械臂先用腕部相机依次拍下笔盒和桌面，由视觉程序找出空位和桌上的两支笔。大模型根据指令选中蓝笔和一个空位，机械臂随即将蓝笔夹起、翻转，竖着放进笔盒。

[R1-7A 系列首页](unitree-r17a/index.md) · [实验准备](unitree-r17a/setup.md) · [从实验 1 开始](unitree-r17a/experiment-01.md)
