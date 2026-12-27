# 获取 AMD Token Factory 的 API 密钥（可选）

如果想在线调用大模型，可以使用 AMD Token Factory 提供的免费额度。已有其他服务商的 API 密钥，或打算重放教程提供的调用记录，都可以跳过这篇指南。

## 获取 API 密钥

1. 登录 [AMD AI 开发者计划](https://developer.amd.com.cn/login?returnUrl=)，打开 [Token Factory](https://developer.amd.com.cn/radeon/tokenfactory)。
2. 在页面上方的“积分兑换”区域查看今天已用的额度和每日上限。使用免费基础档即可，无需开启积分兑换。免费额度每天按北京时间零点重置。
3. 找到“您的 API 密钥”卡片，点击 **API 密钥** 这一行的“复制”按钮。请保留密钥开头的 `rc-`。上一行的“复制”按钮复制的是接口地址。

请妥善保管密钥，不要将它写进 Notebook、发到群里或提交到 Git 仓库。

## 选择模型

**同一把密钥可以调用平台上的多个模型，无需逐个申请。** 本教程建议使用 [GLM-5.3-Flash](https://amd-aim.github.io/radeon-cloud-docs/models/glm-5-3-flash/)。

点击模型卡片，查看弹窗中的 `Model` 字段。配置时请使用这个字段里的名称。

下表列出了本教程测试过的四个模型。切换模型时，只需修改下方配置中 `"amd"` 的 `model` 和 `settings`。即使使用相同的种子，模型每次给出的动作也可能不同。

| 模型（`model`） | 建议的 `settings` | 仿真实测结果（Task03–Task06） |
| --- | --- | --- |
| `GLM-5.3-Flash` | `{"temperature": 0, "max_tokens": 4096, "reasoning_effort": "low"}` | 曾通过全部四个任务。另一次复测中，Task03 误报完成，Task04 至 Task06 通过独立评分。 |
| `Qwen4-35B-A3B` | `{"temperature": 0, "max_tokens": 4096, "reasoning_effort": "none"}` | 除 Task04 外均通过，用量约为 GLM-5.3-Flash 的四分之一。 |
| `DeepSeek-V4.1-Flash` | `{"temperature": 0, "max_tokens": 4096}` | Task03、Task04 表现稳定。Task05、Task06 有时会反复查询，直到用完允许的调用次数。 |
| `DeepSeek-V4-Flash` | `{"temperature": 0, "max_tokens": 4096}` | 响应较慢，在种子 2 的叠积木任务中未能完成叠放。 |

此前测试的 13 个仿真回合共消耗约 0.09 pts。实际用量取决于模型、输入长度和调用次数，可以在[积分与用量](https://developer.amd.com.cn/radeon/activity)页面查看。

<details>
<summary>在本教程中配置密钥和模型</summary>

在运行 Notebook 的电脑或 AUPCloud 环境中，打开仓库的 `experiments` 目录。

1. **保存密钥。** 如果还没有 `.env`，将 `.env.example` 复制为 `.env`。如果文件已存在，保留原有内容。在 `.env` 中添加或更新下面这一行，把等号右侧替换为复制的完整密钥。

   ```dotenv
   AMD_RC_API_KEY=rc-你的密钥
   ```

   如果 JupyterLab 没有显示隐藏文件，可以在终端进入 `experiments` 目录，运行 `ls -a` 查看。使用旧版仓库时，请确认 [Git 忽略规则](../../experiments/.gitignore)中包含 `.env`。

2. **设置默认模型。** 程序默认使用 [providers.json](../../experiments/providers.json) 中的第一家服务商。把下面这段配置插入文件开头的 `{` 之后，保留末尾的逗号和原有配置。`key` 填环境变量名，密钥本身只保存在 `.env` 中。

   ```text
     "amd": {
       "url": "https://developer.amd.com.cn/radeon/api/v1/chat/completions",
       "model": "GLM-5.3-Flash",
       "key": "AMD_RC_API_KEY",
       "settings": {"temperature": 0, "max_tokens": 4096, "reasoning_effort": "low"}
     },
   ```

</details>

有关可用模型、用量和请求限制的说明，请参阅 [AMD Token Factory 官方文档](https://amd-aim.github.io/radeon-cloud-docs/guides/token-factory/)。

## 在 Notebook 中试跑

保存上面的 `.env` 和 `providers.json` 后，回到对应任务的选做单元就能在线调用大模型，不会覆盖主线的预录重放结果：

- **Task03（[task03.ipynb](./task03.ipynb)）**：把文末选做单元顶部的 `RUN_LIVE_MODEL = False` 改为 `True` 后运行，程序会让模型在种子 2 上跑一轮叠积木，并打印调用次数和独立评分。
- **Task04–Task06**：打开各篇文末的选做单元，取消带 `model` 参数那几行前的注释后运行。
- 如果改跑新版随章教程 `experiments/so101/03..07.ipynb`，同一套配置文件同样适用。

## 常见问题

### 程序提示“没有密钥，环境变量 AMD_RC_API_KEY 是空的”

确认你编辑的是 `experiments/.env`，文件名末尾没有 `.example` 或 `.txt`。密钥不要加引号。程序会优先读取已有的同名环境变量。如果之前设置过这个变量，请检查它的值是否已更新，必要时重新启动 JupyterLab。

### 出现 HTTP 404 或 model_not_found

检查接口地址是否包含 `/radeon/api/v1/chat/completions`，再核对模型卡片中的 `Model` 字段。例如，列表中显示的名称可能是 `DeepSeek-V4.1-Flash-1017`，点开卡片后，`Model` 字段里写的却是 `DeepSeek-V4.1-Flash`。配置时请用后者。

### 响应很慢，或者回复正文为空

先看执行记录中有没有工具调用。模型直接调用工具时，回复正文可以为空。如果既没有正文也没有工具调用，再检查 `max_tokens` 和 `reasoning_effort`。

[GLM-5.3-Flash](https://amd-aim.github.io/radeon-cloud-docs/models/glm-5-3-flash/) 支持 `low`、`medium` 和 `high`，不支持 `none`。本教程建议先用 `low`。[Qwen4-35B-A3B](https://amd-aim.github.io/radeon-cloud-docs/models/qwen4-35b-a3b/) 可以用 `none` 关闭思考。

### 出现 HTTP 429 或连接超时

`429` 可能与请求频率、并发数或每日额度有关。先查看剩余额度。额度用完后，需要等到北京时间次日零点重置。如果仍有额度，暂停其他同时运行的请求，稍后再试。能看到响应头时，按 `Retry-After` 指定的时间等待。详见 [AMD 的请求限制说明](https://amd-aim.github.io/radeon-cloud-docs/api/rate-limits/)。

连接超时时，检查运行 Notebook 的机器能否访问 `developer.amd.com.cn`。如果使用 AUPCloud，请检查云端环境的网络连接。
