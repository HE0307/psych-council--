#!/usr/bin/env python3
"""真实模型自检：跑一轮完整交锋，直接看三位大师的对话效果。

用法（在项目根目录）：
    python check_model.py

需要先把 .env.example 复制为 .env 并填入自己的 API Key。
"""

from __future__ import annotations

import sys

from src.engine import Council
from src.llm import LLMError, _config, is_live


def mask(key: str) -> str:
    if len(key) <= 8:
        return "***" if key else "(空)"
    return f"{key[:4]}...{key[-4:]}"


def main() -> None:
    base, key, model = _config()
    print("=" * 60)
    print("真实模型自检")
    print("=" * 60)
    print(f"接口地址 : {base}")
    print(f"模型名称 : {model}")
    print(f"API Key  : {mask(key)}")
    print(f"运行模式 : {'真实模型' if is_live() else '演示模式（未检测到 Key）'}")
    print("=" * 60)

    if not is_live():
        print("\n未检测到 Key。请按以下步骤配置：")
        print("  1. 复制 .env.example 为 .env")
        print("  2. 在 .env 里填入 LLM_API_KEY=你的密钥")
        print("  3. 重新运行 python check_model.py")
        sys.exit(1)

    question = "我最近总梦见同一条没有出口的走廊，醒来就记不清了。"
    print(f"\n提问：{question}\n")

    council = Council()
    try:
        print(council.run_turn(question))
    except LLMError as exc:
        print(f"\n模型调用失败：{exc}")
        print("\n常见原因：")
        print("  - Key 错误或余额不足 → 检查 .env 里的 LLM_API_KEY")
        print("  - 模型名不匹配 → 检查 LLM_MODEL 是否为该接口支持的模型")
        print("  - 网络不通 → 确认能访问接口地址")
        sys.exit(1)

    print("\n自检完成。如果上面三人有互相反驳、不是三段并列科普，说明配置成功。")


if __name__ == "__main__":
    main()
