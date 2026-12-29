"""Reports R1-R8, Notifications, Broadcasts, Audit log + chain verify, and SSE /stream."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Set

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.audit import append_audit, verify_audit_chain
from ...core.db import get_db
from ...core.rbac import (
    Role,
    UserPrincipal,
    allowed_station_ids,
    assert_station_scope,
    get_current_user,
    require_roles,
)
from ...core.sse import VALID_TOPICS, emit_event, sse_hub
from ...models.auth import AuditLog
from ...models.dynamic import Broadcast, Notification, ReportJob
from ...schemas.roster import BroadcastCreate
from ...services.reports import REPORT_CATALOG, generate_report

router = APIRouter(tags=["reports_notify_audit"])


@router.get("/reports")
async def list_report_catalog():
    return [{"code": k, "title_en": v[0], "title_kn": v[1]} for k, v in REPORT_CATALOG.items()]


@router.post("/reports/{code}")
async def create_report(
    code: str,
    fmt: str = Query(default="csv"),
    station_id: Optional[int] = Query(default=None),
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SP, Role.DYSP, Role.DCRB, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    if station_id is not None:
        assert_station_scope(user, station_id)
    try:
        job = await generate_report(db, code=code, fmt=fmt, by_user=user.username, station_id=station_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await append_audit(
        db,
        action="REPORT_EXPORT",
        entity="report_job",
        entity_id=str(job.id),
        actor=user.user_id,
        actor_role=user.role,
        station_id=station_id,
        after={"code": job.code, "fmt": job.fmt, "sha256": job.sha256_hex},
        ip=user.ip,
    )
    await db.commit()
    return {
        "job_id": job.id,
        "code": job.code,
        "fmt": job.fmt,
        "status": job.status,
        "sha256": job.sha256_hex,
        "download_url": f"/api/v1/reports/jobs/{job.id}/download",
    }


@router.get("/reports/jobs/{job_id}")
async def get_report_job(
    job_id: int,
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SP, Role.DYSP, Role.DCRB, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    job = await db.get(ReportJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Report job not found")
    return {
        "job_id": job.id,
        "code": job.code,
        "fmt": job.fmt,
        "status": job.status,
        "sha256": job.sha256_hex,
        "params": job.params,
        "by_user": job.by_user,
        "at": job.at.isoformat() if job.at else None,
        "download_url": f"/api/v1/reports/jobs/{job.id}/download",
    }


@router.get("/reports/jobs/{job_id}/download")
async def download_report_job(
    job_id: int,
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SP, Role.DYSP, Role.DCRB, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    job = await db.get(ReportJob, job_id)
    if job is None or not job.file_path:
        raise HTTPException(status_code=404, detail="Report file not found")
    fp = Path(job.file_path)
    if not fp.exists():
        raise HTTPException(status_code=404, detail="Report file missing on disk")
    media = "application/pdf" if job.fmt == "pdf" else ("text/html" if job.fmt == "html" else "text/csv")
    return FileResponse(path=str(fp), filename=fp.name, media_type=media)


@router.get("/notifications")
async def list_notifications(
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    allowed = allowed_station_ids(user)
    query = select(Notification).where(
        Notification.to_personnel.is_(None) | (Notification.to_personnel == user.personnel_id),
        Notification.to_role.is_(None) | (Notification.to_role == user.role),
    )
    if allowed is not None:
        query = query.where(Notification.station_id.is_(None) | Notification.station_id.in_(allowed))
    rows = await db.scalars(query.order_by(Notification.id.desc()).limit(100))
    out = []
    for n in rows:
        out.append(
            {
                "id": n.id,
                "kind": n.kind,
                "station_id": n.station_id,
                "payload": n.payload,
                "created_at": n.created_at.isoformat() if n.created_at else None,
                "read_at": n.read_at.isoformat() if n.read_at else None,
            }
        )
    return out


@router.post("/notifications/{notif_id}/read")
async def mark_notification_read(
    notif_id: int,
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    n = await db.get(Notification, notif_id)
    if n is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    allowed = allowed_station_ids(user)
    if ((n.to_personnel and n.to_personnel != user.personnel_id)
            or (n.to_role and n.to_role != user.role)
            or (allowed is not None and n.station_id is not None and n.station_id not in allowed)):
        raise HTTPException(404, "Notification not found")
    n.read_at = n.read_at or datetime.now(timezone.utc)
    await db.commit()
    return {"ok": True, "id": n.id}


@router.get("/broadcasts")
async def list_broadcasts(
    station_id: Optional[int] = Query(default=None),
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    q = select(Broadcast).order_by(Broadcast.id.desc()).limit(50)
    if station_id is not None:
        assert_station_scope(user, station_id)
        q = q.where((Broadcast.station_id == station_id) | (Broadcast.station_id.is_(None)))
    rows = (await db.execute(q)).scalars().all()
    return [
        {
            "id": b.id,
            "station_id": b.station_id,
            "author": b.author,
            "body_en": b.body_en,
            "body_kn": b.body_kn,
            "at": b.at.isoformat() if b.at else None,
        }
        for b in rows
    ]


@router.post("/broadcasts", status_code=201)
async def create_broadcast(
    body: BroadcastCreate,
    user: UserPrincipal = Depends(require_roles(Role.SW, Role.ASW, Role.SHO, Role.ACTING_PSI, Role.SP, Role.DYSP, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    if body.station_id is not None:
        assert_station_scope(user, body.station_id)
    b = Broadcast(
        station_id=body.station_id,
        author=user.username,
        body_en=body.body_en,
        body_kn=body.body_kn,
        at=datetime.now(timezone.utc),
    )
    db.add(b)
    await db.commit()
    await db.refresh(b)
    await emit_event("board.delta", {"broadcast_id": b.id}, station_id=body.station_id, db=db)
    return {"id": b.id, "ok": True}


@router.get("/audit")
async def list_audit(
    entity: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    user: UserPrincipal = Depends(require_roles(Role.DCRB, Role.SP, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    q = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)
    if user.role != "SP":
        q = q.where(AuditLog.entity != "incident")
    if entity:
        q = q.where(AuditLog.entity == entity)
    rows = (await db.execute(q)).scalars().all()
    return [
        {
            "id": r.id,
            "at": r.at.isoformat() if r.at else None,
            "actor": r.actor,
            "actor_role": r.actor_role,
            "acting_for": r.acting_for,
            "station_id": r.station_id,
            "action": r.action,
            "entity": r.entity,
            "entity_id": r.entity_id,
            "before": r.before,
            "after": r.after,
            "reason": r.reason,
            "prev_hash": bytes(r.prev_hash).hex() if r.prev_hash else None,
            "row_hash": bytes(r.row_hash).hex() if r.row_hash else None,
        }
        for r in rows
    ]


@router.get("/audit/verify")
async def verify_audit(
    user: UserPrincipal = Depends(require_roles(Role.DCRB, Role.SP, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    return await verify_audit_chain(db)


@router.get("/stream")
async def stream_events(
    topics: Optional[str] = Query(default=None),
    user: UserPrincipal = Depends(get_current_user),
):
    topic_set: Optional[Set[str]] = None
    if topics:
        parsed = {t.strip() for t in topics.split(",") if t.strip()}
        topic_set = parsed & VALID_TOPICS if parsed else None
    if user.role not in ("SP", "DYSP", "SHO"):
        topic_set = (VALID_TOPICS if topic_set is None else topic_set) - {"incident.changed"}
    station_set = allowed_station_ids(user)
    return StreamingResponse(
        sse_hub.stream(topics=topic_set, station_ids=station_set),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
