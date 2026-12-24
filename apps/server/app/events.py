from __future__ import annotations

import asyncio
from typing import Any

from sqlalchemy import func, select

from .db import SessionLocal
from .models import Session, SessionEvent
from .utils import iso, now_utc


class EventBus:
    def __init__(self) -> None:
        self._subs: dict[str, set[asyncio.Queue[dict[str, Any]]]] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def _lock(self, session_id: str) -> asyncio.Lock:
        lock = self._locks.get(session_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[session_id] = lock
        return lock

    def subscribe(self, session_id: str) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=2000)
        self._subs.setdefault(session_id, set()).add(queue)
        return queue

    def unsubscribe(self, session_id: str, queue: asyncio.Queue[dict[str, Any]]) -> None:
        subs = self._subs.get(session_id)
        if not subs:
            return
        subs.discard(queue)
        if not subs:
            self._subs.pop(session_id, None)

    def close_session(self, session_id: str) -> None:
        for queue in self._subs.pop(session_id, set()):
            if queue.full():
                queue.get_nowait()
            queue.put_nowait({"seq": 0, "type": "session.deleted", "payload": {}, "created_at": iso(now_utc())})
        self._locks.pop(session_id, None)

    async def emit(self, session_id: str, event_type: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        async with self._lock(session_id):
            with SessionLocal() as db:
                session = db.get(Session, session_id)
                if session is None:
                    raise KeyError(f"session not found: {session_id}")
                max_seq = db.scalar(
                    select(func.coalesce(func.max(SessionEvent.seq), 0)).where(
                        SessionEvent.session_id == session_id
                    )
                )
                event = SessionEvent(
                    session_id=session_id,
                    seq=int(max_seq or 0) + 1,
                    type=event_type,
                    payload=payload,
                    created_at=now_utc(),
                )
                session.updated_at = now_utc()
                db.add(event)
                db.commit()
                db.refresh(event)
                data = {
                    "seq": event.seq,
                    "type": event.type,
                    "payload": event.payload,
                    "created_at": iso(event.created_at),
                }
        for queue in list(self._subs.get(session_id, set())):
            try:
                queue.put_nowait(data)
            except asyncio.QueueFull:
                pass
        return data


bus = EventBus()


async def emit(session_id: str | None, event_type: str, payload: dict[str, Any] | None = None) -> dict[str, Any] | None:
    if not session_id:
        return None
    try:
        return await bus.emit(session_id, event_type, payload)
    except KeyError:
        return None
