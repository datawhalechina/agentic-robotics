---
sidebar: false
editLink: false
---
# Simulation labs

[All seven SO-101 labs and R1-7A Labs 1–7 (in Chinese)](../../simulation/index.md)

Start Chapter 1 with [SO-101 block stacking](../../simulation/so101/experiment-01.md) or [R1-7A marker placement](../../simulation/unitree-r17a/experiment-01.md). In Chapter 2, try [checking commands on the SO-101](../../simulation/so101/experiment-02.md) or [finding an empty slot with the R1-7A](../../simulation/unitree-r17a/experiment-02.md). In Chapter 3, compare [using feedback on the SO-101](../../simulation/so101/experiment-03.md) and [LLM orchestration on the R1-7A](../../simulation/unitree-r17a/experiment-03.md). In Chapter 4, compare [recovering from failures on the SO-101](../../simulation/so101/experiment-04.md) and [monitoring and recovery on the R1-7A](../../simulation/unitree-r17a/experiment-04.md). In Chapter 5, compare [updating block positions on the SO-101](../../simulation/so101/experiment-05.md) and [memory on the R1-7A](../../simulation/unitree-r17a/experiment-05.md). In Chapter 6, compare [tracking a moving block on the SO-101](../../simulation/so101/experiment-06.md) and [hierarchical control on the R1-7A](../../simulation/unitree-r17a/experiment-06.md). In Chapter 7, compare [stacking blocks of different heights on the SO-101](../../simulation/so101/experiment-07.md) and [skills and skill libraries on the R1-7A](../../simulation/unitree-r17a/experiment-07.md). All labs are in Chinese and run without an API key (Labs 3–7 replay recorded decisions by default).

A program controls the arm in both simulations. After each run, an independent evaluator checks whether the arm completed the task. The final frame shows the result.

## SO-101 · How does the arm pick up a block on a moving conveyor belt?

[<img src="../../public/demos/so101-belt-en.png" alt="The left gripper misses the block. The right gripper tracks it and lifts it onto the green block." width="804" style="width:804px;max-width:100%;max-height:none;height:auto" />](../../public/demos/so101-belt-en.gif)

The dashed outline on the left shows where the red block started. By the time the gripper closes, the block has moved outside the outline. On the right, the arm adjusts its aim as the block moves and picks it up.

[SO-101 series](../../simulation/so101/index.md) · [Setup](../../simulation/so101/setup.md) · [Try Lab 6 in Chinese](../../simulation/so101/experiment-06.md) · [Play the comparison](../../public/demos/so101-belt-en.gif)

## R1-7A · How does the arm follow an instruction to put a marker away?

<img src="../../public/demos/r17a-overview.gif" alt="The arm scans the case and table with its wrist camera, picks up the blue marker, turns it upright, and places it into an empty slot." width="664" />

"Put the blue marker into the case." After receiving this instruction, the arm uses its wrist camera to scan the case and the table, and a vision module locates the empty slots and the two markers. The LLM then picks the blue marker and an open slot, and the arm lifts it, turns it upright, and drops it into the case.

[R1-7A series](../../simulation/unitree-r17a/index.md) · [Setup](../../simulation/unitree-r17a/setup.md) (in Chinese)
