#!/usr/bin/env python3
"""心理圆桌 HTTP 服务：SSE 流式输出 + 单页前端。"""

from __future__ import annotations

import asyncio
import io
import json
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pypdf import PdfReader

from src.engine import Council, INTENSITIES, ROLES
from src.export_pdf import build_pdf, build_quote_pdf
from src.llm import is_live

ROOT = Path(__file__).resolve().parent
app = FastAPI(title="心理圆桌")

_sessions: dict[str, Council] = {}


def _council(session_id: str) -> Council:
    if session_id not in _sessions:
        _sessions[session_id] = Council()
    return _sessions[session_id]


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@app.get("/api/mode")
def mode() -> dict:
    return {"live": is_live()}


@app.get("/api/roles")
def roles() -> dict:
    """角色注册表：分组、简介、默认值、烈度档位，供前端渲染选人面板。"""
    return {
        "groups": ROLES["groups"],
        "roles": ROLES["roles"],
        "defaults": ROLES["defaults"],
        "min_roles": ROLES["min_roles"],
        "max_roles": ROLES["max_roles"],
        "intensities": list(INTENSITIES.keys()),
        "intensity_labels": {
            "gentle": "温和探讨",
            "sharp": "锐利交锋",
            "fire": "火花四溅",
        },
    }


QUESTION_SEEDS = [
    "如果明天所有人的评价都消失，你还会做现在这份工作吗？",
    "你最常向别人隐瞒的那个念头，是什么？",
    "说一个你至今没跟任何人道歉的人，为什么还没说？",
    "你所谓的‘现实’，有多少是别人替你定义的？",
    "如果人生只剩五年，你会立刻停止做什么？",
    "你最近一次说‘我没事’，其实是想让谁闭嘴？",
    "你羡慕的那个人，真的想过你过的生活吗？",
    "有没有一件事，你其实怕自己成功？",
    "你到底是在做选择，还是在逃避选择？",
    "如果没人会知道，你还会坚持现在的原则吗？",
    "你最恨别人身上的哪个缺点，自己身上有没有？",
    "你反复念叨的那个‘以后’，到底是哪一年？",
    "当所有人都在鼓掌，你有没有一瞬间觉得荒唐？",
    "你有多久没有因为一件事本身而做它了？",
    "你觉得自己是善良的人，还是在避免成为坏人？",
    "哪句别人夸你的话，让你心里一沉？",
    "如果能删掉一段记忆，你会删哪一段？",
    "你是在过自己的生活，还是在完成谁期待的剧本？",
]


@app.get("/api/question")
def random_question() -> dict:
    """灵魂拷问：随机抛一个深度问题，直接开辩。"""
    import random

    return {"question": random.choice(QUESTION_SEEDS)}


@app.get("/api/session")
def session_info(session_id: str = "default") -> dict:
    council = _council(session_id)
    return {
        "material_name": council.material_name,
        "material_chars": len(council.material),
        "turn": council.turn,
    }


@app.post("/api/upload")
async def upload(
    file: UploadFile = File(...), session_id: str = Form("default")
) -> dict:
    """上传 PDF，提取文字作为本会话的讨论素材。"""
    data = await file.read()
    if len(data) > 20 * 1024 * 1024:
        return JSONResponse({"error": "PDF 不能超过 20 MB"}, status_code=400)
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            return JSONResponse({"error": "PDF 已加密，请先解除密码"}, status_code=400)
        text = "\n".join((page.extract_text() or "") for page in reader.pages).strip()
    except Exception as exc:
        return JSONResponse({"error": f"PDF 解析失败：{exc}"}, status_code=400)
    if len(text) < 30:
        return JSONResponse(
            {"error": "未能提取到文字，可能是扫描版 PDF 或图片型文档"}, status_code=400
        )
    council = _council(session_id)
    council.set_material(text, file.filename or "未命名.pdf")
    return {
        "ok": True,
        "name": council.material_name,
        "chars": len(text),
        "preview": text[:160],
        "state": council.export_state(),
    }


@app.post("/api/material/clear")
async def clear_material(request: Request) -> dict:
    body = await request.json()
    session_id = str(body.get("session_id") or "default")
    council = _council(session_id)
    council.set_material("", "")
    return {"ok": True, "state": council.export_state()}


