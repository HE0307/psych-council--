#!/usr/bin/env python3
"""回归：验证「继续交锋」能接住上一句、角色交替、状态可恢复。"""
import os
import sys
from pathlib import Path

# 强制演示模式：验证调度逻辑，不触发真实网络调用。
os.environ["LLM_API_KEY"] = "your-api-key"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.engine import Council

# 用演示模式即可验证调度逻辑（不依赖真实模型网络）。
def collect(fn):
    events = []
    fn(lambda e, p: events.append((e, p)))
    return events

c = Council(speakers=["freud", "jung", "adler"], intensity="sharp")

# 第一轮：正常提问
events = collect(lambda emit: c.stream_turn("我总在讨好别人，却越来越空", emit))
first_round = [p["speaker"] for e, p in events if e == "agent_end"]
print("第一轮发言:", first_round)
assert len(first_round) == 2, "首轮应有两位发言者"

last_before = c.last_speaker
print("首轮最后发言者:", last_before)

# 连续点三次「继续」
all_spoken = []
for i in range(3):
    before = len([m for m in c.messages if m["kind"] == "agent"])
    ev = collect(lambda emit: c.stream_continue(emit))
    speakers = [p["speaker"] for e, p in events if e == "agent_end"]
    speakers = [p["speaker"] for e, p in ev if e == "agent_end"]
    print(f"第{i+1}次继续发言:", speakers, "| 点名:", [p["speaker"] for e,p in ev if e=="moderator"])
    assert len(speakers) == 2, "每次继续应有两次角色发言"
    # 接话者不应等于这一轮开始前的最后一位发言者
    agent_msgs = [m for m in c.messages if m["kind"] == "agent"]
    anchor = agent_msgs[before - 1]["speaker"]
    assert speakers[0] != anchor, f"接话者不应等于上一句发言者 {anchor}"
    assert speakers[0] != speakers[1], "同一轮内两位发言者应不同"
    # 必须有 done 事件带 state
    assert any(e == "done" for e, p in ev), "缺少 done 事件"
    all_spoken.extend(speakers)

print("继续阶段全部发言:", all_spoken)

# 相邻两棒不重复（跨轮边界也算）
chain = first_round + all_spoken
print("完整发言链:", chain)
dup = [i for i in range(1, len(chain)) if chain[i] == chain[i - 1]]
assert not dup, f"出现相邻重复发言者，位置: {dup}"

# 状态导出/恢复后 continue_count 不丢
state = c.export_state()
assert state.get("continue_count") == 3, "continue_count 未导出"
c2 = Council()
c2.restore_state(state)
assert c2.continue_count == 3, "continue_count 未恢复"
assert c2.last_speaker == c.last_speaker, "last_speaker 未恢复"

# 恢复后仍能继续
ev = collect(lambda emit: c2.stream_continue(emit))
speakers = [p["speaker"] for e, p in ev if e == "agent_end"]
assert len(speakers) == 2, "恢复后继续失败"
print("恢复后继续发言:", speakers)

print("\n✅ 全部通过：继续功能接话连贯、角色交替、状态可恢复")
