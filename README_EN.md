<div align="center">
  <img src="docs/public/banner-en.webp" width="100%" alt="A robot arm holds a red block above a green one. Three notes on the wall read Execute, Evaluate, and Improve." />
</div>

<h1 align="center">Agentic Robotics</h1>
<p align="center"><b>Principles, Simulation, and Real-World Applications</b></p>

<p align="center">
  <a href="./README.md">中文</a> | <strong>English</strong>
</p>

<p align="center">
  <a href="https://datawhalechina.github.io/agentic-robotics/en/"><img alt="Read online" src="https://img.shields.io/badge/Read_online-datawhalechina-blue" /></a>
  <a href="team-learning/README.md"><img alt="Study group notebooks" src="https://img.shields.io/badge/Study_group-Notebooks-green" /></a>
  <a href="https://creativecommons.org/licenses/by-nc-sa/4.0/"><img alt="License: CC BY-NC-SA 4.0" src="https://img.shields.io/badge/license-CC%20BY--NC--SA%204.0-lightgrey" /></a>
  <img alt="Status: Alpha" src="https://img.shields.io/badge/status-Alpha-orange" />
</p>

<h3 align="center">Supported by</h3>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo/logo_amd_wht.svg" />
    <source media="(prefers-color-scheme: light)" srcset="assets/logo/logo_amd.svg" />
    <img src="assets/logo/logo_amd.svg" width="220" alt="AMD University Program" />
  </picture>
</p>

> [!NOTE]
> All 13 chapters, [SO-101 Labs 1–7](docs/simulation/so101/index.md) and [R1-7A Labs 1–7](docs/simulation/unitree-r17a/index.md) are available in Chinese. More labs and projects with physical robots are in development.

## About the course

> Put the red block on top of the green one.

A large language model (LLM) can understand that instruction. But suppose the red block slips out of the gripper as the arm moves across the table. The arm still reaches its destination and opens an empty gripper. How can the model tell what went wrong?

In **Agentic Robotics**, you’ll learn how to check a robot’s work and improve its next attempt. You’ll practice by stacking blocks with the SO-101 and putting markers away with the R1-7A.

**During a task**, the agent uses feedback to decide what to do next. A program sends the model a fresh camera image. If the model sees the red block on the table, it can ask the arm to pick it up again. The program checks that the block is within reach, issues the command, and then checks whether the gripper has a secure hold.

This program is part of the **harness**, the software and rules that govern how the model interacts with the robot. In this course, the model, the harness, and the robot together form a **robot agent**.

**Between runs**, the agent can help improve the system. If the block keeps slipping at the same point, the agent can compare logs from several runs, identify a likely cause, and suggest a different way to grasp the block. To find out whether the change helps, you test both methods under the same conditions and have an independent evaluator score the results.

You can apply these design principles across models, frameworks, and robot platforms.

## Simulation Demos

### SO-101 · How does the arm pick up a block on a moving conveyor belt?

<p align="center">
  <a href="docs/simulation/so101/experiment-06.md"><img src="docs/public/demos/so101-belt-en.gif" alt="The left gripper misses the moving block. The right gripper catches it and stacks it on the green one." width="560" /></a>
</p>

The dashed outline on the left shows where the red block started. By the time the gripper closes, the block has moved outside the outline. On the right, the arm adjusts its aim as the block moves and picks it up.

[SO-101 series](docs/simulation/so101/index.md) · [Setup](docs/simulation/so101/setup.md) (in Chinese)

### R1-7A · How does the arm follow an instruction to put a marker away?

<p align="center">
  <a href="docs/simulation/unitree-r17a/index.md"><img src="docs/public/demos/r17a-overview.gif" alt="The arm scans the case and table with its wrist camera, picks up the blue marker, turns it upright, and places it into an empty slot." width="560" /></a>
</p>

"Put the blue marker into the case." After receiving this instruction, the arm uses its wrist camera to scan the case and the table, and a vision module locates the empty slots and the two markers. The LLM then picks the blue marker and an open slot, and the arm lifts it, turns it upright, and drops it into the case.

