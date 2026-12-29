"""Append-only SHA-256 hash-chain audit logger and verifier."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

GENESIS_HASH = b"\x00" * 32


def _canonical_payload(
    at_iso: str,
    actor: Optional[str],
    actor_role: Optional[str],
    acting_for: Optional[str],
    station_id: Optional[int],
    action: str,
    entity: str,
    entity_id: Optional[str],
    before: Optional[Dict[str, Any]],
    after: Optional[Dict[str, Any]],
    reason: Optional[str],
) -> bytes:
    payload = {
        "at": at_iso,
        "actor": actor,
        "actor_role": actor_role,
        "acting_for": acting_for,
        "station_id": station_id,
        "action": action,
        "entity": entity,
        "entity_id": entity_id,
        "before": before,
        "after": after,
        "reason": reason,
    }
    return json.dumps(payload, sort_keys=True, default=str, separators=(",", ":")).encode("utf-8")


def compute_row_hash(prev_hash: bytes, canonical_payload: bytes) -> bytes:
    return hashlib.sha256((prev_hash or GENESIS_HASH) + canonical_payload).digest()


async def append_audit(
    db: AsyncSession,
    *,
    action: str,
    entity: str,
    entity_id: Optional[str] = None,
    actor: Optional[str] = None,
    actor_role: Optional[str] = None,
    acting_for: Optional[str] = None,
    station_id: Optional[int] = None,
    before: Optional[Dict[str, Any]] = None,
    after: Optional[Dict[str, Any]] = None,
    reason: Optional[str] = None,
    ip: Optional[str] = None,
) -> Any:
    """Append an immutable hash-chained audit row.

    On PostgreSQL, the BEFORE INSERT trigger recomputes prev_hash/row_hash under
    advisory lock 7001. Computing it in Python as well guarantees identical
    integrity on SQLite dev/test databases.
    """
    from ..models.auth import AuditLog

    now = datetime.now(timezone.utc)
    at_iso = now.isoformat()

    res = await db.execute(select(AuditLog.row_hash).order_by(AuditLog.id.desc()).limit(1))
    last_hash = res.scalar_one_or_none()
    prev_hash = bytes(last_hash) if last_hash else GENESIS_HASH

    payload_bytes = _canonical_payload(
        at_iso=at_iso,
        actor=str(actor) if actor else None,
        actor_role=actor_role,
        acting_for=str(acting_for) if acting_for else None,
        station_id=station_id,
        action=action,
        entity=entity,
        entity_id=str(entity_id) if entity_id is not None else None,
        before=before,
        after=after,
        reason=reason,
    )
    row_hash = compute_row_hash(prev_hash, payload_bytes)

    row = AuditLog(
        at=now,
        actor=str(actor) if actor else None,
        actor_role=actor_role,
        acting_for=str(acting_for) if acting_for else None,
        station_id=station_id,
        action=action,
        entity=entity,
        entity_id=str(entity_id) if entity_id is not None else None,
        before=before,
        after=after,
        reason=reason,
        ip=ip,
        prev_hash=prev_hash,
        row_hash=row_hash,
        payload_canonical=payload_bytes.decode("utf-8"),
    )
    db.add(row)
    await db.flush()
    return row


async def verify_audit_chain(db: AsyncSession) -> Dict[str, Any]:
    """Verify full SHA-256 hash chain from genesis to head."""
    from ..models.auth import AuditLog

    res = await db.execute(select(AuditLog).order_by(AuditLog.id.asc()))
    rows = res.scalars().all()

    expected_prev = GENESIS_HASH
    checked = 0
    for row in rows:
        checked += 1
        actual_prev = bytes(row.prev_hash) if row.prev_hash is not None else GENESIS_HASH
        if actual_prev != expected_prev:
            return {
                "ok": False,
                "checked": checked,
                "broken_id": row.id,
                "reason": "prev_hash mismatch",
                "head_hash": expected_prev.hex(),
            }
        if row.payload_canonical is not None:
            canonical = row.payload_canonical.encode("utf-8")
        else:
            canonical = _canonical_payload(
                at_iso=row.at.isoformat() if row.at else "",
                actor=str(row.actor) if row.actor else None,
                actor_role=row.actor_role,
                acting_for=str(row.acting_for) if row.acting_for else None,
                station_id=row.station_id,
                action=row.action or "",
                entity=row.entity or "",
                entity_id=row.entity_id,
                before=row.before,
                after=row.after,
                reason=row.reason,
            )
        recomputed = compute_row_hash(actual_prev, canonical)
        if bytes(row.row_hash) != recomputed:
            return {
                "ok": False,
                "checked": checked,
                "broken_id": row.id,
                "reason": "row_hash mismatch",
                "head_hash": actual_prev.hex(),
            }
        expected_prev = bytes(row.row_hash)

    return {
        "ok": True,
        "checked": checked,
        "broken_id": None,
        "head_hash": expected_prev.hex() if rows else None,
    }
