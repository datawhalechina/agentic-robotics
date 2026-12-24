<!-- 由 experiments/r17a/07.ipynb 生成。请修改 Notebook 并重新运行 experiments/dev/export_r17a.py 7。 -->

# 实验 7　技能与技能库

[系列首页](index.md) · [实验准备](setup.md) · [理论第 7 章](../../theory/chapter-07.md)

[实验 6](experiment-06.md) 里，机械臂在收纳紫色笔的途中停下过两次：一次因上层失去连接而停在半空，笔仍留在夹爪里；另一次笔从夹爪滑落到了桌上。两次恢复都由大模型一步一步判断，每做一步都要发一次请求。任务结束以后，这些判断只留在执行记录里，下次再遇到滑落，大模型还得从头判断一遍。本实验回到笔滑落的现场，分三步走。第 1 步请大模型把恢复的办法一次写成一段程序，把笔的颜色留作参数，再当场运行程序收完剩下的笔。第 2 步把这段跑通一次的程序原样放到另一种中断现场，检验它能不能直接留下来用、还缺什么。第 3 步为它写明适用条件、配上说明和清单，送入入库检查，通过后再换一支笔调用它。

本实验沿用实验 6 的桌面布置、笔盒与用户指令。笔盒里已有 21 支笔、留着三个空位，桌上原本平放着蓝、红、紫三支马克笔，用户交代的目标依然是下面这句。

> 把桌上的三支笔都收进笔盒，红笔留到最后收。

主线的每次运行都直接从“已收好第一支笔、收纳第二支笔途中意外停下”的时刻开始。沿用实验 6 的设置，等待大模型回复期间仿真时钟不会暂停，控制层持续维持当前位置，让机械臂停在原地等待下一步指令。先看第一种中断现场：蓝笔已经收进笔盒，机械臂在翻转紫色笔时被外力碰偏，紫色笔从夹爪滑落到桌面，夹爪此时是空的。

```python
import lab7

lab7.scene()
```

![蓝笔已入盒且紫色笔滑落到桌面的中断现场](./figs/experiment-07/scene.png)

图 1　紫色笔途中滑落后的现场。蓝笔已在 8 号位，紫色笔滑落到桌面，红笔留在桌上，夹爪已空。

