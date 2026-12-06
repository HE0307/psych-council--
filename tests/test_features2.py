#!/usr/bin/env python3
"""角色自选 + 趣味功能测试。支持 TEST_BASE / TEST_QUERY 指向线上。"""
import json
import os
import sys
import uuid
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


def get(path):
    req = urllib.request.Request(url(path))
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def post(path, payload, timeout=120):
    req = urllib.request.Request(
        url(path), data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read().decode("utf-8", "replace")
    try:
        return json.loads(raw)
    except Exception:
        return raw


def chat(sid, text, speakers=None, intensity=None):
    payload = {"session_id": sid, "text": text}
    if speakers:
        payload["speakers"] = speakers
    if intensity:
        payload["intensity"] = intensity
    req = urllib.request.Request(
        url("/api/chat"), data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    state, events, deltas = None, [], []
    with urllib.request.urlopen(req, timeout=180) as r:
        for line in r:
            s = line.decode("utf-8", "replace").strip()
            if s.startswith("event: "):
                events.append(s[7:])
            if s.startswith("data: "):
                d = json.loads(s[6:])
                if events and events[-1] in ("agent_delta", "summary_delta"):
                    deltas.append(d.get("delta", ""))
                if events and events[-1] == "done":
                    state = d.get("state")
    return state, events, "".join(deltas)


print("=" * 60)
print("角色自选 + 趣味功能测试")
print("=" * 60)

# 1. 角色注册表
print("\n[1] 角色注册表")
d = get("/api/roles")
check("12 位角色", len(d["roles"]) == 12, str(len(d["roles"])))
check("4 个分组", len(d["groups"]) == 4)
check("三档烈度", len(d["intensity_labels"]) == 3)
ids = {r["id"] for r in d["roles"]}
check("新角色齐全", {"zhuangzi","zen","wangyangming","lacan","klein","horney","milgram","zimbardo","arendt"} <= ids)

# 2. 灵魂拷问
print("\n[2] 灵魂拷问生成器")
qs = {get("/api/question")["question"] for _ in range(6)}
check("返回非空问题", all(q and len(q) > 5 for q in qs))
check("问题有随机性", len(qs) >= 2, f"唯一问题数 {len(qs)}")

# 3. 自定义阵容对话
print("\n[3] 东方思想阵容对话")
sid = "test-east-" + uuid.uuid4().hex[:8]
state, ev, text = chat(sid, "我总觉得自己在假装快乐", speakers=["zhuangzi","zen","wangyangming"], intensity="gentle")
check("一轮完成", bool(state) and "done" in ev)
check("阵容正确", state and state["speakers"] == ["zhuangzi","zen","wangyangming"], str(state and state["speakers"]))
check("烈度正确", state and state["intensity"] == "gentle")
check("有实际发言", len(text) > 30, str(len(text)))
mods = [m for m in (state or {}).get("messages", []) if m.get("kind") == "agent"]
check("发言者都在阵容内", all(m["speaker"] in state["speakers"] for m in mods))

# 4. 烈度切换后恢复
print("\n[4] 烈度切换")
state["intensity"] = "fire"
r = post("/api/restore", {"session_id": sid, "state": state})
check("恢复成功", r.get("ok") is True)
state2, ev2, _ = chat(sid, "接着说")
check("烈度跟随话题", state2 and state2["intensity"] == "fire", str(state2 and state2["intensity"]))
check("上下文连续", state2 and len(state2["messages"]) > len(state["messages"]))

# 5. @中文名路由
print("\n[5] @ 提及路由到新角色")
r = post("/api/restore", {"session_id": sid, "state": {
    "speakers": ["freud","zhuangzi","arendt"], "intensity": "sharp",
    "messages": [], "turn": 0, "tokens_used": 0, "last_speaker": None,
    "stopped": False, "material": "", "material_name": ""
}})
state3, ev3, _ = chat(sid, "@庄子 你怎么看")
mods3 = [m for m in state3["messages"] if m.get("kind") == "agent"]
first_speaker = mods3[0]["speaker"] if mods3 else None
check("@庄子 点到庄子", first_speaker == "zhuangzi", str(first_speaker))

# 6. 金句 PDF
print("\n[6] 金句卡 PDF 导出")
req = urllib.request.Request(
    url("/api/export-quotes"),
    data=json.dumps({"quotes": [
        {"speaker": "zhuangzi", "text": "你抓得越紧，离逍遥越远。", "topic": "假装快乐"},
        {"speaker": "arendt", "text": "解释不是宽恕。", "topic": "责任"},
    ]}).encode(),
    headers={"Content-Type": "application/json"}, method="POST",
)
with urllib.request.urlopen(req, timeout=90) as r:
    pdf = r.read()
check("金句 PDF 生成", pdf[:4] == b"%PDF" and len(pdf) > 1000, str(len(pdf)))

# 7. 素材跟随新阵容
print("\n[7] 阵容恢复后状态完整")
i = get(f"/api/session?session_id={sid}")
check("服务端会话可用", i.get("turn") >= 0, str(i))

print("\n" + "=" * 60)
print(f"结果：{passed} PASS / {failed} FAIL")
print("=" * 60)
sys.exit(1 if failed else 0)
