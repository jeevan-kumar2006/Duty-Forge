"""Reports R1-R8, Notifications, Broadcasts, Audit log + chain verify, and SSE /stream."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Optional, Set

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import select, case
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.audit import append_audit, verify_audit_chain
from ...core.db import SessionLocal, get_db
from ...core.rbac import (
    Role,
    UserPrincipal,
    _load_principal,
    allowed_station_ids,
    assert_station_scope,
    bearer_scheme,
    get_current_user,
    require_roles,
)
from ...core.sse import VALID_TOPICS, emit_event, sse_hub
from ...models.auth import AuditLog
from ...models.dynamic import Assignment, Broadcast, Notification, ReportJob, Roster, RosterSlot, SmsOutbox
from ...models.static import DutyTemplate, Personnel
from ...schemas.roster import BroadcastCreate
from ...services.reports import REPORT_CATALOG, generate_report
from ...services.sms_service import (
    dispatch_queued_sms,
    enqueue_sms,
    is_sms_live_armed,
    normalize_verified_phone,
    set_sms_live_armed,
)

router = APIRouter(tags=["reports_notify_audit"])


@router.get("/reports")
async def list_report_catalog():
    return [{"code": k, "title_en": v[0], "title_kn": v[1]} for k, v in REPORT_CATALOG.items()]


def _assert_report_job_scope(user: UserPrincipal, job: ReportJob) -> None:
    params = job.params or {}
    job_station_id = params.get("station_id")
    job_allowed = params.get("allowed_stations")
    user_allowed = allowed_station_ids(user)
    if user_allowed is None:
        return  # District-wide roles (SP/DCRB/SYSADMIN)
    if job_station_id is not None:
        assert_station_scope(user, int(job_station_id))
        return
    if isinstance(job_allowed, list) and job_allowed:
        if not set(int(x) for x in job_allowed).issubset(user_allowed):
            raise HTTPException(status_code=403, detail="Report job contains stations outside your authorized scope")
        return
    # District-wide job (station_id=None, allowed_stations=None) cannot be downloaded by a station/subdivision-scoped user
    raise HTTPException(status_code=403, detail="Access denied: district-wide report is outside your authorized scope")


@router.post("/reports/{code}")
async def create_report(
    code: str,
    fmt: str = Query(default="csv"),
    station_id: Optional[int] = Query(default=None),
    period_key: Optional[str] = Query(default=None),
    from_date: Optional[date] = Query(default=None),
    to_date: Optional[date] = Query(default=None),
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SP, Role.DYSP, Role.DCRB, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    allowed = allowed_station_ids(user)
    if station_id is not None:
        assert_station_scope(user, station_id)

    # Idempotent period summary scheduling: return existing job if period_key already generated
    if period_key:
        existing_jobs = (
            await db.execute(select(ReportJob).where(ReportJob.code == code.upper()).order_by(ReportJob.id.desc()).limit(50))
        ).scalars().all()
        for ej in existing_jobs:
            ep = ej.params or {}
            if ep.get("period_key") == period_key and ep.get("station_id") == station_id:
                return {
                    "job_id": ej.id,
                    "code": ej.code,
                    "fmt": ej.fmt,
                    "requested_fmt": ep.get("requested_fmt", ej.fmt),
                    "fallback_notice": ep.get("fallback_notice"),
                    "status": ej.status,
                    "sha256": ej.sha256_hex,
                    "deduplicated": True,
                    "download_url": f"/api/v1/reports/jobs/{ej.id}/download",
                }

    try:
        job = await generate_report(
            db,
            code=code,
            fmt=fmt,
            by_user=user.username,
            station_id=station_id,
            allowed_stations=sorted(allowed) if allowed is not None else None,
            period_key=period_key,
            from_date=from_date,
            to_date=to_date,
        )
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
    jp = job.params or {}
    return {
        "job_id": job.id,
        "code": job.code,
        "fmt": job.fmt,
        "requested_fmt": jp.get("requested_fmt", fmt),
        "fallback_notice": jp.get("fallback_notice"),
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
    _assert_report_job_scope(user, job)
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
    _assert_report_job_scope(user, job)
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
        Notification.to_user_id.is_(None) | (Notification.to_user_id == user.user_id),
        Notification.to_personnel.is_(None) | (Notification.to_personnel == user.personnel_id),
        Notification.to_role.is_(None) | (Notification.to_role == user.role),
    )
    if allowed is not None:
        query = query.where(Notification.station_id.is_(None) | Notification.station_id.in_(allowed))
    important = case((Notification.payload["priority"].as_string() == "important", 0), else_=1)
    query = query.order_by(Notification.read_at.is_not(None), important, Notification.id.desc())
    rows = list((await db.scalars(query.limit(100))).all())
    now = datetime.now(timezone.utc)
    marked_delivered = False
    out = []
    for n in rows:
        if n.delivered_at is None:
            n.delivered_at = now
            marked_delivered = True
        out.append(
            {
                "id": n.id,
                "kind": n.kind,
                "station_id": n.station_id,
                "payload": n.payload,
                "created_at": n.created_at.isoformat() if n.created_at else None,
                "delivered_at": n.delivered_at.isoformat() if n.delivered_at else None,
                "read_at": n.read_at.isoformat() if n.read_at else None,
                "acknowledged_at": n.acknowledged_at.isoformat() if n.acknowledged_at else None,
            }
        )
    if marked_delivered:
        await db.commit()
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
    if ((n.to_user_id and n.to_user_id != user.user_id)
            or (n.to_personnel and n.to_personnel != user.personnel_id)
            or (n.to_role and n.to_role != user.role)
            or (allowed is not None and n.station_id is not None and n.station_id not in allowed)):
        raise HTTPException(404, "Notification not found")
    now = datetime.now(timezone.utc)
    n.delivered_at = n.delivered_at or now
    n.read_at = n.read_at or now
    await db.commit()
    if n.to_user_id:
        await emit_event("notification.created", {"refresh": True}, station_id=n.station_id,
                         target_role=n.to_role, db=db)
    return {"ok": True, "id": n.id, "read_at": n.read_at.isoformat()}


@router.post("/notifications/{notif_id}/acknowledge")
async def acknowledge_notification(
    notif_id: int,
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    n = await db.get(Notification, notif_id)
    if n is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    allowed = allowed_station_ids(user)
    if ((n.to_user_id and n.to_user_id != user.user_id)
            or (n.to_personnel and n.to_personnel != user.personnel_id)
            or (n.to_role and n.to_role != user.role)
            or (allowed is not None and n.station_id is not None and n.station_id not in allowed)):
        raise HTTPException(404, "Notification not found")
    now = datetime.now(timezone.utc)
    n.delivered_at = n.delivered_at or now
    n.read_at = n.read_at or now
    n.acknowledged_at = n.acknowledged_at or now
    await db.commit()
    return {
        "ok": True,
        "id": n.id,
        "delivered_at": n.delivered_at.isoformat(),
        "read_at": n.read_at.isoformat(),
        "acknowledged_at": n.acknowledged_at.isoformat(),
    }


@router.get("/sms/logs")
async def list_sms_logs(
    limit: int = Query(default=100, ge=1, le=500),
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SP, Role.DYSP, Role.DCRB, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    allowed = allowed_station_ids(user)
    q = select(SmsOutbox).order_by(SmsOutbox.id.desc()).limit(limit)
    if allowed is not None:
        q = q.where(SmsOutbox.station_id.in_(allowed))
    rows = (await db.execute(q)).scalars().all()
    return [
        {
            "id": r.id,
            "idempotency_key": r.idempotency_key,
            "personnel_id": r.personnel_id,
            "station_id": r.station_id,
            "phone_masked": f"***{r.phone_e164[-4:]}" if r.phone_e164 and len(r.phone_e164) >= 4 else "***",
            "lang": r.lang,
            "template_code": r.template_code,
            "status": r.status,
            "provider": r.provider,
            "attempts": r.attempts,
            "last_error": r.last_error,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "sent_at": r.sent_at.isoformat() if r.sent_at else None,
        }
        for r in rows
    ]


@router.post("/sms/dispatch")
async def trigger_sms_dispatch(
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.SP, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    return await dispatch_queued_sms(db)


@router.get("/notifications/sms/mode")
async def get_sms_live_mode(
    user: UserPrincipal = Depends(
        require_roles(Role.SYSADMIN, Role.SP, Role.DYSP, Role.SHO, Role.ACTING_PSI, Role.SW)
    ),
):
    return {"enabled": is_sms_live_armed()}


@router.post("/notifications/sms/mode")
async def set_sms_live_mode(
    body: dict,
    user: UserPrincipal = Depends(
        require_roles(Role.SYSADMIN, Role.SP, Role.DYSP, Role.SHO, Role.ACTING_PSI, Role.SW)
    ),
    db: AsyncSession = Depends(get_db),
):
    if "enabled" not in body or not isinstance(body["enabled"], bool):
        raise HTTPException(status_code=400, detail="Field 'enabled' (boolean) is required.")
    prev = is_sms_live_armed()
    now_armed = set_sms_live_armed(body["enabled"])
    await append_audit(
        db,
        action="SMS_LIVE_MODE_TOGGLE",
        entity="sms_gateway",
        entity_id="textbee",
        actor=user.user_id,
        actor_role=user.role,
        acting_for=user.acting_for,
        before={"enabled": prev},
        after={"enabled": now_armed},
        ip=user.ip,
    )
    await db.commit()
    return {"ok": True, "enabled": now_armed}


@router.post("/notifications/sms/test")
async def send_test_sms(
    body: dict,
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SP, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Send 1 test SMS (or dry-run preview) through the safe TextBee/simulated outbox pipeline."""
    phone_raw = str(body.get("phone") or "").strip()
    phone = normalize_verified_phone(phone_raw)
    if not phone:
        raise HTTPException(status_code=400, detail="Valid E.164 or 10-digit phone number is required.")
    custom_msg = str(body.get("message") or "").strip() or None
    idem_key = f"sms-test:{user.user_id}:{int(datetime.now(timezone.utc).timestamp() * 1000)}"
    rec = await enqueue_sms(
        db,
        idempotency_key=idem_key,
        phone_raw=phone,
        template_code="SMS_TEST",
        lang="en",
        station_id=next(iter(user.station_ids), None),
        ref_entity="sms_test",
        ref_id=user.user_id,
        params={"ts": datetime.now(timezone.utc).strftime("%H:%M UTC")},
        custom_message=custom_msg,
    )
    if rec is None:
        raise HTTPException(status_code=400, detail="Unable to enqueue test SMS.")
    summary = await dispatch_queued_sms(db, max_batch=5)
    await db.refresh(rec)
    return {
        "ok": rec.status in {"SENT", "DRY_RUN", "SIMULATED"},
        "status": rec.status,
        "sms_live_armed": is_sms_live_armed(),
        "provider": rec.provider,
        "idempotency_key": rec.idempotency_key,
        "phone_masked": f"***{rec.phone_e164[-4:]}",
        "message_preview": rec.message_text,
        "message_len": len(rec.message_text),
        "last_error": rec.last_error,
        "dispatch_summary": summary,
    }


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
    await emit_event("broadcast.created", {"broadcast_id": b.id, "station_id": body.station_id}, station_id=body.station_id, db=db)
    await emit_event("board.delta", {"broadcast_id": b.id}, station_id=body.station_id, db=db)
    return {"id": b.id, "ok": True}


