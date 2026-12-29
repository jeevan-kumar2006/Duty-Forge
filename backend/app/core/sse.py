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
    "station.changed",
    "incident.changed",
    "roster.published",
    "assignment.changed",
    "domino.alert",
    "shortage",
    "approval.pending",
    "board.delta",
    "reminder",
    "drift",
}


Subscription = tuple[asyncio.Queue, frozenset[str] | None, frozenset[int] | None]


class SSEHub:
    def __init__(self) -> None:
        self._subscribers: Set[Subscription] = set()
        self._lock = asyncio.Lock()

    async def subscribe(
        self,
        topics: Optional[Set[str]] = None,
        station_ids: Optional[Set[int]] = None,
    ) -> Subscription:
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        # Snapshot the filters so the entry stays hashable until disconnect.
        entry = (
            q,
            frozenset(topics) if topics is not None else None,
            frozenset(station_ids) if station_ids is not None else None,
        )
        async with self._lock:
            self._subscribers.add(entry)
        return entry

    async def unsubscribe(self, entry: Subscription) -> None:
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
            if topics is not None and topic not in topics:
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
        q, subscribed_topics, _ = entry
        try:
            # Initial hello frame
            advertised = VALID_TOPICS if subscribed_topics is None else subscribed_topics
            yield f"event: connected\ndata: {json.dumps({'ok': True, 'topics': sorted(advertised)})}\n\n"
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
