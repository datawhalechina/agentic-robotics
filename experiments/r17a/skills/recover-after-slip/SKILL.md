---
name: recover-after-slip
description: 笔从夹爪滑落到桌面以后，重新收好这支笔，再按顺序收完其余的笔。夹爪是空的时候使用，夹爪里还有笔时不要使用。
---
1. 调用前先由 Harness 核对前置条件 `not state["holding_pen"]`，确认夹爪已空。
2. 调用 `recover_after_slip(pen, rest)`，由技能程序重新抓取滑落的笔并收完其余待收的笔。若途中出现异常，程序会查看现场并在允许次数内处理。
3. 程序返回 `"stored"` 后由 Harness 自动核对三项后置条件。任一项不成立或在允许次数内仍未收好时，停止并如实汇报。
