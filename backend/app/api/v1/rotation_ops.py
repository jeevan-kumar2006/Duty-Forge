"""Rotation queues, capacity-aware weekly-off planner, Live Rotation Simulator, and Out-of-District deployments."""
from __future__ import annotations

from dataclasses import asdict
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from engine import (
    SimulationDisruption,
    generate as engine_generate,
    plan_capacity_aware_weekly_offs,
    run_acceptance_demo_suite,
    simulate_rotation_disruption,
)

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
    Notification,
    OutOfDistrictDeployment,
    Roster,
    RosterSlot,
    RotationQueueState,
    StatusPeriod,
)
from ...models.static import DutyTemplate, Personnel
from ...services.availability import IST, compute_station_availability
from ...services.snapshot_builder import build_station_snapshot

from ...services.sms_service import officer_alert

router = APIRouter(tags=["rotation_ops"])


class WeeklyOffPlanRequest(BaseModel):
    station_id: int
    start_date: date
    days: int = Field(default=7, ge=1, le=14)
    officer_ids: List[str] = Field(default_factory=list)
    target_rank: Optional[str] = None
    min_reserve_floor: int = Field(default=0, ge=0, le=10)


class DisruptionIn(BaseModel):
    kind: Literal["LEAVE", "ABSENCE", "WEEKLY_OFF", "EMERGENCY", "OUT_OF_DISTRICT"]
    officer_id: str
    start_date: date
    end_date: Optional[date] = None
    destination: str = ""
    reason: str = ""
    travel_hours: int = Field(default=0, ge=0, le=48)
    recovery_hours: int = Field(default=0, ge=0, le=48)


class SimulateRequest(BaseModel):
    station_id: int
    start_date: date
    days: int = Field(default=7, ge=1, le=14)
    scenario_label: str = "Operational Disruption Simulation"
    disruptions: List[DisruptionIn] = Field(default_factory=list)
    weekly_off_officer_ids: List[str] = Field(default_factory=list)


class SimulateApplyMove(BaseModel):
    slot_key: str
    removed_officer_id: str
    replacement_officer_id: str
    reason: str = "SHO approved live simulator recovery"


class SimulateApplyRequest(BaseModel):
    station_id: int
    roster_id: Optional[int] = None
    moves: List[SimulateApplyMove] = Field(default_factory=list)
    note: str = "Approved from Live Rotation Simulator"


class OutOfDistrictCreate(BaseModel):
    station_id: int
    personnel_id: str
    kind: Literal["SCHEDULED", "EMERGENCY"] = "SCHEDULED"
    destination: str = Field(..., min_length=2, max_length=200)
    authority: str = Field(..., min_length=2, max_length=160)
    purpose: Optional[str] = None
    depart_at: datetime
    return_at: datetime
    travel_hours: int = Field(default=2, ge=0, le=48)
    recovery_hours: int = Field(default=12, ge=0, le=48)


def _serialize_wo_plan(plan: Any) -> Dict[str, Any]:
    return {
        "ok": plan.ok,
        "pattern": plan.pattern,
        "requested_count": plan.requested_count,
        "granted_count": plan.granted_count,
        "deferred_officer_ids": list(plan.deferred_officer_ids),
        "escalated_reasons": list(plan.escalated_reasons),
        "unsafe_blocked": plan.unsafe_blocked,
        "summary": plan.summary,
        "days": [
            {
                "date_iso": d.date_iso,
                "eligible_pool": d.eligible_pool,
                "mandatory_required": d.mandatory_required,
                "relief_capacity": d.relief_capacity,
                "granted_officer_ids": list(d.granted_officer_ids),
                "granted_labels": list(d.granted_labels),
                "remaining_slack": d.remaining_slack,
                "safe": d.safe,
                "note": d.note,
            }
            for d in plan.days
        ],
    }


