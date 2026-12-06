#!/usr/bin/env python3
"""话题隔离测试：导出/恢复状态后，上下文不串台。"""
import json
import os
import sys
import time
import urllib.request

BASE = os.environ.get("TEST_BASE", "http://127.0.0.1:8765")
Q = os.environ.get("TEST_QUERY", "")

passed = 0
failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  PASS  {name}")
    else:
        failed += 1
        print(f"  FAIL  {name}  {detail}")


def url(path):
    return BASE + path + (("&" if "?" in path else "?") + Q if Q else "")


def post(path, payload):
    req = urllib.request.Request(
        url(path),
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as r:
        raw = r.read().decode("utf-8", "replace")
    try:
        return json.loads(raw)
    except Exception:
        return raw


def chat(sid, text):
    """跑一轮对话，返回 done 事件里的 state。"""
    req = urllib.request.Request(
        url("/api/chat"),
        data=json.dumps({"session_id": sid, "text": text}).encode(),
        headers={"Content-Type": "application/json"},
    )
    state = None
    events = []
    with urllib.request.urlopen(req, timeout=180) as r:
        for line in r:
            s = line.decode("utf-8", "replace").strip()
            if s.startswith("event: "):
                events.append(s[7:])
            if s.startswith("data: ") and "done" in events[-1:]:
                state = json.loads(s[6:]).get("state")
    return state, events


def restore(sid, state):
    return post("/api/restore", {"session_id": sid, "state": state})


def info(sid):
    req = urllib.request.Request(url(f"/api/session?session_id={sid}"))
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


print("=" * 60)
print("话题隔离测试")
print("=" * 60)

A, B = "topic-A", "topic-B"

# 话题 A：聊梦
print("\n[1] 话题 A 聊一个梦的问题")
state_a, ev_a = chat(A, "我总梦见一条没有出口的走廊")
check("A 轮次完成", bool(state_a) and "done" in ev_a, str(ev_a[-3:]))
check("A 状态含消息", len(state_a.get("messages", [])) >= 4 if state_a else False)
check("A 消息里有「走廊」", any("走廊" in m.get("content", "") for m in state_a.get("messages", [])) if state_a else False)

# 话题 B：换完全不同的职场话题，直接覆盖服务端 A 的 session
print("\n[2] 同一 session 直接聊话题 B（模拟不恢复时的串台）")
state_b, ev_b = chat(A, "我在开会时不敢发言，怕被否定")
check("B 轮次完成", bool(state_b) and "done" in ev_b)
check("B 消息里有「开会」", any("开会" in m.get("content", "") for m in state_b.get("messages", [])) if state_b else False)

# 恢复到话题 A
print("\n[3] 切回话题 A：把 A 的状态恢复到服务端")
r = restore(A, state_a)
check("恢复接口成功", r.get("ok") is True, str(r))
check("恢复后消息数正确", r.get("messages") == len(state_a["messages"]), str(r))
i = info(A)
check("服务端轮数回到 A 的轮数", i.get("turn") == state_a["turn"], f"期望 {state_a['turn']} 实得 {i.get('turn')}")

# 在 A 上继续问，验证模型看到的是 A 的上下文
print("\n[4] 话题 A 继续一轮，验证不串台")
state_a2, ev_a2 = chat(A, "接着刚才那个梦，我后来醒了")
check("A 第二轮完成", bool(state_a2) and "done" in ev_a2)
check("A 上下文累积而非从零", len(state_a2.get("messages", [])) > len(state_a["messages"]))
check("A 保留走廊话题", any("走廊" in m.get("content", "") for m in state_a2.get("messages", [])))

# 独立 session 隔离
print("\n[5] 独立 session 之间互不影响")
state_c, ev_c = chat(B, "拖延症很严重怎么办")
check("B session 完成", bool(state_c) and "done" in ev_c)
i_a = info(A)
check("A 未被 B session 影响", i_a.get("turn") == state_a2["turn"], f"{i_a.get('turn')} vs {state_a2['turn']}")

print("\n" + "=" * 60)
print(f"结果：{passed} PASS / {failed} FAIL")
print("=" * 60)
sys.exit(1 if failed else 0)