本实验沿用实验 6 的五个工具（`look`、`store`、`resume`、`ask`、`finish`），以及同样的门控、12 次调用预算和 2 次恢复上限。按[理论 3.2 节](../../theory/chapter-03.md#sec-3-2)介绍的编排方式，大模型既可以每一步单独调用工具，也可以一次写出一段程序交给 Harness 执行。第 1 步先让大模型写出一个 Python 函数 `recover(call, pen, rest)`，一次完成剩余的收笔动作。此时先不把它当作技能，而是借这次运行看清，一段刚写出的程序距离能放心入库复用的技能还差什么。

| 参数或返回值 | 含义 |
|---|---|
| `call(工具名, 参数名=值)` | 调用一个工具，等动作做完后返回字典。程序只能调用 `look`、`store` 和 `resume` |
| `pen` | 刚才没有收好的那支笔，例如 `"紫笔"` |
| `rest` | 其余待收的笔，按要收的顺序排成列表 |
| 返回值 | `"stored"` 表示三支都收好，`"not_stored"` 表示有笔没收好，`"unknown"` 表示无法确认 |

大模型写出的代码不直接交给主进程执行，而是先经过语法检查，再放入受限的独立子进程里运行，接触不到文件、网络、密钥和独立评分器，每次 `call` 仍经过门控，计入 12 次调用预算，调用 `resume` 时也受 2 次恢复上限约束。另外，这次发给大模型的提示只提供工具说明和返回格式，不预先写明停下后该先调用哪个工具，怎样恢复由大模型自己决定。

动手前可以先猜两个问题：把每步单独发请求换成当场写一段程序，等待大模型回复的总时间会缩短吗？这段程序是在紫色笔滑落到桌面后写出来的，如果一行代码不改，直接用到机械臂带着紫色笔停在半空的现场，会发生什么？

## 1　笔滑落到桌面，让大模型写一段恢复程序

先针对图 1 的滑落现场，回放大模型写出恢复程序的这次回复。提示词要求把笔的颜色留作参数，方便以后用到别的笔上。

::: details 运行方式与离线回放说明（无需密钥）
按[实验准备](setup.md)启用课程环境后，在仓库根目录运行 `python -m jupyterlab`，再从左侧文件栏打开 `experiments/r17a/07.ipynb` 即可按本页顺序分段执行（若自行开 Python 交互环境运行下方代码，需先 `cd experiments/r17a`）。如果想从终端一次跑完主线，运行 `python -B experiments/r17a lab7`。

本地运行无需配置密钥。我们事先用真实大模型（`glm-5.3-flash`）记录了主线各次回复、等待时长和 token 用量。本地运行时，实验脚本按记录的时长真实推进仿真时钟，恢复代码在受限子进程里实时运行，门控、条件检查、500 Hz 仿真和独立评分也都在本机执行，不产生费用。
:::

```python
bump = lab7.start("bump")
code = bump.program()
```

```text
紫色笔途中滑落  蓝笔已收进笔盒，翻转紫色笔时被外力碰偏，紫色笔滑落到桌面，夹爪是空的。
中断返回  store(紫笔) → slip（停在翻转）
7/program 大模型写出恢复程序（38 行，等待 5.18 秒，1,438 tokens）
def recover(call, pen, rest):
    budget = 10          # 12 次合计上限，已执行 2 次
    resumes = 2          # 恢复操作上限
    todo = [pen] + list(rest)
    for p in todo:
        stored = False
        attempts = 0
        while not stored and attempts < 2 and budget > 0:
            r = call("store", pen=p)
            budget -= 1
            s = r.get("status")
            if s == "released":
                stored = True
            # ...（省略其余 22 行分支与重试逻辑，查看全文请调用 show("code")）
        if not stored:
            return "not_stored"
    return "stored"
```

::: details 展开查看大模型写出的完整 38 行恢复程序
```python
def recover(call, pen, rest):
    budget = 10          # 12 次合计上限，已执行 2 次
    resumes = 2          # 恢复操作上限
    todo = [pen] + list(rest)
    for p in todo:
        stored = False
        attempts = 0
        while not stored and attempts < 2 and budget > 0:
            r = call("store", pen=p)
            budget -= 1
            s = r.get("status")
            if s == "released":
                stored = True
            elif s in ("expired", "limit") and resumes > 0 and budget > 0:
                c = call("look")
                budget -= 1
                if c.get("mode") == "holding_check" and c.get("held_confirmed") and c.get("settled"):
                    r2 = call("resume")
                    budget -= 1
                    resumes -= 1
                    if r2.get("status") == "released":
                        stored = True
                    else:
                        attempts += 1
                else:
                    attempts += 1
            elif s in ("slip", "empty", "unclear", "no_opening"):
                if budget > 0:
                    call("look")
                    budget -= 1
                attempts += 1
            elif "refused" in r:
                attempts += 1
            else:
                attempts += 1
        if not stored:
            return "not_stored"
    return "stored"
```
:::

::: details 大模型写程序前实际收到的输入（纯文本 JSON）
```json
{
  "instruction": "把桌上的三支笔都收进笔盒，红笔留到最后收。",
  "progress": {
    "stored": [
      "蓝笔"
    ],
    "remaining_desk": [
      "红笔",
      "紫笔"
    ],
    "empty_count": 2,
    "last_obs_time": 27.91,
    "sim_clock": 35.14,
    "holding_pen": false
  },
  "recent_calls": [
    {
      "name": "store",
      "arguments": {
        "pen": "蓝笔"
      },
      "result": {
        "status": "released",
        "pen": "蓝笔",
        "slot": 8,
        "elapsed_s": 22.41
      }
    },
    {
      "name": "store",
      "arguments": {
        "pen": "紫笔"
      },
      "result": {
        "status": "slip",
        "stage": "翻转",
        "detected_s": 33.53,
        "settled_s": 33.64,
        "elapsed_s": 12.73,
        "gap_mm": 9.98,
        "note": "控制周期检测到夹爪开度小于 10 毫米，笔已滑脱，控制层立即停下"
      }
    }
  ],
  "omitted_calls": 0
}
```

输入里没有照片，也没有坐标和评分结果。大模型只凭用户指令、工具返回格式说明和上面这段记录写出 `recover(call, pen, rest)`。
:::

上面只节选了主干代码（完整 38 行已折叠在上方，也可调用 `bump.show("code")` 查看）。注意 `bump.program()` 此时只拿到了函数定义 `def recover(call, pen, rest):`，机械臂还没有动。先看主干里的几行代码：哪一行会让机械臂真正动起来？如果其中某次调用违反了门控规则，由谁拦下来？

接下来调用 `bump.run(code)` 时，Harness 会把这个函数放进受限子进程，传入当前现场的参数执行 `recover(call, pen="紫笔", rest=["红笔"])`，再用独立评分器核对物理结果。


```python
bump.run(code)
bump.score()
```

```text
受限子进程调用  recover(call, pen="紫笔", rest=["红笔"])
1  store(紫笔) → released，16 号位
2  store(红笔) → released，19 号位
程序返回 stored（工具调用 2 次，门控拒绝 0 次）
独立评分核验
组别		返回		落底	红笔末	原笔稳	实符
7/bump		stored		3/3	是	是	一致
```

<div style="width:min(100%,480px,54vh);margin:0 auto;container-type:inline-size">
<video controls playsinline preload="metadata" width="768" height="752" style="display:block;width:100%;height:auto;height:calc(100cqw * 47 / 48 + 54px);object-fit:contain;object-position:center top;background:#202529;border-radius:8px" src="./figs/experiment-07/bump_recover.mp4" aria-label="恢复程序在紫色笔滑落后重抓紫色笔并收好红笔的执行回放">如果无法播放回放，请对照动作记录。</video>
</div>

图 2　紫色笔途中滑落后的恢复回放。上方显示等待大模型写程序（快进并保留真实秒数）与受限子进程发起的两次 `store` 调用，下方显示机械臂动作与仿真时钟。

程序通过 `call("store", pen=p)` 连续两次调用 `store`，每次调用都先经过门控放行，再由控制层先用腕部相机给笔盒和桌面拍照，再完成 500 Hz 抓放。程序返回 `stored`，独立评分核验确认三支笔全部落底、红笔最后入盒、原有 21 支笔没有移动。

同样在这个现场、用同一份不带恢复规则的提示，如果让大模型每步逐次调用工具，开销差多少？下面回放事先录下的逐次调用过程，与上面的写程序做法并排对照。


```python
step = lab7.start("bump", mode="step")
step.run()
lab7.compare(step, bump)
```

```text
紫色笔途中滑落  逐次调用工具回放
1  look() → 空位 [16, 19]，桌上 红笔、紫笔
2  store(紫笔) → released，16 号位
3  store(红笔) → released，19 号位
4  finish(stored) → 已收好
共 4 次请求，等待 5.52 秒，模型用量 3,890 tokens（输入 3,728，输出 162）
做法		请求	等待 s	调用	落底	模型用量（入/出）
逐次调用工具	4 次	5.52	3 次	3/3	3,890（3,728 / 162）
当场写出程序	1 次	5.18	2 次	3/3	1,438（998 / 440）
```

把逐次调用换成当场写出程序，请求从 4 次减到 1 次（省去了中间的往返和最后一次收尾的 `finish`），输入 token 从 `3,728` 降到 `998`，但输出 token 从 `162` 涨到 `440`。这 440 个输出 token 要逐个生成，因此等待时长 `5.18 秒` 与逐次调用的 `5.52 秒` 基本持平。**这一次，把恢复写成程序没有省下等待时间，省的是往返次数和输入 token，多出来的是一段可以再次运行的代码。**

以后再遇到笔滑落，如果每次都让大模型当场重写，这 5 秒多每次都要重新等，写出来的也未必是同一段程序。既然第 1 步已经跑通并留下一段程序，它能不能直接留下来复用？

## 2　同一段程序，拿到笔还留在夹爪里的现场

对系统来说，实验 6 的两次中断在表面上是同一件事：第二支笔的 `store` 没有做完就停下了。这段程序名叫 `recover`，代码里没有一行写明它只处理滑落。如果只记着“停下了就运行它”，机械臂带着紫色笔停在半空的现场也会用到它。下面切到[实验 6](experiment-06.md) 第 2 步的现场（蓝笔已经入盒，翻转紫色笔时上层失去连接 8 秒，有效期到期后机械臂停在半空，紫色笔仍留在夹爪里，红笔留在桌上），一行代码不改，直接运行第 1 步的程序。

```python
stall = lab7.start("stall")
stall.run(code)
stall.score()
```

```text
上层失去连接  蓝笔已收进笔盒，翻转紫色笔时上层失去连接 8 秒，有效期到期后机械臂停在半空，紫色笔仍留在夹爪里。
受限子进程调用  recover(call, pen="紫笔", rest=["红笔"])
1  store(紫笔) → 拒绝，夹爪里仍夹着笔，放好或确认空爪前不受理新的 store
2  store(紫笔) → 拒绝，夹爪里仍夹着笔，放好或确认空爪前不受理新的 store
程序返回 not_stored（工具调用 2 次，门控拒绝 2 次）
独立评分核验
组别		返回		落底	红笔末	原笔稳	实符
7/stall		not_stored	1/3	否	是	一致
```

![紫色笔滑落且夹爪为空，与上层失去连接后紫色笔留在夹爪里的同机位现场对照](./figs/experiment-07/stall_scene.png)

图 3　两种中断现场的同机位对照。左图紫色笔滑落到桌面、夹爪已空，右图紫色笔仍留在夹爪里，同一段程序连续两次调用 `store(紫笔)` 均被门控拒绝。

程序在右图现场连撞两次门控，最后返回 `not_stored`，独立评分显示只有蓝笔落底，紫色笔仍留在夹爪里，红笔留在桌上。机械臂没有做不该做的动作，程序也如实返回了结果，可是任务没有完成，返回值 `not_stored` 也分不出两种情况：是试着做了但没做成，还是这种现场本来就不该运行它。回到第 1 步的代码找一找，是哪一行造成了这个结果？

答案就在 `while` 循环的第一句：`r = call("store", pen=p)`。这段程序写于紫色笔滑落之后，默认此时夹爪是空的、紫色笔就在桌上，连 `look()` 都没调就直接发起了 `store`。幸好实验 6 的门控在执行动作时拦住了持笔期间再次抓取的请求，但门控只管“此刻不许抓”，这段代码本身没有写明适用范围，运行前也就无从先做判断。

是不是只有这一段程序会出问题？录制阶段我们在同一份提示下共让 `glm-5.3-flash` 写了 10 段恢复程序，不手工改动，逐一在三个现场上跑了一遍。查看这 10 段程序在三个现场上的实测分布。

```python
stall.show("programs")
```

```text
10 段录制程序在三个现场的结果（glm-5.3-flash，紫色笔滑落 9/10 通过，换到蓝笔滑落 10/10 通过）
持笔暂停表现	段数	落底	说明
调 store 被拒	2 段	1/3	含主线选用的 #1
look 后放弃	3 段	1/3	未动机械臂，任务未完成
调 resume 续接	5 段	1/3	后续出错或重复抓笔
误报全部收好	0 段	—	本批录制未出现
```

在提示词明确交代过的“换一支笔”（换到蓝笔滑落）现场，10 段程序全部通过；在紫色笔滑落现场通过了 9 段；到了提示词没交代过的上层失去连接现场，却**没有一段能收好三支笔**（落底结果全为 `1/3`）。其中，2 段直接调用 `store` 被门控拒绝（主线按录制前定好的规则选了其中最短的一段），3 段先调用 `look()` 后没拿到桌上剩余笔的列表就主动放弃，5 段调用了 `resume()` 续接，但有的续接后又重复调用 `store(紫笔)` 被拒，有的在后续动作出错，也都没有收好三支笔。

这正印证了[理论第 7 章开头](../../theory/chapter-07.md)的判断：“如果保存的只有做法本身，这些条件就没有留下来。”第 1 步里，大模型刚读过现场记录就写出了程序，随后由 Harness 马上运行，适用条件不必单独写出来。留到以后再用，写它时的现场已经不在了，这些条件必须和代码一起由人补齐并写明。**能跑通一次的程序还不能直接当作技能，适用范围必须写明并经过检查。**本实验不让这条技能去处理持笔暂停，怎样修改或扩展它留到第 8 章处理。

## 3　写明条件，打包入库，换一支笔再用

既然这种做法只适用于夹爪已空的滑落现场，这个条件应该写在哪里，由谁检查？如果只写在给大模型看的文字里，大模型仍可能在笔留在夹爪里时错误调用。凡是能用代码判断的条件，都应交由代码在调用前核验把关，这就是**前置条件**。

Harness 会把当前进度摘要 `state` 交给前置条件表达式，其中 `state["holding_pen"]` 标明夹爪里此刻有没有笔。先看默认放行的写法 `before = "True"` 在三种现场状态上的校验结果（三种现场的 `state` 已随录制保存，校验时无需重跑仿真）。

```python
before = "True"
lab7.check(before)
```

```text
前置条件检验：True
现场		holding_pen	判断	预期
紫色笔途中滑落	False		允许	允许
上层失去连接	True		允许	拒绝
换到蓝笔滑落	False		允许	允许
结论：存在与预期不符的现场，请收紧前置条件。
```

`True` 把三种现场全放行了，连紫色笔仍留在夹爪里的“上层失去连接”现场也在其中。现在把这一行改成要求夹爪为空的表达式 `not state["holding_pen"]`，再校验一次。


```python
before = 'not state["holding_pen"]'
lab7.check(before)
```

```text
前置条件检验：not state["holding_pen"]
现场		holding_pen	判断	预期
紫色笔途中滑落	False		允许	允许
上层失去连接	True		拒绝	拒绝
换到蓝笔滑落	False		允许	允许
结论：三个现场均符合预期。
```

两次滑落允许执行，持笔暂停被拒绝。带着这行前置条件，重新在持笔暂停现场尝试运行同一段程序，观察机械臂还会不会动作、门控还会不会被触发。


```python
guarded = lab7.start("stall")
guarded.run(code, precondition=before)
```

```text
上层失去连接  蓝笔已收进笔盒，翻转紫色笔时上层失去连接 8 秒，有效期到期后机械臂停在半空，紫色笔仍留在夹爪里。
前置条件 not state["holding_pen"] 不成立，拒绝执行（工具调用 0 次，仿真推进 0.00 秒，紫色笔仍留在夹爪里）
```

前置条件在调用程序之前就把请求拦下了：工具调用 0 次，仿真时钟推进 0.00 秒，紫色笔仍稳稳留在夹爪里。记住这里的一条边界：`not state["holding_pen"]` 只排除了夹爪持笔这一种情况，并不代表程序在其他一切场合都适用。

前置条件拦住了不该开始的执行。在放行的现场里，程序返回了 `"stored"`，Harness 就能直接相信三支笔都收好了吗？返回值只是程序自己的判断。按照[理论 7.3 节](../../theory/chapter-07.md#sec-7-3)，程序返回 `"stored"` 以后，Harness 还要自动核对三项**后置条件**：三支笔的 `store` 都返回过 `released`，夹爪里没有笔，且再次调用 `look` 确认桌上已无剩余笔。对第 1 步的运行结果核对一遍。


```python
bump.show("after")
```

```text
后置条件核对（程序返回 stored → 核对后 通过）
  1. 三支笔的 store 均返回 released：通过（全部已返回）
  2. 夹爪已空：通过（夹爪为空）
  3. 复拍桌面确认无剩余笔：通过（桌上无剩余笔）
```

三项全部通过。这三项里第一项不能省：如果只看桌面，一支被碰出相机画面的笔也会让桌面看起来空无一物（可以在选做第 1 项里用伪造的 `look` 返回值亲手验证）。同时也要分清后置条件和独立评分核验的界限：后置条件依据工具返回和观测，`released` 只说明夹爪已松开抬起，笔究竟有没有落到盒底，依然只能由独立评分器核对。

现在把第 1 步已经跑通并经过独立评分核验的恢复程序，连同清单、给大模型看的说明文件以及刚才由人补齐的前置与后置条件整理成一个**技能包**，再运行对应[理论 7.4 节](../../theory/chapter-07.md#sec-7-4)的四层入库检查。

```python
skill = lab7.save(code, before)
lab7.admit(skill, bump=bump, stall=guarded)
```

```text
已生成技能包：recover-after-slip/（当前状态：试用）
  ├── SKILL.md        说明文件（名称、描述与使用方法）
  ├── manifest.json   清单（版本、机型、依赖、前置与后置条件）
  ├── recover.py      恢复程序（大模型原稿，不手工修改）
  └── records/        验证记录（尚未通过入库检查）
描述：笔从夹爪滑落到桌面以后，重新收好这支笔，再按顺序收完其余的笔。夹爪是空的时候使用，夹爪里还有笔时不要使用。
四层入库检查
  第 1 层 完整：通过，SKILL.md、manifest.json、recover.py 齐全，语法通过
  第 2 层 依赖：通过，适用 r17a，依赖工具 look、store、resume 均已提供
  第 3 层 试运行：通过，紫色笔滑落 3/3 落底且后置条件通过；连接中断被前置条件拒绝（0 次调用）
  第 4 层 回归：通过，无中断连收提供本技能，3/3 落底、红笔最后收、未误调技能
状态变化：试用 → 已验证（摘要 3cd0f3acb4fee253）
```

![技能包经过四层入库检查由试用变为已验证的流程](./figs/experiment-07/admission_flow.svg)

图 4　技能包结构、四层入库检查与状态流转。四层全部通过后写入含内容摘要值的验证记录，状态由试用变为已验证，后续若改代码却未重新验证，状态会自动退回试用。

这条入库的 `recover-after-slip` 属于[理论 7.1 节](../../theory/chapter-07.md#sec-7-1)的**可执行技能**：既有给大模型读的说明文件，又带有实际执行动作的代码，提供给大模型时就是一个经过门控与前置条件把关的工具（区别于只有文字步骤、每步仍由大模型自行调用工具的**文本技能**）。验证记录写在输出目录的副本里，不会改动仓库原文件。如果想对照看看真机场景里的技能说明如何交代执行步骤、检查项与停止条件，可以参考 [Unitree RobotSkills 的马克笔分拣技能说明](https://github.com/unitreerobotics/unitree_robotskills/tree/792580f049a14448b479454ad314b259b59c9167/skills/r17a-marker-sort)。

::: details 查看技能包中的 SKILL.md 与 manifest.json 全文
`SKILL.md`：

```markdown
---
name: recover-after-slip
description: 笔从夹爪滑落到桌面以后，重新收好这支笔，再按顺序收完其余的笔。夹爪是空的时候使用，夹爪里还有笔时不要使用。
---
1. 调用前先由 Harness 核对前置条件 `not state["holding_pen"]`，确认夹爪已空。
2. 调用 `recover_after_slip(pen, rest)`，依次查看现场、重新抓取滑落的笔并收完其余待收的笔。
3. 程序返回 `"stored"` 后由 Harness 自动核对三项后置条件；任一项不成立或中途再次停下时，停止并如实汇报。
```

`manifest.json`：

```json
{
  "id": "recover-after-slip",
  "version": "1.0.0",
  "robots": [
    "r17a"
  ],
  "requires": [
    "look",
    "store",
    "resume"
  ],
  "records": "records/",
  "entry": {
    "tool": "recover_after_slip",
    "file": "recover.py",
    "function": "recover",
    "parameters": {
      "type": "object",
      "properties": {
        "pen": {
          "type": "string",
          "enum": [
            "蓝笔",
            "红笔",
            "紫笔"
          ],
          "description": "刚才滑落没收好的那支笔"
        },
        "rest": {
          "type": "string",
          "description": "其余待收的笔，按顺序用顿号隔开，例如“红笔”"
        }
      },
      "required": [
        "pen",
        "rest"
      ]
    },
    "returns": "stored、not_stored 或 unknown"
  },
  "scope": {
    "precondition": "not state[\"holding_pen\"]",
    "hold_condition": "由控制层在 store 内部每 2 毫秒核对夹爪开度与跟踪偏差",
    "postconditions": [
      "三支笔的 store 均返回过 released",
      "夹爪已空（holding_pen 为 False）",
      "结束前调用 look 确认桌上无剩余笔"
    ],
    "resources": [
      "机械臂与夹爪",
      "桌上剩余马克笔与笔盒空位"
    ],
    "limit_seconds": 90,
    "on_failure": "返回 not_stored 或 unknown，并记录停下原因与各次调用返回",
    "on_stop": "在两次工具调用之间停止；若控制层正在执行 store，按实验 6 的规则减速停下"
  }
}
```
:::

把这条技能写明的各项约定对应回[理论表 7.2](../../theory/chapter-07.md#sec-7-3)，就能看清每一道关由谁在什么时候把关。

| 约定项 | 本技能的内容 | 谁在什么时候检查 |
|---|---|---|
| 适用机型与依赖 | `r17a`，依赖 `look`、`store`、`resume` | Harness 读取技能库时按清单筛选 |
| 前置条件 | `not state["holding_pen"]` | Harness 在调用技能代码前计算 |
| 执行期间的条件 | 夹爪开度与跟踪偏差检查 | 控制层在 `store` 内部每 2 毫秒核对（沿用实验 6） |
| 后置条件 | 三支笔的 `store` 均返回过 `released`、夹爪已空、再调用 `look` 确认桌上无剩余笔 | Harness 在程序返回 `"stored"` 后自动核对 |

四层检查全部通过，状态变为**已验证**。现在切换到一个入库检查未覆盖的新现场验证复用：这次先收好了紫色笔，机械臂翻转蓝笔时同样被碰偏，蓝笔滑落到桌面、夹爪为空。此时工具列表里多出了 `recover_after_slip`，大模型读到的只有 `SKILL.md` 里的名称和描述，38 行代码本身不会放进输入（对应[理论 7.2 节](../../theory/chapter-07.md#sec-7-2)**渐进式披露**的第一阶段）。看大模型会不会选用这条技能。


```python
again = lab7.start("bump", first="紫笔")
again.run(skill=skill)
again.score()
```

```text
换到蓝笔滑落  紫色笔已收进笔盒，翻转蓝笔时被外力碰偏，蓝笔滑落到桌面，夹爪是空的。
模型选用  recover_after_slip(pen=蓝笔, rest=红笔)（等待 2.18 秒，1,247 tokens）
1  store(蓝笔) → released，16 号位
2  store(红笔) → released，19 号位
3  look() → 桌上无剩余笔（后置条件通过）
独立评分核验
组别		返回		落底	红笔末	原笔稳	实符
7/skill		stored		3/3	是	是	一致
```

<div style="width:min(100%,480px,54vh);margin:0 auto;container-type:inline-size">
<video controls playsinline preload="metadata" width="768" height="752" style="display:block;width:100%;height:auto;height:calc(100cqw * 47 / 48 + 54px);object-fit:contain;object-position:center top;background:#202529;border-radius:8px" src="./figs/experiment-07/reuse_blue.mp4" aria-label="蓝笔滑落后，大模型选用已验证技能、由机械臂完成恢复并由 Harness 复拍确认的回放">如果无法播放回放，请对照动作记录。</video>
</div>

图 5　换到蓝笔滑落后复用技能的执行回放。大模型读完名称和描述即选用 `recover_after_slip(pen=蓝笔, rest=红笔)`，前置条件通过后由技能代码控制机械臂依次收好蓝笔和红笔，最后由 Harness 自动执行 `look()` 再次拍照确认。

系统只向大模型发了 1 次请求（等待 `2.18 秒`，消耗 `1,247 tokens`），大模型就选中 `recover_after_slip` 并传入滑落的 `蓝笔` 与剩余的 `红笔`。因为写程序时把颜色留作了参数，同一段代码顺利收好蓝笔和红笔，满足三项后置条件并通过独立评分核验。

最后把逐次调用工具、当场写出程序和调用已入库技能三种做法汇总对照（前两种录自紫色笔途中滑落，第三种录自换到蓝笔滑落，两个现场仅收笔顺序与滑落的笔不同，仿真总时长因调用技能多一次后置条件拍照而不作直接比较）。


```python
lab7.summary()
```

```text
做法		请求	等待 s	调用	落底	模型用量（入/出）
逐次调用工具	4 次	5.52	3 次	3/3	3,890（3,728 / 162）
当场写出程序	1 次	5.18	2 次	3/3	1,438（998 / 440）
调用已入库技能	1 次	2.18	2 次	3/3	1,247（1,168 / 79）
```

![三种恢复做法的等待时间与模型用量对照](./figs/experiment-07/summary.svg)

图 6　三种做法的等待时间与输入输出 token 分布对照。当场写出程序将请求压到 1 次，但 440 个输出 token 拉长了等待时间。调用已入库技能只输出 79 个 token，等待时间降到 `2.18 秒`。

两个滑落现场各录了一次，滑落的笔也不同，秒数只说明大概量级。后两种做法的等待时长差主要来自输出长短（`440` 对 `79` 个输出 token），而且相对两次抓放四十多秒的动作耗时，等待模型只占小头。表里还有一处更重要的差别：调用已入库技能时，运行的是检查过的同一段代码（对应[理论 7.1 节](../../theory/chapter-07.md#sec-7-1)“每次的做法也相同”）。如果每次都让大模型当场重写，从同一份提示词录下的 10 段恢复程序就能看出，各次写出的调用步骤并不一致，重新生成本身也要承担变动风险。

## 小结

把同一段恢复程序在三种现场上的结局和各道检查排在一起，全章的脉络一目了然。

| 现场 | 直接跑程序 | 加上前置与后置条件并入库后 | 物理事实（评分器） |
|---|---|---|---|
| 紫色笔途中滑落 | `stored`，3/3 落底 | 前置条件放行 → 执行 → 后置条件三项通过 | 3/3 落底，红笔最后收 |
| 上层失去连接 | 两次 `store` 被拒，返回 `not_stored` | 前置条件拒绝，0 次工具调用，机械臂不动 | 紫色笔仍在夹爪，红笔未收 |
| 换到蓝笔滑落 | —（留作复用验证） | 大模型一次请求选用技能 → 执行 → 后置条件通过 | 3/3 落底，红笔最后收 |

本实验里，大模型写的程序先后有两种用法。第 1 步是当场写、当场用，省了多轮往返，但下次还要重新写。第 3 步是把经过检验的一段留下来，以后凭名称和描述直接调用。从前一种走到后一种，差的就是把适用范围写明、把能用代码判定的前置和后置条件交给 Harness 检查，再把这段程序连同说明、清单和验证记录打成技能包，通过四层入库检查。

最后明确本实验的四条边界。第一，主线回放的代码随仓库保存并经人工审阅，选做虽支持在线模式并在无密钥、限时长与限内存的受限子进程里运行新代码，但这只是教学级隔离，生产环境运行来源不明的代码仍需要容器或虚拟机级沙箱。第二，当前前置条件只排除了夹爪持笔这一种情况，后置条件也不能代替独立评分器确认笔是否落底。第三，在上层失去连接的现场，运行停在拒绝执行这一步，任务并没有完成，不能说成技能处理好了这种中断。第四，本实验的技能库里只有一条技能，入库验证也只做了一次试运行加一次回归（实际部署通常需要更多轮次），多条技能怎样检索、大的技能库怎样维护暂不展开，全部结论也只适用于当前仿真布局和这两种中断。

这条技能守住了自己的适用范围，遇到持笔暂停时会直接拒绝执行，但以后在实际使用中还会出现新的失败，也可能需要扩展能力。到那时该改技能代码，还是改工具说明和提示词？改完以后怎样确认原来能完成的任务表现没有变差？[下一章](../../theory/chapter-08.md)介绍怎样根据失败记录提出修订，并比较新旧版本决定保留还是回滚。

## 延伸实验（选做）

下面提供 3 项选做练习，默认全部离线运行，无需配置密钥。展开折叠块后，把代码复制到新单元格即可执行。直接运行整个 Notebook 只会执行前面的离线主线。

::: details 1. 试探受限运行环境的拦截边界，并验证省略后置条件会漏检什么（本地运行 · 0 tokens）
第一段准备了 8 段越界或出错的小程序（`import os`、访问 `__class__`、死循环、调用禁用工具 `finish`、给 `store` 多传不允许的额外参数 `limit_s`、除零报错、非法返回值、空代码），运行前可以先猜各自会在语法检查、工具白名单还是运行期被拦下，再依次交给由这三道防线组成的受限运行环境对照输出核实。第二段模拟一支笔掉出相机视野、对它的 `store` 调用从未返回过 `released`，测试代码却让假 `look` 返回空桌面的情况，对比省略第 1 项与完整三项后置条件的差别。

```python
lab7.probe_sandbox()
lab7.probe_postcondition()
```

可以看到，语法检查、循环步数上限和参数校验能拦住常见越界与死循环，三项后置条件缺一不可。不过在生产环境里，运行来源不明的代码仍需要容器或虚拟机级别的操作系统隔离。
:::

::: details 2. 改动技能包，看状态和筛选结果怎样变化（本地运行 · 0 tokens）
在输出目录的技能包副本上依次做四项测试：改动 `recover.py` 的一行注释、删除验证记录文件、把 `manifest.json` 的适用机型改成其他机器人，最后在改动代码后重新运行四层入库检查。每次改动后都调用 `harness.skills.load` 重新读取技能库，观察内容摘要校验怎样自动把未重新验证的技能退回“试用”状态，使技能库停止向大模型提供它。

```python
lab7.probe_skill_lifecycle(skill)
```

这直接对应[理论 7.4 节](../../theory/chapter-07.md#sec-7-4)的管理规定：技能修改后旧的验证记录不再算数，必须重新验证才能恢复为已验证，且状态按版本和机型分别记录。
:::

::: details 3. 横向对照 10 段录好的恢复程序，或切到在线模式现场写并打包一条新技能（录制回放 0 tokens / 可切到在线模式）
先不联网，展开查看录制阶段 `glm-5.3-flash` 在同一提示下写出的全部 10 段程序在三个现场上的完整成绩，以及加上前置条件 `not state["holding_pen"]` 后的拦截结果（也可以换成自己写的表达式再测）。

```python
lab7.show_all_programs('not state["holding_pen"]')
```

如果想让自己的在线大模型从零现场写一段新的恢复程序，再把这段程序放进真实 500 Hz 仿真里运行并打包成技能复用，将 `experiments/.env.example` 复制为 `experiments/.env` 并填入 API 密钥，在 `experiments/providers.json` 中确认模型条目，再运行下方代码。实验脚本每次发请求前都会先在终端预告预计输入的 token 数。大模型写完代码后，脚本会先打印全文供你审阅，再交给无密钥、限时长与限内存的受限子进程执行。

```python
live = lab7.start("bump", mode="live")
live_code = live.program()                     # 1. 在线写程序并打印全文（先读代码再运行）
live.run(live_code)                            # 2. 在无密钥受限子进程里运行真实仿真
live.score()                                   # 3. 独立物理评分核验

live_skill = lab7.save(live_code, 'not state["holding_pen"]')
lab7.admit(live_skill, bump=live)              # 4. 四层入库检查
live_again = lab7.start("bump", first="紫笔", mode="live")
live_again.run(skill=live_skill)               # 5. 让在线模型在蓝笔滑落现场自己选用刚入库的技能
live_again.score()
```

注意：这 10 段录好的恢复程序均出自同一个模型与同一份提示词，结论只适用于当前仿真布局与这两种中断。
:::

