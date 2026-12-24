"""R1-7A model client: OpenAI-compatible chat completions with token usage and vision."""
import json
import os
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WAITS = (2, 5, 10)


def load(provider=None, *, vision=False):
    """Load provider config from experiments/providers.json and keys from .env."""
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            name, mark, value = line.partition("=")
            if mark and not name.startswith("#"):
                os.environ.setdefault(name.strip(), value.strip())
    providers = json.loads((ROOT / "providers.json").read_text(encoding="utf-8"))
    if provider:
        return providers[provider]
    if vision:
        for key in ("glm-vision", "vision"):
            if key in providers:
                return providers[key]
    return next(iter(providers.values()))


def estimate_tokens(messages, tools=None):
    """Rough pre-call input token estimate for live-mode preview."""
    text_chars = 0
    images = 0
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, str):
            text_chars += len(content)
        elif isinstance(content, list):
            for part in content:
                if part.get("type") == "text":
                    text_chars += len(part.get("text") or "")
                elif part.get("type") == "image_url":
                    images += 1
    if tools:
        text_chars += len(json.dumps(tools, ensure_ascii=False))
    # Empirically calibrated on GLM mixed Chinese/JSON tool schemas + cropped box JPEG.
    return max(1, round(text_chars * 0.44) + images * 150)


def chat(messages, tools, config, *, settings_override=None):
    """Send one chat-completions request, returning text, calls, seconds and usage."""
    key = os.environ.get(config["key"])
    if not key:
        raise RuntimeError(f"没有密钥，环境变量 {config['key']} 是空的")
    settings = dict(config.get("settings", {}))
    if settings_override:
        settings.update(settings_override)
    body = {"model": config["model"], "messages": messages, **settings}
    if tools:
        body["tools"] = tools
    request = urllib.request.Request(
        config["url"],
        json.dumps(body).encode(),
        {"Authorization": "Bearer " + key, "Content-Type": "application/json"},
    )
    for wait in (*WAITS, None):
        start = time.time()
        try:
            with urllib.request.urlopen(request, timeout=120) as reply:
                payload = json.load(reply)
            break
        except OSError as error:
            if wait is None:
                raise RuntimeError(f"请求失败：{error}")
            time.sleep(wait)
    message = payload["choices"][0]["message"]
    calls = []
    for item in message.get("tool_calls") or []:
        arguments = item["function"]["arguments"]
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments)
            except ValueError:
                pass
        calls.append({"name": item["function"]["name"], "arguments": arguments})
    raw_usage = payload.get("usage") or {}
    usage = {
        k: int(raw_usage[k])
        for k in ("prompt_tokens", "completion_tokens", "total_tokens")
        if isinstance(raw_usage.get(k), int)
    }
    if "total_tokens" not in usage and "prompt_tokens" in usage and "completion_tokens" in usage:
        usage["total_tokens"] = usage["prompt_tokens"] + usage["completion_tokens"]
    result = {"text": message.get("content") or "", "calls": calls, "seconds": round(time.time() - start, 2)}
    if usage:
        result["usage"] = usage
    return result
