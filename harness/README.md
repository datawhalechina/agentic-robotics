# 机器人智能体 Harness 框架库

本目录是跨机器人、跨场景共用的 **Harness** 核心框架库，由 SO-101 仿真、R1-7A 仿真以及后续真机实战共同调用。全库仅依赖 Python 3.12 标准库，可通过仓库根目录的 [`pyproject.toml`](../pyproject.toml) 以可编辑模式安装：

```bash
python -m pip install -e .
```

## 模块说明

| 模块 | 职责 |
|---|---|
| `tool.py` | 工具定义（`Tool`）与统一调用入口（`call`） |
| `gate.py` | 按工具定义核对名称、参数与取值范围的入口门控 |
| `loop.py` | 编排主循环、单步效果核查与结束前确认 |
| `decide.py` | 代码编排、大模型编排与录制回放等决策接口 |
| `record.py` | 回合执行记录读写（`Record` / JSONL） |
| `state.py` | 环境状态账本、来源/时效与作废标记（`State`） |
| `view.py` | 每轮发给大模型的上下文视图筛选（`select`） |
| `lower.py` | 高频下层控制抽象、有效期与中途停止协议（`Lower`） |
| `skills.py` | 技能包解析、内容摘要、筛选、渐进式披露与入库状态校验 |
| `chat.py` | 兼容 OpenAI 对话补全接口的轻量客户端（自动查找根目录或 `experiments/` 下的 `.env` 与 `providers.json`） |
