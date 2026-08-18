"""会话管理端点"""

from typing import Literal, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ...session.store import get_session_store

router = APIRouter(prefix="/v1", tags=["Sessions"])


class SessionPatch(BaseModel):
    title: Optional[str] = Field(None, description="重命名")
    pinned: Optional[bool] = Field(None, description="是否固定到顶部")
    move: Optional[Literal["up", "down"]] = Field(None, description="在同组内上移或下移")


@router.get("/sessions")
async def list_sessions():
    """列出所有活跃会话"""
    store = get_session_store()
    sessions = await store.list_sessions()
    return {"sessions": sessions}


@router.get("/sessions/{session_id}")
async def get_session(session_id: str):
    """获取指定会话的消息历史"""
    store = get_session_store()
    meta = await store.get_meta(session_id)
    if meta is None:
        raise HTTPException(status_code=404, detail="Session not found")
    messages = await store.get_messages(session_id)
    return {
        **meta,
        "messages": [m.model_dump(exclude_none=True) for m in messages],
    }


@router.patch("/sessions/{session_id}")
async def patch_session(session_id: str, body: SessionPatch):
    """重命名、固定或调整会话顺序"""
    store = get_session_store()
    if body.title is None and body.pinned is None and body.move is None:
        raise HTTPException(status_code=400, detail="没有需要更新的字段")
    try:
        result = None
        if body.title is not None:
            result = await store.rename(session_id, body.title)
        if body.pinned is not None:
            result = await store.set_pinned(session_id, body.pinned)
        if body.move is not None:
            result = await store.move_session(session_id, body.move)
    except KeyError:
        raise HTTPException(status_code=404, detail="Session not found") from None
    return result or await store.get_meta(session_id)


@router.delete("/sessions/{session_id}")
async def delete_session(session_id: str):
    """删除指定会话"""
    store = get_session_store()
    deleted = await store.delete_session(session_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Session not found")
    return {"status": "deleted", "session_id": session_id}
