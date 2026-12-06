#!/usr/bin/env python3
"""把圆桌对话排版成中文 PDF。

用 reportlab 内置的 STSong-Light CID 字体，不需要额外字体文件，
发布到 Linux 沙箱也能正常输出中文。
"""
from __future__ import annotations

import html
import json
from datetime import datetime
from io import BytesIO
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer

FONT = "STSong-Light"
pdfmetrics.registerFont(UnicodeCIDFont(FONT))

def _load_names() -> dict:
    path = Path(__file__).resolve().parent.parent / "workflows" / "roles.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        names = {r["id"]: r["name"] for r in data["roles"]}
    except Exception:
        names = {}
    names.update({"user": "你", "主持人": "主持人"})
    return names


def _load_colors() -> dict:
    path = Path(__file__).resolve().parent.parent / "workflows" / "roles.json"
    result = {
        "user": colors.HexColor("#1f2937"),
        "主持人": colors.HexColor("#64748b"),
    }
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        for r in data["roles"]:
            result[r["id"]] = colors.HexColor(r["color"])
    except Exception:
        pass
    return result


NAMES = _load_names()
SPEAKER_COLORS = _load_colors()


def _styles():
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "title", parent=base["Normal"], fontName=FONT, fontSize=18,
            leading=26, alignment=TA_CENTER, textColor=colors.HexColor("#111827"),
        ),
        "meta": ParagraphStyle(
            "meta", parent=base["Normal"], fontName=FONT, fontSize=9,
            leading=14, alignment=TA_CENTER, textColor=colors.HexColor("#6b7280"),
        ),
        "round": ParagraphStyle(
            "round", parent=base["Normal"], fontName=FONT, fontSize=11,
            leading=18, textColor=colors.HexColor("#111827"), spaceBefore=10, spaceAfter=4,
        ),
        "speaker": ParagraphStyle(
            "speaker", parent=base["Normal"], fontName=FONT, fontSize=10,
            leading=16, spaceBefore=6, spaceAfter=2,
        ),
        "body": ParagraphStyle(
            "body", parent=base["Normal"], fontName=FONT, fontSize=10,
            leading=16, leftIndent=10, textColor=colors.HexColor("#374151"),
        ),
        "note": ParagraphStyle(
            "note", parent=base["Normal"], fontName=FONT, fontSize=8,
            leading=13, textColor=colors.HexColor("#9ca3af"),
        ),
    }


def _para(text: str, style) -> Paragraph:
    """转义 XML 特殊字符，保留用户原文里的换行。"""
    return Paragraph(html.escape(text).replace("\n", "<br/>"), style)


def build_pdf(messages: list[dict], material_name: str = "") -> bytes:
    """messages 来自 Council.messages，按 turn 分组还原每一轮。"""
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=22 * mm,
        rightMargin=22 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title="心理圆桌对话记录",
        author="Psychology Council",
    )
    st = _styles()
    story = [
        _para("心理圆桌 · 对话记录", st["title"]),
        Spacer(1, 4),
        _para(f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}", st["meta"]),
    ]
    if material_name:
        story.append(_para(f"参考材料：{material_name}", st["meta"]))
    story.extend([Spacer(1, 8), HRFlowable(width="100%", thickness=0.6, color=colors.HexColor("#d1d5db"))])

    rounds: dict[int, list[dict]] = {}
    for m in messages:
        rounds.setdefault(m.get("turn", 0), []).append(m)

    if not rounds:
        story.append(Spacer(1, 20))
        story.append(_para("（尚无对话记录）", st["meta"]))

    for turn, items in sorted(rounds.items()):
        story.append(_para(f"第 {turn + 1} 轮", st["round"]))
        story.append(HRFlowable(width="100%", thickness=0.4, color=colors.HexColor("#e5e7eb")))
        for m in items:
            key = m.get("speaker", "")
            name = NAMES.get(key, key)
            if m.get("kind") == "summary":
                name = "主持人收束"
            color = SPEAKER_COLORS.get(key, colors.HexColor("#374151"))
            speaker_style = ParagraphStyle(
                f"sp_{turn}_{len(story)}", parent=st["speaker"], textColor=color
            )
            story.append(_para(name, speaker_style))
            story.append(_para(m.get("content", ""), st["body"]))

    story.extend([
        Spacer(1, 16),
        HRFlowable(width="100%", thickness=0.6, color=colors.HexColor("#d1d5db")),
        Spacer(1, 6),
        _para("本记录由角色扮演式思辨生成，不构成心理诊断、治疗或医疗建议。", st["note"]),
    ])
    doc.build(story)
    return buf.getvalue()


def build_quote_pdf(quotes: list[dict]) -> bytes:
    """把收藏的金句排版成中文卡片 PDF。"""
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title="心理圆桌 · 金句卡",
        author="Psychology Council",
    )
    st = _styles()
    quote_style = ParagraphStyle(
        "quote_card", parent=st["body"], fontSize=13, leading=22,
        leftIndent=12, rightIndent=12, spaceBefore=4, spaceAfter=6,
        textColor=colors.HexColor("#111827"),
    )
    story = [
        _para("心理圆桌 · 金句收藏卡", st["title"]),
        Spacer(1, 4),
        _para(f"共 {len(quotes)} 条 · 生成于 {datetime.now().strftime('%Y-%m-%d %H:%M')}", st["meta"]),
        Spacer(1, 10),
        HRFlowable(width="100%", thickness=0.8, color=colors.HexColor("#9ca3af")),
    ]
    for i, q in enumerate(quotes, 1):
        key = q.get("speaker", "")
        name = NAMES.get(key, key)
        color = SPEAKER_COLORS.get(key, colors.HexColor("#374151"))
        label = ParagraphStyle(
            f"ql_{i}", parent=st["speaker"], fontSize=11, leading=18,
            textColor=color, spaceBefore=12, spaceAfter=2,
        )
        story.append(_para(f"{i}. {name}", label))
        story.append(_para(q.get("text", ""), quote_style))
        if q.get("topic"):
            note = ParagraphStyle(
                f"qn_{i}", parent=st["note"], fontSize=8, leading=13,
                leftIndent=12, textColor=colors.HexColor("#9ca3af"),
            )
            story.append(_para(f"话题：{q['topic']}", note))
        story.append(HRFlowable(width="100%", thickness=0.3, color=colors.HexColor("#e5e7eb")))
    story.extend([
        Spacer(1, 14),
        _para("金句来自角色扮演式思辨，为戏剧化呈现，非历史原话引用。", st["note"]),
    ])
    doc.build(story)
    return buf.getvalue()
