---
name: stack-blocks
description: 把一块积木叠到另一块积木上。指令要求把一块积木放到另一块的上面时使用。
---
1. 先用 locate 定位两块积木。下面的那一块不用动，它可能比别的积木高，也可能矮。
2. 用 grasp 抓上面的那一块，再用 query 等它停下。achieved 为 true 才算抓起来了；不是的话重新 locate 这块积木，再抓一次。
3. 抓起来以后读入 place-block 这条技能，照它用 place_on 去放。不要自己用 move_gripper 一步一步去放：下降的高度要按下面那块积木的高度算，放下以后要先抬起才能移走，这两处最容易出错。
4. place_on 没有受理时，不要改用 move_gripper 去放，按 place-block 的正文处理。
5. 放上以后先调用 rest 收回机械臂，再调用 finish。
