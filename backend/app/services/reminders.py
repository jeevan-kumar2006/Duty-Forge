"""Idempotent reminders for published, upcoming duties."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from ..core.security import decrypt_pii
from ..models.dynamic import Assignment, Notification, Roster, RosterSlot
from ..models.static import DutyTemplate, Personnel
from .sms_service import enqueue_sms, sms_mode


async def queue_reminders(db, station_id, hours_ahead, allowed):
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
    elif allowed is not None:
        q = q.where(Roster.station_id.in_(allowed))

    rows = (await db.execute(q)).all()
    reminded = 0
    sms_queued = 0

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
        if not sms_mode()["enabled"]:
            continue
        phone_raw = None
        if getattr(p, "phone_enc", None):
            try:
                phone_raw = decrypt_pii(p.phone_enc)
            except Exception:
                continue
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
        if rec is not None and rec.status == "QUEUED":
            sms_queued += 1

    await db.commit()
    sms_summary = None  # processed in the background
    return {
        "ok": True,
        "hours_ahead": hours_ahead,
        "reminded_in_app": reminded,
        "sms_queued": sms_queued,
        "sms_dispatched": sms_summary,
    }
