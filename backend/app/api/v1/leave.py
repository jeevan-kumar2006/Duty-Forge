"""Leave apply/list/preflight(shockwave)/approve/reject/balance endpoints."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from engine import StatusDelta, generate as engine_generate, replacements as engine_replacements, run_shockwave

from ...core.audit import append_audit
from ...core.db import get_db
from ...core.rbac import (
    Role,
    UserPrincipal,
    allowed_station_ids,
    assert_station_scope,
    get_current_user,
    require_roles,
)
from ...core.sse import emit_event
from ...models.dynamic import (
    Assignment,
    LeaveBalance,
    LeaveRequest,
    Notification,
    Roster,
    RosterSlot,
    StatusPeriod,
)
from ...models.static import DutyTemplate, Personnel
from ...schemas.roster import LeaveCreate, LeaveDecision
from ...services.availability import IST
from ...services.snapshot_builder import build_station_snapshot

from ...services.sms_service import officer_alert

router = APIRouter(prefix="/leave", tags=["leave"])


def _split_days_by_year(start_d: date, end_d: date) -> Dict[int, Decimal]:
    """Count inclusive leave days per calendar year (handles Dec->Jan year boundaries)."""
    counts: Dict[int, int] = {}
    cur = start_d
    while cur <= end_d:
        counts[cur.year] = counts.get(cur.year, 0) + 1
        cur += timedelta(days=1)
    return {yr: Decimal(n) for yr, n in counts.items()}


async def _find_affected_assignments(
    db: AsyncSession,
    personnel_id: str,
    station_id: int,
    start_d: date,
    end_d: date,
    *,
    include_candidates: bool = True,
) -> List[Dict[str, Any]]:
    """Find non-voided assignments overlapping [start_d, end_d] in non-superseded rosters."""
    win_start = datetime.combine(start_d, time(0, 0), tzinfo=IST).astimezone(timezone.utc)
    win_end = datetime.combine(end_d + timedelta(days=1), time(0, 0), tzinfo=IST).astimezone(timezone.utc)
    rows = (
        await db.execute(
            select(Assignment, RosterSlot, Roster)
            .join(RosterSlot, RosterSlot.id == Assignment.slot_id)
            .join(Roster, Roster.id == RosterSlot.roster_id)
            .where(
                Assignment.personnel_id == personnel_id,
                Assignment.voided.is_(False),
                Roster.state.in_(("DRAFT", "PROPOSED", "APPROVED", "PUBLISHED")),
                Assignment.during_start < win_end,
                Assignment.during_end > win_start,
            )
            .order_by(Assignment.during_start.asc())
        )
    ).all()
    if not rows:
        return []

    tpl_map = {t.id: t for t in (await db.execute(select(DutyTemplate))).scalars().all()}
    p_map = {
        p.id: p
        for p in (await db.execute(select(Personnel).where(Personnel.station_id == station_id))).scalars().all()
    }
    affected: List[Dict[str, Any]] = []
    cached_snaps: Dict[int, Any] = {}
    for a, rs, r in rows:
        tpl = tpl_map.get(rs.template_id)
        item: Dict[str, Any] = {
            "assignment_id": a.id,
            "roster_id": r.id,
            "roster_state": r.state,
            "roster_version": r.version,
            "slot_id": rs.id,
            "slot_key": rs.slot_key,
            "tpl_code": tpl.code if tpl else "",
            "tpl_name_en": tpl.name_en if tpl else "Duty",
            "during_start": a.during_start.isoformat() if a.during_start else None,
            "during_end": a.during_end.isoformat() if a.during_end else None,
            "candidates": [],
        }
        if include_candidates:
            if r.id not in cached_snaps:
                snap = await build_station_snapshot(db, r.station_id, r.start_date, r.end_date)
                prop = engine_generate(snap)
                cached_snaps[r.id] = (snap, prop)
            snap, prop = cached_snaps[r.id]
            cands = engine_replacements(snap, prop, rs.slot_key)
            item["candidates"] = [
                {
                    "personnel_id": c.get("officer_id") or c.get("id"),
                    "label": p_map[c["officer_id"]].label if c.get("officer_id") in p_map else c.get("officer_id"),
                    "name_en": p_map[c["officer_id"]].name_en if c.get("officer_id") in p_map else "",
                    "rank": p_map[c["officer_id"]].rank if c.get("officer_id") in p_map else "",
                    "score": c.get("score", 0.0),
                    "eligible": len(c.get("hard_violations") or []) == 0,
                }
                for c in cands
                if (c.get("officer_id") or c.get("id")) != personnel_id
                and len(c.get("hard_violations") or []) == 0
            ][:5]
        affected.append(item)
    return affected


@router.get("")
async def list_leaves(
    state: Optional[str] = Query(default=None),
    station_id: Optional[int] = Query(default=None),
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    q = select(LeaveRequest).order_by(LeaveRequest.id.desc())
    if state:
        q = q.where(LeaveRequest.state == state.upper())
    rows = (await db.execute(q)).scalars().all()
    p_map = {p.id: p for p in (await db.execute(select(Personnel))).scalars().all()}
    allowed = allowed_station_ids(user)

    out = []
    for lv in rows:
        p = p_map.get(lv.personnel_id)
        if not p:
            continue
        if user.role == Role.PERSONNEL.value and lv.personnel_id != user.personnel_id:
            continue
        if station_id is not None and p.station_id != station_id:
            continue
        if user.role != Role.PERSONNEL.value and allowed is not None and p.station_id not in allowed:
            continue
        out.append(
            {
                "id": lv.id,
                "personnel_id": lv.personnel_id,
                "label": p.label,
                "rank": p.rank,
                "name_en": p.name_en,
                "station_id": p.station_id,
                "kind": lv.kind,
                "start_date": lv.start_date.isoformat(),
                "end_date": lv.end_date.isoformat(),
                "state": lv.state,
                "reason": lv.reason,
                "preflight": lv.preflight,
            }
        )
    return out


@router.post("", status_code=201)
async def apply_leave(
    body: LeaveCreate,
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    target_pid = body.personnel_id or user.personnel_id
    if not target_pid:
        raise HTTPException(status_code=400, detail="personnel_id is required")
    if user.role == Role.PERSONNEL.value and target_pid != user.personnel_id:
        raise HTTPException(status_code=403, detail="Cannot apply leave for another officer")
    p = await db.get(Personnel, target_pid)
    if p is None:
        raise HTTPException(status_code=404, detail="Personnel not found")
    if user.role != Role.PERSONNEL.value:
        assert_station_scope(user, p.station_id)
    if body.end_date < body.start_date:
        raise HTTPException(status_code=400, detail="end_date must be >= start_date")

    # Validate overlapping PENDING or APPROVED leave requests
    overlap_lv = (
        await db.execute(
            select(LeaveRequest).where(
                LeaveRequest.personnel_id == target_pid,
                LeaveRequest.state.in_(("PENDING", "APPROVED")),
                LeaveRequest.start_date <= body.end_date,
                LeaveRequest.end_date >= body.start_date,
            )
        )
    ).scalars().first()
    if overlap_lv is not None:
        raise HTTPException(
            status_code=409,
            detail=f"Overlaps existing {overlap_lv.state} leave #{overlap_lv.id} ({overlap_lv.start_date} to {overlap_lv.end_date})",
        )

    # Validate leave balance per calendar year (handles Dec->Jan boundary)
    if body.kind != "W_OFF":
        by_year = _split_days_by_year(body.start_date, body.end_date)
        for yr, req_days in by_year.items():
            bal = await db.get(LeaveBalance, (target_pid, yr, body.kind))
            if bal is not None:
                remaining = bal.credit - bal.used
                if req_days > remaining:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Insufficient {body.kind} balance for {yr}: requested {float(req_days)}d, remaining {float(remaining)}d",
                    )

    lv = LeaveRequest(
        personnel_id=target_pid,
        kind=body.kind,
        start_date=body.start_date,
        end_date=body.end_date,
        state="PENDING",
        reason=body.reason,
        created_at=datetime.now(timezone.utc),
    )
    db.add(lv)
    await db.flush()
    db.add(
        Notification(
            to_role="SHO",
            station_id=p.station_id,
            kind="APPROVAL_PENDING",
            payload={"leave_id": lv.id, "personnel_id": target_pid, "label": p.label, "kind": body.kind},
        )
    )
    await append_audit(
        db,
        action="LEAVE_APPLY",
        entity="leave_request",
        entity_id=str(lv.id),
        actor=user.user_id,
        actor_role=user.role,
        station_id=p.station_id,
        after={"kind": body.kind, "start_date": body.start_date.isoformat(), "end_date": body.end_date.isoformat()},
        ip=user.ip,
    )
    await db.commit()
    await emit_event("approval.pending", {"leave_id": lv.id, "station_id": p.station_id}, station_id=p.station_id, db=db)
    return {"id": lv.id, "state": lv.state, "personnel_id": lv.personnel_id}


@router.get("/balance/{personnel_id}")
async def get_leave_balance(
    personnel_id: str,
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    p = await db.get(Personnel, personnel_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Personnel not found")
    if user.role == Role.PERSONNEL.value and user.personnel_id != personnel_id:
        raise HTTPException(status_code=403, detail="Access denied")
    rows = (
        await db.execute(select(LeaveBalance).where(LeaveBalance.personnel_id == personnel_id))
    ).scalars().all()
    return {
        "personnel_id": personnel_id,
        "balances": [
            {
                "year": r.year,
                "kind": r.kind,
                "credit": float(r.credit),
                "used": float(r.used),
                "remaining": float(r.credit - r.used),
            }
            for r in rows
        ],
    }


@router.post("/{leave_id}/preflight")
async def preflight_leave(
    leave_id: int,
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.DYSP, Role.SP, Role.SW, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    lv = await db.get(LeaveRequest, leave_id)
    if lv is None:
        raise HTTPException(status_code=404, detail="Leave request not found")
    p = await db.get(Personnel, lv.personnel_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Personnel not found")
    assert_station_scope(user, p.station_id)

    horizon_start = lv.start_date
    horizon_end = lv.start_date + timedelta(days=3)
    snap = await build_station_snapshot(
        db,
        p.station_id,
        horizon_start,
        horizon_end,
        as_of=datetime.combine(horizon_start, time(8, 0), tzinfo=timezone.utc),
    )
    delta = StatusDelta(
        officer_id=lv.personnel_id,
        status=lv.kind,
        start=datetime.combine(lv.start_date, time(0, 0), tzinfo=timezone.utc),
        end=datetime.combine(lv.end_date, time(23, 59), tzinfo=timezone.utc),
    )
    report = run_shockwave(snap, [delta], horizon_hours=72)
    affected = await _find_affected_assignments(
        db, lv.personnel_id, p.station_id, lv.start_date, lv.end_date, include_candidates=True
    )
    payload = {
        "ok": report.ok and len(affected) == 0,
        "horizon_hours": report.horizon_hours,
        "elapsed_ms": round(report.elapsed_ms, 3),
        "affected_assignments": affected,
        "first_cliff": (
            {
                "block_id": report.first_cliff.block_id,
                "tpl_code": report.first_cliff.tpl_code,
                "base_slack": report.first_cliff.base_slack,
                "new_slack": report.first_cliff.new_slack,
                "required": report.first_cliff.required,
                "eligible_free": report.first_cliff.eligible_free,
                "criticality": report.first_cliff.criticality,
                "cause": report.first_cliff.cause,
            }
            if report.first_cliff
            else None
        ),
        "cliffs": [
            {
                "block_id": c.block_id,
                "tpl_code": c.tpl_code,
                "base_slack": c.base_slack,
                "new_slack": c.new_slack,
                "required": c.required,
                "eligible_free": c.eligible_free,
                "criticality": c.criticality,
                "cause": c.cause,
            }
            for c in report.cliffs
        ],
        "suggestions": list(report.suggestions),
    }
    lv.preflight = payload
    await db.commit()
    return payload


@router.post("/{leave_id}/approve")
async def approve_leave(
    leave_id: int,
    body: LeaveDecision = LeaveDecision(),
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.DYSP, Role.SP)),
    db: AsyncSession = Depends(get_db),
):
    lv = await db.get(LeaveRequest, leave_id)
    if lv is None:
        raise HTTPException(status_code=404, detail="Leave request not found")
    p = await db.get(Personnel, lv.personnel_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Personnel not found")
    assert_station_scope(user, p.station_id)
    if lv.state != "PENDING":
        raise HTTPException(status_code=409, detail=f"Leave already {lv.state}")

    lv.state = "APPROVED"
    lv.decided_by = user.user_id
    lv.decided_at = datetime.now(timezone.utc)
    if body.note:
        lv.reason = f"{lv.reason or ''} | Decision: {body.note}".strip(" |")

    # Auto-insert status_period so engine/board immediately exclude the officer
    start_dt = datetime.combine(lv.start_date, time(0, 0), tzinfo=IST).astimezone(timezone.utc)
    end_dt = datetime.combine(lv.end_date, time(23, 59), tzinfo=IST).astimezone(timezone.utc)
    db.add(
        StatusPeriod(
            personnel_id=lv.personnel_id,
            status=lv.kind,
            during_start=start_dt,
            during_end=end_dt,
            location="Leave",
            source="LEAVE_APPROVAL",
            ref_id=lv.id,
            created_by=user.user_id,
        )
    )
    # Deduct leave balance per calendar year (supports year-boundary leave)
    by_year = _split_days_by_year(lv.start_date, lv.end_date)
    days_n = sum(by_year.values(), Decimal("0"))
    if lv.kind != "W_OFF":
        for yr, yr_days in by_year.items():
            bal = await db.get(LeaveBalance, (lv.personnel_id, yr, lv.kind))
            if bal is not None:
                if yr_days > (bal.credit - bal.used):
                    raise HTTPException(
                        status_code=400,
                        detail=f"Insufficient {lv.kind} balance for {yr}",
                    )
                bal.used = bal.used + yr_days

    affected = await _find_affected_assignments(
        db, lv.personnel_id, p.station_id, lv.start_date, lv.end_date, include_candidates=True
    )
    if affected:
        db.add(
            Notification(
                to_role="SHO",
                station_id=p.station_id,
                kind="REPLACEMENT_REQUIRED",
                payload={
                    "leave_id": lv.id,
                    "personnel_id": lv.personnel_id,
                    "label": p.label,
                    "affected_count": len(affected),
                    "affected_slots": [a["slot_id"] for a in affected],
                },
            )
        )

    db.add(
        Notification(
            to_personnel=lv.personnel_id,
            station_id=p.station_id,
            kind="LEAVE_APPROVED",
            payload={"leave_id": lv.id, "kind": lv.kind, "start_date": lv.start_date.isoformat()},
        )
    )
    if p:
        await officer_alert(db, lv.personnel_id, p.station_id, f"leave:{lv.id}:APPROVE", "Leave status updated")
    await append_audit(
        db,
        action="LEAVE_APPROVE",
        entity="leave_request",
        entity_id=str(lv.id),
        actor=user.user_id,
        actor_role=user.role,
        acting_for=user.acting_for,
        station_id=p.station_id,
        after={"state": "APPROVED", "days": float(days_n), "affected_assignments": len(affected)},
        reason=body.note,
        ip=user.ip,
    )
    await db.commit()
    await emit_event("board.delta", {"station_id": p.station_id, "leave_approved": lv.id}, station_id=p.station_id, db=db)
    return {"ok": True, "id": lv.id, "state": lv.state, "affected_assignments": affected}


@router.post("/{leave_id}/cancel")
async def cancel_leave(
    leave_id: int,
    body: LeaveDecision = LeaveDecision(),
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    lv = await db.get(LeaveRequest, leave_id)
    if lv is None:
        raise HTTPException(status_code=404, detail="Leave request not found")
    p = await db.get(Personnel, lv.personnel_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Personnel not found")
    if user.role == Role.PERSONNEL.value:
        if user.personnel_id != lv.personnel_id:
            raise HTTPException(status_code=403, detail="Cannot cancel another officer's leave")
    else:
        assert_station_scope(user, p.station_id)
    if lv.state not in {"PENDING", "APPROVED"}:
        raise HTTPException(status_code=409, detail=f"Cannot cancel leave in state {lv.state}")

    prev_state = lv.state
    lv.state = "CANCELLED"
    if body.note:
        lv.reason = f"{lv.reason or ''} | Cancelled: {body.note}".strip(" |")

    if prev_state == "APPROVED":
        # Restore balance per year and cancel linked StatusPeriod rows
        if lv.kind != "W_OFF":
            for yr, yr_days in _split_days_by_year(lv.start_date, lv.end_date).items():
                bal = await db.get(LeaveBalance, (lv.personnel_id, yr, lv.kind))
                if bal is not None:
                    bal.used = max(Decimal("0.0"), bal.used - yr_days)
        sps = (
            await db.execute(
                select(StatusPeriod).where(
                    StatusPeriod.personnel_id == lv.personnel_id,
                    StatusPeriod.source == "LEAVE_APPROVAL",
                    StatusPeriod.ref_id == lv.id,
                    StatusPeriod.cancelled.is_(False),
                )
            )
        ).scalars().all()
        for sp in sps:
            sp.cancelled = True
            sp.reason = body.note or "LEAVE_CANCELLED"

    if p:
        await officer_alert(db, lv.personnel_id, p.station_id, f"leave:{lv.id}:CANCEL", "Leave status updated")
    await append_audit(
        db,
        action="LEAVE_CANCEL",
        entity="leave_request",
        entity_id=str(lv.id),
        actor=user.user_id,
        actor_role=user.role,
        acting_for=user.acting_for,
        station_id=p.station_id,
        before={"state": prev_state},
        after={"state": "CANCELLED"},
        reason=body.note,
        ip=user.ip,
    )
    await db.commit()
    await emit_event("board.delta", {"station_id": p.station_id, "leave_cancelled": lv.id}, station_id=p.station_id, db=db)
    return {"ok": True, "id": lv.id, "state": lv.state}


@router.post("/{leave_id}/reject")
async def reject_leave(
    leave_id: int,
    body: LeaveDecision = LeaveDecision(),
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.DYSP, Role.SP)),
    db: AsyncSession = Depends(get_db),
):
    lv = await db.get(LeaveRequest, leave_id)
    if lv is None:
        raise HTTPException(status_code=404, detail="Leave request not found")
    p = await db.get(Personnel, lv.personnel_id)
    if p:
        assert_station_scope(user, p.station_id)
    lv.state = "REJECTED"
    lv.decided_by = user.user_id
    lv.decided_at = datetime.now(timezone.utc)
    if body.note:
        lv.reason = f"{lv.reason or ''} | Rejected: {body.note}".strip(" |")
    if p:
        await officer_alert(db, lv.personnel_id, p.station_id, f"leave:{lv.id}:REJECT", "Leave status updated")
    await append_audit(
        db,
        action="LEAVE_REJECT",
        entity="leave_request",
        entity_id=str(lv.id),
        actor=user.user_id,
        actor_role=user.role,
        acting_for=user.acting_for,
        station_id=p.station_id if p else None,
        after={"state": "REJECTED", "note": body.note},
        ip=user.ip,
    )
    await db.commit()
    return {"ok": True, "id": lv.id, "state": lv.state}
