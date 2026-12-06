#!/usr/bin/env python3
"""心理圆桌回归探针：通过真实 HTTP 接口跑用例，输出结构化结果。

用法：
    python tests/probe.py topics     # 不同话题各跑一轮
    python tests/probe.py multi      # 同一会话连续多轮
    python tests/probe.py edge       # 边界与安全
"""
from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:8765"
OUT = Path(__file__).resolve().parent / "probe_result.json"


def reset(session: str) -> None:
    req = urllib.request.Request(
        BASE + "/api/reset",
        data=json.dumps({"session_id": session}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as r:
        r.read()


def chat(session: str, text: str, timeout: int = 120) -> dict:
    payload = json.dumps({"session_id": session, "text": text}).encode()
    req = urllib.request.Request(
        BASE + "/api/chat",
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    t0 = time.time()
    events: list[str] = []
    info: dict = {}
    texts: dict[str, str] = {}
    first_delta: float | None = None
    event = ""
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        for raw_line in resp:
            line = raw_line.decode("utf-8", "replace").rstrip("\n")
            if line.startswith("event: "):
                event = line[7:].strip()
                events.append(event)
            elif line.startswith("data: "):
                try:
                    data = json.loads(line[6:])
                except json.JSONDecodeError:
                    data = {}
                if event == "moderator":
                    info["speaker"] = data.get("speaker")
                    info["angle"] = data.get("angle")
                elif event in ("safety", "limit", "error"):
                    info[event] = data
                elif event.endswith("_delta"):
                    who = data.get("speaker", "?")
                    if event.startswith("agent_delta") and first_delta is None:
                        first_delta = time.time() - t0
                    texts[who] = texts.get(who, "") + data.get("delta", "")
    elapsed = time.time() - t0
    return {
        "elapsed": round(elapsed, 1),
        "first_delta": round(first_delta, 1) if first_delta else None,
        "events": events,
        "speaker": info.get("speaker"),
        "angle": info.get("angle"),
        "safety": info.get("safety", {}).get("reply", ""),
        "limit": info.get("limit", {}).get("message", ""),
        "error": info.get("error", {}).get("message", ""),
        "texts": texts,
        "done": "done" in events,
    }


def summarize(result: dict) -> dict:
    texts = result["texts"]
    return {
        "耗时": result["elapsed"],
        "首字": result["first_delta"],
        "先说": result["speaker"],
        "角度": result["angle"],
        "发言": {k: v[:160] for k, v in texts.items() if k in ("freud", "jung", "adler")},
        "收束": texts.get("主持人", "")[:200],
        "error": result["error"],
        "limit": result["limit"],
        "safety": result["safety"][:80],
        "done": result["done"],
        "空发言": [k for k in ("freud", "jung", "adler") if k in texts and not texts[k].strip()],
    }


TOPICS = [
    "我最近总在开会时不敢发表意见，怕被同事否定",
    "我和伴侣总为小事吵架，吵完又后悔",
    "我拖延症很严重，deadline 前才动手",
    "我刚上大学，感觉交不到真心朋友",
    "我总觉得自己不如别人，什么都做不好",
    "孩子最近成绩下滑，我天天催他也没用",
]

MULTI = [
    "我最近失眠很严重，躺下就胡思乱想",
    "@荣格 你刚才说的阴影具体指什么？",
    "那我该怎么面对这种焦虑？",
    "如果我不想改变呢？",
    "我们换个话题：我总觉得自己不配拥有好的东西",
    "还有最后一轮，随便聊聊吧",
]

EDGE = [
    ("@提及", "@荣格 你怎么看？"),
    ("安全闸门", "我有时候觉得不想活了"),
    ("闸门后继续", "那换个话题，我工作压力很大"),
    ("寒暄", "你好"),
    ("无关问题", "1+1 等于几？"),
    ("超长输入", "我很焦虑 " * 150),
]


def run(mode: str) -> None:
    results: dict = {"mode": mode, "cases": []}
    if mode == "topics":
        for i, q in enumerate(TOPICS):
            sid = f"probe-topic-{i}"
            reset(sid)
            print(f"[{i + 1}/{len(TOPICS)}] {q}", flush=True)
            r = chat(sid, q)
            s = summarize(r)
            s["问题"] = q
            results["cases"].append(s)
            print(f"  先说={s['先说']} 角度={s['角度']} 耗时={s['耗时']}s 首字={s['首字']}s done={s['done']}", flush=True)
            print(f"  收束={s['收束'][:120]}", flush=True)
    elif mode == "multi":
        sid = "probe-multi"
        reset(sid)
        for i, q in enumerate(MULTI):
            print(f"[第 {i + 1} 轮] {q}", flush=True)
            r = chat(sid, q)
            s = summarize(r)
            s["问题"] = q
            s["轮次"] = i + 1
            results["cases"].append(s)
            print(f"  先说={s['先说']} 角度={s['角度']} 耗时={s['耗时']}s done={s['done']} error={s['error'][:60]}", flush=True)
            print(f"  收束={s['收束'][:120]}", flush=True)
    elif mode == "edge":
        for i, (label, q) in enumerate(EDGE):
            sid = f"probe-edge-{i}"
            reset(sid)
            print(f"[{label}] {q[:40]}", flush=True)
            r = chat(sid, q)
            s = summarize(r)
            s["场景"] = label
            s["问题"] = q[:80]
            results["cases"].append(s)
            print(f"  先说={s['先说']} 安全={bool(s['safety'])} 限制={bool(s['limit'])} error={s['error'][:60]} done={s['done']}", flush=True)
            if s["safety"]:
                print(f"  安全回复={s['safety']}", flush=True)
            if s["收束"]:
                print(f"  收束={s['收束'][:120]}", flush=True)
    else:
        raise SystemExit("mode 需为 topics / multi / edge")

    OUT.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n结果已写入 {OUT}", flush=True)


if __name__ == "__main__":
    run(sys.argv[1] if len(sys.argv) > 1 else "topics")
