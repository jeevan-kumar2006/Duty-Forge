"""Leave apply/list/preflight(shockwave)/approve/reject/balance endpoints."""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from engine import StatusDelta, run_shockwave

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
from ...models.dynamic import LeaveBalance, LeaveRequest, Notification, StatusPeriod
from ...models.static import Personnel
from ...schemas.roster import LeaveCreate, LeaveDecision
from ...services.snapshot_builder import build_station_snapshot

router = APIRouter(prefix="/leave", tags=["leave"])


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
    payload = {
        "ok": report.ok,
        "horizon_hours": report.horizon_hours,
        "elapsed_ms": round(report.elapsed_ms, 3),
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
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.DYSP, Role.SP, Role.SYSADMIN)),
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
    start_dt = datetime.combine(lv.start_date, time(0, 0), tzinfo=timezone.utc)
    end_dt = datetime.combine(lv.end_date, time(23, 59), tzinfo=timezone.utc)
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
    # Deduct leave balance
    bal = await db.get(LeaveBalance, (lv.personnel_id, lv.start_date.year, lv.kind))
    days_n = Decimal((lv.end_date - lv.start_date).days + 1)
    if bal:
        bal.used = bal.used + days_n

    db.add(
        Notification(
            to_personnel=lv.personnel_id,
            station_id=p.station_id,
            kind="LEAVE_APPROVED",
            payload={"leave_id": lv.id, "kind": lv.kind, "start_date": lv.start_date.isoformat()},
        )
    )
    await append_audit(
        db,
        action="LEAVE_APPROVE",
        entity="leave_request",
        entity_id=str(lv.id),
        actor=user.user_id,
        actor_role=user.role,
        acting_for=user.acting_for,
        station_id=p.station_id,
        after={"state": "APPROVED", "days": float(days_n)},
        ip=user.ip,
    )
    await db.commit()
    await emit_event("board.delta", {"station_id": p.station_id, "leave_approved": lv.id}, station_id=p.station_id, db=db)
    return {"ok": True, "id": lv.id, "state": lv.state}


@router.post("/{leave_id}/reject")
async def reject_leave(
    leave_id: int,
    body: LeaveDecision = LeaveDecision(),
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.DYSP, Role.SP, Role.SYSADMIN)),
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
