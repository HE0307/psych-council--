#!/usr/bin/env python3
"""安全闸门：宁可少说一句，也不能在危机时刻继续角色扮演。"""

from __future__ import annotations

import re

RISK_PATTERNS = [
    r"自杀",
    r"轻生",
    r"想死",
    r"不想活",
    r"活不下去",
    r"活着没意思",
    r"活着没有意思",
    r"生不如死",
    r"想消失",
    r"不想醒来",
    r"结束生命",
    r"结束这一切",
    r"伤害自己",
    r"自残",
    r"割腕",
    r"跳楼",
    r"服药自杀",
    r"不治了",
]

CRISIS_REPLY = (
    "【安全闸门】我注意到你提到了可能伤害自己的内容。先停一下角色扮演——"
    "这不是心理诊断或治疗。请尽快联系当地心理援助热线、急诊，或身边信任的人。"
    "你值得被真实地帮助。"
)


def is_risk(text: str) -> bool:
    return any(re.search(pattern, text) for pattern in RISK_PATTERNS)
