"""Durable transactional SSE hub with scoped delivery, dedup, replay gap detection, and PG NOTIFY bridge."""
from __future__ import annotations

import asyncio
from collections import deque
import json
import logging
from datetime import datetime, timezone
from typing import Any, AsyncGenerator, Deque, Dict, Optional, Set
from uuid import uuid4

from sqlalchemy import select, text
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
    "notification.created",
}

# (queue, topics, allowed_station_ids, role, personnel_id)
Subscription = tuple[
    asyncio.Queue,
    frozenset[str] | None,
    frozenset[int] | None,
    Optional[str],
    Optional[str],
]


def _event_matches_subscriber(
    event: Dict[str, Any],
    topics: frozenset[str] | None,
    allowed_stations: frozenset[int] | None,
    role: Optional[str],
    personnel_id: Optional[str],
) -> bool:
    topic = event.get("topic")
    if topics is not None and topic not in topics:
        return False

    st_id = event.get("station_id")
    target_pid = event.get("target_personnel_id")
    target_role = event.get("target_role")

    # Strict PII & incident isolation for PERSONNEL role:
    # - incident.changed is ONLY delivered to the assigned responder
    # - any targeted personnel event is ONLY delivered to that officer
    if role == "PERSONNEL":
        if topic == "incident.changed":
            return bool(personnel_id and target_pid and target_pid == personnel_id)
        if target_pid is not None and target_pid != personnel_id:
            return False
        if target_role is not None and target_role != "PERSONNEL":
            return False
        if allowed_stations is not None and st_id is not None and st_id not in allowed_stations:
            return False
        return True

    # For non-PERSONNEL roles, enforce station scope and optional role targeting
    if allowed_stations is not None and st_id is not None and st_id not in allowed_stations:
        return False
    if target_role is not None and role not in {target_role, "SP", "SYSADMIN"}:
        return False
    return True


class SSEHub:
    def __init__(self) -> None:
        self._subscribers: Set[Subscription] = set()
        self._lock = asyncio.Lock()
        self._seq: int = 0
        self._history: Deque[Dict[str, Any]] = deque(maxlen=1000)
        self._seen_uids: Deque[str] = deque(maxlen=2000)
        self._seen_uid_set: Set[str] = set()

    async def subscribe(
        self,
        topics: Optional[Set[str]] = None,
        station_ids: Optional[Set[int]] = None,
        role: Optional[str] = None,
        personnel_id: Optional[str] = None,
    ) -> Subscription:
        q: asyncio.Queue = asyncio.Queue(maxsize=250)
        entry: Subscription = (
            q,
            frozenset(topics) if topics is not None else None,
            frozenset(station_ids) if station_ids is not None else None,
            role,
            personnel_id,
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
        *,
        target_role: Optional[str] = None,
        target_personnel_id: Optional[str] = None,
        event_id: Optional[int] = None,
        event_uid: Optional[str] = None,
    ) -> int:
        uid = event_uid or uuid4().hex
        async with self._lock:
            if uid in self._seen_uid_set:
                return event_id or self._seq
            self._seen_uids.append(uid)
            self._seen_uid_set.add(uid)
            if len(self._seen_uid_set) > 2200:
                self._seen_uid_set = set(self._seen_uids)

            if event_id is not None and event_id > self._seq:
                self._seq = event_id
            else:
                self._seq += 1
                event_id = self._seq

            event = {
                "id": event_id,
                "event_uid": uid,
                "topic": topic,
                "station_id": station_id,
                "target_role": target_role,
                "target_personnel_id": target_personnel_id,
                "at": datetime.now(timezone.utc).isoformat(),
                "payload": payload,
            }
            self._history.append(event)
            subs = list(self._subscribers)

        for q, topics, allowed_stations, role, pid in subs:
            if not _event_matches_subscriber(event, topics, allowed_stations, role, pid):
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
        role: Optional[str] = None,
        personnel_id: Optional[str] = None,
    ) -> list[Dict[str, Any]]:
        events, _gap = await self._replay_with_gap(
            since_id,
            topics=topics,
            station_ids=station_ids,
            role=role,
            personnel_id=personnel_id,
        )
        return events

    async def _replay_with_gap(
        self,
        since_id: int,
        topics: Optional[Set[str]] = None,
        station_ids: Optional[Set[int]] = None,
        role: Optional[str] = None,
        personnel_id: Optional[str] = None,
    ) -> tuple[list[Dict[str, Any]], bool]:
        """Return (replayed_events, gap_detected) using durable DB outbox first, falling back to in-memory buffer."""
        t_set = frozenset(topics) if topics is not None else None
        s_set = frozenset(station_ids) if station_ids is not None else None

        # Try durable EventOutbox table first
        try:
            from .db import SessionLocal
            from ..models.dynamic import EventOutbox

            async with SessionLocal() as db:
                rows = (
                    await db.execute(
                        select(EventOutbox)
                        .where(EventOutbox.id > since_id)
                        .order_by(EventOutbox.id.asc())
                        .limit(500)
                    )
                ).scalars().all()
                if rows:
                    out: list[Dict[str, Any]] = []
                    for r in rows:
                        ev = {
                            "id": r.id,
                            "event_uid": r.event_uid,
                            "topic": r.topic,
                            "station_id": r.station_id,
                            "target_role": r.target_role,
                            "target_personnel_id": r.target_personnel_id,
                            "at": r.created_at.isoformat() if r.created_at else datetime.now(timezone.utc).isoformat(),
                            "payload": r.payload or {},
                        }
                        if _event_matches_subscriber(ev, t_set, s_set, role, personnel_id):
                            out.append(ev)
                    return out, len(rows) >= 500
        except Exception:
            pass

        async with self._lock:
            hist = list(self._history)
            cur_seq = self._seq

        gap = False
        if since_id > cur_seq:
            # Server restarted with lower sequence than client cursor
            gap = True
        elif hist and since_id < int(hist[0].get("id", 0)) - 1:
            gap = True

        out = []
        for ev in hist:
            if int(ev.get("id", 0)) <= since_id:
                continue
            if _event_matches_subscriber(ev, t_set, s_set, role, personnel_id):
                out.append(ev)
        return out, gap

    async def stream(
        self,
        topics: Optional[Set[str]] = None,
        station_ids: Optional[Set[int]] = None,
        heartbeat_seconds: int = 15,
        since_id: Optional[int] = None,
        role: Optional[str] = None,
        personnel_id: Optional[str] = None,
    ) -> AsyncGenerator[str, None]:
        entry = await self.subscribe(
            topics=topics,
            station_ids=station_ids,
            role=role,
            personnel_id=personnel_id,
        )
        q, subscribed_topics, _, _, _ = entry
        try:
            yield (
                f"event: connected\n"
                f"data: {json.dumps({'topic': 'connected', 'topics': sorted(subscribed_topics or VALID_TOPICS), 'last_id': self._seq})}\n\n"
            )
            seen_ids: Set[int] = set()
            if since_id is not None and since_id >= 0:
                replayed, gap = await self._replay_with_gap(
                    since_id,
                    topics=topics,
                    station_ids=station_ids,
                    role=role,
                    personnel_id=personnel_id,
                )
                if gap:
                    yield f"event: resync\ndata: {json.dumps({'topic': 'resync.required', 'reason': 'replay_gap', 'last_id': self._seq})}\n\n"
                for ev in replayed:
                    ev_id = int(ev.get("id", 0))
                    seen_ids.add(ev_id)
                    yield f"event: {ev['topic']}\nid: {ev_id}\ndata: {json.dumps(ev)}\n\n"
            while True:
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=heartbeat_seconds)
                    ev_id = int(ev.get("id", 0))
                    if ev_id in seen_ids:
                        continue
                    seen_ids.add(ev_id)
                    if len(seen_ids) > 1000:
                        seen_ids.clear()
                    yield f"event: {ev['topic']}\nid: {ev_id}\ndata: {json.dumps(ev)}\n\n"
                except asyncio.TimeoutError:
                    yield f": heartbeat {datetime.now(timezone.utc).isoformat()}\n\n"
        except asyncio.CancelledError:
            return
        finally:
            await self.unsubscribe(entry)