@app.get("/api/export")
def export(session_id: str = "default") -> Response:
    """把当前会话的辩论记录导出为中文 PDF。"""
    council = _council(session_id)
    pdf = build_pdf(council.messages, council.material_name)
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="psych-council-{stamp}.pdf"'
        },
    )


@app.post("/api/export-quotes")
async def export_quotes(request: Request) -> Response:
    """把浏览器收藏的金句排版成中文 PDF。"""
    body = await request.json()
    quotes = body.get("quotes") or []
    if not isinstance(quotes, list):
        return JSONResponse({"error": "quotes 必须是数组"}, status_code=400)
    quotes = [
        {"speaker": str(q.get("speaker", "")), "text": str(q.get("text", "")),
         "topic": str(q.get("topic", ""))}
        for q in quotes[:100]
        if str(q.get("text", "")).strip()
    ]
    pdf = build_quote_pdf(quotes)
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="psych-council-quotes-{stamp}.pdf"'
        },
    )


@app.post("/api/restore")
async def restore(request: Request) -> dict:
    """切换话题时，把浏览器保存的状态恢复到服务端会话。"""
    body = await request.json()
    session_id = str(body.get("session_id") or "default")
    state = body.get("state") or {}
    council = Council()
    council.restore_state(state)
    _sessions[session_id] = council
    return {"ok": True, "turn": council.turn, "messages": len(council.messages)}


@app.post("/api/reset")
async def reset(request: Request) -> dict:
    body = await request.json()
    session_id = str(body.get("session_id") or "default")
    _sessions.pop(session_id, None)
    speakers = body.get("speakers")
    intensity = body.get("intensity")
    if speakers or intensity:
        council = Council(
            speakers=list(speakers) if speakers else None,
            intensity=str(intensity) if intensity else "sharp",
        )
        _sessions[session_id] = council
        return {"ok": True, "state": council.export_state()}
    return {"ok": True}


def _stream(fn) -> StreamingResponse:
    """把一个同步的 emit 型调度函数包装成 SSE 流，供 chat / continue 复用。"""
    loop = asyncio.get_running_loop()

    async def event_stream():
        queue: asyncio.Queue[str | None] = asyncio.Queue()

        def emit(event: str, payload: dict) -> None:
            loop.call_soon_threadsafe(queue.put_nowait, _sse(event, payload))

        def worker() -> None:
            try:
                fn(emit)
            except Exception as exc:
                emit("error", {"message": str(exc)})
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)

        asyncio.create_task(asyncio.to_thread(worker))
        yield _sse("status", {"message": "已收到"})
        while True:
            item = await queue.get()
            if item is None:
                break
            yield item

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/api/chat")
async def chat(request: Request):
    body = await request.json()
    text = str(body.get("text", "")).strip()
    session_id = str(body.get("session_id") or "default")
    if not text:
        return JSONResponse({"error": "空消息"}, status_code=400)

    # 首轮可带阵容与烈度：前端新建话题时指定，之后由 restore 维持。
    if session_id not in _sessions and (body.get("speakers") or body.get("intensity")):
        _sessions[session_id] = Council(
            speakers=list(body["speakers"]) if body.get("speakers") else None,
            intensity=str(body["intensity"]) if body.get("intensity") else "sharp",
        )
    council = _council(session_id)
    return _stream(lambda emit: council.stream_turn(text, emit))


@app.post("/api/continue")
async def continue_debate(request: Request):
    """继续交锋：不依赖新问题，让角色接住上一句原话接着辩。"""
    body = await request.json()
    session_id = str(body.get("session_id") or "default")
    council = _council(session_id)
    return _stream(lambda emit: council.stream_continue(emit))


@app.get("/")
def index() -> FileResponse:
    return FileResponse(ROOT / "web" / "index.html")


@app.get("/people")
def people() -> FileResponse:
    return FileResponse(ROOT / "web" / "people.html")


if __name__ == "__main__":
    # 发布沙箱通过 PORT 环境变量注入端口；让 Python 自己读，避免 shell 展开问题。
    import os

    import uvicorn

    uvicorn.run(
        "server:app",
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "8765")),
    )
