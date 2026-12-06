#!/usr/bin/env python3
"""端到端：通过 HTTP 验证 /api/chat 与 /api/continue 的 SSE 流。"""
import json
import urllib.request

BASE = "http://127.0.0.1:8765"
SID = "http-continue-test"


def post(path, payload):
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=90) as r:
        raw = r.read().decode("utf-8")
    events = []
    for block in raw.split("\n\n"):
        ev, data = None, None
        for line in block.split("\n"):
            if line.startswith("event:"):
                ev = line[6:].strip()
            elif line.startswith("data:"):
                data = json.loads(line[5:].strip())
        if ev and data is not None:
            events.append((ev, data))
    return events


# 先重置会话，指定阵容
req = urllib.request.Request(
    BASE + "/api/reset",
    data=json.dumps({"session_id": SID, "speakers": ["freud", "jung", "adler"], "intensity": "sharp"}).encode(),
    headers={"Content-Type": "application/json"},
)
urllib.request.urlopen(req, timeout=10).read()

# 首轮提问
ev = post("/api/chat", {"session_id": SID, "text": "我总在讨好别人，却越来越空"})
first = [d["speaker"] for e, d in ev if e == "agent_end"]
print("首轮发言:", first, "| done:", any(e == "done" for e, _ in ev))
assert len(first) == 2 and any(e == "done" for e, _ in ev)

# 连续两次「继续」
for i in range(2):
    ev = post("/api/continue", {"session_id": SID})
    speakers = [d["speaker"] for e, d in ev if e == "agent_end"]
    mod = [d for e, d in ev if e == "moderator"]
    print(f"继续{i+1}:", speakers, "| 继续标记:", [m.get("continuing") for m in mod])
    assert len(speakers) == 2
    assert any(e == "done" for e, _ in ev)
    assert mod and mod[0].get("continuing") is True, "继续的点名应带 continuing 标记"

# 会话状态：轮数应为 3（首轮 + 2 次继续）
info = json.loads(urllib.request.urlopen(BASE + "/api/session?session_id=" + SID, timeout=10).read())
print("会话轮数:", info["turn"])
assert info["turn"] == 3, f"期望 3 轮，实际 {info['turn']}"

print("\n✅ HTTP 端到端通过：/api/continue 正常返回 SSE 流与继续标记")
