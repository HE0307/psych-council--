#!/usr/bin/env python3
"""心理圆桌终端版入口。"""

from __future__ import annotations

import sys

from engine import Council
from llm import is_live


def main() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    council = Council()
    mode = "真实模型" if is_live() else "演示模式（未设置 API Key）"
    print("心理圆桌 / Psychology Council")
    print(f"运行模式：{mode}")
    print("说明：角色扮演式思辨，不构成心理诊断或治疗。输入 quit 退出。")

    while True:
        try:
            text = input("\n你> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n结束。")
            break
        if text.lower() in {"q", "quit", "exit"}:
            break
        if not text:
            continue
        try:
            print("\n" + council.run_turn(text))
        except Exception as exc:
            print(f"[出错了] {exc}")
        if council.stopped:
            break


if __name__ == "__main__":
    main()
