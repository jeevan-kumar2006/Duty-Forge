"""SSE hub with in-process fan-out and safe PostgreSQL LISTEN/NOTIFY bridge."""
from __future__ import annotations

import asyncio
from collections import deque
import json
import logging
from datetime import datetime, timezone
from typing import Any, AsyncGenerator, Deque, Dict, Optional, Set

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
        self._seq: int = 0
        self._history: Deque[Dict[str, Any]] = deque(maxlen=500)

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
    ) -> int:
        async with self._lock:
            self._seq += 1
            event_id = self._seq
            event = {
                "id": event_id,
                "topic": topic,
                "station_id": station_id,
                "at": datetime.now(timezone.utc).isoformat(),
                "payload": payload,
            }
            self._history.append(event)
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
        return event_id

    async def replay_since(
        self,
        since_id: int,
        topics: Optional[Set[str]] = None,
        station_ids: Optional[Set[int]] = None,
    ) -> list[Dict[str, Any]]:
        async with self._lock:
            hist = list(self._history)
        out: list[Dict[str, Any]] = []
        for ev in hist:
            if int(ev.get("id", 0)) <= since_id:
                continue
            if topics is not None and ev["topic"] not in topics:
                continue
            st_id = ev.get("station_id")
            if station_ids is not None and st_id is not None and st_id not in station_ids:
                continue
            out.append(ev)
        return out

    async def stream(
        self,
        topics: Optional[Set[str]] = None,
        station_ids: Optional[Set[int]] = None,
        heartbeat_seconds: int = 15,
        since_id: Optional[int] = None,
    ) -> AsyncGenerator[str, None]:
        entry = await self.subscribe(topics=topics, station_ids=station_ids)
        q, subscribed_topics, _ = entry
        try:
            # Initial hello frame
            advertised = VALID_TOPICS if subscribed_topics is None else subscribed_topics
            yield f"event: connected\ndata: {json.dumps({'ok': True, 'topics': sorted(advertised), 'last_id': self._seq})}\n\n"
            if since_id is not None and since_id >= 0:
                missed = await self.replay_since(since_id, topics=topics, station_ids=station_ids)
                for ev in missed:
                    yield f"event: {ev['topic']}\nid: {ev['id']}\ndata: {json.dumps(ev, default=str)}\n\n"
            while True:
                try:
                    event = await asyncio.wait_for(q.get(), timeout=heartbeat_seconds)
                    yield f"event: {event['topic']}\nid: {event['id']}\ndata: {json.dumps(event, default=str)}\n\n"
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