def _serialize_sim_result(res: Any) -> Dict[str, Any]:
    return {
        "ok": res.ok,
        "scenario_label": res.scenario_label,
        "preserved_assignments": res.preserved_assignments,
        "changed_assignments": res.changed_assignments,
        "uncovered_slots": res.uncovered_slots,
        "strength_before": dict(res.strength_before),
        "strength_after": dict(res.strength_after),
        "moves": [asdict(m) for m in res.moves],
        "timeline": [
            {
                "stage": st.stage,
                "title": st.title,
                "detail": st.detail,
                "affected_officer_ids": list(st.affected_officer_ids),
                "affected_slot_ids": list(st.affected_slot_ids),
                "tone": st.tone,
            }
            for st in res.timeline
        ],
        "recovery_options": list(res.recovery_options),
        "weekly_off_plan": _serialize_wo_plan(res.weekly_off_plan) if res.weekly_off_plan else None,
        "elapsed_ms": res.elapsed_ms,
    }


@router.get("/rotation/queues")
async def list_rotation_queues(
    station_id: int = Query(...),
    duty_code: Optional[str] = Query(default=None),
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    assert_station_scope(user, station_id)
    q = select(RotationQueueState).where(RotationQueueState.station_id == station_id)
    if duty_code:
        q = q.where(RotationQueueState.duty_code == duty_code)
    q = q.order_by(RotationQueueState.duty_code.asc(), RotationQueueState.completed_turns.asc(), RotationQueueState.queue_pos.asc())
    rows = (await db.execute(q)).scalars().all()
    p_map = {
        p.id: p
        for p in (await db.execute(select(Personnel).where(Personnel.station_id == station_id))).scalars().all()
    }
    return [
        {
            "duty_code": r.duty_code,
            "personnel_id": r.personnel_id,
            "label": p_map[r.personnel_id].label if r.personnel_id in p_map else r.personnel_id,
            "name_en": p_map[r.personnel_id].name_en if r.personnel_id in p_map else "",
            "rank": r.rank,
            "queue_pos": r.queue_pos,
            "completed_turns": r.completed_turns,
            "skipped_turns": r.skipped_turns,
            "deferred_offs": r.deferred_offs,
            "last_served_at": r.last_served_at.isoformat() if r.last_served_at else None,
        }
        for r in rows
    ]


@router.post("/rotation/weekly-off/plan")
async def compute_weekly_off_plan(
    body: WeeklyOffPlanRequest,
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SW, Role.SP, Role.DYSP, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    assert_station_scope(user, body.station_id)
    end_d = body.start_date + timedelta(days=max(1, body.days) - 1)
    snap = await build_station_snapshot(db, body.station_id, body.start_date, end_d)
    officer_ids = body.officer_ids
    if not officer_ids:
        rk = body.target_rank or "PC"
        officer_ids = [o.id for o in snap.officers if not o.aux and o.rank == rk][:5]

    rq_rows = (
        await db.execute(
            select(RotationQueueState).where(RotationQueueState.station_id == body.station_id)
        )
    ).scalars().all()
    deferred_map: Dict[str, int] = {}
    for r in rq_rows:
        deferred_map[r.personnel_id] = max(deferred_map.get(r.personnel_id, 0), int(r.deferred_offs or 0))

    plan = plan_capacity_aware_weekly_offs(
        snap,
        officer_ids,
        start_date=body.start_date,
        days=body.days,
        target_rank=body.target_rank,
        deferred_off_counts=deferred_map,
        min_reserve_floor=body.min_reserve_floor,
    )
    return _serialize_wo_plan(plan)


@router.post("/rotation/simulate")
async def run_live_rotation_simulator(
    body: SimulateRequest,
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SW, Role.SP, Role.DYSP, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Run Live Rotation Simulator using real station data and real engine (zero DB writes)."""
    assert_station_scope(user, body.station_id)
    end_d = body.start_date + timedelta(days=max(1, body.days) - 1)
    snap = await build_station_snapshot(db, body.station_id, body.start_date, end_d)
    baseline = engine_generate(snap, include_evaluations=False)

    disruptions: List[SimulationDisruption] = []
    for d in body.disruptions:
        d_end = d.end_date or d.start_date
        disruptions.append(
            SimulationDisruption(
                kind=d.kind,
                officer_id=d.officer_id,
                start=datetime.combine(d.start_date, time.min, tzinfo=IST).astimezone(timezone.utc),
                end=datetime.combine(d_end, time.max, tzinfo=IST).astimezone(timezone.utc),
                destination=d.destination,
                reason=d.reason,
                travel_hours=d.travel_hours,
                recovery_hours=d.recovery_hours,
            )
        )

    sim_res = simulate_rotation_disruption(
        snap,
        baseline,
        disruptions,
        scenario_label=body.scenario_label,
    )
    out = _serialize_sim_result(sim_res)
    if body.weekly_off_officer_ids:
        wo = plan_capacity_aware_weekly_offs(
            snap,
            body.weekly_off_officer_ids,
            start_date=body.start_date,
            days=body.days,
        )
        out["weekly_off_plan"] = _serialize_wo_plan(wo)
    return out


@router.post("/rotation/simulate/apply")
async def apply_simulated_recovery(
    body: SimulateApplyRequest,
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SP, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Explicit SHO approval to commit minimal simulated recovery moves onto the active roster."""
    assert_station_scope(user, body.station_id)
    if body.roster_id:
        roster = await db.get(Roster, body.roster_id)
    else:
        roster = (
            await db.execute(
                select(Roster)
                .where(Roster.station_id == body.station_id, Roster.state.in_(("PUBLISHED", "APPROVED", "PROPOSED")))
                .order_by(Roster.id.desc())
                .limit(1)
            )
        ).scalars().first()
    if roster is None:
        raise HTTPException(status_code=404, detail="No active roster found to apply recovery moves.")

    assert_station_scope(user, roster.station_id)
    slots = (await db.execute(select(RosterSlot).where(RosterSlot.roster_id == roster.id))).scalars().all()
    slot_by_key = {s.slot_key: s for s in slots}
    now = datetime.now(timezone.utc)
    applied = 0

    for mv in body.moves:
        slot = slot_by_key.get(mv.slot_key)
        if slot is None:
            continue
        existing = (
            await db.execute(
                select(Assignment).where(
                    Assignment.slot_id == slot.id,
                    Assignment.personnel_id == mv.removed_officer_id,
                    Assignment.voided.is_(False),
                )
            )
        ).scalars().all()
        if not existing:
            continue
        ref_a = existing[0]
        for old_a in existing:
            old_a.voided = True
        db.add(
            Assignment(
                slot_id=slot.id,
                personnel_id=mv.replacement_officer_id,
                during_start=ref_a.during_start,
                during_end=ref_a.during_end,
                member_role=ref_a.member_role,
                source="OVERRIDE",
                explain={"reason_plain": mv.reason, "source": "LIVE_SIMULATOR"},
                duty_status="SCHEDULED",
                voided=False,
            )
        )
        db.add(
            Notification(
                to_personnel=mv.replacement_officer_id,
                station_id=roster.station_id,
                kind="DUTY_CHANGED",
                payload={"roster_id": roster.id, "slot_key": mv.slot_key, "message": mv.reason},
                created_at=now,
            )
        )
        if roster.state == "PUBLISHED":
            for pid in {mv.removed_officer_id, mv.replacement_officer_id}:
                await officer_alert(db, pid, roster.station_id, f"recover:{roster.id}:{roster.version}:{pid}",
                                    "Duty schedule updated")
        applied += 1

    roster.version = int(roster.version) + 1
    await append_audit(
        db,
        action="SIMULATOR_RECOVERY_APPLIED",
        entity="roster",
        entity_id=str(roster.id),
        actor=user.user_id,
        actor_role=user.role,
        acting_for=user.acting_for,
        station_id=roster.station_id,
        after={"applied_moves": applied, "version": roster.version},
        reason=body.note,
        ip=user.ip,
    )
    await db.commit()
    await emit_event("assignment.changed", {"roster_id": roster.id, "source": "SIMULATOR"}, station_id=roster.station_id, db=db)
    await emit_event("board.delta", {"station_id": roster.station_id, "roster_id": roster.id}, station_id=roster.station_id, db=db)
    return {"ok": True, "roster_id": roster.id, "version": roster.version, "applied_moves": applied}


@router.post("/rotation/demo-scenario")
async def run_judges_demo_scenario(
    user: UserPrincipal = Depends(get_current_user),
):
    """Run the resettable 90-second Judges' Acceptance Demo using the REAL pure engine (zero DB writes)."""
    suite = run_acceptance_demo_suite(start_day=datetime.now(IST).date())
    return {
        "demo_mode": True,
        "resettable": True,
        "setup": suite["setup"],
        "weekly_off_stagger": _serialize_wo_plan(suite["weekly_off_stagger"]),
        "unexpected_leave": _serialize_sim_result(suite["unexpected_leave"]),
        "external_deployments": _serialize_sim_result(suite["external_deployments"]),
        "insufficient_replacements": _serialize_sim_result(suite["insufficient_replacements"]),
    }


@router.get("/deployments/out-of-district")
async def list_out_of_district_deployments(
    station_id: Optional[int] = Query(default=None),
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    q = select(OutOfDistrictDeployment).order_by(OutOfDistrictDeployment.id.desc())
    allowed = allowed_station_ids(user)
    if station_id is not None:
        assert_station_scope(user, station_id)
        q = q.where(OutOfDistrictDeployment.station_id == station_id)
    elif allowed is not None:
        q = q.where(OutOfDistrictDeployment.station_id.in_(allowed))
    rows = (await db.execute(q)).scalars().all()
    p_ids = {r.personnel_id for r in rows}
    p_map = (
        {p.id: p for p in (await db.execute(select(Personnel).where(Personnel.id.in_(p_ids)))).scalars().all()}
        if p_ids
        else {}
    )
    # Equitable out-of-district history count per officer
    hist_counts: Dict[str, int] = {}
    for r in rows:
        if r.status != "CANCELLED":
            hist_counts[r.personnel_id] = hist_counts.get(r.personnel_id, 0) + 1
    return [
        {
            "id": r.id,
            "station_id": r.station_id,
            "personnel_id": r.personnel_id,
            "label": p_map[r.personnel_id].label if r.personnel_id in p_map else r.personnel_id,
            "name_en": p_map[r.personnel_id].name_en if r.personnel_id in p_map else "",
            "rank": p_map[r.personnel_id].rank if r.personnel_id in p_map else "",
            "kind": r.kind,
            "destination": r.destination,
            "authority": r.authority,
            "purpose": r.purpose,
            "depart_at": r.depart_at.isoformat(),
            "return_at": r.return_at.isoformat(),
            "travel_hours": r.travel_hours,
            "recovery_hours": r.recovery_hours,
            "status": r.status,
            "returned_at": r.returned_at.isoformat() if r.returned_at else None,
            "officer_ood_count": hist_counts.get(r.personnel_id, 0),
        }
        for r in rows
    ]


@router.post("/deployments/out-of-district", status_code=201)
async def create_out_of_district_deployment(
    body: OutOfDistrictCreate,
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SP, Role.DYSP, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    assert_station_scope(user, body.station_id)
    if body.return_at <= body.depart_at:
        raise HTTPException(status_code=400, detail="return_at must be after depart_at")
    p = await db.get(Personnel, body.personnel_id)
    if p is None or p.station_id != body.station_id:
        raise HTTPException(status_code=404, detail="Officer not found in this station")

    dep_utc = body.depart_at.astimezone(timezone.utc) if body.depart_at.tzinfo else body.depart_at.replace(tzinfo=timezone.utc)
    ret_utc = body.return_at.astimezone(timezone.utc) if body.return_at.tzinfo else body.return_at.replace(tzinfo=timezone.utc)
    reserve_start = dep_utc - timedelta(hours=body.travel_hours)
    reserve_end = ret_utc + timedelta(hours=body.recovery_hours)

    # 1. Prevent overlapping out-of-district or leave/training status spans
    overlap_sp = (
        await db.execute(
            select(StatusPeriod).where(
                StatusPeriod.personnel_id == body.personnel_id,
                StatusPeriod.cancelled.is_(False),
                StatusPeriod.during_start < reserve_end,
                StatusPeriod.during_end > reserve_start,
            )
        )
    ).scalars().first()
    if overlap_sp is not None:
        raise HTTPException(
            status_code=409,
            detail=f"Officer already has an overlapping commitment ({overlap_sp.status}) during this travel/deployment window.",
        )

    # 2. Protect home-station minimum coverage (check live availability)
    avail = await compute_station_availability(db, body.station_id, reserve_start, reserve_end)
    rank_info = avail.by_rank.get(p.rank, {"available": 0})
    if body.kind == "SCHEDULED" and rank_info.get("available", 0) <= 1:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot schedule out-of-district deployment: only {rank_info.get('available', 0)} {p.rank} available at home station.",
        )

    # 3. Create linked StatusPeriod(status='OUT_OF_DISTRICT') so ALL systems reserve this officer
    sp = StatusPeriod(
        personnel_id=body.personnel_id,
        status="OUT_OF_DISTRICT",
        during_start=reserve_start,
        during_end=reserve_end,
        location=body.destination,
        out_station=True,
        source="OUT_OF_DISTRICT",
        reason=f"{body.kind} deployment ({body.authority}): {body.purpose or body.destination}",
        created_by=user.user_id,
        cancelled=False,
    )
    db.add(sp)
    await db.flush()

    dep = OutOfDistrictDeployment(
        station_id=body.station_id,
        personnel_id=body.personnel_id,
        kind=body.kind,
        destination=body.destination,
        authority=body.authority,
        purpose=body.purpose,
        depart_at=dep_utc,
        return_at=ret_utc,
        travel_hours=body.travel_hours,
        recovery_hours=body.recovery_hours,
        status="ACTIVE",
        status_period_id=sp.id,
        created_by=user.user_id,
        created_at=datetime.now(timezone.utc),
    )
    db.add(dep)
    await db.flush()
    await officer_alert(db, body.personnel_id, body.station_id, f"external:{dep.id}", "New deployment")
    db.add(
        Notification(
            to_personnel=body.personnel_id,
            station_id=body.station_id,
            kind="DUTY_CHANGED",
            payload={
                "title": f"Out-of-District Deployment: {body.destination}",
                "message": f"{body.kind.title()} out-of-district deployment to {body.destination} authorized by {body.authority} ({body.travel_hours}h travel + {body.recovery_hours}h recovery rest reserved).",
            },
            created_at=datetime.now(timezone.utc),
        )
    )
    await append_audit(
        db,
        action="OUT_OF_DISTRICT_CREATED",
        entity="out_of_district_deployment",
        entity_id=body.personnel_id,
        actor=user.user_id,
        actor_role=user.role,
        acting_for=user.acting_for,
        station_id=body.station_id,
        after={"destination": body.destination, "authority": body.authority, "kind": body.kind},
        ip=user.ip,
    )
    await db.commit()
    await db.refresh(dep)
    await emit_event("board.delta", {"station_id": body.station_id, "out_of_district_id": dep.id}, station_id=body.station_id, db=db)
    return {
        "id": dep.id,
        "status": dep.status,
        "status_period_id": sp.id,
        "reserved_from": reserve_start.isoformat(),
        "reserved_until": reserve_end.isoformat(),
    }


@router.post("/deployments/out-of-district/{dep_id}/return")
async def mark_out_of_district_returned(
    dep_id: int,
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SP, Role.DYSP, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    dep = await db.get(OutOfDistrictDeployment, dep_id)
    if dep is None:
        raise HTTPException(status_code=404, detail="Out-of-district deployment not found")
    assert_station_scope(user, dep.station_id)
    now = datetime.now(timezone.utc)
    await officer_alert(db, dep.personnel_id, dep.station_id, f"return:{dep.id}", "Deployment return recorded")
    dep.status = "COMPLETED"
    dep.returned_at = now
    if dep.status_period_id:
        sp = await db.get(StatusPeriod, dep.status_period_id)
        if sp is not None:
            # Keep mandatory recovery rest window after actual return
            sp.during_end = now + timedelta(hours=int(dep.recovery_hours or 0))
    await append_audit(
        db,
        action="OUT_OF_DISTRICT_RETURNED",
        entity="out_of_district_deployment",
        entity_id=str(dep.id),
        actor=user.user_id,
        actor_role=user.role,
        acting_for=user.acting_for,
        station_id=dep.station_id,
        after={"status": "COMPLETED", "returned_at": now.isoformat()},
        ip=user.ip,
    )
    await db.commit()
    await emit_event("board.delta", {"station_id": dep.station_id, "out_of_district_id": dep.id}, station_id=dep.station_id, db=db)
    return {"ok": True, "id": dep.id, "status": dep.status, "returned_at": now.isoformat()}
