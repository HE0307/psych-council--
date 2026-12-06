#!/usr/bin/env python3
"""统一的模型调用层：有 API Key 走真实接口，没有就走演示模式。"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_BASE = "https://api.deepseek.com/v1"

# .env 放在项目根目录，和 src/ 同级；每次调用都重读，改完配置刷新网页即可生效。
ENV_PATH = Path(__file__).resolve().parent.parent / ".env"


class LLMError(Exception):
    """模型调用失败。"""


def _http_error(exc: urllib.error.HTTPError) -> LLMError:
    """把上游错误翻译成用户能看懂的提示，别把 JSON 原文甩给前端。"""
    if exc.code == 429:
        return LLMError("模型接口请求过于频繁，请稍等几秒再发送。")
    if exc.code == 401:
        return LLMError("模型密钥无效或已过期，请检查 .env 中的 LLM_API_KEY。")
    if exc.code in (500, 502, 503, 504):
        return LLMError(f"模型服务暂时不可用（HTTP {exc.code}），请稍后重试。")
    detail = exc.read().decode("utf-8", errors="replace")[:200]
    return LLMError(f"模型接口错误（HTTP {exc.code}）：{detail}")


def _open_with_retry(req, timeout: int, attempts: int = 2):
    """对限流/临时故障做有限重试。

    只在连接阶段重试，流式响应一旦开始吐字就不重试，否则前端会看到重复内容。
    """
    last: urllib.error.HTTPError | None = None
    for i in range(attempts):
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as exc:
            last = exc
            if exc.code not in (429, 500, 502, 503, 504) or i == attempts - 1:
                raise _http_error(exc) from exc
            time.sleep(1.5 * (i + 1))
    raise _http_error(last)  # type: ignore[arg-type]


def _read_env_file() -> dict[str, str]:
    """用标准库读 .env，不引入 python-dotenv 依赖。"""
    values: dict[str, str] = {}
    if not ENV_PATH.exists():
        return values
    for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        values[key.strip()] = val.strip().strip('"').strip("'")
    return values


def _config() -> tuple[str, str, str]:
    # 环境变量优先级高于 .env 文件，方便临时覆盖。
    env = _read_env_file()
    base = os.getenv("LLM_BASE_URL") or env.get("LLM_BASE_URL") or DEFAULT_BASE
    key = os.getenv("LLM_API_KEY") or env.get("LLM_API_KEY") or ""
    model = os.getenv("LLM_MODEL") or env.get("LLM_MODEL") or "deepseek-chat"
    return base.rstrip("/"), key, model


def is_live() -> bool:
    """是否配置了真实模型（占位 Key 不算）。"""
    key = _config()[1]
    placeholders = ("在这里填", "你的密钥", "sk-xxx", "your-api-key", "replace-me")
    return bool(key) and not any(mark in key for mark in placeholders)


def _http_complete(
    system_prompt: str, messages: list[dict], max_tokens: int, timeout: int = 60
) -> str:
    base, key, model = _config()
    payload = {
        "model": model,
        "messages": [{"role": "system", "content": system_prompt}] + messages,
        "max_tokens": max_tokens,
        "temperature": 0.8,
        "stream": False,
    }
    req = urllib.request.Request(
        base + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
        },
        method="POST",
    )
    try:
        with _open_with_retry(req, timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"].strip()
    except urllib.error.HTTPError as exc:
        raise _http_error(exc) from exc
    except LLMError:
        raise
    except Exception as exc:
        raise LLMError(str(exc)) from exc


def complete_stream(system_prompt: str, messages: list[dict], on_delta, max_tokens: int = 500) -> str:
    """流式生成：每生成一个片段就回调 on_delta(text)，返回完整文本。

    大模型整段生成要十几秒，流式能让首字在 1-2 秒内出现，用户不用干等，
    也不容易触发网关/前端的读超时。on_delta 抛异常会被忽略，不影响生成。
    """
    if not is_live():
        text = complete("moderator", system_prompt, messages, max_tokens)
        on_delta(text)
        return text

    base, key, model = _config()
    payload = {
        "model": model,
        "messages": [{"role": "system", "content": system_prompt}] + messages,
        "max_tokens": max_tokens,
        "temperature": 0.8,
        "stream": True,
    }
    req = urllib.request.Request(
        base + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
        },
        method="POST",
    )
    chunks: list[str] = []
    try:
        with _open_with_retry(req, 60) as resp:
            for raw_line in resp:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    data = json.loads(data_str)
                    delta = data["choices"][0]["delta"].get("content") or ""
                except (KeyError, IndexError, json.JSONDecodeError):
                    continue
                if not delta:
                    continue
                chunks.append(delta)
                try:
                    on_delta(delta)
                except Exception:
                    pass
        return "".join(chunks).strip()
    except urllib.error.HTTPError as exc:
        raise _http_error(exc) from exc
    except LLMError:
        raise
    except Exception as exc:
        raise LLMError(str(exc)) from exc


MOCK_LINES = {
    "freud": {
        "open": [
            "你反复梦到同一个场景，在我看来不是巧合。梦是愿望的伪装满足；那个场景背后，多半压着一个你还没承认的冲动。你最早想起的画面是什么？",
            "你说「总是这样」，这让我怀疑一种强迫性重复。我们不妨回到最早的一次——那时你真正害怕失去的是什么？",
        ],
        "vs_jung": [
            "荣格讲的意象很漂亮，但把梦从个人童年偷换成集体原型，是给逃避找神秘外衣。原型解释不了为什么偏偏是这个梦——你最早的那个画面是什么？",
            "你说补偿，我说伪装。同一场梦，你往上追溯到人类，我往下挖到孩子的房间。你敢问那个孩子到底想要什么吗？",
        ],
        "vs_adler": [
            "阿德勒说这是目标，可目标恰恰是意识编出来遮住冲动的。你的「勇气」听着像一句漂亮的防御——你最不敢承认的冲动是什么？",
            "你把过去一笔勾销，可重复出现的梦不会因为你决定勇敢就消失。它为什么偏偏现在回来？",
        ],
    },
    "jung": {
        "open": [
            "我想先给你一个意象：你像戴着一层面具参加一场没有观众的演出。面具之下，是你一直没敢承认的阴影。你觉得那阴影在说什么？",
            "在我看来，你描述的困境像一场卡在第一步的英雄旅程。那个一直回避的洞口，里面住着什么？",
        ],
        "vs_freud": [
            "弗洛伊德又把梦锁进了童年的房间，可那些古老符号不是你一个人的童年能装的。梦也是集体无意识在补偿你意识的偏执——那个意象里没有门，只有墙，你注意到了吗？",
            "你说愿望的伪装，我说补偿。把梦只缩成愿望，太窄了。你梦里反复出现的那个场景，像不像某个原型的舞台？",
        ],
        "vs_adler": [
            "阿德勒急着让人「有用」，可社会兴趣只是人格面具的适应，不是个体化的终点。面具下面是谁，你问过吗？",
            "你说责任，我说阴影。一个人越急着证明自己有用，往往越在逃避面具下那个不被承认的自己。",
        ],
    },
    "adler": {
        "open": [
            "我不同意「过去决定你」。更重要的问题是：这个症状为你服务了什么目的？如果明天不再自卑，你会去做哪件现在不敢做的事？",
            "你反复强调「我不行」，这像一种生活风格的保护策略——先认输，就不用面对失败。你真正缺的不是能力，是勇气。",
        ],
        "vs_freud": [
            "弗洛伊德又要把责任交给童年了，可潜意识决定论拿走了人的选择。强迫性重复只是你不敢换一种生活风格——如果不再需要这个症状，你明天会做什么？",
            "你说被压抑的冲动，我说被放弃的任务。同一个梦，你问它从哪来，我问它要你去哪。你更怕哪一个答案？",
        ],
        "vs_jung": [
            "荣格给宿命感换了个雅致名字叫原型，可个体化不落到具体生活任务，就只是精致的自我沉迷。你本周愿意做哪一件具体的事？",
            "你说面具下的自己，我说面具本身就是你选的生活方式。别再往里挖了——先回答：你打算怎么和别人相处？",
        ],
    },
}

MOCK_NAMES = {"freud": "弗洛伊德", "jung": "荣格", "adler": "阿德勒"}
NAME_TO_KEY = {v: k for k, v in MOCK_NAMES.items()}


def _mock_complete(speaker: str, messages: list[dict]) -> str:
    payload = MOCK_LINES.get(speaker, {})
    last = messages[-1].get("content", "") if messages else ""
    match = re.search(r"上一位是([^，,]+)", last)
    target = NAME_TO_KEY.get(match.group(1)) if match else None
    lines = payload.get(f"vs_{target}", []) if target else []
    if not lines:
        lines = payload.get("open", ["（演示模式：这位角色还没有台词）"])
    name = MOCK_NAMES.get(speaker, "")
    used = sum(1 for m in messages if m.get("content", "").startswith(name + ":"))
    return lines[used % len(lines)]


def complete(
    speaker: str,
    system_prompt: str,
    messages: list[dict],
    max_tokens: int = 500,
    timeout: int = 60,
) -> str:
    """生成一句回复。speaker 仅在演示模式下用于挑选台词。

    timeout 单独暴露给「主持人点名」这类轻量调用：它必须快速失败回退，
    不能让用户干等一分钟才看到第一个字。
    """
    if is_live():
        return _http_complete(system_prompt, messages, max_tokens, timeout)
    return _mock_complete(speaker, messages)