sse_hub = SSEHub()


async def emit_event(
    topic: str,
    payload: Dict[str, Any],
    *,
    station_id: Optional[int] = None,
    target_role: Optional[str] = None,
    target_personnel_id: Optional[str] = None,
    event_uid: Optional[str] = None,
    db: Optional[AsyncSession] = None,
) -> int:
    """Persist event to durable EventOutbox, fan out to local SSE hub, and (on PostgreSQL) issue pg_notify."""
    uid = event_uid or uuid4().hex
    outbox_id: Optional[int] = None

    try:
        from ..models.dynamic import EventOutbox

        if db is not None:
            rec = EventOutbox(
                event_uid=uid,
                topic=topic,
                station_id=station_id,
                target_role=target_role,
                target_personnel_id=target_personnel_id,
                payload=payload,
                created_at=datetime.now(timezone.utc),
            )
            db.add(rec)
            await db.flush()
            outbox_id = rec.id
            await db.commit()
        else:
            from .db import SessionLocal

            async with SessionLocal() as sess:
                rec = EventOutbox(
                    event_uid=uid,
                    topic=topic,
                    station_id=station_id,
                    target_role=target_role,
                    target_personnel_id=target_personnel_id,
                    payload=payload,
                    created_at=datetime.now(timezone.utc),
                )
                sess.add(rec)
                await sess.commit()
                await sess.refresh(rec)
                outbox_id = rec.id
    except Exception as exc:
        logger.debug("EventOutbox write skipped (%s); continuing in-memory SSE fan-out", exc)

    ev_id = await sse_hub.publish(
        topic=topic,
        payload=payload,
        station_id=station_id,
        target_role=target_role,
        target_personnel_id=target_personnel_id,
        event_id=outbox_id,
        event_uid=uid,
    )

    if db is not None and settings.is_postgres:
        try:
            msg = json.dumps(
                {
                    "id": ev_id,
                    "event_uid": uid,
                    "topic": topic,
                    "station_id": station_id,
                    "target_role": target_role,
                    "target_personnel_id": target_personnel_id,
                    "payload": payload,
                }
            )
            await db.execute(text("SELECT pg_notify('duty_forge_events', :msg)"), {"msg": msg})
        except Exception as exc:
            logger.debug("pg_notify skipped: %s", exc)
    return ev_id
