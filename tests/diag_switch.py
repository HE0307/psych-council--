#!/usr/bin/env python3
"""诊断：话题切换后阵容/烈度是否跟着切。演示模式，不触发网络。"""
import os
os.environ["LLM_API_KEY"] = "your-api-key"
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.engine import Council

def collect(fn):
    ev = []
    fn(lambda e, p: ev.append((e, p)))
    return ev

def speakers_of(events):
    return [p["speaker"] for e, p in events if e == "agent_end"]

# 模拟两个话题：A 用精神分析三巨头，B 用东方思想
topicA = Council(speakers=["freud", "jung", "adler"])
ev = collect(lambda emit: topicA.stream_turn("我总讨好别人", emit))
stateA = topicA.export_state()
print("话题A 阵容:", stateA["speakers"], "| 发言:", speakers_of(ev))

topicB = Council(speakers=["zhuangzi", "zen", "wangyangming"])
ev = collect(lambda emit: topicB.stream_turn("我总讨好别人", emit))
stateB = topicB.export_state()
print("话题B 阵容:", stateB["speakers"], "| 发言:", speakers_of(ev))

# 模拟前端「切换话题」：把 A 的 state 灌回同一个 session 对象
session = Council()
session.restore_state(stateB)
print("切到B后 session 阵容:", session.speakers)
ev = collect(lambda emit: session.stream_turn("新问题", emit))
print("  切到B后发言:", speakers_of(ev))
assert all(s in ["zhuangzi", "zen", "wangyangming"] for s in speakers_of(ev)), "切到B后仍用了旧角色！"

session.restore_state(stateA)
print("切回A后 session 阵容:", session.speakers)
ev = collect(lambda emit: session.stream_turn("又一个问题", emit))
print("  切回A后发言:", speakers_of(ev))
assert all(s in ["freud", "jung", "adler"] for s in speakers_of(ev)), "切回A后仍用了B的角色！"

# 继续交锋时也必须用当前阵容
ev = collect(lambda emit: session.stream_continue(emit))
print("切回A后「继续」发言:", speakers_of(ev))
assert all(s in ["freud", "jung", "adler"] for s in speakers_of(ev)), "继续交锋用了错误阵容！"

print("\n✅ 阵容切换逻辑正确")
