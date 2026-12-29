"""SSE hub with in-process fan-out and safe PostgreSQL LISTEN/NOTIFY bridge."""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any, AsyncGenerator, Dict, Optional, Set

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .config import settings

logger = logging.getLogger(__name__)

VALID_TOPICS = {
    "roster.published",
    "assignment.changed",
    "domino.alert",
    "shortage",
    "approval.pending",
    "board.delta",
    "reminder",
    "drift",
}


class SSEHub:
    def __init__(self) -> None:
        self._subscribers: Set[tuple[asyncio.Queue, Optional[Set[str]], Optional[Set[int]]]] = set()
        self._lock = asyncio.Lock()

    async def subscribe(
        self,
        topics: Optional[Set[str]] = None,
        station_ids: Optional[Set[int]] = None,
    ) -> tuple[asyncio.Queue, Optional[Set[str]], Optional[Set[int]]]:
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        entry = (q, topics, station_ids)
        async with self._lock:
            self._subscribers.add(entry)
        return entry

    async def unsubscribe(self, entry: tuple[asyncio.Queue, Optional[Set[str]], Optional[Set[int]]]) -> None:
        async with self._lock:
            self._subscribers.discard(entry)

    async def publish(
        self,
        topic: str,
        payload: Dict[str, Any],
        station_id: Optional[int] = None,
    ) -> None:
        event = {
            "topic": topic,
            "station_id": station_id,
            "at": datetime.now(timezone.utc).isoformat(),
            "payload": payload,
        }
        async with self._lock:
            subs = list(self._subscribers)
        for q, topics, allowed_stations in subs:
            if topics and topic not in topics:
                continue
            if allowed_stations is not None and station_id is not None and station_id not in allowed_stations:
                continue
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                logger.warning("SSE queue full; dropping event %s", topic)

    async def stream(
        self,
        topics: Optional[Set[str]] = None,
        station_ids: Optional[Set[int]] = None,
        heartbeat_seconds: int = 15,
    ) -> AsyncGenerator[str, None]:
        entry = await self.subscribe(topics=topics, station_ids=station_ids)
        q = entry[0]
        try:
            # Initial hello frame
            yield f"event: connected\ndata: {json.dumps({'ok': True, 'topics': sorted(topics) if topics else sorted(VALID_TOPICS)})}\n\n"
            while True:
                try:
                    event = await asyncio.wait_for(q.get(), timeout=heartbeat_seconds)
                    yield f"event: {event['topic']}\ndata: {json.dumps(event, default=str)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            await self.unsubscribe(entry)


sse_hub = SSEHub()


async def emit_event(
    topic: str,
    payload: Dict[str, Any],
    *,
    station_id: Optional[int] = None,
    db: Optional[AsyncSession] = None,
) -> None:
    """Publish SSE event to local hub and (on PostgreSQL) issue pg_notify."""
    await sse_hub.publish(topic=topic, payload=payload, station_id=station_id)
    if db is not None and settings.is_postgres:
        try:
            msg = json.dumps(
                {"topic": topic, "station_id": station_id, "payload": payload},
                default=str,
            )
            await db.execute(text("SELECT pg_notify('dutyforge_events', :msg)"), {"msg": msg})
        except Exception as exc:  # pragma: no cover
            logger.debug("pg_notify failed cleanly: %s", exc)
