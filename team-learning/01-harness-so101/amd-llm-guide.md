# 接入 AMD 免费大模型（可选）

本路线的 **Task01–Task02 不需要大模型**，**Task03–Task06 的主线和打卡都可以用预录记录离线跑通**，不配密钥也能完成全部任务。如果想在 Task03 起让真实大模型在线指挥机械臂，可以接入 **AMD Radeon Cloud Token Factory**。基础档每天有免费额度，北京时间 00:00 刷新。

> 提醒：使用 AMD 平台页面或接口时，电脑开启代理可能导致页面无响应或连接超时。遇到无法连接的情况，先关闭代理，或将 `developer.amd.com.cn` 设为直连。

---

## 第一步：获取 `rc-` 开头的 API 密钥

1. 打开 [AMD AI 开发者计划登录页](https://developer.amd.com.cn/login?returnUrl=)，用手机号、邮箱验证码或微信扫码注册登录（平台限制一人一号）。
2. 登录后访问 [Token Factory 页面](https://developer.amd.com.cn/radeon/tokenfactory)（或在云控制台顶部导航点击 **TOKEN FACTORY**）。
   - 如果新账号积分为 0 且页面提示「先兑换任意额度的积分，再创建 API 密钥」，点击右上角头像进入 [账户设置页](https://developer.amd.com.cn/radeon/settings) 就能看到自动生成的 API 密钥，随后刷新 Token Factory 页面就会显示免费额度。如需额外兑换积分，可在中文站把开发者积分兑换为算力券并充进 [积分与用量页](https://developer.amd.com.cn/radeon/activity)（操作细节见 [Token Factory 官方文档](https://amd-aim.github.io/radeon-cloud-docs/guides/token-factory/)）。
3. 在「您的 API 密钥」卡片里点击 **显示密钥** 并复制以 `rc-` 开头的密钥（不要把密钥发到群里或提交到 Git 仓库）。
4. 页面上的 **积分兑换** 开关保持关闭就行。实测跑完 13 个完整的叠积木和传送带仿真回合合计只用约 `0.09 pts`，基础免费档（1 pt/天，新用户活动期 5 pts/天）每天够跑上百个回合。

---

## 第二步：写入配置文件（AUPCloud 与本地通用）

在仓库的 `experiments/` 目录下改两处文件，主程序 `experiments/harness/chat.py` 会直接读取，不需要改代码。

### 1. 写入密钥

把 `experiments/.env.example` 复制为 `experiments/.env`（这个文件已被 `.gitignore` 忽略，不会上传到 Git），在末尾加一行：

```bash
AMD_RC_API_KEY=rc-你的密钥
```

### 2. 配置首选模型

打开 `experiments/providers.json`，在最前面加一段 `"amd"` 配置（`chat.py` 默认读取第一段）。在 Task03–Task06 真实仿真回合中，**`GLM-5.3-Flash`** 全部通过且最快（单个回合约 25 秒），推荐作为默认配置：

```json
{
  "amd": {
    "url": "https://developer.amd.com.cn/radeon/api/v1/chat/completions",
    "model": "GLM-5.3-Flash",
    "key": "AMD_RC_API_KEY",
    "settings": {"temperature": 0, "max_tokens": 4096, "reasoning_effort": "low"}
  },
  "glm": {
    "url": "https://open.bigmodel.cn/api/paas/v4/chat/completions",
    "model": "glm-5.3-flash",
    "key": "GLM_API_KEY",
    "settings": {"temperature": 0, "max_tokens": 1024, "thinking": {"type": "disabled"}}
  }
}
```

如果想换用平台上的其他免费模型，只改 `model` 和 `settings` 两行即可。以下是四个实测模型的对比（均使用独立评分器核验）：

| 模型（`model` 必填值） | 建议 `settings` | 实测表现（Task03–Task06） |
| --- | --- | --- |
| `GLM-5.3-Flash`（推荐） | `{"temperature": 0, "max_tokens": 4096, "reasoning_effort": "low"}` | Task03 到 Task06 全部通过，单个回合约 25 秒（Task04 种子 16 较复杂，约 2 分钟） |
| `Qwen4-35B-A3B` | `{"temperature": 0, "max_tokens": 4096, "reasoning_effort": "none"}` | 额度消耗极低（约为上者四分之一），除 Task04 外全部通过 |
| `DeepSeek-V4.1-Flash` | `{"temperature": 0, "max_tokens": 4096}` | Task03、04 表现稳定，Task05、06 偶发反复查询直至触达轮数上限 |
| `DeepSeek-V4-Flash` | `{"temperature": 0, "max_tokens": 4096}` | 响应较慢且种子 2 叠放失败，不建议作为默认 |

---

## 第三步：在 Notebook 里试跑真实大模型

保存上面两个文件后，回到对应 Notebook 运行选做格就能调用真实大模型，不会覆盖主线的预录重放结果：

- **Task03（[task03.ipynb](./task03.ipynb)）**：把 `[选做]` 格顶部的 `RUN_LIVE_MODEL = False` 改为 `True` 后运行，程序会让真实大模型在种子 2 上跑一轮叠积木，并打印调用次数和独立评分。
- **Task04–Task06**：打开各篇文末的 `[选做]` 代码格，取消带 `model` 参数那两行的注释后运行（例如 Task06 的移动传送带任务：`run.py --robot gripper --task belt --seed 3 --latency 1 --decide model`）。

---

## 常见问题

1. **报错 `HTTP 404` 或 `model_not_found`**
   通常是因为照抄了网页模型卡片上的日期后缀（例如把 `DeepSeek-V4.1-Flash` 写成了 `DeepSeek-V4.1-Flash-1017`）。点开模型卡片弹窗，以弹窗里标注的 `Model` 字段为准。
2. **报错 `没有密钥，环境变量 AMD_RC_API_KEY 是空的`**
   确认已新建 `experiments/.env`（不要直接改 `.env.example`），密钥等号两侧不要留多余空格或引号，保存文件后重新运行代码格。
3. **响应很慢，或者模型返回空内容**
   检查 `settings` 里是否漏写了 `reasoning_effort`。实测 `GLM-5.3-Flash` 漏写或写成 `"none"` 时会进入长思考并把输出长度用完，导致正文为空，必须写 `"low"`。使用 `Qwen4-35B-A3B` 时则写 `"none"` 关闭默认思考。
4. **报错 `HTTP 429` 或连接超时**
   `429` 表示触发了每分钟请求上限，等 1 分钟再重跑即可。连接超时请先检查是否开启了电脑代理。
