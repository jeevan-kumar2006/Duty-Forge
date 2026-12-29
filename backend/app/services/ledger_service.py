"""Idempotent workload ledger service separating planned, cancelled, completed, and emergency work."""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Dict

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.dynamic import Assignment, Roster, RosterSlot, StrainLedger, WorkloadReceipt
from ..models.static import DutyTemplate


async def record_workload_completion(
    db: AsyncSession,
    *,
    personnel_id: str,
    on_date: date,
    source_kind: str,
    source_id: str,
    su: float,
    is_night: bool = False,
) -> Dict[str, Any]:
    """Idempotently record a completed duty or emergency response in WorkloadReceipt + StrainLedger."""
    existing = await db.get(WorkloadReceipt, (personnel_id, source_kind, str(source_id)))
    if existing is not None:
        return {
            "recorded": False,
            "duplicate": True,
            "personnel_id": personnel_id,
            "source_kind": source_kind,
            "source_id": str(source_id),
            "su": float(existing.su),
        }

    su_dec = Decimal(str(round(su, 2)))
    receipt = WorkloadReceipt(
        personnel_id=personnel_id,
        source_kind=source_kind,
        source_id=str(source_id),
        on_date=on_date,
        su=su_dec,
        is_night=is_night,
        recorded_at=datetime.now(timezone.utc),
    )
    db.add(receipt)

    if source_kind in {"COMPLETED_DUTY", "EMERGENCY_WORK"}:
        ledger = await db.get(StrainLedger, (personnel_id, on_date))
        if ledger is None:
            ledger = StrainLedger(
                personnel_id=personnel_id,
                on_date=on_date,
                su=su_dec,
                nights=1 if is_night else 0,
                decayed=su_dec,
            )
            db.add(ledger)
        else:
            ledger.su = Decimal(ledger.su or 0) + su_dec
            ledger.nights = int(ledger.nights or 0) + (1 if is_night else 0)
            ledger.decayed = Decimal(ledger.decayed or 0) + su_dec

    await db.flush()
    return {
        "recorded": True,
        "duplicate": False,
        "personnel_id": personnel_id,
        "source_kind": source_kind,
        "source_id": str(source_id),
        "su": float(su_dec),
    }


async def complete_assignment_workload(
    db: AsyncSession,
    assignment_id: int,
    *,
    actual_hours: float | None = None,
) -> Dict[str, Any]:
    """Idempotently credit a published, non-voided assignment to the officer's workload ledger, separating scheduled vs actual hours."""
    row = (
        await db.execute(
            select(Assignment, RosterSlot, Roster, DutyTemplate)
            .join(RosterSlot, RosterSlot.id == Assignment.slot_id)
            .join(Roster, Roster.id == RosterSlot.roster_id)
            .join(DutyTemplate, DutyTemplate.id == RosterSlot.template_id)
            .where(Assignment.id == assignment_id)
        )
    ).first()
    if row is None:
        raise ValueError(f"Assignment {assignment_id} not found")
    asn, _rs, roster, tpl = row
    if asn.voided:
        return await record_workload_completion(
            db,
            personnel_id=asn.personnel_id,
            on_date=asn.during_start.date(),
            source_kind="CANCELLED_DUTY",
            source_id=str(asn.id),
            su=0.0,
            is_night=False,
        )
    if roster.state != "PUBLISHED":
        raise ValueError(f"Assignment {assignment_id} belongs to non-published roster ({roster.state})")

    now = datetime.now(timezone.utc)
    sched_hours = max(1.0, (asn.during_end - asn.during_start).total_seconds() / 3600.0)
    ext_hours = float(asn.extended_minutes or 0) / 60.0
    resolved_actual_hours = (
        round(max(0.25, actual_hours), 2)
        if actual_hours is not None
        else round(sched_hours + ext_hours, 2)
    )
    if asn.actual_start is None:
        asn.actual_start = asn.during_start
    asn.actual_end = now
    asn.actual_hours = Decimal(str(resolved_actual_hours))
    asn.duty_status = "COMPLETED"

    base_su = float(tpl.strain_su or 1.0)
    hour_ratio = max(0.5, min(2.5, resolved_actual_hours / sched_hours))
    eff_su = round(base_su * (1.25 if tpl.is_night else 1.0) * hour_ratio, 2)
    res = await record_workload_completion(
        db,
        personnel_id=asn.personnel_id,
        on_date=asn.during_start.date(),
        source_kind="COMPLETED_DUTY",
        source_id=str(asn.id),
        su=eff_su,
        is_night=bool(tpl.is_night),
    )
    return {
        **res,
        "scheduled_hours": round(sched_hours, 2),
        "actual_hours": resolved_actual_hours,
        "duty_status": asn.duty_status,
    }