@router.post("/notifications/reminders/dispatch")
async def dispatch_upcoming_duty_reminders(
    station_id: Optional[int] = Query(default=None),
    hours_ahead: int = Query(default=12, ge=1, le=72),
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SP, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Trigger idempotent upcoming duty reminders (in-app + allowlisted SMS) for shifts starting within hours_ahead."""
    if station_id is not None:
        assert_station_scope(user, station_id)
    now = datetime.now(timezone.utc)
    cutoff = now + timedelta(hours=hours_ahead)
    q = (
        select(Assignment, RosterSlot, Roster, Personnel, DutyTemplate)
        .join(RosterSlot, RosterSlot.id == Assignment.slot_id)
        .join(Roster, Roster.id == RosterSlot.roster_id)
        .join(Personnel, Personnel.id == Assignment.personnel_id)
        .join(DutyTemplate, DutyTemplate.id == RosterSlot.template_id)
        .where(
            Roster.state == "PUBLISHED",
            Assignment.voided.is_(False),
            Assignment.during_start >= now,
            Assignment.during_start <= cutoff,
        )
    )
    if station_id is not None:
        q = q.where(Roster.station_id == station_id)
    else:
        allowed = allowed_station_ids(user)
        if allowed is not None:
            q = q.where(Roster.station_id.in_(allowed))

    rows = (await db.execute(q)).all()
    reminded = 0
    sms_queued = 0
    from ...core.security import decrypt_pii

    for asn, _rs, r, p, tpl in rows:
        existing_notifs = (
            await db.execute(
                select(Notification).where(
                    Notification.to_personnel == p.id,
                    Notification.kind == "REMINDER",
                )
            )
        ).scalars().all()
        already = any(
            isinstance(n.payload, dict) and n.payload.get("assignment_id") == asn.id
            for n in existing_notifs
        )
        if not already:
            db.add(
                Notification(
                    to_personnel=p.id,
                    station_id=r.station_id,
                    kind="REMINDER",
                    payload={
                        "assignment_id": asn.id,
                        "roster_id": r.id,
                        "tpl_code": tpl.code,
                        "title": f"Upcoming Duty Reminder: {tpl.name_en}",
                        "message": f"Reminder: {tpl.name_en} starts at {asn.during_start.strftime('%Y-%m-%d %H:%M UTC')}.",
                    },
                    created_at=now,
                )
            )
            reminded += 1
        phone_raw = None
        if getattr(p, "phone_enc", None):
            try:
                phone_raw = decrypt_pii(p.phone_enc)
            except Exception:
                phone_raw = None
        rec = await enqueue_sms(
            db,
            idempotency_key=f"rem:{asn.id}:{p.id}",
            phone_raw=phone_raw,
            template_code="DUTY_REMINDER",
            personnel_id=p.id,
            station_id=r.station_id,
            ref_entity="assignment",
            ref_id=str(asn.id),
            require_allowlist=True,
        )
        if rec is not None:
            sms_queued += 1

    await db.commit()
    sms_summary = await dispatch_queued_sms(db, max_batch=50) if is_sms_live_armed() else None
    return {
        "ok": True,
        "hours_ahead": hours_ahead,
        "reminded_in_app": reminded,
        "sms_queued": sms_queued,
        "sms_dispatched": sms_summary,
    }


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
    request: Request,
    topics: Optional[str] = Query(default=None),
    since_id: Optional[int] = Query(default=None),
    last_event_id: Optional[str] = Header(default=None, alias="Last-Event-ID"),
    creds: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
):
    # Authenticate inside a short-lived DB session so StreamingResponse never holds a DB connection open
    async with SessionLocal() as db:
        user = await _load_principal(request=request, creds=creds, db=db)

    topic_set: Optional[Set[str]] = None
    if topics:
        parsed = {t.strip() for t in topics.split(",") if t.strip()}
        topic_set = parsed & VALID_TOPICS if parsed else None
    if user.role not in ("SP", "DYSP", "SHO", "ACTING_PSI", "PERSONNEL"):
        topic_set = (VALID_TOPICS if topic_set is None else topic_set) - {"incident.changed"}
    station_set = allowed_station_ids(user)
    replay_cursor = since_id
    if replay_cursor is None and last_event_id and last_event_id.isdigit():
        replay_cursor = int(last_event_id)
    return StreamingResponse(
        sse_hub.stream(
            topics=topic_set,
            station_ids=station_set,
            since_id=replay_cursor,
            role=user.role,
            personnel_id=user.personnel_id,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