[R1-7A series](docs/simulation/unitree-r17a/index.md) · [Setup](docs/simulation/unitree-r17a/setup.md) (in Chinese)

## Who this course is for

If you’ve built LLM applications, you’ll learn how to connect tool calls to a robot and check what actually happened after each call. If you work in robotics, you’ll see where a language model can fit into an existing control system.

You should know basic Python and be familiar with how LLMs call tools. No prior experience with robotics or reinforcement learning is required. Chapter 2 introduces units and coordinate frames, and Chapter 10 walks through the basics of policy training.

## Getting started

You can run the simulations without a physical robot, a dedicated GPU, or an API key. The first two labs for each arm run without an LLM. From Lab 3 onward on either arm, you can replay recorded model decisions or use your own API key to call a model.

- **Read and experiment.** Start with [Chapter 1](docs/theory/chapter-01.md) and work through the [simulation labs](docs/simulation/index.md) alongside the first seven chapters. For Chapter 1, choose between [stacking blocks with the SO-101](docs/simulation/so101/experiment-01.md) and [putting a marker away with the R1-7A](docs/simulation/unitree-r17a/experiment-01.md). In either lab, use an independent evaluator to check the result, then compare the execution logs to trace a failure back to a specific step.
- **Start with a Jupyter notebook.** Follow the [SO-101 study guide](team-learning/01-harness-so101/README.md) to run the [setup notebook](team-learning/01-harness-so101/00_setup.ipynb). The six tasks follow Chapters 1–6. You’ll start by stacking blocks on a table and finish by picking up a moving block from a conveyor belt.

## What you’ll learn

- **Tool calls (Chapter 2).** Expose actions such as moving the arm and closing the gripper as tools. Reject a command if the target lies outside the arm’s reach.
- **Orchestration and recovery (Chapters 3–4).** Use the outcome of each action to decide what to do next. When a grasp fails or a command times out, work out whether to retry, check the robot’s state, or stop.
- **Memory and control (Chapters 5–6).** If the gripper bumps an object, can the robot still rely on its last known position? Once the model selects an object on a moving conveyor belt, how can a faster control loop track it and guide the grasp?
- **Reusable skills (Chapters 7–8).** Turn a successful approach into a skill and document when it works. When you fix a failure, rerun earlier tests to see whether the change broke anything else.
- **Evaluation (Chapter 9).** Find cases where the evaluator incorrectly reports success. If one grasp succeeds more often than another, how much of the difference could be due to chance?
- **Policy training (Chapters 10–12).** Adjusting grip force can be hard to express as a set of rules. Learn how an agent can help collect and curate training data, build simulated environments, and train a robot policy.
- **Recursive self-improvement (Chapter 13).** An agent can revise a skill after a failure. If it also changes how it diagnoses failures and proposes fixes, how do you test whether that process has improved? Consider which decisions still need human judgment.

## Course guide

