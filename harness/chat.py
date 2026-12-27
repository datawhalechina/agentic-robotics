"""大模型的调用：向服务商发一次请求，取回文字和工具调用。

这里只说“对话补全”（chat completions）这一种接口格式，只用 Python 的标准库。
一家服务商是 providers.json 里的一段：地址 url，模型的名称 model，存放密钥的环境变量 key，另外几项设置 settings。
密钥写在仓库根目录或 experiments 目录下的 .env 文件里，或者放在环境变量里。
这是完整版，实验 3 讲的是这里的全部内容。
"""
import json
import os
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]   # 仓库根目录
WAITS = (2, 5, 10)                           # 请求失败以后等几秒再试，一共重试三次


def _find_config(name):
    for base in (ROOT, ROOT / "experiments"):
        candidate = base / name
        if candidate.exists():
            return candidate
    return ROOT / "experiments" / name


def load():
    """读入服务商的配置和密钥。用的是 providers.json 里的第一段。"""
    env = _find_config(".env")
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            name, mark, value = line.partition("=")
            if mark and not name.startswith("#"):
                os.environ.setdefault(name.strip(), value.strip())
    providers = json.loads(_find_config("providers.json").read_text(encoding="utf-8"))
    return next(iter(providers.values()))


def chat(messages, tools, config):
    """发一次请求。返回大模型回复的文字 text、它给出的调用 calls 和这次请求用的秒数 seconds。"""
    key = os.environ.get(config["key"])
    if not key:
        raise RuntimeError(f"没有密钥，环境变量 {config['key']} 是空的")
    body = {"model": config["model"], "messages": messages, "tools": tools, **config.get("settings", {})}
    request = urllib.request.Request(config["url"], json.dumps(body).encode(),
                                     {"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    for wait in (*WAITS, None):
        start = time.time()
        try:
            with urllib.request.urlopen(request, timeout=120) as reply:
                message = json.load(reply)["choices"][0]["message"]
            break
        except OSError as error:   # 连不上、超时，或者服务商返回了错误
            if wait is None:
                raise RuntimeError(f"请求失败：{error}")
            time.sleep(wait)
    calls = []
    for item in message.get("tool_calls") or []:
        arguments = item["function"]["arguments"]
        if isinstance(arguments, str):   # 有的服务商把参数写成一段 JSON 文字
            try:
                arguments = json.loads(arguments)
            except ValueError:
                pass
        calls.append({"name": item["function"]["name"], "arguments": arguments})
    return {"text": message.get("content") or "", "calls": calls, "seconds": round(time.time() - start, 2)}
