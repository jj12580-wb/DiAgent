"""会话存储 — 维护多轮对话上下文

默认写到 workspace/sessions/，容器重启后仍可恢复。
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections import OrderedDict
from pathlib import Path
from typing import Optional

from loguru import logger

from ..schemas.openai_types import ChatMessage

_SAFE_SESSION_ID = re.compile(r"^[A-Za-z0-9._-]{8,128}$")
_APP_ROOT = Path(__file__).resolve().parents[2]


def title_from_text(text: str, limit: int = 18) -> str:
    cleaned = " ".join((text or "").split()).strip()
    if not cleaned:
        return "新对话"
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[:limit].rstrip() + "…"


def clean_title(text: str, limit: int = 40) -> str:
    cleaned = " ".join((text or "").split()).strip()
    if not cleaned:
        return "新对话"
    return cleaned[:limit]


def _workspace_root() -> Path:
    from ..config import get_settings

    raw = (get_settings().agent_workspace or "workspace").strip()
    p = Path(raw)
    if p.is_absolute():
        return p.resolve()
    return (_APP_ROOT / raw).resolve()


def _sessions_dir() -> Path:
    path = _workspace_root() / "sessions"
    path.mkdir(parents=True, exist_ok=True)
    return path


class SessionStore:
    """磁盘会话存储，带 LRU 上限。"""

    def __init__(self, ttl: int = 86400, max_sessions: int = 200, max_messages: int = 50):
        self._ttl = ttl
        self._max_sessions = max_sessions
        self._max_messages = max_messages
        self._sessions: OrderedDict[str, dict] = OrderedDict()
        self._lock = asyncio.Lock()
        self._dir = _sessions_dir()
        self._load_from_disk()

    def _empty_entry(self) -> dict:
        now = time.time()
        return {
            "messages": [],
            "title": None,
            "title_refined": False,
            "title_locked": False,
            "pinned": False,
            "position": -now,
            "created": now,
            "last_access": now,
        }

    def _session_path(self, session_id: str) -> Optional[Path]:
        if not _SAFE_SESSION_ID.match(session_id):
            return None
        return self._dir / f"{session_id}.json"

    def _visible(self, entry: dict) -> bool:
        return bool(entry.get("messages") or entry.get("title") or entry.get("title_locked") or entry.get("pinned"))

    def _sort_key(self, item: tuple[str, dict]) -> tuple:
        sid, entry = item
        return (
            not bool(entry.get("pinned")),
            float(entry.get("position") or 0),
            -float(entry.get("last_access") or 0),
            sid,
        )

    def _ordered_ids(self, pinned: Optional[bool] = None) -> list[str]:
        items = []
        for sid, entry in self._sessions.items():
            if not self._visible(entry):
                continue
            if pinned is not None and bool(entry.get("pinned")) != pinned:
                continue
            items.append((sid, entry))
        items.sort(key=self._sort_key)
        return [sid for sid, _ in items]

    def _load_from_disk(self) -> None:
        loaded = 0
        for path in sorted(self._dir.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception as e:
                logger.warning(f"跳过损坏会话文件 {path.name}: {e}")
                continue
            sid = str(data.get("session_id") or path.stem)
            if not _SAFE_SESSION_ID.match(sid):
                continue
            messages: list[ChatMessage] = []
            for raw in data.get("messages") or []:
                try:
                    messages.append(ChatMessage.model_validate(raw))
                except Exception:
                    continue
            last_access = float(data.get("last_access") or time.time())
            position = data.get("position")
            if position is None:
                position = -last_access
            self._sessions[sid] = {
                "messages": messages,
                "title": data.get("title"),
                "title_refined": bool(data.get("title_refined")),
                "title_locked": bool(data.get("title_locked")),
                "pinned": bool(data.get("pinned")),
                "position": float(position),
                "created": float(data.get("created") or time.time()),
                "last_access": last_access,
            }
            loaded += 1
        if loaded:
            logger.info(f"已从磁盘加载 {loaded} 个会话: {self._dir}")

    def _persist(self, session_id: str) -> None:
        path = self._session_path(session_id)
        entry = self._sessions.get(session_id)
        if path is None or entry is None:
            return
        payload = {
            "session_id": session_id,
            "title": entry.get("title"),
            "title_refined": bool(entry.get("title_refined")),
            "title_locked": bool(entry.get("title_locked")),
            "pinned": bool(entry.get("pinned")),
            "position": entry.get("position"),
            "created": entry.get("created"),
            "last_access": entry.get("last_access"),
            "messages": [
                m.model_dump(exclude_none=True) if isinstance(m, ChatMessage) else m
                for m in entry.get("messages") or []
            ],
        }
        tmp = path.with_suffix(".json.tmp")
        try:
            tmp.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            tmp.replace(path)
        except Exception as e:
            logger.warning(f"保存会话失败 {session_id}: {e}")
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass

    def _remove_file(self, session_id: str) -> None:
        path = self._session_path(session_id)
        if path is None:
            return
        try:
            path.unlink(missing_ok=True)
        except Exception as e:
            logger.warning(f"删除会话文件失败 {session_id}: {e}")

    def _public(self, session_id: str, entry: dict) -> dict:
        return {
            "session_id": session_id,
            "title": entry.get("title") or "新对话",
            "message_count": len(entry.get("messages") or []),
            "created": entry.get("created"),
            "last_access": entry.get("last_access"),
            "pinned": bool(entry.get("pinned")),
            "position": entry.get("position"),
        }

    def _ensure_locked(self, session_id: str) -> dict:
        if session_id not in self._sessions:
            self._sessions[session_id] = self._empty_entry()
        return self._sessions[session_id]

    async def touch(self, session_id: str, title: Optional[str] = None) -> None:
        async with self._lock:
            entry = self._ensure_locked(session_id)
            entry["last_access"] = time.time()
            if title and not entry.get("title") and not entry.get("title_locked"):
                entry["title"] = title
            self._persist(session_id)

    async def get_messages(self, session_id: str) -> list[ChatMessage]:
        async with self._lock:
            entry = self._sessions.get(session_id)
            if entry is None:
                return []
            entry["last_access"] = time.time()
            return list(entry["messages"])

    async def has_session(self, session_id: str) -> bool:
        async with self._lock:
            return session_id in self._sessions

    async def append_messages(self, session_id: str, messages: list[ChatMessage]) -> None:
        async with self._lock:
            entry = self._ensure_locked(session_id)
            entry["messages"].extend(messages)
            if len(entry["messages"]) > self._max_messages:
                entry["messages"] = entry["messages"][-self._max_messages:]
            if not entry.get("title") and not entry.get("title_locked"):
                for msg in entry["messages"]:
                    if msg.role == "user" and msg.content:
                        entry["title"] = title_from_text(msg.content)
                        break
            entry["last_access"] = time.time()
            self._evict()
            self._persist(session_id)

    async def set_title(self, session_id: str, title: str, refined: bool = False) -> None:
        async with self._lock:
            entry = self._sessions.get(session_id)
            if not entry:
                return
            if entry.get("title_locked"):
                return
            cleaned = title_from_text(title, limit=18)
            if cleaned:
                entry["title"] = cleaned
            if refined:
                entry["title_refined"] = True
            entry["last_access"] = time.time()
            self._persist(session_id)

    async def rename(self, session_id: str, title: str) -> dict:
        async with self._lock:
            entry = self._ensure_locked(session_id)
            entry["title"] = clean_title(title)
            entry["title_locked"] = True
            entry["title_refined"] = True
            self._persist(session_id)
            return self._public(session_id, entry)

    async def set_pinned(self, session_id: str, pinned: bool) -> dict:
        async with self._lock:
            entry = self._ensure_locked(session_id)
            entry["pinned"] = bool(pinned)
            group = self._ordered_ids(pinned=bool(pinned))
            others = [sid for sid in group if sid != session_id]
            if others:
                top = float(self._sessions[others[0]].get("position") or 0)
                entry["position"] = top - 1
            else:
                entry["position"] = -time.time()
            self._persist(session_id)
            return self._public(session_id, entry)

    async def move_session(self, session_id: str, direction: str) -> dict:
        async with self._lock:
            entry = self._ensure_locked(session_id)
            group = self._ordered_ids(pinned=bool(entry.get("pinned")))
            if session_id not in group:
                group = self._ordered_ids()
            try:
                idx = group.index(session_id)
            except ValueError as exc:
                raise KeyError(session_id) from exc
            swap_with = idx - 1 if direction == "up" else idx + 1
            if swap_with < 0 or swap_with >= len(group):
                return self._public(session_id, entry)
            other_id = group[swap_with]
            other = self._sessions[other_id]
            entry["position"], other["position"] = other.get("position"), entry.get("position")
            self._persist(session_id)
            self._persist(other_id)
            return self._public(session_id, entry)

    async def get_title(self, session_id: str) -> Optional[str]:
        async with self._lock:
            entry = self._sessions.get(session_id)
            if not entry:
                return None
            return entry.get("title")

    async def get_meta(self, session_id: str) -> Optional[dict]:
        async with self._lock:
            entry = self._sessions.get(session_id)
            if not entry:
                return None
            return self._public(session_id, entry)

    async def needs_title_refine(self, session_id: str) -> bool:
        async with self._lock:
            entry = self._sessions.get(session_id)
            if not entry:
                return False
            if entry.get("title_locked"):
                return False
            return not bool(entry.get("title_refined"))

    async def delete_session(self, session_id: str) -> bool:
        async with self._lock:
            deleted = self._sessions.pop(session_id, None) is not None
            if deleted:
                self._remove_file(session_id)
            return deleted

    async def list_sessions(self) -> list[dict]:
        async with self._lock:
            result = []
            for sid in self._ordered_ids():
                result.append(self._public(sid, self._sessions[sid]))
            return result

    def _evict(self) -> None:
        while len(self._sessions) > self._max_sessions:
            victims = [
                sid for sid, entry in self._sessions.items()
                if not entry.get("pinned")
            ]
            if not victims:
                break
            victims.sort(key=lambda sid: float(self._sessions[sid].get("last_access") or 0))
            sid = victims[0]
            self._sessions.pop(sid, None)
            self._remove_file(sid)


_store: Optional[SessionStore] = None


def get_session_store() -> SessionStore:
    global _store
    if _store is None:
        from ..config import get_settings
        settings = get_settings()
        _store = SessionStore(
            ttl=settings.session_ttl,
            max_messages=settings.max_history_messages,
        )
    return _store