[Read online](https://datawhalechina.github.io/agentic-robotics/en/) · [Chapter outlines](docs/theory/index.md) · [SO-101 setup](docs/simulation/so101/setup.md) · [R1-7A setup](docs/simulation/unitree-r17a/setup.md) · [Study group](team-learning/README.md)

Each chapter opens with the questions it addresses and ends with a summary and references. Most numerical examples are illustrative. For experimental results, we provide the paths to the scripts used to obtain them.

| Chapter | Topics | Lab |
| --- | --- | --- |
| [1. Introduction](docs/theory/chapter-01.md) | Robot agents, the harness, and how to learn from a run | [SO-101 · Stacking blocks](docs/simulation/so101/experiment-01.md) or [R1-7A · Placing a marker](docs/simulation/unitree-r17a/experiment-01.md) |
| **Part I · Building the harness** | | |
| [2. Tools and preconditions](docs/theory/chapter-02.md) | Tool interfaces, argument checks, and robot adapters | [SO-101 · Checking commands](docs/simulation/so101/experiment-02.md) or [R1-7A · Finding an empty slot](docs/simulation/unitree-r17a/experiment-02.md) |
| [3. Orchestration](docs/theory/chapter-03.md) | Breaking tasks into steps and handing control between code and an LLM | [SO-101 · Using feedback](docs/simulation/so101/experiment-03.md) or [R1-7A · Orchestration](docs/simulation/unitree-r17a/experiment-03.md) |
| [4. Monitoring and recovery](docs/theory/chapter-04.md) | Tracking commands from acceptance to completion and checking their effects | [SO-101 · Recovering from failures](docs/simulation/so101/experiment-04.md) or [R1-7A · Monitoring and recovery](docs/simulation/unitree-r17a/experiment-04.md) |
| [5. Memory](docs/theory/chapter-05.md) | Execution history, current state, and when to refresh an observation | [SO-101 · Updating block positions](docs/simulation/so101/experiment-05.md) or [R1-7A · Memory](docs/simulation/unitree-r17a/experiment-05.md) |
| [6. Hierarchical control](docs/theory/chapter-06.md) | Coordinating planning, policy execution, and low-level control at different rates | [SO-101 · Tracking a moving block](docs/simulation/so101/experiment-06.md) or [R1-7A · Hierarchical control](docs/simulation/unitree-r17a/experiment-06.md) |
| **Part II · Improving skills** | | |
| [7. Skills and skill libraries](docs/theory/chapter-07.md) | Packaging instructions and executable routines for reuse | [SO-101 · Stacking blocks of different heights](docs/simulation/so101/experiment-07.md) or [R1-7A · Skills and skill libraries](docs/simulation/unitree-r17a/experiment-07.md) |
| [8. Revising skills and the harness](docs/theory/chapter-08.md) | Regression tests, held-out tasks, and when to roll back a change | |
| **Part III · Updating model weights** | | |
| [9. Evaluation and validation](docs/theory/chapter-09.md) | Success criteria, independent scoring, false positives, and comparisons | |
| [10. Agent-assisted policy training](docs/theory/chapter-10.md) | Imitation learning, reinforcement learning, training budgets, and LLM fine-tuning | |
| [11. Collecting and curating robot data](docs/theory/chapter-11.md) | Data collection, annotation, quality checks, and dataset versions | |
| [12. Building simulation environments](docs/theory/chapter-12.md) | Generating scenes and tasks, configuring assets, and checking feasibility | |
| **Conclusion** | | |
| [13. Recursive self-improvement](docs/theory/chapter-13.md) | Choosing what to improve, documenting changes, and evaluating the evidence | |

## Contributing

If you spot an error or have trouble reproducing a result, [open an issue](https://github.com/datawhalechina/agentic-robotics/issues). We also welcome [pull requests](https://github.com/datawhalechina/agentic-robotics/pulls) with changes to the text or code. If you haven’t heard back, the [Datawhale project support team](https://github.com/datawhalechina/DOPMC/blob/main/OP.md) can help follow up.

To start a new project with Datawhale, see the [open source project guide](https://github.com/datawhalechina/DOPMC/blob/main/GUIDE.md).

## Contributors

Ruyi Luo · Bo Kang · Hongzhang Zhou

## Citation

If you use this course in your work, please cite it as follows.

```bibtex
@misc{agentic_robotics2026,
  title  = {{Agentic Robotics: Principles, Simulation, and Real-World Applications}},
  author = {Luo, Ruyi and Kang, Bo and Zhou, Hongzhang},
  year   = {2026},
  url    = {https://github.com/datawhalechina/agentic-robotics},
  note   = {GitHub repository}
}
```

## Follow Datawhale

<p align="center">
  Scan the QR code to follow Datawhale on WeChat.<br />
  <img src="https://raw.githubusercontent.com/datawhalechina/pumpkin-book/master/res/qrcode.jpeg" width="180" height="180" alt="QR code for Datawhale’s official WeChat account" />
</p>

## License

This work is licensed under the [Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International License](https://creativecommons.org/licenses/by-nc-sa/4.0/).
