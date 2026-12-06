#!/usr/bin/env python3
"""新功能回归：PDF 上传 / 素材注入 / 对话导出 / 人物页 / 错误边界。"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path

from pypdf import PdfReader

BASE = os.getenv("TEST_BASE", "http://127.0.0.1:8765")
QUERY = os.getenv("TEST_QUERY", "")
HERE = Path(__file__).resolve().parent


def url(path: str) -> str:
    """本地直连；线上把 sharecode 继承到每个子请求。"""
    if not QUERY:
        return BASE + path
    return BASE + path + ("&" if "?" in path else "?") + QUERY.lstrip("?")


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"{'PASS' if ok else 'FAIL'} | {label} | {detail}", flush=True)


def get(path: str) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(url(path), timeout=60) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def post_json(path: str, payload: dict) -> tuple[int, dict]:
    req = urllib.request.Request(
        url(path),
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def upload(path: str, filename: str, content: bytes, session: str) -> tuple[int, dict]:
    boundary = "----probe-boundary-7d3f"
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="session_id"\r\n\r\n{session}\r\n'.encode(),
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\nContent-Type: application/pdf\r\n\r\n'.encode(),
        content,
        f"\r\n--{boundary}--\r\n".encode(),
    ]
    req = urllib.request.Request(
        url(path),
        data=b"".join(parts),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def chat(session: str, text: str) -> dict:
    payload = json.dumps({"session_id": session, "text": text}).encode()
    req = urllib.request.Request(
        url("/api/chat"), data=payload, headers={"Content-Type": "application/json"}
    )
    texts: dict[str, str] = {}
    event = ""
    with urllib.request.urlopen(req, timeout=120) as r:
        for line in r:
            s = line.decode("utf-8", "replace").strip()
            if s.startswith("event: "):
                event = s[7:]
            elif s.startswith("data: ") and event.endswith("_delta"):
                d = json.loads(s[6:])
                who = d.get("speaker", "?")
                texts[who] = texts.get(who, "") + d.get("delta", "")
    return texts


def main() -> None:
    sid = "feature-test"
    post_json("/api/reset", {"session_id": sid})

    # 1) 人物介绍页
    code, body = get("/people")
    html = body.decode("utf-8", "replace")
    check("人物页可访问", code == 200 and "弗洛伊德" in html and "荣格" in html and "阿德勒" in html,
          f"HTTP {code}，含三位大师={all(n in html for n in ['弗洛伊德','荣格','阿德勒'])}")

    # 2) 上传 PDF
    pdf_bytes = (HERE / "material_test.pdf").read_bytes()
    code, data = upload("/api/upload", "material_test.pdf", pdf_bytes, sid)
    check("PDF 上传解析", code == 200 and data.get("chars", 0) > 100,
          f"HTTP {code}，字数={data.get('chars')}，文件名={data.get('name')}")

    code, info_raw = get(f"/api/session?session_id={sid}")
    info = json.loads(info_raw)
    check("素材状态可读", code == 200 and info.get("material_chars", 0) > 100,
          f"material_name={info.get('material_name')} chars={info.get('material_chars')}")

    # 3) 素材是否真的进入发言
    texts = chat(sid, "结合这份材料，我开会不敢发言到底是怎么回事？")
    joined = "".join(texts.values())
    keywords = [k for k in ("预演", "回避", "平等", "安全") if k in joined]
    check("素材注入发言", len(keywords) >= 2,
          f"命中素材关键词={keywords}；发言字数={len(joined)}")

    # 4) 导出 PDF
    code, pdf_out = get(f"/api/export?session_id={sid}")
    (HERE / "export_test.pdf").write_bytes(pdf_out)
    extracted = ""
    if code == 200 and pdf_out[:4] == b"%PDF":
        extracted = "\n".join(p.extract_text() or "" for p in PdfReader(HERE / "export_test.pdf").pages)
    check("对话导出 PDF", code == 200 and pdf_out[:4] == b"%PDF" and len(extracted) > 100,
          f"HTTP {code}，字节={len(pdf_out)}，回读字数={len(extracted)}")
    check("导出中文正确", "心理圆桌" in extracted and "弗洛伊德" in extracted,
          f"含标题={'心理圆桌' in extracted}，含发言者={'弗洛伊德' in extracted}")

    # 5) 错误边界：非 PDF
    code, bad = upload("/api/upload", "not_pdf.txt", b"this is not a pdf" * 20, "bad-1")
    check("非 PDF 被拒绝", code == 400 and bool(bad.get("error")),
          f"HTTP {code}，提示={bad.get('error', '')[:60]}")

    # 6) 错误边界：扫描版（无文字）
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfgen import canvas
    import io
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.setFont("STSong-Light", 12)
    c.drawString(72, 700, "短")  # 不足 30 字，模拟扫描版无有效文字
    c.save()
    code, bad2 = upload("/api/upload", "scan.pdf", buf.getvalue(), "bad-2")
    check("扫描版被识别", code == 400 and "扫描" in bad2.get("error", ""),
          f"HTTP {code}，提示={bad2.get('error', '')[:60]}")

    # 7) 清除素材
    code, cleared = post_json("/api/material/clear", {"session_id": sid})
    code, info2_raw = get(f"/api/session?session_id={sid}")
    info2 = json.loads(info2_raw)
    check("素材可清除", code == 200 and info2.get("material_chars", 0) == 0,
          f"清除后字数={info2.get('material_chars')}")


if __name__ == "__main__":
    main()
